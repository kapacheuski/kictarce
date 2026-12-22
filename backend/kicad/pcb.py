"""KiCad 10 PCB parsing and normalized PCB scene builder."""

from __future__ import annotations

import fnmatch
import math
from pathlib import Path
from typing import Any

from . import sexpr as sx
from .project import ProjectData
from .schematic import _arc_points
from .scene import _class_for_net

STD_LAYER_NAMES = {
    "F.Cu": "Top",
    "B.Cu": "Bottom",
    "F.SilkS": "Top Silkscreen",
    "B.SilkS": "Bottom Silkscreen",
    "F.Mask": "Top Solder Mask",
    "B.Mask": "Bottom Solder Mask",
    "F.Paste": "Top Solder Paste",
    "B.Paste": "Bottom Solder Paste",
    "F.Adhes": "Top Adhesive",
    "B.Adhes": "Bottom Adhesive",
    "F.CrtYd": "Top Courtyard",
    "B.CrtYd": "Bottom Courtyard",
    "F.Fab": "Top Fabrication",
    "B.Fab": "Bottom Fabrication",
    "Edge.Cuts": "Board Outline",
    "Margin": "Margin",
    "Dwgs.User": "User Drawings",
    "Cmts.User": "User Comments",
    "Eco1.User": "User Eco1",
    "Eco2.User": "User Eco2",
}

LAYER_GROUPS = {
    "F.Cu": "copper",
    "B.Cu": "copper",
    "F.SilkS": "silkscreen",
    "B.SilkS": "silkscreen",
    "F.Mask": "mask",
    "B.Mask": "mask",
    "F.Paste": "paste",
    "B.Paste": "paste",
    "F.Adhes": "adhesive",
    "B.Adhes": "adhesive",
    "F.CrtYd": "mechanical",
    "B.CrtYd": "mechanical",
    "Edge.Cuts": "mechanical",
    "Margin": "mechanical",
    "F.Fab": "fabrication",
    "B.Fab": "fabrication",
    "Dwgs.User": "documentation",
    "Cmts.User": "documentation",
    "Eco1.User": "documentation",
    "Eco2.User": "documentation",
}

LAYER_COLORS = {
    "F.Cu": "#d24b4b",
    "B.Cu": "#4d7fc4",
    "In1.Cu": "#2fa4a4",
    "In2.Cu": "#3ba55d",
    "In3.Cu": "#c97a2b",
    "In4.Cu": "#9b6bd6",
    "F.SilkS": "#ececec",
    "B.SilkS": "#ececec",
    "F.Mask": "#a66bc9",
    "B.Mask": "#6f8fb5",
    "F.Paste": "#a8a8a8",
    "B.Paste": "#8a8a8a",
    "F.Adhes": "#a6764d",
    "B.Adhes": "#8a6f57",
    "F.CrtYd": "#a99a66",
    "B.CrtYd": "#8f8668",
    "F.Fab": "#7f8c99",
    "B.Fab": "#6f7b86",
    "Edge.Cuts": "#f1df5d",
    "Margin": "#c66b9f",
    "Dwgs.User": "#8f98a6",
    "Cmts.User": "#8fa9cf",
    "Eco1.User": "#8aa678",
    "Eco2.User": "#a98fbe",
}

DEFAULT_VISIBLE_PREFIXES = ("F.Cu", "B.Cu", "In", "F.SilkS", "B.SilkS", "Edge.Cuts")


def _layer_order(name: str) -> float:
    if name == "B.Cu":
        return 10
    if name.startswith("In") and name.endswith(".Cu"):
        try:
            idx = int(name[2:-3])
            return max(11, 50 - idx * 8)
        except ValueError:
            return 20
    if name == "F.Cu":
        return 60
    if name == "B.SilkS":
        return 8
    if name == "F.SilkS":
        return 68
    if name == "B.Mask":
        return 6
    if name == "F.Mask":
        return 70
    if name == "B.Paste":
        return 7
    if name == "F.Paste":
        return 69
    if name == "B.Adhes":
        return 5
    if name == "F.Adhes":
        return 71
    if name == "B.CrtYd":
        return 58
    if name == "F.CrtYd":
        return 72
    if name == "B.Fab":
        return 56
    if name == "F.Fab":
        return 74
    if name == "Edge.Cuts":
        return 100
    if name == "Margin":
        return 101
    if name == "Dwgs.User":
        return 76
    if name == "Cmts.User":
        return 77
    if name == "Eco1.User":
        return 78
    if name == "Eco2.User":
        return 79
    return 80


def _layer_color(name: str) -> str:
    if name in LAYER_COLORS:
        return LAYER_COLORS[name]
    if name.startswith("In") and name.endswith(".Cu"):
        try:
            idx = int(name[2:-3])
            palette = ["#2fa4a4", "#3ba55d", "#c97a2b", "#9b6bd6", "#4aa3ff", "#c65fa8"]
            return palette[(idx - 1) % len(palette)]
        except ValueError:
            return "#888888"
    return "#9e9e9e"


def _layer_group(name: str) -> str:
    if name in LAYER_GROUPS:
        return LAYER_GROUPS[name]
    if name.endswith(".Cu"):
        return "copper"
    if name.endswith(".SilkS"):
        return "silkscreen"
    if name.endswith(".Mask"):
        return "mask"
    if name.endswith(".Paste"):
        return "paste"
    if name.endswith(".CrtYd"):
        return "mechanical"
    if name.endswith(".Fab"):
        return "fabrication"
    return "user"


def _default_visible(name: str) -> bool:
    if name in ("F.Cu", "B.Cu", "F.SilkS", "B.SilkS", "Edge.Cuts"):
        return True
    if name.startswith("In") and name.endswith(".Cu"):
        return True
    return False


def _layer_type(name: str) -> str:
    if name.endswith(".Cu"):
        return "copper"
    if "Mask" in name:
        return "mask"
    if "Paste" in name:
        return "paste"
    if "SilkS" in name:
        return "silkscreen"
    if "Fab" in name:
        return "fabrication"
    if "CrtYd" in name:
        return "courtyard"
    if name in ("Edge.Cuts", "Margin"):
        return "outline"
    return "user"


def _transform_fp(lx: float, ly: float, fx: float, fy: float, angle: float) -> tuple[float, float]:
    rad = math.radians(angle)
    c = math.cos(rad)
    s = math.sin(rad)
    return fx + lx * c + ly * s, fy - lx * s + ly * c


def _circle_points(cx: float, cy: float, r: float, segments: int = 24) -> list[tuple[float, float]]:
    return [(cx + r * math.cos(2 * math.pi * i / segments), cy + r * math.sin(2 * math.pi * i / segments)) for i in range(segments + 1)]


def _circle_segments(r: float, max_error: float = 0.005) -> int:
    """Segment count keeping the chord error below `max_error` mm (16..128)."""
    if r <= max_error:
        return 16
    step = math.acos(max(-1.0, 1.0 - max_error / r))
    if step <= 0:
        return 128
    return max(16, min(128, int(math.ceil(2 * math.pi / step))))


def _adaptive_circle_points(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
    return _circle_points(cx, cy, r, _circle_segments(r))


def _uid(node: list, default: str = "") -> str:
    """Item UUID: KiCad 8+ `(uuid ...)`, KiCad <= 7 `(tstamp ...)`."""
    return sx.atom(sx.child(node, "uuid"), 1, "") or sx.atom(sx.child(node, "tstamp"), 1, "") or default


def _board_net_table(root: list) -> dict[str, str]:
    """KiCad <= 9 board-level `(net N "name")` table: number -> name."""
    table: dict[str, str] = {}
    for node in root[1:]:
        if type(node) is list and len(node) >= 3 and node[0] == "net":
            num, name = node[1], node[2]
            if isinstance(num, str) and isinstance(name, str):
                table[num] = name
    return table


def _net_name(node: list, table: dict[str, str]) -> str | None:
    """Resolve an item's net name.

    KiCad 7-9: items `(net N)`, pads `(net N "name")`, zones `(net N) (net_name
    "name")` with a board net table; KiCad 10: `(net "name")`. Net 0 / "" means
    unconnected and resolves to None.
    """
    name: str | None = None
    n = sx.child(node, "net")
    if n is not None and len(n) >= 2:
        if len(n) >= 3 and isinstance(n[2], str):
            name = n[2]
        elif isinstance(n[1], str):
            v = n[1]
            if table:
                name = table.get(v, None if v.isdigit() else v)
            else:
                name = v
    if not name:
        nn = sx.child(node, "net_name")
        if nn is not None:
            name = sx.atom(nn, 1, "") or None
    return name or None


def _text_hidden(node: list) -> bool:
    if sx.flag_value(node, "hide"):
        return True
    effects = sx.child(node, "effects")
    return bool(effects and sx.flag_value(effects, "hide"))


def _bezier_points(pts: list[tuple[float, float]], samples: int = 16) -> list[tuple[float, float]]:
    if len(pts) != 4:
        return list(pts)
    p0, p1, p2, p3 = pts
    out: list[tuple[float, float]] = []
    for i in range(samples + 1):
        t = i / samples
        mt = 1 - t
        a, b, c, d = mt * mt * mt, 3 * mt * mt * t, 3 * mt * t * t, t * t * t
        out.append(
            (
                a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1],
            )
        )
    return out


