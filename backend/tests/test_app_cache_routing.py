"""Caching, HTTP caching and routing tests for the app layer (P2-P6, C5)."""

import gzip
import shutil
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.service as service_mod
from app.config import Settings
from app.main import create_app
from app.service import ProjectManager

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "fixtures" / "minimal"


def _client(root: Path) -> TestClient:
    return TestClient(create_app(Settings(roots=[root], watch=False, frontend_dist=Path("/nonexistent"))))


def _bump(path: Path) -> None:
    path.write_text(path.read_text() + "\n")
    # Make sure the mtime changes even on coarse-grained filesystems.
    st = path.stat()
    import os

    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


# --- P4: encoded payloads, ETag / 304 ---------------------------------------
def test_scene_etag_304_and_gzip():
    with _client(FIXTURE.parent) as client:
        first = client.get("/api/projects/minimal/scenes/pcb", headers={"Accept-Encoding": "gzip"})
        assert first.status_code == 200
        assert first.headers["content-encoding"] == "gzip"
        assert first.headers["cache-control"] == "private, no-cache"
        assert first.json()["kind"] == "pcb"
        etag = first.headers["etag"]
        assert etag.startswith('"')

        again = client.get("/api/projects/minimal/scenes/pcb", headers={"If-None-Match": etag})
        assert again.status_code == 304
        assert again.content == b""
        weak = client.get("/api/projects/minimal/scenes/pcb", headers={"If-None-Match": f"W/{etag}"})
        assert weak.status_code == 304

        plain = client.get("/api/projects/minimal/scenes/pcb", headers={"Accept-Encoding": "identity"})
        assert plain.status_code == 200
        assert "content-encoding" not in plain.headers
        assert plain.json()["kind"] == "pcb"

        for path in ("link-map", "bom", "nets", "stackup", "scenes/schematic", "scenes?kind=pcb"):
            r = client.get(f"/api/projects/minimal/{path}")
            assert r.status_code == 200, path
            assert r.headers.get("etag"), path
            assert client.get(
                f"/api/projects/minimal/{path}", headers={"If-None-Match": r.headers["etag"]}
            ).status_code == 304


def test_etag_changes_when_files_change(tmp_path):
    shutil.copytree(FIXTURE, tmp_path / "proj")
    with _client(tmp_path) as client:
        e1 = client.get("/api/projects/proj/scenes/schematic").headers["etag"]
        sch = tmp_path / "proj" / "minimal.kicad_sch"
        sch.write_text(sch.read_text().replace("Minimal Test Board", "Changed Board"))
        _bump(sch)
        r = client.get("/api/projects/proj/scenes/schematic", headers={"If-None-Match": e1})
        assert r.status_code == 200
        assert r.headers["etag"] != e1


def test_cached_gzip_is_valid():
    mgr = ProjectManager([FIXTURE.parent])
    payload = mgr.encoded_resource("minimal", "pcb")
    assert gzip.decompress(payload.gzipped()) == payload.body
    assert mgr.encoded_resource("minimal", "pcb") is payload


