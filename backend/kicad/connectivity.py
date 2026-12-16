"""Schematic connectivity (union-find over geometry, labels and hierarchy)."""

from __future__ import annotations

import math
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


def _net_name_prefix(inst: InstanceRef) -> str:
    if not inst.path_names:
        return "/"
    return "/" + "/".join(inst.path_names) + "/"


def build_connectivity(
    instances: dict[str, InstanceRef],
    order: list[str],
) -> dict[str, Any]:
    """Compute nets for all sheet instances.

    Returns a dictionary with:
    - nets: list of net definitions {id, name, kind}
    - sheet_items: per instance {wires_net, labels_net, sheetpins_net, pins_net}
    - pin_nets: per instance dict symbol_uuid -> {pin_number: net_id}
    - symbol_refs: per instance dict symbol_uuid -> reference
    """
    uf = UnionFind()

    # Global semantic nodes. Power symbol values and global labels share the
    # same namespace (in KiCad a global label named GND connects to power:GND).
    def global_node(name: str) -> str:
        key = f"netname:{name}"
        uf.add(key)
        return key

    # First pass: per-instance geometry and basic unions.
    instance_items: dict[str, dict[str, Any]] = {}
    wire_nodes: dict[str, list[tuple[str, list[tuple[tuple[float, float], tuple[float, float]]]]]] = {}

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
        }
        instance_items[iid] = info

        # Wire nodes and segments.
        wires: list[tuple[str, WireItem]] = []
        for wire in data.wires:
            if len(wire.points) < 2:
                continue
            node = f"{iid}|wire|{wire.uuid}"
            uf.add(node)
            wires.append((node, wire))
        wire_nodes[iid] = [(node, _wire_segments(w)) for node, w in wires]

        # Labels: local labels share a sheet-local name node; global labels
        # share a project-global name node.
        local_name_nodes: dict[str, str] = {}
        for label in data.labels:
            node = f"{iid}|label|{label.uuid}"
            uf.add(node)
            info["labels"][label.uuid] = node
            if label.kind == "local":
                ln = local_name_nodes.get(label.text)
                if ln is None:
                    ln = f"{iid}|local:{label.text}"
                    uf.add(ln)
                    local_name_nodes[label.text] = ln
                uf.union(node, ln)
            elif label.kind == "global":
                uf.union(node, global_node(label.text))
            elif label.kind == "hierarchical":
                uf.union(node, global_node(f"hier:{iid}:{label.text}"))

        # Placed symbols and pins.
        for sym in data.symbols:
            ref = symbol_instance_info(sym, inst.path)["reference"]
            info["symbol_refs"][sym.uuid] = ref
            lib = data.lib_symbols.get(sym.lib_id)
            if lib is None:
                continue
            unit = sym.unit or 1
            body_style = sym.body_style or 1
            pin_map: dict[str, str] = {}
            pin_records: list[dict[str, Any]] = []
            for sub in selected_subsymbols(lib, unit, body_style):
                for pin in sub.pins:
                    node = f"{iid}|pin|{sym.uuid}|{pin.number}"
                    uf.add(node)
                    # A symbol can have repeated pin numbers (duplicate pins are
                    # jumpers); union them into the same logical pin node.
                    if pin.number in pin_map:
                        uf.union(node, pin_map[pin.number])
                    pin_map[pin.number] = node
                    p1, p2 = pin_geometry(pin, sym)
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
                        }
                    )
                    # Power symbols create a global net named by the Value.
                    if is_power_symbol(lib) and not is_pwr_flag(sym, lib):
                        value = sym.properties.get("Value", {}).get("value", "")
                        if value:
                            uf.union(node, global_node(value))
            info["pins"][sym.uuid] = pin_map
            info.setdefault("pin_records", {})[sym.uuid] = pin_records

        # Sheet block pins in this instance.
        for block in data.sheets:
            for pin in block.pins:
                node = f"{iid}|sheetpin|{block.uuid}|{pin.uuid or pin.name}"
                uf.add(node)
                info["sheetpins"][f"{block.uuid}|{pin.uuid or pin.name}"] = node
                # Track coordinate-based connections in the points list below.

        # Build point list: labels, pins, sheet pins, wire endpoints/vertices.
        points: list[tuple[str, float, float]] = []
        for label in data.labels:
            points.append((info["labels"][label.uuid], label.x, label.y))
        for sym in data.symbols:
            for rec in info.get("pin_records", {}).get(sym.uuid, []):
                points.append((rec["node"], rec["x"], rec["y"]))
        for block in data.sheets:
            for pin in block.pins:
                node = info["sheetpins"][f"{block.uuid}|{pin.uuid or pin.name}"]
                points.append((node, pin.x, pin.y))

        # 1) Union wires that touch/meet geometrically (endpoints/vertices on
        #    segments, or shared endpoints). Interior crossings do not connect
        #    unless a junction exists.
        wlist = wire_nodes[iid]
        for a_idx in range(len(wlist)):
            na, segs_a = wlist[a_idx]
            for b_idx in range(a_idx + 1, len(wlist)):
                nb, segs_b = wlist[b_idx]
                connected = False
                for (a1, a2) in segs_a:
                    if connected:
                        break
                    for (b1, b2) in segs_b:
                        if (
                            _point_on_segment(a1[0], a1[1], b1[0], b1[1], b2[0], b2[1])
                            or _point_on_segment(a2[0], a2[1], b1[0], b1[1], b2[0], b2[1])
                            or _point_on_segment(b1[0], b1[1], a1[0], a1[1], a2[0], a2[1])
                            or _point_on_segment(b2[0], b2[1], a1[0], a1[1], a2[0], a2[1])
                        ):
                            connected = True
                            break
                if connected:
                    uf.union(na, nb)

        # 2) Union point items with wires they touch and with each other at the
        #    same coordinate.
        for (node, px, py) in points:
            for wnode, segs in wlist:
                for a, b in segs:
                    if _point_on_segment(px, py, a[0], a[1], b[0], b[1]):
                        uf.union(node, wnode)
                        break
        # Points at identical locations connect (pin-to-pin, label-to-pin...).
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

        # 3) Junctions connect every wire passing through their point.
        for junc in data.junctions:
            jx, jy = junc["x"], junc["y"]
            hit: list[str] = []
            for wnode, segs in wlist:
                for a, b in segs:
                    if _point_on_segment(jx, jy, a[0], a[1], b[0], b[1]):
                        hit.append(wnode)
                        break
            for wnode in hit[1:]:
                uf.union(hit[0], wnode)
            # Junction also connects point items at that location.
            for node, px, py in points:
                if abs(px - jx) <= EPS and abs(py - jy) <= EPS:
                    if hit:
                        uf.union(node, hit[0])

    # 4) Hierarchical connection: parent sheet pin <-> child hier label.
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
        for label in inst.data.labels:
            if label.kind == "hierarchical":
                child_hier.setdefault(label.text, []).append(info["labels"][label.uuid])
        for pin in block.pins:
            pnode = pinfo["sheetpins"].get(f"{block.uuid}|{pin.uuid or pin.name}")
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
                "locals": [],  # (inst_id, prefix, name)
                "hier": [],  # (inst_id, prefix, name)
                "pins": [],  # (inst_id, ref, pin_number, pin_name)
                "items": [],  # (inst_id, kind, item_id)
            }
            root_meta[root] = m
        return m

    for iid in order:
        inst = instances[iid]
        info = instance_items[iid]
        data = inst.data
        prefix = _net_name_prefix(inst)

        # Labels and local/global/hier naming metadata.
        for label in data.labels:
            node = info["labels"][label.uuid]
            r = uf.find(node)
            m = meta(r)
            if label.kind == "global":
                m["glabels"].add(label.text)
            elif label.kind == "hierarchical":
                m["hier"].append((iid, prefix, label.text))
            else:
                m["locals"].append((iid, prefix, label.text))
            m["items"].append((iid, "label", label.uuid))

        # Wires.
        for wire in data.wires:
            if len(wire.points) < 2:
                continue
            node = info["wires"].get(wire.uuid) or f"{iid}|wire|{wire.uuid}"
            r = uf.find(node)
            meta(r)["items"].append((iid, "wire", wire.uuid))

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
                meta(r)["pins"].append((iid, ref, rec["number"], rec["name"], sym.uuid, rec))
                meta(r)["items"].append((iid, "pin", f"{sym.uuid}|{rec['number']}"))

        # Sheet pins.
        for block in data.sheets:
            for pin in block.pins:
                node = info["sheetpins"].get(f"{block.uuid}|{pin.uuid or pin.name}")
                if not node:
                    continue
                r = uf.find(node)
                meta(r)["items"].append((iid, "sheetpin", f"{pin.uuid or pin.name}"))

    # Assign net IDs and canonical names.
    # Deterministic ordering of roots: by kind/name.
    entries: list[tuple[str, dict[str, Any]]] = []
    for root, m in root_meta.items():
        if not m["items"] and not m["power"] and not m["pins"]:
            continue
        entries.append((root, m))

    def name_for(m: dict[str, Any]) -> tuple[str, str]:
        if m["power"]:
            return sorted(m["power"])[0], "power"
        if m["glabels"]:
            return sorted(m["glabels"])[0], "global"
        if m["locals"]:
            names = sorted({prefix + name for _, prefix, name in m["locals"]})
            return names[0], "local"
        if m["hier"]:
            names = sorted({prefix + name for _, prefix, name in m["hier"]})
            return names[0], "hierarchical"
        # Auto name from first component pin.
        if m["pins"]:
            iid, ref, number, name, sym_uuid, rec = sorted(m["pins"], key=lambda p: (str(p[1]), str(p[2])))[0]
            if name:
                return f"Net-({ref}-{name})", "auto"
            return f"Net-({ref}-Pad{number})", "auto"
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
        for wire in data.wires:
            if len(wire.points) < 2:
                continue
            node = f"{iid}|wire|{wire.uuid}"
            r = uf.find(node)
            if r in root_to_net:
                _nid, nname, _kind = root_to_net[r]
                nets_for_inst["wires"][wire.uuid] = (_nid, nname)
        for label in data.labels:
            node = info["labels"][label.uuid]
            r = uf.find(node)
            if r in root_to_net:
                _nid, nname, _kind = root_to_net[r]
                nets_for_inst["labels"][label.uuid] = (_nid, nname)
        for block in data.sheets:
            for pin in block.pins:
                pkey = f"{block.uuid}|{pin.uuid or pin.name}"
                node = info["sheetpins"].get(pkey)
                if node:
                    r = uf.find(node)
                    if r in root_to_net:
                        _nid, nname, _kind = root_to_net[r]
                        nets_for_inst["sheetpins"][pkey] = (_nid, nname)
        for sym in data.symbols:
            pin_map = info["pins"].get(sym.uuid, {})
            sym_map: dict[str, tuple[int, str]] = {}
            for number, node in pin_map.items():
                r = uf.find(node)
                if r in root_to_net:
                    _nid, nname, _kind = root_to_net[r]
                    sym_map[number] = (_nid, nname)
                    rec = next(
                        (x for x in info.get("pin_records", {}).get(sym.uuid, []) if x["number"] == number),
                        None,
                    )
                    if rec is not None:
                        rec["net"], rec["net_name"] = _nid, nname
            nets_for_inst["pins"][sym.uuid] = sym_map
        # Junction net lookup (for display/selection).
        for junc in data.junctions:
            jx, jy = junc["x"], junc["y"]
            for wire in data.wires:
                wnet = nets_for_inst["wires"].get(wire.uuid)
                if wnet is None or len(wire.points) < 2:
                    continue
                if any(_point_on_segment(jx, jy, a[0], a[1], b[0], b[1]) for a, b in _wire_segments(wire)):
                    nets_for_inst["junctions"][junc["uuid"]] = wnet
                    break

    return {
        "nets": nets,
        "root_to_net": root_to_net,
        "instance_items": instance_items,
        "instance_nets": instance_nets,
        "union_find": uf,
    }