def _capsule(a: tuple[float, float], b: tuple[float, float], width: float, steps: int = 6) -> list[tuple[float, float]]:
    """Outline polygon of a stroke from a to b with round caps."""
    r = width / 2
    dx, dy = b[0] - a[0], b[1] - a[1]
    ang = math.atan2(dy, dx) if (dx or dy) else 0.0
    pts: list[tuple[float, float]] = []
    # Cap around b from +90 to -90 degrees (relative to the stroke direction),
    # then around a from -90 to -270.
    for i in range(steps + 1):
        t = ang + math.pi / 2 - math.pi * i / steps
        pts.append((b[0] + r * math.cos(t), b[1] + r * math.sin(t)))
    for i in range(steps + 1):
        t = ang - math.pi / 2 - math.pi * i / steps
        pts.append((a[0] + r * math.cos(t), a[1] + r * math.sin(t)))
    return pts


def _stroke_polygons(points: list[tuple[float, float]], width: float, closed: bool = False) -> list[list[tuple[float, float]]]:
    """Approximate a thick polyline as one capsule polygon per segment."""
    if width <= 0 or len(points) < 2:
        return []
    seq = list(points)
    if closed and seq[0] != seq[-1]:
        seq.append(seq[0])
    return [_capsule(seq[i], seq[i + 1], width) for i in range(len(seq) - 1)]


def _rounded_rect(w: float, h: float, r: float, chamfer: float = 0.0, chamfer_corners: set[str] | None = None) -> list[tuple[float, float]]:
    """Pad-local rect centred on the origin with optional rounded/chamfered corners."""
    hw, hh = w / 2, h / 2
    r = max(0.0, min(r, hw, hh))
    chamfer = max(0.0, min(chamfer, hw, hh))
    corners_set = chamfer_corners or set()
    # Corner name, corner point, direction of the incoming edge (clockwise in
    # screen space: top-left -> top-right -> bottom-right -> bottom-left).
    spec = [
        ("top_left", (-hw, -hh), 180.0),
        ("top_right", (hw, -hh), 270.0),
        ("bottom_right", (hw, hh), 0.0),
        ("bottom_left", (-hw, hh), 90.0),
    ]
    pts: list[tuple[float, float]] = []
    for name, (cx, cy), start_deg in spec:
        sx_ = 1.0 if cx > 0 else -1.0
        sy_ = 1.0 if cy > 0 else -1.0
        if chamfer > 0 and name in corners_set:
            # Two points cut diagonally across the corner.
            if name in ("top_left", "bottom_right"):
                pts.append((cx, cy - sy_ * chamfer))
                pts.append((cx - sx_ * chamfer, cy))
            else:
                pts.append((cx - sx_ * chamfer, cy))
                pts.append((cx, cy - sy_ * chamfer))
        elif r > 1e-6:
            ox, oy = cx - sx_ * r, cy - sy_ * r
            for i in range(5):
                a = math.radians(start_deg + 90.0 * i / 4)
                pts.append((ox + r * math.cos(a), oy + r * math.sin(a)))
        else:
            pts.append((cx, cy))
    return pts


def _oval(w: float, h: float) -> list[tuple[float, float]]:
    return _rounded_rect(w, h, min(w, h) / 2)


def _round_poly(points: list[tuple[float, float]]) -> list[list[float]]:
    return [[round(x, 4), round(y, 4)] for x, y in points]


def _pad_primitive_polygons(prim_node: list) -> list[list[tuple[float, float]]]:
    """Custom pad `(primitives ...)` -> filled polygons in pad-local coordinates."""
    out: list[list[tuple[float, float]]] = []
    for prim in sx.children(prim_node):
        k = prim[0]
        width = sx.to_float(sx.atom(sx.child(prim, "width"), 1))
        if not width:
            width, _ = _parse_stroke(prim)
        filled = _fill_enabled(prim)
        if k == "gr_poly":
            pts = _pts(prim)
            if len(pts) >= 3:
                # Pad polygons are filled unless explicitly `(fill no)`.
                fill_node = sx.child(prim, "fill")
                if filled or fill_node is None:
                    out.append(pts)
                out.extend(_stroke_polygons(pts, width, closed=True))
            elif len(pts) == 2:
                out.extend(_stroke_polygons(pts, width))
        elif k == "gr_line":
            out.extend(_stroke_polygons([sx.xy(sx.child(prim, "start")), sx.xy(sx.child(prim, "end"))], width))
        elif k == "gr_arc":
            out.extend(_stroke_polygons(_arc_pts_from_node(prim), width))
        elif k == "gr_curve":
            out.extend(_stroke_polygons(_bezier_points(_pts(prim)), width))
        elif k == "gr_circle":
            c = sx.xy(sx.child(prim, "center"))
            e = sx.xy(sx.child(prim, "end"))
            r = math.hypot(e[0] - c[0], e[1] - c[1])
            if filled:
                out.append(_adaptive_circle_points(c[0], c[1], r + width / 2)[:-1])
            elif width > 0:
                # Ring as a keyhole polygon: outer circle, then inner reversed.
                outer = _adaptive_circle_points(c[0], c[1], r + width / 2)
                inner = _adaptive_circle_points(c[0], c[1], max(0.0, r - width / 2))
                out.append(outer + list(reversed(inner)))
        elif k == "gr_rect":
            st = sx.xy(sx.child(prim, "start"))
            en = sx.xy(sx.child(prim, "end"))
            rect = [(st[0], st[1]), (en[0], st[1]), (en[0], en[1]), (st[0], en[1])]
            if filled:
                x0, x1 = min(st[0], en[0]) - width / 2, max(st[0], en[0]) + width / 2
                y0, y1 = min(st[1], en[1]) - width / 2, max(st[1], en[1]) + width / 2
                out.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
            else:
                out.extend(_stroke_polygons(rect, width, closed=True))
    return out


def _dimension_items(
    node: list,
    uid: str,
    transform=None,
) -> tuple[list[tuple[list[tuple[float, float]], float]], dict[str, Any] | None]:
    """Approximate a KiCad dimension as stroked lines + its text.

    Returns ([(points, width)], text) with points in board coordinates (after
    `transform` when given). Text is a partial PcbText dict (x, y, angle,
    text, fontSize, justify, hidden).
    """
    tr = transform or (lambda x, y: (x, y))
    dtype = sx.atom(sx.child(node, "type"), 1, "aligned") or "aligned"
    style = sx.child(node, "style")
    thickness = sx.to_float(sx.atom(sx.child(style, "thickness"), 1), 0.15) if style else 0.15
    arrow_len = sx.to_float(sx.atom(sx.child(style, "arrow_length"), 1), 1.27) if style else 1.27
    ext_height = sx.to_float(sx.atom(sx.child(style, "extension_height"), 1), 0.58642) if style else 0.58642
    ext_offset = sx.to_float(sx.atom(sx.child(style, "extension_offset"), 1), 0.5) if style else 0.5
    pts = _pts(node)
    height = sx.to_float(sx.atom(sx.child(node, "height"), 1))
    lines: list[list[tuple[float, float]]] = []

    def arrow(tip: tuple[float, float], toward: tuple[float, float]) -> None:
        dx, dy = toward[0] - tip[0], toward[1] - tip[1]
        ln = math.hypot(dx, dy)
        if ln < 1e-9 or arrow_len <= 0:
            return
        ang = math.atan2(dy, dx)
        for da in (math.radians(27.5), -math.radians(27.5)):
            lines.append([tip, (tip[0] + arrow_len * math.cos(ang + da), tip[1] + arrow_len * math.sin(ang + da))])

    if len(pts) >= 2:
        p1, p2 = pts[0], pts[1]
        if dtype in ("aligned", "orthogonal"):
            if dtype == "orthogonal":
                orient = int(sx.to_float(sx.atom(sx.child(node, "orientation"), 1)))
                if orient == 0:  # horizontal measurement
                    c1, c2 = (p1[0], p1[1] + height), (p2[0], p1[1] + height)
                else:  # vertical measurement
                    c1, c2 = (p1[0] + height, p1[1]), (p1[0] + height, p2[1])
            else:
                dx, dy = p2[0] - p1[0], p2[1] - p1[1]
                ln = math.hypot(dx, dy) or 1.0
                nx, ny = -dy / ln, dx / ln
                c1 = (p1[0] + nx * height, p1[1] + ny * height)
                c2 = (p2[0] + nx * height, p2[1] + ny * height)
            for p, c in ((p1, c1), (p2, c2)):
                vx, vy = c[0] - p[0], c[1] - p[1]
                vl = math.hypot(vx, vy)
                if vl > 1e-9:
                    ux, uy = vx / vl, vy / vl
                    start = (p[0] + ux * min(ext_offset, vl), p[1] + uy * min(ext_offset, vl))
                    end = (c[0] + ux * ext_height, c[1] + uy * ext_height)
                    lines.append([start, end])
            lines.append([c1, c2])
            arrow(c1, c2)
            arrow(c2, c1)
        elif dtype == "leader":
            lines.append([p1, p2])
            arrow(p1, p2)
        elif dtype == "center":
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            lines.append([(p1[0] - dx, p1[1] - dy), (p1[0] + dx, p1[1] + dy)])
            lines.append([(p1[0] + dy, p1[1] - dx), (p1[0] - dy, p1[1] + dx)])
        elif dtype == "radial":
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            ln = math.hypot(dx, dy) or 1.0
            leader = sx.to_float(sx.atom(sx.child(node, "leader_length"), 1), 0.0)
            tip = p2
            out = (p2[0] + dx / ln * leader, p2[1] + dy / ln * leader)
            lines.append([tip, out])
            arrow(tip, out)
            # Small centre mark.
            s = min(ln * 0.2, 1.0)
            lines.append([(p1[0] - s, p1[1]), (p1[0] + s, p1[1])])
            lines.append([(p1[0], p1[1] - s), (p1[0], p1[1] + s)])

    text: dict[str, Any] | None = None
    tnode = sx.child(node, "gr_text") or sx.child(node, "fp_text")
    if tnode is not None:
        at = sx.child(tnode, "at")
        tx, ty = tr(sx.to_float(sx.atom(at, 1)), sx.to_float(sx.atom(at, 2)))
        if dtype == "leader" and len(pts) >= 2:
            lines.append([pts[1], (sx.to_float(sx.atom(at, 1)), sx.to_float(sx.atom(at, 2)))])
        text = {
            "x": round(tx, 4),
            "y": round(ty, 4),
            "angle": sx.to_float(sx.atom(at, 3)),
            "text": sx.atom(tnode, 1, "") or "",
            "fontSize": _parse_font_size(tnode),
            "justify": _parse_justify(tnode),
            "hidden": _text_hidden(tnode),
        }
    out_lines = [([tr(x, y) for x, y in line], thickness) for line in lines]
    return out_lines, text