# --- C5: routing of project ids that end in a sub-resource name -------------
@pytest.mark.parametrize("suffix", ["bom", "nets", "files", "stackup", "link-map", "scenes"])
def test_project_ids_ending_in_resource_names(tmp_path, suffix):
    shutil.copytree(FIXTURE, tmp_path / "hw" / suffix)
    with _client(tmp_path) as client:
        pid = f"hw/{suffix}"
        detail = client.get(f"/api/projects/{pid}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["title"] == "Minimal Test Board"
        assert client.get(f"/api/projects/{pid}/bom").json()["count"] == 2
        assert client.get(f"/api/projects/{pid}/nets").status_code == 200
        assert client.get(f"/api/projects/{pid}/files").json()["projectId"] == pid
        assert client.get(f"/api/projects/{pid}/scenes/pcb").json()["kind"] == "pcb"
        # Explicit, always-unambiguous form.
        assert client.get(f"/api/projects/{pid}/-/stackup").json()["copperLayers"] == 2
        assert client.get(f"/api/projects/{pid}/-/scenes/pcb").json()["kind"] == "pcb"


def test_resource_routes_return_json_errors(monkeypatch):
    def boom(*_args, **_kwargs):
        raise ValueError("synthetic parse failure")

    with _client(FIXTURE.parent) as client:
        monkeypatch.setattr(ProjectManager, "_bom_for", boom)
        monkeypatch.setattr(ProjectManager, "_nets_for", boom)
        monkeypatch.setattr(service_mod, "build_pcb_scene", boom)
        for path, code in (("bom", "bom_error"), ("nets", "nets_error"), ("scenes?kind=pcb", "parse_error")):
            r = client.get(f"/api/projects/minimal/{path}")
            assert r.status_code == 422, path
            assert r.json()["error"]["code"] == code
        missing = client.get("/api/projects/nope/bom")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "project_not_found"


# --- P2/P3/P5/P6: manager cache behaviour ------------------------------------
def test_lru_eviction(tmp_path):
    for name in ("a", "b", "c"):
        shutil.copytree(FIXTURE, tmp_path / name)
    mgr = ProjectManager([tmp_path], max_cached_projects=2)
    for name in ("a", "b", "c"):
        mgr.get_pcb_scene(name)
    assert list(mgr._entries) == ["b", "c"]
    assert set(mgr._pcb) == {"b", "c"}


def test_schematic_edit_keeps_pcb_scene(tmp_path, monkeypatch):
    shutil.copytree(FIXTURE, tmp_path / "p")
    calls = []
    real = service_mod.build_pcb_scene

    def counting(project, board):
        calls.append(board)
        return real(project, board)

    monkeypatch.setattr(service_mod, "build_pcb_scene", counting)
    mgr = ProjectManager([tmp_path])
    pcb1 = mgr.get_pcb_scene("p")
    rev1 = mgr.get_entry("p").project.revision
    sch = tmp_path / "p" / "minimal.kicad_sch"
    _bump(sch)
    pcb2 = mgr.get_pcb_scene("p")
    assert len(calls) == 1
    assert pcb2["revision"] == mgr.get_entry("p").project.revision != rev1
    assert pcb2["tracks"] is pcb1["tracks"]
    # A board edit rebuilds it.
    _bump(tmp_path / "p" / "minimal.kicad_pcb")
    mgr.get_pcb_scene("p")
    assert len(calls) == 2


def test_nested_sheet_change_invalidates(tmp_path):
    shutil.copytree(FIXTURE, tmp_path / "p")
    mgr = ProjectManager([tmp_path])
    entry = mgr.get_entry("p")
    # Simulate a sub-sheet in a sub-directory tracked by file_hashes.
    sub = tmp_path / "p" / "sheets" / "child.kicad_sch"
    sub.parent.mkdir()
    sub.write_text("x")
    entry.project.file_hashes["sheets/child.kicad_sch"] = "deadbeef"
    entry.signature = mgr._entry_signature(entry.directory, entry.project)
    assert mgr.get_entry("p") is entry
    _bump(sub)
    assert mgr.get_entry("p") is not entry


def test_summary_does_not_build_pcb(monkeypatch):
    def fail(*_a, **_k):
        raise AssertionError("summary must not build the PCB scene")

    monkeypatch.setattr(service_mod, "build_pcb_scene", fail)
    mgr = ProjectManager([FIXTURE.parent])
    summary = mgr.get_summary("minimal")
    assert summary["hasBoard"] is True
    assert "boardStats" in summary


def test_single_flight_pcb_build(tmp_path, monkeypatch):
    shutil.copytree(FIXTURE, tmp_path / "p")
    calls = []
    real = service_mod.build_pcb_scene

    def slow(project, board):
        calls.append(1)
        time.sleep(0.3)
        return real(project, board)

    monkeypatch.setattr(service_mod, "build_pcb_scene", slow)
    mgr = ProjectManager([tmp_path])
    mgr.get_entry("p")
    results = []
    threads = [threading.Thread(target=lambda: results.append(mgr.get_pcb_scene("p"))) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1
    assert all(r is results[0] for r in results)


def test_other_project_not_blocked_by_slow_build(tmp_path, monkeypatch):
    shutil.copytree(FIXTURE, tmp_path / "slow")
    shutil.copytree(FIXTURE, tmp_path / "fast")
    real = service_mod.build_pcb_scene
    started = threading.Event()

    def maybe_slow(project, board):
        if project.id == "slow":
            started.set()
            time.sleep(1.0)
        return real(project, board)

    monkeypatch.setattr(service_mod, "build_pcb_scene", maybe_slow)
    mgr = ProjectManager([tmp_path])
    mgr.get_entry("slow")
    mgr.get_entry("fast")
    t = threading.Thread(target=lambda: mgr.get_pcb_scene("slow"))
    t.start()
    started.wait(2)
    t0 = time.monotonic()
    mgr.get_pcb_scene("fast")
    mgr.get_schematic_scene("slow")
    assert time.monotonic() - t0 < 0.8
    t.join()


def test_exclusive_blocks_builds(tmp_path):
    shutil.copytree(FIXTURE, tmp_path / "p")
    mgr = ProjectManager([tmp_path])
    done = threading.Event()
    with mgr.exclusive(["p"]):
        t = threading.Thread(target=lambda: (mgr.get_pcb_scene("p"), done.set()))
        t.start()
        time.sleep(0.2)
        assert not done.is_set()
    t.join(5)
    assert done.is_set()
