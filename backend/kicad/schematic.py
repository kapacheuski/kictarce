"""KiCad 10 schematic parsing and scene geometry extraction."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import sexpr as sx

PAPER_SIZES_MM = {
    "A4": (297.0, 210.0),
    "A3": (420.0, 297.0),
    "A2": (594.0, 420.0),
    "A1": (841.0, 594.0),
    "A0": (1189.0, 841.0),
    "A5": (210.0, 148.0),
    "A": (279.4, 215.9),
    "B": (431.8, 279.4),
    "C": (558.8, 431.8),
    "D": (863.6, 558.8),
    "E": (1117.6, 863.6),
    "USLetter": (279.4, 215.9),
    "USLegal": (355.6, 215.9),
}


# --- library symbols ------------------------------------------------------


@dataclass
class LibPin:
    number: str
    name: str
    kind: str
    x: float
    y: float
    angle: float
    length: float
    hidden: bool = False
    name_hidden: bool = False
    number_hidden: bool = False
    # KiCad graphic pin shape: line, inverted, clock, inverted_clock,
    # input_low, clock_low, output_low, edge_clock_high, non_logic.
    shape: str = "line"
    # Alternate pin functions: name -> (electrical type, graphic shape).
    alternates: dict[str, tuple[str, str]] = field(default_factory=dict)


@dataclass
class LibShape:
    kind: str  # polyline, rect, circle, arc, text
    points: list[tuple[float, float]] = field(default_factory=list)
    x: float = 0.0
    y: float = 0.0
    radius: float = 0.0
    width: float = 0.0
    stroke_type: str = "default"
    fill: str = "none"  # none | outline | background
    text: str = ""
    font_size: float = 1.27
    justify: str = ""
    angle: float = 0.0


@dataclass
class LibSubSymbol:
    unit: int
    body_style: int
    shapes: list[LibShape] = field(default_factory=list)
    pins: list[LibPin] = field(default_factory=list)
    # KiCad 7+ ``(unit_name "...")`` inside the unit's sub-symbol.
    unit_name: str = ""


@dataclass
class LibSymbol:
    name: str
    power_global: bool = False
    pin_names_hidden: bool = False
    pin_numbers_hidden: bool = False
    # None = not set in the file (KiCad default 0.508 mm, or inherited).
    pin_name_offset: float | None = None
    sub_symbols: list[LibSubSymbol] = field(default_factory=list)
    properties: dict[str, str] = field(default_factory=dict)


def _parse_font_size(node: list | None, default: float = 1.27) -> float:
    if not node:
        return default
    effects = sx.child(node, "effects")
    if effects:
        font = sx.child(effects, "font")
        if font:
            size = sx.child(font, "size")
            if size:
                return sx.to_float(sx.atom(size, 1), default)
    return default


def _parse_justify(node: list | None) -> str:
    if not node:
        return ""
    effects = sx.child(node, "effects")
    if not effects:
        return ""
    justify = sx.child(effects, "justify")
    if not justify:
        return ""
    return " ".join(str(x) for x in justify[1:] if isinstance(x, str))


def _parse_hidden(node: list) -> bool:
    effects = sx.child(node, "effects")
    if effects and sx.flag_value(effects, "hide"):
        return True
    return sx.flag_value(node, "hide")


def _fill_type(node: list) -> str:
    fill = sx.child(node, "fill")
    if not fill:
        return "none"
    t = sx.child(fill, "type")
    if t:
        return sx.atom(t, 1, "none") or "none"
    return "none"


def _stroke(node: list) -> tuple[float, str]:
    stroke = sx.child(node, "stroke")
    if not stroke:
        return 0.0, "default"
    width = sx.to_float(sx.atom(sx.child(stroke, "width"), 1))
    stype = sx.atom(sx.child(stroke, "type"), 1, "default") or "default"
    return width, stype


# Kept under the historical name; pcb.py imports it from here.
_arc_points = sx.arc_points


def _parse_graphic(node: list) -> list[LibShape]:
    kind = node[0]
    shapes: list[LibShape] = []
    width, stroke_type = _stroke(node)
    if kind == "polyline":
        pts = sx.points_from_pts(node)
        if pts:
            shapes.append(
                LibShape("polyline", points=pts, width=width, stroke_type=stroke_type, fill=_fill_type(node))
            )
    elif kind == "rectangle":
        start = sx.child(node, "start")
        end = sx.child(node, "end")
        if start and end:
            x1, y1 = sx.xy(start)
            x2, y2 = sx.xy(end)
            shapes.append(
                LibShape(
                    "polyline",
                    points=[(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)],
                    width=width,
                    stroke_type=stroke_type,
                    fill=_fill_type(node),
                )
            )
    elif kind == "circle":
        center = sx.xy(sx.child(node, "center"))
        radius_node = sx.child(node, "radius")
        if radius_node:
            radius = sx.to_float(sx.atom(radius_node, 1))
        else:
            end = sx.xy(sx.child(node, "end"))
            radius = math.hypot(end[0] - center[0], end[1] - center[1])
        shapes.append(
            LibShape(
                "circle",
                x=center[0],
                y=center[1],
                radius=radius,
                width=width,
                stroke_type=stroke_type,
                fill=_fill_type(node),
            )
        )
    elif kind == "arc":
        start = sx.xy(sx.child(node, "start"))
        mid = sx.xy(sx.child(node, "mid"))
        end = sx.xy(sx.child(node, "end"))
        shapes.append(
            LibShape(
                "polyline",
                points=_arc_points(start, mid, end),
                width=width,
                stroke_type=stroke_type,
                fill="none",
            )
        )
    elif kind == "bezier":
        pts = sx.points_from_pts(node)
        if len(pts) == 4:
            # Cubic Bezier sampled for display.
            p0, p1, p2, p3 = pts
            sampled = []
            for i in range(17):
                t = i / 16
                mt = 1 - t
                sampled.append(
                    (
                        mt**3 * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t**3 * p3[0],
                        mt**3 * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t**3 * p3[1],
                    )
                )
            shapes.append(LibShape("polyline", points=sampled, width=width, stroke_type=stroke_type))
    elif kind == "text":
        text = sx.atom(node, 1, "") or ""
        at = sx.child(node, "at")
        if at:
            x = sx.to_float(sx.atom(at, 1))
            y = sx.to_float(sx.atom(at, 2))
            # Symbol-library graphic text stores its angle in tenths of a
            # degree (unlike properties, pins and placed symbols).
            ang = sx.to_float(sx.atom(at, 3)) / 10.0
        else:
            x = y = ang = 0.0
        shapes.append(
            LibShape(
                "text",
                x=x,
                y=y,
                text=text,
                angle=ang,
                font_size=_parse_font_size(node),
                justify=_parse_justify(node),
            )
        )
    return shapes


def _parse_lib_pin(node: list) -> LibPin:
    kind = sx.atom(node, 1, "passive") or "passive"
    shape = sx.atom(node, 2, "line") or "line"
    if shape.startswith("(") or shape == "hide":
        shape = "line"
    at = sx.child(node, "at")
    x = sx.to_float(sx.atom(at, 1))
    y = sx.to_float(sx.atom(at, 2))
    angle = sx.to_float(sx.atom(at, 3))
    length = sx.to_float(sx.atom(sx.child(node, "length"), 1))
    name_node = sx.child(node, "name")
    number_node = sx.child(node, "number")
    name = sx.atom(name_node, 1, "") or ""
    number = sx.atom(number_node, 1, "") or ""
    hidden = sx.flag_value(node, "hide") or (bool(sx.child(node, "effects")) and sx.flag_value(sx.child(node, "effects"), "hide"))
    name_hidden = _parse_hidden(name_node) if name_node else False
    number_hidden = _parse_hidden(number_node) if number_node else False
    alternates: dict[str, tuple[str, str]] = {}
    for alt in sx.child_all(node, "alternate"):
        alt_name = sx.atom(alt, 1, "") or ""
        if alt_name:
            alternates[alt_name] = (sx.atom(alt, 2, kind) or kind, sx.atom(alt, 3, shape) or shape)
    return LibPin(
        number=number,
        name=name,
        kind=kind,
        x=x,
        y=y,
        angle=angle,
        length=length,
        hidden=hidden,
        name_hidden=name_hidden,
        number_hidden=number_hidden,
        shape=shape,
        alternates=alternates,
    )


def parse_lib_symbol(node: list) -> LibSymbol:
    name = sx.atom(node, 1, "") or ""
    power_global = bool(sx.child(node, "power"))
    pin_names = sx.child(node, "pin_names")
    pin_names_hidden = sx.flag_value(pin_names, "hide") if pin_names else False
    offset_node = sx.child(pin_names, "offset") if pin_names else None
    pin_name_offset = sx.to_float(sx.atom(offset_node, 1)) if offset_node else None
    pin_numbers = sx.child(node, "pin_numbers")
    pin_numbers_hidden = sx.flag_value(pin_numbers, "hide") if pin_numbers else False
    props = sx.prop_map(node)
    sub_symbols: list[LibSubSymbol] = []
    base_name = name.split(":")[-1]
    for sub in sx.child_all(node, "symbol"):
        sub_name = sx.atom(sub, 1, "") or ""
        unit = 0
        style = 1
        # Name pattern is "<base>_<unit>_<bodystyle>".
        suffix = sub_name
        if suffix.startswith(base_name + "_"):
            suffix = suffix[len(base_name) + 1 :]
        parts = suffix.split("_")
        if len(parts) >= 2:
            try:
                unit = int(parts[-2])
                style = int(parts[-1])
            except ValueError:
                pass
        parsed = LibSubSymbol(unit=unit, body_style=style)
        parsed.unit_name = sx.atom(sx.child(sub, "unit_name"), 1, "") or ""
        for child in sx.children(sub):
            ck = child[0]
            if ck == "pin":
                parsed.pins.append(_parse_lib_pin(child))
            elif ck in ("polyline", "rectangle", "circle", "arc", "bezier", "text"):
                parsed.shapes.extend(_parse_graphic(child))
        sub_symbols.append(parsed)
    return LibSymbol(
        name=name,
        power_global=power_global,
        pin_names_hidden=pin_names_hidden,
        pin_numbers_hidden=pin_numbers_hidden,
        pin_name_offset=pin_name_offset,
        sub_symbols=sub_symbols,
        properties=props,
    )


# --- schematic file model -------------------------------------------------


@dataclass
class PlacedSymbol:
    uuid: str
    lib_id: str
    x: float
    y: float
    angle: float
    mirror: str | None
    unit: int
    body_style: int
    dnp: bool
    in_bom: bool
    on_board: bool
    properties: dict[str, dict[str, Any]]
    instances: dict[str, dict[str, Any]]  # path -> {reference, unit}
    raw: list
    # Selected alternate pin function per pin number: (pin "1" (alternate "X")).
    pin_alternates: dict[str, str] = field(default_factory=dict)


@dataclass
class WireItem:
    uuid: str
    kind: str  # wire | bus
    points: list[tuple[float, float]]
    width: float
    stroke_type: str
    net: int | None = None
    net_name: str | None = None


@dataclass
class LabelItem:
    uuid: str
    kind: str  # local | global | hierarchical
    text: str
    x: float
    y: float
    angle: float
    shape: str
    font_size: float
    justify: str
    hidden: bool
    net: int | None = None
    net_name: str | None = None


@dataclass
class SheetPin:
    name: str
    kind: str
    x: float
    y: float
    angle: float
    uuid: str
    net: int | None = None
    net_name: str | None = None


@dataclass
class SheetBlock:
    uuid: str
    name: str
    file: str
    x: float
    y: float
    width: float
    height: float
    stroke_width: float
    fill_color: tuple[float, float, float, float] | None
    pins: list[SheetPin]
    page: str = ""
    raw: list = field(default_factory=list)


@dataclass
class SheetFileData:
    path: Path
    uuid: str
    paper: str
    paper_size: tuple[float, float]
    title_block: dict[str, str]
    lib_symbols: dict[str, LibSymbol]
    symbols: list[PlacedSymbol]
    wires: list[WireItem]
    junctions: list[dict[str, Any]]
    labels: list[LabelItem]
    sheets: list[SheetBlock]
    no_connects: list[dict[str, Any]]
    texts: list[dict[str, Any]]
    polylines: list[dict[str, Any]]
    raw: list
    # (bus_entry (at x y) (size dx dy)): {uuid, x, y, dx, dy, width}; the
    # entry runs from (x, y) to (x + dx, y + dy).
    bus_entries: list[dict[str, Any]] = field(default_factory=list)
    # (bus_alias "NAME" (members "A" "B" ...)): NAME -> members.
    bus_aliases: dict[str, list[str]] = field(default_factory=dict)


def _parse_placed_symbol(node: list) -> PlacedSymbol:
    at = sx.child(node, "at")
    x = sx.to_float(sx.atom(at, 1))
    y = sx.to_float(sx.atom(at, 2))
    angle = sx.to_float(sx.atom(at, 3))
    mirror = None
    m = sx.child(node, "mirror")
    if m:
        mirror = sx.atom(m, 1, "") or None
    props: dict[str, dict[str, Any]] = {}
    for p in sx.child_all(node, "property"):
        pname = sx.atom(p, 1, "") or ""
        pval = sx.atom(p, 2, "") or ""
        pat = sx.child(p, "at")
        props[pname] = {
            "value": pval,
            "x": sx.to_float(sx.atom(pat, 1)),
            "y": sx.to_float(sx.atom(pat, 2)),
            "angle": sx.to_float(sx.atom(pat, 3)),
            "hidden": _parse_hidden(p),
            "font_size": _parse_font_size(p),
            "justify": _parse_justify(p),
            "show_name": sx.flag_value(p, "show_name"),
        }
    instances: dict[str, dict[str, Any]] = {}
    inst_node = sx.child(node, "instances")
    if inst_node:
        for project in sx.child_all(inst_node, "project"):
            for path_node in sx.child_all(project, "path"):
                ipath = sx.atom(path_node, 1, "") or ""
                ref = sx.atom(sx.child(path_node, "reference"), 1, "") or ""
                unit = int(sx.to_float(sx.atom(sx.child(path_node, "unit"), 1), 1))
                instances[ipath] = {"reference": ref, "unit": unit}
    pin_alternates: dict[str, str] = {}
    for pin_node in sx.child_all(node, "pin"):
        number = sx.atom(pin_node, 1, "") or ""
        alt = sx.atom(sx.child(pin_node, "alternate"), 1, "") or ""
        if number and alt:
            pin_alternates[number] = alt
    return PlacedSymbol(
        uuid=sx.atom(sx.child(node, "uuid"), 1, "") or "",
        lib_id=sx.atom(sx.child(node, "lib_id"), 1, "") or "",
        x=x,
        y=y,
        angle=angle,
        mirror=mirror,
        unit=int(sx.to_float(sx.atom(sx.child(node, "unit"), 1), 1)),
        body_style=int(sx.to_float(sx.atom(sx.child(node, "body_style"), 1), 1)),
        dnp=sx.flag_value(node, "dnp"),
        in_bom=sx.flag_value(node, "in_bom", True),
        on_board=sx.flag_value(node, "on_board", True),
        properties=props,
        instances=instances,
        raw=node,
        pin_alternates=pin_alternates,
    )


def _parse_wire(node: list, kind: str) -> WireItem:
    width, stype = _stroke(node)
    return WireItem(
        uuid=sx.atom(sx.child(node, "uuid"), 1, "") or "",
        kind=kind,
        points=sx.points_from_pts(node),
        width=width,
        stroke_type=stype,
    )


def _parse_label(node: list, kind: str) -> LabelItem:
    at = sx.child(node, "at")
    return LabelItem(
        uuid=sx.atom(sx.child(node, "uuid"), 1, "") or "",
        kind=kind,
        text=sx.atom(node, 1, "") or "",
        x=sx.to_float(sx.atom(at, 1)),
        y=sx.to_float(sx.atom(at, 2)),
        angle=sx.to_float(sx.atom(at, 3)),
        shape=sx.atom(sx.child(node, "shape"), 1, "") or "",
        font_size=_parse_font_size(node, 1.27),
        justify=_parse_justify(node),
        hidden=_parse_hidden(node),
    )


def _parse_sheet_block(node: list) -> SheetBlock:
    at = sx.child(node, "at")
    size = sx.child(node, "size")
    x = sx.to_float(sx.atom(at, 1))
    y = sx.to_float(sx.atom(at, 2))
    w = sx.to_float(sx.atom(size, 1))
    h = sx.to_float(sx.atom(size, 2))
    props = sx.prop_map(node)
    width, _ = _stroke(node)
    fill_color = None
    fill = sx.child(node, "fill")
    if fill:
        color = sx.child(fill, "color")
        if color and len(color) >= 5:
            fill_color = tuple(sx.to_float(sx.atom(color, i)) for i in range(1, 5))  # type: ignore[assignment]
    pins: list[SheetPin] = []
    for p in sx.child_all(node, "pin"):
        pat = sx.child(p, "at")
        pins.append(
            SheetPin(
                name=sx.atom(p, 1, "") or "",
                kind=sx.atom(p, 2, "passive") or "passive",
                x=sx.to_float(sx.atom(pat, 1)),
                y=sx.to_float(sx.atom(pat, 2)),
                angle=sx.to_float(sx.atom(pat, 3)),
                uuid=sx.atom(sx.child(p, "uuid"), 1, "") or "",
            )
        )
    # Page number from instances/path/page (value lives inside sheet block).
    page = ""
    instances = sx.child(node, "instances")
    paths: list[list] = []
    if instances:
        for project in sx.child_all(instances, "project"):
            paths.extend(sx.child_all(project, "path"))
    for path_node in paths:
        page_node = sx.child(path_node, "page")
        if page_node:
            page = sx.atom(page_node, 1, "") or ""
            break
    return SheetBlock(
        uuid=sx.atom(sx.child(node, "uuid"), 1, "") or "",
        name=props.get("Sheetname", ""),
        file=props.get("Sheetfile", ""),
        x=x,
        y=y,
        width=w,
        height=h,
        stroke_width=width,
        fill_color=fill_color,
        pins=pins,
        page=page,
        raw=node,
    )


def _parse_text_box(node: list) -> tuple[dict[str, Any], dict[str, Any] | None] | None:
    """Top-level schematic text_box -> (text item, border polyline or None)."""
    uid = sx.atom(sx.child(node, "uuid"), 1, "") or ""
    at = sx.child(node, "at")
    size = sx.child(node, "size")
    angle = 0.0
    if at is not None:
        x = sx.to_float(sx.atom(at, 1))
        y = sx.to_float(sx.atom(at, 2))
        angle = sx.to_float(sx.atom(at, 3))
        w = sx.to_float(sx.atom(size, 1))
        h = sx.to_float(sx.atom(size, 2))
    else:
        start = sx.child(node, "start")
        end = sx.child(node, "end")
        if not start or not end:
            return None
        x, y = sx.xy(start)
        ex, ey = sx.xy(end)
        w, h = ex - x, ey - y
    if w < 0:
        x, w = x + w, -w
    if h < 0:
        y, h = y + h, -h
    font_size = _parse_font_size(node)
    margins = sx.child(node, "margins")
    margin_l = sx.to_float(sx.atom(margins, 1), font_size * 0.75) if margins else font_size * 0.75
    margin_t = sx.to_float(sx.atom(margins, 2), font_size * 0.75) if margins else font_size * 0.75
    vertical = abs(angle % 180 - 90) < 1e-6
    if vertical:
        # Vertical text reads bottom-to-top, starting at the bottom-left.
        tx, ty = x + margin_t, y + h - margin_l
    else:
        tx, ty = x + margin_l, y + margin_t
    justify = _parse_justify(node) or "left top"
    if "top" not in justify and "bottom" not in justify:
        justify = f"{justify} top".strip()
    text_item = {
        "uuid": uid,
        "text": sx.atom(node, 1, "") or "",
        "x": tx,
        "y": ty,
        "angle": angle,
        "font_size": font_size,
        "justify": justify,
        "hidden": _parse_hidden(node),
        "color": sx.child(node, "color"),
    }
    width, stype = _stroke(node)
    border = None
    if width >= 0 and stype != "none":
        border = {
            "uuid": f"{uid}:border" if uid else "",
            "points": [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)],
            "width": width,
            "stroke_type": stype,
            "fill": _fill_type(node),
        }
    return text_item, border


def parse_schematic_file(path: Path) -> SheetFileData:
    text = path.read_text(encoding="utf-8")
    root = sx.parse_one(text)
    if root[0] != "kicad_sch":
        raise ValueError(f"{path}: not a KiCad schematic")
    uuid = sx.atom(sx.child(root, "uuid"), 1, "") or ""

    paper_node = sx.child(root, "paper")
    paper = sx.atom(paper_node, 1, "A4") or "A4"
    paper_size = PAPER_SIZES_MM.get(paper, PAPER_SIZES_MM["A4"])
    if paper_node and len(paper_node) >= 3 and isinstance(paper_node[1], str):
        # Custom paper: (paper "User" 431.8 279.4)
        try:
            paper_size = (float(paper_node[-2]), float(paper_node[-1]))
        except (ValueError, TypeError):
            pass
    if paper_node and paper != "User" and "portrait" in paper_node[2:]:
        paper_size = (paper_size[1], paper_size[0])

    title_block: dict[str, str] = {}
    tb = sx.child(root, "title_block")
    if tb:
        for key in ("title", "date", "rev", "company", "comment"):
            if key == "comment":
                comments = sx.child_all(tb, "comment")
                title_block["comments"] = "; ".join(
                    sx.atom(c, 2, "") or "" for c in comments if sx.atom(c, 2, "")
                )
            else:
                title_block[key] = sx.atom(sx.child(tb, key), 1, "") or ""

    lib_symbols: dict[str, LibSymbol] = {}
    libs_node = sx.child(root, "lib_symbols")
    if libs_node:
        for sym_node in sx.child_all(libs_node, "symbol"):
            lib = parse_lib_symbol(sym_node)
            lib_symbols[lib.name] = lib

    symbols: list[PlacedSymbol] = []
    wires: list[WireItem] = []
    junctions: list[dict[str, Any]] = []
    labels: list[LabelItem] = []
    sheets: list[SheetBlock] = []
    no_connects: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []
    polylines: list[dict[str, Any]] = []
    bus_entries: list[dict[str, Any]] = []
    bus_aliases: dict[str, list[str]] = {}

    for node in sx.children(root):
        key = node[0]
        if key == "symbol":
            symbols.append(_parse_placed_symbol(node))
        elif key in ("wire", "bus"):
            wires.append(_parse_wire(node, key))
        elif key == "junction":
            at = sx.child(node, "at")
            junctions.append(
                {
                    "uuid": sx.atom(sx.child(node, "uuid"), 1, "") or "",
                    "x": sx.to_float(sx.atom(at, 1)),
                    "y": sx.to_float(sx.atom(at, 2)),
                    "diameter": sx.to_float(sx.atom(sx.child(node, "diameter"), 1)),
                    "color": sx.child(node, "color"),
                }
            )
        elif key == "label":
            labels.append(_parse_label(node, "local"))
        elif key == "global_label":
            labels.append(_parse_label(node, "global"))
        elif key == "hierarchical_label":
            labels.append(_parse_label(node, "hierarchical"))
        elif key == "sheet":
            sheets.append(_parse_sheet_block(node))
        elif key == "no_connect":
            at = sx.child(node, "at")
            no_connects.append(
                {
                    "uuid": sx.atom(sx.child(node, "uuid"), 1, "") or "",
                    "x": sx.to_float(sx.atom(at, 1)),
                    "y": sx.to_float(sx.atom(at, 2)),
                }
            )
        elif key == "text":
            at = sx.child(node, "at")
            texts.append(
                {
                    "uuid": sx.atom(sx.child(node, "uuid"), 1, "") or "",
                    "text": sx.atom(node, 1, "") or "",
                    "x": sx.to_float(sx.atom(at, 1)),
                    "y": sx.to_float(sx.atom(at, 2)),
                    "angle": sx.to_float(sx.atom(at, 3)),
                    "font_size": _parse_font_size(node),
                    "justify": _parse_justify(node),
                    "hidden": _parse_hidden(node),
                    "color": sx.child(node, "color"),
                }
            )
        elif key == "bus_entry":
            at = sx.child(node, "at")
            size = sx.child(node, "size")
            width, _ = _stroke(node)
            bus_entries.append(
                {
                    "uuid": sx.atom(sx.child(node, "uuid"), 1, "") or "",
                    "x": sx.to_float(sx.atom(at, 1)),
                    "y": sx.to_float(sx.atom(at, 2)),
                    "dx": sx.to_float(sx.atom(size, 1)),
                    "dy": sx.to_float(sx.atom(size, 2)),
                    "width": width,
                }
            )
        elif key == "bus_alias":
            alias = sx.atom(node, 1, "") or ""
            members_node = sx.child(node, "members")
            if alias:
                bus_aliases[alias] = (
                    [str(m) for m in members_node[1:] if isinstance(m, str)] if members_node else []
                )
        elif key == "text_box":
            box = _parse_text_box(node)
            if box is not None:
                text_item, border = box
                texts.append(text_item)
                if border is not None:
                    polylines.append(border)
        elif key == "polyline":
            width, stype = _stroke(node)
            polylines.append(
                {
                    "uuid": sx.atom(sx.child(node, "uuid"), 1, "") or "",
                    "points": sx.points_from_pts(node),
                    "width": width,
                    "stroke_type": stype,
                    "fill": _fill_type(node),
                }
            )
        elif key == "rectangle":
            start = sx.child(node, "start")
            end = sx.child(node, "end")
            if start and end:
                x1, y1 = sx.xy(start)
                x2, y2 = sx.xy(end)
                width, stype = _stroke(node)
                polylines.append(
                    {
                        "uuid": sx.atom(sx.child(node, "uuid"), 1, "") or "",
                        "points": [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)],
                        "width": width,
                        "stroke_type": stype,
                        "fill": _fill_type(node),
                    }
                )

    return SheetFileData(
        path=path,
        uuid=uuid,
        paper=paper,
        paper_size=paper_size,
        title_block=title_block,
        lib_symbols=lib_symbols,
        symbols=symbols,
        wires=wires,
        junctions=junctions,
        labels=labels,
        sheets=sheets,
        no_connects=no_connects,
        texts=texts,
        polylines=polylines,
        raw=root,
        bus_entries=bus_entries,
        bus_aliases=bus_aliases,
    )


# --- geometry / symbol instance resolution --------------------------------


def transform_point(
    lx: float, ly: float, sx: float, sy: float, angle: float, mirror: str | None
) -> tuple[float, float]:
    """Transform library coordinates (Y up) to schematic coordinates (Y down).

    Rotation happens in library space, then Y is flipped for the page, and
    mirroring is applied in schematic/screen coordinates (KiCad's mirror flags
    reflect the already-rotated symbol on the page).
    """
    rad = math.radians(angle)
    c = math.cos(rad)
    s = math.sin(rad)
    rx = lx * c - ly * s
    ry = lx * s + ly * c
    dx = rx
    dy = -ry
    if mirror == "x":
        dy = -dy
    elif mirror == "y":
        dx = -dx
    return sx + dx, sy + dy


def pin_geometry(pin: LibPin, symbol: PlacedSymbol) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return (connection point, body-end point) in schematic coordinates."""
    rad = math.radians(pin.angle)
    ex = pin.x + pin.length * math.cos(rad)
    ey = pin.y + pin.length * math.sin(rad)
    p1 = transform_point(pin.x, pin.y, symbol.x, symbol.y, symbol.angle, symbol.mirror)
    p2 = transform_point(ex, ey, symbol.x, symbol.y, symbol.angle, symbol.mirror)
    return p1, p2


