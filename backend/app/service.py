"""Project discovery and in-memory scene cache."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kicad.linkmap import build_link_map
from kicad.pcb import build_pcb_scene
from kicad.project import ProjectData, load_project, project_summary
from kicad.scene import build_schematic_scene, net_definitions

MAX_SCAN_DEPTH = 6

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


def _signature_for_dir(directory: Path) -> tuple:
    entries: list[tuple[str, int, int]] = []
    try:
        for p in sorted(directory.iterdir()):
            if not p.is_file():
                continue
            if p.suffix not in (".kicad_sch", ".kicad_pcb", ".kicad_pro") and p.name not in ("sym-lib-table", "fp-lib-table"):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            entries.append((p.name, st.st_mtime_ns, st.st_size))
    except OSError:
        pass
    return tuple(entries)


@dataclass
class ProjectEntry:
    id: str
    directory: Path
    signature: tuple
    project: ProjectData
    scenes: dict[str, dict[str, Any]] = field(default_factory=dict)
    link_map: dict[str, Any] | None = None
    loaded_at: float = field(default_factory=time.time)


class ProjectManager:
    def __init__(self, roots: list[Path]) -> None:
        self.roots = [r.resolve() for r in roots if r.exists()]
        self._lock = threading.RLock()
        self._index: dict[str, Path] = {}
        self._entries: dict[str, ProjectEntry] = {}
        self.rescan()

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
            for dirpath, dirnames, filenames in os.walk(root):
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
        return found

    @staticmethod
    def _is_project_dir(directory: Path) -> bool:
        try:
            if any(directory.glob("*.kicad_pro")):
                return True
            return any(directory.glob("*.kicad_sch"))
        except OSError:
            return False

    def list_projects(self) -> list[dict[str, Any]]:
        projects: list[dict[str, Any]] = []
        for pid, directory in sorted(self._project_index().items()):
            try:
                entry = self.get_entry(pid)
            except Exception as exc:  # keep other projects usable
                projects.append({"id": pid, "title": directory.name, "error": str(exc)})
                continue
            summary = project_summary(entry.project)
            summary["directory"] = str(entry.directory)
            summary["hasBoard"] = self._board_path(entry) is not None
            projects.append(summary)
        return projects

    def _project_index(self) -> dict[str, Path]:
        with self._lock:
            if not self._index:
                return self.rescan()
            if any(not p.exists() for p in self._index.values()):
                return self.rescan()
            return dict(self._index)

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

    # --- entries and cache ---------------------------------------------
    def _board_path(self, entry: ProjectEntry) -> Path | None:
        return entry.project.board_file

    def get_entry(self, project_id: str) -> ProjectEntry:
        directory = self.resolve_project_dir(project_id)
        sig = _signature_for_dir(directory)
        with self._lock:
            entry = self._entries.get(project_id)
            if entry is not None and entry.signature == sig and entry.directory == directory:
                return entry
            project = load_project(directory, project_id)
            entry = ProjectEntry(
                id=project_id,
                directory=directory,
                signature=sig,
                project=project,
            )
            self._entries[project_id] = entry
            return entry

    def invalidate(self, project_id: str | None = None) -> None:
        with self._lock:
            if project_id is None:
                self._entries.clear()
            else:
                self._entries.pop(project_id, None)

    def invalidate_path(self, changed_path: Path) -> list[str]:
        affected: list[str] = []
        try:
            resolved = changed_path.resolve()
        except OSError:
            resolved = changed_path
        with self._lock:
            for pid, entry in list(self._entries.items()):
                try:
                    rel = resolved.relative_to(entry.directory)
                except ValueError:
                    continue
                if any(part in (".git", "backups") for part in rel.parts):
                    continue
                if resolved.suffix in (".kicad_sch", ".kicad_pcb", ".kicad_pro"):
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

    def get_summary(self, project_id: str) -> dict[str, Any]:
        entry = self.get_entry(project_id)
        summary = project_summary(entry.project)
        summary["directory"] = str(entry.directory)
        summary["hasBoard"] = self._board_path(entry) is not None
        try:
            pcb = self.get_pcb_scene(project_id)
            summary["boardStats"] = {
                "layers": len(pcb.get("layers", [])),
                "footprints": len(pcb.get("footprints", [])),
                "pads": len(pcb.get("pads", [])),
                "tracks": len(pcb.get("tracks", [])) + len(pcb.get("arcs", [])),
                "zones": len(pcb.get("zones", [])),
                "nets": len(pcb.get("nets", [])),
            }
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

    def get_schematic_scene(self, project_id: str, sheet_id: str | None = None, file: str | None = None) -> dict[str, Any]:
        with self._lock:
            entry = self.get_entry(project_id)
            project = entry.project
            if sheet_id is None:
                if file:
                    matches = [iid for iid in project.sheet_order if project.sheets[iid].file == file]
                    if matches:
                        sheet_id = matches[0]
                    else:
                        sheet_id = project.root_sheet_id
                else:
                    sheet_id = project.root_sheet_id
            if sheet_id not in project.sheets:
                raise KeyError(sheet_id)
            key = f"sch:{sheet_id}"
            scene = entry.scenes.get(key)
            if scene is None:
                scene = build_schematic_scene(project, sheet_id)
                entry.scenes[key] = scene
            return scene

    def get_pcb_scene(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self.get_entry(project_id)
            project = entry.project
            if project.board_file is None:
                raise FileNotFoundError("Project has no board file")
            key = "pcb"
            scene = entry.scenes.get(key)
            if scene is None:
                scene = build_pcb_scene(project, project.board_file)
                entry.scenes[key] = scene
            return scene

    def get_link_map(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self.get_entry(project_id)
            if entry.link_map is None:
                pcb = None
                if entry.project.board_file is not None:
                    try:
                        pcb = self.get_pcb_scene(project_id)
                    except Exception:
                        pcb = None
                entry.link_map = build_link_map(entry.project, pcb)
            return entry.link_map

    def get_bom(self, project_id: str, variant: str | None = None) -> dict[str, Any]:
        project = self.get_project_data(project_id)
        rows: dict[str, dict[str, Any]] = {}
        for iid in project.sheet_order:
            inst = project.sheets[iid]
            info = project.connectivity["instance_items"][iid]
            for sym in inst.data.symbols:
                ref = info["symbol_refs"].get(sym.uuid, "")
                if not ref or ref.startswith("#"):
                    continue
                props = sym.properties
                row = rows.setdefault(
                    ref,
                    {
                        "reference": ref,
                        "value": props.get("Value", {}).get("value", ""),
                        "footprint": props.get("Footprint", {}).get("value", ""),
                        "manufacturer": props.get("Manufacturer", {}).get("value", ""),
                        "mpn": props.get("MPN", {}).get("value", "") or props.get("PartNumber", {}).get("value", ""),
                        "description": props.get("Description", {}).get("value", ""),
                        "datasheet": props.get("Datasheet", {}).get("value", ""),
                        "dnp": bool(sym.dnp),
                        "inBom": bool(sym.in_bom),
                        "layer": "",
                        "sheets": [],
                    },
                )
                row["sheets"].append(inst.name)
        try:
            pcb = self.get_pcb_scene(project_id)
            fp_by_ref = {fp["ref"]: fp for fp in pcb.get("footprints", []) if fp.get("ref")}
            for ref, row in rows.items():
                fp = fp_by_ref.get(ref)
                row["hasFootprint"] = bool(fp)
                row["footprint"] = fp.get("libName") if fp else row["footprint"]
                row["layer"] = fp.get("layer", "") if fp else ""
                if fp and fp.get("dnp"):
                    row["dnp"] = True
        except Exception:
            pass
        result = sorted(
            rows.values(),
            key=lambda r: (
                r["reference"].rstrip("0123456789"),
                int("".join(ch for ch in r["reference"] if ch.isdigit()) or 0),
            ),
        )
        return {
            "projectId": project_id,
            "revision": project.revision,
            "variant": variant or "default",
            "rows": result,
            "count": len(result),
        }

    def get_stackup(self, project_id: str) -> dict[str, Any]:
        pcb = self.get_pcb_scene(project_id)
        return {
            "projectId": project_id,
            "revision": pcb.get("revision"),
            "layers": pcb.get("stackup", []),
            "copperLayers": sum(1 for l in pcb.get("layers", []) if l.get("group") == "copper"),
            "netCount": len(pcb.get("nets", [])),
            "footprintCount": len(pcb.get("footprints", [])),
        }

    def get_nets(self, project_id: str) -> dict[str, Any]:
        project = self.get_project_data(project_id)
        pcb_nets = None
        try:
            pcb_nets = self.get_pcb_scene(project_id).get("nets")
        except Exception:
            pass
        return {
            "projectId": project_id,
            "revision": project.revision,
            "schematic": net_definitions(project),
            "pcb": pcb_nets,
        }
