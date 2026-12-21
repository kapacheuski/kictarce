"""Parser coverage for KiCad 7-10 format differences (nets, fp_text, bare flags,
library text angles, buses, board-only projects)."""

from pathlib import Path

import pytest

from kicad import sexpr as sx
from kicad.pcb import build_pcb_scene, pcb_board_stats
from kicad.project import load_project
from kicad.scene import build_schematic_scene
from kicad.schematic import parse_lib_symbol, parse_schematic_file

KICAD7_BOARD = """(kicad_pcb (version 20221018) (generator pcbnew)
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (37 "F.SilkS" user) (49 "F.Fab" user) (44 "Edge.Cuts" user))
  (net 0 "")
  (net 1 "GND")
  (net 2 "VCC")
  (footprint "Lib:R" (layer "F.Cu") (tstamp fp-1) (at 10 10)
    (fp_text reference "R1" (at 0 -1) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))) (tstamp t-1))
    (fp_text value "10k" (at 0 1) (layer "F.Fab") hide (effects (font (size 1 1) (thickness 0.15))) (tstamp t-2))
    (fp_text user "${REFERENCE}" (at 0 0) (layer "F.Fab") (effects (font (size 0.5 0.5))) (tstamp t-3))
    (fp_poly (pts (xy 0 0) (xy 1 0) (xy 1 1)) (stroke (width 0) (type solid)) (fill none) (layer "F.Fab") (tstamp g-1))
    (fp_poly (pts (xy 0 0) (xy 1 0) (xy 1 1)) (stroke (width 0) (type solid)) (fill solid) (layer "F.Fab") (tstamp g-2))
    (pad "1" smd rect (at -1 0) (size 1 1) (layers "F.Cu") (net 1 "GND") (tstamp p-1))
    (pad "2" smd rect (at 1 0) (size 1 1) (layers "F.Cu") (net 2 "VCC") (tstamp p-2))
    (pad "3" smd rect (at 2 0) (size 1 1) (layers "F.Cu") (net 0 "") (tstamp p-3))
  )
  (segment (start 0 0) (end 1 0) (width 0.2) (layer "F.Cu") (net 1) (tstamp s-1))
  (segment (start 0 1) (end 1 1) (width 0.2) (layer "F.Cu") (net 0) (tstamp s-2))
  (via micro (at 1 1) (size 0.3) (drill 0.1) (layers "F.Cu" "B.Cu") (net 2) (tstamp v-1))
  (zone (net 1) (net_name "GND") (layer "F.Cu") (tstamp z-1) (hatch edge 0.5)
    (polygon (pts (xy 0 0) (xy 5 0) (xy 5 5) (xy 0 5))))
)
"""

KICAD10_BOARD = """(kicad_pcb (version 20260206) (generator "pcbnew")
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (5 "F.SilkS" user "F.Silkscreen"))
  (footprint "Lib:R" (layer "F.Cu") (uuid "fp-1") (at 10 10)
    (property "Reference" "R7" (at 0 -1 0) (layer "F.SilkS") (uuid "pr-1") (effects (font (size 1 1))))
    (property "Value" "1k" (at 0 1 0) (layer "F.Fab") (hide yes) (uuid "pr-2") (effects (font (size 1 1))))
    (property "MPN" "ABC-1" (at 0 2 0) (layer "F.Fab") (uuid "pr-3") (effects (font (size 1 1))))
    (property ki_fp_filters "R_*")
    (pad "1" smd rect (at -1 0) (size 1 1) (layers "F.Cu") (net "GND") (uuid "p-1"))
    (pad "2" smd rect (at 1 0) (size 1 1) (layers "F.Cu") (net "/SIG") (uuid "p-2"))
  )
  (segment (start 0 0) (end 1 0) (width 0.2) (layer "F.Cu") (net "GND") (uuid "s-1"))
  (zone (net "GND") (layers "F&B.Cu") (uuid "z-1") (keepout (tracks not_allowed))
    (polygon (pts (xy 0 0) (xy 5 0) (xy 5 5) (xy 0 5))))
)
"""


def _board_project(tmp_path: Path, text: str):
    (tmp_path / "board.kicad_pcb").write_text(text, encoding="utf-8")
    return load_project(tmp_path, "board")


# --- 1. net names ----------------------------------------------------------


def test_kicad7_numbered_nets_resolve_to_names(tmp_path):
    project = _board_project(tmp_path, KICAD7_BOARD)
    scene = build_pcb_scene(project)
    assert {n["name"] for n in scene["nets"]} == {"GND", "VCC"}
    by_name = {n["name"]: n["id"] for n in scene["nets"]}
    tracks = {t["id"]: t for t in scene["tracks"]}
    assert tracks["s-1"]["netName"] == "GND" and tracks["s-1"]["net"] == by_name["GND"]
    # Net 0 is "no net".
    assert tracks["s-2"]["netName"] is None and tracks["s-2"]["net"] is None
    pads = {p["number"]: p for p in scene["pads"]}
    assert pads["1"]["netName"] == "GND"
    assert pads["2"]["netName"] == "VCC"
    assert pads["3"]["netName"] is None
    assert scene["vias"][0]["netName"] == "VCC"
    assert scene["vias"][0]["viaType"] == "micro"
    assert scene["zones"][0]["netName"] == "GND"


