"""Validate schematic connectivity against KiCad's own netlist export.

This test is opt-in: set KICAD_VIEWER_PILOT_PROJECT to a local KiCad project
directory. It is skipped automatically when that variable is unset, the
directory is missing, or kicad-cli is not installed.
"""

import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from kicad.project import discover_files, load_project

_pilot_env = os.environ.get("KICAD_VIEWER_PILOT_PROJECT", "").strip()
PILOT = Path(_pilot_env).expanduser().resolve() if _pilot_env else None
KICAD_CLI = shutil.which("kicad-cli")


pytestmark = pytest.mark.skipif(
    PILOT is None or not PILOT.exists() or not KICAD_CLI,
    reason="KICAD_VIEWER_PILOT_PROJECT and kicad-cli are required for this test",
)


def test_pilot_connectivity_matches_kicad_cli():
    assert PILOT is not None
    root_sch = discover_files(PILOT)[1]
    assert root_sch is not None, f"No .kicad_sch file found in {PILOT}"

    with tempfile.TemporaryDirectory() as td:
        netlist = Path(td) / "pilot.xml"
        result = subprocess.run(
            [
                KICAD_CLI,
                "sch",
                "export",
                "netlist",
                "--format",
                "kicadxml",
                "-o",
                str(netlist),
                str(root_sch),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        root = ET.parse(netlist).getroot()

    project = load_project(PILOT, "pilot")
    our_pin_net: dict[tuple[str, str], int] = {}
    for iid, inst in project.sheets.items():
        info = project.connectivity["instance_items"][iid]
        for sym in inst.data.symbols:
            ref = info["symbol_refs"].get(sym.uuid, "")
            if not ref or ref.startswith("#"):
                continue
            for rec in info.get("pin_records", {}).get(sym.uuid, []):
                if "net" in rec:
                    our_pin_net[(ref, rec["number"])] = rec["net"]

    netlist_names: dict[tuple[str, str], str] = {}
    for net in root.findall("./nets/net"):
        name = net.attrib["name"]
        for node in net.findall("node"):
            netlist_names[(node.attrib["ref"], node.attrib["pin"])] = name

    # Every component pin from KiCad's netlist must exist in our connectivity.
    missing = set(netlist_names) - set(our_pin_net)
    assert not missing, f"Pins missing from connectivity: {sorted(missing)[:10]}"

    # Pins that belong to the same KiCad net must be assigned to the same net,
    # and pins from different KiCad nets must not be merged.
    netlist_to_our: dict[str, set[int]] = {}
    for pin, name in netlist_names.items():
        netlist_to_our.setdefault(name, set()).add(our_pin_net[pin])
    split = {name: ids for name, ids in netlist_to_our.items() if len(ids) > 1}
    assert not split, f"KiCad nets split across our nets: {list(split.items())[:3]}"

    our_to_netlist: dict[int, set[str]] = {}
    for pin, name in netlist_names.items():
        our_to_netlist.setdefault(our_pin_net[pin], set()).add(name)
    merged = {nid: names for nid, names in our_to_netlist.items() if len(names) > 1}
    assert not merged, f"Distinct KiCad nets merged: {list(merged.items())[:3]}"

    # Power/global/local common net names should match KiCad's names.
    our_names = {n["id"]: n["name"] for n in project.connectivity["nets"]}
    gnd_ids = {our_pin_net[p] for p, name in netlist_names.items() if name == "GND"}
    if gnd_ids:
        assert len(gnd_ids) == 1
        assert our_names[next(iter(gnd_ids))] == "GND"
