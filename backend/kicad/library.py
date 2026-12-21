"""KiCad symbol and footprint library indexing and preview extraction."""

from __future__ import annotations

import math
import os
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

_CACHE: dict[str, tuple[tuple, Any]] = {}


def _cache_get(key: str, signature: tuple, loader):
    cached = _CACHE.get(key)
    if cached is not None and cached[0] == signature:
        return cached[1]
    value = loader()
    _CACHE[key] = (signature, value)
    if len(_CACHE) > 512:
        # Keep the cache bounded for long-running servers.
        for old_key in list(_CACHE.keys())[:128]:
            _CACHE.pop(old_key, None)
    return value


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


def _shared_library_roots(roots: list[Path]) -> tuple[Path | None, Path | None]:
    """Return (uls_hwlib_root, kicad_current_lib) discovered under viewer roots."""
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


def resolve_library_uri(uri: str, project_dir: Path, roots: list[Path]) -> Path | None:
    if not uri:
        return None
    uls_hwlib, kicad_current_lib = _shared_library_roots(roots)
    replacements = {
        "${KIPRJMOD}": str(project_dir),
        "$(KIPRJMOD)": str(project_dir),
    }
    env_kicad = os.environ.get("KICAD_CURRENT_LIB")
    if env_kicad:
        replacements["${KICAD_CURRENT_LIB}"] = env_kicad
    elif kicad_current_lib:
        replacements["${KICAD_CURRENT_LIB}"] = str(kicad_current_lib)
    env_hwlib = os.environ.get("ULS_HWLIB")
    if env_hwlib:
        replacements["${ULS_HWLIB}"] = env_hwlib
    elif uls_hwlib:
        replacements["${ULS_HWLIB}"] = str(uls_hwlib)
    for key, value in replacements.items():
        uri = uri.replace(key, value)
    env_symbol_dir = os.environ.get("KICAD10_SYMBOL_DIR") or os.environ.get("KICAD_SYMBOL_DIR")
    if "${KICAD10_SYMBOL_DIR}" in uri:
        uri = uri.replace("${KICAD10_SYMBOL_DIR}", env_symbol_dir or "/usr/share/kicad/symbols")
    if "${KICAD_SYMBOL_DIR}" in uri:
        uri = uri.replace("${KICAD_SYMBOL_DIR}", env_symbol_dir or "/usr/share/kicad/symbols")
    if "${" in uri:
        return None
    path = Path(uri).expanduser()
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


def _symbol_library_target(project_dir: Path, roots: list[Path], library: str) -> tuple[Path, str]:
    entries = parse_library_table(project_dir / "sym-lib-table")
    for entry in entries:
        if entry["name"] != library:
            continue
        resolved = _resolve_symbol_target(resolve_library_uri(entry["uri"], project_dir, roots))
        if resolved is not None:
            return resolved
        raise FileNotFoundError(f"Symbol library not found: {entry['uri']}")
    raise KeyError(library)


def _footprint_library_target(project_dir: Path, roots: list[Path], library: str) -> Path:
    entries = parse_library_table(project_dir / "fp-lib-table")
    for entry in entries:
        if entry["name"] != library:
            continue
        resolved = _resolve_footprint_target(resolve_library_uri(entry["uri"], project_dir, roots))
        if resolved is not None:
            return resolved[0]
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
    }


def library_index(project_dir: Path, roots: list[Path]) -> dict[str, Any]:
    symbol_libraries: list[dict[str, Any]] = []
    for entry in parse_library_table(project_dir / "sym-lib-table"):
        target = _resolve_symbol_target(resolve_library_uri(entry["uri"], project_dir, roots))
        if target is None:
            continue
        path, fmt = target
        if fmt == "file":
            # Parsing a whole .kicad_sym just to count symbols is expensive;
            # cache the count per file (path, mtime, size).
            count = _cache_get(
                f"symcount:{path}",
                _file_signature(path),
                lambda path=path: len(_load_symbol_nodes_file(path)),
            )
        else:
            count = len(list(path.glob("*.kicad_sym")))
        symbol_libraries.append(
            {
                "name": entry["name"],
                "kind": "symbol",
                "description": entry.get("descr", ""),
                "format": fmt,
                "symbolCount": count,
                "available": True,
            }
        )

    footprint_libraries: list[dict[str, Any]] = []
    for entry in parse_library_table(project_dir / "fp-lib-table"):
        target = _resolve_footprint_target(resolve_library_uri(entry["uri"], project_dir, roots))
        if target is None:
            continue
        path, fmt = target
        footprint_libraries.append(
            {
                "name": entry["name"],
                "kind": "footprint",
                "description": entry.get("descr", ""),
                "format": fmt,
                "footprintCount": len(list(path.glob("*.kicad_mod"))),
                "available": True,
            }
        )

    symbol_libraries.sort(key=lambda x: x["name"].lower())
    footprint_libraries.sort(key=lambda x: x["name"].lower())
    return {
        "symbolLibraries": symbol_libraries,
        "footprintLibraries": footprint_libraries,
    }


