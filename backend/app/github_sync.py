"""GitHub connection and git repository update tracking."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse, urlunparse

from kicad.project import project_summary

from .config import Settings, _normalize_private_key
from .events import EventHub
from .service import ProjectManager

logger = logging.getLogger("kicad_viewer.github")

GIT_TIMEOUT_SECONDS = 180
GITHUB_API_BASE = "https://api.github.com"


class GitHubApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def github_full_name(url: str) -> str | None:
    """Extract 'owner/repo' from a github.com repository URL."""
    value = (url or "").strip()
    if not value:
        return None
    if value.startswith("git@github.com:"):
        path = value[len("git@github.com:") :]
    else:
        try:
            parsed = urlparse(value)
        except Exception:
            return None
        if (parsed.hostname or "").lower() != "github.com" and not (parsed.hostname or "").lower().endswith(".github.com"):
            return None
        path = parsed.path
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2:
        return None
    return f"{parts[0]}/{parts[1]}".lower()


def is_github_url(url: str) -> bool:
    value = (url or "").strip()
    if value.startswith("git@github.com:") or value.startswith("ssh://git@github.com/"):
        return True
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        return parsed.scheme in ("https", "http") and (host == "github.com" or host.endswith(".github.com"))
    except Exception:
        return False


def clean_repo_url(url: str) -> str:
    """Strip embedded credentials from a repository URL before storing/displaying it."""
    value = (url or "").strip()
    if "://" not in value:
        return value
    try:
        parsed = urlparse(value)
        netloc = parsed.netloc
        if "@" in netloc:
            netloc = netloc.rsplit("@", 1)[1]
        return urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))
    except Exception:
        return value


def _git_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    if extra:
        env.update(extra)
    return env


def git_auth_env(token: str) -> dict[str, str]:
    """Git config env that sends an HTTP Authorization header without storing the token."""
    encoded = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.extraHeader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {encoded}",
    }


def _run_git(
    args: list[str],
    *,
    cwd: Path | None = None,
    extra_env: dict[str, str] | None = None,
    timeout: int = GIT_TIMEOUT_SECONDS,
) -> tuple[int, str, str]:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_git_env(extra_env),
            check=False,
        )
        return result.returncode, result.stdout or "", result.stderr or ""
    except FileNotFoundError:
        return 127, "", "git is not installed on the server"
    except subprocess.TimeoutExpired:
        return 124, "", "git command timed out"


def _local_head(dest: Path) -> str:
    code, out, err = _run_git(["rev-parse", "HEAD"], cwd=dest)
    if code != 0:
        raise RuntimeError(f"Not a git repository: {err.strip() or dest}")
    return out.strip()


def _detect_branch(dest: Path) -> str | None:
    code, out, _ = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=dest)
    branch = out.strip()
    if code == 0 and branch and branch != "HEAD":
        return branch
    code, out, _ = _run_git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=dest)
    branch = out.strip()
    if code == 0 and branch.startswith("origin/"):
        return branch.split("/", 1)[1]
    return None


def _ls_remote(url: str, branch: str, extra_env: dict[str, str] | None) -> str:
    code, out, err = _run_git(
        ["ls-remote", "--heads", url, f"refs/heads/{branch}"],
        extra_env=extra_env,
    )
    if code != 0:
        raise RuntimeError(f"git ls-remote failed: {(err or out).strip().splitlines()[-1][:300]}")
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == f"refs/heads/{branch}":
            return parts[0]
    raise RuntimeError(f"Branch '{branch}' was not found in remote repository")


def _fetch_and_reset(dest: Path, branch: str, extra_env: dict[str, str] | None) -> None:
    code, out, err = _run_git(
        ["fetch", "--depth", "1", "--prune", "origin", branch],
        cwd=dest,
        extra_env=extra_env,
    )
    if code != 0:
        raise RuntimeError(f"git fetch failed: {(err or out).strip().splitlines()[-1][:300]}")
    code, out, err = _run_git(["reset", "--hard", "FETCH_HEAD"], cwd=dest)
    if code != 0:
        raise RuntimeError(f"git reset failed: {(err or out).strip().splitlines()[-1][:300]}")


def build_app_jwt(app_id: str, private_key_pem: str) -> str:
    """Create a short-lived RS256 JWT for GitHub App authentication."""
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("cryptography is required for GitHub App authentication") from exc

    key = serialization.load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    payload = {"iat": now - 60, "exp": now + 540, "iss": str(app_id)}

    def enc(value: dict[str, Any]) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    signing_input = f"{enc(header)}.{enc(payload)}".encode("utf-8")
    signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    sig = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
    return f"{signing_input.decode('ascii')}.{sig}"


def _api_request(
    method: str,
    path: str,
    token: str,
    *,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, str], Any]:
    url = path if path.startswith("http://") or path.startswith("https://") else f"{GITHUB_API_BASE}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "KicTarce",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8") or "{}"
            return resp.status, dict(resp.headers.items()), json.loads(raw)
    except urllib.error.HTTPError as exc:
        raw = ""
        try:
            raw = exc.read().decode("utf-8") or ""
        except Exception:
            pass
        message = f"GitHub API returned {exc.code}"
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed.get("message"):
                message = str(parsed["message"])
        except Exception:
            pass
        raise GitHubApiError(exc.code, message) from exc
    except urllib.error.URLError as exc:
        raise GitHubApiError(0, f"Could not reach GitHub API: {exc.reason}") from exc


class SyncStore:
    """SQLite persistence for tracked git repositories and GitHub settings."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.RLock()

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self._db() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS repos (
                    folder TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    branch TEXT,
                    last_commit TEXT,
                    last_checked TEXT,
                    last_synced TEXT,
                    last_error TEXT,
                    auto_sync INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock, self._db() as conn:
            conn.execute(
                "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, value, now_iso()),
            )

    def delete_setting(self, key: str) -> None:
        with self._lock, self._db() as conn:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))

    @staticmethod
    def _row_to_repo(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "folder": row["folder"],
            "url": row["url"],
            "branch": row["branch"],
            "lastCommit": row["last_commit"],
            "lastChecked": row["last_checked"],
            "lastSynced": row["last_synced"],
            "lastError": row["last_error"],
            "autoSync": bool(row["auto_sync"]),
            "updatedAt": row["updated_at"],
        }

    def list_repos(self) -> list[dict[str, Any]]:
        with self._lock, self._db() as conn:
            rows = conn.execute("SELECT * FROM repos ORDER BY folder COLLATE NOCASE").fetchall()
            return [self._row_to_repo(r) for r in rows]

    def get_repo(self, folder: str) -> dict[str, Any] | None:
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM repos WHERE folder = ?", (folder,)).fetchone()
            return self._row_to_repo(row) if row else None

    def upsert_repo(
        self,
        folder: str,
        url: str,
        branch: str | None = None,
        commit: str | None = None,
        *,
        auto_sync: bool = True,
    ) -> dict[str, Any]:
        now = now_iso()
        with self._lock, self._db() as conn:
            existing = conn.execute("SELECT * FROM repos WHERE folder = ?", (folder,)).fetchone()
            if existing:
                conn.execute(
                    "UPDATE repos SET url = ?, branch = ?, last_commit = ?, auto_sync = ?, updated_at = ? "
                    "WHERE folder = ?",
                    (
                        url,
                        branch if branch is not None else existing["branch"],
                        commit if commit is not None else existing["last_commit"],
                        1 if auto_sync else 0,
                        now,
                        folder,
                    ),
                )
            else:
                conn.execute(
                    "INSERT INTO repos (folder, url, branch, last_commit, last_checked, last_synced, "
                    "last_error, auto_sync, created_at, updated_at) VALUES (?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?)",
                    (folder, url, branch, commit, 1 if auto_sync else 0, now, now),
                )
            row = conn.execute("SELECT * FROM repos WHERE folder = ?", (folder,)).fetchone()
            assert row is not None
            return self._row_to_repo(row)

    def update_repo(self, folder: str, **fields: Any) -> dict[str, Any] | None:
        mapping = {
            "url": "url",
            "branch": "branch",
            "last_commit": "last_commit",
            "last_checked": "last_checked",
            "last_synced": "last_synced",
            "last_error": "last_error",
            "auto_sync": "auto_sync",
        }
        sets: list[str] = []
        values: list[Any] = []
        for key, value in fields.items():
            column = mapping.get(key)
            if column is None:
                continue
            sets.append(f"{column} = ?")
            values.append(1 if (key == "auto_sync" and bool(value)) else (0 if key == "auto_sync" else value))
        if not sets:
            return self.get_repo(folder)
        sets.append("updated_at = ?")
        values.append(now_iso())
        values.append(folder)
        with self._lock, self._db() as conn:
            cur = conn.execute(f"UPDATE repos SET {', '.join(sets)} WHERE folder = ?", values)
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM repos WHERE folder = ?", (folder,)).fetchone()
            return self._row_to_repo(row) if row else None

    def delete_repo(self, folder: str) -> None:
        with self._lock, self._db() as conn:
            conn.execute("DELETE FROM repos WHERE folder = ?", (folder,))