def _text_box_items(
    node: list, transform=None
) -> tuple[list[tuple[float, float]], dict[str, Any], bool, float, str]:
    """gr_text_box / fp_text_box -> (border points, text partial, border?, width, stroke type)."""
    tr = transform or (lambda x, y: (x, y))
    start = sx.child(node, "start")
    end = sx.child(node, "end")
    if start is not None and end is not None:
        s = sx.xy(start)
        e = sx.xy(end)
        local = [(s[0], s[1]), (e[0], s[1]), (e[0], e[1]), (s[0], e[1])]
    else:
        local = _pts(node)[:4]
    corners = [tr(x, y) for x, y in local]
    width, stype = _parse_stroke(node)
    border_node = sx.child(node, "border")
    if border_node is not None:
        border = sx.flag_value(node, "border")
    else:
        border = sx.child(node, "stroke") is not None and width > 0
    font = _parse_font_size(node)
    margins = sx.child(node, "margins")
    ml = sx.to_float(sx.atom(margins, 1), font * 0.4) if margins else font * 0.4
    mt = sx.to_float(sx.atom(margins, 2), font * 0.4) if margins else font * 0.4
    angle = sx.to_float(sx.atom(sx.child(node, "angle"), 1))
    if local:
        lx = min(p[0] for p in local)
        ly = min(p[1] for p in local)
        tx, ty = tr(lx + ml, ly + mt)
    else:
        tx = ty = 0.0
    text = {
        "x": round(tx, 4),
        "y": round(ty, 4),
        "angle": angle,
        "text": sx.atom(node, 1, "") or "",
        "fontSize": font,
        "justify": "left top",
        "hidden": _text_hidden(node),
    }
    return corners, text, bool(border and corners), width, stype


def _target_lines(node: list) -> tuple[list[list[tuple[float, float]]], float]:
    at = sx.xy(sx.child(node, "at"))
    size = sx.to_float(sx.atom(sx.child(node, "size"), 1), 5.0)
    width = sx.to_float(sx.atom(sx.child(node, "width"), 1), 0.1)
    shape = sx.atom(node, 1, "plus") or "plus"
    cx, cy = at
    lines = [_adaptive_circle_points(cx, cy, size / 3)]
    h = size / 2
    if shape == "x":
        d = h * math.sqrt(0.5)
        lines.append([(cx - d, cy - d), (cx + d, cy + d)])
        lines.append([(cx - d, cy + d), (cx + d, cy - d)])
    else:
        lines.append([(cx - h, cy), (cx + h, cy)])
        lines.append([(cx, cy - h), (cx, cy + h)])
    return lines, width


def _parse_font_size(node: list | None, default: float = 1.0) -> float:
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


def _parse_stroke(node: list) -> tuple[float, str]:
    stroke = sx.child(node, "stroke")
    if not stroke:
        return 0.0, "default"
    return sx.to_float(sx.atom(sx.child(stroke, "width"), 1)), sx.atom(sx.child(stroke, "type"), 1, "default") or "default"


def _fill_enabled(node: list) -> bool:
    fill = sx.child(node, "fill")
    if not fill:
        return False
    if len(fill) >= 2 and isinstance(fill[1], str):
        return fill[1].lower() in ("yes", "solid", "true")
    t = sx.child(fill, "type")
    if t is not None:
        return (sx.atom(t, 1, "") or "").lower() in ("solid", "yes", "true", "color", "outline", "background")
    return sx.flag_value(fill, "yes", False)


def _pts(node: list | None) -> list[tuple[float, float]]:
    """Points of a node's `(pts ...)` (or of a pts node itself); arcs are sampled."""
    if not node:
        return []
    pts_node = sx.child(node, "pts") if sx.is_node(node) and sx.atom(node, 0) != "pts" else node
    if not pts_node:
        return []
    return sx.pts_points(pts_node)


def _polyline_item(
    item_id: str,
    layer: str,
    points: list[tuple[float, float]],
    width: float,
    stroke_type: str,
    fill: bool,
    net: int | None = None,
) -> dict[str, Any]:
    return {
        "id": item_id,
        "kind": "polyline",
        "layer": layer,
        "points": [[round(x, 4), round(y, 4)] for x, y in points],
        "width": round(width, 4),
        "strokeType": stroke_type,
        "fill": fill,
        "net": net,
    }


def _arc_pts_from_node(node: list) -> list[tuple[float, float]]:
    start = sx.xy(sx.child(node, "start"))
    mid = sx.xy(sx.child(node, "mid"))
    end = sx.xy(sx.child(node, "end"))
    return _arc_points(start, mid, end)


def _parse_fp_graphic(node: list, fp_id: str, fp: dict[str, Any], index: int) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[tuple[float, float]]]:
    kind = node[0]
    fx, fy, fang = fp["x"], fp["y"], fp["angle"]
    layer = sx.atom(sx.child(node, "layer"), 1, "F.Cu") or "F.Cu"
    width, stype = _parse_stroke(node)
    bbox_pts: list[tuple[float, float]] = []
    graphic: dict[str, Any] | None = None
    text_item: dict[str, Any] | None = None
    if kind == "fp_line":
        s = sx.xy(sx.child(node, "start"))
        e = sx.xy(sx.child(node, "end"))
        p1 = _transform_fp(*s, fx, fy, fang)
        p2 = _transform_fp(*e, fx, fy, fang)
        bbox_pts = [p1, p2]
        graphic = _polyline_item(f"{fp_id}:g{index}", layer, [p1, p2], width, stype, False)
    elif kind == "fp_rect":
        s = sx.xy(sx.child(node, "start"))
        e = sx.xy(sx.child(node, "end"))
        local = [(s[0], s[1]), (e[0], s[1]), (e[0], e[1]), (s[0], e[1])]
        pts = [_transform_fp(x, y, fx, fy, fang) for x, y in local]
        bbox_pts = pts
        fill = _fill_enabled(node)
        graphic = _polyline_item(f"{fp_id}:g{index}", layer, pts + [pts[0]], width, stype, fill)
    elif kind == "fp_circle":
        c = sx.xy(sx.child(node, "center"))
        e = sx.xy(sx.child(node, "end"))
        r = math.hypot(e[0] - c[0], e[1] - c[1])
        pts = [_transform_fp(x, y, fx, fy, fang) for x, y in _adaptive_circle_points(c[0], c[1], r)]
        bbox_pts = pts
        graphic = _polyline_item(f"{fp_id}:g{index}", layer, pts, width, stype, _fill_enabled(node))
    elif kind == "fp_arc":
        pts = [_transform_fp(x, y, fx, fy, fang) for x, y in _arc_pts_from_node(node)]
        bbox_pts = pts
        graphic = _polyline_item(f"{fp_id}:g{index}", layer, pts, width, stype, False)
    elif kind == "fp_poly":
        local = _pts(node)
        pts = [_transform_fp(x, y, fx, fy, fang) for x, y in local]
        bbox_pts = pts
        if pts:
            graphic = _polyline_item(f"{fp_id}:g{index}", layer, pts + [pts[0]], width, stype, _fill_enabled(node))
    elif kind == "fp_curve":
        pts = [_transform_fp(x, y, fx, fy, fang) for x, y in _bezier_points(_pts(node))]
        bbox_pts = pts
        if len(pts) >= 2:
            graphic = _polyline_item(f"{fp_id}:g{index}", layer, pts, width, stype, False)
    elif kind == "fp_text_box":
        corners, tpart, border, bwidth, bstype = _text_box_items(node, lambda x, y: _transform_fp(x, y, fx, fy, fang))
        bbox_pts = corners
        if border:
            graphic = _polyline_item(f"{fp_id}:g{index}", layer, corners + [corners[0]], bwidth, bstype, False)
        text_item = {
            "id": f"{fp_id}:g{index}:text",
            "kind": "text",
            "layer": layer,
            **tpart,
            "footprint": fp_id,
            "isReference": False,
            "isValue": False,
        }
    elif kind == "fp_text":
        # (fp_text reference|value|user "TEXT" (at x y [angle]) ...)
        text_type = sx.atom(node, 1, "user") or "user"
        text = sx.atom(node, 2, "") or ""
        at = sx.child(node, "at")
        lx = sx.to_float(sx.atom(at, 1))
        ly = sx.to_float(sx.atom(at, 2))
        ang = sx.to_float(sx.atom(at, 3))
        tx, ty = _transform_fp(lx, ly, fx, fy, fang)
        hidden = _text_hidden(node)
        text_item = {
            "id": f"{fp_id}:g{index}",
            "kind": "text",
            "layer": layer,
            "x": round(tx, 4),
            "y": round(ty, 4),
            "angle": ang,
            "text": text,
            "fontSize": _parse_font_size(node),
            "justify": _parse_justify(node),
            "hidden": hidden,
            "footprint": fp_id,
            "isReference": text_type == "reference" or "${REFERENCE}" in text,
            "isValue": text_type == "value" or "${VALUE}" in text,
        }
        if text_type in ("reference", "value"):
            text_item["field"] = "Reference" if text_type == "reference" else "Value"
    return graphic, text_item, bbox_pts


