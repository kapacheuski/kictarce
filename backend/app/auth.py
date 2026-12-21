"""Authentication and user management backed by SQLite."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

logger = logging.getLogger("kicad_viewer.auth")

COOKIE_NAME = "kictarce_session"
ROLES = {"admin", "viewer"}
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SCRYPT_MAXMEM = 64 * 1024 * 1024
# Session last_seen_at is written at most once per interval per session.
LAST_SEEN_INTERVAL_SECONDS = 60


class AuthError(Exception):
    """Base authentication error."""


class AuthValidationError(AuthError):
    """Invalid user input / password."""


class AuthConflictError(AuthError):
    """Username already exists."""


class LastAdminError(AuthError):
    """Operation would leave no active administrator."""


class InvalidCredentialsError(AuthError):
    """Wrong current password or login credentials."""


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def hash_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise AuthValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise AuthValidationError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    if not isinstance(password, str) or not isinstance(encoded, str):
        return False
    try:
        scheme, n_raw, r_raw, p_raw, salt_raw, digest_raw = encoded.split("$")
        if scheme != "scrypt":
            return False
        n = int(n_raw)
        r = int(r_raw)
        p = int(p_raw)
        if n < 2**12 or n > 2**20 or r < 1 or r > 32 or p < 1 or p > 16:
            return False
        salt = _unb64(salt_raw)
        expected = _unb64(digest_raw)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            maxmem=SCRYPT_MAXMEM,
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


_DUMMY_HASH: str | None = None
_DUMMY_LOCK = threading.Lock()


def _dummy_hash() -> str:
    global _DUMMY_HASH
    with _DUMMY_LOCK:
        if _DUMMY_HASH is None:
            _DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
        return _DUMMY_HASH


def normalize_username(username: str) -> str:
    value = (username or "").strip()
    if not USERNAME_RE.match(value):
        raise AuthValidationError("Username must be 1-64 characters: letters, digits, '.', '_' or '-'")
    return value


def validate_role(role: str) -> str:
    if role not in ROLES:
        raise AuthValidationError("Role must be 'admin' or 'viewer'")
    return role


def validate_display_name(display_name: str | None) -> str:
    value = (display_name or "").strip()
    if len(value) > 100:
        raise AuthValidationError("Display name must be at most 100 characters")
    return value


class AuthStore:
    def __init__(self, db_path: Path, *, session_days: int = 30, enabled: bool = True) -> None:
        self.db_path = Path(db_path)
        self.session_days = max(1, int(session_days))
        self.enabled = enabled
        self._lock = threading.RLock()
        # token hash -> monotonic time of the last last_seen_at write.
        self._last_seen_writes: OrderedDict[str, float] = OrderedDict()

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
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
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    display_name TEXT NOT NULL DEFAULT '',
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'viewer' CHECK(role IN ('admin', 'viewer')),
                    disabled INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    last_seen_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
                CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);
                """
            )

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "username": row["username"],
            "displayName": row["display_name"],
            "role": row["role"],
            "disabled": bool(row["disabled"]),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def count_users(self, active_only: bool = False) -> int:
        with self._lock, self._db() as conn:
            if active_only:
                row = conn.execute("SELECT COUNT(*) AS c FROM users WHERE disabled = 0").fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
            return int(row["c"]) if row else 0

    def _get_user_row(self, conn: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    def get_user(self, user_id: int) -> dict[str, Any] | None:
        with self._lock, self._db() as conn:
            row = self._get_user_row(conn, user_id)
            return self._row_to_user(row) if row else None

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
            return self._row_to_user(row) if row else None

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock, self._db() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY username COLLATE NOCASE").fetchall()
            return [self._row_to_user(r) for r in rows]

    def bootstrap_admin(
        self,
        username: str,
        password: str | None = None,
        password_hash: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        username = normalize_username(username)
        display_name = username
        with self._lock, self._db() as conn:
            existing = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            if existing:
                return self._row_to_user(existing), False
            if password_hash:
                encoded = password_hash.strip()
                if not encoded.startswith("scrypt$"):
                    raise AuthValidationError("KICTARCE_ADMIN_PASSWORD_HASH must be a scrypt hash")
                # Validate format by parsing pieces without knowing the plaintext.
                try:
                    parts = encoded.split("$")
                    if len(parts) != 6:
                        raise ValueError("bad parts")
                    int(parts[1]); int(parts[2]); int(parts[3])
                    _unb64(parts[4]); _unb64(parts[5])
                except Exception as exc:
                    raise AuthValidationError("KICTARCE_ADMIN_PASSWORD_HASH is not a valid scrypt hash") from exc
            elif password:
                encoded = hash_password(password)
            else:
                raise AuthValidationError("An admin password or password hash is required")
            now = utc_iso()
            cur = conn.execute(
                "INSERT INTO users (username, display_name, password_hash, role, disabled, created_at, updated_at) "
                "VALUES (?, ?, ?, 'admin', 0, ?, ?)",
                (username, display_name, encoded, now, now),
            )
            row = self._get_user_row(conn, int(cur.lastrowid))
            assert row is not None
            return self._row_to_user(row), True

    def create_first_admin(self, username: str, password: str) -> dict[str, Any]:
        """Create the initial administrator account during first-run setup."""
        username = normalize_username(username)
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            raise AuthValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
        encoded = hash_password(password)
        now = utc_iso()
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
            if row is not None and int(row["c"]) > 0:
                raise AuthConflictError("Initial setup has already been completed")
            cur = conn.execute(
                "INSERT INTO users (username, display_name, password_hash, role, disabled, created_at, updated_at) "
                "VALUES (?, ?, ?, 'admin', 0, ?, ?)",
                (username, username, encoded, now, now),
            )
            created = self._get_user_row(conn, int(cur.lastrowid))
            assert created is not None
            return self._row_to_user(created)

    def create_user(
        self,
        username: str,
        password: str,
        *,
        role: str = "viewer",
        display_name: str = "",
    ) -> dict[str, Any]:
        username = normalize_username(username)
        role = validate_role(role)
        display_name = validate_display_name(display_name) or username
        encoded = hash_password(password)
        now = utc_iso()
        with self._lock, self._db() as conn:
            try:
                cur = conn.execute(
                    "INSERT INTO users (username, display_name, password_hash, role, disabled, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, 0, ?, ?)",
                    (username, display_name, encoded, role, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise AuthConflictError(f"User '{username}' already exists") from exc
            row = self._get_user_row(conn, int(cur.lastrowid))
            assert row is not None
            return self._row_to_user(row)

    def _active_admin_count(self, conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE role = 'admin' AND disabled = 0"
        ).fetchone()
        return int(row["c"]) if row else 0

    def _delete_sessions(
        self,
        conn: sqlite3.Connection,
        user_id: int,
        keep_token: str | None = None,
    ) -> None:
        if keep_token:
            keep_hash = hashlib.sha256(keep_token.encode("utf-8")).hexdigest()
            conn.execute(
                "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                (user_id, keep_hash),
            )
        else:
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    def update_user(
        self,
        user_id: int,
        *,
        display_name: str | None = None,
        role: str | None = None,
        disabled: bool | None = None,
        password: str | None = None,
        keep_token: str | None = None,
    ) -> dict[str, Any]:
        with self._lock, self._db() as conn:
            row = self._get_user_row(conn, user_id)
            if row is None:
                raise AuthValidationError(f"User {user_id} not found")
            new_display = row["display_name"]
            if display_name is not None:
                new_display = validate_display_name(display_name) or row["username"]
            new_role = row["role"]
            if role is not None:
                new_role = validate_role(role)
            old_disabled = bool(row["disabled"])
            new_disabled = old_disabled
            if disabled is not None:
                if not isinstance(disabled, bool):
                    raise AuthValidationError("disabled must be a boolean")
                new_disabled = disabled
            new_hash = row["password_hash"]
            password_changed = False
            if password is not None:
                new_hash = hash_password(password)
                password_changed = True

            was_active_admin = row["role"] == "admin" and not old_disabled
            loses_admin = new_role != "admin" or new_disabled
            if was_active_admin and loses_admin and self._active_admin_count(conn) <= 1:
                raise LastAdminError("At least one active administrator account is required")

            conn.execute(
                "UPDATE users SET display_name = ?, role = ?, disabled = ?, password_hash = ?, updated_at = ? "
                "WHERE id = ?",
                (new_display, new_role, 1 if new_disabled else 0, new_hash, utc_iso(), user_id),
            )
            if new_disabled or password_changed:
                effective_keep = keep_token if (password_changed and not new_disabled) else None
                self._delete_sessions(conn, user_id, effective_keep)
            updated = self._get_user_row(conn, user_id)
            assert updated is not None
            return self._row_to_user(updated)

    def delete_user(self, user_id: int) -> None:
        with self._lock, self._db() as conn:
            row = self._get_user_row(conn, user_id)
            if row is None:
                raise AuthValidationError(f"User {user_id} not found")
            if row["role"] == "admin" and not row["disabled"] and self._active_admin_count(conn) <= 1:
                raise LastAdminError("At least one active administrator account is required")
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def authenticate(self, username: str, password: str) -> dict[str, Any] | None:
        value = (username or "").strip()
        if not value or len(value) > 128 or not isinstance(password, str):
            return None
        if len(password) > MAX_PASSWORD_LENGTH:
            return None
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (value,)).fetchone()
            if row is None or row["disabled"]:
                encoded = None
                user = None
            else:
                encoded = row["password_hash"]
                user = self._row_to_user(row)
        if encoded is None:
            # Spend the same scrypt work for unknown/disabled users so response
            # timing does not reveal which usernames exist.
            verify_password(password, _dummy_hash())
            return None
        if not verify_password(password, encoded):
            return None
        return user

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def create_session(self, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        now = utc_iso()
        expires_at = int(time.time()) + self.session_days * 86400
        with self._lock, self._db() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (int(time.time()),))
            conn.execute(
                "INSERT INTO sessions (token_hash, user_id, created_at, expires_at, last_seen_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (self._token_hash(token), user_id, now, expires_at, now),
            )
        return token

    def get_user_by_session(self, token: str | None) -> dict[str, Any] | None:
        if not token or len(token) > 512:
            return None
        now_epoch = int(time.time())
        token_hash = self._token_hash(token)
        with self._lock, self._db() as conn:
            row = conn.execute(
                "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
                "WHERE s.token_hash = ? AND s.expires_at > ? AND u.disabled = 0",
                (token_hash, now_epoch),
            ).fetchone()
            if row is None:
                return None
            now_mono = time.monotonic()
            last = self._last_seen_writes.get(token_hash)
            if last is None or now_mono - last >= LAST_SEEN_INTERVAL_SECONDS:
                conn.execute(
                    "UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?",
                    (utc_iso(), token_hash),
                )
                self._last_seen_writes[token_hash] = now_mono
                self._last_seen_writes.move_to_end(token_hash)
                while len(self._last_seen_writes) > 10_000:
                    self._last_seen_writes.popitem(last=False)
            return self._row_to_user(row)

    def delete_session(self, token: str | None) -> None:
        if not token:
            return
        with self._lock, self._db() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (self._token_hash(token),))

    def change_password(
        self,
        user_id: int,
        current_password: str,
        new_password: str,
        *,
        keep_token: str | None = None,
    ) -> dict[str, Any]:
        with self._lock, self._db() as conn:
            row = self._get_user_row(conn, user_id)
            if row is None:
                raise AuthValidationError("User not found")
            encoded = row["password_hash"]
        if not verify_password(current_password, encoded):
            raise InvalidCredentialsError("Current password is incorrect")
        new_hash = hash_password(new_password)
        with self._lock, self._db() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (new_hash, utc_iso(), user_id),
            )
            self._delete_sessions(conn, user_id, keep_token)
            updated = self._get_user_row(conn, user_id)
            assert updated is not None
            return self._row_to_user(updated)


class LoginThrottle:
    """In-memory login attempt throttle.

    Attempts are recorded *before* the password is verified (see
    :meth:`try_acquire`), so parallel guesses are counted. Callers use two keys
    per login: ``(ip, username)`` with a small limit and ``ip`` alone with a
    larger limit. There is deliberately no global per-username key, so an
    attacker cannot lock the admin out from a single address.
    """

    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: int = 300,
        lockout_seconds: int = 60,
        *,
        max_keys: int = 10_000,
    ) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.lockout_seconds = lockout_seconds
        self.max_keys = max_keys
        self._events: OrderedDict[str, list[float]] = OrderedDict()
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> list[float]:
        events = [t for t in self._events.get(key, []) if now - t < self.window_seconds]
        if events:
            self._events[key] = events
        else:
            self._events.pop(key, None)
        return events

    def _retry_after_locked(self, key: str, now: float, limit: int) -> int:
        events = self._prune(key, now)
        if len(events) >= limit and now - events[-1] < self.lockout_seconds:
            return max(1, int(self.lockout_seconds - (now - events[-1])) + 1)
        return 0

    def _record_locked(self, key: str, now: float, limit: int) -> None:
        events = self._prune(key, now)
        events.append(now)
        self._events[key] = events[-max(limit, 1) * 2 :]
        self._events.move_to_end(key)
        if len(self._events) > self.max_keys:
            # Drop expired keys first, then the least recently used ones.
            for stale in [k for k, v in self._events.items() if not v or now - v[-1] >= self.window_seconds]:
                self._events.pop(stale, None)
            while len(self._events) > self.max_keys:
                self._events.popitem(last=False)

    def retry_after(self, key: str, limit: int | None = None) -> int:
        with self._lock:
            return self._retry_after_locked(key, time.time(), limit or self.max_attempts)

    def try_acquire(self, limits: dict[str, int]) -> int:
        """Atomically check all keys; when none is locked, record one attempt on each.

        Returns 0 when the attempt may proceed, otherwise the seconds to wait.
        """
        now = time.time()
        with self._lock:
            wait = max((self._retry_after_locked(k, now, n) for k, n in limits.items()), default=0)
            if wait:
                return wait
            for key, limit in limits.items():
                self._record_locked(key, now, limit)
            return 0

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._record_locked(key, time.time(), self.max_attempts)

    def forget_last(self, key: str) -> None:
        """Remove the most recent attempt for key (used after a successful login)."""
        with self._lock:
            events = self._events.get(key)
            if events:
                events.pop()
                if not events:
                    self._events.pop(key, None)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._events)
