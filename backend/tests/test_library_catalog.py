"""Library catalog: all accessible libraries independent of projects."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from kicad import catalog as C
from kicad import library as L

ENV_VARS = (
    "KICAD_CURRENT_LIB",
    "ULS_HWLIB",
    "KICAD10_SYMBOL_DIR",
    "KICAD_SYMBOL_DIR",
    "KICAD10_FOOTPRINT_DIR",
    "KICAD_FOOTPRINT_DIR",
    "KICAD10_3DMODEL_DIR",
    "KICAD_3DMODEL_DIR",
    "KICTARCE_LIBRARY_DIRS",
)


def _sym(name: str, footprint: str = "", extra: str = "") -> str:
    return f"""(symbol "{name}"
    (property "Reference" "R" (at 0 2 0))
    (property "Value" "{name}" (at 0 -2 0))
    (property "Footprint" "{footprint}" (at 0 0 0) (hide yes))
    (property "Description" "{name} test symbol" (at 0 0 0) (hide yes))
    {extra}
    (symbol "{name}_1_1"
      (pin passive line (at -2 0 0) (length 1) (name "A") (number "1"))
    )
  )"""


def _symfile(*symbols: str) -> str:
    return "(kicad_symbol_lib\n  (version 20241209)\n  " + "\n  ".join(symbols) + "\n)\n"


def _fp(name: str, models: list[str] = (), extra: str = "") -> str:
    model_txt = "\n".join(
        f'  (model "{m}" (offset (xyz 1 2 0.5)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 90)))' for m in models
    )
    return f"""(footprint "{name}"
  (version 20241229)
  (layer "F.Cu")
  (descr "{name} footprint")
  (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu" "F.Mask"))
{extra}
{model_txt}
)
"""


@pytest.fixture
def libs(tmp_path, monkeypatch):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    root = tmp_path / "roots"
    kicad_lib = root / "uls-hwlib" / "kicad_lib"
    symdir = kicad_lib / "symbols" / "ULS_Test.kicad_symdir"
    symdir.mkdir(parents=True)
    (symdir / "R_Test.kicad_sym").write_text(_symfile(_sym("R_Test", "ULS_Test:R_Test")))
    (symdir / "NoFp.kicad_sym").write_text(_symfile(_sym("NoFp")))
    (symdir / "BadLib.kicad_sym").write_text(_symfile(_sym("BadLib", "Nope:X")))
    (symdir / "BadFp.kicad_sym").write_text(_symfile(_sym("BadFp", "ULS_Test:DoesNotExist")))
    (symdir / "Stock.kicad_sym").write_text(_symfile(_sym("Stock", "Resistor_SMD:R_0603")))
    (symdir / "Broken.kicad_sym").write_text("(kicad_symbol_lib (symbol \"x\"")
    (kicad_lib / "symbols" / "Legacy.kicad_sym").write_text(
        _symfile(_sym("L1", "ULS_Test:R_Test"), _sym("L2", "ULS_Test:R_Test"))
    )
    pretty = kicad_lib / "footprints" / "ULS_Test.pretty"
    pretty.mkdir(parents=True)
    (pretty / "R_Test.kicad_mod").write_text(_fp("R_Test", ["${KICAD_CURRENT_LIB}/packages3d/R.step"]))
    (pretty / "NoModel.kicad_mod").write_text(_fp("NoModel"))
    (pretty / "Missing.kicad_mod").write_text(_fp("Missing", ["${KICAD_CURRENT_LIB}/packages3d/nope.step"]))
    (pretty / "Var.kicad_mod").write_text(_fp("Var", ["${UNDEFINED_3D}/x.step"]))
    (pretty / "Embedded.kicad_mod").write_text(
        _fp(
            "Embedded",
            ["kicad-embed://part.stp"],
            '(embedded_files (file (name "part.stp") (type model) (data |AAAA|)))',
        )
    )
    (pretty / "Broken.kicad_mod").write_text('(footprint "Broken" (pad')
    models = kicad_lib / "packages3d"
    (models / "Folder").mkdir(parents=True)
    (models / "R.step").write_text("ISO-10303-21;\nEND-ISO-10303-21;\n")
    (models / "Folder" / "Unused.WRL").write_text("#VRML V2.0 utf8\n")
    (models / "notes.txt").write_text("not a model")

    outside = tmp_path / "outside"
    (outside / "Secret.pretty").mkdir(parents=True)
    (outside / "Secret.pretty" / "S.kicad_mod").write_text(_fp("S"))
    (outside / "secret.step").write_text("secret")
    (outside / "Secret.kicad_sym").write_text(_symfile(_sym("S")))
    try:
        (models / "escape.step").symlink_to(outside / "secret.step")
    except OSError:
        pass

    stock = tmp_path / "stock"
    (stock / "symbols").mkdir(parents=True)
    (stock / "symbols" / "Device.kicad_sym").write_text(_symfile(_sym("R", "Resistor_SMD:R_0603")))
    (stock / "footprints" / "Resistor_SMD.pretty").mkdir(parents=True)
    (stock / "footprints" / "Resistor_SMD.pretty" / "R_0603.kicad_mod").write_text(
        _fp("R_0603", ["${KICAD10_3DMODEL_DIR}/Resistor_SMD.3dshapes/R_0603.wrl"])
    )
    monkeypatch.setenv("KICAD10_SYMBOL_DIR", str(stock / "symbols"))
    monkeypatch.setenv("KICAD10_FOOTPRINT_DIR", str(stock / "footprints"))
    monkeypatch.setenv("KICAD10_3DMODEL_DIR", str(tmp_path / "no-3d"))

    extra = tmp_path / "extra"
    (extra / "symbols").mkdir(parents=True)
    (extra / "symbols" / "Extra.kicad_sym").write_text(_symfile(_sym("E1", "ULS_Test:R_Test")))
    monkeypatch.setenv("KICTARCE_LIBRARY_DIRS", str(extra))

    project = root / "proj"
    (project / "libs" / "Local.pretty").mkdir(parents=True)
    (project / "proj.kicad_pro").write_text("{}")
    (project / "libs" / "Local.kicad_sym").write_text(_symfile(_sym("P1", "Local:P1")))
    (project / "libs" / "Local.pretty" / "P1.kicad_mod").write_text(_fp("P1", ["${KIPRJMOD}/3d/p1.step"]))
    (project / "3d").mkdir()
    (project / "3d" / "p1.step").write_text("ISO-10303-21;")
    rel_outside = os.path.relpath(outside, project)
    (project / "sym-lib-table").write_text(
        f"""(sym_lib_table
  (lib (name "Local")(type "KiCad")(uri "${{KIPRJMOD}}/libs/Local.kicad_sym")(options "")(descr "Local symbols"))
  (lib (name "ULS_Test")(type "KiCad")(uri "${{KICAD_CURRENT_LIB}}/symbols/ULS_Test.kicad_sym")(options "")(descr ""))
  (lib (name "Secret")(type "KiCad")(uri "{outside}/Secret.kicad_sym")(options "")(descr ""))
  (lib (name "Unknown")(type "KiCad")(uri "${{NOT_DEFINED}}/x.kicad_sym")(options "")(descr ""))
)"""
    )
    (project / "fp-lib-table").write_text(
        f"""(fp_lib_table
  (lib (name "Local")(type "KiCad")(uri "${{KIPRJMOD}}/libs/Local.pretty")(options "")(descr ""))
  (lib (name "Secret")(type "KiCad")(uri "${{KIPRJMOD}}/{rel_outside}/Secret.pretty")(options "")(descr ""))
)"""
    )
    return {"root": root, "project": project, "outside": outside, "kicad_lib": kicad_lib, "models": models}


def _catalog(libs) -> C.Catalog:
    return C.get_catalog([libs["root"].resolve()], {"proj": libs["project"].resolve()})


def test_catalog_sources_and_counts(libs):
    cat = _catalog(libs)
    index = C.catalog_index(cat)
    sources = {s["key"]: s for s in index["sources"]}
    assert set(sources) == {"uls", "kicad", "extra1", "project"}
    syms = {lib["id"]: lib for lib in index["symbolLibraries"]}
    assert syms["uls:symbol:ULS_Test"]["format"] == "directory"
    assert syms["uls:symbol:ULS_Test"]["count"] == 6  # one symbol per file in a symdir
    assert syms["uls:symbol:Legacy"]["count"] == 2  # fast top-level count of a .kicad_sym
    assert syms["kicad:symbol:Device"]["count"] == 1
    assert syms["extra1:symbol:Extra"]["count"] == 1
    # Project tables: the ULS entry is deduplicated, outside paths are not listed.
    assert syms["project:symbol:Local"]["projects"] == ["proj"]
    assert not any(lib["name"] == "Secret" for lib in index["symbolLibraries"] + index["footprintLibraries"])
    assert sum(1 for lib in index["symbolLibraries"] if lib["name"] == "ULS_Test") == 1
    fps = {lib["id"]: lib for lib in index["footprintLibraries"]}
    assert fps["uls:footprint:ULS_Test"]["footprintCount"] == 6
    assert fps["project:footprint:Local"]["count"] == 1
    assert [r["key"] for r in index["modelRoots"]] == ["uls"]


def test_resolve_library_uri_stock_variables(libs, tmp_path):
    roots = [libs["root"]]
    path = L.resolve_library_uri("${KICAD10_FOOTPRINT_DIR}/Resistor_SMD.pretty", libs["project"], roots)
    assert path == tmp_path / "stock" / "footprints" / "Resistor_SMD.pretty"
    path = L.resolve_library_uri("${KICAD8_SYMBOL_DIR}/Device.kicad_sym", libs["project"], roots)
    assert path == tmp_path / "stock" / "symbols" / "Device.kicad_sym"
    assert L.resolve_library_uri("${KICAD10_3DMODEL_DIR}/x.step", libs["project"], roots) == tmp_path / "no-3d" / "x.step"
    assert L.resolve_library_uri("$(KIPRJMOD)/a.pretty", libs["project"], roots) == libs["project"] / "a.pretty"
    assert L.resolve_library_uri("${NOPE}/a.pretty", libs["project"], roots) is None


def test_listing_and_previews(libs):
    cat = _catalog(libs)
    symbols = C.list_symbols(cat, "uls:symbol:ULS_Test")
    names = [s["name"] for s in symbols["symbols"]]
    assert "R_Test" in names and "NoFp" in names
    assert [e["file"] for e in symbols["errors"]] == ["Broken.kicad_sym"]
    preview = C.symbol_preview(cat, "uls:symbol:ULS_Test", "R_Test")
    assert preview["name"] == "R_Test" and preview["libraryId"] == "uls:symbol:ULS_Test"

    fps = C.list_footprints(cat, "uls:footprint:ULS_Test")
    assert {f["file"] for f in fps["footprints"]} >= {"R_Test", "NoModel", "Missing"}
    assert [e["file"] for e in fps["errors"]] == ["Broken.kicad_mod"]

    fp = C.footprint_preview(cat, "uls:footprint:ULS_Test", "R_Test")
    [model] = fp["models"]
    assert model["exists"] is True and model["status"] == "ok"
    assert model["format"] == "step"
    assert model["offset"] == [1.0, 2.0, 0.5] and model["rotate"] == [0.0, 0.0, 90.0]
    assert model["modelId"] == "uls:R.step"
    assert C.resolve_model_file(cat, model["modelId"]) == (libs["models"] / "R.step").resolve()

    missing = C.footprint_preview(cat, "uls:footprint:ULS_Test", "Missing")["models"][0]
    assert missing["exists"] is False and missing["status"] == "missing" and missing["modelId"] is None
    var = C.footprint_preview(cat, "uls:footprint:ULS_Test", "Var")["models"][0]
    assert var["status"] == "unresolved" and var["unresolved"] == ["UNDEFINED_3D"]
    emb = C.footprint_preview(cat, "uls:footprint:ULS_Test", "Embedded")["models"][0]
    assert emb["status"] == "embedded" and emb["exists"] is True

    local = C.footprint_preview(cat, "project:footprint:Local", "P1")["models"][0]
    assert local["exists"] is True and local["modelId"]
    assert C.resolve_model_file(cat, local["modelId"]).name == "p1.step"

    with pytest.raises(KeyError):
        C.list_symbols(cat, "uls:footprint:ULS_Test")  # wrong kind


def test_models_listing_and_serving_rejects_traversal(libs):
    cat = _catalog(libs)
    listing = C.list_models(cat, "uls", "")
    assert [f["name"] for f in listing["files"]] == ["R.step"]  # symlink escape and .txt skipped
    assert {f["path"] for f in listing["folders"]} == {"", "Folder"}
    folder = C.list_models(cat, "uls", "Folder")
    assert folder["files"][0]["format"] == "wrl" and folder["files"][0]["id"] == "uls:Folder/Unused.WRL"

    for bad in (
        "uls:../../outside/secret.step",
        "uls:/etc/passwd",
        "uls:Folder/../../../outside/secret.step",
        "uls:..\\x.step",
        "uls:notes.txt",
        "uls:escape.step",
        "uls-lib:../../../outside/secret.step",
    ):
        with pytest.raises((PermissionError, FileNotFoundError, KeyError)):
            C.resolve_model_file(cat, bad)
    with pytest.raises(KeyError):
        C.resolve_model_file(cat, "nope:R.step")
    with pytest.raises(KeyError):
        C.resolve_model_file(cat, "R.step")
    with pytest.raises(KeyError):
        C.list_models(cat, "uls-lib")  # non-browsable root

    info = C.model_info(cat, "uls:R.step")
    assert info["usedBy"] == [
        {"libraryId": "uls:footprint:ULS_Test", "library": "ULS_Test", "footprint": "R_Test", "source": "uls"}
    ]


def test_checks(libs):
    cat = _catalog(libs)
    result = C.run_checks(cat, ["uls"])
    issues = result["issues"]

    def kinds(kind: str) -> list[dict]:
        return [i for i in issues if i["kind"] == kind]

    assert {i["item"] for i in kinds("symbol_no_footprint")} == {"NoFp"}
    assert {i["item"] for i in kinds("footprint_library_not_found")} == {"BadLib"}
    assert {i["item"] for i in kinds("footprint_not_found")} == {"BadFp"}
    # "Resistor_SMD:R_0603" resolves against the KiCad stock libraries.
    assert not any(i["item"] == "Stock" for i in issues if i["severity"] == "error")
    assert {i["item"] for i in kinds("footprint_no_model")} == {"NoModel"}
    assert {i["item"] for i in kinds("model_missing")} == {"Missing"}
    assert len(kinds("model_unresolved_var")) == 1 and "UNDEFINED_3D" in kinds("model_unresolved_var")[0]["message"]
    assert {i["item"] for i in kinds("model_unreferenced")} == {"Folder/Unused.WRL"}
    assert {i["item"] for i in kinds("parse_error")} == {"Broken.kicad_sym", "Broken.kicad_mod"}
    assert all(i["severity"] == "error" for i in kinds("parse_error"))
    assert kinds("footprint_not_found")[0]["target"] == {"mode": "symbols", "library": "uls:symbol:ULS_Test", "name": "BadFp"}
    summary = result["summary"]
    assert summary["total"] == len(issues)
    assert summary["bySeverity"]["error"] == sum(1 for i in issues if i["severity"] == "error")
    assert result["sources"][0]["cached"] is False
    again = C.run_checks(cat, ["uls"])
    assert again["sources"][0]["cached"] is True
    assert again["summary"] == summary

    project = C.run_checks(cat, ["project"])["issues"]
    table = {i["kind"]: i for i in project if i["kind"].startswith("table_")}
    assert "table_outside_roots" in table
    assert "table_unresolved_var" in table and "NOT_DEFINED" in table["table_unresolved_var"]["message"]

    with pytest.raises(KeyError):
        C.run_checks(cat, ["nope"])


def test_checks_detect_duplicates(libs):
    copy = libs["root"] / "proj" / "libs" / "Copy.pretty"
    copy.mkdir()
    (copy / "R_Test.kicad_mod").write_text(_fp("R_Test"))
    table = libs["project"] / "fp-lib-table"
    table.write_text(
        table.read_text().replace(
            "\n)",
            '\n  (lib (name "Copy")(type "KiCad")(uri "${KIPRJMOD}/libs/Copy.pretty")(options "")(descr ""))\n)',
        )
    )
    cat = _catalog(libs)
    dups = [i for i in C.run_checks(cat, ["uls"])["issues"] if i["kind"] == "duplicate_footprint"]
    assert [i["item"] for i in dups] == ["R_Test"]
    assert "project:footprint:Copy" in dups[0]["message"]


def test_search(libs):
    cat = _catalog(libs)
    res = C.search(cat, "r_test", "symbol")
    assert res["results"][0]["name"] == "R_Test" and res["results"][0]["libraryId"] == "uls:symbol:ULS_Test"
    res = C.search(cat, "0603", "footprint")
    assert [r["name"] for r in res["results"]] == ["R_0603"]
    res = C.search(cat, "0603", "footprint", sources=["uls"])
    assert res["total"] == 0
    res = C.search(cat, "unused", "model")
    assert [r["id"] for r in res["results"]] == ["uls:Folder/Unused.WRL"]
    assert C.search(cat, "  ", "symbol")["total"] == 0


def test_project_routes_skip_outside_tables(libs):
    roots = [libs["root"]]
    index = L.library_index(libs["project"], roots)
    assert {lib["name"] for lib in index["symbolLibraries"]} == {"Local", "ULS_Test"}
    assert {lib["name"] for lib in index["footprintLibraries"]} == {"Local"}
    with pytest.raises(PermissionError):
        L.list_symbols(libs["project"], roots, "Secret")
    with pytest.raises(PermissionError):
        L.list_footprints(libs["project"], roots, "Secret")


def test_catalog_api(libs):
    app = create_app(Settings(roots=[libs["root"]], watch=False, frontend_dist=Path("/nonexistent")))
    with TestClient(app) as client:
        index = client.get("/api/catalog")
        assert index.status_code == 200
        assert {s["key"] for s in index.json()["sources"]} >= {"uls", "kicad", "project"}

        r = client.get("/api/catalog/symbols", params={"lib": "uls:symbol:ULS_Test"})
        assert r.status_code == 200 and r.json()["library"]["id"] == "uls:symbol:ULS_Test"
        r = client.get("/api/catalog/symbol", params={"lib": "uls:symbol:ULS_Test", "name": "R_Test"})
        assert r.status_code == 200 and r.json()["pinCount"] == 1
        r = client.get("/api/catalog/symbol", params={"lib": "uls:symbol:ULS_Test", "name": "Nope"})
        assert r.status_code == 404
        r = client.get("/api/catalog/footprints", params={"lib": "uls:footprint:ULS_Test"})
        assert r.status_code == 200
        r = client.get("/api/catalog/footprint", params={"lib": "uls:footprint:ULS_Test", "name": "R_Test"})
        assert r.status_code == 200 and r.json()["models"][0]["modelId"] == "uls:R.step"
        assert client.get("/api/catalog/footprints", params={"lib": "missing"}).status_code == 404

        r = client.get("/api/catalog/search", params={"q": "R_Test", "kind": "symbol"})
        assert r.status_code == 200 and r.json()["total"] >= 1
        assert client.get("/api/catalog/search", params={"q": "x", "kind": "bogus"}).status_code == 400

        r = client.get("/api/catalog/models", params={"root": "uls", "folder": ""})
        assert r.status_code == 200 and r.json()["files"][0]["id"] == "uls:R.step"
        r = client.get("/api/catalog/model", params={"id": "uls:R.step"})
        assert r.status_code == 200 and r.json()["usedBy"][0]["footprint"] == "R_Test"
        r = client.get("/api/catalog/model-file", params={"id": "uls:R.step"})
        assert r.status_code == 200 and r.content.startswith(b"ISO-10303-21")
        for bad in ("uls:../../outside/secret.step", "uls:escape.step", "uls:/etc/passwd", "zzz:R.step"):
            assert client.get("/api/catalog/model-file", params={"id": bad}).status_code in (403, 404)

        r = client.get("/api/catalog/checks", params={"source": "uls"})
        assert r.status_code == 200
        body = r.json()
        assert body["summary"]["bySeverity"]["error"] >= 1
        assert body["sources"][0]["source"] == "uls"
        assert client.get("/api/catalog/checks", params={"source": "nope"}).status_code == 404
        default = client.get("/api/catalog/checks").json()
        assert "kicad" not in {s["source"] for s in default["sources"]}

        # Project-scoped routes: outside libraries are refused, models are resolved.
        r = client.get("/api/libraries/symbols", params={"project": "proj", "library": "Secret"})
        assert r.status_code == 403
        r = client.get("/api/libraries/footprint", params={"project": "proj", "library": "Local", "footprint": "P1"})
        assert r.status_code == 200 and r.json()["models"][0]["exists"] is True


def test_component_footprint_resolution(libs):
    cat = _catalog(libs)
    info = C.component_info(cat, "uls:symbol:ULS_Test", "R_Test")
    assert info["footprint"]["status"] == "ok"
    assert info["footprint"]["target"] == {
        "library": "uls:footprint:ULS_Test",
        "libraryId": "uls:footprint:ULS_Test",
        "libraryName": "ULS_Test",
        "name": "R_Test",
        "source": "uls",
        "caseMismatch": False,
    }
    assert not info["footprint"].get("caseMismatch")
    stock = C.component_info(cat, "uls:symbol:ULS_Test", "Stock")["footprint"]
    assert stock["status"] == "ok" and stock["target"]["libraryId"] == "kicad:footprint:Resistor_SMD"
    assert C.component_info(cat, "uls:symbol:ULS_Test", "NoFp")["footprint"]["status"] == "empty"
    assert C.component_info(cat, "uls:symbol:ULS_Test", "BadLib")["footprint"]["status"] == "library_not_found"
    assert C.component_info(cat, "uls:symbol:ULS_Test", "BadFp")["footprint"]["status"] == "footprint_not_found"
    with pytest.raises(KeyError):
        C.component_info(cat, "uls:symbol:ULS_Test", "Missing")

    # ki_fp_filters candidates when no footprint is set.
    symdir = libs["kicad_lib"] / "symbols" / "ULS_Test.kicad_symdir"
    (symdir / "Filtered.kicad_sym").write_text(
        _symfile(_sym("Filtered", "", '(property "ki_fp_filters" "R_* No*" (at 0 0 0) (hide yes))'))
    )
    cat = _catalog(libs)
    info = C.component_info(cat, "uls:symbol:ULS_Test", "Filtered")
    assert info["symbol"]["fpFilters"] == ["R_*", "No*"]
    assert {c["name"] for c in info["candidates"]} == {"R_Test", "NoModel", "R_0603"}

    # Project scope resolves through the project's fp-lib-table.
    proj = C.project_component_info(cat, libs["project"], "Local", "P1")["footprint"]
    assert proj["status"] == "ok" and proj["target"]["library"] == "Local"
    uls = C.project_component_info(cat, libs["project"], "ULS_Test", "R_Test")["footprint"]
    assert uls["status"] == "library_not_found"  # ULS_Test is not in the project's fp-lib-table


def test_footprint_users_reverse_lookup(libs):
    cat = _catalog(libs)
    res = C.footprint_users(cat, "ULS_Test", "R_Test")
    names = [(u["library"], u["name"]) for u in res["users"]]
    assert names == [("Legacy", "L1"), ("Legacy", "L2"), ("ULS_Test", "R_Test"), ("Extra", "E1")]
    assert "kicad" not in res["scope"]
    # KiCad stock symbols only count once they are indexed.
    assert C.footprint_users(cat, "Resistor_SMD", "R_0603")["users"] == [
        {
            "libraryId": "uls:symbol:ULS_Test",
            "library": "ULS_Test",
            "name": "Stock",
            "source": "uls",
            "footprintRef": "Resistor_SMD:R_0603",
            "caseMismatch": False,
        }
    ]
    C.search(cat, "R", "symbol", sources=["kicad"])
    users = C.footprint_users(cat, "Resistor_SMD", "R_0603")
    assert {u["name"] for u in users["users"]} == {"Stock", "R"} and "kicad" in users["scope"]


def test_component_api(libs):
    app = create_app(Settings(roots=[libs["root"]], watch=False, frontend_dist=Path("/nonexistent")))
    with TestClient(app) as client:
        r = client.get("/api/catalog/component", params={"lib": "uls:symbol:ULS_Test", "name": "R_Test"})
        assert r.status_code == 200 and r.json()["footprint"]["target"]["name"] == "R_Test"
        r = client.get("/api/catalog/component", params={"project": "proj", "lib": "Local", "name": "P1"})
        assert r.status_code == 200 and r.json()["footprint"]["status"] == "ok"
        r = client.get("/api/catalog/component", params={"project": "proj", "lib": "Secret", "name": "S"})
        assert r.status_code == 403
        assert client.get("/api/catalog/component", params={"lib": "uls:symbol:ULS_Test", "name": "zz"}).status_code == 404
        r = client.get("/api/catalog/footprint-users", params={"lib": "uls:footprint:ULS_Test", "name": "R_Test"})
        assert r.status_code == 200 and len(r.json()["users"]) == 4
        r = client.get("/api/catalog/footprint-users", params={"ref": "Local:P1"})
        assert r.status_code == 200 and r.json()["users"][0]["name"] == "P1"
        assert client.get("/api/catalog/footprint-users", params={"ref": "bad"}).status_code == 400


def test_footprint_lookup_ignores_case(libs):
    symdir = libs["kicad_lib"] / "symbols" / "ULS_Test.kicad_symdir"
    (symdir / "UpperLib.kicad_sym").write_text(_symfile(_sym("UpperLib", "ULS_TEST:R_Test")))
    (symdir / "LowerFp.kicad_sym").write_text(_symfile(_sym("LowerFp", "ULS_Test:r_test")))
    (symdir / "StillBad.kicad_sym").write_text(_symfile(_sym("StillBad", "uls_test:NotThere")))
    cat = _catalog(libs)

    for name in ("UpperLib", "LowerFp"):
        fp = C.component_info(cat, "uls:symbol:ULS_Test", name)["footprint"]
        assert fp["status"] == "ok", name
        assert fp["caseMismatch"] is True
        assert fp["target"]["libraryName"] == "ULS_Test" and fp["target"]["name"] == "R_Test"
        assert "ignoring case" in fp["message"]
    bad = C.component_info(cat, "uls:symbol:ULS_Test", "StillBad")["footprint"]
    assert bad["status"] == "footprint_not_found"

    issues = C.run_checks(cat, ["uls"])["issues"]
    by_item = {(i["item"], i["kind"]): i for i in issues}
    assert by_item[("UpperLib", "footprint_case_mismatch")]["severity"] == "warning"
    assert by_item[("LowerFp", "footprint_case_mismatch")]["severity"] == "warning"
    assert ("StillBad", "footprint_not_found") in by_item
    assert not any(i["item"] in ("UpperLib", "LowerFp") and i["severity"] == "error" for i in issues)

    users = C.footprint_users(cat, "ULS_Test", "R_Test")["users"]
    flagged = {u["name"]: u["caseMismatch"] for u in users}
    assert flagged["UpperLib"] is True and flagged["LowerFp"] is True and flagged["R_Test"] is False


def test_board_models_resolution_fallbacks(libs):
    cat = _catalog(libs)
    footprints = [
        {"models": [{"path": "${KICAD_CURRENT_LIB}/packages3d/R.step"}]},
        # Saved on another machine: matched by its path tail under a 3D root.
        {"models": [{"path": "C:/Users/someone/uls-hwlib/kicad_lib/packages3d/R.step"}]},
        # Referenced as .wrl, only .step shipped.
        {"models": [{"path": "${KIPRJMOD}/3d/p1.wrl"}]},
        {"models": [{"path": "${UNDEFINED_3D}/nothing_here.step"}]},
        {"models": [{"path": "kicad-embed://part.stp"}]},
        {},
    ]
    out = C.resolve_board_models(cat, footprints, libs["project"].resolve())["models"]
    assert out["${KICAD_CURRENT_LIB}/packages3d/R.step"]["modelId"] == "uls:R.step"
    assert "substituted" not in out["${KICAD_CURRENT_LIB}/packages3d/R.step"]
    foreign = out["C:/Users/someone/uls-hwlib/kicad_lib/packages3d/R.step"]
    assert foreign["status"] == "ok" and foreign["modelId"] == "uls:R.step" and foreign["substituted"]
    alt = out["${KIPRJMOD}/3d/p1.wrl"]
    assert alt["status"] == "ok" and alt["format"] == "step" and alt["substituted"]
    assert C.resolve_model_file(cat, alt["modelId"]).name == "p1.step"
    assert out["${UNDEFINED_3D}/nothing_here.step"]["status"] == "unresolved"
    assert out["kicad-embed://part.stp"]["modelId"] is None


def test_board_models_stock_download_and_embedded_name(libs, monkeypatch, tmp_path):
    import io
    import urllib.error

    from kicad import stock3d

    stock3d._missing.clear()
    monkeypatch.setenv("KICTARCE_STOCK_3D_URL", "https://example.invalid/raw/")
    requested: list[str] = []

    def fake_urlopen(req, timeout=0):
        requested.append(req.full_url)
        if req.full_url.endswith("Nope.step"):
            raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, None)
        return io.BytesIO(b"ISO-10303-21;")

    monkeypatch.setattr(stock3d.urllib.request, "urlopen", fake_urlopen)
    cat = _catalog(libs)
    footprints = [
        {"models": [{"path": "${KICAD8_3DMODEL_DIR}/Resistor_SMD.3dshapes/R_0805_2012Metric.step"}]},
        {"models": [{"path": "${KICAD10_3DMODEL_DIR}/X.3dshapes/Nope.step"}]},
        # Name-only embedded model: found in the 3D library by file name.
        {"models": [{"path": "kicad-embed://r.STEP"}]},
    ]
    out = C.resolve_board_models(cat, footprints, libs["project"].resolve())["models"]
    stock = out["${KICAD8_3DMODEL_DIR}/Resistor_SMD.3dshapes/R_0805_2012Metric.step"]
    assert stock["modelId"] == "kicad-stock:Resistor_SMD.3dshapes/R_0805_2012Metric.step" and stock["remote"]
    assert out["kicad-embed://r.STEP"]["modelId"] == "uls:R.step"

    path = C.resolve_model_file(cat, stock["modelId"])
    assert path.read_bytes() == b"ISO-10303-21;" and path.is_relative_to(tmp_path)
    C.resolve_model_file(cat, stock["modelId"])  # cached: no second download
    assert requested == ["https://example.invalid/raw/Resistor_SMD.3dshapes/R_0805_2012Metric.step"]

    with pytest.raises(FileNotFoundError):
        C.resolve_model_file(cat, out["${KICAD10_3DMODEL_DIR}/X.3dshapes/Nope.step"]["modelId"])
    with pytest.raises(FileNotFoundError):  # negative cache
        C.resolve_model_file(cat, "kicad-stock:X.3dshapes/Nope.step")
    assert len(requested) == 2
    for bad in ("kicad-stock:../etc/passwd.step", "kicad-stock:Resistor_SMD.3dshapes/../../x.step", "kicad-stock:a/b/c.step", "kicad-stock:R.3dshapes/x.txt"):
        with pytest.raises(PermissionError):
            C.resolve_model_file(cat, bad)