def _simplify_polyline(points: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    """Ramer-Douglas-Peucker simplification for large zone fills."""
    if len(points) < 4 or eps <= 0:
        return points
    # Iterative RDP to avoid recursion limits on huge polygons.
    keep = [False] * len(points)
    keep[0] = True
    keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        ax, ay = points[start]
        bx, by = points[end]
        dx = bx - ax
        dy = by - ay
        denom = dx * dx + dy * dy
        max_dist = -1.0
        idx = -1
        for i in range(start + 1, end):
            px, py = points[i]
            if denom < 1e-12:
                dist = math.hypot(px - ax, py - ay)
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
                dist = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
            if dist > max_dist:
                max_dist = dist
                idx = i
        if max_dist > eps and idx >= 0:
            keep[idx] = True
            stack.append((start, idx))
            stack.append((idx, end))
    return [p for p, k in zip(points, keep) if k]


def _simplify_closed_polygon(points: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    if len(points) < 4:
        return points
    closed = list(points)
    if closed[0] != closed[-1]:
        closed.append(closed[0])
    simplified = _simplify_polyline(closed, eps)
    if len(simplified) > 1 and simplified[-1] == simplified[0]:
        simplified = simplified[:-1]
    return simplified if len(simplified) >= 3 else points


def _polygon_area(poly: list[tuple[float, float]]) -> float:
    """Signed shoelace area (positive = counter-clockwise in math axes)."""
    if not poly:
        return 0.0
    nxt = poly[1:] + poly[:1]
    return 0.5 * sum([p[0] * q[1] - q[0] * p[1] for p, q in zip(poly, nxt)])


def _point_in_polygon(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    x1, y1 = poly[-1]
    # Same edge set as iterating (poly[i], poly[i + 1 mod n]); starting at the
    # closing edge does not change the parity result.
    for x2, y2 in poly:
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            inside = not inside
        x1, y1 = x2, y2
    return inside


def _bbox_of(poly: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _extract_fill_shapes(
    pts: list[tuple[float, float]], eps: float = 0.002
) -> list[tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]]:
    """Turn a KiCad fractured fill polygon into (outer, holes) shapes.

    KiCad fractures holes by connecting them to the outer boundary with
    zero-width bridge cuts (merged points traversed in both directions).
    Filling or stroking that raw contour produces long hairline seams or
    horizontal lines. Cancel the bridge edges, trace the clean loops, and
    assign negative-orientation loops (holes) to their enclosing outer loops.
    """
    import collections

    hypot = math.hypot
    clean: list[tuple[float, float]] = []
    for p in pts:
        if not clean or hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > eps:
            clean.append(p)
    if len(clean) > 2 and hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1]) <= eps:
        clean.pop()
    if len(clean) < 3:
        return []

    keys = [(round(p[0], 3), round(p[1], 3)) for p in clean]
    edges: collections.Counter = collections.Counter()
    coords: dict[tuple[float, float], tuple[float, float]] = {}
    n_clean = len(clean)
    for i in range(n_clean):
        j = i + 1 if i + 1 < n_clean else 0
        a = keys[i]
        b = keys[j]
        if a == b:
            continue
        edges[(a, b)] += 1
        coords.setdefault(a, clean[i])
        coords.setdefault(b, clean[j])
    cancelled = 0
    for (a, b), c in list(edges.items()):
        if c > 0 and (b, a) in edges:
            m = min(c, edges[(b, a)])
            if m:
                edges[(a, b)] -= m
                edges[(b, a)] -= m
                cancelled += m
    if not cancelled:
        # Simple polygon without holes.
        ar = _polygon_area(pts)
        return [(pts if ar > 0 else list(reversed(pts)), [])]

    active = [(a, b) for (a, b), c in edges.items() for _ in range(c) if c > 0]
    adj: dict[tuple[float, float], list[tuple[tuple[float, float], int]]] = collections.defaultdict(list)
    for idx, (a, b) in enumerate(active):
        adj[a].append((b, idx))
        adj[b].append((a, idx))
    used = [False] * len(active)
    # (loop, signed area) computed once per loop.
    loops: list[tuple[list[tuple[float, float]], float]] = []
    atan2 = math.atan2
    two_pi = 2 * math.pi
    for start in range(len(active)):
        if used[start]:
            continue
        a, b = active[start]
        used[start] = True
        path = [a, b]
        prev, cur = a, b
        for _ in range(len(active) + 5):
            if cur == path[0]:
                break
            candidates = [(nbr, eid) for nbr, eid in adj[cur] if not used[eid]]
            if not candidates:
                break
            if len(candidates) == 1:
                nxt, eid = candidates[0]
            else:
                ax = coords[cur][0] - coords[prev][0]
                ay = coords[cur][1] - coords[prev][1]
                in_ang = atan2(ay, ax)
                best = candidates[0]
                best_turn = None
                for nbr, eid2 in candidates:
                    bx = coords[nbr][0] - coords[cur][0]
                    by = coords[nbr][1] - coords[cur][1]
                    ang = atan2(by, bx)
                    turn = (ang - in_ang + two_pi) % two_pi
                    if best_turn is None or turn < best_turn:
                        best_turn = turn
                        best = (nbr, eid2)
                nxt, eid = best
            used[eid] = True
            path.append(nxt)
            prev, cur = cur, nxt
        if cur == path[0] and len(path) >= 4:
            loop = [coords[k] for k in path[:-1]]
            area = _polygon_area(loop)
            if abs(area) > 1e-4:
                loops.append((loop, area))
    outers = [(l, ar) for l, ar in loops if ar > 0]
    holes = [l for l, ar in loops if ar < 0]
    if not outers:
        if holes:
            outers = [(holes.pop(0), 0.0)]
        elif loops:
            outers = [(loops[0][0], 0.0)]
        else:
            return []
    result: list[tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]] = [(o, []) for o, _ in outers]
    if len(outers) == 1:
        # Only one enclosing contour: every hole belongs to it.
        result[0][1].extend(holes)
        return result

    outer_bboxes = [_bbox_of(o) for o, _ in outers]
    outer_abs_area = [abs(ar) for _, ar in outers]
    for hole in holes:
        hx, hy = hole[0]
        best_idx = -1
        best_area = 0.0
        for idx, (x0, y0, x1, y1) in enumerate(outer_bboxes):
            if x0 <= hx <= x1 and y0 <= hy <= y1:
                area = outer_abs_area[idx]
                if (best_idx < 0 or area < best_area) and _point_in_polygon(hx, hy, outers[idx][0]):
                    best_idx = idx
                    best_area = area
        if best_idx >= 0:
            result[best_idx][1].append(hole)
    return result