def symbol_instance_info(symbol: PlacedSymbol, instance_path: str) -> dict[str, Any]:
    inst = symbol.instances.get(instance_path)
    if inst is None and symbol.instances:
        # Fallback: first instance entry.
        inst = next(iter(symbol.instances.values()))
    reference = inst.get("reference") if inst else symbol.properties.get("Reference", {}).get("value", "")
    return {"reference": reference or "", "unit": inst.get("unit", symbol.unit) if inst else symbol.unit}


def selected_subsymbols(lib: LibSymbol, unit: int, body_style: int) -> list[LibSubSymbol]:
    out: list[LibSubSymbol] = []
    for sub in lib.sub_symbols:
        if sub.unit not in (0, unit):
            continue
        # body style 0 is common; 1 = normal; 2 = DeMorgan.
        if sub.body_style not in (0, body_style):
            continue
        out.append(sub)
    if not out:
        out = list(lib.sub_symbols)
    return out


def is_power_symbol(lib: LibSymbol | None) -> bool:
    return bool(lib and lib.power_global)


def is_pwr_flag(symbol: PlacedSymbol, lib: LibSymbol | None) -> bool:
    value = symbol.properties.get("Value", {}).get("value", "")
    return value == "PWR_FLAG" or symbol.lib_id.endswith("PWR_FLAG")
