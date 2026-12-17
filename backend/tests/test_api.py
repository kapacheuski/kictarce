import asyncio
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.events import EventHub
from app.main import create_app
from app.service import ProjectManager

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "fixtures" / "minimal"


def make_client(root: Path, watch: bool = False) -> TestClient:
    app = create_app(Settings(roots=[root], watch=watch, frontend_dist=Path("/nonexistent")))
    return TestClient(app)


def test_api_endpoints_on_fixture():
    with make_client(FIXTURE.parent) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        projects = client.get("/api/projects").json()["projects"]
        assert len(projects) == 1
        pid = projects[0]["id"]
        assert pid == "minimal"
        assert projects[0]["counts"]["sheets"] == 1

        detail = client.get(f"/api/projects/{pid}")
        assert detail.status_code == 200
        data = detail.json()
        assert data["title"] == "Minimal Test Board"
        assert data["rev"] == "A"
        assert data["revision"]
        assert len(data["sheets"]) == 1
        assert data["sheets"][0]["netIds"]

        sch = client.get(f"/api/projects/{pid}/scenes/schematic")
        assert sch.status_code == 200
        assert sch.json()["kind"] == "schematic"
        assert len(sch.json()["symbols"]) == 3

        child = client.get(f"/api/projects/{pid}/scenes/schematic", params={"sheet": data["sheets"][0]["id"]})
        assert child.status_code == 200

        pcb = client.get(f"/api/projects/{pid}/scenes/pcb")
        assert pcb.status_code == 200
        assert pcb.json()["kind"] == "pcb"
        assert pcb.headers["etag"]

        lm = client.get(f"/api/projects/{pid}/link-map")
        assert lm.status_code == 200
        assert lm.json()["status"] == "matched"

        bom = client.get(f"/api/projects/{pid}/bom").json()
        assert bom["count"] == 2
        assert {r["reference"] for r in bom["rows"]} == {"R1", "R2"}
        assert {r["layer"] for r in bom["rows"]} == {"F.Cu"}

        stackup = client.get(f"/api/projects/{pid}/stackup").json()
        assert stackup["copperLayers"] == 2
        assert len(stackup["layers"]) >= 2

        files = client.get(f"/api/projects/{pid}/files").json()["files"]
        assert {f["kind"] for f in files} >= {"schematic", "board", "project"}


def test_api_not_found_and_bad_scene():
    with make_client(FIXTURE.parent) as client:
        assert client.get("/api/projects/does-not-exist").status_code == 404
        assert client.get("/api/projects/does-not-exist/scenes/pcb").status_code == 404
        pid = client.get("/api/projects").json()["projects"][0]["id"]
        # An unknown board/file name falls back to schematic matching; unknown sheet id -> 404.
        r = client.get(f"/api/projects/{pid}/scenes/schematic", params={"sheet": "/nope"})
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"


def test_revision_changes_when_file_changes(tmp_path):
    project_dir = tmp_path / "minimal_copy"
    shutil.copytree(FIXTURE, project_dir)
    manager = ProjectManager([tmp_path])
    first = manager.get_entry("minimal_copy")
    rev1 = first.project.revision
    # Touch the schematic with a whitespace change.
    sch = project_dir / "minimal.kicad_sch"
    sch.write_text(sch.read_text() + "\n")
    manager.invalidate_path(sch)
    second = manager.get_entry("minimal_copy")
    assert second.project.revision != rev1


def test_event_hub_publish_and_subscribe():
    async def run():
        hub = EventHub()
        q = await hub.subscribe()
        await hub.publish("project.changed", {"projectId": "minimal", "revision": "abc"})
        item = await asyncio.wait_for(q.get(), timeout=1.0)
        await hub.unsubscribe(q)
        return item

    item = asyncio.run(run())
    assert item["event"] == "project.changed"
    assert item["data"]["projectId"] == "minimal"
