"""Normalized scene builders for the browser."""

from __future__ import annotations

import fnmatch
import math
from typing import Any

from .project import ProjectData
from .schematic import (
    LibSymbol,
    is_power_symbol,
    is_pwr_flag,
    pin_geometry,
    selected_subsymbols,
    symbol_instance_info,
    transform_point,
)


def _bbox_tracker():
    minx = miny = float("inf")
    maxx = maxy = float("-inf")

    def add(x: float, y: float) -> None:
        nonlocal minx, miny, maxx, maxy
        if x < minx:
            minx = x
        if y < miny:
            miny = y
        if x > maxx:
            maxx = x
        if y > maxy:
            maxy = y

    def add_points(pts: list[tuple[float, float]] | list[list[float]]) -> None:
        for p in pts:
            add(float(p[0]), float(p[1]))

    def result(default_w: float = 420.0, default_h: float = 297.0) -> dict[str, float]:
        if minx == float("inf"):
            return {"x": 0.0, "y": 0.0, "w": default_w, "h": default_h}
        pad = 12.0
        return {
            "x": round(minx - pad, 3),
            "y": round(miny - pad, 3),
            "w": round(maxx - minx + 2 * pad, 3),
            "h": round(maxy - miny + 2 * pad, 3),
        }

    return add, add_points, result


def _class_for_net(name: str, patterns: list[dict[str, str]], classes: list[dict[str, Any]]) -> str:
    default = "Default"
    if classes and not any(c.get("name") == "Default" for c in classes):
        default = str(classes[0].get("name", "Default"))
    for pattern in patterns:
        pat = str(pattern.get("pattern", ""))
        if not pat:
            continue
        try:
            if fnmatch.fnmatchcase(name, pat):
                return str(pattern.get("netclass", default))
        except Exception:
            pass
    return default


def net_definitions(project: ProjectData) -> list[dict[str, Any]]:
    settings = project.settings
    patterns = settings.get("netclassPatterns") or []
    classes = settings.get("netClasses") or []
    net_colors = settings.get("netColors") or {}
    out: list[dict[str, Any]] = []
    for net in project.connectivity["nets"]:
        name = net["name"]
        cls = _class_for_net(name, patterns, classes)
        color = net_colors.get(name)
        out.append(
            {
                "id": net["id"],
                "name": name,
                "kind": net["kind"],
                "class": cls,
                "color": color,
                "pinCount": len(net.get("pins", [])),
            }
        )
    return out


