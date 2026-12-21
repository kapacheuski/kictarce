"""Runtime configuration."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path


# Loopback and private / container networks (Docker, Traefik, Dokploy).
DEFAULT_TRUSTED_PROXIES = (
    "127.0.0.0/8",
    "::1/128",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "fc00::/7",
)


@dataclass
class Settings:
    roots: list[Path] = field(default_factory=list)
    host: str = "0.0.0.0"
    port: int = 8000
    watch: bool = True
    frontend_dist: Path = field(default_factory=lambda: Path(__file__).resolve().parents[2] / "frontend" / "dist")
    internal_dir: Path | None = None
    # Authentication settings. The dataclass default (False) is only used by
    # programmatic/test construction; load_settings() enables auth unless
    # KICTARCE_AUTH=off is set explicitly.
    auth_enabled: bool = False
    auth_db: Path | None = None
    admin_username: str = "admin"
    admin_password: str | None = None
    admin_password_hash: str | None = None
    session_days: int = 30
    cookie_secure: bool | None = None
    # GitHub integration / repository sync.
    sync_db: Path | None = None
    github_token: str | None = None
    github_app_id: str | None = None
    github_app_installation_id: str | None = None
    github_app_private_key: str | None = None
    github_poll_interval: int = 0
    # Peers whose X-Forwarded-For header is trusted (reverse proxies).
    trusted_proxies: list[str] = field(default_factory=lambda: list(DEFAULT_TRUSTED_PROXIES))


def resolve_auth_db(settings: Settings) -> Path:
    if settings.auth_db is not None:
        return Path(settings.auth_db).expanduser().resolve()
    if settings.internal_dir is not None:
        return (Path(settings.internal_dir).parent / "auth.db").resolve()
    return (Path.cwd() / "data" / "auth.db").resolve()


def resolve_sync_db(settings: Settings) -> Path:
    if settings.sync_db is not None:
        return Path(settings.sync_db).expanduser().resolve()
    if settings.internal_dir is not None:
        return (Path(settings.internal_dir).parent / "sync.db").resolve()
    return (Path.cwd() / "data" / "sync.db").resolve()


def _auth_db_has_users(path: Path) -> bool:
    """Whether the auth DB has active users. Fails closed: errors count as "yes"."""
    try:
        if not path.exists():
            return False
    except OSError:
        return True
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
        try:
            row = conn.execute("SELECT 1 FROM users WHERE disabled = 0 LIMIT 1").fetchone()
            return row is not None
        finally:
            conn.close()
    except Exception:
        # Unreadable / locked / corrupt database: never silently fall back to
        # an unauthenticated server.
        return True


def _parse_bool_env(name: str, default: bool | None) -> bool | None:
    raw = os.environ.get(name, "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return default


def _normalize_private_key(raw: str) -> str:
    value = raw.strip()
    # Tolerate values pasted with surrounding quotes in env editors.
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1].strip()
    # Convert literal "\n" escapes (common in single-line env vars) and CRLF.
    value = value.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\r\n", "\n").strip()
    return value + "\n" if value and not value.endswith("\n") else value


def load_settings() -> Settings:
    raw = os.environ.get("VIEWER_ROOTS", "").strip()
    if raw:
        parts = [p.strip() for p in raw.replace(",", os.pathsep).split(os.pathsep) if p.strip()]
        roots = [Path(p).expanduser().resolve() for p in parts]
    else:
        roots = [Path.cwd().resolve()]
    internal_raw = (
        os.environ.get("KICTARCE_INTERNAL_DIR")
        or os.environ.get("VIEWER_INTERNAL_DIR")
        or str(Path.cwd() / "data" / "projects")
    )
    internal_dir = Path(internal_raw).expanduser().resolve()
    if internal_dir not in roots:
        roots.append(internal_dir)

    auth_db_raw = os.environ.get("KICTARCE_AUTH_DB", "").strip()
    auth_db = Path(auth_db_raw).expanduser().resolve() if auth_db_raw else None
    admin_username = os.environ.get("KICTARCE_ADMIN_USERNAME", "admin").strip() or "admin"
    admin_password = os.environ.get("KICTARCE_ADMIN_PASSWORD") or None
    admin_password_hash = os.environ.get("KICTARCE_ADMIN_PASSWORD_HASH") or None

    # KICTARCE_AUTH=on/off forces the mode. Unset/"auto" (local runs) turns
    # authentication on when admin credentials are configured or the user DB
    # has users (an unreadable DB counts as "has users": fail closed), and
    # otherwise starts in open mode, where admin and mutating requests are
    # still accepted only from localhost. The Docker compose files set
    # KICTARCE_AUTH=on explicitly.
    auth_raw = os.environ.get("KICTARCE_AUTH", "auto").strip().lower()
    if auth_raw in ("0", "false", "no", "off"):
        auth_enabled = False
    elif auth_raw in ("", "auto"):
        resolved_db = auth_db if auth_db is not None else (internal_dir.parent / "auth.db").resolve()
        auth_enabled = bool(admin_password or admin_password_hash) or _auth_db_has_users(resolved_db)
    else:
        auth_enabled = True

    try:
        session_days = max(1, int(os.environ.get("KICTARCE_SESSION_DAYS", "30")))
    except ValueError:
        session_days = 30
    cookie_secure = _parse_bool_env("KICTARCE_COOKIE_SECURE", None)

    sync_db_raw = os.environ.get("KICTARCE_SYNC_DB", "").strip()
    sync_db = Path(sync_db_raw).expanduser().resolve() if sync_db_raw else None
    github_token = (
        os.environ.get("KICTARCE_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    ).strip() or None
    github_app_id = os.environ.get("KICTARCE_GITHUB_APP_ID", "").strip() or None
    github_app_installation_id = (
        os.environ.get("KICTARCE_GITHUB_APP_INSTALLATION_ID", "").strip() or None
    )
    github_app_private_key: str | None = None
    key_path = os.environ.get("KICTARCE_GITHUB_APP_PRIVATE_KEY_PATH", "").strip()
    key_inline = os.environ.get("KICTARCE_GITHUB_APP_PRIVATE_KEY", "").strip()
    if key_path:
        try:
            github_app_private_key = _normalize_private_key(
                Path(key_path).expanduser().read_text(encoding="utf-8")
            )
        except OSError:
            github_app_private_key = None
    elif key_inline:
        github_app_private_key = _normalize_private_key(key_inline)
    try:
        github_poll_interval = max(0, int(os.environ.get("KICTARCE_GITHUB_POLL_INTERVAL", "60")))
    except ValueError:
        github_poll_interval = 60

    proxies_raw = os.environ.get("KICTARCE_TRUSTED_PROXIES")
    if proxies_raw is None:
        trusted_proxies = list(DEFAULT_TRUSTED_PROXIES)
    else:
        trusted_proxies = [p.strip() for p in proxies_raw.replace(";", ",").split(",") if p.strip()]

    return Settings(
        roots=roots,
        trusted_proxies=trusted_proxies,
        host=os.environ.get("VIEWER_HOST", "0.0.0.0"),
        port=int(os.environ.get("VIEWER_PORT", "8000")),
        watch=os.environ.get("VIEWER_WATCH", "1") not in ("0", "false", "no"),
        internal_dir=internal_dir,
        auth_enabled=auth_enabled,
        auth_db=auth_db,
        admin_username=admin_username,
        admin_password=admin_password,
        admin_password_hash=admin_password_hash,
        session_days=session_days,
        cookie_secure=cookie_secure,
        sync_db=sync_db,
        github_token=github_token,
        github_app_id=github_app_id,
        github_app_installation_id=github_app_installation_id,
        github_app_private_key=github_app_private_key,
        github_poll_interval=github_poll_interval,
    )
