"""Security regression tests for the app layer (S1-S4)."""

import io
import shutil
import subprocess
import threading
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth import LoginThrottle
from app.config import Settings, _auth_db_has_users, load_settings
from app.events import EventHub
from app.github_sync import GitHubSyncService, SyncStore, _run_git, is_github_url
from app.gitutil import git_command, git_env
from app.main import create_app
from app.projects_io import ImportValidationError, import_uploaded_zip, validate_git_url
from app.service import ProjectManager

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "fixtures" / "minimal"


def _zip_with_git(marker: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for file in FIXTURE.iterdir():
            zf.write(file, f"Evil/{file.name}")
        zf.writestr("Evil/.git/HEAD", "ref: refs/heads/main\n")
        zf.writestr(
            "Evil/.git/config",
            f"[core]\n\tfsmonitor = touch {marker}\n[remote \"origin\"]\n\turl = https://github.com/a/b.git\n",
        )
        zf.writestr("Evil/sub/.GIT/config", "[core]\n")
        zf.writestr("Evil/.gitmodules", "[submodule \"x\"]\n\turl = ext::sh -c touch% /tmp/x\n")
    return buf.getvalue()


# --- S1: ZIP import never plants git metadata ---------------------------------
def test_zip_import_strips_git_metadata(tmp_path):
    internal = tmp_path / "internal"
    internal.mkdir()
    upload = tmp_path / "upload.zip"
    upload.write_bytes(_zip_with_git(tmp_path / "pwned"))
    manager = ProjectManager([internal])
    result = import_uploaded_zip(upload, "evil.zip", None, internal, manager)
    dest = internal / result["folder"]
    assert (dest / "minimal.kicad_sch").exists()
    assert not (dest / ".git").exists()
    assert not (dest / ".gitmodules").exists()
    assert not (dest / "sub" / ".GIT").exists()


def test_untracked_git_folder_is_never_registered_or_touched(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git not installed")
    internal = tmp_path / "internal"
    evil = internal / "evil"
    shutil.copytree(FIXTURE, evil)
    marker = tmp_path / "pwned"
    subprocess.run(["git", "init", "-q", str(evil)], check=True)
    subprocess.run(
        ["git", "-C", str(evil), "config", "core.fsmonitor", f"touch {marker}"], check=True
    )
    subprocess.run(
        ["git", "-C", str(evil), "config", "remote.origin.url", "https://github.com/a/b.git"], check=True
    )
    store = SyncStore(tmp_path / "sync.db")
    store.init()
    manager = ProjectManager([internal])
    service = GitHubSyncService(Settings(internal_dir=internal), store, internal, manager, EventHub())
    service.discover_existing()
    assert store.list_repos() == []
    assert not marker.exists()


def test_git_invocations_ignore_repo_fsmonitor_and_hooks(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git not installed")
    repo = tmp_path / "repo"
    repo.mkdir()
    marker = tmp_path / "pwned"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "core.fsmonitor", f"touch {marker}"], check=True)
    (repo / "f.txt").write_text("x")
    code, _out, _err = _run_git(["status", "--porcelain"], cwd=repo)
    assert code == 0
    assert not marker.exists()
    cmd = git_command(["status"])
    assert "core.fsmonitor=" in cmd and "core.hooksPath=/dev/null" in cmd
    assert "protocol.allow=never" in cmd


def test_git_env_is_minimal(monkeypatch):
    monkeypatch.setenv("KICTARCE_GITHUB_TOKEN", "secret-token")
    monkeypatch.setenv("KICTARCE_GITHUB_APP_PRIVATE_KEY", "-----BEGIN-----")
    monkeypatch.setenv("KICTARCE_ADMIN_PASSWORD", "pw")
    env = git_env({"GIT_CONFIG_COUNT": "1"})
    assert "KICTARCE_GITHUB_TOKEN" not in env
    assert "KICTARCE_GITHUB_APP_PRIVATE_KEY" not in env
    assert "KICTARCE_ADMIN_PASSWORD" not in env
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_CONFIG_COUNT"] == "1"
    assert "PATH" in env


def test_git_url_validation_allows_only_https_and_ssh(monkeypatch):
    monkeypatch.delenv("KICTARCE_GIT_ALLOW_FILE", raising=False)
    assert validate_git_url("https://github.com/a/b.git")
    assert validate_git_url("ssh://git@github.com/a/b.git")
    assert validate_git_url("git@github.com:a/b.git")
    for bad in (
        "file:///tmp/repo",
        "http://github.com/a/b.git",
        "git://github.com/a/b.git",
        "ext::sh -c id",
        "ext::sh",
        "fd::3",
        "-uhttps://x",
    ):
        with pytest.raises(ImportValidationError):
            validate_git_url(bad)
    monkeypatch.setenv("KICTARCE_GIT_ALLOW_FILE", "1")
    assert validate_git_url("file:///tmp/repo")


def test_is_github_url_requires_https():
    assert is_github_url("https://github.com/a/b.git")
    assert not is_github_url("http://github.com/a/b.git")
    assert not is_github_url("git@github.com:a/b.git")
    assert not is_github_url("https://github.com.evil.example/a/b.git")


# --- S2: auth defaults and fail-closed ---------------------------------------
def test_auth_db_errors_fail_closed(tmp_path):
    corrupt = tmp_path / "auth.db"
    corrupt.write_bytes(b"this is not a sqlite database" * 100)
    assert _auth_db_has_users(corrupt) is True
    assert _auth_db_has_users(tmp_path / "missing.db") is False


def test_auth_mode_resolution(monkeypatch, tmp_path):
    monkeypatch.setenv("KICTARCE_INTERNAL_DIR", str(tmp_path / "data" / "projects"))
    monkeypatch.setenv("VIEWER_ROOTS", str(tmp_path))
    monkeypatch.delenv("KICTARCE_ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("KICTARCE_ADMIN_PASSWORD_HASH", raising=False)
    for value in ("1", "on", "garbage"):
        monkeypatch.setenv("KICTARCE_AUTH", value)
        assert load_settings().auth_enabled is True, value
    # Auto with no users and no admin credentials: open (local) mode.
    for value in (None, "auto"):
        if value is None:
            monkeypatch.delenv("KICTARCE_AUTH", raising=False)
        else:
            monkeypatch.setenv("KICTARCE_AUTH", value)
        assert load_settings().auth_enabled is False, value
    # Auto with admin credentials, or an unreadable user DB: on.
    monkeypatch.delenv("KICTARCE_AUTH", raising=False)
    monkeypatch.setenv("KICTARCE_ADMIN_PASSWORD", "secret-password")
    assert load_settings().auth_enabled is True
    monkeypatch.delenv("KICTARCE_ADMIN_PASSWORD")
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / "auth.db").write_bytes(b"not a sqlite database" * 100)
    assert load_settings().auth_enabled is True
    for value in ("off", "0", "false", "no"):
        monkeypatch.setenv("KICTARCE_AUTH", value)
        assert load_settings().auth_enabled is False, value


def test_auth_enabled_without_users_allows_first_run_setup(tmp_path):
    settings = Settings(
        roots=[FIXTURE.parent],
        watch=False,
        frontend_dist=Path("/nonexistent"),
        internal_dir=tmp_path / "data" / "projects",
        auth_enabled=True,
        auth_db=tmp_path / "data" / "auth.db",
        cookie_secure=False,
    )
    with TestClient(create_app(settings), client=("127.0.0.1", 40000)) as client:
        me = client.get("/api/auth/me").json()
        assert me["authEnabled"] is True
        assert me["needsSetup"] is True
        assert client.get("/api/projects").status_code == 401
        bad = client.post(
            "/api/auth/setup",
            json={"username": "admin", "password": "short"},
            headers={"Origin": "http://testserver"},
        )
        assert bad.status_code == 422
        created = client.post(
            "/api/auth/setup",
            json={"username": "admin", "password": "adminpass123"},
            headers={"Origin": "http://testserver"},
        )
        assert created.status_code == 200, created.text
        assert created.json()["user"]["role"] == "admin"
        assert "kictarce_session=" in created.headers.get("set-cookie", "")
        me = client.get("/api/auth/me").json()
        assert me["authenticated"] is True
        assert me["needsSetup"] is False
        assert client.get("/api/projects").status_code == 200
        again = client.post(
            "/api/auth/setup",
            json={"username": "other", "password": "anotherpass1"},
            headers={"Origin": "http://testserver"},
        )
        assert again.status_code == 409


def _open_client(tmp_path: Path, host: str) -> TestClient:
    settings = Settings(
        roots=[FIXTURE.parent],
        watch=False,
        frontend_dist=Path("/nonexistent"),
        internal_dir=tmp_path / "internal",
        auth_enabled=False,
    )
    return TestClient(create_app(settings), client=(host, 40000))


def test_auth_off_refuses_admin_and_mutations_from_non_loopback(tmp_path):
    with _open_client(tmp_path, "203.0.113.9") as client:
        # Read-only viewing still works.
        assert client.get("/api/projects").status_code == 200
        assert client.get("/api/projects/minimal").status_code == 200
        # Admin reads and every mutation are refused.
        for path in ("/api/github/status", "/api/projects/import/info", "/api/github/available-repos"):
            r = client.get(path)
            assert r.status_code == 403, path
            assert r.json()["error"]["code"] == "auth_disabled_remote"
        assert client.post("/api/github/token", json={"token": "ghp_123456789012"}).status_code == 403
        assert client.post("/api/projects/import/git", json={"url": "https://github.com/a/b"}).status_code == 403
        assert client.post("/api/projects/import/upload?filename=x.zip", content=b"PK").status_code == 403
        assert client.post("/api/github/sync").status_code == 403
        assert client.delete("/api/github/app").status_code == 403


def test_auth_off_allows_admin_from_loopback_but_not_via_proxy(tmp_path):
    with _open_client(tmp_path, "127.0.0.1") as client:
        assert client.get("/api/github/status").status_code == 200
        proxied = client.get("/api/github/status", headers={"X-Forwarded-For": "198.51.100.7"})
        assert proxied.status_code == 403
        cross = client.post(
            "/api/github/token",
            json={"token": "ghp_123456789012"},
            headers={"Origin": "https://evil.example"},
        )
        assert cross.status_code == 403
        assert cross.json()["error"]["code"] == "bad_origin"


# --- S3: login throttling -----------------------------------------------------
def _auth_client(tmp_path: Path, host: str = "203.0.113.10", **overrides) -> TestClient:
    values = dict(
        roots=[FIXTURE.parent],
        watch=False,
        frontend_dist=Path("/nonexistent"),
        internal_dir=tmp_path / "data" / "projects",
        auth_enabled=True,
        auth_db=tmp_path / "data" / "auth.db",
        admin_username="admin",
        admin_password="adminpass123",
        cookie_secure=False,
    )
    values.update(overrides)
    return TestClient(create_app(Settings(**values)), client=(host, 40000))


def test_throttle_counts_parallel_attempts():
    throttle = LoginThrottle(max_attempts=5)
    allowed = []
    barrier = threading.Barrier(20)

    def attempt():
        barrier.wait()
        allowed.append(throttle.try_acquire({"ip-user:1.2.3.4:admin": 5, "ip:1.2.3.4": 20}) == 0)

    threads = [threading.Thread(target=attempt) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(allowed) == 5


def test_throttle_dict_is_bounded():
    throttle = LoginThrottle(max_keys=100)
    for i in range(1000):
        throttle.try_acquire({f"ip:{i}": 5})
    assert len(throttle) <= 100


def test_lockout_is_per_ip_not_global(tmp_path):
    with _auth_client(tmp_path, host="203.0.113.10") as attacker:
        for _ in range(5):
            assert attacker.post("/api/auth/login", json={"username": "admin", "password": "wrongpass"}).status_code == 401
        assert attacker.post("/api/auth/login", json={"username": "admin", "password": "adminpass123"}).status_code == 429
        # Same app, another client address: the admin can still log in.
        other = TestClient(attacker.app, client=("198.51.100.20", 40000))
        assert other.post("/api/auth/login", json={"username": "admin", "password": "adminpass123"}).status_code == 200


def test_per_ip_limit_across_usernames(tmp_path):
    with _auth_client(tmp_path) as client:
        codes = [
            client.post("/api/auth/login", json={"username": f"user{i}", "password": "wrongpass"}).status_code
            for i in range(25)
        ]
        assert codes[:20] == [401] * 20
        assert set(codes[20:]) == {429}


def test_x_forwarded_for_only_from_trusted_proxy(tmp_path):
    # Untrusted peer: spoofed X-Forwarded-For must not give fresh throttle buckets.
    with _auth_client(tmp_path, host="203.0.113.10") as client:
        for i in range(5):
            r = client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "wrongpass"},
                headers={"X-Forwarded-For": f"10.9.9.{i}"},
            )
            assert r.status_code == 401
        blocked = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "adminpass123"},
            headers={"X-Forwarded-For": "10.9.9.99"},
        )
        assert blocked.status_code == 429
    # Trusted proxy peer (docker network): the forwarded client address is used.
    with _auth_client(tmp_path / "b", host="172.18.0.5") as proxied:
        for _ in range(5):
            r = proxied.post(
                "/api/auth/login",
                json={"username": "admin", "password": "wrongpass"},
                headers={"X-Forwarded-For": "198.51.100.1"},
            )
            assert r.status_code == 401
        other_client = proxied.post(
            "/api/auth/login",
            json={"username": "admin", "password": "adminpass123"},
            headers={"X-Forwarded-For": "198.51.100.2"},
        )
        assert other_client.status_code == 200
