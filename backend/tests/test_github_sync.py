import base64
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.github_sync import build_app_jwt
from app.main import create_app

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "fixtures" / "minimal"


@pytest.fixture(autouse=True)
def _allow_file_git_remotes(monkeypatch):
    # Local bare repositories are cloned via file:// in tests; production only
    # allows https/ssh unless KICTARCE_GIT_ALLOW_FILE=1.
    monkeypatch.setenv("KICTARCE_GIT_ALLOW_FILE", "1")


def git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def make_repo(tmp_path: Path) -> tuple[Path, Path]:
    work = tmp_path / "work"
    work.mkdir()
    for file in FIXTURE.iterdir():
        if file.is_file():
            shutil.copy2(file, work / file.name)
    git("init", "-q", "-b", "main", cwd=work)
    git("config", "user.email", "test@example.com", cwd=work)
    git("config", "user.name", "Test", cwd=work)
    git("add", ".", cwd=work)
    git("commit", "-q", "-m", "initial", cwd=work)
    bare = tmp_path / "remote.git"
    git("clone", "-q", "--bare", str(work), str(bare))
    return work, bare


def make_client(tmp_path: Path) -> TestClient:
    internal = tmp_path / "internal"
    app = create_app(
        Settings(
            roots=[tmp_path],
            watch=False,
            frontend_dist=Path("/nonexistent"),
            internal_dir=internal,
            github_poll_interval=0,
        )
    )
    # Auth is disabled in these tests: admin routes are only allowed from loopback.
    return TestClient(app, client=("127.0.0.1", 50000))


