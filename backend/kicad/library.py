"""KiCad symbol and footprint library indexing and preview extraction."""

from __future__ import annotations

import math
import os
import re
import threading
from pathlib import Path
from typing import Any

from . import sexpr as sx
from .pcb import (
    _adaptive_circle_points,
    _arc_pts_from_node,
    _bezier_points,
    _fill_enabled,
    _pad_copper_polygons,
    _parse_drill,
    _round_poly,
    _parse_fp_graphic,
    _parse_font_size as _pcb_font_size,
    _parse_justify as _pcb_justify,
    _parse_stroke,
    _pts,
    _transform_fp,
)
from .schematic import (
    LibSymbol,
    _parse_font_size as _sym_font_size,
    _parse_justify as _sym_justify,
    parse_lib_symbol,
    selected_subsymbols,
)

# Previews (larger payloads, bounded tightly) and library summaries/counts
# (small per library, but the stock KiCad libraries alone have ~400 of them).
_CACHE: dict[str, tuple[tuple, Any]] = {}
_INDEX_CACHE: dict[str, tuple[tuple, Any]] = {}
_CACHE_LOCK = threading.Lock()
_FLIGHTS: dict[str, threading.Lock] = {}


def _cache_get(key: str, signature: tuple, loader, *, cache: dict | None = None, limit: int = 512):
    store = _CACHE if cache is None else cache
    cached = store.get(key)
    if cached is not None and cached[0] == signature:
        return cached[1]
    # Single flight: concurrent requests for the same key wait for one loader.
    with _CACHE_LOCK:
        flight = _FLIGHTS.setdefault(key, threading.Lock())
    with flight:
        cached = store.get(key)
        if cached is not None and cached[0] == signature:
            return cached[1]
        value = loader()
        with _CACHE_LOCK:
            store[key] = (signature, value)
            if len(store) > limit:
                # Keep the cache bounded for long-running servers.
                for old_key in list(store.keys())[: max(1, limit // 4)]:
                    store.pop(old_key, None)
            _FLIGHTS.pop(key, None)
        return value


def _index_cache_get(key: str, signature: tuple, loader):
    return _cache_get(key, signature, loader, cache=_INDEX_CACHE, limit=8192)


def _file_signature(path: Path) -> tuple:
    try:
        st = path.stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(path), 0, 0)


def _dir_signature(directory: Path, pattern: str) -> tuple:
    items: list[tuple[str, int, int]] = []
    try:
        for file in sorted(directory.glob(pattern)):
            try:
                st = file.stat()
                items.append((file.name, st.st_mtime_ns, st.st_size))
            except OSError:
                pass
    except OSError:
        pass
    return (str(directory), tuple(items))


def parse_library_table(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    try:
        root = sx.parse_one(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    entries: list[dict[str, str]] = []
    for lib in sx.child_all(root, "lib"):
        name = sx.atom(sx.child(lib, "name"), 1, "") or ""
        uri = sx.atom(sx.child(lib, "uri"), 1, "") or ""
        if not name or not uri:
            continue
        entries.append(
            {
                "name": name,
                "type": sx.atom(sx.child(lib, "type"), 1, "") or "",
                "uri": uri,
                "descr": sx.atom(sx.child(lib, "descr"), 1, "") or "",
                "options": sx.atom(sx.child(lib, "options"), 1, "") or "",
            }
        )
    return entries


def _env_path(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def _shared_library_roots(roots: list[Path]) -> tuple[Path | None, Path | None]:
    """Return (uls_hwlib_root, kicad_current_lib).

    ``KICAD_CURRENT_LIB`` / ``ULS_HWLIB`` override discovery; otherwise the
    shared ULS library is looked up under the viewer roots.
    """
    env_kicad = _env_path("KICAD_CURRENT_LIB")
    env_hwlib = _env_path("ULS_HWLIB")
    if env_kicad or env_hwlib:
        kicad_lib = Path(env_kicad) if env_kicad else Path(env_hwlib) / "kicad_lib"  # type: ignore[arg-type]
        hwlib = Path(env_hwlib) if env_hwlib else kicad_lib.parent
        return hwlib, kicad_lib
    for root in roots:
        candidates = [
            root / "uls-hwlib",
            root / "uls-hw" / "uls-hwlib",
        ]
        for hwlib in candidates:
            if (hwlib / "kicad_lib" / "symbols").is_dir():
                return hwlib, hwlib / "kicad_lib"
        kicad_lib = root / "kicad_lib"
        if (kicad_lib / "symbols").is_dir() or (kicad_lib / "footprints").is_dir():
            return kicad_lib.parent, kicad_lib
    return None, None


STOCK_DEFAULTS = {
    "symbols": "/usr/share/kicad/symbols",
    "footprints": "/usr/share/kicad/footprints",
    "3dmodels": "/usr/share/kicad/3dmodels",
}
# KiCad versions whose ${KICADn_*_DIR} variables map to the stock libraries.
_KICAD_VERSIONS = ("", "6", "7", "8", "9", "10")


def stock_library_dirs() -> dict[str, Path | None]:
    """KiCad stock library directories (symbols, footprints, 3dmodels).

    ``KICAD10_*_DIR`` win over ``KICAD_*_DIR``; otherwise the Debian/Ubuntu
    default under /usr/share/kicad is used when it exists.
    """
    out: dict[str, Path | None] = {}
    for kind, var in (("symbols", "SYMBOL"), ("footprints", "FOOTPRINT"), ("3dmodels", "3DMODEL")):
        value = _env_path(f"KICAD10_{var}_DIR", f"KICAD_{var}_DIR")
        if value:
            out[kind] = Path(value).expanduser()
        else:
            default = Path(STOCK_DEFAULTS[kind])
            out[kind] = default if default.is_dir() else None
    return out


def extra_library_dirs() -> list[Path]:
    raw = os.environ.get("KICTARCE_LIBRARY_DIRS", "")
    return [Path(p).expanduser() for p in raw.split(os.pathsep) if p.strip()]


def library_variables(roots: list[Path], project_dir: Path | None = None) -> dict[str, str]:
    """Path variables KiCad library tables and footprints commonly use."""
    variables: dict[str, str] = {}
    uls_hwlib, kicad_current_lib = _shared_library_roots(roots)
    if kicad_current_lib:
        variables["KICAD_CURRENT_LIB"] = str(kicad_current_lib)
    if uls_hwlib:
        variables["ULS_HWLIB"] = str(uls_hwlib)
    stock = stock_library_dirs()
    for kind, var in (("symbols", "SYMBOL"), ("footprints", "FOOTPRINT"), ("3dmodels", "3DMODEL")):
        path = stock.get(kind)
        # Symbol tables historically fell back to the default path even when
        # it does not exist; keep that so they resolve to "not found" instead
        # of "unresolved variable".
        value = str(path) if path else (STOCK_DEFAULTS[kind] if kind == "symbols" else None)
        if value is None:
            continue
        for version in _KICAD_VERSIONS:
            variables[f"KICAD{version}_{var}_DIR"] = value
    if project_dir is not None:
        variables["KIPRJMOD"] = str(project_dir)
    return variables


_VAR_RE = re.compile(r"\$\{([A-Za-z0-9_]+)\}|\$\(([A-Za-z0-9_]+)\)")


def expand_variables(text: str, variables: dict[str, str]) -> tuple[str, list[str]]:
    """Expand ${VAR} / $(VAR); return (expanded, unresolved variable names)."""
    missing: list[str] = []

    def repl(match: re.Match) -> str:
        name = match.group(1) or match.group(2)
        if name in variables:
            return variables[name]
        if name not in missing:
            missing.append(name)
        return match.group(0)

    return _VAR_RE.sub(repl, text), missing


def allowed_library_roots(roots: list[Path]) -> list[Path]:
    """Directories library files may be read from: viewer roots + configured libraries."""
    out: list[Path] = []
    candidates: list[Path | None] = list(roots)
    uls_hwlib, kicad_current_lib = _shared_library_roots(roots)
    candidates.extend([kicad_current_lib])
    candidates.extend(stock_library_dirs().values())
    candidates.extend(extra_library_dirs())
    for path in candidates:
        if path is None:
            continue
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved not in out:
            out.append(resolved)
    return out


def path_within(path: Path, allowed: list[Path]) -> bool:
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        return False
    return any(resolved == root or resolved.is_relative_to(root) for root in allowed)


def resolve_library_uri(uri: str, project_dir: Path, roots: list[Path]) -> Path | None:
    if not uri:
        return None
    expanded, missing = expand_variables(uri, library_variables(roots, project_dir))
    if missing or "${" in expanded:
        return None
    path = Path(expanded).expanduser()
    if not path.is_absolute():
        path = project_dir / path
    return path


def _resolve_symbol_target(path: Path | None) -> tuple[Path, str] | None:
    if path is None:
        return None
    if path.is_file() and path.suffix == ".kicad_sym":
        return path, "file"
    if path.is_dir():
        return path, "directory"
    # KiCad 10 symbol folder libraries use <name>.kicad_symdir while older
    # tables may still reference <name>.kicad_sym.
    if str(path).endswith(".kicad_sym"):
        alt = Path(str(path) + "dir")
        if alt.is_dir():
            return alt, "directory"
    return None


def _resolve_footprint_target(path: Path | None) -> tuple[Path, str] | None:
    if path is None:
        return None
    if path.is_dir():
        return path, "directory"
    return None


def _table_targets(project_dir: Path, roots: list[Path], table: str, resolver):
    """Yield (entry, target-or-None, problem) for a project library table.

    Targets outside the viewer roots / configured library directories are
    never returned (problem = "outside_roots").
    """
    allowed = allowed_library_roots(roots)
    for entry in parse_library_table(project_dir / table):
        path = resolve_library_uri(entry["uri"], project_dir, roots)
        if path is None:
            yield entry, None, "unresolved"
            continue
        if not path_within(path, allowed):
            yield entry, None, "outside_roots"
            continue
        target = resolver(path)
        yield entry, target, None if target is not None else "missing"


def _symbol_library_target(project_dir: Path, roots: list[Path], library: str) -> tuple[Path, str]:
    for entry, target, problem in _table_targets(project_dir, roots, "sym-lib-table", _resolve_symbol_target):
        if entry["name"] != library:
            continue
        if problem == "outside_roots":
            raise PermissionError(f"Symbol library is outside the allowed roots: {library}")
        if target is not None:
            return target
        raise FileNotFoundError(f"Symbol library not found: {entry['uri']}")
    raise KeyError(library)


def _footprint_library_target(project_dir: Path, roots: list[Path], library: str) -> Path:
    for entry, target, problem in _table_targets(project_dir, roots, "fp-lib-table", _resolve_footprint_target):
        if entry["name"] != library:
            continue
        if problem == "outside_roots":
            raise PermissionError(f"Footprint library is outside the allowed roots: {library}")
        if target is not None:
            return target[0]
        raise FileNotFoundError(f"Footprint library not found: {entry['uri']}")
    raise KeyError(library)


def _symbol_files(target: Path, fmt: str) -> list[Path]:
    if fmt == "file":
        return [target]
    return sorted(target.glob("*.kicad_sym"))


def _load_symbol_nodes_file(path: Path) -> list[list]:
    root = sx.parse_one(path.read_text(encoding="utf-8"))
    if not isinstance(root, list):
        return []
    return sx.child_all(root, "symbol")


def _symbol_summary(node: list) -> dict[str, Any]:
    name = sx.atom(node, 1, "") or ""
    props = sx.prop_map(node)
    subs = sx.child_all(node, "symbol")
    pin_count = sum(len(sx.child_all(sub, "pin")) for sub in subs)
    return {
        "name": name,
        "value": props.get("Value", "") or "",
        "description": props.get("Description", "") or props.get("ki_description", "") or "",
        "keywords": props.get("ki_keywords", "") or props.get("Keywords", "") or "",
        "footprint": props.get("Footprint", "") or "",
        "datasheet": props.get("Datasheet", "") or "",
        "pinCount": pin_count,
        "extends": sx.atom(sx.child(node, "extends"), 1, "") or "",
        "power": sx.child(node, "power") is not None,
        "fpFilters": (props.get("ki_fp_filters", "") or "").split(),
    }


PIN_NAME_OFFSET_DEFAULT = 0.508  # KiCad default when (pin_names (offset ...)) is absent

_TOP_SYMBOL_RE = re.compile(rb"^([ \t]*)\(symbol \"", re.MULTILINE)


def _fast_symbol_count(path: Path) -> int:
    """Count top-level symbols without a full parse.

    KiCad writes one symbol per line start with the same indentation; nested
    unit symbols are indented deeper. Fall back to parsing when the file does
    not look like that (e.g. single-line files).
    """
    data = path.read_bytes()
    indents = [m.group(1) for m in _TOP_SYMBOL_RE.finditer(data)]
    if indents:
        top = min(indents, key=len)
        count = sum(1 for i in indents if i == top)
        if count:
            return count
    if b"(symbol" not in data:
        return 0
    return len(_load_symbol_nodes_file(path))


def symbol_library_count(target: Path, fmt: str) -> int:
    if fmt == "file":
        return _index_cache_get(
            f"symcount:{target}",
            _file_signature(target),
            lambda: _fast_symbol_count(target),
        )
    try:
        return sum(1 for _ in target.glob("*.kicad_sym"))
    except OSError:
        return 0


def footprint_library_count(target: Path) -> int:
    try:
        return sum(1 for _ in target.glob("*.kicad_mod"))
    except OSError:
        return 0


def library_index(project_dir: Path, roots: list[Path]) -> dict[str, Any]:
    symbol_libraries: list[dict[str, Any]] = []
    for entry, target, _problem in _table_targets(project_dir, roots, "sym-lib-table", _resolve_symbol_target):
        if target is None:
            continue
        path, fmt = target
        symbol_libraries.append(
            {
                "name": entry["name"],
                "kind": "symbol",
                "description": entry.get("descr", ""),
                "format": fmt,
                "symbolCount": symbol_library_count(path, fmt),
                "available": True,
            }
        )

    footprint_libraries: list[dict[str, Any]] = []
    for entry, target, _problem in _table_targets(project_dir, roots, "fp-lib-table", _resolve_footprint_target):
        if target is None:
            continue
        path, fmt = target
        footprint_libraries.append(
            {
                "name": entry["name"],
                "kind": "footprint",
                "description": entry.get("descr", ""),
                "format": fmt,
                "footprintCount": footprint_library_count(path),
                "available": True,
            }
        )

    symbol_libraries.sort(key=lambda x: x["name"].lower())
    footprint_libraries.sort(key=lambda x: x["name"].lower())
    return {
        "symbolLibraries": symbol_libraries,
        "footprintLibraries": footprint_libraries,
    }


def load_symbol_library(target: Path, fmt: str) -> dict[str, Any]:
    """Summaries of all symbols in a library plus files that failed to parse.

    Cached per library keyed by the (path, mtime, size) of its files.
    """
    files = _symbol_files(target, fmt)
    signature = ((str(target), fmt), tuple(_file_signature(f) for f in files))

    def load() -> dict[str, Any]:
        out: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        for file in files:
            try:
                nodes = _load_symbol_nodes_file(file)
            except Exception as exc:
                errors.append({"file": file.name, "message": str(exc) or exc.__class__.__name__})
                continue
            for node in nodes:
                summary = _symbol_summary(node)
                if summary["name"]:
                    out.append(summary)
        out.sort(key=lambda x: x["name"].lower())
        return {"items": out, "errors": errors}

    return _index_cache_get(f"symbols:{target}:{fmt}", signature, load)


def cached_symbol_library(target: Path, fmt: str) -> dict[str, Any] | None:
    """Symbol summaries if this library was already indexed (no parsing otherwise)."""
    if f"symbols:{target}:{fmt}" not in _INDEX_CACHE:
        return None
    return load_symbol_library(target, fmt)


def list_symbols_in(target: Path, fmt: str, library: str) -> dict[str, Any]:
    return {"library": library, "symbols": load_symbol_library(target, fmt)["items"]}


def list_symbols(project_dir: Path, roots: list[Path], library: str) -> dict[str, Any]:
    target, fmt = _symbol_library_target(project_dir, roots, library)
    return list_symbols_in(target, fmt, library)


def _find_symbol_node(target: Path, fmt: str, symbol: str) -> list:
    nodes: list[list] = []
    files = _symbol_files(target, fmt)
    if fmt == "directory":
        # Symbol folder libraries store one symbol per <name>.kicad_sym.
        direct = target / f"{symbol}.kicad_sym"
        if direct in files:
            files = [direct] + [f for f in files if f != direct]
    for file in files:
        try:
            nodes.extend(_load_symbol_nodes_file(file))
        except Exception:
            continue
    for node in nodes:
        name = sx.atom(node, 1, "") or ""
        if name == symbol or name.split(":")[-1] == symbol:
            return node
    raise KeyError(symbol)


def _property_is_hidden(node: list) -> bool:
    if sx.flag_value(node, "hide"):
        return True
    effects = sx.child(node, "effects")
    return bool(effects and sx.flag_value(effects, "hide"))


def _property_fields(node: list) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    for p in sx.child_all(node, "property"):
        name = sx.atom(p, 1, "") or ""
        value = sx.atom(p, 2, "") or ""
        if not name:
            continue
        at = sx.child(p, "at")
        x = sx.to_float(sx.atom(at, 1)) if at else 0.0
        y = sx.to_float(sx.atom(at, 2)) if at else 0.0
        angle = sx.to_float(sx.atom(at, 3)) if at else 0.0
        fields.append(
            {
                "name": name,
                "value": value,
                "x": round(x, 4),
                "y": round(-y, 4),
                "angle": angle,
                "hidden": _property_is_hidden(p),
                "fontSize": _sym_font_size(p),
                "justify": _sym_justify(p),
            }
        )
    return fields


def _extent_from_points(points: list[tuple[float, float]], pad: float = 4.0) -> dict[str, float]:
    if not points:
        return {"x": -10.0, "y": -10.0, "w": 20.0, "h": 20.0}
    minx = min(x for x, _ in points)
    miny = min(y for _, y in points)
    maxx = max(x for x, _ in points)
    maxy = max(y for _, y in points)
    w = max(maxx - minx, 1.0)
    h = max(maxy - miny, 1.0)
    return {
        "x": round(minx - pad, 3),
        "y": round(miny - pad, 3),
        "w": round(w + pad * 2, 3),
        "h": round(h + pad * 2, 3),
    }


def get_symbol_preview(project_dir: Path, roots: list[Path], library: str, symbol: str) -> dict[str, Any]:
    target, fmt = _symbol_library_target(project_dir, roots, library)
    return symbol_preview_in(target, fmt, library, symbol)


def symbol_preview_in(target: Path, fmt: str, library: str, symbol: str) -> dict[str, Any]:
    files = _symbol_files(target, fmt)
    signature = (
        (target, fmt, symbol),
        tuple(_file_signature(f) for f in files),
    )

    def load() -> dict[str, Any]:
        node = _find_symbol_node(target, fmt, symbol)
        lib = parse_lib_symbol(node)
        name = lib.name.split(":")[-1]
        # Support KiCad derived symbols (extends) by inheriting base geometry.
        base_name = sx.atom(sx.child(node, "extends"), 1, "") or ""
        if base_name:
            try:
                base_node = _find_symbol_node(target, fmt, base_name)
                base_lib = parse_lib_symbol(base_node)
                props = {**base_lib.properties, **lib.properties}
                base_lib.properties = props
                if not lib.sub_symbols:
                    lib.sub_symbols = base_lib.sub_symbols
                if not lib.pin_names_hidden:
                    lib.pin_names_hidden = base_lib.pin_names_hidden
                if not lib.pin_numbers_hidden:
                    lib.pin_numbers_hidden = base_lib.pin_numbers_hidden
                if lib.pin_name_offset is None:
                    lib.pin_name_offset = base_lib.pin_name_offset
                lib.power_global = lib.power_global or base_lib.power_global
            except KeyError:
                pass

        fields = _property_fields(node)
        field_points = [
            (float(f["x"]), float(f["y"]))
            for f in fields
            if not f["hidden"] and f["name"] not in ("Footprint", "Datasheet", "Description")
        ]

        def geometry(subs: list) -> dict[str, Any]:
            shapes: list[dict[str, Any]] = []
            pins: list[dict[str, Any]] = []
            bbox_points: list[tuple[float, float]] = list(field_points)
            for sub in subs:
                for sh in sub.shapes:
                    if sh.kind == "polyline":
                        pts = [[round(x, 4), round(-y, 4)] for x, y in sh.points]
                        shapes.append(
                            {
                                "type": "polyline",
                                "points": pts,
                                "width": sh.width or 0.18,
                                "fill": sh.fill or "none",
                                "strokeType": sh.stroke_type or "default",
                            }
                        )
                        bbox_points.extend((float(p[0]), float(p[1])) for p in pts)
                    elif sh.kind == "circle":
                        cx, cy = sh.x, -sh.y
                        shapes.append(
                            {
                                "type": "circle",
                                "x": round(cx, 4),
                                "y": round(cy, 4),
                                "radius": round(sh.radius, 4),
                                "width": sh.width or 0.18,
                                "fill": sh.fill or "none",
                                "strokeType": sh.stroke_type or "default",
                            }
                        )
                        bbox_points.append((cx - sh.radius, cy - sh.radius))
                        bbox_points.append((cx + sh.radius, cy + sh.radius))
                    elif sh.kind == "text":
                        tx, ty = sh.x, -sh.y
                        shapes.append(
                            {
                                "type": "text",
                                "x": round(tx, 4),
                                "y": round(ty, 4),
                                "text": sh.text,
                                "fontSize": sh.font_size,
                                "angle": -sh.angle,
                                "justify": sh.justify,
                            }
                        )
                        bbox_points.append((tx, ty))
                for pin in sub.pins:
                    rad = math.radians(pin.angle)
                    ex = pin.x + pin.length * math.cos(rad)
                    ey = pin.y + pin.length * math.sin(rad)
                    py = -pin.y
                    pey = -ey
                    pins.append(
                        {
                            "number": pin.number,
                            "name": pin.name,
                            "kind": pin.kind,
                            "x": round(pin.x, 4),
                            "y": round(py, 4),
                            "ex": round(ex, 4),
                            "ey": round(pey, 4),
                            "hidden": bool(pin.hidden),
                            "showName": not (lib.pin_names_hidden or pin.name_hidden),
                            "showNumber": not (lib.pin_numbers_hidden or pin.number_hidden),
                        }
                    )
                    if not pin.hidden:
                        bbox_points.extend([(pin.x, py), (ex, pey)])
            return {"shapes": shapes, "pins": pins, "extent": _extent_from_points(bbox_points, 4.0)}

        # Units (A, B, ...) and the optional DeMorgan alternate body style.
        # Unit 0 / body style 0 graphics are common to every unit.
        unit_numbers = sorted({sub.unit for sub in lib.sub_symbols if sub.unit > 0}) or [1]
        has_demorgan = any(sub.body_style == 2 for sub in lib.sub_symbols)
        unit_names = {sub.unit: sub.unit_name for sub in lib.sub_symbols if sub.unit > 0 and sub.unit_name}
        units: list[dict[str, Any]] = []
        all_pins: list[dict[str, Any]] = []
        for u in unit_numbers:
            normal = geometry(selected_subsymbols(lib, u, 1))
            entry: dict[str, Any] = {"unit": u, "name": unit_names.get(u, ""), **normal}
            if has_demorgan:
                entry["demorgan"] = geometry(selected_subsymbols(lib, u, 2))
            units.append(entry)
            for pin in normal["pins"]:
                all_pins.append({**pin, "unit": u})
        # Pins shared by all units (unit 0) would repeat in every unit: list once.
        seen: set[tuple] = set()
        unique_pins: list[dict[str, Any]] = []
        common_numbers = {p.number for sub in lib.sub_symbols if sub.unit == 0 for p in sub.pins}
        for pin in all_pins:
            key = (pin["number"], pin["name"]) if pin["number"] in common_numbers else (pin["unit"], pin["number"], pin["name"])
            if key in seen:
                continue
            seen.add(key)
            unique_pins.append({**pin, "unit": 0} if pin["number"] in common_numbers else pin)

        first = units[0]
        properties = {k: v for k, v in lib.properties.items()}
        return {
            "library": library,
            "name": name,
            "properties": properties,
            "fields": fields,
            # Top-level geometry = unit A, normal body style (backward compatible).
            "shapes": first["shapes"],
            "pins": first["pins"],
            "pinCount": len(unique_pins),
            "unitCount": len(unit_numbers),
            "units": units,
            "allPins": unique_pins,
            "hasDemorgan": has_demorgan,
            "power": lib.power_global,
            "pinNameOffset": PIN_NAME_OFFSET_DEFAULT if lib.pin_name_offset is None else lib.pin_name_offset,
            "extent": first["extent"],
        }

    return _cache_get(f"sympreview:{target}:{fmt}:{library}:{symbol}", signature, load)


def _footprint_files(target: Path) -> list[Path]:
    return sorted(target.glob("*.kicad_mod"))


def parse_model_refs(root: list) -> list[dict[str, Any]]:
    """3D model references of a footprint node, as written in the file."""
    out: list[dict[str, Any]] = []
    for model in sx.child_all(root, "model"):
        path = sx.atom(model, 1, "") or ""
        if not path:
            continue

        def xyz(name: str, default: float) -> list[float]:
            node = sx.child(model, name)
            inner = sx.child(node, "xyz") if node else None
            if not inner:
                return [default, default, default]
            return [sx.to_float(sx.atom(inner, i), default) for i in (1, 2, 3)]

        offset = xyz("offset", 0.0)
        if not sx.child(model, "offset") and sx.child(model, "at"):
            # Legacy (at (xyz ...)) offsets are in inches.
            offset = [round(v * 25.4, 6) for v in xyz("at", 0.0)]
        opacity_node = sx.child(model, "opacity")
        out.append(
            {
                "path": path,
                "offset": offset,
                "scale": xyz("scale", 1.0),
                "rotate": xyz("rotate", 0.0),
                "hide": bool(sx.flag_value(model, "hide")),
                "opacity": sx.to_float(sx.atom(opacity_node, 1), 1.0) if opacity_node else 1.0,
            }
        )
    return out


EMBED_PREFIX = "kicad-embed://"


def parse_embedded_files(root: list) -> list[str]:
    """Names of files embedded in a footprint (KiCad 9+ ``embedded_files``)."""
    block = sx.child(root, "embedded_files") if isinstance(root, list) else None
    if not block:
        return []
    return [sx.atom(sx.child(f, "name"), 1, "") or "" for f in sx.child_all(block, "file")]


def _footprint_summary(path: Path) -> dict[str, Any]:
    return _footprint_summary_checked(path)[0]


def _footprint_summary_checked(path: Path) -> tuple[dict[str, Any], str | None]:
    error: str | None = None
    try:
        root = sx.parse_one(path.read_text(encoding="utf-8"))
        if not isinstance(root, list) or not root or root[0] not in ("footprint", "module"):
            error = "not a KiCad footprint"
    except Exception as exc:
        root = []
        error = str(exc) or exc.__class__.__name__
    ok = isinstance(root, list) and error is None
    name = sx.atom(root, 1, "") if ok else ""
    return (
        {
            "name": name or path.stem,
            "file": path.stem,
            "description": (sx.atom(sx.child(root, "descr"), 1, "") or "") if ok else "",
            "tags": (sx.atom(sx.child(root, "tags"), 1, "") or "") if ok else "",
            "layer": (sx.atom(sx.child(root, "layer"), 1, "F.Cu") or "F.Cu") if ok else "F.Cu",
            "padCount": len(sx.child_all(root, "pad")) if ok else 0,
            "models": [m["path"] for m in parse_model_refs(root)] if ok else [],
            "embedded": parse_embedded_files(root) if ok else [],
        },
        error,
    )


def load_footprint_library(target: Path) -> dict[str, Any]:
    """Summaries of all footprints in a .pretty plus files that failed to parse."""
    signature = (_dir_signature(target, "*.kicad_mod"),)

    def load() -> dict[str, Any]:
        out: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        for file in _footprint_files(target):
            summary, error = _footprint_summary_checked(file)
            if error:
                errors.append({"file": file.name, "message": error})
            if summary["name"]:
                out.append(summary)
        out.sort(key=lambda x: x["name"].lower())
        return {"items": out, "errors": errors}

    return _index_cache_get(f"footprints:{target}", signature, load)


def footprint_names(target: Path) -> set[str]:
    """Footprint names (file stems) of a .pretty library, cheap (no parsing)."""
    try:
        return {f.stem for f in target.glob("*.kicad_mod")}
    except OSError:
        return set()


def list_footprints_in(target: Path, library: str) -> dict[str, Any]:
    return {"library": library, "footprints": load_footprint_library(target)["items"]}


def list_footprints(project_dir: Path, roots: list[Path], library: str) -> dict[str, Any]:
    target = _footprint_library_target(project_dir, roots, library)
    return list_footprints_in(target, library)


def _find_footprint_file(target: Path, name: str) -> Path:
    files = _footprint_files(target)
    for file in files:
        if file.stem == name:
            return file
    for file in files:
        try:
            root = sx.parse_one(file.read_text(encoding="utf-8"))
            if sx.atom(root, 1, "") == name:
                return file
        except Exception:
            continue
    raise KeyError(name)


def _expand_pad_layers(raw_layers: list[str]) -> list[str]:
    standard = [
        "F.Cu",
        "B.Cu",
        "In1.Cu",
        "In2.Cu",
        "In3.Cu",
        "In4.Cu",
        "F.Mask",
        "B.Mask",
        "F.Paste",
        "B.Paste",
        "F.SilkS",
        "B.SilkS",
        "F.Fab",
        "B.Fab",
        "F.CrtYd",
        "B.CrtYd",
    ]
    out: list[str] = []
    for raw in raw_layers:
        if raw.startswith("*."):
            suffix = raw[1:]
            for candidate in standard:
                if candidate.endswith(suffix) and candidate not in out:
                    out.append(candidate)
        elif raw == "*.Cu":
            for candidate in standard:
                if candidate.endswith(".Cu") and candidate not in out:
                    out.append(candidate)
        elif raw not in out:
            out.append(raw)
    return out


def get_footprint_preview(
    project_dir: Path, roots: list[Path], library: str, footprint: str
) -> dict[str, Any]:
    target = _footprint_library_target(project_dir, roots, library)
    return footprint_preview_in(target, library, footprint)


def footprint_preview_in(target: Path, library: str, footprint: str) -> dict[str, Any]:
    signature = (_dir_signature(target, "*.kicad_mod"), footprint)

    def load() -> dict[str, Any]:
        path = _find_footprint_file(target, footprint)
        root = sx.parse_one(path.read_text(encoding="utf-8"))
        name = sx.atom(root, 1, "") or footprint
        layer = sx.atom(sx.child(root, "layer"), 1, "F.Cu") or "F.Cu"
        description = sx.atom(sx.child(root, "descr"), 1, "") or ""
        tags = sx.atom(sx.child(root, "tags"), 1, "") or ""
        attr_node = sx.child(root, "attr")
        attributes = [str(x) for x in attr_node[1:] if isinstance(x, str)] if attr_node else []
        fp_obj: dict[str, Any] = {
            "id": f"preview:{name}",
            "x": 0.0,
            "y": 0.0,
            "angle": 0.0,
        }
        graphics: list[dict[str, Any]] = []
        texts: list[dict[str, Any]] = []
        pads: list[dict[str, Any]] = []
        bbox_points: list[tuple[float, float]] = []
        g_idx = 0

        for child in sx.children(root):
            kind = child[0]
            if kind in ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_text", "fp_curve", "fp_text_box"):
                g_item, t_item, bbox_pts = _parse_fp_graphic(child, fp_obj["id"], fp_obj, g_idx)
                g_idx += 1
                if g_item:
                    graphics.append(g_item)
                    bbox_points.extend((float(x), float(y)) for x, y in bbox_pts)
                if t_item:
                    text_item = dict(t_item)
                    text_item["text"] = (
                        (text_item.get("text") or "")
                        .replace("${REFERENCE}", "REF**")
                        .replace("${VALUE}", name)
                    )
                    texts.append(text_item)
            elif kind == "property":
                pname = sx.atom(child, 1, "") or ""
                pval = sx.atom(child, 2, "") or ""
                if not pname or pname not in ("Reference", "Value"):
                    continue
                pat = sx.child(child, "at")
                p_layer = sx.atom(sx.child(child, "layer"), 1, layer) or layer
                hidden = _property_is_hidden(child)
                tx = sx.to_float(sx.atom(pat, 1)) if pat else 0.0
                ty = sx.to_float(sx.atom(pat, 2)) if pat else 0.0
                ang = sx.to_float(sx.atom(pat, 3)) if pat else 0.0
                texts.append(
                    {
                        "id": f"{fp_obj['id']}:prop:{pname}",
                        "kind": "text",
                        "layer": p_layer,
                        "x": round(tx, 4),
                        "y": round(ty, 4),
                        "angle": ang,
                        "text": pval.replace("${REFERENCE}", "REF**").replace("${VALUE}", name),
                        "fontSize": _pcb_font_size(child),
                        "justify": _pcb_justify(child),
                        "hidden": hidden,
                        "footprint": fp_obj["id"],
                        "field": pname,
                    }
                )
            elif kind == "pad":
                number = sx.atom(child, 1, "") or ""
                ptype = sx.atom(child, 2, "smd") or "smd"
                shape = sx.atom(child, 3, "rect") or "rect"
                pat = sx.child(child, "at")
                px = sx.to_float(sx.atom(pat, 1)) if pat else 0.0
                py = sx.to_float(sx.atom(pat, 2)) if pat else 0.0
                pang = sx.to_float(sx.atom(pat, 3)) if pat else 0.0
                psize = sx.child(child, "size")
                pw = sx.to_float(sx.atom(psize, 1), 1.0) if psize else 1.0
                ph = sx.to_float(sx.atom(psize, 2), pw) if psize else pw
                raw_layers = [
                    str(x) for x in (sx.child(child, "layers") or [])[1:] if isinstance(x, str)
                ]
                pad_layers = _expand_pad_layers(raw_layers) or [layer]
                drill, drill_offset = _parse_drill(sx.child(child, "drill"))
                rr = sx.child(child, "roundrect_rratio")
                ratio = sx.to_float(sx.atom(rr, 1), 0.25) if rr else 0.0
                pad_obj = {
                    "number": number,
                    "type": ptype,
                    "shape": shape,
                    "x": round(px, 4),
                    "y": round(py, 4),
                    "angle": pang,
                    "w": pw,
                    "h": ph,
                    "layers": pad_layers,
                    "drill": drill,
                    "roundrectRatio": ratio,
                }
                polys = _pad_copper_polygons(child, shape, pw, ph, None, drill_offset)
                if polys:
                    pad_obj["polygons"] = [_round_poly(poly) for poly in polys]
                    ext = max((max(abs(x), abs(y)) for poly in polys for x, y in poly), default=0.0)
                    pw = ph = max(pw, ph, 2 * ext)
                pads.append(pad_obj)
                rad = math.radians(pang)
                ca = abs(math.cos(rad))
                sa = abs(math.sin(rad))
                hw = (pw * ca + ph * sa) / 2
                hh = (pw * sa + ph * ca) / 2
                bbox_points.extend(
                    [(px - hw, py - hh), (px + hw, py + hh)]
                )
            elif kind in ("gr_line", "gr_rect", "gr_circle", "gr_arc", "gr_poly", "gr_curve"):
                layer_name = sx.atom(sx.child(child, "layer"), 1, "Edge.Cuts") or "Edge.Cuts"
                width, stype = _parse_stroke(child)
                uid = f"{fp_obj['id']}:g{g_idx}"
                g_idx += 1
                pts: list[tuple[float, float]] = []
                fill = False
                if kind == "gr_line":
                    pts = [sx.xy(sx.child(child, "start")), sx.xy(sx.child(child, "end"))]
                elif kind == "gr_rect":
                    s = sx.xy(sx.child(child, "start"))
                    e = sx.xy(sx.child(child, "end"))
                    pts = [(s[0], s[1]), (e[0], s[1]), (e[0], e[1]), (s[0], e[1]), (s[0], s[1])]
                    fill = _fill_enabled(child)
                elif kind == "gr_circle":
                    c = sx.xy(sx.child(child, "center"))
                    e = sx.xy(sx.child(child, "end"))
                    r = math.hypot(e[0] - c[0], e[1] - c[1])
                    pts = _adaptive_circle_points(c[0], c[1], r)
                    fill = _fill_enabled(child)
                elif kind == "gr_arc":
                    pts = _arc_pts_from_node(child)
                elif kind == "gr_curve":
                    pts = _bezier_points(_pts(child))
                elif kind == "gr_poly":
                    local = _pts(child)
                    pts = local + ([local[0]] if local else [])
                    fill = _fill_enabled(child)
                if pts:
                    graphics.append(
                        {
                            "id": uid,
                            "kind": "polyline",
                            "layer": layer_name,
                            "points": [[round(x, 4), round(y, 4)] for x, y in pts],
                            "width": round(width, 4),
                            "strokeType": stype,
                            "fill": fill,
                            "net": None,
                            "footprint": fp_obj["id"],
                        }
                    )
                    bbox_points.extend(pts)

        props = {p.get("name", ""): p.get("value", "") for p in _property_fields(root)}
        layers = sorted(
            {
                *[g["layer"] for g in graphics],
                *[t["layer"] for t in texts],
                *[l for pad in pads for l in pad["layers"]],
            }
        )
        return {
            "library": library,
            "name": name,
            "description": description,
            "tags": tags,
            "layer": layer,
            "attributes": attributes,
            "properties": props,
            "graphics": graphics,
            "texts": texts,
            "pads": pads,
            "padCount": len(pads),
            "layers": layers,
            "extent": _extent_from_points(bbox_points, 3.0),
            "modelRefs": parse_model_refs(root),
            "embeddedFiles": parse_embedded_files(root),
        }

    return _cache_get(f"fppreview:{target}:{library}:{footprint}", signature, load)