def test_kicad10_named_nets(tmp_path):
    project = _board_project(tmp_path, KICAD10_BOARD)
    scene = build_pcb_scene(project)
    assert {n["name"] for n in scene["nets"]} == {"GND", "/SIG"}
    assert scene["tracks"][0]["netName"] == "GND"
    assert {p["netName"] for p in scene["pads"]} == {"GND", "/SIG"}
    # F&B.Cu keepout without fill: one outline-only zone per copper layer.
    zones = scene["zones"]
    assert sorted(z["layer"] for z in zones) == ["B.Cu", "F.Cu"]
    assert all(z["keepout"] and z["outlineOnly"] for z in zones)
    assert len({z["id"] for z in zones}) == 2
    assert scene["zoneOutlines"] == []
    assert pcb_board_stats(project.board_file)["pads"] == 2


# --- 2. fp_text / KiCad 7 reference ---------------------------------------


def test_kicad7_fp_text_reference_value(tmp_path):
    project = _board_project(tmp_path, KICAD7_BOARD)
    scene = build_pcb_scene(project)
    fp = scene["footprints"][0]
    assert fp["id"] == "fp-1"  # tstamp used as id
    assert fp["ref"] == "R1"
    assert fp["value"] == "10k"
    assert all(p["ref"] == "R1" for p in scene["pads"])
    texts = [t for t in scene["texts"] if t["footprint"] == "fp-1"]
    ref = next(t for t in texts if t.get("field") == "Reference")
    val = next(t for t in texts if t.get("field") == "Value")
    assert ref["text"] == "R1" and ref["isReference"] and not ref["hidden"]
    assert val["text"] == "10k" and val["isValue"] and val["hidden"]
    user = next(t for t in texts if t["text"] == "${REFERENCE}")
    assert user["isReference"] and "field" not in user
    # fp_poly fill follows the (fill ...) token.
    polys = [g for g in scene["graphics"] if g["footprint"] == "fp-1"]
    assert [g["fill"] for g in polys] == [False, True]


def test_kicad10_footprint_properties(tmp_path):
    project = _board_project(tmp_path, KICAD10_BOARD)
    scene = build_pcb_scene(project)
    assert scene["footprints"][0]["ref"] == "R7"
    fields = {t["field"]: t for t in scene["texts"] if t.get("field")}
    assert set(fields) == {"Reference", "Value", "MPN"}  # ki_fp_filters is not drawable
    assert fields["Value"]["hidden"] is True
    assert fields["MPN"]["text"] == "ABC-1"


# --- 3. bare `hide` flags ------------------------------------------------


def test_bare_hide_flags():
    assert sx.flag_value(sx.parse_one("(effects (font (size 1 1)) hide)"), "hide")
    assert sx.flag_value(sx.parse_one("(effects (font (size 1 1)) (hide yes))"), "hide")
    assert not sx.flag_value(sx.parse_one("(effects (font (size 1 1)) (hide no))"), "hide")
    assert not sx.flag_value(sx.parse_one("(effects (font (size 1 1)))"), "hide")
    assert sx.has_flag(sx.parse_one("(pin_numbers hide)"), "hide")
    assert sx.flag_value(sx.parse_one("(pin_names (offset 0) hide)"), "hide")
    # A text literally equal to "hide" is not the flag.
    assert not sx.flag_value(sx.parse_one('(property "hide" "hide" (at 0 0 0))'), "hide")
    assert not sx.flag_value(sx.parse_one('(fp_text user "hide" (at 0 0))'), "hide")


def test_kicad7_lib_symbol_bare_hide():
    lib = parse_lib_symbol(
        sx.parse_one(
            """(symbol "power:GND" (power) (pin_numbers hide) (pin_names (offset 0) hide)
              (symbol "GND_1_1"
                (pin power_in line (at 0 0 270) (length 0) hide
                  (name "GND" (effects (font (size 1.27 1.27))))
                  (number "1" (effects (font (size 1.27 1.27)) hide)))
                (pin input clock (at 0 0 0) (length 2.54)
                  (name "CLK" (effects (font (size 1.27 1.27))))
                  (number "2" (effects (font (size 1.27 1.27)))))))"""
        )
    )
    assert lib.pin_numbers_hidden and lib.pin_names_hidden
    pins = {p.number: p for p in lib.sub_symbols[0].pins}
    assert pins["1"].hidden and pins["1"].number_hidden
    assert not pins["2"].hidden and pins["2"].shape == "clock"


# --- 4. library text angles --------------------------------------------------