class GitHubSyncService:
    def __init__(
        self,
        settings: Settings,
        store: SyncStore,
        internal_dir: Path,
        manager: ProjectManager,
        hub: EventHub,
    ) -> None:
        self.settings = settings
        self.store = store
        self.internal_dir = internal_dir
        self.manager = manager
        self.hub = hub
        self._app_token: str | None = None
        self._app_token_expires = 0.0
        self._app_error: str | None = None
        self._app_lock = threading.Lock()
        self._folder_locks: dict[str, asyncio.Lock] = {}
        self._folder_locks_guard = asyncio.Lock()

    # --- GitHub credentials -------------------------------------------
    def _stored_key_path(self) -> Path:
        return self.store.db_path.parent / "github-app.pem"

    def _reset_app_cache(self) -> None:
        with self._app_lock:
            self._app_token = None
            self._app_token_expires = 0.0
            self._app_error = None

    def _app_config(self) -> dict[str, Any]:
        """Resolve effective GitHub App credentials (stored values override env)."""
        stored_app_id = self.store.get_setting("github_app_id")
        stored_install_raw = self.store.get_setting("github_app_installation_id")
        stored_key_path = self._stored_key_path()
        stored_key: str | None = None
        stored_key_readable = False
        if stored_key_path.exists():
            try:
                stored_key = _normalize_private_key(stored_key_path.read_text(encoding="utf-8"))
                stored_key_readable = bool(stored_key)
            except OSError:
                stored_key = None

        if stored_app_id:
            app_id: str | None = stored_app_id.strip()
            app_id_source = "stored"
        else:
            app_id = self.settings.github_app_id
            app_id_source = "env" if app_id else None

        if stored_install_raw is not None:
            installation_id = stored_install_raw.strip() or None
        else:
            installation_id = self.settings.github_app_installation_id

        if stored_key_readable:
            private_key = stored_key
            key_source = "stored"
        else:
            private_key = self.settings.github_app_private_key
            key_source = "env" if private_key else None

        stored_configured = bool(stored_app_id or stored_key_path.exists())
        return {
            "app_id": app_id,
            "installation_id": installation_id,
            "private_key": private_key,
            "app_id_source": app_id_source,
            "key_source": key_source,
            "stored_configured": stored_configured,
            "stored_key_exists": stored_key_path.exists(),
        }

    def app_configured(self) -> bool:
        cfg = self._app_config()
        return bool(cfg["app_id"] and cfg["private_key"])

    def auth_info(self) -> dict[str, Any]:
        has_stored = bool(self.store.get_setting("github_token"))
        env_token = bool(self.settings.github_token)
        cfg = self._app_config()
        app = bool(cfg["app_id"] and cfg["private_key"])
        if app:
            mode = "app"
        elif has_stored:
            mode = "stored_token"
        elif env_token:
            mode = "env_token"
        else:
            mode = "none"
        app_id_set = bool(cfg["app_id"])
        app_key_set = bool(cfg["private_key"])
        partial = app_id_set != app_key_set
        hint = None
        if partial:
            if app_id_set and not app_key_set:
                hint = "GitHub App ID is set, but the private key is missing. Upload a .pem file (or set the env key)."
            else:
                hint = "A GitHub App private key is stored, but the App ID is missing. Enter the numeric App ID."
        return {
            "configured": mode != "none",
            "mode": mode,
            "appConfigured": app,
            "hasStoredToken": has_stored,
            "envTokenConfigured": env_token,
            "appInstallationId": cfg["installation_id"] if app else None,
            "appId": cfg["app_id"] if app_id_set else None,
            "lastAppError": self._app_error,
            "appIdConfigured": app_id_set,
            "appPrivateKeyConfigured": app_key_set,
            "partialAppConfig": partial,
            "configHint": hint,
            "storedAppConfigured": bool(cfg["stored_configured"]),
            "appIdSource": cfg["app_id_source"],
            "appKeySource": cfg["key_source"],
        }

    def set_stored_app(
        self,
        app_id: str,
        installation_id: str | None,
        private_key: str | None,
    ) -> None:
        app_id_value = (app_id or "").strip()
        if not re.fullmatch(r"\d{1,20}", app_id_value):
            raise ValueError("GitHub App ID must be the numeric App ID from the app's General page")
        install_value = (installation_id or "").strip()
        if install_value and not re.fullmatch(r"\d{1,20}", install_value):
            raise ValueError("Installation ID must be numeric (or leave it blank to auto-detect)")
        key_path = self._stored_key_path()
        raw_key = (private_key or "").strip()
        pem: str | None = None
        if raw_key:
            pem = _normalize_private_key(raw_key)
            if len(pem) > 32768:
                raise ValueError("Private key file is too large")
            try:
                from cryptography.hazmat.primitives import serialization
                from cryptography.hazmat.primitives.asymmetric import rsa
            except Exception as exc:  # pragma: no cover
                raise ValueError("Server is missing cryptography support for private keys") from exc
            try:
                key_obj = serialization.load_pem_private_key(pem.encode("utf-8"), password=None)
            except Exception as exc:
                raise ValueError(
                    "Could not read the GitHub App private key. Upload the unencrypted .pem file downloaded from GitHub."
                ) from exc
            if not isinstance(key_obj, rsa.RSAPrivateKey):
                raise ValueError("GitHub App private key must be an RSA key in PEM format")
        elif not key_path.exists():
            raise ValueError("Upload the GitHub App private key (.pem) file")

        if pem is not None:
            key_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = key_path.with_name(f".github-app.pem.{uuid.uuid4().hex[:8]}.tmp")
            try:
                fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(pem)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(tmp_path, 0o600)
                os.replace(tmp_path, key_path)
                os.chmod(key_path, 0o600)
            finally:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        self.store.set_setting("github_app_id", app_id_value)
        self.store.set_setting("github_app_installation_id", install_value)
        self._reset_app_cache()

    def clear_stored_app(self) -> None:
        self.store.delete_setting("github_app_id")
        self.store.delete_setting("github_app_installation_id")
        try:
            self._stored_key_path().unlink(missing_ok=True)
        except OSError:
            pass
        self._reset_app_cache()

    def set_stored_token(self, token: str | None) -> None:
        if token:
            value = token.strip()
            if len(value) < 8 or len(value) > 512 or any(ch.isspace() for ch in value):
                raise ValueError("That does not look like a valid GitHub token")
            self.store.set_setting("github_token", value)
        else:
            self.store.delete_setting("github_token")

    def _get_app_token(self, force: bool = False) -> str:
        now = time.time()
        with self._app_lock:
            if not force and self._app_token and now < self._app_token_expires - 60:
                return self._app_token
            cfg = self._app_config()
            app_id = cfg["app_id"]
            pem = cfg["private_key"]
            if not app_id or not pem:
                raise RuntimeError("GitHub App credentials are not configured")
            try:
                jwt = build_app_jwt(app_id, pem)
                installation_id = cfg["installation_id"]
                if not installation_id:
                    _, _, installs = _api_request("GET", "/app/installations", jwt)
                    if not isinstance(installs, list) or not installs:
                        raise RuntimeError("No GitHub App installations found for this app")
                    installation_id = str(installs[0].get("id"))
                    if not installation_id or installation_id == "None":
                        raise RuntimeError("Could not determine GitHub App installation id")
                _, _, data = _api_request(
                    "POST",
                    f"/app/installations/{installation_id}/access_tokens",
                    jwt,
                    body={},
                )
                token = str(data.get("token") or "")
                if not token:
                    raise RuntimeError("GitHub App token response did not contain a token")
                expires = time.time() + 3600
                raw_exp = data.get("expires_at")
                if isinstance(raw_exp, str):
                    try:
                        expires = datetime.fromisoformat(raw_exp.replace("Z", "+00:00")).timestamp()
                    except Exception:
                        pass
                self._app_token = token
                self._app_token_expires = expires
                self._app_error = None
                return token
            except Exception as exc:
                self._app_error = str(exc)
                raise

    def get_token_with_source(self) -> tuple[str | None, str]:
        if self.app_configured():
            try:
                return self._get_app_token(), "app"
            except Exception as exc:
                logger.warning("GitHub App token request failed: %s", exc)
                # Fall through to manual/env token if available.
        stored = self.store.get_setting("github_token")
        if stored:
            return stored, "stored_token"
        if self.settings.github_token:
            return self.settings.github_token, "env_token"
        return None, "none"

    def get_token(self) -> str | None:
        token, _ = self.get_token_with_source()
        return token

    def git_env_for_url(self, url: str) -> dict[str, str] | None:
        if not is_github_url(url):
            return None
        if "://" in url and urlparse(url).scheme not in ("http", "https"):
            return None
        token = self.get_token()
        if not token:
            return None
        return git_auth_env(token)

    def list_available_repos(self) -> list[dict[str, Any]]:
        """List repositories accessible to the configured GitHub App/token."""
        token, source = self.get_token_with_source()
        if not token:
            raise RuntimeError(
                self._app_error or "No GitHub token or GitHub App configured."
            )

        items: list[dict[str, Any]] = []
        page = 1
        while page <= 10:
            if source == "app":
                _, _, data = _api_request(
                    "GET",
                    f"/installation/repositories?per_page=100&page={page}",
                    token,
                )
                batch = data.get("repositories", []) if isinstance(data, dict) else []
                total = int(data.get("total_count", 0)) if isinstance(data, dict) else 0
                if not isinstance(batch, list):
                    batch = []
                items.extend(x for x in batch if isinstance(x, dict))
                if len(batch) < 100 or (total and len(items) >= total):
                    break
            else:
                _, _, data = _api_request(
                    "GET",
                    f"/user/repos?per_page=100&page={page}&sort=updated&affiliation=owner,collaborator,organization_member",
                    token,
                )
                batch = data if isinstance(data, list) else []
                items.extend(x for x in batch if isinstance(x, dict))
                if len(batch) < 100:
                    break
            page += 1

        tracked_by_name: dict[str, str] = {}
        for repo in self.store.list_repos():
            name = github_full_name(repo.get("url", ""))
            if name:
                tracked_by_name[name] = repo["folder"]

        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in items:
            full_name = str(item.get("full_name") or "").strip()
            if not full_name:
                owner_obj = item.get("owner") if isinstance(item.get("owner"), dict) else {}
                owner = str(owner_obj.get("login") or "")
                name_only = str(item.get("name") or "")
                if owner and name_only:
                    full_name = f"{owner}/{name_only}"
            if not full_name or full_name.lower() in seen:
                continue
            seen.add(full_name.lower())
            owner_obj = item.get("owner") if isinstance(item.get("owner"), dict) else {}
            owner = str(owner_obj.get("login") or full_name.split("/")[0])
            name_only = str(item.get("name") or full_name.split("/")[-1])
            clone_url = str(item.get("clone_url") or f"https://github.com/{full_name}.git")
            tracked_folder = tracked_by_name.get(full_name.lower())
            result.append(
                {
                    "fullName": full_name,
                    "name": name_only,
                    "owner": owner,
                    "private": bool(item.get("private")),
                    "defaultBranch": item.get("default_branch") or None,
                    "cloneUrl": clone_url,
                    "sshUrl": item.get("ssh_url") or None,
                    "htmlUrl": item.get("html_url") or f"https://github.com/{full_name}",
                    "updatedAt": item.get("updated_at") or item.get("pushed_at") or None,
                    "archived": bool(item.get("archived")),
                    "tracked": tracked_folder is not None,
                    "trackedFolder": tracked_folder,
                }
            )
        result.sort(key=lambda r: (r["tracked"], r["fullName"].lower()))
        return result

    def test_connection(self) -> dict[str, Any]:
        info = self.auth_info()
        token, source = self.get_token_with_source()
        if not token:
            message = self._app_error or "No GitHub token or GitHub App configured."
            return {"ok": False, "mode": info["mode"], "source": source, "message": message}
        try:
            if source == "app":
                _, _, data = _api_request("GET", "/installation/repositories?per_page=1", token)
                total = data.get("total_count", 0) if isinstance(data, dict) else 0
                return {
                    "ok": True,
                    "mode": "app",
                    "source": source,
                    "account": "GitHub App",
                    "message": f"GitHub App is working ({total} accessible repositor{'y' if total == 1 else 'ies'}).",
                }
            _, headers, data = _api_request("GET", "/user", token)
            login = data.get("login") if isinstance(data, dict) else None
            name = data.get("name") if isinstance(data, dict) else None
            scopes = ""
            for key, value in headers.items():
                if key.lower() == "x-oauth-scopes":
                    scopes = value
                    break
            label = f"@{login}" if login else "GitHub token"
            if name:
                label = f"{label} ({name})"
            note = f" Scopes: {scopes}." if scopes else ""
            return {
                "ok": True,
                "mode": info["mode"],
                "source": source,
                "login": login,
                "name": name,
                "scopes": scopes,
                "account": login or "GitHub token",
                "message": f"Connected as {label}.{note}",
            }
        except GitHubApiError as exc:
            return {"ok": False, "mode": info["mode"], "source": source, "message": exc.message}

    # --- repository tracking ------------------------------------------
    def register_repo(
        self,
        folder: str,
        url: str,
        branch: str | None = None,
        commit: str | None = None,
    ) -> dict[str, Any]:
        dest = self.internal_dir / folder
        if branch is None and (dest / ".git").exists():
            branch = _detect_branch(dest)
        if commit is None and (dest / ".git").exists():
            try:
                commit = _local_head(dest)
            except Exception:
                commit = None
        return self.store.upsert_repo(folder, clean_repo_url(url), branch, commit)

    def discover_existing(self) -> None:
        if not self.internal_dir.exists():
            return
        try:
            dirs = list(self.internal_dir.iterdir())
        except OSError:
            return
        for child in dirs:
            if not child.is_dir() or child.name.startswith("."):
                continue
            if not (child / ".git").exists():
                continue
            if self.store.get_repo(child.name):
                continue
            code, out, _ = _run_git(["config", "--get", "remote.origin.url"], cwd=child)
            if code != 0 or not out.strip():
                continue
            url = clean_repo_url(out.strip())
            branch = _detect_branch(child)
            try:
                commit = _local_head(child)
            except Exception:
                commit = None
            self.store.upsert_repo(child.name, url, branch, commit)
            logger.info("Tracking existing git project '%s' (%s)", child.name, url)

    def _repo_projects(self, folder: str) -> list[str]:
        try:
            index = self.manager._project_index()
        except Exception:
            return []
        root = (self.internal_dir / folder).resolve()
        found: set[str] = set()
        for pid, directory in index.items():
            if pid == folder or pid.startswith(folder + "/"):
                found.add(pid)
                continue
            try:
                directory.resolve().relative_to(root)
                found.add(pid)
            except (ValueError, OSError):
                continue
        return sorted(found)

    def decorate_repo(self, repo: dict[str, Any]) -> dict[str, Any]:
        folder = repo["folder"]
        dest = self.internal_dir / folder
        exists = dest.is_dir()
        return {
            **repo,
            "projects": self._repo_projects(folder),
            "exists": exists,
            "isGitHub": is_github_url(repo.get("url", "")),
        }

    def list_repos(self) -> list[dict[str, Any]]:
        return [self.decorate_repo(r) for r in self.store.list_repos()]

    def status(self) -> dict[str, Any]:
        return {
            "auth": self.auth_info(),
            "pollInterval": self.settings.github_poll_interval,
            "gitAvailable": shutil.which("git") is not None,
            "repos": self.list_repos(),
        }

    # --- synchronization ----------------------------------------------
    def _sync_blocking(self, repo: dict[str, Any]) -> dict[str, Any]:
        folder = repo["folder"]
        url = repo["url"]
        dest = self.internal_dir / folder
        checked_at = now_iso()
        if not (dest / ".git").exists():
            error = f"Git repository folder is missing: {folder}"
            self.store.update_repo(folder, last_checked=checked_at, last_error=error)
            return {"changed": False, "commit": None, "previousCommit": repo.get("lastCommit"), "error": error}
        branch = repo.get("branch") or _detect_branch(dest) or "main"
        token: str | None = None
        try:
            if is_github_url(url):
                token = self.get_token()
            extra_env = git_auth_env(token) if token else None
            remote_sha = _ls_remote(url, branch, extra_env)
            local_sha = _local_head(dest)
            if remote_sha == local_sha:
                self.store.update_repo(
                    folder,
                    branch=branch,
                    last_commit=local_sha,
                    last_checked=checked_at,
                    last_error=None,
                )
                return {
                    "changed": False,
                    "commit": local_sha,
                    "previousCommit": local_sha,
                    "branch": branch,
                    "error": None,
                }
            _fetch_and_reset(dest, branch, extra_env)
            new_head = _local_head(dest)
            self.store.update_repo(
                folder,
                branch=branch,
                last_commit=new_head,
                last_checked=checked_at,
                last_synced=now_iso(),
                last_error=None,
            )
            logger.info("Updated git project '%s' %s -> %s", folder, local_sha[:8], new_head[:8])
            return {
                "changed": True,
                "commit": new_head,
                "previousCommit": local_sha,
                "branch": branch,
                "error": None,
            }
        except Exception as exc:
            message = str(exc)
            if token:
                message = message.replace(token, "***")
            message = message[:500]
            logger.warning("Git sync failed for '%s': %s", folder, message)
            self.store.update_repo(folder, last_checked=checked_at, last_error=message)
            return {
                "changed": False,
                "commit": repo.get("lastCommit"),
                "previousCommit": repo.get("lastCommit"),
                "branch": branch,
                "error": message,
            }

    async def _folder_lock(self, folder: str) -> asyncio.Lock:
        async with self._folder_locks_guard:
            lock = self._folder_locks.get(folder)
            if lock is None:
                lock = asyncio.Lock()
                self._folder_locks[folder] = lock
            return lock

    async def _publish_result(self, folder: str, result: dict[str, Any]) -> None:
        if result.get("changed"):
            self.manager.rescan()
            for pid in self._repo_projects(folder):
                try:
                    self.manager.invalidate(pid)
                    entry = self.manager.get_entry(pid)
                    await self.hub.publish(
                        "project.changed",
                        {
                            "projectId": pid,
                            "revision": entry.project.revision,
                            "changedFiles": [],
                            "updatedAt": now_iso(),
                            "summary": project_summary(entry.project),
                        },
                    )
                except Exception as exc:
                    logger.exception("Failed publishing sync update for %s: %s", pid, exc)
                    await self.hub.publish("parse.error", {"projectId": pid, "message": str(exc)})
        if result.get("changed") or result.get("error"):
            await self.hub.publish(
                "github.sync",
                {
                    "folder": folder,
                    "changed": bool(result.get("changed")),
                    "commit": result.get("commit"),
                    "error": result.get("error"),
                    "updatedAt": now_iso(),
                },
            )

    async def sync_repo(self, folder: str, *, force: bool = False) -> dict[str, Any]:
        repo = self.store.get_repo(folder)
        if repo is None:
            raise KeyError(folder)
        lock = await self._folder_lock(folder)
        async with lock:
            result = await asyncio.to_thread(self._sync_blocking, repo)
            await self._publish_result(folder, result)
            updated = self.store.get_repo(folder)
            assert updated is not None
            return {
                "ok": not result.get("error"),
                "repo": self.decorate_repo(updated),
                "changed": bool(result.get("changed")),
                "commit": result.get("commit"),
                "previousCommit": result.get("previousCommit"),
                "error": result.get("error"),
            }

    async def sync_all(self, *, include_disabled: bool = False) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for repo in self.store.list_repos():
            if not include_disabled and not repo.get("autoSync"):
                continue
            try:
                results.append(await self.sync_repo(repo["folder"]))
            except Exception as exc:
                logger.exception("GitHub sync failed for %s", repo["folder"])
                results.append({"ok": False, "folder": repo["folder"], "error": str(exc), "changed": False})
        return results

    async def poll_loop(self, stop_event: asyncio.Event) -> None:
        interval = self.settings.github_poll_interval
        if interval <= 0:
            return
        logger.info("GitHub repository sync polling every %ss", interval)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=min(3, interval))
            return
        except asyncio.TimeoutError:
            pass
        while not stop_event.is_set():
            try:
                await self.sync_all(include_disabled=False)
            except Exception:
                logger.exception("GitHub sync poll failed")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