def list_symbols(project_dir: Path, roots: list[Path], library: str) -> dict[str, Any]:
    target, fmt = _symbol_library_target(project_dir, roots, library)
    files = _symbol_files(target, fmt)
    signature = (
        (target, fmt),
        tuple(_file_signature(f) for f in files),
    )

    def load() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for file in files:
            try:
                nodes = _load_symbol_nodes_file(file)
            except Exception:
                continue
            for node in nodes:
                summary = _symbol_summary(node)
                if summary["name"]:
                    out.append(summary)
        out.sort(key=lambda x: x["name"].lower())
        return out

    symbols = _cache_get(f"symbols:{target}:{fmt}", signature, load)
    return {"library": library, "symbols": symbols}


def _find_symbol_node(target: Path, fmt: str, symbol: str) -> list:
    nodes: list[list] = []
    for file in _symbol_files(target, fmt):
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
                if not lib.pin_name_offset:
                    lib.pin_name_offset = base_lib.pin_name_offset
                lib.power_global = lib.power_global or base_lib.power_global
            except KeyError:
                pass

        shapes: list[dict[str, Any]] = []
        pins: list[dict[str, Any]] = []
        bbox_points: list[tuple[float, float]] = []
        for sub in selected_subsymbols(lib, 1, 1):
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

        fields = _property_fields(node)
        for field in fields:
            if not field["hidden"] and field["name"] not in ("Footprint", "Datasheet", "Description"):
                bbox_points.append((float(field["x"]), float(field["y"])))

        units = {sub.unit for sub in lib.sub_symbols if sub.unit > 0}
        properties = {k: v for k, v in lib.properties.items()}
        return {
            "library": library,
            "name": name,
            "properties": properties,
            "fields": fields,
            "shapes": shapes,
            "pins": pins,
            "pinCount": len(pins),
            "unitCount": len(units) or 1,
            "power": lib.power_global,
            "extent": _extent_from_points(bbox_points, 4.0),
        }

    return _cache_get(f"sympreview:{target}:{fmt}:{symbol}", signature, load)


def _footprint_files(target: Path) -> list[Path]:
    return sorted(target.glob("*.kicad_mod"))


def _footprint_summary(path: Path) -> dict[str, Any]:
    try:
        root = sx.parse_one(path.read_text(encoding="utf-8"))
    except Exception:
        root = []
    name = sx.atom(root, 1, "") if isinstance(root, list) else ""
    return {
        "name": name or path.stem,
        "description": sx.atom(sx.child(root, "descr"), 1, "") if isinstance(root, list) else "",
        "tags": sx.atom(sx.child(root, "tags"), 1, "") if isinstance(root, list) else "",
        "layer": sx.atom(sx.child(root, "layer"), 1, "F.Cu") if isinstance(root, list) else "F.Cu",
        "padCount": len(sx.child_all(root, "pad")) if isinstance(root, list) else 0,
    }


def list_footprints(project_dir: Path, roots: list[Path], library: str) -> dict[str, Any]:
    target = _footprint_library_target(project_dir, roots, library)
    files = _footprint_files(target)
    signature = (_dir_signature(target, "*.kicad_mod"),)

    def load() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for file in files:
            summary = _footprint_summary(file)
            if summary["name"]:
                out.append(summary)
        out.sort(key=lambda x: x["name"].lower())
        return out

    footprints = _cache_get(f"footprints:{target}", signature, load)
    return {"library": library, "footprints": footprints}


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
        }

    return _cache_get(f"fppreview:{target}:{footprint}", signature, load)
