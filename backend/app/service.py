"""Project discovery and in-memory scene cache.

Concurrency model
-----------------
* ``self._lock`` only guards the dictionaries (index, entries, PCB cache,
  single-flight locks). It is never held while parsing or building.
* Every expensive build runs under a *single-flight* lock keyed by
  ``(kind, project, ...)``: concurrent requests for the same thing wait for one
  build instead of starting their own, while different projects (and different
  kinds of the same project) build in parallel.
* Each project has a reader/writer lock: builds take it shared, the GitHub sync
  takes it exclusively while ``git reset`` rewrites the files, so a parse never
  sees a half-updated checkout.

Caching
-------
* Project entries live in an LRU bounded by ``KICTARCE_CACHE_PROJECTS``
  (default 8). Evicting a project drops its scenes, encoded payloads and PCB
  scene.
* An entry is valid while the (mtime, size) of every file it was built from
  (``project.file_hashes``), the top-level KiCad files and the library tables
  are unchanged.
* The PCB scene is cached separately, keyed by the board file and
  ``.kicad_pro`` (mtime, size), so a schematic edit does not rebuild the board.
* Encoded responses (compact JSON bytes + gzip) are cached per entry and served
  with a content-hash ETag.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import stat
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from kicad.linkmap import build_link_map
from kicad.pcb import build_pcb_scene
from kicad.project import ProjectData, load_project, project_summary
from kicad.scene import build_schematic_scene, net_definitions

logger = logging.getLogger("kicad_viewer.service")

MAX_SCAN_DEPTH = 6
GZIP_LEVEL = 6

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "libraries",
    "library",
    "media",
    "website",
    "docs",
    "docs-site",
    ".venv",
    "venv",
    "__pycache__",
    "build",
    "dist",
    "out",
    ".cache",
    ".idea",
    ".vscode",
}

LIB_TABLES = ("sym-lib-table", "fp-lib-table")


def _default_cache_size() -> int:
    try:
        return max(1, int(os.environ.get("KICTARCE_CACHE_PROJECTS", "8")))
    except ValueError:
        return 8


def _stat_key(path: Path | None) -> tuple:
    if path is None:
        return ()
    try:
        st = path.stat()
    except OSError:
        return (str(path), None, None)
    return (str(path), st.st_mtime_ns, st.st_size)


def _signature_for_dir(directory: Path) -> tuple:
    entries: list[tuple[str, int, int]] = []
    try:
        for p in sorted(directory.iterdir()):
            if p.suffix not in (".kicad_sch", ".kicad_pcb", ".kicad_pro") and p.name not in LIB_TABLES:
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            entries.append((p.name, st.st_mtime_ns, st.st_size))
    except OSError:
        pass
    return tuple(entries)


def _files_signature(directory: Path, rel_files: list[str]) -> tuple:
    """(mtime, size) of project files outside the top-level directory listing."""
    out: list[tuple] = []
    for rel in sorted(rel_files):
        if "/" not in rel and os.sep not in rel:
            continue  # covered by _signature_for_dir
        p = directory / rel
        try:
            st = p.stat()
            out.append((rel, st.st_mtime_ns, st.st_size))
        except OSError:
            out.append((rel, None, None))
    return tuple(out)


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def encode_json(data: Any) -> bytes:
    return json.dumps(
        data, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=_json_default
    ).encode("utf-8")


class RWLock:
    """Small writer-preferring reader/writer lock."""

    def __init__(self) -> None:
        self._cond = threading.Condition(threading.Lock())
        self._readers = 0
        self._writer = False
        self._waiting_writers = 0

    @contextmanager
    def read(self) -> Iterator[None]:
        with self._cond:
            while self._writer or self._waiting_writers:
                self._cond.wait()
            self._readers += 1
        try:
            yield
        finally:
            with self._cond:
                self._readers -= 1
                if self._readers == 0:
                    self._cond.notify_all()

    @contextmanager
    def write(self) -> Iterator[None]:
        with self._cond:
            self._waiting_writers += 1
            try:
                while self._writer or self._readers:
                    self._cond.wait()
            finally:
                self._waiting_writers -= 1
            self._writer = True
        try:
            yield
        finally:
            with self._cond:
                self._writer = False
                self._cond.notify_all()


@dataclass
class EncodedPayload:
    etag: str
    body: bytes
    _gzip: bytes | None = None
    _gzip_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def gzipped(self) -> bytes:
        if self._gzip is None:
            with self._gzip_lock:
                if self._gzip is None:
                    self._gzip = gzip.compress(self.body, compresslevel=GZIP_LEVEL, mtime=0)
        return self._gzip


@dataclass
class ProjectEntry:
    id: str
    directory: Path
    signature: tuple
    project: ProjectData
    scenes: dict[str, dict[str, Any]] = field(default_factory=dict)
    link_map: dict[str, Any] | None = None
    encoded: dict[str, EncodedPayload] = field(default_factory=dict)
    loaded_at: float = field(default_factory=time.time)


@dataclass
class _PcbCacheItem:
    key: tuple
    scene: dict[str, Any]


class ProjectManager:
    def __init__(self, roots: list[Path], *, max_cached_projects: int | None = None) -> None:
        self.roots = [r.resolve() for r in roots if r.exists()]
        self.max_cached_projects = max_cached_projects or _default_cache_size()
        self._lock = threading.Lock()  # guards the dictionaries below only
        self._index: dict[str, Path] = {}
        self._entries: OrderedDict[str, ProjectEntry] = OrderedDict()
        self._pcb: dict[str, _PcbCacheItem] = {}
        self._summaries: dict[str, tuple[Path, tuple, list[str], dict[str, Any]]] = {}
        self._flights: dict[tuple, threading.Lock] = {}
        self._rw: dict[str, RWLock] = {}
        self.rescan()

    # --- locks ------------------------------------------------------------
    @contextmanager
    def _single_flight(self, key: tuple) -> Iterator[None]:
        with self._lock:
            lock = self._flights.get(key)
            if lock is None:
                lock = threading.Lock()
                self._flights[key] = lock
        with lock:
            yield

    def _rwlock(self, project_id: str) -> RWLock:
        with self._lock:
            lock = self._rw.get(project_id)
            if lock is None:
                lock = RWLock()
                self._rw[project_id] = lock
            return lock

    @contextmanager
    def exclusive(self, project_ids: list[str]) -> Iterator[None]:
        """Block parsing of these projects (e.g. while git rewrites their files)."""
        locks = [self._rwlock(pid) for pid in sorted(set(project_ids))]
        acquired: list[Any] = []
        try:
            for lock in locks:
                cm = lock.write()
                cm.__enter__()
                acquired.append(cm)
            yield
        finally:
            for cm in reversed(acquired):
                cm.__exit__(None, None, None)

    # --- discovery ------------------------------------------------------
    def rescan(self) -> dict[str, Path]:
        found: dict[str, Path] = {}
        for root in self.roots:
            if not root.exists():
                continue
            if self._is_project_dir(root):
                found.setdefault(root.name, root)
                continue
            base_depth = len(root.parts)
            for dirpath, dirnames, _filenames in os.walk(root):
                current = Path(dirpath)
                dirnames[:] = sorted(
                    d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")
                )
                if len(current.parts) - base_depth > MAX_SCAN_DEPTH:
                    dirnames[:] = []
                    continue
                if self._is_project_dir(current):
                    rel = current.relative_to(root).as_posix()
                    pid = rel if rel != "." else root.name
                    found.setdefault(pid, current)
                    dirnames[:] = []
        with self._lock:
            self._index = found
        return dict(found)

    @staticmethod
    def _is_project_dir(directory: Path) -> bool:
        try:
            if any(directory.glob("*.kicad_pro")):
                return True
            return any(directory.glob("*.kicad_sch"))
        except OSError:
            return False

    def _project_index(self) -> dict[str, Path]:
        with self._lock:
            index = dict(self._index)
        if not index or any(not p.exists() for p in index.values()):
            return self.rescan()
        return index

    def project_count(self) -> int:
        return len(self._project_index())

    def indexed_project_count(self) -> int:
        """Number of projects in the last scan (never touches the filesystem)."""
        with self._lock:
            return len(self._index)

    def lookup_project_id(self, project_id: str) -> str | None:
        """Resolve an id against the current index without rescanning."""
        with self._lock:
            index = dict(self._index)
        if project_id in index:
            return project_id
        matches = [pid for pid in index if pid.split("/")[-1] == project_id]
        return matches[0] if len(matches) == 1 else None

    def list_projects(self) -> list[dict[str, Any]]:
        projects: list[dict[str, Any]] = []
        for pid, directory in sorted(self._project_index().items()):
            try:
                summary = self._list_summary(pid, directory)
            except Exception as exc:  # keep other projects usable
                projects.append({"id": pid, "title": directory.name, "error": str(exc)})
                continue
            projects.append(summary)
        return projects

    def _list_summary(self, pid: str, directory: Path) -> dict[str, Any]:
        directory = directory.resolve()
        with self._lock:
            cached = self._summaries.get(pid)
        if cached is not None:
            cdir, sig, files, summary = cached
            if cdir == directory and sig == _signature_for_dir(directory) + _files_signature(directory, files):
                return dict(summary)
        entry = self.get_entry(pid)
        return dict(self._remember_summary(entry))

    def _remember_summary(self, entry: ProjectEntry) -> dict[str, Any]:
        summary = project_summary(entry.project)
        summary["directory"] = str(entry.directory)
        summary["hasBoard"] = entry.project.board_file is not None
        with self._lock:
            self._summaries[entry.id] = (
                entry.directory,
                entry.signature,
                list(entry.project.file_hashes),
                summary,
            )
        return summary

    def project_dirs(self) -> dict[str, Path]:
        """Indexed project ids and directories (rescans only when stale)."""
        return dict(self._project_index())

    def resolve_project_dir(self, project_id: str) -> Path:
        index = self._project_index()
        directory = index.get(project_id)
        if directory is None:
            matches = [p for pid, p in index.items() if pid.split("/")[-1] == project_id]
            if len(matches) == 1:
                directory = matches[0]
        if directory is None:
            index = self.rescan()
            directory = index.get(project_id)
        if directory is None:
            raise KeyError(project_id)
        return directory.resolve()

    def has_project(self, project_id: str) -> bool:
        return project_id in self._project_index()

    # --- entries and cache ---------------------------------------------
    def _board_path(self, entry: ProjectEntry) -> Path | None:
        return entry.project.board_file

    @staticmethod
    def _entry_signature(directory: Path, project: ProjectData) -> tuple:
        return _signature_for_dir(directory) + _files_signature(directory, list(project.file_hashes))

    def _cached_entry(self, project_id: str, directory: Path) -> ProjectEntry | None:
        with self._lock:
            entry = self._entries.get(project_id)
        if entry is None or entry.directory != directory:
            return None
        if self._entry_signature(directory, entry.project) != entry.signature:
            return None
        with self._lock:
            if self._entries.get(project_id) is entry:
                self._entries.move_to_end(project_id)
        return entry

    def get_entry(self, project_id: str) -> ProjectEntry:
        directory = self.resolve_project_dir(project_id)
        entry = self._cached_entry(project_id, directory)
        if entry is not None:
            return entry
        with self._single_flight(("load", project_id)):
            entry = self._cached_entry(project_id, directory)
            if entry is not None:
                return entry
            with self._rwlock(project_id).read():
                top_sig = _signature_for_dir(directory)
                project = load_project(directory, project_id)
                sig = top_sig + _files_signature(directory, list(project.file_hashes))
            entry = ProjectEntry(id=project_id, directory=directory, signature=sig, project=project)
            with self._lock:
                self._entries[project_id] = entry
                self._entries.move_to_end(project_id)
                while len(self._entries) > self.max_cached_projects:
                    old_id, _old = self._entries.popitem(last=False)
                    self._pcb.pop(old_id, None)
            self._remember_summary(entry)
            return entry

    def invalidate(self, project_id: str | None = None) -> None:
        with self._lock:
            if project_id is None:
                self._entries.clear()
                self._pcb.clear()
                self._summaries.clear()
            else:
                self._entries.pop(project_id, None)
                self._pcb.pop(project_id, None)
                self._summaries.pop(project_id, None)

    def invalidate_path(self, changed_path: Path) -> list[str]:
        affected: list[str] = []
        try:
            resolved = changed_path.resolve()
        except OSError:
            resolved = changed_path
        with self._lock:
            items = list(self._entries.items())
        for pid, entry in items:
            try:
                rel = resolved.relative_to(entry.directory)
            except ValueError:
                continue
            if any(part in (".git", "backups") for part in rel.parts):
                continue
            if resolved.suffix in (".kicad_sch", ".kicad_pcb", ".kicad_pro") or resolved.name in LIB_TABLES:
                # Drop the project entry; the PCB scene stays cached and is
                # revalidated by the board file's (mtime, size).
                with self._lock:
                    if self._entries.get(pid) is entry:
                        self._entries.pop(pid, None)
                affected.append(pid)
        if not affected:
            for pid, directory in self._project_index().items():
                try:
                    resolved.relative_to(directory)
                    affected.append(pid)
                except ValueError:
                    pass
        return affected

    def get_project_data(self, project_id: str) -> ProjectData:
        return self.get_entry(project_id).project

    def _cached_pcb_scene(self, entry: ProjectEntry) -> dict[str, Any] | None:
        scene = entry.scenes.get("pcb")
        if scene is not None:
            return scene
        board = entry.project.board_file
        if board is None:
            return None
        key = (_stat_key(board), _stat_key(entry.project.project_file))
        with self._lock:
            item = self._pcb.get(entry.id)
        if item is not None and item.key == key:
            return item.scene
        return None

    def _board_stats(self, entry: ProjectEntry) -> dict[str, Any] | None:
        board = entry.project.board_file
        if board is None:
            return None
        pcb = self._cached_pcb_scene(entry)
        if pcb is not None:
            return {
                "layers": len(pcb.get("layers", [])),
                "footprints": len(pcb.get("footprints", [])),
                "pads": len(pcb.get("pads", [])),
                "tracks": len(pcb.get("tracks", [])) + len(pcb.get("arcs", [])),
                "zones": len(pcb.get("zones", [])),
                "nets": len(pcb.get("nets", [])),
            }
        # Not built yet: omitted instead of parsing the board here (that would
        # compete with the PCB scene build the client requests next). The
        # frontend derives the counts from the PCB scene once it loads.
        return None

    def get_summary(self, project_id: str) -> dict[str, Any]:
        entry = self.get_entry(project_id)
        summary = dict(self._remember_summary(entry))
        try:
            summary["boardStats"] = self._board_stats(entry)
        except Exception:
            summary["boardStats"] = None
        return summary

    def find_sheet(self, project_id: str, *, sheet_id: str | None = None, file: str | None = None) -> str:
        project = self.get_project_data(project_id)
        if sheet_id and sheet_id in project.sheets:
            return sheet_id
        if file:
            for iid in project.sheet_order:
                if project.sheets[iid].file == file:
                    return iid
        return project.root_sheet_id

    @staticmethod
    def _resolve_sheet(project: ProjectData, sheet_id: str | None, file: str | None) -> str:
        if sheet_id is None:
            if file:
                matches = [iid for iid in project.sheet_order if project.sheets[iid].file == file]
                sheet_id = matches[0] if matches else project.root_sheet_id
            else:
                sheet_id = project.root_sheet_id
        if sheet_id not in project.sheets:
            raise KeyError(sheet_id)
        return sheet_id

    def _schematic_scene_for(self, entry: ProjectEntry, sheet_id: str) -> dict[str, Any]:
        key = f"sch:{sheet_id}"
        scene = entry.scenes.get(key)
        if scene is not None:
            return scene
        with self._single_flight(("sch", entry.id, sheet_id)):
            scene = entry.scenes.get(key)
            if scene is None:
                with self._rwlock(entry.id).read():
                    scene = build_schematic_scene(entry.project, sheet_id)
                entry.scenes[key] = scene
            return scene

    def get_schematic_scene(self, project_id: str, sheet_id: str | None = None, file: str | None = None) -> dict[str, Any]:
        entry = self.get_entry(project_id)
        sheet_id = self._resolve_sheet(entry.project, sheet_id, file)
        return self._schematic_scene_for(entry, sheet_id)

    def _pcb_scene_for(self, entry: ProjectEntry) -> dict[str, Any]:
        project = entry.project
        if project.board_file is None:
            raise FileNotFoundError("Project has no board file")
        scene = entry.scenes.get("pcb")
        if scene is not None:
            return scene
        with self._single_flight(("pcb", entry.id)):
            scene = entry.scenes.get("pcb")
            if scene is not None:
                return scene
            key = (_stat_key(project.board_file), _stat_key(project.project_file))
            with self._lock:
                item = self._pcb.get(entry.id)
            if item is not None and item.key == key:
                scene = item.scene
                if scene.get("revision") != project.revision or scene.get("projectId") != project.id:
                    # Board unchanged, schematic changed: reuse the (expensive)
                    # board scene and only refresh the identity fields.
                    scene = {**scene, "revision": project.revision, "projectId": project.id}
            else:
                with self._rwlock(entry.id).read():
                    scene = build_pcb_scene(project, project.board_file)
                with self._lock:
                    if entry.id in self._entries:
                        self._pcb[entry.id] = _PcbCacheItem(key, scene)
            entry.scenes["pcb"] = scene
            return scene

    def get_pcb_scene(self, project_id: str) -> dict[str, Any]:
        return self._pcb_scene_for(self.get_entry(project_id))

    def _link_map_for(self, entry: ProjectEntry) -> dict[str, Any]:
        if entry.link_map is not None:
            return entry.link_map
        with self._single_flight(("linkmap", entry.id)):
            if entry.link_map is None:
                pcb = None
                if entry.project.board_file is not None:
                    try:
                        pcb = self._pcb_scene_for(entry)
                    except Exception:
                        pcb = None
                entry.link_map = build_link_map(entry.project, pcb)
            return entry.link_map

    def get_link_map(self, project_id: str) -> dict[str, Any]:
        return self._link_map_for(self.get_entry(project_id))

    def _bom_for(self, entry: ProjectEntry, variant: str | None) -> dict[str, Any]:
        project = entry.project
        rows: dict[str, dict[str, Any]] = {}
        for iid in project.sheet_order:
            inst = project.sheets[iid]
            info = project.connectivity["instance_items"][iid]
            for sym in inst.data.symbols:
                ref = info["symbol_refs"].get(sym.uuid, "")
                if not ref or ref.startswith("#"):
                    continue
                props = sym.properties
                flat_props = {
                    k: str(v.get("value", "") if isinstance(v, dict) else v)
                    for k, v in props.items()
                }
                row = rows.setdefault(
                    ref,
                    {
                        "reference": ref,
                        "value": flat_props.get("Value", ""),
                        "footprint": flat_props.get("Footprint", ""),
                        "manufacturer": flat_props.get("Manufacturer", ""),
                        "mpn": flat_props.get("MPN", "") or flat_props.get("PartNumber", ""),
                        "description": flat_props.get("Description", ""),
                        "datasheet": flat_props.get("Datasheet", ""),
                        "properties": flat_props,
                        "dnp": bool(sym.dnp),
                        "inBom": bool(sym.in_bom),
                        "layer": "",
                        "sheets": [],
                    },
                )
                row["sheets"].append(inst.name)
        if project.board_file is not None:
            try:
                pcb = self._pcb_scene_for(entry)
                fp_by_ref = {fp["ref"]: fp for fp in pcb.get("footprints", []) if fp.get("ref")}
                for ref, row in rows.items():
                    fp = fp_by_ref.get(ref)
                    row["hasFootprint"] = bool(fp)
                    fp_props = fp.get("properties") if fp else None
                    if isinstance(fp_props, dict):
                        merged = row.setdefault("properties", {})
                        for key, value in fp_props.items():
                            text = str(value) if value is not None else ""
                            if text:
                                merged[key] = text
                    merged = row.get("properties", {})
                    def first_prop(*keys: str) -> str:
                        for key in keys:
                            value = str(merged.get(key, "") or "").strip()
                            if value:
                                return value
                        return ""
                    if merged:
                        row["value"] = first_prop("Value") or row["value"]
                        row["manufacturer"] = first_prop(
                            "Manufacturer", "Manufacturer_Name", "MANUFACTURER", "Manufacrurer", "Manufactorer"
                        ) or row["manufacturer"]
                        row["mpn"] = first_prop(
                            "MPN", "PartNumber", "ManufacturerPN", "Manufacturer_Part_Number",
                            "SupplyerPartNumber", "SNAPEDA_PN", "DigiKey_Part_Number",
                            "Mouser Part Number", "MP",
                        ) or row["mpn"]
                        row["description"] = first_prop("Description") or row["description"]
                        row["datasheet"] = first_prop("Datasheet") or row["datasheet"]
                    row["footprint"] = fp.get("libName") if fp else (row.get("footprint") or first_prop("Footprint"))
                    row["layer"] = fp.get("layer", "") if fp else ""
                    if fp and fp.get("dnp"):
                        row["dnp"] = True
            except Exception:
                logger.debug("BOM: PCB scene unavailable for %s", entry.id, exc_info=True)
        result = sorted(
            rows.values(),
            key=lambda r: (
                r["reference"].rstrip("0123456789"),
                int("".join(ch for ch in r["reference"] if ch.isdigit()) or 0),
            ),
        )
        return {
            "projectId": entry.id,
            "revision": project.revision,
            "variant": variant or "default",
            "rows": result,
            "count": len(result),
        }

    def get_bom(self, project_id: str, variant: str | None = None) -> dict[str, Any]:
        return self._bom_for(self.get_entry(project_id), variant)

    def _stackup_for(self, entry: ProjectEntry) -> dict[str, Any]:
        pcb = self._pcb_scene_for(entry)
        return {
            "projectId": entry.id,
            "revision": pcb.get("revision"),
            "layers": pcb.get("stackup", []),
            "copperLayers": sum(1 for l in pcb.get("layers", []) if l.get("group") == "copper"),
            "netCount": len(pcb.get("nets", [])),
            "footprintCount": len(pcb.get("footprints", [])),
        }

    def get_stackup(self, project_id: str) -> dict[str, Any]:
        return self._stackup_for(self.get_entry(project_id))

    def _nets_for(self, entry: ProjectEntry) -> dict[str, Any]:
        pcb_nets = None
        if entry.project.board_file is not None:
            try:
                pcb_nets = self._pcb_scene_for(entry).get("nets")
            except Exception:
                pcb_nets = None
        return {
            "projectId": entry.id,
            "revision": entry.project.revision,
            "schematic": net_definitions(entry.project),
            "pcb": pcb_nets,
        }

    def get_nets(self, project_id: str) -> dict[str, Any]:
        return self._nets_for(self.get_entry(project_id))

    # --- encoded payloads ------------------------------------------------
    def _encoded(self, entry: ProjectEntry, key: str, build: Callable[[], dict[str, Any]]) -> EncodedPayload:
        payload = entry.encoded.get(key)
        if payload is not None:
            return payload
        with self._single_flight(("enc", entry.id, key)):
            payload = entry.encoded.get(key)
            if payload is None:
                body = encode_json(build())
                digest = hashlib.blake2b(body, digest_size=12).hexdigest()
                payload = EncodedPayload(etag=f'"{digest}"', body=body)
                entry.encoded[key] = payload
            return payload

    def encoded_resource(
        self,
        project_id: str,
        kind: str,
        *,
        sheet_id: str | None = None,
        file: str | None = None,
        variant: str | None = None,
    ) -> EncodedPayload:
        """Return cached compact-JSON (+ lazy gzip) bytes for a project resource."""
        entry = self.get_entry(project_id)
        if kind == "pcb":
            if entry.project.board_file is None:
                raise FileNotFoundError("Project has no board file")
            return self._encoded(entry, "pcb", lambda: self._pcb_scene_for(entry))
        if kind == "schematic":
            sheet = self._resolve_sheet(entry.project, sheet_id, file)
            return self._encoded(entry, f"sch:{sheet}", lambda: self._schematic_scene_for(entry, sheet))
        if kind == "link-map":
            return self._encoded(entry, "link-map", lambda: self._link_map_for(entry))
        if kind == "bom":
            v = variant or "default"
            return self._encoded(entry, f"bom:{v}", lambda: self._bom_for(entry, variant))
        if kind == "nets":
            return self._encoded(entry, "nets", lambda: self._nets_for(entry))
        if kind == "stackup":
            if entry.project.board_file is None:
                raise FileNotFoundError("Project has no board file")
            return self._encoded(entry, "stackup", lambda: self._stackup_for(entry))
        raise KeyError(kind)