def test_git_import_is_tracked_and_sync_pulls_new_commit(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git not installed")
    work, bare = make_repo(tmp_path)
    url = bare.as_uri()

    with make_client(tmp_path) as client:
        imported = client.post("/api/projects/import/git", json={"url": url, "folder": "demo"})
        assert imported.status_code == 200, imported.text
        data = imported.json()
        assert data["projects"] == ["demo"]
        assert data["repo"]["folder"] == "demo"
        assert data["repo"]["url"] == url
        assert data["repo"]["branch"] == "main"
        assert data["repo"]["autoSync"] is True

        status = client.get("/api/github/status").json()
        assert [r["folder"] for r in status["repos"]] == ["demo"]
        first_commit = status["repos"][0]["lastCommit"]
        assert first_commit

        # Push a schematic update to the remote.
        sch = work / "minimal.kicad_sch"
        sch.write_text(sch.read_text().replace("Minimal Test Board", "Synced Test Board"))
        git("add", ".", cwd=work)
        git("commit", "-q", "-m", "update schematic", cwd=work)
        git("push", "-q", str(bare), "main", cwd=work)
        new_remote_commit = git("rev-parse", "HEAD", cwd=work)

        synced = client.post("/api/github/repos/demo/sync")
        assert synced.status_code == 200, synced.text
        result = synced.json()
        assert result["ok"] is True
        assert result["changed"] is True
        assert result["commit"] == new_remote_commit
        assert result["previousCommit"] == first_commit
        assert result["repo"]["lastCommit"] == new_remote_commit
        assert result["repo"]["lastError"] is None

        detail = client.get("/api/projects/demo").json()
        assert detail["title"] == "Synced Test Board"

        # A second sync reports up to date.
        again = client.post("/api/github/repos/demo/sync").json()
        assert again["ok"] is True
        assert again["changed"] is False
        assert again["commit"] == new_remote_commit


def test_github_connection_status_and_toggle(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git not installed")
    work, bare = make_repo(tmp_path)
    with make_client(tmp_path) as client:
        imported = client.post(
            "/api/projects/import/git",
            json={"url": bare.as_uri(), "folder": "demo"},
        )
        assert imported.status_code == 200

        status = client.get("/api/github/status").json()
        assert status["auth"]["configured"] is False
        assert status["auth"]["mode"] == "none"
        assert status["gitAvailable"] is True

        saved = client.post("/api/github/token", json={"token": "ghp_testtoken1234567890"})
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"]["auth"]["configured"] is True
        assert saved.json()["status"]["auth"]["mode"] == "stored_token"
        assert saved.json()["status"]["auth"]["hasStoredToken"] is True
        # Token secret is never returned by the status endpoint.
        assert "ghp_testtoken" not in saved.text
        assert "ghp_testtoken" not in client.get("/api/github/status").text

        bad = client.post("/api/github/token", json={"token": "short"})
        assert bad.status_code == 422

        toggled = client.patch("/api/github/repos/demo", json={"autoSync": False})
        assert toggled.status_code == 200
        assert toggled.json()["repo"]["autoSync"] is False

        cleared = client.delete("/api/github/token")
        assert cleared.status_code == 200
        assert cleared.json()["status"]["auth"]["hasStoredToken"] is False
        assert cleared.json()["status"]["auth"]["configured"] is False

        # Credentials embedded in a remote URL are rejected instead of stored.
        bad_url = client.post(
            "/api/projects/import/git",
            json={"url": "https://user:token@github.com/example/private.git", "folder": "x"},
        )
        assert bad_url.status_code == 422
        assert "credentials" in bad_url.json()["error"]["message"].lower()


def test_untracked_git_checkout_is_not_auto_registered(tmp_path):
    """Only repositories recorded in sync.db are synced (security: S1)."""
    if not shutil.which("git"):
        pytest.skip("git not installed")
    work, bare = make_repo(tmp_path)
    internal = tmp_path / "internal"
    with make_client(tmp_path) as client:
        assert client.post(
            "/api/projects/import/git",
            json={"url": bare.as_uri(), "folder": "demo"},
        ).status_code == 200
    # Without its sync.db record the checkout is untrusted and never tracked.
    (tmp_path / "sync.db").unlink()
    with make_client(tmp_path) as client:
        status = client.get("/api/github/status").json()
        assert status["repos"] == []
    assert (internal / "demo" / ".git").is_dir()


def test_sync_publishes_project_changed_event(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git not installed")
    import asyncio

    from app.events import EventHub
    from app.github_sync import GitHubSyncService, SyncStore
    from app.projects_io import import_git_project
    from app.service import ProjectManager

    work, bare = make_repo(tmp_path)
    internal = tmp_path / "internal"
    internal.mkdir()
    manager = ProjectManager([tmp_path, internal])
    result = import_git_project(bare.as_uri(), None, "demo", internal, manager)
    assert result["projects"] == ["demo"]

    store = SyncStore(tmp_path / "sync.db")
    store.init()
    settings = Settings(
        roots=[tmp_path],
        watch=False,
        internal_dir=internal,
        github_poll_interval=0,
    )
    hub = EventHub()
    service = GitHubSyncService(settings, store, internal, manager, hub)
    service.register_repo("demo", bare.as_uri())

    sch = work / "minimal.kicad_sch"
    sch.write_text(sch.read_text().replace("Minimal Test Board", "Event Test Board"))
    git("add", ".", cwd=work)
    git("commit", "-q", "-m", "update", cwd=work)
    git("push", "-q", str(bare), "main", cwd=work)

    async def run():
        q = await hub.subscribe()
        res = await service.sync_repo("demo")
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        return res, events

    res, events = asyncio.run(run())
    assert res["ok"] is True
    assert res["changed"] is True
    changed = [e for e in events if e["event"] == "project.changed"]
    assert changed and changed[0]["data"]["projectId"] == "demo"
    assert any(e["event"] == "github.sync" and e["data"]["folder"] == "demo" for e in events)


def test_store_and_remove_github_app_private_key(tmp_path):
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()

    with make_client(tmp_path) as client:
        initial = client.get("/api/github/status").json()["auth"]
        assert initial["appConfigured"] is False
        assert initial["storedAppConfigured"] is False

        bad_id = client.post(
            "/api/github/app",
            json={"appId": "not-a-number", "installationId": "99", "privateKey": pem},
        )
        assert bad_id.status_code == 422
        bad_key = client.post(
            "/api/github/app",
            json={"appId": "123456", "installationId": "99", "privateKey": "not a pem"},
        )
        assert bad_key.status_code == 422
        assert "BEGIN" not in bad_key.text

        saved = client.post(
            "/api/github/app",
            json={"appId": "123456", "installationId": "789012", "privateKey": pem},
        )
        assert saved.status_code == 200, saved.text
        assert "PRIVATE KEY" not in saved.text
        auth = saved.json()["status"]["auth"]
        assert auth["appConfigured"] is True
        assert auth["mode"] == "app"
        assert auth["storedAppConfigured"] is True
        assert auth["appId"] == "123456"
        assert auth["appInstallationId"] == "789012"
        assert auth["appIdSource"] == "stored"
        assert auth["appKeySource"] == "stored"

        status = client.get("/api/github/status")
        assert "PRIVATE KEY" not in status.text

        key_path = tmp_path / "github-app.pem"
        assert key_path.exists()
        assert key_path.read_text().strip() == pem.strip()
        assert (key_path.stat().st_mode & 0o777) == 0o600

        # App ID / installation ID can be updated without re-uploading the stored key.
        updated = client.post(
            "/api/github/app",
            json={"appId": "654321", "installationId": "111222"},
        )
        assert updated.status_code == 200, updated.text
        updated_auth = updated.json()["status"]["auth"]
        assert updated_auth["appId"] == "654321"
        assert updated_auth["appInstallationId"] == "111222"
        assert updated_auth["appKeySource"] == "stored"
        assert key_path.read_text().strip() == pem.strip()

        # Installation ID can be cleared (auto-detect) while keeping the key.
        cleared_inst = client.post(
            "/api/github/app",
            json={"appId": "123456", "privateKey": pem},
        )
        assert cleared_inst.status_code == 200
        assert cleared_inst.json()["status"]["auth"]["appInstallationId"] is None

        removed = client.delete("/api/github/app")
        assert removed.status_code == 200
        assert removed.json()["status"]["auth"]["appConfigured"] is False
        assert removed.json()["status"]["auth"]["storedAppConfigured"] is False
        assert not key_path.exists()


def test_available_repositories_listing(tmp_path, monkeypatch):
    if not shutil.which("git"):
        pytest.skip("git not installed")
    work, bare = make_repo(tmp_path)
    with make_client(tmp_path) as client:
        not_configured = client.get("/api/github/available-repos")
        assert not_configured.status_code == 400
        assert not_configured.json()["error"]["code"] == "github_not_configured"

        assert client.post("/api/github/token", json={"token": "ghp_testtoken1234567890"}).status_code == 200

        calls = []

        def fake_api(method, path, token, body=None):
            calls.append((method, path, token))
            if path.startswith("/user/repos"):
                if "page=1" in path:
                    return 200, {}, [
                        {
                            "full_name": "acme/board",
                            "name": "board",
                            "owner": {"login": "acme"},
                            "private": True,
                            "default_branch": "main",
                            "clone_url": "https://github.com/acme/board.git",
                            "html_url": "https://github.com/acme/board",
                            "updated_at": "2026-01-01T00:00:00Z",
                        },
                        {
                            "full_name": "other/demo",
                            "name": "demo",
                            "owner": {"login": "other"},
                            "private": False,
                            "default_branch": "master",
                            "clone_url": "https://github.com/other/demo.git",
                            "html_url": "https://github.com/other/demo",
                        },
                    ]
                return 200, {}, []
            return 200, {}, {}

        monkeypatch.setattr("app.github_sync._api_request", fake_api)
        resp = client.get("/api/github/available-repos")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total"] == 2
        names = {r["fullName"]: r for r in data["repos"]}
        assert set(names) == {"acme/board", "other/demo"}
        assert names["acme/board"]["private"] is True
        assert names["acme/board"]["defaultBranch"] == "main"
        assert names["acme/board"]["cloneUrl"] == "https://github.com/acme/board.git"
        assert names["acme/board"]["tracked"] is False
        assert names["other/demo"]["private"] is False
        assert all(call[2] == "ghp_testtoken1234567890" for call in calls)

        # GitHub API failures are surfaced with a useful error code.
        def failing_api(method, path, token, body=None):
            raise __import__("app.github_sync", fromlist=["GitHubApiError"]).GitHubApiError(
                403, "Resource not accessible by personal access token"
            )

        monkeypatch.setattr("app.github_sync._api_request", failing_api)
        failed = client.get("/api/github/available-repos")
        assert failed.status_code == 502
        assert failed.json()["error"]["code"] == "github_api_error"
        assert "not accessible" in failed.json()["error"]["message"]


def test_github_app_jwt_builder():
    cryptography = pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()

    token = build_app_jwt("123456", pem)
    header_b64, payload_b64, sig_b64 = token.split(".")

    def decode(part: str):
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))

    assert decode(header_b64)["alg"] == "RS256"
    assert decode(payload_b64)["iss"] == "123456"
    signing_input = f"{header_b64}.{payload_b64}".encode()
    signature = base64.urlsafe_b64decode(sig_b64 + "=" * (-len(sig_b64) % 4))
    key.public_key().verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
