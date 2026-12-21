import io
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "fixtures" / "minimal"


@pytest.fixture(autouse=True)
def _allow_file_git_remotes(monkeypatch):
    # Local bare repositories are cloned via file:// in tests; production only
    # allows https/ssh unless KICTARCE_GIT_ALLOW_FILE=1.
    monkeypatch.setenv("KICTARCE_GIT_ALLOW_FILE", "1")


def _minimal_zip(folder: str = "Demo") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in FIXTURE.iterdir():
            if file.is_file():
                zf.write(file, f"{folder}/{file.name}")
    return buf.getvalue()


def _make_client(tmp_path: Path) -> TestClient:
    root = tmp_path / "projects"
    root.mkdir()
    internal = tmp_path / "internal"
    app = create_app(
        Settings(
            roots=[root],
            watch=False,
            frontend_dist=Path("/nonexistent"),
            internal_dir=internal,
        )
    )
    # Auth is disabled in these tests: admin routes are only allowed from loopback.
    return TestClient(app, client=("127.0.0.1", 50000))


def test_zip_upload_imports_into_internal_folder(tmp_path):
    internal = tmp_path / "internal"
    with _make_client(tmp_path) as client:
        info = client.get("/api/projects/import/info").json()
        assert info["internalDir"] == str(internal.resolve())

        resp = client.post(
            "/api/projects/import/upload",
            params={"filename": "demo.zip"},
            content=_minimal_zip("Demo"),
            headers={"Content-Type": "application/zip"},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["folder"] == "Demo"
        assert data["projects"] == ["Demo"]
        assert (internal / "Demo" / "minimal.kicad_sch").exists()

        projects = client.get("/api/projects").json()["projects"]
        assert any(p["id"] == "Demo" for p in projects)
        detail = client.get("/api/projects/Demo")
        assert detail.status_code == 200
        assert detail.json()["title"] == "Minimal Test Board"

        # Duplicate folder is rejected without overwriting.
        dup = client.post(
            "/api/projects/import/upload",
            params={"filename": "demo.zip"},
            content=_minimal_zip("Demo"),
            headers={"Content-Type": "application/zip"},
        )
        assert dup.status_code == 409

        # Invalid archive is rejected.
        bad = client.post(
            "/api/projects/import/upload",
            params={"filename": "bad.zip"},
            content=b"not a zip",
            headers={"Content-Type": "application/zip"},
        )
        assert bad.status_code == 422

        # Zip-slip path is rejected.
        slip = io.BytesIO()
        with zipfile.ZipFile(slip, "w") as zf:
            zf.writestr("../evil.kicad_sch", "x")
        unsafe = client.post(
            "/api/projects/import/upload",
            params={"filename": "unsafe.zip"},
            content=slip.getvalue(),
            headers={"Content-Type": "application/zip"},
        )
        assert unsafe.status_code == 422
        assert not (internal.parent / "evil.kicad_sch").exists()


def test_git_import_into_internal_folder(tmp_path):
    if not shutil.which("git"):
        import pytest

        pytest.skip("git not installed")
    repo = tmp_path / "repo"
    repo.mkdir()
    for file in FIXTURE.iterdir():
        if file.is_file():
            shutil.copy2(file, repo / file.name)

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    git("add", ".")
    git("commit", "-q", "-m", "fixture")
    url = repo.as_uri()

    internal = tmp_path / "internal"
    with _make_client(tmp_path) as client:
        info = client.get("/api/projects/import/info").json()
        assert info["gitAvailable"] is True

        resp = client.post(
            "/api/projects/import/git",
            json={"url": url, "folder": "gitproj"},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["folder"] == "gitproj"
        assert data["projects"] == ["gitproj"]
        assert (internal / "gitproj" / "minimal.kicad_sch").exists()

        projects = client.get("/api/projects").json()["projects"]
        assert any(p["id"] == "gitproj" for p in projects)

        conflict = client.post(
            "/api/projects/import/git",
            json={"url": url, "folder": "gitproj"},
        )
        assert conflict.status_code == 409

        bad = client.post(
            "/api/projects/import/git",
            json={"url": "ftp://example.com/repo.git"},
        )
        assert bad.status_code == 422