def _extract_outline(segments: list[list[tuple[float, float]]], tol: float = 1e-3) -> list[list[list[float]]]:
    """Chain Edge.Cuts polylines into closed loops."""
    loops: list[list[list[float]]] = []
    used = [False] * len(segments)
    remaining = len(segments)
    while remaining:
        start_idx = next((i for i in range(len(segments)) if not used[i]), None)
        if start_idx is None:
            break
        used[start_idx] = True
        remaining -= 1
        loop = list(segments[start_idx])
        changed = True
        while changed:
            changed = False
            end = loop[-1]
            start = loop[0]
            if len(loop) > 2 and abs(end[0] - start[0]) < tol and abs(end[1] - start[1]) < tol:
                break
            for i, seg in enumerate(segments):
                if used[i]:
                    continue
                if abs(seg[0][0] - end[0]) < tol and abs(seg[0][1] - end[1]) < tol:
                    loop.extend(seg[1:])
                    used[i] = True
                    remaining -= 1
                    changed = True
                    break
                if abs(seg[-1][0] - end[0]) < tol and abs(seg[-1][1] - end[1]) < tol:
                    loop.extend(list(reversed(seg))[1:])
                    used[i] = True
                    remaining -= 1
                    changed = True
                    break
                if abs(seg[-1][0] - start[0]) < tol and abs(seg[-1][1] - start[1]) < tol:
                    loop = seg[:-1] + loop
                    used[i] = True
                    remaining -= 1
                    changed = True
                    break
                if abs(seg[0][0] - start[0]) < tol and abs(seg[0][1] - start[1]) < tol:
                    loop = list(reversed(seg))[:-1] + loop
                    used[i] = True
                    remaining -= 1
                    changed = True
                    break
        if len(loop) >= 3:
            if abs(loop[-1][0] - loop[0][0]) > tol or abs(loop[-1][1] - loop[0][1]) > tol:
                loop.append(loop[0])
            loops.append([[round(x, 4), round(y, 4)] for x, y in loop])
    return loops


def parse_pcb_board(path: Path) -> tuple[list, dict[str, Any]]:
    root = sx.parse_one(path.read_text(encoding="utf-8"))
    if root[0] != "kicad_pcb":
        raise ValueError(f"{path}: not a KiCad board")
    tb = sx.child(root, "title_block")
    title_block: dict[str, str] = {}
    if tb:
        for key in ("title", "date", "rev", "company"):
            title_block[key] = sx.atom(sx.child(tb, key), 1, "") or ""
    # Layers
    layers: list[dict[str, Any]] = []
    layers_node = sx.child(root, "layers")
    if layers_node:
        for entry in layers_node[1:]:
            if not isinstance(entry, list) or len(entry) < 3:
                continue
            lid = entry[0]
            name = entry[1]
            ltype = entry[2]
            custom = entry[3] if len(entry) > 3 and isinstance(entry[3], str) else None
            try:
                lid_int = int(lid)
            except ValueError:
                lid_int = -1
            layers.append(
                {
                    "id": lid_int,
                    "technicalName": name,
                    "name": custom or STD_LAYER_NAMES.get(name, name),
                    "type": ltype,
                    "group": _layer_group(name),
                    "layerType": _layer_type(name),
                    "color": _layer_color(name),
                    "order": _layer_order(name),
                    "visible": _default_visible(name),
                    "opacity": 1.0,
                }
            )
    layers.sort(key=lambda l: l["order"])
    return root, {"layers": layers, "titleBlock": title_block}


def _board_thickness(root: list) -> float:
    """Board thickness in mm: ``(general (thickness ...))``, else the stackup sum."""
    general = sx.child(root, "general")
    value = sx.to_float(sx.atom(sx.child(general, "thickness"), 1), 0.0) if general else 0.0
    if value > 0:
        return round(value, 4)
    total = 0.0
    setup = sx.child(root, "setup")
    stackup = sx.child(setup, "stackup") if setup else None
    if stackup:
        for node in sx.children(stackup, "layer"):
            total += sx.to_float(sx.atom(sx.child(node, "thickness"), 1), 0.0)
    return round(total, 4) if total > 0 else 1.6


def _parse_stackup(root: list) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    setup = sx.child(root, "setup")
    if not setup:
        return out
    stackup = sx.child(setup, "stackup")
    if not stackup:
        return out
    for node in sx.children(stackup, "layer"):
        name = sx.atom(node, 1, "") or ""
        item: dict[str, Any] = {"name": name}
        t = sx.child(node, "type")
        if t:
            item["type"] = sx.atom(t, 1, "") or ""
        for key, field in (("thickness", "thickness"), ("material", "material"), ("color", "color"), ("epsilon_r", "epsilonR"), ("loss_tangent", "lossTangent")):
            c = sx.child(node, key)
            if c:
                val = sx.atom(c, 1, "")
                item[field] = val
        out.append(item)
    return out


def _net_id_map(root: list, settings: dict[str, Any], net_table: dict[str, str] | None = None) -> dict[str, int]:
    table = _board_net_table(root) if net_table is None else net_table
    names: set[str] = set()
    for node in root[1:]:
        if type(node) is not list or not node:
            continue
        k = node[0]
        if k in ("segment", "arc", "via", "zone"):
            net = _net_name(node, table)
            if net:
                names.add(net)
        elif k == "footprint":
            for sub in node[1:]:
                if type(sub) is list and sub and sub[0] in ("pad", "zone"):
                    net = _net_name(sub, table)
                    if net:
                        names.add(net)
    # Board nets are authoritative for PCB highlighting.
    ordered = sorted(names, key=lambda n: (0 if n in ("GND",) else 1, n))
    return {name: i + 1 for i, name in enumerate(ordered)}


_VIA_TYPES = ("through", "blind", "buried", "micro")


def _expand_layer_names(raw_layers: list[str], all_layer_names: list[str]) -> list[str]:
    """Expand KiCad layer wildcards (`*.Cu`, `*.Mask`, `F&B.Cu`) against the board layers."""
    out: list[str] = []
    for raw in raw_layers:
        if raw == "F&B.Cu":
            cands = ["F.Cu", "B.Cu"]
        elif raw.startswith("*."):
            suffix = raw[1:]
            cands = [c for c in all_layer_names if c.endswith(suffix)]
        else:
            cands = [raw]
        for c in cands:
            if c not in out:
                out.append(c)
    return out


def _pad_copper_polygons(
    pad: list,
    shape: str,
    w: float,
    h: float,
    stack_layer: list | None,
    offset: tuple[float, float],
) -> list[list[tuple[float, float]]] | None:
    """Pad copper as explicit pad-local polygons when the plain w/h/shape model
    is not enough (custom, chamfered, trapezoid, drill-offset pads)."""

    def get(name: str) -> list | None:
        if stack_layer is not None:
            c = sx.child(stack_layer, name)
            if c is not None:
                return c
        return sx.child(pad, name)

    polys: list[list[tuple[float, float]]] | None = None
    minwh = min(w, h)
    if shape == "custom":
        options = get("options")
        anchor = sx.atom(sx.child(options, "anchor"), 1, "rect") if options else "rect"
        polys = [_adaptive_circle_points(0.0, 0.0, minwh / 2)[:-1] if anchor == "circle" else _rounded_rect(w, h, 0.0)]
        prim = get("primitives")
        if prim is not None:
            polys.extend(_pad_primitive_polygons(prim))
    elif shape == "trapezoid":
        delta = get("rect_delta")
        ddx = sx.to_float(sx.atom(delta, 1)) / 2 if delta else 0.0
        ddy = sx.to_float(sx.atom(delta, 2)) / 2 if delta else 0.0
        if ddx or ddy:
            hx, hy = w / 2, h / 2
            # Same corner construction as KiCad's PAD::BuildPadPolygon.
            polys = [[(-hx - ddy, hy + ddx), (-hx + ddy, -hy - ddx), (hx - ddy, -hy + ddx), (hx + ddy, hy - ddx)]]
    else:
        chamfer_node = get("chamfer")
        corners = {str(x) for x in chamfer_node[1:] if isinstance(x, str)} if chamfer_node else set()
        ratio = sx.to_float(sx.atom(get("chamfer_ratio"), 1), 0.0)
        if corners and ratio > 0 and shape in ("rect", "roundrect"):
            rr = sx.to_float(sx.atom(get("roundrect_rratio"), 1), 0.0) if shape == "roundrect" else 0.0
            polys = [_rounded_rect(w, h, rr * minwh, ratio * minwh, corners)]
    if polys is None and (offset[0] or offset[1]):
        if shape == "circle":
            polys = [_adaptive_circle_points(0.0, 0.0, w / 2)[:-1]]
        elif shape == "oval":
            polys = [_oval(w, h)]
        elif shape == "roundrect":
            rr = sx.to_float(sx.atom(get("roundrect_rratio"), 1), 0.25)
            polys = [_rounded_rect(w, h, rr * minwh)]
        elif shape == "trapezoid" or shape == "rect":
            polys = [_rounded_rect(w, h, 0.0)]
    if polys is None:
        return None
    ox, oy = offset
    if ox or oy:
        polys = [[(x + ox, y + oy) for x, y in poly] for poly in polys]
    return polys


def _parse_drill(drill_node: list | None) -> tuple[dict[str, Any] | None, tuple[float, float]]:
    drill = None
    offset = (0.0, 0.0)
    if drill_node:
        oval = sx.atom(drill_node, 1) == "oval"
        nums = [x for x in drill_node[1:] if isinstance(x, str) and x not in ("oval",)]
        try:
            if oval and len(nums) >= 2:
                drill = {"w": float(nums[0]), "h": float(nums[1]), "oval": True}
            elif nums:
                d = float(nums[0])
                drill = {"w": d, "h": d, "oval": False}
        except ValueError:
            drill = None
        off = sx.child(drill_node, "offset")
        if off is not None:
            offset = sx.xy(off)
    return drill, offset


