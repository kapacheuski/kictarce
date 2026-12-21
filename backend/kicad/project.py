"""Project discovery, sheet hierarchy and project metadata."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .connectivity import InstanceRef, build_connectivity
from .schematic import PAPER_SIZES_MM, SheetBlock, SheetFileData, parse_schematic_file

# Root sheet UUID used for board-only projects (no .kicad_sch next to the board).
BOARD_ONLY_ROOT_UUID = "00000000-0000-0000-0000-000000000000"


def _empty_sheet(path: Path) -> SheetFileData:
    """Placeholder root schematic for a project that only has a board."""
    return SheetFileData(
        path=path,
        uuid=BOARD_ONLY_ROOT_UUID,
        paper="A4",
        paper_size=PAPER_SIZES_MM["A4"],
        title_block={},
        lib_symbols={},
        symbols=[],
        wires=[],
        junctions=[],
        labels=[],
        sheets=[],
        no_connects=[],
        texts=[],
        polylines=[],
        raw=["kicad_sch"],
    )


@dataclass
class SheetInstance:
    id: str  # hierarchy path, e.g. /root-uuid/sheet-uuid
    path: str
    name: str
    file: str
    page: str
    parent_id: str | None
    sheet_uuid: str | None
    path_names: list[str]
    data: SheetFileData
    block: SheetBlock | None = None
    children: list[str] = field(default_factory=list)

    def ref(self) -> InstanceRef:
        return InstanceRef(
            id=self.id,
            path=self.path,
            name=self.name,
            path_names=self.path_names,
            data=self.data,
            parent_id=self.parent_id,
            sheet_uuid=self.sheet_uuid,
            children=self.children,
        )


@dataclass
class ProjectData:
    id: str
    root_dir: Path
    root_sch: Path
    board_file: Path | None
    sheets: dict[str, SheetInstance]
    sheet_order: list[str]
    root_sheet_id: str
    connectivity: dict[str, Any]
    title: str
    revision: str  # content revision hash
    rev: str  # schematic title-block revision (e.g. "B-DRAFT")
    file_hashes: dict[str, str]
    project_file: Path | None = None
    settings: dict[str, Any] = field(default_factory=dict)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _project_stem(root_dir: Path) -> str:
    pros = sorted(root_dir.glob("*.kicad_pro"))
    if pros:
        return pros[0].stem
    return root_dir.name


def discover_files(root_dir: Path) -> tuple[Path | None, Path | None, Path | None]:
    stem = _project_stem(root_dir)
    pro = root_dir / f"{stem}.kicad_pro"
    sch = root_dir / f"{stem}.kicad_sch"
    pcb = root_dir / f"{stem}.kicad_pcb"
    if not sch.exists():
        candidates = sorted(root_dir.glob("*.kicad_sch"))
        # Prefer a root schematic that is not referenced by another sheet.
        sch = candidates[0] if candidates else sch
    if not pcb.exists():
        candidates = sorted(root_dir.glob("*.kicad_pcb"))
        pcb = candidates[0] if candidates else pcb
    return (
        pro if pro.exists() else None,
        sch if sch.exists() else None,
        pcb if pcb.exists() else None,
    )


def _resolve_inside(base: Path, relative: str) -> Path:
    p = (base / relative).resolve()
    base_resolved = base.resolve()
    if base_resolved != p and base_resolved not in p.parents:
        raise ValueError(f"Sheet file escapes project directory: {relative}")
    return p


@dataclass
class _ParsedProject:
    root_dir: Path
    root_sch: Path
    board_file: Path | None
    project_file: Path | None
    sheets: dict[str, SheetInstance]
    order: list[str]
    root_id: str


def _parse_project_structure(root_dir: Path) -> _ParsedProject:
    pro, sch, pcb = discover_files(root_dir)
    board_only = sch is None
    if sch is None:
        if pcb is None:
            raise FileNotFoundError(f"No .kicad_sch or .kicad_pcb found in {root_dir}")
        # Board-only project: load with an empty placeholder schematic. The
        # path does not exist on disk; it only names the (absent) root sheet.
        sch = pcb.with_suffix(".kicad_sch")
    cache: dict[Path, SheetFileData] = {}

    def load_file(path: Path) -> SheetFileData:
        path = path.resolve()
        if path not in cache:
            cache[path] = _empty_sheet(path) if board_only and path == sch.resolve() else parse_schematic_file(path)
        return cache[path]

    root_data = load_file(sch)
    root_id = f"/{root_data.uuid}"
    root_inst = SheetInstance(
        id=root_id,
        path=root_id,
        name=sch.stem,
        file=sch.name,
        page="1",
        parent_id=None,
        sheet_uuid=None,
        path_names=[],
        data=root_data,
        block=None,
    )
    sheets: dict[str, SheetInstance] = {root_id: root_inst}
    order: list[str] = []
    page_counter = 2
    visiting: set[Path] = set()

    def walk(inst: SheetInstance) -> None:
        nonlocal page_counter
        order.append(inst.id)
        if inst.data.path in visiting:
            return
        visiting.add(inst.data.path)
        for block in inst.data.sheets:
            if not block.file:
                continue
            child_path = _resolve_inside(root_dir, block.file)
            if not child_path.exists():
                continue
            child_data = load_file(child_path)
            child_id = f"{inst.path}/{block.uuid}"
            page = block.page
            if not page:
                page = str(page_counter)
                page_counter += 1
            child = SheetInstance(
                id=child_id,
                path=child_id,
                name=block.name or child_path.stem,
                file=block.file,
                page=page,
                parent_id=inst.id,
                sheet_uuid=block.uuid,
                path_names=inst.path_names + [block.name or child_path.stem],
                data=child_data,
                block=block,
            )
            sheets[child_id] = child
            inst.children.append(child_id)
            walk(child)
        visiting.discard(inst.data.path)

    walk(root_inst)
    return _ParsedProject(
        root_dir=root_dir,
        root_sch=sch,
        board_file=pcb,
        project_file=pro,
        sheets=sheets,
        order=order,
        root_id=root_id,
    )


def load_project(root_dir: Path, project_id: str | None = None) -> ProjectData:
    root_dir = root_dir.resolve()
    parsed = _parse_project_structure(root_dir)
    refs = {iid: inst.ref() for iid, inst in parsed.sheets.items()}
    connectivity = build_connectivity(refs, parsed.order)

    # Hash all relevant files for revision/content identity.
    files_to_hash: list[Path] = [parsed.root_sch]
    if parsed.board_file:
        files_to_hash.append(parsed.board_file)
    if parsed.project_file:
        files_to_hash.append(parsed.project_file)
    for inst in parsed.sheets.values():
        if inst.data.path not in files_to_hash:
            files_to_hash.append(inst.data.path)
    file_hashes = {str(p.relative_to(root_dir)): _sha256(p) for p in files_to_hash if p.exists()}
    rev_hash = hashlib.sha256(json.dumps(file_hashes, sort_keys=True).encode()).hexdigest()[:16]

    settings: dict[str, Any] = {}
    if parsed.project_file:
        try:
            pro_json = json.loads(parsed.project_file.read_text(encoding="utf-8"))
            ns = pro_json.get("net_settings") or {}
            settings = {
                "netClasses": ns.get("classes") or [],
                "netColors": ns.get("net_colors") or {},
                "netclassPatterns": ns.get("netclass_patterns") or [],
                "netclassAssignments": ns.get("netclass_assignments") or {},
            }
        except Exception:
            settings = {}

    root_data = parsed.sheets[parsed.root_id].data
    tb = root_data.title_block
    title = tb.get("title") or parsed.root_dir.name
    rev_title = tb.get("rev", "")
    return ProjectData(
        id=project_id or parsed.root_dir.name,
        root_dir=root_dir,
        root_sch=parsed.root_sch,
        board_file=parsed.board_file,
        sheets=parsed.sheets,
        sheet_order=parsed.order,
        root_sheet_id=parsed.root_id,
        connectivity=connectivity,
        title=title,
        revision=rev_hash,
        rev=rev_title,
        file_hashes=file_hashes,
        project_file=parsed.project_file,
        settings=settings,
    )


def project_summary(project: ProjectData) -> dict[str, Any]:
    """Project detail payload for API."""
    sheets_payload = []
    conn = project.connectivity
    for iid in project.sheet_order:
        inst = project.sheets[iid]
        parent = project.sheets.get(inst.parent_id) if inst.parent_id else None
        inst_nets = conn.get("instance_nets", {}).get(iid, {})
        net_ids: set[int] = set()
        for value in (inst_nets.get("wires") or {}).values():
            net_ids.add(value[0])
        for value in (inst_nets.get("labels") or {}).values():
            net_ids.add(value[0])
        for value in (inst_nets.get("sheetpins") or {}).values():
            net_ids.add(value[0])
        for sym_map in (inst_nets.get("pins") or {}).values():
            for value in sym_map.values():
                net_ids.add(value[0])
        sheets_payload.append(
            {
                "id": inst.id,
                "name": inst.name,
                "file": inst.file,
                "page": inst.page,
                "parent": inst.parent_id,
                "path": inst.path_names,
                "children": inst.children,
                "root": inst.parent_id is None,
                "netIds": sorted(net_ids),
            }
        )
    return {
        "id": project.id,
        "title": project.title,
        "revision": project.revision,
        "rev": project.rev,
        "kind": "kicad-project",
        "rootSch": project.root_sch.name,
        "hasSchematic": project.root_sch.exists(),
        "board": project.board_file.name if project.board_file else None,
        "sheets": sheets_payload,
        "fileHashes": project.file_hashes,
        "counts": {
            "sheets": len(project.sheet_order),
            "nets": len(project.connectivity["nets"]),
        },
    }


def load_project_json_netclass(project: ProjectData) -> list[dict[str, Any]]:
    """Read net classes and colors from the KiCad project file."""
    out: list[dict[str, Any]] = []
    if not project.project_file:
        return out
    try:
        data = json.loads(project.project_file.read_text(encoding="utf-8"))
    except Exception:
        return out
    net_settings = data.get("net_settings") or {}
    for cls in net_settings.get("classes") or []:
        if not isinstance(cls, dict):
            continue
        out.append(
            {
                "name": cls.get("name", "Default"),
                "priority": cls.get("priority", 0),
                "schematicColor": cls.get("schematic_color"),
                "pcbColor": cls.get("pcb_color"),
                "trackWidth": cls.get("track_width"),
                "wireWidth": cls.get("wire_width"),
                "clearance": cls.get("clearance"),
            }
        )
    return out