def _symbol_scene(
    project: ProjectData,
    sheet_id: str,
    inst_data,
    inst_info: dict[str, Any],
    inst_nets: dict[str, Any],
    add,
    add_points,
) -> list[dict[str, Any]]:
    symbols_out: list[dict[str, Any]] = []
    for sym in inst_data.symbols:
        inst_info_sym = symbol_instance_info(sym, project.sheets[sheet_id].path)
        ref = inst_info_sym["reference"]
        lib: LibSymbol | None = inst_data.lib_symbols.get(sym.lib_id)
        props = sym.properties
        value = props.get("Value", {}).get("value", "")
        footprint = props.get("Footprint", {}).get("value", "")
        unit = sym.unit or 1
        body_style = sym.body_style or 1
        shapes_out: list[dict[str, Any]] = []
        bbox_pts: list[tuple[float, float]] = []

        if lib is not None:
            for sub in selected_subsymbols(lib, unit, body_style):
                for sh in sub.shapes:
                    if sh.kind == "polyline":
                        pts = [
                            transform_point(x, y, sym.x, sym.y, sym.angle, sym.mirror)
                            for x, y in sh.points
                        ]
                        if pts:
                            bbox_pts.extend(pts)
                            shapes_out.append(
                                {
                                    "type": "polyline",
                                    "points": [[round(x, 4), round(y, 4)] for x, y in pts],
                                    "width": sh.width,
                                    "fill": sh.fill,
                                    "strokeType": sh.stroke_type,
                                }
                            )
                    elif sh.kind == "circle":
                        cx, cy = transform_point(sh.x, sh.y, sym.x, sym.y, sym.angle, sym.mirror)
                        bbox_pts.extend([(cx - sh.radius, cy - sh.radius), (cx + sh.radius, cy + sh.radius)])
                        shapes_out.append(
                            {
                                "type": "circle",
                                "x": round(cx, 4),
                                "y": round(cy, 4),
                                "radius": sh.radius,
                                "width": sh.width,
                                "fill": sh.fill,
                                "strokeType": sh.stroke_type,
                            }
                        )
                    elif sh.kind == "text":
                        tx, ty = transform_point(sh.x, sh.y, sym.x, sym.y, sym.angle, sym.mirror)
                        bbox_pts.append((tx, ty))
                        shapes_out.append(
                            {
                                "type": "text",
                                "x": round(tx, 4),
                                "y": round(ty, 4),
                                "text": sh.text,
                                "angle": (sh.angle + sym.angle) % 360,
                                "fontSize": sh.font_size,
                                "justify": sh.justify,
                            }
                        )

        # Fields / properties.
        fields_out: list[dict[str, Any]] = []
        for pname, p in props.items():
            fields_out.append(
                {
                    "name": pname,
                    "value": p.get("value", ""),
                    "x": round(float(p.get("x", 0.0)), 4),
                    "y": round(float(p.get("y", 0.0)), 4),
                    "angle": float(p.get("angle", 0.0)),
                    "hidden": bool(p.get("hidden", False)),
                    "fontSize": float(p.get("font_size", 1.27)),
                    "justify": p.get("justify", ""),
                }
            )
            if not p.get("hidden"):
                add(float(p.get("x", 0.0)), float(p.get("y", 0.0)))
                bbox_pts.append((float(p.get("x", 0.0)), float(p.get("y", 0.0))))

        # Pins and pin nets (records from connectivity are per-instance).
        pin_nets = inst_nets.get("pins", {}).get(sym.uuid, {})
        pin_records_out: list[dict[str, Any]] = []
        lib_pin_map: dict[str, Any] = {}
        if lib is not None:
            for sub in selected_subsymbols(lib, unit, body_style):
                for pin in sub.pins:
                    lib_pin_map.setdefault(pin.number, pin)
        for rec in inst_info.get("pin_records", {}).get(sym.uuid, []):
            net_pair = pin_nets.get(rec["number"])
            lib_pin = lib_pin_map.get(rec["number"])
            pin_name = rec["name"]
            pin_kind = rec["kind"]
            pin_shape = lib_pin.shape if lib_pin else "line"
            alt_name = sym.pin_alternates.get(rec["number"])
            if alt_name:
                pin_name = alt_name
                alt = lib_pin.alternates.get(alt_name) if lib_pin else None
                if alt:
                    pin_kind, pin_shape = alt
            name_visible = True
            number_visible = True
            if lib is not None:
                name_visible = not (lib.pin_names_hidden or (lib_pin.name_hidden if lib_pin else False))
                number_visible = not (lib.pin_numbers_hidden or (lib_pin.number_hidden if lib_pin else False))
            if not rec.get("hidden"):
                add(rec["x"], rec["y"])
                bbox_pts.append((rec["x"], rec["y"]))
                bbox_pts.append((rec["ex"], rec["ey"]))
            pin_records_out.append(
                {
                    "number": rec["number"],
                    "name": pin_name,
                    "kind": pin_kind,
                    "shape": pin_shape,
                    "x": round(rec["x"], 4),
                    "y": round(rec["y"], 4),
                    "ex": round(rec["ex"], 4),
                    "ey": round(rec["ey"], 4),
                    "hidden": bool(rec.get("hidden")),
                    "showName": name_visible,
                    "showNumber": number_visible,
                    "net": net_pair[0] if net_pair else None,
                    "netName": net_pair[1] if net_pair else None,
                }
            )

        is_power = is_power_symbol(lib) and not is_pwr_flag(sym, lib)
        symbol_net = None
        symbol_net_name = None
        if pin_records_out:
            first_net = next((p for p in pin_records_out if p["net"] is not None), None)
            if first_net:
                symbol_net = first_net["net"]
                symbol_net_name = first_net["netName"]
        if bbox_pts:
            add_points(bbox_pts)
            sym_minx = min(p[0] for p in bbox_pts)
            sym_miny = min(p[1] for p in bbox_pts)
            sym_maxx = max(p[0] for p in bbox_pts)
            sym_maxy = max(p[1] for p in bbox_pts)
            sym_bbox = {
                "x": round(sym_minx, 3),
                "y": round(sym_miny, 3),
                "w": round(sym_maxx - sym_minx, 3),
                "h": round(sym_maxy - sym_miny, 3),
            }
        else:
            sym_bbox = {"x": sym.x - 1, "y": sym.y - 1, "w": 2, "h": 2}
        # A sheet that is used twice stores the name of one use only: show the one of this use.
        for f in fields_out:
            if f["name"] == "Reference" and ref:
                f["value"] = ref
        symbols_out.append(
            {
                "id": sym.uuid,
                "kind": "symbol",
                "libId": sym.lib_id,
                "ref": ref,
                "value": value,
                "footprint": footprint,
                "unit": unit,
                "bodyStyle": body_style,
                "x": sym.x,
                "y": sym.y,
                "angle": sym.angle,
                "mirror": sym.mirror,
                "dnp": sym.dnp,
                "inBom": sym.in_bom,
                "onBoard": sym.on_board,
                "power": is_power,
                "powerFlag": is_pwr_flag(sym, lib),
                "isPowerFlag": is_pwr_flag(sym, lib),
                "bbox": sym_bbox,
                "net": symbol_net,
                "netName": symbol_net_name,
                "fields": fields_out,
                "properties": {k: ref if k == "Reference" and ref else v.get("value", "") for k, v in props.items()},
                "shapes": shapes_out,
                "pins": pin_records_out,
                "showPinNames": not (lib.pin_names_hidden if lib else True),
                "showPinNumbers": not (lib.pin_numbers_hidden if lib else True),
                "pinNameOffset": 0.508 if lib is None or lib.pin_name_offset is None else lib.pin_name_offset,
            }
        )
    return symbols_out


