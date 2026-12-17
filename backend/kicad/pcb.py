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
    return sx.flag_value(fill, "yes", False)


def _pts(node: list | None) -> list[tuple[float, float]]:
    if not node:
        return []
    pts_node = sx.child(node, "pts") if sx.is_node(node) and sx.atom(node, 0) != "pts" else node
    if not pts_node:
        return []
    return [sx.xy(p) for p in sx.children(pts_node, "xy")]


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
    uid = sx.atom(sx.child(node, "uuid"), 1, "") or f"{fp_id}:g{index}"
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
        pts = [_transform_fp(x, y, fx, fy, fang) for x, y in _circle_points(c[0], c[1], r)]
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
            graphic = _polyline_item(f"{fp_id}:g{index}", layer, pts + [pts[0]], width, stype, True)
    elif kind == "fp_text":
        text = sx.atom(node, 1, "") or ""
        at = sx.child(node, "at")
        lx = sx.to_float(sx.atom(at, 1))
        ly = sx.to_float(sx.atom(at, 2))
        ang = sx.to_float(sx.atom(at, 3))
        tx, ty = _transform_fp(lx, ly, fx, fy, fang)
        hidden = sx.flag_value(node, "hide")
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
            "isReference": "${REFERENCE}" in text,
            "isValue": "${VALUE}" in text,
        }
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
    return 0.5 * sum(
        poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
        for i in range(len(poly))
    )


def _point_in_polygon(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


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

    clean: list[tuple[float, float]] = []
    for p in pts:
        if not clean or math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > eps:
            clean.append(p)
    if len(clean) > 2 and math.hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1]) <= eps:
        clean.pop()
    if len(clean) < 3:
        return []

    def key(p: tuple[float, float]) -> tuple[float, float]:
        return (round(p[0], 3), round(p[1], 3))

    edges: collections.Counter = collections.Counter()
    coords: dict[tuple[float, float], tuple[float, float]] = {}
    for i, p in enumerate(clean):
        q = clean[(i + 1) % len(clean)]
        a = key(p)
        b = key(q)
        if a == b:
            continue
        edges[(a, b)] += 1
        coords.setdefault(a, p)
        coords.setdefault(b, q)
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
    loops: list[list[tuple[float, float]]] = []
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
                in_ang = math.atan2(ay, ax)
                best = candidates[0]
                best_turn = None
                for nbr, eid2 in candidates:
                    bx = coords[nbr][0] - coords[cur][0]
                    by = coords[nbr][1] - coords[cur][1]
                    ang = math.atan2(by, bx)
                    turn = (ang - in_ang + 2 * math.pi) % (2 * math.pi)
                    if best_turn is None or turn < best_turn:
                        best_turn = turn
                        best = (nbr, eid2)
                nxt, eid = best
            used[eid] = True
            path.append(nxt)
            prev, cur = cur, nxt
        if cur == path[0] and len(path) >= 4:
            loop = [coords[k] for k in path[:-1]]
            if abs(_polygon_area(loop)) > 1e-4:
                loops.append(loop)
    outers = [l for l in loops if _polygon_area(l) > 0]
    holes = [l for l in loops if _polygon_area(l) < 0]
    if not outers:
        if holes:
            outers = [holes.pop(0)]
        elif loops:
            outers = [loops[0]]
        else:
            return []
    result: list[tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]] = [(o, []) for o in outers]

    def bbox(poly: list[tuple[float, float]]) -> tuple[float, float, float, float]:
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        return min(xs), min(ys), max(xs), max(ys)

    for hole in holes:
        hp = hole[0]
        cands: list[int] = []
        for idx, outer in enumerate(outers):
            x0, y0, x1, y1 = bbox(outer)
            if x0 <= hp[0] <= x1 and y0 <= hp[1] <= y1 and _point_in_polygon(hp[0], hp[1], outer):
                cands.append(idx)
        if cands:
            idx = min(cands, key=lambda i: abs(_polygon_area(outers[i])))
            result[idx][1].append(hole)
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


