from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth import AuthStore, hash_password
from app.config import Settings
from app.main import create_app

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "fixtures" / "minimal"


def _settings(tmp_path: Path, **overrides) -> Settings:
    data = tmp_path / "data"
    values = dict(
        roots=[FIXTURE.parent],
        watch=False,
        frontend_dist=Path("/nonexistent"),
        internal_dir=data / "projects",
        auth_enabled=True,
        auth_db=data / "auth.db",
        admin_username="admin",
        admin_password="adminpass123",
        cookie_secure=False,
    )
    values.update(overrides)
    return Settings(**values)


def make_auth_client(tmp_path: Path, **overrides) -> TestClient:
    return TestClient(create_app(_settings(tmp_path, **overrides)))


def login(client: TestClient, username: str = "admin", password: str = "adminpass123"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def test_unauthenticated_requests_are_rejected(tmp_path):
    with make_auth_client(tmp_path) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.json()["authEnabled"] is True
        assert "roots" not in health.json()

        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json() == {"authEnabled": True, "authenticated": False, "user": None, "needsSetup": False}

        for path in (
            "/api/projects",
            "/api/projects/minimal",
            "/api/projects/import/info",
            "/api/auth/users",
            "/api/events",
        ):
            resp = client.get(path)
            assert resp.status_code == 401, path
            assert resp.json()["error"]["code"] == "unauthorized"

        assert client.post("/api/projects/import/git", json={"url": "https://example.com/x.git"}).status_code == 401
        assert client.get("/docs").status_code == 401


def test_login_logout_and_session_cookie(tmp_path):
    with make_auth_client(tmp_path) as client:
        bad = login(client, "admin", "wrong-password")
        assert bad.status_code == 401
        assert bad.json()["error"]["code"] == "invalid_credentials"
        assert client.get("/api/projects").status_code == 401

        ok = login(client)
        assert ok.status_code == 200, ok.text
        assert ok.json()["user"]["username"] == "admin"
        assert ok.json()["user"]["role"] == "admin"
        assert "password" not in ok.text.lower()
        set_cookie = ok.headers.get("set-cookie", "")
        assert "kictarce_session=" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "SameSite=lax" in set_cookie

        me = client.get("/api/auth/me").json()
        assert me["authenticated"] is True
        assert me["user"]["username"] == "admin"
        assert client.get("/api/projects").status_code == 200
        assert client.get("/api/health").json()["projects"] >= 1

        out = client.post("/api/auth/logout")
        assert out.status_code == 200
        assert client.get("/api/projects").status_code == 401
        assert client.get("/api/auth/me").json()["authenticated"] is False


def test_admin_user_management_and_roles(tmp_path):
    with make_auth_client(tmp_path) as client:
        assert login(client).status_code == 200

        created = client.post(
            "/api/auth/users",
            json={"username": "bob", "password": "viewerpass1", "role": "viewer", "displayName": "Bob"},
        )
        assert created.status_code == 200, created.text
        bob = created.json()["user"]
        assert bob["username"] == "bob"
        assert bob["displayName"] == "Bob"
        assert bob["role"] == "viewer"

        dup = client.post(
            "/api/auth/users",
            json={"username": "BOB", "password": "viewerpass2", "role": "viewer"},
        )
        assert dup.status_code == 409
        short = client.post("/api/auth/users", json={"username": "x", "password": "123"})
        assert short.status_code == 422

        users = client.get("/api/auth/users").json()["users"]
        assert {u["username"] for u in users} == {"admin", "bob"}
        assert all("passwordHash" not in u and "password_hash" not in u for u in users)

        # Viewer can read projects but cannot manage users or import projects.
        assert login(client, "bob", "viewerpass1").status_code == 200
        assert client.get("/api/projects").status_code == 200
        assert client.get("/api/auth/users").status_code == 403
        assert client.get("/api/projects/import/info").status_code == 403

        wrong = client.post(
            "/api/auth/password",
            json={"currentPassword": "nope", "newPassword": "newviewerpass"},
        )
        assert wrong.status_code == 401
        changed = client.post(
            "/api/auth/password",
            json={"currentPassword": "viewerpass1", "newPassword": "newviewerpass"},
        )
        assert changed.status_code == 200
        assert login(client, "bob", "viewerpass1").status_code == 401
        assert login(client, "bob", "newviewerpass").status_code == 200

        # Admin can disable, reset, and delete the viewer.
        assert login(client).status_code == 200
        disabled = client.patch(f"/api/auth/users/{bob['id']}", json={"disabled": True})
        assert disabled.status_code == 200
        assert disabled.json()["user"]["disabled"] is True
        assert login(client, "bob", "newviewerpass").status_code == 401

        enabled = client.patch(
            f"/api/auth/users/{bob['id']}",
            json={"disabled": False, "password": "resetpass123", "role": "admin", "displayName": "Bobby"},
        )
        assert enabled.status_code == 200
        assert enabled.json()["user"]["role"] == "admin"
        assert enabled.json()["user"]["displayName"] == "Bobby"
        assert login(client, "bob", "resetpass123").status_code == 200

        # Self-protection / last-admin protection.
        assert login(client).status_code == 200
        me_id = client.get("/api/auth/me").json()["user"]["id"]
        assert client.delete(f"/api/auth/users/{me_id}").status_code == 422
        assert client.patch(f"/api/auth/users/{me_id}", json={"disabled": True}).status_code == 422
        assert client.patch(f"/api/auth/users/{me_id}", json={"role": "viewer"}).status_code == 422

        assert client.delete(f"/api/auth/users/{bob['id']}").status_code == 200
        assert {u["username"] for u in client.get("/api/auth/users").json()["users"]} == {"admin"}


def test_last_admin_cannot_be_removed_in_store(tmp_path):
    store = AuthStore(tmp_path / "auth.db")
    store.init()
    admin, created = store.bootstrap_admin("admin", "adminpass123")
    assert created is True
    with pytest.raises(Exception) as exc:
        store.update_user(admin["id"], role="viewer")
    assert "administrator" in str(exc.value).lower()
    with pytest.raises(Exception):
        store.delete_user(admin["id"])


def test_bootstrap_with_password_hash_and_cli(tmp_path, monkeypatch, capsys):
    from app import auth_cli

    encoded = hash_password("hashedpass123")
    with make_auth_client(tmp_path, admin_password=None, admin_password_hash=encoded) as client:
        assert login(client, "admin", "hashedpass123").status_code == 200

    # CLI user management uses KICTARCE_INTERNAL_DIR to locate auth.db.
    monkeypatch.setenv("KICTARCE_INTERNAL_DIR", str(tmp_path / "data" / "projects"))
    monkeypatch.delenv("KICTARCE_AUTH_DB", raising=False)
    monkeypatch.delenv("VIEWER_ROOTS", raising=False)
    assert auth_cli.main(["add-user", "cliadmin", "--password", "clipass123", "--role", "admin"]) == 0
    assert auth_cli.main(["list-users"]) == 0
    output = capsys.readouterr().out
    assert "cliadmin" in output
    assert auth_cli.main(["set-password", "cliadmin", "--password", "newclipass123"]) == 0
    assert auth_cli.main(["disable-user", "cliadmin"]) == 0
    assert auth_cli.main(["delete-user", "cliadmin"]) == 0


def test_login_throttle_after_repeated_failures(tmp_path):
    with make_auth_client(tmp_path) as client:
        for _ in range(5):
            resp = login(client, "admin", "wrong")
            assert resp.status_code == 401
        blocked = login(client, "admin", "adminpass123")
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "too_many_attempts"