def build_schematic_scene(project: ProjectData, sheet_id: str | None = None) -> dict[str, Any]:
    if sheet_id is None:
        sheet_id = project.root_sheet_id
    inst = project.sheets.get(sheet_id)
    if inst is None:
        raise KeyError(f"Unknown sheet: {sheet_id}")
    data = inst.data
    conn = project.connectivity
    inst_info = conn["instance_items"][sheet_id]
    inst_nets = conn["instance_nets"][sheet_id]
    add, add_points, bbox_result = _bbox_tracker()

    symbols = _symbol_scene(project, sheet_id, data, inst_info, inst_nets, add, add_points)

    wires_out: list[dict[str, Any]] = []
    for wire in data.wires:
        if len(wire.points) < 2:
            continue
        net_pair = inst_nets.get("wires", {}).get(wire.uuid)
        pts = [[round(x, 4), round(y, 4)] for x, y in wire.points]
        add_points(wire.points)
        wires_out.append(
            {
                "id": wire.uuid,
                "kind": wire.kind,
                "points": pts,
                "width": wire.width,
                "strokeType": wire.stroke_type,
                "net": net_pair[0] if net_pair else None,
                "netName": net_pair[1] if net_pair else None,
            }
        )

    labels_out: list[dict[str, Any]] = []
    for label in data.labels:
        net_pair = inst_nets.get("labels", {}).get(label.uuid)
        labels_out.append(
            {
                "id": label.uuid,
                "kind": label.kind,
                "text": label.text,
                "x": label.x,
                "y": label.y,
                "angle": label.angle,
                "shape": label.shape,
                "fontSize": label.font_size,
                "justify": label.justify,
                "hidden": label.hidden,
                "net": net_pair[0] if net_pair else None,
                "netName": net_pair[1] if net_pair else None,
            }
        )
        add(label.x, label.y)

    junctions_out: list[dict[str, Any]] = []
    for junc in data.junctions:
        net_pair = inst_nets.get("junctions", {}).get(junc["uuid"])
        junctions_out.append(
            {
                "id": junc["uuid"],
                "x": junc["x"],
                "y": junc["y"],
                "diameter": junc.get("diameter", 0.0),
                "net": net_pair[0] if net_pair else None,
                "netName": net_pair[1] if net_pair else None,
            }
        )
        add(junc["x"], junc["y"])

    # Child sheet symbols in this sheet.
    sheets_out: list[dict[str, Any]] = []
    child_by_uuid = {}
    for child_id in inst.children:
        child = project.sheets[child_id]
        child_by_uuid[child.sheet_uuid] = child
    for block in data.sheets:
        add(block.x, block.y)
        add(block.x + block.width, block.y + block.height)
        pins_out: list[dict[str, Any]] = []
        for pin in block.pins:
            pkey = f"{block.uuid}|{pin.uuid or pin.name}"
            net_pair = inst_nets.get("sheetpins", {}).get(pkey)
            pins_out.append(
                {
                    "name": pin.name,
                    "kind": pin.kind,
                    "x": pin.x,
                    "y": pin.y,
                    "angle": pin.angle,
                    "net": net_pair[0] if net_pair else None,
                    "netName": net_pair[1] if net_pair else None,
                }
            )
            add(pin.x, pin.y)
        child = child_by_uuid.get(block.uuid)
        sheets_out.append(
            {
                "id": block.uuid,
                "name": block.name,
                "file": block.file,
                "target": child.id if child else None,
                "page": child.page if child else block.page,
                "x": block.x,
                "y": block.y,
                "w": block.width,
                "h": block.height,
                "pins": pins_out,
            }
        )

    bus_entries_out = []
    for be in data.bus_entries:
        add(be["x"], be["y"])
        add(be["x"] + be["dx"], be["y"] + be["dy"])
        bus_entries_out.append(
            {
                "uuid": be.get("uuid", ""),
                "x": be["x"],
                "y": be["y"],
                "dx": be["dx"],
                "dy": be["dy"],
                "width": be.get("width", 0.0),
            }
        )

    no_connects_out = []
    for nc in data.no_connects:
        add(nc["x"], nc["y"])
        no_connects_out.append({"id": nc.get("uuid", ""), "x": nc["x"], "y": nc["y"]})

    texts_out = []
    for text in data.texts:
        add(text["x"], text["y"])
        texts_out.append(
            {
                "id": text.get("uuid", ""),
                "text": text["text"],
                "x": text["x"],
                "y": text["y"],
                "angle": text.get("angle", 0.0),
                "fontSize": text.get("font_size", 1.27),
                "justify": text.get("justify", ""),
                "hidden": bool(text.get("hidden")),
            }
        )

    polylines_out = []
    for pl in data.polylines:
        if not pl["points"]:
            continue
        add_points(pl["points"])
        polylines_out.append(
            {
                "id": pl.get("uuid", ""),
                "points": [[round(x, 4), round(y, 4)] for x, y in pl["points"]],
                "width": pl.get("width", 0.0),
                "strokeType": pl.get("stroke_type", "default"),
                "fill": pl.get("fill", "none"),
            }
        )

    extent = bbox_result(data.paper_size[0], data.paper_size[1])
    return {
        "kind": "schematic",
        "projectId": project.id,
        "file": inst.file,
        "sheetId": sheet_id,
        "sheetName": inst.name,
        "sheetPath": inst.path_names,
        "page": inst.page,
        "revision": project.revision,
        "paper": {"name": data.paper, "width": data.paper_size[0], "height": data.paper_size[1]},
        "titleBlock": data.title_block,
        "extent": extent,
        "symbols": symbols,
        "wires": wires_out,
        "labels": labels_out,
        "junctions": junctions_out,
        "sheets": sheets_out,
        "noConnects": no_connects_out,
        "busEntries": bus_entries_out,
        "texts": texts_out,
        "polylines": polylines_out,
        "nets": net_definitions(project),
        "netClassStyles": project.settings.get("netClasses") or [],
        "netColors": project.settings.get("netColors") or {},
        "sheetNets": {
            sid: sorted(
                {
                    v[0]
                    for group in ("wires", "labels", "sheetpins")
                    for v in (conn["instance_nets"][sid].get(group) or {}).values()
                }
                | {
                    v[0]
                    for sym_map in (conn["instance_nets"][sid].get("pins") or {}).values()
                    for v in sym_map.values()
                }
            )
            for sid in project.sheet_order
        },
    }
