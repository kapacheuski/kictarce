from pathlib import Path

import pytest

from kicad.linkmap import build_link_map
from kicad.pcb import build_pcb_scene
from kicad.project import load_project
from kicad.scene import build_schematic_scene

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "minimal"


@pytest.fixture(scope="module")
def project():
    return load_project(FIXTURE, "minimal")


def test_minimal_connectivity(project):
    nets = {n["name"]: n for n in project.connectivity["nets"]}
    assert set(nets) == {"OUT", "/SIG", "GND"}
    assert {(p["ref"], p["pin"]) for p in nets["GND"]["pins"]} == {
        ("R1", "2"),
        ("R2", "2"),
        ("#PWR01", "1"),
    }
    assert nets["GND"]["kind"] == "power"
    assert nets["OUT"]["kind"] == "global"
    assert nets["/SIG"]["kind"] == "local"


def test_schematic_scene(project):
    scene = build_schematic_scene(project, project.root_sheet_id)
    assert scene["kind"] == "schematic"
    assert scene["titleBlock"]["title"] == "Minimal Test Board"
    assert len(scene["symbols"]) == 3
    assert len(scene["wires"]) == 5
    assert len(scene["junctions"]) == 1
    assert len(scene["labels"]) == 2
    # Every wire must resolve to a net and symbols expose transformed pin points.
    assert all(w["net"] is not None for w in scene["wires"])
    r1 = next(s for s in scene["symbols"] if s["ref"] == "R1")
    pin1 = next(p for p in r1["pins"] if p["number"] == "1")
    assert (pin1["x"], pin1["y"]) == pytest.approx((50.0, 46.19))
    assert pin1["netName"] == "/SIG"
    # Symbol bbox is present for hit testing and selection.
    assert r1["bbox"]["w"] > 0 and r1["bbox"]["h"] > 0
    # Property visibility flags inside (effects (hide yes)) are parsed too.
    r1_fields = {f["name"]: f for f in r1["fields"]}
    assert r1_fields["Reference"]["hidden"] is False
    assert r1_fields["Value"]["hidden"] is False
    assert r1_fields["Footprint"]["hidden"] is True
    pwr = next(s for s in scene["symbols"] if s["ref"] == "#PWR01")
    pwr_ref = next(f for f in pwr["fields"] if f["name"] == "Reference")
    assert pwr_ref["hidden"] is True
    # Netclass patterns and project net colors are applied.
    nets = {n["name"]: n for n in scene["nets"]}
    assert nets["GND"]["class"] == "Power"
    assert nets["GND"]["color"] == "rgb(0, 255, 0)"


def test_pcb_scene(project):
    scene = build_pcb_scene(project)
    assert scene["kind"] == "pcb"
    assert len(scene["layers"]) == 14
    assert len(scene["footprints"]) == 2
    assert len(scene["pads"]) == 4
    assert len(scene["tracks"]) == 2
    assert len(scene["vias"]) == 1
    assert len(scene["zones"]) == 1
    assert scene["boardOutline"], "board outline should be extracted from Edge.Cuts"
    # Pads expanded wildcard-free layers and carry nets.
    r1_pads = [p for p in scene["pads"] if p["ref"] == "R1"]
    assert {p["number"]: p["netName"] for p in r1_pads} == {"1": "SIG", "2": "GND"}
    assert all("F.Cu" in p["layers"] for p in r1_pads)
    # Routing stats calculated per net.
    nets = {n["name"]: n for n in scene["nets"]}
    assert nets["GND"]["pinCount"] == 2
    assert nets["GND"]["viaCount"] == 1
    assert nets["GND"]["trackCount"] == 1
    assert nets["GND"]["length"] == pytest.approx(4.0)
    # Stackup parsed.
    types = [l.get("type") for l in scene["stackup"]]
    assert "copper" in types and "core" in types
    # Extent fits the board outline.
    assert scene["extent"]["w"] == pytest.approx(30.0)
    assert scene["extent"]["h"] == pytest.approx(25.0)


def test_link_map_normalizes_names_and_matches_refs(project):
    pcb = build_pcb_scene(project)
    lm = build_link_map(project, pcb)
    assert lm["status"] == "matched"
    assert lm["refs"]["R1"]["matched"] and lm["refs"]["R2"]["matched"]
    assert lm["refs"]["R1"]["symbols"][0]["value"] == "1k"
    assert lm["refs"]["R1"]["symbols"][0]["footprint"] == "Test:R_0402"
    assert lm["nets"]["GND"]["pcbNetId"] is not None
    assert lm["nets"]["OUT"]["matchBy"] == "name"
    # Schematic local label "/SIG" matches board net "SIG" via normalization.
    assert lm["nets"]["/SIG"]["pcbNetId"] is not None
    assert lm["nets"]["/SIG"]["matchBy"] == "normalized"


def test_sheet_used_twice_shows_the_part_names_of_each_use(tmp_path):
    (tmp_path / "child.kicad_sch").write_text(
        """(kicad_sch (version 20250114) (generator "eeschema") (uuid "cc") (paper "A4")
 (lib_symbols (symbol "D:C" (property "Reference" "C" (at 0 0 0))
  (symbol "C_1_1" (pin passive line (at 0 2 270) (length 1) (name "1") (number "1")))))
 (symbol (lib_id "D:C") (at 50 50 0) (unit 1) (in_bom yes) (on_board yes) (uuid "s1")
  (property "Reference" "C36" (at 52 50 0)) (property "Value" "100nF" (at 52 52 0))
  (instances (project "root" (path "/rr/a1" (reference "C36") (unit 1))
   (path "/rr/a2" (reference "C62") (unit 1))))))"""
    )
    sheet = (
        '(sheet (at 100 {y}) (size 20 20) (uuid "{u}") (property "Sheetname" "{n}" (at 0 0 0))'
        ' (property "Sheetfile" "child.kicad_sch" (at 0 0 0)))'
    )
    (tmp_path / "root.kicad_pro").write_text("{}")
    (tmp_path / "root.kicad_sch").write_text(
        '(kicad_sch (version 20250114) (generator "eeschema") (uuid "rr") (paper "A4") (lib_symbols)'
        + sheet.format(y=10, u="a1", n="one")
        + sheet.format(y=50, u="a2", n="two")
        + ")"
    )
    data = load_project(tmp_path, "root")
    names = []
    for sheet_id in data.sheets:
        if sheet_id == data.root_sheet_id:
            continue
        sym = build_schematic_scene(data, sheet_id)["symbols"][0]
        shown = next(f["value"] for f in sym["fields"] if f["name"] == "Reference")
        names.append((sym["ref"], shown, sym["properties"]["Reference"]))
    assert sorted(names) == [("C36", "C36", "C36"), ("C62", "C62", "C62")]
