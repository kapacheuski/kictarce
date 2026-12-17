from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from kicad.library import (
    get_footprint_preview,
    get_symbol_preview,
    library_index,
    list_footprints,
    list_symbols,
)


def _make_project(root: Path) -> Path:
    project = root / "demo"
    libs = project / "libs"
    (libs / "Demo.pretty").mkdir(parents=True)
    (project / "demo.kicad_pro").write_text("{}")
    (project / "sym-lib-table").write_text(
        """(sym_lib_table
  (version 7)
  (lib (name "Demo")(type "KiCad")(uri "${KIPRJMOD}/libs/Demo.kicad_sym")(options "")(descr "Demo symbols"))
)"""
    )
    (project / "fp-lib-table").write_text(
        """(fp_lib_table
  (version 7)
  (lib (name "Demo")(type "KiCad")(uri "${KIPRJMOD}/libs/Demo.pretty")(options "")(descr "Demo footprints"))
)"""
    )
    (libs / "Demo.kicad_sym").write_text(
        """(kicad_symbol_lib
  (version 20231120)
  (symbol "R_Demo"
    (property "Reference" "R" (at 0 2 0))
    (property "Value" "10k" (at 0 -2 0))
    (property "Description" "Demo resistor symbol" (at 0 0 0) (hide yes))
    (property "Footprint" "Demo:R_Demo" (at 0 0 0) (hide yes))
    (symbol "R_Demo_0_1"
      (rectangle (start -1 -1) (end 1 1) (stroke (width 0.1) (type default)) (fill (type background)))
    )
    (symbol "R_Demo_1_1"
      (pin passive line (at -2 0 0) (length 1) (name "A") (number "1"))
      (pin passive line (at 2 0 180) (length 1) (name "B") (number "2"))
    )
  )
)"""
    )
    (libs / "Demo.pretty" / "R_Demo.kicad_mod").write_text(
        """(footprint "R_Demo"
  (version 20240108)
  (generator "pcbnew")
  (layer "F.Cu")
  (descr "Demo resistor footprint")
  (tags "resistor demo")
  (property "Reference" "REF**" (at 0 -2 0) (layer "F.SilkS") (effects (font (size 1 1))))
  (property "Value" "R_Demo" (at 0 2 0) (layer "F.Fab") (hide yes) (effects (font (size 1 1))))
  (fp_line (start -1 -1) (end 1 -1) (stroke (width 0.12) (type solid)) (layer "F.SilkS"))
  (fp_rect (start -1 -1) (end 1 1) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))
  (fp_circle (center 0 0) (end 0.2 0) (stroke (width 0.05) (type solid)) (fill no) (layer "F.Fab"))
  (pad "1" smd roundrect (at -1 0) (size 0.8 1.2) (layers "F.Cu" "F.Mask" "F.Paste") (roundrect_rratio 0.25))
  (pad "2" thru_hole circle (at 1 0) (size 1.2 1.2) (drill 0.6) (layers "*.Cu" "*.Mask"))
)"""
    )
    return project


def test_library_index_and_previews(tmp_path):
    project = _make_project(tmp_path)
    roots = [tmp_path]
    index = library_index(project, roots)
    assert index["symbolLibraries"][0]["name"] == "Demo"
    assert index["symbolLibraries"][0]["symbolCount"] == 1
    assert index["footprintLibraries"][0]["footprintCount"] == 1

    symbols = list_symbols(project, roots, "Demo")["symbols"]
    assert symbols[0]["name"] == "R_Demo"
    assert symbols[0]["value"] == "10k"
    assert symbols[0]["pinCount"] == 2

    preview = get_symbol_preview(project, roots, "Demo", "R_Demo")
    assert preview["pinCount"] == 2
    assert {p["number"] for p in preview["pins"]} == {"1", "2"}
    # Library Y-up coordinates are flipped to page Y-down.
    p1 = next(p for p in preview["pins"] if p["number"] == "1")
    assert (p1["x"], p1["y"], p1["ex"], p1["ey"]) == (-2.0, 0.0, -1.0, 0.0)
    assert any(s["type"] == "polyline" for s in preview["shapes"])
    assert preview["extent"]["w"] > 4

    fps = list_footprints(project, roots, "Demo")["footprints"]
    assert fps[0]["name"] == "R_Demo"
    assert fps[0]["padCount"] == 2

    fp = get_footprint_preview(project, roots, "Demo", "R_Demo")
    assert fp["padCount"] == 2
    assert fp["name"] == "R_Demo"
    assert len(fp["graphics"]) >= 3
    pads = {p["number"]: p for p in fp["pads"]}
    assert pads["1"]["shape"] == "roundrect"
    assert pads["2"]["drill"] == {"w": 0.6, "h": 0.6, "oval": False}
    assert "F.Cu" in pads["2"]["layers"]
    assert "B.Cu" in pads["2"]["layers"]


def test_library_api(tmp_path):
    _make_project(tmp_path)
    app = create_app(Settings(roots=[tmp_path], watch=False, frontend_dist=Path("/nonexistent")))
    with TestClient(app) as client:
        index = client.get("/api/libraries", params={"project": "demo"})
        assert index.status_code == 200
        assert index.json()["symbolLibraries"][0]["name"] == "Demo"

        symbols = client.get("/api/libraries/symbols", params={"project": "demo", "library": "Demo"})
        assert symbols.status_code == 200
        assert symbols.json()["symbols"][0]["name"] == "R_Demo"

        symbol = client.get(
            "/api/libraries/symbol",
            params={"project": "demo", "library": "Demo", "symbol": "R_Demo"},
        )
        assert symbol.status_code == 200
        assert symbol.json()["pinCount"] == 2

        footprints = client.get(
            "/api/libraries/footprints", params={"project": "demo", "library": "Demo"}
        )
        assert footprints.status_code == 200
        assert footprints.json()["footprints"][0]["name"] == "R_Demo"

        footprint = client.get(
            "/api/libraries/footprint",
            params={"project": "demo", "library": "Demo", "footprint": "R_Demo"},
        )
        assert footprint.status_code == 200
        assert footprint.json()["padCount"] == 2

        missing = client.get(
            "/api/libraries/symbol",
            params={"project": "demo", "library": "Demo", "symbol": "Nope"},
        )
        assert missing.status_code == 404
        assert client.get("/api/libraries").status_code == 400