def _net_id_map(root: list, settings: dict[str, Any]) -> dict[str, int]:
    names: set[str] = set()
    for node in root[1:]:
        if not sx.is_node(node):
            continue
        if node[0] in ("segment", "arc", "via", "zone"):
            net = sx.atom(sx.child(node, "net"), 1)
            if net:
                names.add(net)
        elif node[0] == "footprint":
            for pad in sx.child_all(node, "pad"):
                net = sx.atom(sx.child(pad, "net"), 1)
                if net:
                    names.add(net)
    # Also include names from project connectivity for consistent IDs? Board uses
    # its own names; keep board nets authoritative for PCB highlighting.
    ordered = sorted(names, key=lambda n: (0 if n in ("GND",) else 1, n))
    return {name: i + 1 for i, name in enumerate(ordered)}


def build_pcb_scene(project: ProjectData, board_path: Path | None = None) -> dict[str, Any]:
    board_path = board_path or project.board_file
    if board_path is None or not board_path.exists():
        raise FileNotFoundError("No board file configured for project")
    root, meta = parse_pcb_board(board_path)
    layers = meta["layers"]
    title_block = meta["titleBlock"]
    net_names = _net_id_map(root, project.settings)
    # ensure GND gets id 1 if present (already sorted first)
    net_id_by_name = net_names

    def nid(name: str | None) -> int | None:
        if not name:
            return None
        return net_id_by_name.get(name)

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
            net = sx.atom(sx.child(node, "net"), 1)
            uid = sx.atom(sx.child(node, "uuid"), 1, "") or f"seg:{len(tracks)}"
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
            net = sx.atom(sx.child(node, "net"), 1)
            uid = sx.atom(sx.child(node, "uuid"), 1, "") or f"arc:{len(arcs)}"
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
            net = sx.atom(sx.child(node, "net"), 1)
            uid = sx.atom(sx.child(node, "uuid"), 1, "") or f"via:{len(vias)}"
            layer_names = sx.child(node, "layers")
            if layer_names:
                vlayers = [x for x in layer_names[1:] if isinstance(x, str)]
            else:
                vlayers = ["F.Cu", "B.Cu"]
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
                }
            )
            addp(*at)
        elif kind == "zone":
            net = sx.atom(sx.child(node, "net"), 1)
            layer_default = sx.atom(sx.child(node, "layer"), 1, "F.Cu") or "F.Cu"
            uid = sx.atom(sx.child(node, "uuid"), 1, "") or f"zone:{len(zones)}"
            layers_node = sx.child(node, "layers")
            if layers_node:
                outline_layers = [str(x) for x in layers_node[1:] if isinstance(x, str) and str(x).endswith(".Cu")]
            else:
                outline_layers = [layer_default]
            attr_node = sx.child(node, "attr")
            is_teardrop = bool(attr_node and sx.child(attr_node, "teardrop"))
            # Store the original authored zone outline(s) for the clean outline
            # display mode. Filled polygons are KiCad-fractured shapes that
            # include bridge slits/holes and would otherwise draw as hundreds
            # of horizontal lines when outlined.
            for poly in sx.child_all(node, "polygon"):
                poly_pts = _pts(poly)
                if len(poly_pts) < 3:
                    continue
                poly_pts = _simplify_closed_polygon(poly_pts, 0.02 if len(poly_pts) > 80 else 0.0)
                for out_layer in outline_layers:
                    zone_outlines.append(
                        {
                            "id": uid,
                            "layer": out_layer,
                            "net": nid(net),
                            "netName": net,
                            "points": [[round(x, 4), round(y, 4)] for x, y in poly_pts],
                            "teardrop": is_teardrop,
                        }
                    )
            filled = sx.child_all(node, "filled_polygon")
            if filled:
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
                        }
                        if holes:
                            zone_item["holes"] = [
                                [[round(x, 4), round(y, 4)] for x, y in hole] for hole in holes
                            ]
                        zones.append(zone_item)
                    add_pts(pts)
            else:
                poly = sx.child(node, "polygon")
                pts = _pts(poly) if poly else []
                if len(pts) >= 3:
                    pts = _simplify_closed_polygon(pts, 0.025 if len(pts) > 40 else 0.0)
                    zones.append(
                        {
                            "id": f"{uid}:outline",
                            "layer": layer_default,
                            "net": nid(net),
                            "netName": net,
                            "points": [[round(x, 4), round(y, 4)] for x, y in pts],
                            "outlineOnly": True,
                        }
                    )
                    add_pts(pts)
        elif kind == "footprint":
            fid = sx.atom(sx.child(node, "uuid"), 1, "") or f"fp:{len(footprints)}"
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
                    "hidden": sx.flag_value(p, "hide"),
                    "fontSize": _parse_font_size(p),
                    "justify": _parse_justify(p),
                }
            ref = props.get("Reference", {}).get("value", "")
            value = props.get("Value", {}).get("value", "")
            attr_node = sx.child(node, "attr")
            attr_flags = [str(x) for x in attr_node[1:] if isinstance(x, str)] if attr_node else []
            dnp = "dnp" in attr_flags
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
                "properties": {k: v["value"] for k, v in props.items()},
                "padCount": 0,
            }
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
            # Reference/Value fields become text items on their layer.
            for pname in ("Reference", "Value"):
                p = props.get(pname)
                if not p:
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
                if ck in ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_text"):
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
                        if t_item["layer"] == "Edge.Cuts":
                            pass
                        texts.append(t_item)
                        addp(t_item["x"], t_item["y"])
                elif ck == "pad":
                    pad_id = sx.atom(sx.child(child, "uuid"), 1, "") or f"{fid}:pad:{fp_obj['padCount']}"
                    number = sx.atom(child, 1, "") or ""
                    ptype = sx.atom(child, 2, "smd") or "smd"
                    shape = sx.atom(child, 3, "rect") or "rect"
                    pat = sx.child(child, "at")
                    plx = sx.to_float(sx.atom(pat, 1))
                    ply = sx.to_float(sx.atom(pat, 2))
                    pang = sx.to_float(sx.atom(pat, 3))
                    px, py = _transform_fp(plx, ply, fx, fy, fang)
                    psize = sx.child(child, "size")
                    pw = sx.to_float(sx.atom(psize, 1), 1.0)
                    ph = sx.to_float(sx.atom(psize, 2), pw)
                    layers_node = sx.child(child, "layers")
                    raw_pad_layers = [str(x) for x in layers_node[1:] if isinstance(x, str)] if layers_node else [layer]
                    pad_layers: list[str] = []
                    all_layer_names = [l["technicalName"] for l in layers]
                    for raw_layer in raw_pad_layers:
                        if raw_layer.startswith("*."):
                            suffix = raw_layer[1:]
                            for candidate in all_layer_names:
                                if candidate.endswith(suffix) and candidate not in pad_layers:
                                    pad_layers.append(candidate)
                        elif raw_layer not in pad_layers:
                            pad_layers.append(raw_layer)
                    if not pad_layers:
                        pad_layers = [layer]
                    net = sx.atom(sx.child(child, "net"), 1)
                    drill_node = sx.child(child, "drill")
                    drill = None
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
                    rr = sx.child(child, "roundrect_rratio")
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
                    pads.append(pad_obj)
                    fp_obj["padCount"] += 1
                    add_shape_bbox(px, py, pw, ph, pang)
                    rad = math.radians(pang)
                    ca = abs(math.cos(rad))
                    sa = abs(math.sin(rad))
                    hw = (pw * ca + ph * sa) / 2
                    hh = (pw * sa + ph * ca) / 2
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
        elif kind in ("gr_line", "gr_rect", "gr_circle", "gr_arc", "gr_poly", "gr_text"):
            layer = sx.atom(sx.child(node, "layer"), 1, "Edge.Cuts") or "Edge.Cuts"
            uid = sx.atom(sx.child(node, "uuid"), 1, "") or f"gr:{len(graphics)}"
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
                pts = _circle_points(c[0], c[1], r)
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
            elif kind == "gr_poly":
                pts = _pts(node)
                if pts:
                    graphics.append(_polyline_item(uid, layer, pts + [pts[0]], width, stype, True))
                    if layer == "Edge.Cuts":
                        edge_segments.append(pts)
                    add_pts(pts)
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
                        "hidden": sx.flag_value(node, "hide"),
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
    }
