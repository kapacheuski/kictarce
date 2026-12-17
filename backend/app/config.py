"""Runtime configuration."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Settings:
    roots: list[Path] = field(default_factory=list)
    host: str = "0.0.0.0"
    port: int = 8000
    watch: bool = True
    frontend_dist: Path = field(default_factory=lambda: Path(__file__).resolve().parents[2] / "frontend" / "dist")
    internal_dir: Path | None = None
    # Authentication settings. auth_enabled defaults to False so tests and
    # local single-user runs keep working unless explicitly configured.
    auth_enabled: bool = False
    auth_db: Path | None = None
    admin_username: str = "admin"
    admin_password: str | None = None
    admin_password_hash: str | None = None
    session_days: int = 30
    cookie_secure: bool | None = None


def resolve_auth_db(settings: Settings) -> Path:
    if settings.auth_db is not None:
        return Path(settings.auth_db).expanduser().resolve()
    if settings.internal_dir is not None:
        return (Path(settings.internal_dir).parent / "auth.db").resolve()
    return (Path.cwd() / "data" / "auth.db").resolve()


def _auth_db_has_users(path: Path) -> bool:
    try:
        if not path.exists():
            return False
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
        try:
            row = conn.execute("SELECT 1 FROM users WHERE disabled = 0 LIMIT 1").fetchone()
            return row is not None
        finally:
            conn.close()
    except Exception:
        return False


def _parse_bool_env(name: str, default: bool | None) -> bool | None:
    raw = os.environ.get(name, "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return default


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

    auth_raw = os.environ.get("KICTARCE_AUTH", "auto").strip().lower()
    if auth_raw in ("0", "false", "no", "off"):
        auth_enabled = False
    elif auth_raw in ("1", "true", "yes", "on"):
        auth_enabled = True
    else:
        resolved_db = auth_db if auth_db is not None else (internal_dir.parent / "auth.db").resolve()
        auth_enabled = bool(admin_password or admin_password_hash) or _auth_db_has_users(resolved_db)

    try:
        session_days = max(1, int(os.environ.get("KICTARCE_SESSION_DAYS", "30")))
    except ValueError:
        session_days = 30
    cookie_secure = _parse_bool_env("KICTARCE_COOKIE_SECURE", None)

    return Settings(
        roots=roots,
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
    )