def test_lib_symbol_text_angle_is_tenths_of_degree():
    lib = parse_lib_symbol(
        sx.parse_one(
            """(symbol "X" (property "Reference" "U" (at 0 0 90))
              (symbol "X_0_1" (text "VCC" (at 1 2 900) (effects (font (size 1.27 1.27))))))"""
        )
    )
    shape = lib.sub_symbols[0].shapes[0]
    assert shape.kind == "text"
    assert shape.angle == pytest.approx(90.0)


# --- 11. buses ----------------------------------------------------------------

BUS_SCH = """(kicad_sch (version 20231120) (generator "eeschema") (uuid "root-uuid") (paper "A4" portrait)
  (lib_symbols)
  (bus_alias "CTRL" (members "A" "B[0..3]"))
  (bus (pts (xy 10 10) (xy 50 10)) (stroke (width 0) (type default)) (uuid "bus-1"))
  (bus_entry (at 20 10) (size 2.54 2.54) (stroke (width 0.1) (type default)) (uuid "be-1"))
  (wire (pts (xy 22.54 12.54) (xy 30 12.54)) (stroke (width 0) (type default)) (uuid "w-1"))
  (label "B0" (at 25 12.54 0) (effects (font (size 1.27 1.27)) (justify left bottom)) (uuid "l-1"))
)
"""


def test_bus_entries_and_aliases(tmp_path):
    (tmp_path / "bus.kicad_sch").write_text(BUS_SCH, encoding="utf-8")
    data = parse_schematic_file(tmp_path / "bus.kicad_sch")
    assert data.bus_aliases == {"CTRL": ["A", "B[0..3]"]}
    assert data.bus_entries == [{"uuid": "be-1", "x": 20.0, "y": 10.0, "dx": 2.54, "dy": 2.54, "width": 0.1}]
    assert [w.kind for w in data.wires] == ["bus", "wire"]
    assert data.paper_size == (210.0, 297.0)  # portrait swaps A4

    project = load_project(tmp_path, "bus")
    scene = build_schematic_scene(project)
    assert scene["busEntries"] == [{"uuid": "be-1", "x": 20.0, "y": 10.0, "dx": 2.54, "dy": 2.54, "width": 0.1}]


# --- 12. board-only project --------------------------------------------------


def test_board_only_project_loads(tmp_path):
    project = _board_project(tmp_path, KICAD10_BOARD)
    scene = build_schematic_scene(project)
    assert scene["symbols"] == [] and scene["busEntries"] == []
    assert build_pcb_scene(project)["footprints"][0]["ref"] == "R7"


# --- 5/9/14. pad polygons and arcs inside pts --------------------------------


def test_pts_arc_is_sampled():
    node = sx.parse_one("(gr_poly (pts (xy 0 0) (arc (start 0 0) (mid 1 1) (end 2 0)) (xy 2 -1)))")
    pts = sx.points_from_pts(node)
    assert pts[0] == (0.0, 0.0) and pts[-1] == (2.0, -1.0)
    assert len(pts) == 1 + 16 + 1  # start shared with the preceding xy
    assert any(abs(x - 1) < 1e-9 and abs(y - 1) < 1e-9 for x, y in pts)


def test_custom_chamfer_and_offset_pads(tmp_path):
    board = """(kicad_pcb (version 20260206)
      (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
      (footprint "L:X" (layer "F.Cu") (uuid "fp") (at 0 0)
        (property "Reference" "U1" (at 0 0 0) (layer "F.SilkS"))
        (pad "1" smd custom (at 0 0) (size 0.5 0.5) (layers "F.Cu")
          (options (clearance outline) (anchor rect))
          (primitives (gr_poly (pts (xy -1 -1) (xy 1 -1) (xy 1 1)) (width 0) (fill yes))
                      (gr_circle (center 0 0) (end 0.5 0) (width 0) (fill yes)))
          (uuid "p1"))
        (pad "2" smd roundrect (at 3 0) (size 2 1) (layers "F.Cu") (roundrect_rratio 0)
          (chamfer_ratio 0.25) (chamfer top_left bottom_right) (uuid "p2"))
        (pad "3" thru_hole rect (at 6 0) (size 2 2) (drill 1 (offset 0.5 0)) (layers "*.Cu") (uuid "p3"))
        (pad "4" smd rect (at 9 0) (size 1 1) (layers "F.Cu") (uuid "p4"))
      )
    )"""
    scene = build_pcb_scene(_board_project(tmp_path, board))
    pads = {p["number"]: p for p in scene["pads"]}
    assert pads["1"]["shape"] == "custom" and len(pads["1"]["polygons"]) == 3
    assert pads["1"]["polygons"][1] == [[-1, -1], [1, -1], [1, 1]]
    chamfered = pads["2"]["polygons"][0]
    assert [-1.0, -0.25] in chamfered and [-0.75, -0.5] in chamfered and [1.0, -0.5] in chamfered
    offset = pads["3"]["polygons"][0]
    assert min(p[0] for p in offset) == pytest.approx(-0.5) and max(p[0] for p in offset) == pytest.approx(1.5)
    assert sorted(pads["3"]["layers"]) == ["B.Cu", "F.Cu"]
    assert "polygons" not in pads["4"]
