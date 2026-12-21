"""Schematic <-> PCB link map for synchronized split view."""

from __future__ import annotations

from typing import Any

from .project import ProjectData


def _signature(pins: set[tuple[str, str]]) -> set[tuple[str, str]]:
    return {(ref, str(pin)) for ref, pin in pins if ref and not ref.startswith("#")}


def build_link_map(project: ProjectData, pcb_scene: dict[str, Any] | None) -> dict[str, Any]:
    sch_refs: dict[str, dict[str, Any]] = {}
    for iid in project.sheet_order:
        inst = project.sheets[iid]
        info = project.connectivity["instance_items"][iid]
        for sym in inst.data.symbols:
            ref = info.get("symbol_refs", {}).get(sym.uuid, "")
            if not ref or ref.startswith("#"):
                continue
            entry = sch_refs.setdefault(ref, {"symbols": [], "footprints": []})
            props = sym.properties
            entry["symbols"].append(
                {
                    "uuid": sym.uuid,
                    "sheet": iid,
                    "sheetName": inst.name,
                    "value": props.get("Value", {}).get("value", ""),
                    "footprint": props.get("Footprint", {}).get("value", ""),
                    "libId": sym.lib_id,
                }
            )

    pcb_refs: dict[str, dict[str, Any]] = {}
    pcb_nets: list[dict[str, Any]] = []
    pcb_net_pins: dict[int, set[tuple[str, str]]] = {}
    if pcb_scene:
        board_name = pcb_scene.get("file", "")
        for fp in pcb_scene.get("footprints", []):
            ref = fp.get("ref") or ""
            if not ref:
                continue
            pcb_refs[ref] = {
                "uuid": fp.get("id"),
                "ref": ref,
                "board": board_name,
                "value": fp.get("value", ""),
                "libName": fp.get("libName", ""),
                "layer": fp.get("layer", ""),
                "dnp": fp.get("dnp", False),
            }
        pcb_nets = list(pcb_scene.get("nets", []))
        for pad in pcb_scene.get("pads", []):
            nid = pad.get("net")
            ref = pad.get("ref") or ""
            if nid is None or not ref:
                continue
            pcb_net_pins.setdefault(nid, set()).add((ref, str(pad.get("number", ""))))

    # Merge refs (schemas)
    refs: dict[str, dict[str, Any]] = {}
    all_ref_names = sorted(set(sch_refs) | set(pcb_refs))
    for ref in all_ref_names:
        s = sch_refs.get(ref)
        p = pcb_refs.get(ref)
        refs[ref] = {
            "symbols": s["symbols"] if s else [],
            "footprints": [p] if p else [],
            "matched": bool(s and p),
            "schematicName": ref if s else None,
            "pcbName": ref if p else None,
        }

    # Schematic net pins from connectivity nets.
    sch_nets = project.connectivity["nets"]
    sch_pin_sets: dict[int, set[tuple[str, str]]] = {}
    for n in sch_nets:
        pins: set[tuple[str, str]] = set()
        for pin in n.get("pins", []):
            ref = pin.get("ref", "")
            if ref and not ref.startswith("#"):
                pins.add((ref, str(pin.get("pin", ""))))
        sch_pin_sets[n["id"]] = pins

    # Exact name matches.
    sch_by_name = {n["name"]: n for n in sch_nets}
    pcb_by_name = {n["name"]: n for n in pcb_nets}
    matched_sch: dict[int, dict[str, Any]] = {}
    used_pcb: set[int] = set()
    for n in sch_nets:
        p = pcb_by_name.get(n["name"])
        if p is not None:
            matched_sch[n["id"]] = {
                "matchBy": "name",
                "pcbNetId": p["id"],
                "pcbName": p["name"],
                "pcbNet": p,
            }
            used_pcb.add(p["id"])

    # Normalized-name matching: KiCad revisions sometimes differ by a leading
    # slash on local/global nets (e.g. "/C1H" vs "C1H"), and older boards
    # escape '/' in pin-derived names as "{slash}" ("Net-(U1-EN{slash}UVLO)")
    # where the schematic side (KiCad 10 naming) keeps '/'.
    def norm_name(name: str) -> str:
        return name.replace("{slash}", "/").strip().lstrip("/").lower()

    used_pcb_norm = {norm_name(p["name"]) for p in pcb_nets if p["id"] in used_pcb}
    sch_norm_groups: dict[str, list[dict]] = {}
    pcb_norm_groups: dict[str, list[dict]] = {}
    for n in sch_nets:
        if n["id"] in matched_sch:
            continue
        sch_norm_groups.setdefault(norm_name(n["name"]), []).append(n)
    for p in pcb_nets:
        if p["id"] in used_pcb:
            continue
        pcb_norm_groups.setdefault(norm_name(p["name"]), []).append(p)
    for norm, s_group in sch_norm_groups.items():
        p_group = pcb_norm_groups.get(norm, [])
        if len(s_group) == 1 and len(p_group) == 1 and p_group[0]["id"] not in used_pcb:
            sn, pn = s_group[0], p_group[0]
            matched_sch[sn["id"]] = {
                "matchBy": "normalized",
                "pcbNetId": pn["id"],
                "pcbName": pn["name"],
                "pcbNet": pn,
            }
            used_pcb.add(pn["id"])

    # Pin-signature matching for unmatched nets (renamed nets between sch/pcb).
    # Candidate board nets are found through a pad -> board net index, so the
    # cost is proportional to the pins involved, not sch nets x board nets.
    pcb_by_id: dict[int, dict[str, Any]] = {}
    for p in pcb_nets:
        pcb_by_id.setdefault(p["id"], p)
    pad_to_pcb: dict[tuple[str, str], set[int]] = {}
    for pid, ps in pcb_net_pins.items():
        for pad in ps:
            pad_to_pcb.setdefault(pad, set()).add(pid)
    unmatched_sch = [n for n in sch_nets if n["id"] not in matched_sch and sch_pin_sets.get(n["id"])]
    candidates: list[tuple[float, int, int, set[tuple[str, str]]]] = []
    for sn in unmatched_sch:
        ss = sch_pin_sets[sn["id"]]
        pids: set[int] = set()
        for pad in ss:
            pids |= pad_to_pcb.get(pad, set())
        for pid in sorted(pids):
            if pid in used_pcb or pid not in pcb_by_id:
                continue
            ps = pcb_net_pins.get(pid, set())
            inter = ss & ps
            if not inter:
                continue
            if len(ss) == 1 or len(ps) == 1:
                # Single-pin nets (e.g. "unconnected-(...)" vs an older
                # "Net-(...)" name) match only when the pin sets are equal.
                if ss == ps:
                    candidates.append((1.0, sn["id"], pid, inter))
                continue
            ratio = len(inter) / max(len(ss), len(ps))
            union = len(ss | ps)
            jaccard = len(inter) / union if union else 0.0
            if len(inter) >= 2 and (ratio >= 0.75 or jaccard >= 0.6):
                candidates.append((len(inter) + jaccard, sn["id"], pid, inter))
    candidates.sort(reverse=True)
    used_sch_pin: set[int] = set()
    for _score, sid, pid, inter in candidates:
        if sid in used_sch_pin or pid in used_pcb or sid in matched_sch:
            continue
        pn = pcb_by_id.get(pid)
        if not pn:
            continue
        matched_sch[sid] = {
            "matchBy": "pins",
            "pcbNetId": pid,
            "pcbName": pn["name"],
            "pcbNet": pn,
            "sharedPins": sorted([list(p) for p in inter]),
        }
        used_pcb.add(pid)
        used_sch_pin.add(sid)

    nets: dict[str, dict[str, Any]] = {}
    unmatched_sch_nets: list[dict[str, Any]] = []
    for sn in sch_nets:
        m = matched_sch.get(sn["id"])
        if m:
            pn = m["pcbNet"]
            nets[sn["name"]] = {
                "schematicNetId": sn["id"],
                "schematicName": sn["name"],
                "schematicKind": sn.get("kind"),
                "pcbNetId": pn["id"],
                "pcbName": pn["name"],
                "matchBy": m["matchBy"],
                "sharedPins": m.get("sharedPins"),
            }
        else:
            unmatched_sch_nets.append(
                {
                    "name": sn["name"],
                    "id": sn["id"],
                    "kind": sn.get("kind"),
                    "pinCount": len(sch_pin_sets.get(sn["id"], set())),
                }
            )
    unmatched_pcb_nets: list[dict[str, Any]] = []
    net_to_sch_id = {v["pcbNetId"]: v["schematicNetId"] for v in nets.values() if v.get("pcbNetId")}
    for pn in pcb_nets:
        if pn["id"] in used_pcb:
            continue
        unmatched_pcb_nets.append(
            {
                "name": pn["name"],
                "id": pn["id"],
                "class": pn.get("class"),
                "pinCount": pn.get("pinCount"),
                "trackCount": pn.get("trackCount"),
                "viaCount": pn.get("viaCount"),
                "length": pn.get("length"),
                "layers": pn.get("layers") or [],
            }
        )
        # Expose PCB-only nets so the PCB pane can still highlight them.
        key = pn["name"]
        if key not in nets:
            nets[key] = {
                "schematicNetId": None,
                "schematicName": None,
                "schematicKind": None,
                "pcbNetId": pn["id"],
                "pcbName": pn["name"],
                "matchBy": None,
            }

    unmatched_sch_refs = [ref for ref, entry in refs.items() if entry["schematicName"] and not entry["footprints"]]
    unmatched_pcb_refs = [ref for ref, entry in refs.items() if entry["pcbName"] and not entry["symbols"]]
    # Ref-only names lists (pcb-only refs not in refs? handled)
    has_mismatch = bool(unmatched_sch_nets or unmatched_pcb_nets or unmatched_sch_refs or unmatched_pcb_refs)
    mismatch: list[str] = []
    if unmatched_sch_nets:
        mismatch.append(f"{len(unmatched_sch_nets)} schematic nets not found on the board")
    if unmatched_pcb_nets:
        mismatch.append(f"{len(unmatched_pcb_nets)} board nets not found in the schematic")
    if unmatched_sch_refs:
        mismatch.append(f"{len(unmatched_sch_refs)} schematic symbols without a footprint")
    if unmatched_pcb_refs:
        mismatch.append(f"{len(unmatched_pcb_refs)} board footprints without a symbol")

    return {
        "projectId": project.id,
        "revision": project.revision,
        "status": "mismatch" if has_mismatch else "matched",
        "mismatch": mismatch,
        "hashes": project.file_hashes,
        "refs": refs,
        "nets": nets,
        "netToSchematic": net_to_sch_id,
        "unmatched": {
            "schematicRefs": unmatched_sch_refs,
            "pcbRefs": unmatched_pcb_refs,
            "schematicNets": unmatched_sch_nets,
            "pcbNets": unmatched_pcb_nets,
        },
    }
