"""Schematic connectivity (union-find over geometry, labels and hierarchy)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from .schematic import (
    LabelItem,
    LibPin,
    LibSymbol,
    PlacedSymbol,
    SheetBlock,
    SheetFileData,
    WireItem,
    is_power_symbol,
    is_pwr_flag,
    pin_geometry,
    selected_subsymbols,
    symbol_instance_info,
)

EPS = 1e-4


@dataclass
class InstanceRef:
    """View of a sheet instance used by connectivity (avoids circular imports)."""

    id: str
    path: str
    name: str
    path_names: list[str]
    data: SheetFileData
    parent_id: str | None = None
    sheet_uuid: str | None = None
    children: list[str] = field(default_factory=list)


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}
        self.rank: dict[str, int] = {}

    def add(self, x: str) -> None:
        if x not in self.parent:
            self.parent[x] = x
            self.rank[x] = 0

    def find(self, x: str) -> str:
        self.add(x)
        parent = self.parent
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            nxt = parent[x]
            parent[x] = root
            x = nxt
        return root

    def union(self, a: str, b: str) -> None:
        ra = self.find(a)
        rb = self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1


def _point_on_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float, eps: float = EPS) -> bool:
    dx = bx - ax
    dy = by - ay
    seg_len2 = dx * dx + dy * dy
    if seg_len2 < eps * eps:
        return abs(px - ax) <= eps and abs(py - ay) <= eps
    t = ((px - ax) * dx + (py - ay) * dy) / seg_len2
    if t < -eps or t > 1 + eps:
        return False
    cx = ax + t * dx
    cy = ay + t * dy
    return (px - cx) ** 2 + (py - cy) ** 2 <= eps * eps


def _segments_intersect_interior(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> tuple[float, float] | None:
    """Return intersection point if two segments cross away from endpoints."""
    x1, y1 = a
    x2, y2 = b
    x3, y3 = c
    x4, y4 = d
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-12:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / den
    if 1e-6 < t < 1 - 1e-6 and 1e-6 < u < 1 - 1e-6:
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


def _wire_segments(wire: WireItem) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    pts = wire.points
    if len(pts) < 2:
        return []
    return [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]


GRID_CELL = 2.54  # mm; schematic grid pitch


class _SegmentGrid:
    """Uniform grid over wire segments for point-on-segment queries.

    Each segment is registered in every cell overlapped by its bounding box,
    grown by the tolerance `_point_on_segment` accepts (EPS perpendicular and
    EPS * length along the segment axis), so a point query only has to look at
    the single cell containing the point.
    """

    __slots__ = ("cell", "cells")

    def __init__(self, cell: float = GRID_CELL) -> None:
        self.cell = cell
        self.cells: dict[tuple[int, int], list[tuple[int, float, float, float, float]]] = {}

    def add(self, owner: int, a: tuple[float, float], b: tuple[float, float]) -> None:
        ax, ay = a
        bx, by = b
        margin = EPS * (1.0 + math.hypot(bx - ax, by - ay)) + 1e-9
        c = self.cell
        x0 = math.floor((min(ax, bx) - margin) / c)
        x1 = math.floor((max(ax, bx) + margin) / c)
        y0 = math.floor((min(ay, by) - margin) / c)
        y1 = math.floor((max(ay, by) + margin) / c)
        rec = (owner, ax, ay, bx, by)
        cells = self.cells
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                lst = cells.get((cx, cy))
                if lst is None:
                    cells[(cx, cy)] = [rec]
                else:
                    lst.append(rec)

    def owners_at(self, px: float, py: float, skip: int = -1) -> list[int]:
        """Owners (in insertion order, unique) of segments passing through a point."""
        c = self.cell
        lst = self.cells.get((math.floor(px / c), math.floor(py / c)))
        if not lst:
            return []
        out: list[int] = []
        for owner, ax, ay, bx, by in lst:
            if owner == skip or owner in out:
                continue
            if _point_on_segment(px, py, ax, ay, bx, by):
                out.append(owner)
        return out


def _build_grid(segment_lists: list[list[tuple[tuple[float, float], tuple[float, float]]]]) -> _SegmentGrid:
    grid = _SegmentGrid()
    for owner, segs in enumerate(segment_lists):
        for a, b in segs:
            grid.add(owner, a, b)
    return grid


# --- bus label syntax -----------------------------------------------------
#
# KiCad bus labels come in two flavours:
#   vector  PREFIX[a..b]SUFFIX     -> PREFIXaSUFFIX .. PREFIXbSUFFIX
#   group   PREFIX{M1 M2,M3 ...}   -> members, each a plain name, a vector or a
#                                     bus alias; with a PREFIX the member nets
#                                     are named PREFIX.M (KiCad 6+ naming).
# A label whose whole text is a bus alias name is treated as `{ALIAS}`.
# Braces of text markup (`~{overbar}`, `^{sup}`, `_{sub}`, `${VAR}`) are not
# group braces.

_VECTOR_RE = re.compile(r"^([^\[\]\s]*)\[(\d+)\.\.(\d+)\]([^\[\]\s]*)$")
_MAX_VECTOR = 4096

# A bus member: (match key, full net name). The key is ("v", index) for vector
# members and ("g", local name) for group members; KiCad matches members of
# vector buses by index and of group buses by (unprefixed) name.
BusMember = tuple[tuple[str, Any], str]


def _parse_vector(text: str) -> list[BusMember] | None:
    m = _VECTOR_RE.match(text)
    if not m:
        return None
    prefix, a, b, suffix = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)
    lo, hi = min(a, b), max(a, b)
    if hi - lo > _MAX_VECTOR:
        return None
    return [(("v", i), f"{prefix}{i}{suffix}") for i in range(lo, hi + 1)]


def _split_group(text: str) -> tuple[str, str] | None:
    """Split `PREFIX{body}` into (prefix, body), ignoring markup braces."""
    depth = 0
    open_idx = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0 and open_idx < 0 and (i == 0 or text[i - 1] not in "~^_$"):
                open_idx = i
                depth = 1
                continue
            if open_idx >= 0:
                depth += 1
        elif ch == "}" and open_idx >= 0:
            depth -= 1
            if depth == 0:
                if i != len(text) - 1:
                    return None
                prefix = text[:open_idx]
                if any(c.isspace() for c in prefix):
                    return None
                return prefix, text[open_idx + 1 : i]
    return None


# KiCad text escape tokens ("A{slash}B"); a label ending in one is no group.
_ESCAPE_TOKENS = {
    "slash", "backslash", "dblquote", "quote", "lt", "gt", "colon", "space", "tab", "return",
    "brace", "comma", "bar", "dollar", "tilde", "caret",
}


def _group_tokens(body: str) -> list[str]:
    out: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in body:
        if ch in "{[":
            depth += 1
        elif ch in "}]":
            depth = max(0, depth - 1)
        if depth == 0 and (ch.isspace() or ch == ","):
            if cur:
                out.append("".join(cur))
                cur = []
            continue
        cur.append(ch)
    if cur:
        out.append("".join(cur))
    return out


def _alias_leaves(name: str, aliases: dict[str, list[str]], seen: frozenset[str]) -> list[str]:
    """Flatten a bus alias to leaf net names (members may be vectors/aliases)."""
    out: list[str] = []
    for member in aliases.get(name, []):
        if member in aliases and member not in seen:
            out.extend(_alias_leaves(member, aliases, seen | {member}))
            continue
        vec = _parse_vector(member)
        if vec is not None:
            out.extend(n for _k, n in vec)
        else:
            out.append(member)
    return out


def parse_bus_label(text: str, aliases: dict[str, list[str]] | None = None) -> list[BusMember] | None:
    """Expand a bus label to its members, or return None for an ordinary net label."""
    if not text:
        return None
    aliases = aliases or {}
    split = _split_group(text)
    if split is not None and split[1] in _ESCAPE_TOKENS:
        split = None
    if split is None:
        vec = _parse_vector(text)
        if vec is not None:
            return vec
        if text in aliases:
            split = ("", text)
        else:
            return None
    prefix, body = split
    leaves: list[str] = []
    for tok in _group_tokens(body):
        if tok in aliases:
            leaves.extend(_alias_leaves(tok, aliases, frozenset({tok})))
            continue
        sub = _parse_vector(tok)
        if sub is not None:
            leaves.extend(n for _k, n in sub)
        else:
            leaves.append(tok)
    members: list[BusMember] = []
    seen: set[str] = set()
    for leaf in leaves:
        if leaf in seen:
            continue
        seen.add(leaf)
        members.append((("g", leaf), f"{prefix}.{leaf}" if prefix else leaf))
    return members


def _sheet_bus_aliases(data: SheetFileData) -> dict[str, list[str]]:
    aliases = getattr(data, "bus_aliases", None)
    if isinstance(aliases, dict):
        return {str(k): [str(m) for m in v] for k, v in aliases.items()}
    # Fallback for parsers that do not expose aliases: read the raw tree.
    out: dict[str, list[str]] = {}
    for node in getattr(data, "raw", None) or []:
        if isinstance(node, list) and node and node[0] == "bus_alias" and len(node) > 1:
            members: list[str] = []
            for sub in node[2:]:
                if isinstance(sub, list) and sub and sub[0] == "members":
                    members.extend(str(m) for m in sub[1:] if isinstance(m, str))
            out[str(node[1])] = members
    return out


# --- naming helpers -------------------------------------------------------

_PIN_TYPE_NC = "no_connect"


def _unit_letter(unit: int) -> str:
    """KiCad sub-reference: 1 -> A, 26 -> Z, 27 -> AA."""
    out = ""
    n = max(1, unit)
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(ord("A") + r) + out
    return out


def _lib_unit_count(lib: LibSymbol) -> int:
    units = {sub.unit for sub in lib.sub_symbols if sub.unit and sub.unit > 0}
    return max(units) if units else 1


def _shown_pin_name(name: str) -> str:
    return "" if name in ("", "~") else name


def _net_name_prefix(inst: InstanceRef) -> str:
    if not inst.path_names:
        return "/"
    return "/" + "/".join(inst.path_names) + "/"


# Bus driver priority (KiCad: global > local > hierarchical > sheet pin).
_BUS_PRIORITY = {"global": 4, "local": 3, "hierarchical": 2, "sheetpin": 1}


def build_connectivity(
    instances: dict[str, InstanceRef],
    order: list[str],
) -> dict[str, Any]:
    """Compute nets for all sheet instances.

    Returns a dictionary with:
    - nets: list of net definitions {id, name, kind, pins}
    - root_to_net: union root -> (net id, name, kind)
    - instance_items: per instance node maps, pin records and symbol refs
    - instance_nets: per instance {wires, labels, sheetpins, pins, junctions}
      item uuid -> (net id, net name); bus wires, bus labels and bus sheet pins
      carry no net and are absent
    - union_find: the union-find structure (debugging)

    Bus semantics follow KiCad: bus wires never join ordinary wires/pins; bus
    labels (`D[0..7]`, `{A B}`, `X{A B}`, aliases) do not form nets of their
    own. Each bus member connects by name to the same-named net in the
    member's scope (sheet-local for local/hierarchical labels and sheet pins,
    project-global for global labels), members of one bus are matched across
    its labels by vector index (vector buses) or name (group buses), and
    hierarchical bus pins connect members between parent and child sheets.

    Other KiCad rules: symbol pins connect only at wire end points (a wire
    running over a pin does not connect), no-connect type pins connect to
    nothing, hierarchical and global labels also join same-text local labels
    on their sheet, and hidden power-input pins of ordinary symbols join the
    global net named after the pin. Net names follow KiCad's driver choice;
    checked against `kicad-cli sch export netlist` (KiCad 10).
    """
    uf = UnionFind()

    # Global semantic nodes. Power symbol values and global labels share the
    # same namespace (in KiCad a global label named GND connects to power:GND).
    def global_node(name: str) -> str:
        key = f"netname:{name}"
        uf.add(key)
        return key

    def local_node(iid: str, name: str) -> str:
        key = f"{iid}|local:{name}"
        uf.add(key)
        return key

    # Bus aliases are project-wide in KiCad 7+ (stored per sheet, merged).
    aliases: dict[str, list[str]] = {}
    for iid in order:
        for name, members in _sheet_bus_aliases(instances[iid].data).items():
            aliases.setdefault(name, members)
    bus_cache: dict[str, list[BusMember] | None] = {}

    def bus_members(text: str) -> list[BusMember] | None:
        if text not in bus_cache:
            bus_cache[text] = parse_bus_label(text, aliases)
        return bus_cache[text]

    # First pass: per-instance geometry and basic unions.
    instance_items: dict[str, dict[str, Any]] = {}
    # (group member node, driver priority, sheet depth, member net name)
    bus_name_nodes: list[tuple[str, int, int, str]] = []
    # Hierarchical/sheet-pin bus members waiting for same-named sheet nets.
    pending_members: list[tuple[str, str, str]] = []

    for iid in order:
        inst = instances[iid]
        data = inst.data
        info: dict[str, Any] = {
            "wires": {},
            "labels": {},
            "sheetpins": {},
            "pins": {},
            "symbol_refs": {},
            "symbol_labels": {},
            "bus_items": {},
        }
        instance_items[iid] = info

        # Wire nodes and segments (buses are kept apart from wires).
        wlist: list[tuple[str, list[tuple[tuple[float, float], tuple[float, float]]]]] = []
        wire_uuid_of: dict[str, str] = {}
        blist: list[list[tuple[tuple[float, float], tuple[float, float]]]] = []
        for wire in data.wires:
            if len(wire.points) < 2:
                continue
            if wire.kind == "bus":
                blist.append(_wire_segments(wire))
                continue
            node = f"{iid}|wire|{wire.uuid}"
            uf.add(node)
            wlist.append((node, _wire_segments(wire)))
            wire_uuid_of[node] = wire.uuid
        info["wire_uuid_of"] = wire_uuid_of

        # Labels: local labels share a sheet-local name node; global labels
        # share a project-global name node. Bus labels are collected apart.
        # Bus items: (kind, text, x, y, item key); kind is the label kind or
        # "sheetpin", the key a label uuid or "block|pin" sheet pin key.
        bus_points: list[tuple[str, str, float, float, str]] = []
        for label in data.labels:
            if bus_members(label.text) is not None:
                bus_points.append((label.kind, label.text, label.x, label.y, label.uuid))
                continue
            node = f"{iid}|label|{label.uuid}"
            uf.add(node)
            info["labels"][label.uuid] = node
            if label.kind == "local":
                uf.union(node, local_node(iid, label.text))
            elif label.kind == "global":
                # Global labels also join same-text local labels on their
                # sheet (KiCad connects them by name).
                uf.union(node, global_node(label.text))
                uf.union(node, local_node(iid, label.text))
            elif label.kind == "hierarchical":
                # A hierarchical label is also a sheet-local name: it joins
                # local labels of the same text on its sheet (KiCad).
                uf.union(node, global_node(f"hier:{iid}:{label.text}"))
                uf.union(node, local_node(iid, label.text))

        # Placed symbols and pins.
        for sym in data.symbols:
            ref = symbol_instance_info(sym, inst.path)["reference"]
            info["symbol_refs"][sym.uuid] = ref
            lib = data.lib_symbols.get(sym.lib_id)
            if lib is None:
                continue
            unit = sym.unit or 1
            body_style = sym.body_style or 1
            power_sym = is_power_symbol(lib) and not is_pwr_flag(sym, lib)
            unit_suffix = _unit_letter(unit) if _lib_unit_count(lib) > 1 else ""
            pin_map: dict[str, str] = {}
            pin_records: list[dict[str, Any]] = []
            subs = selected_subsymbols(lib, unit, body_style)
            # Shown names used by more than one pin number (auto net naming
            # then appends the pad number, like KiCad).
            name_numbers: dict[str, set[str]] = {}
            for sub in subs:
                for pin in sub.pins:
                    if pin.kind != _PIN_TYPE_NC:
                        name_numbers.setdefault(_shown_pin_name(pin.name), set()).add(pin.number)
            for sub in subs:
                for pin in sub.pins:
                    node = f"{iid}|pin|{sym.uuid}|{pin.number}"
                    uf.add(node)
                    # A symbol can have repeated pin numbers (duplicate pins are
                    # jumpers); union them into the same logical pin node.
                    if pin.number in pin_map:
                        uf.union(node, pin_map[pin.number])
                    pin_map[pin.number] = node
                    p1, p2 = pin_geometry(pin, sym)
                    shown = _shown_pin_name(pin.name)
                    # Hidden power-input pins on ordinary symbols are global
                    # power connections named after the pin (legacy 74xx
                    # VCC/GND), like KiCad's SCH_PIN::IsGlobalPower().
                    hidden_power = (
                        not power_sym and pin.kind == "power_in" and bool(pin.hidden) and bool(shown)
                    )
                    pin_records.append(
                        {
                            "node": node,
                            "number": pin.number,
                            "name": pin.name,
                            "kind": pin.kind,
                            "x": p1[0],
                            "y": p1[1],
                            "ex": p2[0],
                            "ey": p2[1],
                            "hidden": pin.hidden,
                            "unit_suffix": unit_suffix,
                            "name_shared": len(name_numbers.get(shown, ())) > 1,
                            "hidden_power": hidden_power,
                        }
                    )
                    # Power symbols create a global net named by the Value.
                    if power_sym:
                        value = sym.properties.get("Value", {}).get("value", "")
                        if value:
                            uf.union(node, global_node(value))
                    elif hidden_power:
                        uf.union(node, global_node(shown))
            info["pins"][sym.uuid] = pin_map
            info.setdefault("pin_records", {})[sym.uuid] = pin_records

        # Sheet block pins in this instance (bus pins are bus items).
        for block in data.sheets:
            for pin in block.pins:
                if bus_members(pin.name) is not None:
                    bus_points.append(("sheetpin", pin.name, pin.x, pin.y, f"{block.uuid}|{pin.uuid or pin.name}"))
                    continue
                node = f"{iid}|sheetpin|{block.uuid}|{pin.uuid or pin.name}"
                uf.add(node)
                info["sheetpins"][f"{block.uuid}|{pin.uuid or pin.name}"] = node

        # Build point list: labels, pins, sheet pins.
        points: list[tuple[str, float, float]] = []
        pin_nodes: set[str] = set()
        for label in data.labels:
            node = info["labels"].get(label.uuid)
            if node is not None:
                points.append((node, label.x, label.y))
        for sym in data.symbols:
            for rec in info.get("pin_records", {}).get(sym.uuid, []):
                # No-connect type pins never connect to anything in KiCad
                # (SCH_PIN::ConnectionPropagatesTo), even when stacked.
                if rec["kind"] != _PIN_TYPE_NC:
                    points.append((rec["node"], rec["x"], rec["y"]))
                    pin_nodes.add(rec["node"])
        for block in data.sheets:
            for pin in block.pins:
                node = info["sheetpins"].get(f"{block.uuid}|{pin.uuid or pin.name}")
                if node is not None:
                    points.append((node, pin.x, pin.y))

        # 1) Union wires that touch/meet geometrically (endpoints/vertices on
        #    segments, or shared endpoints). Interior crossings do not connect
        #    unless a junction exists. A uniform grid keeps this near-linear.
        grid = _build_grid([segs for _n, segs in wlist])
        for a_idx, (na, segs_a) in enumerate(wlist):
            for vx, vy in _segment_vertices(segs_a):
                for b_idx in grid.owners_at(vx, vy, skip=a_idx):
                    uf.union(na, wlist[b_idx][0])

        # 2) Union point items with wires they touch and with each other at the
        #    same coordinate.
        #    Symbol pins connect only at wire end points/vertices: a wire
        #    passing over a pin does not connect to it (KiCad).
        for node, px, py in points:
            is_pin = node in pin_nodes
            for w_idx in grid.owners_at(px, py):
                if is_pin and not any(
                    abs(px - vx) <= EPS and abs(py - vy) <= EPS for vx, vy in _segment_vertices(wlist[w_idx][1])
                ):
                    continue
                uf.union(node, wlist[w_idx][0])
        point_index: dict[tuple[int, int], list[tuple[str, float, float]]] = {}
        bucket = 0.01  # mm
        for node, px, py in points:
            k = (round(px / bucket), round(py / bucket))
            point_index.setdefault(k, []).append((node, px, py))
        for node, px, py in points:
            kx, ky = round(px / bucket), round(py / bucket)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for other, ox, oy in point_index.get((kx + dx, ky + dy), []):
                        if other == node:
                            continue
                        if abs(px - ox) <= 0.005 and abs(py - oy) <= 0.005:
                            uf.union(node, other)

        # 3) Junctions connect every wire passing through their point. The hit
        #    list (in wire order) is kept for the junction net lookup below.
        junction_hits: dict[str, list[str]] = {}
        info["junction_hits"] = junction_hits
        bgrid = _build_grid(blist) if blist else None
        buf = UnionFind()  # bus geometry: "b<idx>" buses, "p<idx>" bus items
        for junc in data.junctions:
            jx, jy = junc["x"], junc["y"]
            hit = [wlist[i][0] for i in sorted(grid.owners_at(jx, jy))]
            junction_hits[junc["uuid"]] = hit
            for wnode in hit[1:]:
                uf.union(hit[0], wnode)
            # Junction also connects point items at that location.
            if hit:
                kx, ky = round(jx / bucket), round(jy / bucket)
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        for node, px, py in point_index.get((kx + dx, ky + dy), []):
                            if abs(px - jx) <= EPS and abs(py - jy) <= EPS:
                                uf.union(node, hit[0])
            if bgrid is not None:
                bhit = bgrid.owners_at(jx, jy)
                for b_idx in bhit[1:]:
                    buf.union(f"b{bhit[0]}", f"b{b_idx}")

        # 4) Bus geometry: buses touching each other form one bus; bus labels
        #    and bus sheet pins on a bus contribute its members.
        if bus_points:
            if bgrid is not None:
                for a_idx, segs_a in enumerate(blist):
                    buf.add(f"b{a_idx}")
                    for vx, vy in _segment_vertices(segs_a):
                        for b_idx in bgrid.owners_at(vx, vy, skip=a_idx):
                            buf.union(f"b{a_idx}", f"b{b_idx}")
            for p_idx, (_kind, _text, px, py, _key) in enumerate(bus_points):
                buf.add(f"p{p_idx}")
                if bgrid is not None:
                    for b_idx in bgrid.owners_at(px, py):
                        buf.union(f"p{p_idx}", f"b{b_idx}")
            groups: dict[str, list[int]] = {}
            for p_idx in range(len(bus_points)):
                groups.setdefault(buf.find(f"p{p_idx}"), []).append(p_idx)
            depth = len(inst.path_names)
            prefix = _net_name_prefix(inst)
            for gid, (_root, members_idx) in enumerate(sorted(groups.items(), key=lambda kv: kv[1][0])):
                drv = min(members_idx, key=lambda i: (-_BUS_PRIORITY.get(bus_points[i][0], 0), bus_points[i][1]))
                drv_kind = bus_points[drv][0]
                driver_members = dict(bus_members(bus_points[drv][1]) or [])
                # Group member nodes carry the driver's member name as a net
                # name candidate (KiCad names hierarchical bus member nets
                # after the bus driver's members).
                for key, name in driver_members.items():
                    gnode = f"{iid}|bus{gid}|{key[0]}:{key[1]}"
                    uf.add(gnode)
                    if drv_kind == "global":
                        uf.union(gnode, global_node(name))
                    else:
                        bus_name_nodes.append((gnode, _BUS_PRIORITY.get(drv_kind, 0), depth, prefix + name))
                for p_idx in members_idx:
                    kind, text, _x, _y, item_key = bus_points[p_idx]
                    info["bus_items"][item_key] = p_idx
                    for key, name in bus_members(text) or []:
                        inode = f"{iid}|bi{p_idx}|{name}"
                        uf.add(inode)
                        if key in driver_members:
                            uf.union(inode, f"{iid}|bus{gid}|{key[0]}:{key[1]}")
                        # Members meet same-named nets of their scope: global
                        # bus labels globally; local bus labels by sheet-local
                        # name (same-named local bus labels are one bus);
                        # hierarchical labels and sheet pins only when a net
                        # of that name exists on the sheet.
                        if kind == "global":
                            uf.union(inode, global_node(name))
                        elif kind == "local":
                            uf.union(inode, local_node(iid, name))
                        else:
                            pending_members.append((inode, iid, name))

    # Hierarchical/sheet-pin bus members join a same-named local label or
    # hierarchical label net on their sheet, if there is one.
    for inode, iid, name in pending_members:
        for named in (f"{iid}|local:{name}", f"netname:hier:{iid}:{name}"):
            if named in uf.parent:
                uf.union(inode, named)

    # 5) Hierarchical connection: parent sheet pin <-> child hier label. Bus
    #    pins connect member by member (by member name, as the texts match).
    for iid in order:
        inst = instances[iid]
        parent_id = inst.parent_id
        if not parent_id:
            continue
        parent = instances[parent_id]
        info = instance_items[iid]
        pinfo = instance_items[parent_id]
        block = next((b for b in parent.data.sheets if b.uuid == inst.sheet_uuid), None)
        if block is None:
            continue
        child_hier: dict[str, list[str]] = {}
        child_bus_hier: dict[str, list[int]] = {}
        for label in inst.data.labels:
            if label.kind != "hierarchical":
                continue
            node = info["labels"].get(label.uuid)
            if node is not None:
                child_hier.setdefault(label.text, []).append(node)
            elif label.uuid in info["bus_items"]:
                child_bus_hier.setdefault(label.text, []).append(info["bus_items"][label.uuid])
        for pin in block.pins:
            pkey = f"{block.uuid}|{pin.uuid or pin.name}"
            members = bus_members(pin.name)
            if members is not None:
                p_idx = pinfo["bus_items"].get(pkey)
                if p_idx is None:
                    continue
                for c_idx in child_bus_hier.get(pin.name, []):
                    for _key, name in members:
                        uf.union(f"{parent_id}|bi{p_idx}|{name}", f"{iid}|bi{c_idx}|{name}")
                continue
            pnode = pinfo["sheetpins"].get(pkey)
            if not pnode:
                continue
            for hnode in child_hier.get(pin.name, []):
                uf.union(pnode, hnode)

    # Collect metadata per union root.
    root_meta: dict[str, dict[str, Any]] = {}

    def meta(root: str) -> dict[str, Any]:
        m = root_meta.get(root)
        if m is None:
            m = {
                "power": set(),
                "glabels": set(),
                "locals": [],  # (inst_id, prefix, name, depth)
                "hier": [],  # (inst_id, prefix, name, depth)
                "pins": [],  # (inst_id, ref, pin_number, pin_name, sym_uuid, rec)
                "items": [],  # (inst_id, kind, item_id)
                "bus": [],  # (driver priority, depth, name)
            }
            root_meta[root] = m
        return m

    for iid in order:
        inst = instances[iid]
        info = instance_items[iid]
        data = inst.data
        prefix = _net_name_prefix(inst)
        depth = len(inst.path_names)

        # Labels and local/global/hier naming metadata.
        for label in data.labels:
            node = info["labels"].get(label.uuid)
            if node is None:
                continue
            r = uf.find(node)
            m = meta(r)
            if label.kind == "global":
                m["glabels"].add(label.text)
            elif label.kind == "hierarchical":
                m["hier"].append((iid, prefix, label.text, depth))
            else:
                m["locals"].append((iid, prefix, label.text, depth))
            m["items"].append((iid, "label", label.uuid))

        # Wires.
        for node, wire_uuid in info["wire_uuid_of"].items():
            meta(uf.find(node))["items"].append((iid, "wire", wire_uuid))

        # Power symbols.
        for sym in data.symbols:
            lib = data.lib_symbols.get(sym.lib_id)
            if not lib:
                continue
            ref = info["symbol_refs"].get(sym.uuid, "")
            value = sym.properties.get("Value", {}).get("value", "")
            if is_power_symbol(lib) and not is_pwr_flag(sym, lib) and value:
                # Find a pin node for this symbol to discover root.
                pin_nodes = list(info["pins"].get(sym.uuid, {}).values())
                if pin_nodes:
                    r = uf.find(pin_nodes[0])
                    meta(r)["power"].add(value)
            # Record all component pins.
            for rec in info.get("pin_records", {}).get(sym.uuid, []):
                r = uf.find(rec["node"])
                m = meta(r)
                if rec.get("hidden_power"):
                    m["power"].add(_shown_pin_name(rec["name"]))
                m["pins"].append((iid, ref, rec["number"], rec["name"], sym.uuid, rec))
                m["items"].append((iid, "pin", f"{sym.uuid}|{rec['number']}"))

        # Sheet pins.
        for block in data.sheets:
            for pin in block.pins:
                node = info["sheetpins"].get(f"{block.uuid}|{pin.uuid or pin.name}")
                if not node:
                    continue
                r = uf.find(node)
                meta(r)["items"].append((iid, "sheetpin", f"{pin.uuid or pin.name}"))

    for gnode, prio, depth, name in bus_name_nodes:
        meta(uf.find(gnode))["bus"].append((prio, depth, name))

    # Assign net IDs and canonical names.
    entries: list[tuple[str, dict[str, Any]]] = []
    for root, m in root_meta.items():
        if not m["items"] and not m["power"] and not m["pins"]:
            continue
        entries.append((root, m))

    def pin_net_name(ref: str, number: str, name: str, rec: dict[str, Any], unconnected: bool) -> str:
        # KiCad SCH_PIN::GetDefaultNetName(): the pin name when it is shown
        # and differs from the number, plus "-PadN" when the net is
        # unconnected or the name is used by several pins of the unit.
        unconnected = unconnected or rec.get("kind") == _PIN_TYPE_NC
        head = "unconnected-(" if unconnected else "Net-("
        ref_full = f"{ref}{rec.get('unit_suffix', '')}"
        shown = _shown_pin_name(name)
        if shown and shown != number:
            tail = f"-{shown}"
            if unconnected or rec.get("name_shared"):
                tail += f"-Pad{number}"
        else:
            tail = f"-Pad{number}"
        return f"{head}{ref_full}{tail})"

    def name_for(m: dict[str, Any]) -> tuple[str, str]:
        if m["power"]:
            return sorted(m["power"])[0], "power"
        if m["glabels"]:
            return sorted(m["glabels"])[0], "global"
        # Among labels of one kind KiCad prefers the driver closest to the
        # root sheet; ties are broken alphabetically.
        if m["bus"]:
            # Nets carried by a bus are named after the strongest bus
            # driver's member (shallowest sheet, then alphabetical); this
            # matches KiCad, which renames bus member nets after the bus.
            best = min((-prio, depth, name) for prio, depth, name in m["bus"])
            return best[2], "local" if best[0] == -_BUS_PRIORITY["local"] else "hierarchical"
        if m["locals"]:
            return min((depth, prefix + name) for _i, prefix, name, depth in m["locals"])[1], "local"
        if m["hier"]:
            return min((depth, prefix + name) for _i, prefix, name, depth in m["hier"])[1], "hierarchical"
        # Auto name from a component pin (KiCad SCH_PIN::GetDefaultNetName):
        # "Net-(REF-PinName)", "Net-(REF-PadN)" for unnamed pins, and
        # "unconnected-(...)" when the pin is alone on its net.
        if m["pins"]:
            # Pins of power symbols / PWR_FLAGs ("#" references) are not net
            # name drivers. KiCad prefers names without "-Pad", then the
            # alphabetically lowest name.
            real = [p for p in m["pins"] if not str(p[1]).startswith("#")] or m["pins"]
            single = len({(p[0], p[4], p[2]) for p in m["pins"]}) == 1
            names = [pin_net_name(p[1], p[2], p[3], p[5], single) for p in real]
            return min(names, key=lambda n: ("-Pad" in n, n)), "auto"
        return "unconnected", "auto"

    named: list[tuple[str, dict[str, Any], str, str]] = []
    for root, m in entries:
        n, kind = name_for(m)
        named.append((root, m, n, kind))
    named.sort(key=lambda x: (x[3], x[2], x[0]))

    used_names: dict[str, int] = {}
    root_to_net: dict[str, tuple[int, str, str]] = {}
    nets: list[dict[str, Any]] = []
    for root, m, name, kind in named:
        base = name
        count = used_names.get(base, 0)
        used_names[base] = count + 1
        if count:
            # A duplicate local/auto name means separate nets; disambiguate.
            name = f"{base}#{count + 1}"
        net_id = len(nets) + 1
        root_to_net[root] = (net_id, name, kind)
        nets.append(
            {
                "id": net_id,
                "name": name,
                "kind": kind,
                "pins": [
                    {"ref": ref, "pin": number, "name": pname}
                    for (_iid, ref, number, pname, _s, _r) in m["pins"]
                ],
            }
        )

    # Assign per-instance net ids for items and pins. Sheet files can be
    # instantiated multiple times, so items are immutable and nets live in a
    # per-instance map keyed by item uuid.
    instance_nets: dict[str, dict[str, Any]] = {}
    for iid in order:
        inst = instances[iid]
        info = instance_items[iid]
        data = inst.data
        nets_for_inst: dict[str, Any] = {
            "wires": {},
            "labels": {},
            "sheetpins": {},
            "pins": {},
            "junctions": {},
        }
        instance_nets[iid] = nets_for_inst
        wire_nets = nets_for_inst["wires"]
        for node, wire_uuid in info["wire_uuid_of"].items():
            hit = root_to_net.get(uf.find(node))
            if hit is not None:
                wire_nets[wire_uuid] = (hit[0], hit[1])
        for label in data.labels:
            node = info["labels"].get(label.uuid)
            if node is None:
                continue
            hit = root_to_net.get(uf.find(node))
            if hit is not None:
                nets_for_inst["labels"][label.uuid] = (hit[0], hit[1])
        for pkey, node in info["sheetpins"].items():
            hit = root_to_net.get(uf.find(node))
            if hit is not None:
                nets_for_inst["sheetpins"][pkey] = (hit[0], hit[1])
        for sym in data.symbols:
            pin_map = info["pins"].get(sym.uuid, {})
            sym_map: dict[str, tuple[int, str]] = {}
            first_rec: dict[str, dict[str, Any]] = {}
            for x in info.get("pin_records", {}).get(sym.uuid, []):
                first_rec.setdefault(x["number"], x)
            for number, node in pin_map.items():
                hit = root_to_net.get(uf.find(node))
                if hit is not None:
                    sym_map[number] = (hit[0], hit[1])
                    rec = first_rec.get(number)
                    if rec is not None:
                        rec["net"], rec["net_name"] = hit[0], hit[1]
            nets_for_inst["pins"][sym.uuid] = sym_map
        # Junction net lookup (for display/selection): first wire through the
        # junction (in wire order) that has a net, reusing the pass-3 hits.
        wire_uuid_of = info["wire_uuid_of"]
        junction_hits = info.get("junction_hits", {})
        for junc in data.junctions:
            for wnode in junction_hits.get(junc["uuid"], []):
                wnet = wire_nets.get(wire_uuid_of.get(wnode, ""))
                if wnet is not None:
                    nets_for_inst["junctions"][junc["uuid"]] = wnet
                    break

    return {
        "nets": nets,
        "root_to_net": root_to_net,
        "instance_items": instance_items,
        "instance_nets": instance_nets,
        "union_find": uf,
    }


def _segment_vertices(
    segs: list[tuple[tuple[float, float], tuple[float, float]]],
) -> list[tuple[float, float]]:
    if not segs:
        return []
    return [segs[0][0]] + [b for _a, b in segs]

