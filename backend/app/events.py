"""SSE event hub and filesystem watcher."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kicad.project import project_summary

from .service import ProjectManager

logger = logging.getLogger("kicad_viewer.events")

try:
    from watchfiles import awatch
except Exception:  # pragma: no cover
    awatch = None  # type: ignore

WATCH_SUFFIXES = {".kicad_sch", ".kicad_pcb", ".kicad_pro"}
IGNORED_PARTS = {".git", "__pycache__", "node_modules", "backups"}
IGNORED_PREFIXES = ("_autosave-", "~", ".~", "#")
IGNORED_SUFFIXES = (".lck", ".kicad_prl", ".swp", ".tmp", "~")


class EventHub:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._lock = asyncio.Lock()

    async def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        async with self._lock:
            self._subscribers.add(q)
        return q

    async def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        async with self._lock:
            self._subscribers.discard(q)

    async def publish(self, event: str, data: dict[str, Any]) -> None:
        payload = {"event": event, "data": data}
        async with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except Exception:
                    pass


def _should_watch(path: Path) -> bool:
    if path.suffix not in WATCH_SUFFIXES:
        return False
    name = path.name
    if name.startswith(IGNORED_PREFIXES):
        return False
    if name.endswith(IGNORED_SUFFIXES):
        return False
    if any(part in IGNORED_PARTS for part in path.parts):
        return False
    if "backups" in path.name or "-backups" in str(path):
        return False
    return True


def _project_for_path(manager: ProjectManager, path: Path) -> str | None:
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    for pid, directory in manager._project_index().items():
        try:
            resolved.relative_to(directory)
            return pid
        except ValueError:
            continue
    return None


def _process_changes(manager: ProjectManager, changed: list[Path]) -> list[tuple[str, dict[str, Any]]]:
    affected: set[str] = set()
    for path in changed:
        ids = manager.invalidate_path(path)
        if ids:
            affected.update(ids)
        else:
            pid = _project_for_path(manager, path)
            if pid:
                affected.add(pid)
    if not affected:
        manager.rescan()
        for path in changed:
            pid = _project_for_path(manager, path)
            if pid:
                affected.add(pid)
    events: list[tuple[str, dict[str, Any]]] = []
    for pid in sorted(affected):
        try:
            # Re-loads the project structure (schematics only); scenes and the
            # PCB are rebuilt lazily when a client asks for them.
            entry = manager.get_entry(pid)
            project = entry.project
            rel_files = []
            for path in changed:
                try:
                    rel_files.append(path.resolve().relative_to(entry.directory).as_posix())
                except ValueError:
                    pass
            events.append(
                (
                    "project.changed",
                    {
                        "projectId": pid,
                        "revision": project.revision,
                        "changedFiles": sorted(set(rel_files)),
                        "updatedAt": datetime.now(timezone.utc).isoformat(),
                        "summary": project_summary(project),
                    },
                )
            )
        except Exception as exc:
            logger.exception("Failed handling change for %s: %s", pid, exc)
            events.append(("parse.error", {"projectId": pid, "message": str(exc)}))
    return events


async def watch_projects(manager: ProjectManager, hub: EventHub, stop_event: asyncio.Event) -> None:
    if awatch is None:
        logger.warning("watchfiles is not installed; realtime updates disabled")
        return
    roots = [str(r) for r in manager.roots]
    if not roots:
        return
    logger.info("Watching: %s", ", ".join(roots))
    try:
        async for changes in awatch(
            *roots,
            debounce=250,
            step=50,
            rust_timeout=500,
            stop_event=stop_event,
            watch_filter=lambda _change, path: _should_watch(Path(path)),
        ):
            changed = [Path(p) for _change, p in changes if _should_watch(Path(p))]
            if not changed:
                continue
            # Invalidation, rescans and re-parsing touch the filesystem and can
            # take seconds on big projects: keep them off the event loop.
            events = await asyncio.to_thread(_process_changes, manager, changed)
            for event, data in events:
                await hub.publish(event, data)
    except Exception as exc:  # pragma: no cover
        logger.exception("Watcher stopped: %s", exc)