def pcb_board_stats(path: Path) -> dict[str, int]:
    """Cheap item counts straight from the parsed board tree (no scene build)."""
    root = sx.parse_one(path.read_text(encoding="utf-8"))
    if not root or root[0] != "kicad_pcb":
        raise ValueError(f"{path}: not a KiCad board")
    table = _board_net_table(root)
    counts = {"tracks": 0, "arcs": 0, "vias": 0, "pads": 0, "footprints": 0, "zones": 0, "nets": 0}
    for node in root[1:]:
        if type(node) is not list or not node:
            continue
        k = node[0]
        if k == "segment":
            counts["tracks"] += 1
        elif k == "arc":
            counts["arcs"] += 1
        elif k == "via":
            counts["vias"] += 1
        elif k == "zone":
            counts["zones"] += 1
        elif k == "footprint":
            counts["footprints"] += 1
            for sub in node[1:]:
                if type(sub) is list and sub:
                    if sub[0] == "pad":
                        counts["pads"] += 1
                    elif sub[0] == "zone":
                        counts["zones"] += 1
    counts["nets"] = len(_net_id_map(root, {}, table))
    return counts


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


def build_pcb_scene(project: ProjectData, board_path: Path | None = None) -> dict[str, Any]:
    board_path = board_path or project.board_file
    if board_path is None or not board_path.exists():
        raise FileNotFoundError("No board file configured for project")
    root, meta = parse_pcb_board(board_path)
    layers = meta["layers"]
    title_block = meta["titleBlock"]
    net_table = _board_net_table(root)
    net_id_by_name = _net_id_map(root, project.settings, net_table)
    all_layer_names = [l["technicalName"] for l in layers]

    def nid(name: str | None) -> int | None:
        if not name:
            return None
        return net_id_by_name.get(name)

    def net_of(node: list) -> str | None:
        return _net_name(node, net_table)

    tracks: list[dict[str, Any]] = []
    arcs: list[dict[str, Any]] = []
    vias: list[dict[str, Any]] = []
    zones: list[dict[str, Any]] = []
    zone_outlines: list[dict[str, Any]] = []
    pads: list[dict[str, Any]] = []
    footprints: list[dict[str, Any]] = []
    graphics: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []

    minx = miny = float("inf")
    maxx = maxy = float("-inf")

    def addp(x: float, y: float) -> None:
        nonlocal minx, miny, maxx, maxy
        if x < minx:
            minx = x
        if y < miny:
            miny = y
        if x > maxx:
            maxx = x
        if y > maxy:
            maxy = y

    def add_pts(pts: list[tuple[float, float]] | list[list[float]]) -> None:
        for p in pts:
            addp(float(p[0]), float(p[1]))

    def add_shape_bbox(x: float, y: float, w: float, h: float, angle: float) -> None:
        rad = math.radians(angle)
        c = abs(math.cos(rad))
        s = abs(math.sin(rad))
        hw = (w * c + h * s) / 2
        hh = (w * s + h * c) / 2
        addp(x - hw, y - hh)
        addp(x + hw, y + hh)

    edge_segments: list[list[tuple[float, float]]] = []

    def emit_zone(node: list, footprint_id: str | None = None) -> None:
        net = net_of(node)
        uid = _uid(node) or f"zone:{len(zones)}"
        layers_node = sx.child(node, "layers")
        if layers_node:
            raw_layers = [str(x) for x in layers_node[1:] if isinstance(x, str)]
        else:
            raw_layers = [sx.atom(sx.child(node, "layer"), 1, "F.Cu") or "F.Cu"]
        zone_layers = _expand_layer_names(raw_layers, all_layer_names) or ["F.Cu"]
        layer_default = zone_layers[0]
        attr_node = sx.child(node, "attr")
        is_teardrop = bool(attr_node and sx.child(attr_node, "teardrop"))
        extra: dict[str, Any] = {}
        if sx.child(node, "keepout") is not None:
            extra["keepout"] = True
        if footprint_id:
            extra["footprint"] = footprint_id
        filled = sx.child_all(node, "filled_polygon")
        if filled:
            # Store the original authored zone outline(s) for the clean outline
            # display mode. Filled polygons are KiCad-fractured shapes that
            # include bridge slits/holes and would otherwise draw as hundreds
            # of horizontal lines when outlined.
            for poly in sx.child_all(node, "polygon"):
                poly_pts = _pts(poly)
                if len(poly_pts) < 3:
                    continue
                poly_pts = _simplify_closed_polygon(poly_pts, 0.02 if len(poly_pts) > 80 else 0.0)
                for out_layer in zone_layers:
                    zone_outlines.append(
                        {
                            "id": uid,
                            "layer": out_layer,
                            "net": nid(net),
                            "netName": net,
                            "points": [[round(x, 4), round(y, 4)] for x, y in poly_pts],
                            "teardrop": is_teardrop,
                            **extra,
                        }
                    )
            for idx, fp in enumerate(filled):
                layer = sx.atom(sx.child(fp, "layer"), 1, layer_default) or layer_default
                pts = _pts(sx.child(fp, "pts") or fp)
                if len(pts) < 3:
                    continue
                # Extract clean outer/hole contours from the raw fractured
                # polygon BEFORE simplification, so bridge slits cancel
                # reliably; then simplify each clean loop independently.
                shapes = _extract_fill_shapes(pts)
                for shape_idx, (raw_outer, raw_holes) in enumerate(shapes):
                    outer = _simplify_closed_polygon(raw_outer, 0.025 if len(raw_outer) > 40 else 0.0)
                    holes = [
                        _simplify_closed_polygon(h, 0.02 if len(h) > 40 else 0.0)
                        for h in raw_holes
                    ]
                    zone_item: dict[str, Any] = {
                        "id": f"{uid}:{idx}" + (f".{shape_idx}" if len(shapes) > 1 else ""),
                        "layer": layer,
                        "net": nid(net),
                        "netName": net,
                        "points": [[round(x, 4), round(y, 4)] for x, y in outer],
                        "teardrop": is_teardrop,
                        **extra,
                    }
                    if holes:
                        zone_item["holes"] = [
                            [[round(x, 4), round(y, 4)] for x, y in hole] for hole in holes
                        ]
                    zones.append(zone_item)
                add_pts(pts)
        else:
            # Unfilled zone / rule area: one outline-only zone per layer (it
            # is not repeated in zoneOutlines).
            multi = len(zone_layers) > 1
            for pi, poly in enumerate(sx.child_all(node, "polygon")):
                pts = _pts(poly)
                if len(pts) < 3:
                    continue
                pts = _simplify_closed_polygon(pts, 0.025 if len(pts) > 40 else 0.0)
                rounded = [[round(x, 4), round(y, 4)] for x, y in pts]
                for out_layer in zone_layers:
                    zones.append(
                        {
                            "id": f"{uid}:outline" + (str(pi) if pi else "") + (f":{out_layer}" if multi else ""),
                            "layer": out_layer,
                            "net": nid(net),
                            "netName": net,
                            "points": [list(p) for p in rounded],
                            "outlineOnly": True,
                            **extra,
                        }
                    )
                add_pts(pts)

    def emit_dimension(node: list, footprint_id: str | None = None, fallback: str = "") -> None:
        uid = _uid(node) or fallback or f"dim:{len(graphics)}"
        layer = sx.atom(sx.child(node, "layer"), 1, "Dwgs.User") or "Dwgs.User"
        lines, text = _dimension_items(node, uid)
        for i, (line, width) in enumerate(lines):
            g = _polyline_item(f"{uid}:d{i}", layer, line, width, "solid", False)
            if footprint_id:
                g["footprint"] = footprint_id
            graphics.append(g)
            add_pts(line)
        if text is not None:
            texts.append({"id": f"{uid}:text", "kind": "text", "layer": layer, **text, "footprint": footprint_id})
            addp(text["x"], text["y"])

    # Top-level items.
    for node in root[1:]:
        if not sx.is_node(node):
            continue
        kind = node[0]
        if kind == "segment":
            start = sx.xy(sx.child(node, "start"))
            end = sx.xy(sx.child(node, "end"))
            layer = sx.atom(sx.child(node, "layer"), 1, "F.Cu") or "F.Cu"
            width = sx.to_float(sx.atom(sx.child(node, "width"), 1))
            net = net_of(node)
            uid = _uid(node) or f"seg:{len(tracks)}"
            tracks.append(
                {
                    "id": uid,
                    "layer": layer,
                    "net": nid(net),
                    "netName": net,
                    "width": width,
                    "start": [round(start[0], 4), round(start[1], 4)],
                    "end": [round(end[0], 4), round(end[1], 4)],
                }
            )
            addp(*start)
            addp(*end)
        elif kind == "arc":
            pts = _arc_pts_from_node(node)
            layer = sx.atom(sx.child(node, "layer"), 1, "F.Cu") or "F.Cu"
            width = sx.to_float(sx.atom(sx.child(node, "width"), 1))
            net = net_of(node)
            uid = _uid(node) or f"arc:{len(arcs)}"
            arcs.append(
                {
                    "id": uid,
                    "layer": layer,
                    "net": nid(net),
                    "netName": net,
                    "width": width,
                    "points": [[round(x, 4), round(y, 4)] for x, y in pts],
                }
            )
            add_pts(pts)
        elif kind == "via":
            at = sx.xy(sx.child(node, "at"))
            size = sx.to_float(sx.atom(sx.child(node, "size"), 1), 0.6)
            drill = sx.to_float(sx.atom(sx.child(node, "drill"), 1), 0.3)
            net = net_of(node)
            uid = _uid(node) or f"via:{len(vias)}"
            layer_names = sx.child(node, "layers")
            if layer_names:
                vlayers = [x for x in layer_names[1:] if isinstance(x, str)]
            else:
                vlayers = ["F.Cu", "B.Cu"]
            via_type = sx.atom(node, 1, "") or ""
            if via_type not in _VIA_TYPES:
                via_type = sx.atom(sx.child(node, "type"), 1, "through") or "through"
            vias.append(
                {
                    "id": uid,
                    "x": round(at[0], 4),
                    "y": round(at[1], 4),
                    "size": size,
                    "drill": drill,
                    "layers": vlayers,
                    "net": nid(net),
                    "netName": net,
                    "viaType": via_type,
                }
            )
            addp(*at)
        elif kind == "zone":
            emit_zone(node)
        elif kind == "dimension":
            emit_dimension(node)
        elif kind == "footprint":
            fid = _uid(node) or f"fp:{len(footprints)}"
            lib_name = sx.atom(node, 1, "") or ""
            layer = sx.atom(sx.child(node, "layer"), 1, "F.Cu") or "F.Cu"
            fat = sx.child(node, "at")
            fx = sx.to_float(sx.atom(fat, 1))
            fy = sx.to_float(sx.atom(fat, 2))
            fang = sx.to_float(sx.atom(fat, 3))
            props: dict[str, dict[str, Any]] = {}
            for p in sx.child_all(node, "property"):
                pname = sx.atom(p, 1, "") or ""
                pval = sx.atom(p, 2, "") or ""
                pat = sx.child(p, "at")
                lax = sx.to_float(sx.atom(pat, 1))
                lay = sx.to_float(sx.atom(pat, 2))
                lang = sx.to_float(sx.atom(pat, 3))
                tx, ty = _transform_fp(lax, lay, fx, fy, fang)
                props[pname] = {
                    "value": pval,
                    "x": round(tx, 4),
                    "y": round(ty, 4),
                    "angle": lang,
                    "layer": sx.atom(sx.child(p, "layer"), 1, "") or layer,
                    "hidden": _text_hidden(p),
                    "fontSize": _parse_font_size(p),
                    "justify": _parse_justify(p),
                    # Only positioned properties are drawable text fields;
                    # `(property ki_fp_filters "...")` style metadata is not.
                    "drawable": pat is not None and not pname.startswith("ki_"),
                }
            ref = props.get("Reference", {}).get("value", "")
            value = props.get("Value", {}).get("value", "")
            if "Reference" not in props or "Value" not in props:
                # KiCad <= 7: reference/value live in fp_text items.
                for ft in sx.child_all(node, "fp_text"):
                    ttype = sx.atom(ft, 1, "")
                    if ttype == "reference" and "Reference" not in props and not ref:
                        ref = sx.atom(ft, 2, "") or ""
                    elif ttype == "value" and "Value" not in props and not value:
                        value = sx.atom(ft, 2, "") or ""
            attr_node = sx.child(node, "attr")
            attr_flags = [str(x) for x in attr_node[1:] if isinstance(x, str)] if attr_node else []
            dnp = "dnp" in attr_flags
            properties = {k: v["value"] for k, v in props.items()}
            if ref:
                properties.setdefault("Reference", ref)
            if value:
                properties.setdefault("Value", value)
            fp_obj: dict[str, Any] = {
                "id": fid,
                "ref": ref,
                "value": value,
                "libName": lib_name,
                "layer": layer,
                "x": fx,
                "y": fy,
                "angle": fang,
                "dnp": dnp,
                "attrs": attr_flags,
                "properties": properties,
                "padCount": 0,
            }
            fp_models = parse_model_refs(node)
            if fp_models:
                fp_obj["models"] = fp_models
            fp_bbox = [float("inf"), float("inf"), float("-inf"), float("-inf")]

            def fp_add(px: float, py: float) -> None:
                if px < fp_bbox[0]:
                    fp_bbox[0] = px
                if py < fp_bbox[1]:
                    fp_bbox[1] = py
                if px > fp_bbox[2]:
                    fp_bbox[2] = px
                if py > fp_bbox[3]:
                    fp_bbox[3] = py

            footprints.append(fp_obj)
            # Reference/Value fields (always) and other visible fields become
            # text items on their layer.
            for pname, p in props.items():
                if pname not in ("Reference", "Value") and (p["hidden"] or not p["value"] or not p["drawable"]):
                    continue
                texts.append(
                    {
                        "id": f"{fid}:field:{pname}",
                        "kind": "text",
                        "layer": p["layer"],
                        "x": p["x"],
                        "y": p["y"],
                        "angle": p["angle"],
                        "text": p["value"],
                        "fontSize": p["fontSize"],
                        "justify": p["justify"],
                        "hidden": p["hidden"],
                        "footprint": fid,
                        "field": pname,
                        "ref": ref,
                    }
                )
            # Footprint graphics.
            g_idx = 0
            for child in sx.children(node):
                ck = child[0]
                if ck in ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_text", "fp_curve", "fp_text_box"):
                    g_item, t_item, bbox_pts = _parse_fp_graphic(child, fid, fp_obj, g_idx)
                    g_idx += 1
                    if g_item:
                        g_item["footprint"] = fid
                        if g_item["layer"] == "Edge.Cuts":
                            edge_segments.append([(float(x), float(y)) for x, y in g_item["points"]])
                        graphics.append(g_item)
                        add_pts(bbox_pts)
                        for bx, by in bbox_pts:
                            fp_add(float(bx), float(by))
                    if t_item:
                        if t_item.get("field"):
                            t_item["ref"] = ref
                        texts.append(t_item)
                        addp(t_item["x"], t_item["y"])
                elif ck == "zone":
                    # Footprint zones (keepouts, copper) use board coordinates.
                    emit_zone(child, fid)
                elif ck == "dimension":
                    # Footprint dimensions are written in board coordinates.
                    emit_dimension(child, fid, f"{fid}:dim{g_idx}")
                    g_idx += 1
                elif ck == "pad":
                    pad_id = _uid(child) or f"{fid}:pad:{fp_obj['padCount']}"
                    number = sx.atom(child, 1, "") or ""
                    ptype = sx.atom(child, 2, "smd") or "smd"
                    shape = sx.atom(child, 3, "rect") or "rect"
                    pat = sx.child(child, "at")
                    plx = sx.to_float(sx.atom(pat, 1))
                    ply = sx.to_float(sx.atom(pat, 2))
                    pang = sx.to_float(sx.atom(pat, 3))
                    px, py = _transform_fp(plx, ply, fx, fy, fang)
                    # KiCad 9+ padstacks: per-layer copper; prefer the F.Cu entry.
                    stack_layer = None
                    padstack = sx.child(child, "padstack")
                    if padstack is not None:
                        for ln in sx.child_all(padstack, "layer"):
                            if sx.atom(ln, 1) == "F.Cu":
                                stack_layer = ln
                                break
                    psize = (sx.child(stack_layer, "size") if stack_layer is not None else None) or sx.child(child, "size")
                    pw = sx.to_float(sx.atom(psize, 1), 1.0)
                    ph = sx.to_float(sx.atom(psize, 2), pw)
                    if stack_layer is not None:
                        shape = sx.atom(sx.child(stack_layer, "shape"), 1, shape) or shape
                    layers_node = sx.child(child, "layers")
                    raw_pad_layers = [str(x) for x in layers_node[1:] if isinstance(x, str)] if layers_node else [layer]
                    pad_layers = _expand_layer_names(raw_pad_layers, all_layer_names)
                    if not pad_layers:
                        pad_layers = [layer]
                    net = net_of(child)
                    drill, drill_offset = _parse_drill(sx.child(child, "drill"))
                    rr = (sx.child(stack_layer, "roundrect_rratio") if stack_layer is not None else None) or sx.child(child, "roundrect_rratio")
                    radius_ratio = sx.to_float(sx.atom(rr, 1), 0.25) if rr else 0.0
                    pad_obj = {
                        "id": pad_id,
                        "footprint": fid,
                        "ref": ref,
                        "number": number,
                        "type": ptype,
                        "shape": shape,
                        "x": round(px, 4),
                        "y": round(py, 4),
                        "angle": pang,
                        "w": pw,
                        "h": ph,
                        "layers": pad_layers,
                        "net": nid(net),
                        "netName": net,
                        "drill": drill,
                        "roundrectRatio": radius_ratio,
                        "pinFunction": sx.atom(sx.child(child, "pinfunction"), 1, "") or "",
                    }
                    polys = _pad_copper_polygons(child, shape, pw, ph, stack_layer, drill_offset)
                    ext_w, ext_h = pw, ph
                    if polys:
                        pad_obj["polygons"] = [_round_poly(poly) for poly in polys]
                        ext = max(
                            (max(abs(x), abs(y)) for poly in polys for x, y in poly),
                            default=0.0,
                        )
                        ext_w = ext_h = max(pw, ph, 2 * ext)
                    pads.append(pad_obj)
                    fp_obj["padCount"] += 1
                    add_shape_bbox(px, py, ext_w, ext_h, pang)
                    rad = math.radians(pang)
                    ca = abs(math.cos(rad))
                    sa = abs(math.sin(rad))
                    hw = (ext_w * ca + ext_h * sa) / 2
                    hh = (ext_w * sa + ext_h * ca) / 2
                    fp_add(px - hw, py - hh)
                    fp_add(px + hw, py + hh)
            if fp_bbox[0] != float("inf"):
                fp_obj["bbox"] = {
                    "x": round(fp_bbox[0], 3),
                    "y": round(fp_bbox[1], 3),
                    "w": round(fp_bbox[2] - fp_bbox[0], 3),
                    "h": round(fp_bbox[3] - fp_bbox[1], 3),
                }
            else:
                fp_obj["bbox"] = {"x": round(fx - 1, 3), "y": round(fy - 1, 3), "w": 2.0, "h": 2.0}
        elif kind in ("gr_line", "gr_rect", "gr_circle", "gr_arc", "gr_poly", "gr_text", "gr_curve", "gr_text_box", "target"):
            layer = sx.atom(sx.child(node, "layer"), 1, "Edge.Cuts") or "Edge.Cuts"
            uid = _uid(node) or f"gr:{len(graphics)}"
            width, stype = _parse_stroke(node)
            if kind == "gr_line":
                s = sx.xy(sx.child(node, "start"))
                e = sx.xy(sx.child(node, "end"))
                pts = [s, e]
                g = _polyline_item(uid, layer, pts, width, stype, False)
                graphics.append(g)
                if layer == "Edge.Cuts":
                    edge_segments.append(pts)
                add_pts(pts)
            elif kind == "gr_rect":
                s = sx.xy(sx.child(node, "start"))
                e = sx.xy(sx.child(node, "end"))
                pts = [(s[0], s[1]), (e[0], s[1]), (e[0], e[1]), (s[0], e[1]), (s[0], s[1])]
                graphics.append(_polyline_item(uid, layer, pts, width, stype, _fill_enabled(node)))
                if layer == "Edge.Cuts":
                    edge_segments.append(pts[:-1])
                add_pts(pts)
            elif kind == "gr_circle":
                c = sx.xy(sx.child(node, "center"))
                e = sx.xy(sx.child(node, "end"))
                r = math.hypot(e[0] - c[0], e[1] - c[1])
                pts = _adaptive_circle_points(c[0], c[1], r)
                graphics.append(_polyline_item(uid, layer, pts, width, stype, _fill_enabled(node)))
                if layer == "Edge.Cuts":
                    edge_segments.append(pts)
                add_pts(pts)
            elif kind == "gr_arc":
                pts = _arc_pts_from_node(node)
                graphics.append(_polyline_item(uid, layer, pts, width, stype, False))
                if layer == "Edge.Cuts":
                    edge_segments.append(pts)
                add_pts(pts)
            elif kind == "gr_curve":
                pts = _bezier_points(_pts(node))
                if len(pts) >= 2:
                    graphics.append(_polyline_item(uid, layer, pts, width, stype, False))
                    if layer == "Edge.Cuts":
                        edge_segments.append(pts)
                    add_pts(pts)
            elif kind == "gr_poly":
                pts = _pts(node)
                if pts:
                    graphics.append(_polyline_item(uid, layer, pts + [pts[0]], width, stype, _fill_enabled(node)))
                    if layer == "Edge.Cuts":
                        edge_segments.append(pts)
                    add_pts(pts)
            elif kind == "target":
                lines, twidth = _target_lines(node)
                for i, line in enumerate(lines):
                    graphics.append(_polyline_item(f"{uid}:t{i}", layer, line, twidth, "solid", False))
                    add_pts(line)
            elif kind == "gr_text_box":
                corners, tpart, border, bwidth, bstype = _text_box_items(node)
                if border:
                    graphics.append(_polyline_item(f"{uid}:border", layer, corners + [corners[0]], bwidth, bstype, False))
                    add_pts(corners)
                texts.append({"id": uid, "kind": "text", "layer": layer, **tpart, "footprint": None})
                addp(tpart["x"], tpart["y"])
            elif kind == "gr_text":
                at = sx.child(node, "at")
                x = sx.to_float(sx.atom(at, 1))
                y = sx.to_float(sx.atom(at, 2))
                ang = sx.to_float(sx.atom(at, 3))
                texts.append(
                    {
                        "id": uid,
                        "kind": "text",
                        "layer": layer,
                        "x": x,
                        "y": y,
                        "angle": ang,
                        "text": sx.atom(node, 1, "") or "",
                        "fontSize": _parse_font_size(node),
                        "justify": _parse_justify(node),
                        "hidden": _text_hidden(node),
                        "footprint": None,
                    }
                )
                addp(x, y)

    # Board outline polygons from Edge.Cuts.
    board_outline = _extract_outline(edge_segments) if edge_segments else []

    # Net table with styles/routing stats.
    settings = project.settings
    patterns = settings.get("netclassPatterns") or []
    classes = settings.get("netClasses") or []
    net_colors = settings.get("netColors") or {}
    class_style = {str(c.get("name")): c for c in classes if isinstance(c, dict)}
    nets: list[dict[str, Any]] = []
    net_stats: dict[int, dict[str, Any]] = {}
    for name, net_id in sorted(net_id_by_name.items(), key=lambda kv: kv[1]):
        cls = _class_for_net(name, patterns, classes)
        style = class_style.get(cls, {})
        nets.append(
            {
                "id": net_id,
                "name": name,
                "class": cls,
                "color": net_colors.get(name),
                "classColor": style.get("pcb_color"),
                "trackWidth": style.get("track_width"),
                "pinCount": 0,
                "trackCount": 0,
                "viaCount": 0,
                "length": 0.0,
                "layers": [],
            }
        )
        net_stats[net_id] = {"layers": set(), "pads": 0}
    net_by_id = {n["id"]: n for n in nets}

    for tr in tracks:
        n = net_by_id.get(tr["net"]) if tr["net"] else None
        if n is not None:
            dx = tr["end"][0] - tr["start"][0]
            dy = tr["end"][1] - tr["start"][1]
            n["length"] = round(n["length"] + math.hypot(dx, dy), 4)
            n["trackCount"] += 1
            if tr["layer"] not in n["layers"]:
                n["layers"].append(tr["layer"])
    for ar in arcs:
        n = net_by_id.get(ar["net"]) if ar["net"] else None
        if n is not None:
            pts = ar["points"]
            length = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))
            n["length"] = round(n["length"] + length, 4)
            n["trackCount"] += 1
            if ar["layer"] not in n["layers"]:
                n["layers"].append(ar["layer"])
    for via in vias:
        n = net_by_id.get(via["net"]) if via["net"] else None
        if n is not None:
            n["viaCount"] += 1
    pad_net_count: dict[int, int] = {}
    for pad in pads:
        if pad["net"] is not None:
            pad_net_count[pad["net"]] = pad_net_count.get(pad["net"], 0) + 1
    for n in nets:
        n["pinCount"] = pad_net_count.get(n["id"], 0)

    if board_outline:
        # Fit to the actual board outline rather than stray drawings outside it.
        ox = [p[0] for loop in board_outline for p in loop]
        oy = [p[1] for loop in board_outline for p in loop]
        minx, maxx = min(ox), max(ox)
        miny, maxy = min(oy), max(oy)
    if minx == float("inf"):
        minx, miny, maxx, maxy = 0.0, 0.0, 100.0, 100.0
    pad = 2.5
    extent = {
        "x": round(minx - pad, 3),
        "y": round(miny - pad, 3),
        "w": round(maxx - minx + 2 * pad, 3),
        "h": round(maxy - miny + 2 * pad, 3),
    }

    return {
        "kind": "pcb",
        "projectId": project.id,
        "file": board_path.name,
        "revision": project.revision,
        "titleBlock": title_block,
        "layers": layers,
        "extent": extent,
        "boardOutline": board_outline,
        "defaultAppearance": {
            "objectOpacity": {"tracks": 1.0, "vias": 1.0, "pads": 1.0, "zones": 0.35},
            "filters": {
                "references": True,
                "values": False,
                "footprintText": False,
                "hiddenText": False,
                "padNumbers": False,
                "trackNetNames": True,
            },
            "zoneMode": "filled",
            "showRatsnest": True,
        },
        "nets": nets,
        "tracks": tracks,
        "arcs": arcs,
        "vias": vias,
        "zones": zones,
        "zoneOutlines": zone_outlines,
        "pads": pads,
        "footprints": footprints,
        "graphics": graphics,
        "texts": texts,
        "stackup": _parse_stackup(root),
        "boardThickness": _board_thickness(root),
    }
