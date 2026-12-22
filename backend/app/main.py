"""FastAPI application for the KiCad viewer."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .auth import (
    COOKIE_NAME,
    AuthConflictError,
    AuthError,
    AuthStore,
    AuthValidationError,
    InvalidCredentialsError,
    LastAdminError,
    LoginThrottle,
)
from .config import Settings, load_settings, resolve_auth_db, resolve_sync_db
from .events import EventHub, watch_projects
from .github_sync import GitHubApiError, GitHubSyncService, SyncStore
from .projects_io import (
    MAX_UPLOAD_BYTES,
    ImportConflictError,
    ImportValidationError,
    import_git_project,
    import_uploaded_zip,
)
from .service import EncodedPayload, ProjectManager
from kicad import catalog as lib_catalog
from kicad.library import (
    get_footprint_preview,
    get_symbol_preview,
    library_index,
    list_footprints,
    list_symbols,
)

logger = logging.getLogger("kicad_viewer")
_LOG_LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


def _configured_log_level() -> int:
    return _LOG_LEVELS.get(os.environ.get("KICTARCE_LOG_LEVEL", "INFO").strip().upper(), logging.INFO)


logging.basicConfig(
    level=_configured_log_level(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

VERSION = "0.1.0"

PUBLIC_API_PATHS = {
    "/api/health",
    "/api/auth/login",
    "/api/auth/me",
    "/api/auth/logout",
    "/api/auth/setup",
}
PROTECTED_DOC_PATHS = {"/docs", "/redoc", "/openapi.json"}
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
# Mutating paths that stay usable when authentication is disabled and the
# request is not local (they do not change server state meaningfully).
OPEN_MUTATING_PATHS = {"/api/auth/login", "/api/auth/logout"}
FORWARDING_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip")
LOGIN_LIMIT_PER_IP_USER = 5
LOGIN_LIMIT_PER_IP = 20

# Sub-resources of /api/projects/{project_id}/... (project ids may contain "/").
PROJECT_SUBRESOURCES = ("files", "link-map", "bom", "stackup", "nets", "scenes", "models3d")


def _parse_networks(values: list[str]) -> list[ipaddress._BaseNetwork]:
    nets: list[ipaddress._BaseNetwork] = []
    for value in values:
        try:
            nets.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid KICTARCE_TRUSTED_PROXIES entry: %s", value)
    return nets


def _parse_ip(value: str | None) -> ipaddress._BaseAddress | None:
    if not value:
        return None
    value = value.strip().strip('"')
    if value.startswith("[") and "]" in value:
        value = value[1 : value.index("]")]
    elif value.count(":") == 1 and "." in value:
        value = value.split(":", 1)[0]  # IPv4 with port
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def _in_networks(ip: ipaddress._BaseAddress | None, nets: list[ipaddress._BaseNetwork]) -> bool:
    if ip is None:
        return False
    if getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped  # type: ignore[assignment]
    return any(ip.version == n.version and ip in n for n in nets)


def client_ip(request: Request, trusted: list[ipaddress._BaseNetwork]) -> str:
    """Client address for throttling.

    X-Forwarded-For is only honoured when the immediate peer is a trusted
    proxy; the right-most address that is not itself a trusted proxy wins.
    """
    peer_raw = request.client.host if request.client else ""
    peer = _parse_ip(peer_raw)
    if peer is None or not _in_networks(peer, trusted):
        return str(peer) if peer is not None else (peer_raw or "unknown")
    forwarded = request.headers.get("x-forwarded-for", "")
    hops = [h.strip() for h in forwarded.split(",") if h.strip()]
    for hop in reversed(hops):
        ip = _parse_ip(hop)
        if ip is None:
            break
        if not _in_networks(ip, trusted):
            return str(ip)
    if hops:
        first = _parse_ip(hops[0])
        if first is not None:
            return str(first)
    return str(peer)


def is_local_request(request: Request) -> bool:
    """True only for direct (non-proxied) requests from a loopback address."""
    peer = _parse_ip(request.client.host if request.client else None)
    if peer is None:
        return False
    if getattr(peer, "ipv4_mapped", None) is not None:
        peer = peer.ipv4_mapped  # type: ignore[assignment]
    if not peer.is_loopback:
        return False
    return not any(request.headers.get(h) for h in FORWARDING_HEADERS)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        roots = list(settings.roots)
        if settings.internal_dir is not None:
            try:
                settings.internal_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                logger.warning("Could not create internal projects directory %s: %s", settings.internal_dir, exc)
            if settings.internal_dir not in roots:
                roots.append(settings.internal_dir)
        manager = ProjectManager(roots)
        hub = EventHub()
        app.state.manager = manager
        app.state.hub = hub
        app.state.settings = settings
        app.state.login_throttle = LoginThrottle(max_attempts=LOGIN_LIMIT_PER_IP_USER)
        app.state.trusted_proxies = _parse_networks(list(settings.trusted_proxies))
        logger.info(
            "KicTarce starting: roots=%s internal=%s auth=%s watch=%s frontend=%s (exists=%s) proxies=%s",
            [str(r) for r in roots],
            settings.internal_dir,
            "enabled" if settings.auth_enabled else "disabled",
            settings.watch,
            settings.frontend_dist,
            settings.frontend_dist.exists(),
            [str(n) for n in app.state.trusted_proxies],
        )

        store: AuthStore | None = None
        needs_auth_store = (
            settings.auth_enabled
            or bool(settings.admin_password)
            or bool(settings.admin_password_hash)
            or settings.auth_db is not None
        )
        if needs_auth_store:
            store = AuthStore(
                resolve_auth_db(settings),
                session_days=settings.session_days,
                enabled=settings.auth_enabled,
            )
            store.init()
            if settings.admin_password or settings.admin_password_hash:
                try:
                    user, created = store.bootstrap_admin(
                        settings.admin_username,
                        settings.admin_password,
                        settings.admin_password_hash,
                    )
                except AuthError as exc:
                    raise RuntimeError(f"Invalid admin credentials configuration: {exc}") from exc
                if created:
                    logger.info("Bootstrapped administrator user '%s'", user["username"])
                else:
                    logger.info("Administrator user '%s' already exists; leaving it unchanged", user["username"])
            if settings.auth_enabled:
                if store.count_users(active_only=True) == 0:
                    if store.count_users() == 0:
                        logger.warning(
                            "Authentication is enabled but no users exist yet; open the web UI to create the first "
                            "administrator account, or restart with KICTARCE_ADMIN_PASSWORD configured."
                        )
                    else:
                        logger.warning(
                            "Authentication is enabled but no active users exist; restore an account with "
                            "`python -m app.auth_cli`."
                        )
                else:
                    logger.info("Authentication enabled (SQLite store: %s)", store.db_path)
        if not settings.auth_enabled:
            logger.warning(
                "Authentication is DISABLED (KICTARCE_AUTH=off, or auto with no users): projects are readable by anyone who can "
                "reach this server; admin and mutating requests are accepted only from localhost."
            )
        app.state.auth = store

        sync_service: GitHubSyncService | None = None
        sync_store: SyncStore | None = None
        if settings.internal_dir is not None or settings.sync_db is not None:
            sync_store = SyncStore(resolve_sync_db(settings))
            sync_store.init()
            if settings.internal_dir is not None:
                sync_service = GitHubSyncService(settings, sync_store, settings.internal_dir, manager, hub)
                sync_service.discover_existing()
                logger.info("GitHub sync store: %s", sync_store.db_path)
        app.state.github = sync_service
        app.state.sync_store = sync_store

        stop_event = asyncio.Event()
        watcher_task: asyncio.Task | None = None
        poll_task: asyncio.Task | None = None
        if settings.watch:
            watcher_task = asyncio.create_task(watch_projects(manager, hub, stop_event))
        if sync_service is not None and settings.github_poll_interval > 0:
            poll_task = asyncio.create_task(sync_service.poll_loop(stop_event))
        try:
            yield
        finally:
            stop_event.set()
            for task in (watcher_task, poll_task):
                if task is not None:
                    task.cancel()
                    try:
                        await task
                    except (asyncio.CancelledError, Exception):
                        pass

    app = FastAPI(title="KicTarce", version=VERSION, lifespan=lifespan)
    # Big project payloads are pre-compressed and cached (Content-Encoding set),
    # which GZipMiddleware passes through untouched.
    app.add_middleware(GZipMiddleware, minimum_size=800, compresslevel=6)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    def manager(request: Request) -> ProjectManager:
        return request.app.state.manager

    def auth_store(request: Request) -> AuthStore | None:
        return getattr(request.app.state, "auth", None)

    def github_service(request: Request) -> GitHubSyncService | None:
        return getattr(request.app.state, "github", None)

    def error_response(status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)

    def _cookie_secure(request: Request) -> bool:
        if settings.cookie_secure is not None:
            return settings.cookie_secure
        proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        return request.url.scheme == "https" or proto == "https"

    def _set_session_cookie(response: Response, token: str, request: Request) -> None:
        store = auth_store(request)
        days = store.session_days if store is not None else settings.session_days
        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=days * 86400,
            httponly=True,
            secure=_cookie_secure(request),
            samesite="lax",
            path="/",
        )

    def _clear_session_cookie(response: Response, request: Request) -> None:
        response.delete_cookie(
            COOKIE_NAME,
            path="/",
            httponly=True,
            secure=_cookie_secure(request),
            samesite="lax",
        )

    def _current_user(request: Request) -> dict[str, Any] | None:
        return getattr(request.state, "user", None)

    def _auth_disabled_remote() -> JSONResponse:
        return error_response(
            403,
            "auth_disabled_remote",
            "Authentication is disabled on this server; administrative and mutating requests are "
            "only accepted from localhost. Enable authentication (KICTARCE_AUTH=on with "
            "KICTARCE_ADMIN_PASSWORD) to administer it remotely.",
        )

    def _require_admin(request: Request, *, allow_when_disabled: bool = False) -> JSONResponse | None:
        """Admin guard.

        With authentication enabled an admin session is required. With
        authentication disabled (explicit KICTARCE_AUTH=off) the request is
        allowed only when ``allow_when_disabled`` and it comes directly from a
        loopback address (not through a proxy).
        """
        store = auth_store(request)
        if store is None or not store.enabled:
            if allow_when_disabled:
                return None if is_local_request(request) else _auth_disabled_remote()
            return error_response(400, "auth_disabled", "Authentication is not enabled")
        user = _current_user(request)
        if user is None:
            return error_response(401, "unauthorized", "Authentication required")
        if user.get("role") != "admin":
            return error_response(403, "forbidden", "Administrator access required")
        return None

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        store = auth_store(request)
        path = request.url.path
        if request.method not in SAFE_METHODS:
            # CSRF protection applies with and without authentication.
            origin = request.headers.get("origin")
            if origin:
                host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "")
                host = host.split(",")[0].strip().lower()
                try:
                    origin_host = urlparse(origin).netloc.lower()
                except Exception:
                    origin_host = ""
                if not origin_host or origin_host != host:
                    return error_response(403, "bad_origin", "Cross-origin request rejected")

        if store is None or not store.enabled:
            if (
                request.method not in SAFE_METHODS
                and path.startswith("/api/")
                and path not in OPEN_MUTATING_PATHS
                and not is_local_request(request)
            ):
                return _auth_disabled_remote()
            return await call_next(request)

        token = request.cookies.get(COOKIE_NAME)
        user = await asyncio.to_thread(store.get_user_by_session, token) if token else None
        if user is not None:
            request.state.user = user
            request.state.session_token = token

        needs_auth = (
            path.startswith("/api/") and path not in PUBLIC_API_PATHS
        ) or path in PROTECTED_DOC_PATHS or path.startswith("/docs/")
        if needs_auth and user is None:
            if path.startswith("/api/"):
                return error_response(401, "unauthorized", "Authentication required")
            return Response("Authentication required", status_code=401, media_type="text/plain")
        return await call_next(request)

    @app.middleware("http")
    async def request_logging_middleware(request: Request, call_next):
        """Log every HTTP request with client, proxy and auth context.

        Runs outermost so requests rejected by auth/CSRF middleware are logged too.
        """
        start = time.perf_counter()
        peer = request.client.host if request.client else "-"
        forwarded = request.headers.get("x-forwarded-for", "-")
        real_ip = request.headers.get("x-real-ip", "-")
        host = request.headers.get("host", "-")
        origin = request.headers.get("origin", "-")
        ua = (request.headers.get("user-agent", "") or "")[:120].replace('"', "'")
        method = request.method
        url = request.url.path
        if request.url.query:
            url += "?" + request.url.query[:300]
        try:
            trusted = getattr(request.app.state, "trusted_proxies", [])
            resolved_ip = client_ip(request, trusted) if trusted else peer
        except Exception:
            resolved_ip = peer
        path = request.url.path
        record = path != "/api/health" or _configured_log_level() <= logging.DEBUG
        try:
            response = await call_next(request)
        except Exception:
            elapsed = (time.perf_counter() - start) * 1000
            logger.exception(
                'HTTP %s %s -> EXCEPTION %.1fms client=%s resolved=%s host=%s forwarded=%s x-real-ip=%s origin=%s ua="%s"',
                method,
                url,
                elapsed,
                peer,
                resolved_ip,
                host,
                forwarded,
                real_ip,
                origin,
                ua,
            )
            raise
        elapsed = (time.perf_counter() - start) * 1000
        if record:
            store = getattr(request.app.state, "auth", None)
            user = getattr(request.state, "user", None)
            username = user.get("username") if isinstance(user, dict) else "-"
            role = user.get("role") if isinstance(user, dict) else "-"
            auth_state = "enabled" if (store is not None and getattr(store, "enabled", False)) else "disabled"
            length = response.headers.get("content-length", "-")
            logger.info(
                'HTTP %s %s -> %d %.1fms bytes=%s client=%s resolved=%s host=%s forwarded=%s x-real-ip=%s origin=%s auth=%s user=%s role=%s ua="%s"',
                method,
                url,
                response.status_code,
                elapsed,
                length,
                peer,
                resolved_ip,
                host,
                forwarded,
                real_ip,
                origin,
                auth_state,
                username,
                role,
                ua,
            )
        return response

    @app.get("/api/health")
    async def health(request: Request) -> dict[str, Any]:
        # Must stay cheap and never block: no filesystem access, no parsing.
        mgr = manager(request)
        store = auth_store(request)
        if store is not None and store.enabled and _current_user(request) is None:
            return {"status": "ok", "version": VERSION, "authEnabled": True}
        return {
            "status": "ok",
            "version": VERSION,
            "projects": mgr.indexed_project_count(),
            "roots": [str(r) for r in mgr.roots],
            "authEnabled": bool(store is not None and store.enabled),
        }

    # --- authentication / user management ------------------------------
    @app.get("/api/auth/me")
    async def auth_me(request: Request) -> dict[str, Any]:
        store = auth_store(request)
        if store is None or not store.enabled:
            return {"authEnabled": False, "authenticated": False, "user": None, "needsSetup": False}
        user = _current_user(request)
        needs_setup = await asyncio.to_thread(store.count_users) == 0
        return {
            "authEnabled": True,
            "authenticated": user is not None,
            "user": user,
            "needsSetup": needs_setup,
        }

    @app.post("/api/auth/setup")
    async def auth_setup(request: Request):
        store = auth_store(request)
        if store is None or not store.enabled:
            return error_response(400, "auth_disabled", "Authentication is not enabled on this server")
        if await asyncio.to_thread(store.count_users) != 0:
            return error_response(409, "setup_complete", "Initial setup has already been completed")
        try:
            payload = await request.json()
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return error_response(400, "bad_request", "Expected a JSON object with username and password")
        username = str(payload.get("username") or "").strip()
        password = str(payload.get("password") or "")
        if not username or not password:
            return error_response(422, "validation_error", "Username and password are required")
        try:
            user = await asyncio.to_thread(store.create_first_admin, username, password)
        except AuthValidationError as exc:
            return error_response(422, "validation_error", str(exc))
        except AuthConflictError as exc:
            return error_response(409, "setup_complete", str(exc))
        token = await asyncio.to_thread(store.create_session, user["id"])
        response = JSONResponse({"ok": True, "user": user})
        _set_session_cookie(response, token, request)
        return response

    @app.post("/api/auth/login")
    async def auth_login(request: Request):
        store = auth_store(request)
        if store is None or not store.enabled:
            return error_response(400, "auth_disabled", "Authentication is not enabled on this server")
        try:
            payload = await request.json()
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return error_response(400, "bad_request", "Expected a JSON object with username and password")
        username = str(payload.get("username") or "").strip()
        password = str(payload.get("password") or "")
        if not username or not password:
            return error_response(401, "invalid_credentials", "Invalid username or password")
        ip = client_ip(request, request.app.state.trusted_proxies)
        throttle: LoginThrottle = request.app.state.login_throttle
        pair_key = f"ip-user:{ip}:{username.lower()[:128]}"
        ip_key = f"ip:{ip}"
        # The attempt is recorded before the password is checked, so parallel
        # guesses count against the limits too.
        retry_after = throttle.try_acquire({pair_key: LOGIN_LIMIT_PER_IP_USER, ip_key: LOGIN_LIMIT_PER_IP})
        if retry_after:
            return JSONResponse(
                {
                    "error": {
                        "code": "too_many_attempts",
                        "message": f"Too many failed login attempts. Try again in {retry_after} seconds.",
                    }
                },
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
        user = await asyncio.to_thread(store.authenticate, username, password)
        if user is None:
            return error_response(401, "invalid_credentials", "Invalid username or password")
        throttle.reset(pair_key)
        throttle.forget_last(ip_key)
        token = await asyncio.to_thread(store.create_session, user["id"])
        response = JSONResponse({"ok": True, "user": user})
        _set_session_cookie(response, token, request)
        return response

    @app.post("/api/auth/logout")
    async def auth_logout(request: Request):
        store = auth_store(request)
        token = request.cookies.get(COOKIE_NAME)
        if store is not None and token:
            await asyncio.to_thread(store.delete_session, token)
        response = JSONResponse({"ok": True})
        _clear_session_cookie(response, request)
        return response

    @app.post("/api/auth/password")
    async def auth_change_password(request: Request):
        store = auth_store(request)
        if store is None or not store.enabled:
            return error_response(400, "auth_disabled", "Authentication is not enabled")
        user = _current_user(request)
        if user is None:
            return error_response(401, "unauthorized", "Authentication required")
        try:
            payload = await request.json()
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return error_response(400, "bad_request", "Expected currentPassword and newPassword")
        current_password = str(payload.get("currentPassword") or "")
        new_password = str(payload.get("newPassword") or "")
        try:
            updated = await asyncio.to_thread(
                store.change_password,
                user["id"],
                current_password,
                new_password,
                keep_token=getattr(request.state, "session_token", None),
            )
        except InvalidCredentialsError as exc:
            return error_response(401, "invalid_password", str(exc))
        except AuthValidationError as exc:
            return error_response(422, "validation_error", str(exc))
        except AuthError as exc:
            return error_response(400, "auth_error", str(exc))
        return {"ok": True, "user": updated}

    @app.get("/api/auth/users")
    async def auth_list_users(request: Request):
        guard = _require_admin(request)
        if guard is not None:
            return guard
        store = auth_store(request)
        assert store is not None
        return {"users": await asyncio.to_thread(store.list_users)}

    @app.post("/api/auth/users")
    async def auth_create_user(request: Request):
        guard = _require_admin(request)
        if guard is not None:
            return guard
        store = auth_store(request)
        assert store is not None
        try:
            payload = await request.json()
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return error_response(400, "bad_request", "Expected a JSON object with username and password")
        try:
            user = await asyncio.to_thread(
                store.create_user,
                str(payload.get("username") or ""),
                str(payload.get("password") or ""),
                role=str(payload.get("role") or "viewer"),
                display_name=str(payload.get("displayName") or ""),
            )
        except AuthConflictError as exc:
            return error_response(409, "user_exists", str(exc))
        except AuthValidationError as exc:
            return error_response(422, "validation_error", str(exc))
        return {"ok": True, "user": user}

    @app.patch("/api/auth/users/{user_id}")
    async def auth_update_user(user_id: int, request: Request):
        guard = _require_admin(request)
        if guard is not None:
            return guard
        store = auth_store(request)
        assert store is not None
        try:
            payload = await request.json()
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return error_response(400, "bad_request", "Expected a JSON object")
        actor = _current_user(request)
        assert actor is not None
        kwargs: dict[str, Any] = {}
        if "displayName" in payload:
            if not isinstance(payload["displayName"], str):
                return error_response(422, "validation_error", "displayName must be a string")
            kwargs["display_name"] = payload["displayName"]
        if "role" in payload:
            if user_id == actor["id"]:
                return error_response(422, "self_change", "You cannot change your own role")
            if not isinstance(payload["role"], str):
                return error_response(422, "validation_error", "role must be a string")
            kwargs["role"] = payload["role"]
        if "disabled" in payload:
            if user_id == actor["id"]:
                return error_response(422, "self_change", "You cannot disable your own account")
            if not isinstance(payload["disabled"], bool):
                return error_response(422, "validation_error", "disabled must be a boolean")
            kwargs["disabled"] = payload["disabled"]
        if "password" in payload and payload["password"] not in (None, ""):
            if not isinstance(payload["password"], str):
                return error_response(422, "validation_error", "password must be a string")
            kwargs["password"] = payload["password"]
        if not kwargs:
            return error_response(400, "bad_request", "No supported fields to update")
        try:
            updated = await asyncio.to_thread(
                lambda: store.update_user(
                user_id,
                keep_token=getattr(request.state, "session_token", None) if user_id == actor["id"] else None,
                **kwargs,
                )
            )
        except LastAdminError as exc:
            return error_response(409, "last_admin", str(exc))
        except AuthValidationError as exc:
            return error_response(422, "validation_error", str(exc))
        except AuthError as exc:
            return error_response(400, "auth_error", str(exc))
        return {"ok": True, "user": updated}

    @app.delete("/api/auth/users/{user_id}")
    async def auth_delete_user(user_id: int, request: Request):
        guard = _require_admin(request)
        if guard is not None:
            return guard
        store = auth_store(request)
        assert store is not None
        actor = _current_user(request)
        assert actor is not None
        if user_id == actor["id"]:
            return error_response(422, "self_change", "You cannot delete your own account")
        try:
            await asyncio.to_thread(store.delete_user, user_id)
        except LastAdminError as exc:
            return error_response(409, "last_admin", str(exc))
        except AuthValidationError as exc:
            return error_response(404, "not_found", str(exc))
        except AuthError as exc:
            return error_response(400, "auth_error", str(exc))
        return {"ok": True}

    @app.get("/api/projects")
    def projects(request: Request) -> dict[str, Any]:
        mgr = manager(request)
        try:
            items = mgr.list_projects()
        except Exception as exc:
            logger.exception("Failed listing projects")
            return error_response(500, "scan_failed", str(exc))
        return {"projects": items}

    def _internal_projects_dir(request: Request) -> Path | None:
        settings = request.app.state.settings
        return getattr(settings, "internal_dir", None)

    @app.get("/api/projects/import/info")
    async def import_info(request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        internal = _internal_projects_dir(request)
        service = github_service(request)
        auth_info = (
            await asyncio.to_thread(service.auth_info)
            if service is not None
            else {"configured": False, "mode": "none"}
        )
        return {
            "internalDir": str(internal) if internal is not None else None,
            "gitAvailable": shutil.which("git") is not None,
            "maxUploadBytes": MAX_UPLOAD_BYTES,
            "githubConfigured": bool(auth_info.get("configured")),
            "githubMode": auth_info.get("mode", "none"),
        }

    # --- GitHub connection and repository sync --------------------------
    def _empty_github_status() -> dict[str, Any]:
        return {
            "auth": {
                "configured": False,
                "mode": "none",
                "appConfigured": False,
                "hasStoredToken": False,
                "envTokenConfigured": False,
                "appInstallationId": None,
                "appId": None,
                "lastAppError": None,
                "appIdConfigured": False,
                "appPrivateKeyConfigured": False,
                "partialAppConfig": False,
                "configHint": None,
                "storedAppConfigured": False,
                "appIdSource": None,
                "appKeySource": None,
            },
            "pollInterval": 0,
            "gitAvailable": shutil.which("git") is not None,
            "repos": [],
        }

    @app.get("/api/github/status")
    async def github_status(request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        service = github_service(request)
        if service is None:
            return _empty_github_status()
        return await asyncio.to_thread(service.status)

    @app.post("/api/github/token")
    async def github_set_token(request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        service = github_service(request)
        if service is None:
            return error_response(400, "github_unavailable", "Internal projects folder is not configured")
        try:
            payload = await request.json()
        except Exception:
            payload = None
        if not isinstance(payload, dict) or not isinstance(payload.get("token"), str):
            return error_response(400, "bad_request", "Expected a JSON object with a token string")
        try:
            service.set_stored_token(payload["token"])
        except ValueError as exc:
            return error_response(422, "validation_error", str(exc))
        return {"ok": True, "status": await asyncio.to_thread(service.status)}

    @app.delete("/api/github/token")
    async def github_clear_token(request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        service = github_service(request)
        if service is None:
            return error_response(400, "github_unavailable", "Internal projects folder is not configured")
        service.set_stored_token(None)
        return {"ok": True, "status": await asyncio.to_thread(service.status)}

    @app.post("/api/github/app")
    async def github_set_app(request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        service = github_service(request)
        if service is None:
            return error_response(400, "github_unavailable", "Internal projects folder is not configured")
        try:
            payload = await request.json()
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return error_response(400, "bad_request", "Expected a JSON object with appId and privateKey")
        app_id = payload.get("appId")
        installation_id = payload.get("installationId")
        private_key = payload.get("privateKey")
        if not isinstance(app_id, (str, int)):
            return error_response(400, "bad_request", "appId is required")
        if private_key is not None and not isinstance(private_key, str):
            return error_response(400, "bad_request", "privateKey must be a string")
        if installation_id is not None and not isinstance(installation_id, (str, int)):
            return error_response(400, "bad_request", "installationId must be a string or number")
        try:
            await asyncio.to_thread(
                service.set_stored_app,
                str(app_id),
                str(installation_id) if installation_id is not None else "",
                private_key,
            )
        except ValueError as exc:
            return error_response(422, "validation_error", str(exc))
        return {"ok": True, "status": await asyncio.to_thread(service.status)}

    @app.delete("/api/github/app")
    async def github_clear_app(request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        service = github_service(request)
        if service is None:
            return error_response(400, "github_unavailable", "Internal projects folder is not configured")
        service.clear_stored_app()
        return {"ok": True, "status": await asyncio.to_thread(service.status)}

    @app.post("/api/github/test")
    async def github_test(request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        service = github_service(request)
        if service is None:
            return error_response(400, "github_unavailable", "Internal projects folder is not configured")
        return await asyncio.to_thread(service.test_connection)

    @app.get("/api/github/available-repos")
    async def github_available_repos(request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        service = github_service(request)
        if service is None:
            return error_response(400, "github_unavailable", "Internal projects folder is not configured")
        try:
            repos = await asyncio.to_thread(service.list_available_repos)
        except ValueError as exc:
            return error_response(400, "github_not_configured", str(exc))
        except RuntimeError as exc:
            return error_response(400, "github_not_configured", str(exc))
        except GitHubApiError as exc:
            return error_response(502, "github_api_error", exc.message)
        return {"repos": repos, "total": len(repos)}

    @app.post("/api/github/sync")
    async def github_sync_all(request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        service = github_service(request)
        if service is None:
            return error_response(400, "github_unavailable", "Internal projects folder is not configured")
        results = await service.sync_all(include_disabled=True)
        status = await asyncio.to_thread(service.status)
        return {"ok": all(r.get("ok") for r in results), "results": results, "status": status}

    @app.post("/api/github/repos/{folder:path}/sync")
    async def github_sync_repo(folder: str, request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        service = github_service(request)
        if service is None:
            return error_response(400, "github_unavailable", "Internal projects folder is not configured")
        try:
            result = await service.sync_repo(folder)
        except KeyError:
            return error_response(404, "repo_not_found", f"Repository is not tracked: {folder}")
        return {**result, "status": await asyncio.to_thread(service.status)}

    @app.patch("/api/github/repos/{folder:path}")
    async def github_update_repo(folder: str, request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        service = github_service(request)
        if service is None:
            return error_response(400, "github_unavailable", "Internal projects folder is not configured")
        try:
            payload = await request.json()
        except Exception:
            payload = None
        if not isinstance(payload, dict) or not isinstance(payload.get("autoSync"), bool):
            return error_response(400, "bad_request", "Expected a JSON object with autoSync boolean")
        repo = await asyncio.to_thread(service.store.update_repo, folder, auto_sync=payload["autoSync"])
        if repo is None:
            return error_response(404, "repo_not_found", f"Repository is not tracked: {folder}")
        return {"ok": True, "repo": await asyncio.to_thread(service.decorate_repo, repo)}

    @app.post("/api/projects/import/git")
    async def project_import_git(request: Request):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        internal = _internal_projects_dir(request)
        if internal is None:
            return error_response(400, "internal_dir_missing", "Internal projects directory is not configured")
        try:
            payload = await request.json()
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return error_response(400, "bad_request", "Expected a JSON object with repository url")
        url_value = str(payload.get("url") or "")
        branch_value = payload.get("branch") if isinstance(payload.get("branch"), str) else None
        folder_value = payload.get("folder") if isinstance(payload.get("folder"), str) else None
        service = github_service(request)
        extra_env: dict[str, str] | None = None
        if service is not None:
            try:
                extra_env = await asyncio.to_thread(service.git_env_for_url, url_value)
            except Exception as exc:
                logger.warning("Could not prepare GitHub credentials for clone: %s", exc)
        try:
            result = await asyncio.to_thread(
                import_git_project,
                url_value,
                branch_value,
                folder_value,
                internal,
                manager(request),
                extra_env,
            )
        except ImportConflictError as exc:
            return error_response(409, "folder_exists", str(exc))
        except ImportValidationError as exc:
            return error_response(422, "import_failed", str(exc))
        except Exception as exc:
            logger.exception("Git project import failed")
            return error_response(500, "import_failed", str(exc))
        if service is not None:
            try:
                repo = await asyncio.to_thread(
                    service.register_repo,
                    str(result.get("folder") or ""),
                    url_value,
                    branch_value,
                )
                result["repo"] = await asyncio.to_thread(service.decorate_repo, repo)
            except Exception as exc:
                logger.exception("Git project imported but could not be registered for sync: %s", exc)
        return {"ok": True, **result}

    @app.post("/api/projects/import/upload")
    async def project_import_upload(
        request: Request,
        filename: str = Query(...),
        folder: str | None = Query(default=None),
    ):
        guard = _require_admin(request, allow_when_disabled=True)
        if guard is not None:
            return guard
        internal = _internal_projects_dir(request)
        if internal is None:
            return error_response(400, "internal_dir_missing", "Internal projects directory is not configured")
        try:
            internal.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return error_response(500, "internal_dir_error", f"Internal projects directory is not writable: {exc}")
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > MAX_UPLOAD_BYTES:
                    return error_response(413, "upload_too_large", f"Upload exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit")
            except ValueError:
                pass
        tmp_path = internal / f".kicad-upload-{uuid.uuid4().hex}.zip"
        try:
            total = 0
            with tmp_path.open("wb") as out:
                async for chunk in request.stream():
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES:
                        return error_response(413, "upload_too_large", f"Upload exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit")
                    out.write(chunk)
            if total == 0:
                return error_response(400, "empty_upload", "Uploaded file is empty")
            result = await asyncio.to_thread(
                import_uploaded_zip,
                tmp_path,
                filename,
                folder,
                internal,
                manager(request),
            )
        except ImportConflictError as exc:
            return error_response(409, "folder_exists", str(exc))
        except ImportValidationError as exc:
            return error_response(422, "import_failed", str(exc))
        except Exception as exc:
            logger.exception("ZIP project import failed")
            return error_response(500, "import_failed", str(exc))
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        return {"ok": True, **result}

    @app.get("/api/events")
    async def events(
        request: Request,
        projects: str | None = Query(default=None),
    ) -> StreamingResponse:
        hub: EventHub = request.app.state.hub
        wanted = {p.strip() for p in (projects or "").split(",") if p.strip()}
        client = client_ip(request, getattr(request.app.state, "trusted_proxies", [])) if request.client else "-"
        logger.info("SSE open client=%s projects=%s", client, sorted(wanted) or "all")

        async def gen():
            q = await hub.subscribe()
            try:
                yield "retry: 3000\n\n"
                hello = {"serverVersion": VERSION, "time": _now_iso(), "projects": sorted(wanted)}
                yield f"event: hello\ndata: {json.dumps(hello)}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        item = await asyncio.wait_for(q.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        yield f"event: heartbeat\ndata: {json.dumps({'time': _now_iso()})}\n\n"
                        continue
                    data = item["data"]
                    pid = data.get("projectId")
                    if wanted and pid and pid not in wanted:
                        continue
                    yield f"event: {item['event']}\ndata: {json.dumps(data)}\n\n"
            except asyncio.CancelledError:
                logger.info("SSE cancelled client=%s", client)
                raise
            finally:
                await hub.unsubscribe(q)
                logger.info("SSE closed client=%s", client)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    # --- project-scoped routes ------------------------------------------
    # Project ids may contain "/" (and may themselves end in "bom", "nets"...),
    # so a single catch-all route resolves the path explicitly:
    #   1. the whole path is a known project id      -> project detail
    #   2. "<id>/-/<resource>[/<file>]"              -> resource (unambiguous form)
    #   3. "<id>/<resource>" / "<id>/scenes/<file>"  -> resource when <id> is a project
    #   4. otherwise                                 -> project detail (404 if unknown)
    # These handlers are plain `def`: FastAPI runs them in its thread pool, so
    # parsing never blocks the event loop.
    def _split_project_path(mgr: ProjectManager, rest: str) -> tuple[str, str | None, str | None]:
        rest = rest.strip("/")
        if "/-/" in rest:
            pid, _, tail = rest.partition("/-/")
            resource, _, file_name = tail.partition("/")
            return pid, resource, file_name or None
        if mgr.lookup_project_id(rest) is not None:
            return rest, None, None
        parts = rest.split("/")
        candidates: list[tuple[str, str | None, str | None]] = []
        if len(parts) >= 2 and parts[-1] in PROJECT_SUBRESOURCES:
            candidates.append(("/".join(parts[:-1]), parts[-1], None))
        if len(parts) >= 3 and parts[-2] == "scenes":
            candidates.append(("/".join(parts[:-2]), "scenes", parts[-1]))
        # Prefer an interpretation whose project id exists; otherwise fall back
        # to the first syntactic match (which then yields a clean 404).
        for candidate in candidates:
            if mgr.lookup_project_id(candidate[0]) is not None:
                return candidate
        return candidates[0] if candidates else (rest, None, None)

    def _payload_response(request: Request, payload: EncodedPayload) -> Response:
        headers = {
            "ETag": payload.etag,
            "Cache-Control": "private, no-cache",
            "Vary": "Accept-Encoding",
        }
        inm = request.headers.get("if-none-match")
        if inm:
            tags = {t.strip().removeprefix("W/") for t in inm.split(",")}
            if payload.etag in tags or "*" in tags:
                return Response(status_code=304, headers=headers)
        accept = request.headers.get("accept-encoding", "").lower()
        if "gzip" in accept:
            headers["Content-Encoding"] = "gzip"
            return Response(payload.gzipped(), media_type="application/json", headers=headers)
        return Response(payload.body, media_type="application/json", headers=headers)

    def _project_files(mgr: ProjectManager, project_id: str) -> dict[str, Any]:
        entry = mgr.get_entry(project_id)
        files = []
        for rel, digest in sorted(entry.project.file_hashes.items()):
            path = entry.directory / rel
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            kind = "board" if rel.endswith(".kicad_pcb") else "schematic" if rel.endswith(".kicad_sch") else "project"
            files.append({"path": rel, "kind": kind, "size": size, "hash": digest})
        return {"projectId": project_id, "files": files}

    def _scene_payload(
        mgr: ProjectManager,
        project_id: str,
        file_name: str | None,
        kind: str | None,
        sheet: str | None,
    ) -> EncodedPayload:
        if file_name is None:
            if kind in ("pcb", "board"):
                return mgr.encoded_resource(project_id, "pcb")
            return mgr.encoded_resource(project_id, "schematic", sheet_id=sheet)
        project = mgr.get_project_data(project_id)
        board_name = project.board_file.name if project.board_file else None
        if file_name in ("pcb", "board") or (board_name and file_name == board_name):
            return mgr.encoded_resource(project_id, "pcb")
        if file_name in ("schematic", "sch", "root") or file_name == project.root_sch.name:
            return mgr.encoded_resource(project_id, "schematic", sheet_id=sheet)
        if sheet:
            return mgr.encoded_resource(project_id, "schematic", sheet_id=sheet)
        return mgr.encoded_resource(project_id, "schematic", file=file_name)

    @app.get("/api/projects/{rest:path}")
    def project_route(
        rest: str,
        request: Request,
        sheet: str | None = Query(default=None),
        kind: str = Query(default="schematic"),
        variant: str | None = Query(default=None),
    ):
        mgr = manager(request)
        project_id, resource, file_name = _split_project_path(mgr, rest)
        not_found_code = "not_found" if resource == "scenes" else "project_not_found"
        try:
            if resource is None:
                return mgr.get_summary(project_id)
            if resource == "files":
                return _project_files(mgr, project_id)
            if resource == "models3d":
                scene = mgr.get_pcb_scene(project_id)
                return lib_catalog.resolve_board_models(
                    _catalog(request), scene.get("footprints", []), mgr.resolve_project_dir(project_id)
                )
            if resource == "scenes":
                return _payload_response(request, _scene_payload(mgr, project_id, file_name, kind, sheet))
            if resource in ("link-map", "bom", "nets", "stackup"):
                return _payload_response(
                    request, mgr.encoded_resource(project_id, resource, variant=variant)
                )
            return error_response(404, "not_found", f"Unknown project resource: {resource}")
        except KeyError as exc:
            if resource == "scenes":
                return error_response(404, "not_found", f"Not found: {exc}")
            return error_response(404, not_found_code, f"Project not found: {project_id}")
        except FileNotFoundError as exc:
            return error_response(404, "no_board" if resource in ("stackup", "scenes", "models3d") else "not_found", str(exc))
        except PermissionError:
            return error_response(403, "forbidden", "Path is outside configured roots")
        except Exception as exc:
            logger.exception("Project request failed: %s", rest)
            code = {
                "link-map": "link_map_error",
                "bom": "bom_error",
                "nets": "nets_error",
                "stackup": "parse_error",
            }.get(resource or "", "parse_error")
            return error_response(422, code, str(exc))

    # --- KiCad library explorer -----------------------------------------
    def _project_dir(request: Request, project: str | None) -> tuple[Path | None, JSONResponse | None]:
        if not project:
            return None, error_response(400, "missing_project", "project query parameter is required")
        mgr = manager(request)
        try:
            return mgr.resolve_project_dir(project), None
        except KeyError:
            return None, error_response(404, "project_not_found", f"Project not found: {project}")

    @app.get("/api/libraries")
    def libraries(request: Request, project: str | None = Query(default=None)):
        project_dir, err = _project_dir(request, project)
        if err is not None or project_dir is None:
            return err
        try:
            data = library_index(project_dir, manager(request).roots)
        except Exception as exc:
            logger.exception("Library index failed")
            return error_response(422, "library_error", str(exc))
        return {"projectId": project, "directory": str(project_dir), **data}

    @app.get("/api/libraries/symbols")
    def library_symbols(
        request: Request,
        library: str = Query(...),
        project: str | None = Query(default=None),
    ):
        project_dir, err = _project_dir(request, project)
        if err is not None or project_dir is None:
            return err
        try:
            return list_symbols(project_dir, manager(request).roots, library)
        except PermissionError as exc:
            return error_response(403, "forbidden", str(exc) or "Library is outside the allowed roots")
        except KeyError:
            return error_response(404, "library_not_found", f"Symbol library not found: {library}")
        except FileNotFoundError as exc:
            return error_response(404, "library_not_found", str(exc))
        except Exception as exc:
            logger.exception("Library symbol listing failed")
            return error_response(422, "library_error", str(exc))

    @app.get("/api/libraries/symbol")
    def library_symbol(
        request: Request,
        library: str = Query(...),
        symbol: str = Query(...),
        project: str | None = Query(default=None),
    ):
        project_dir, err = _project_dir(request, project)
        if err is not None or project_dir is None:
            return err
        try:
            return get_symbol_preview(project_dir, manager(request).roots, library, symbol)
        except PermissionError as exc:
            return error_response(403, "forbidden", str(exc) or "Library is outside the allowed roots")
        except KeyError:
            return error_response(404, "symbol_not_found", f"Symbol not found: {symbol}")
        except FileNotFoundError as exc:
            return error_response(404, "library_not_found", str(exc))
        except Exception as exc:
            logger.exception("Symbol preview failed")
            return error_response(422, "library_error", str(exc))

    @app.get("/api/libraries/footprints")
    def library_footprints(
        request: Request,
        library: str = Query(...),
        project: str | None = Query(default=None),
    ):
        project_dir, err = _project_dir(request, project)
        if err is not None or project_dir is None:
            return err
        try:
            return list_footprints(project_dir, manager(request).roots, library)
        except PermissionError as exc:
            return error_response(403, "forbidden", str(exc) or "Library is outside the allowed roots")
        except KeyError:
            return error_response(404, "library_not_found", f"Footprint library not found: {library}")
        except FileNotFoundError as exc:
            return error_response(404, "library_not_found", str(exc))
        except Exception as exc:
            logger.exception("Footprint listing failed")
            return error_response(422, "library_error", str(exc))

    @app.get("/api/libraries/footprint")
    def library_footprint(
        request: Request,
        library: str = Query(...),
        footprint: str = Query(...),
        project: str | None = Query(default=None),
    ):
        project_dir, err = _project_dir(request, project)
        if err is not None or project_dir is None:
            return err
        try:
            preview = dict(get_footprint_preview(project_dir, manager(request).roots, library, footprint))
            preview["models"] = lib_catalog.resolve_model_refs(
                _catalog(request), preview.get("modelRefs", []), project_dir, preview.get("embeddedFiles", [])
            )
            return preview
        except PermissionError as exc:
            return error_response(403, "forbidden", str(exc) or "Library is outside the allowed roots")
        except KeyError:
            return error_response(404, "footprint_not_found", f"Footprint not found: {footprint}")
        except FileNotFoundError as exc:
            return error_response(404, "library_not_found", str(exc))
        except Exception as exc:
            logger.exception("Footprint preview failed")
            return error_response(422, "library_error", str(exc))

    # --- Library catalog (all accessible libraries, project independent) ---
    def _catalog(request: Request) -> lib_catalog.Catalog:
        mgr = manager(request)
        return lib_catalog.get_catalog(mgr.roots, mgr.project_dirs())

    def _catalog_call(what: str, fn):
        try:
            return fn()
        except PermissionError:
            return error_response(403, "forbidden", "Path is outside the allowed library roots")
        except KeyError as exc:
            return error_response(404, "not_found", f"{what} not found: {exc.args[0] if exc.args else ''}")
        except FileNotFoundError as exc:
            return error_response(404, "not_found", f"{what} not found: {exc}")
        except ValueError as exc:
            return error_response(400, "bad_request", str(exc))
        except Exception as exc:
            logger.exception("Catalog request failed: %s", what)
            return error_response(422, "library_error", str(exc))

    @app.get("/api/catalog")
    def catalog_index(request: Request):
        return _catalog_call("Catalog", lambda: lib_catalog.catalog_index(_catalog(request)))

    @app.get("/api/catalog/symbols")
    def catalog_symbols(request: Request, lib: str = Query(...)):
        return _catalog_call("Symbol library", lambda: lib_catalog.list_symbols(_catalog(request), lib))

    @app.get("/api/catalog/symbol")
    def catalog_symbol(request: Request, lib: str = Query(...), name: str = Query(...)):
        return _catalog_call("Symbol", lambda: lib_catalog.symbol_preview(_catalog(request), lib, name))

    @app.get("/api/catalog/footprints")
    def catalog_footprints(request: Request, lib: str = Query(...)):
        return _catalog_call("Footprint library", lambda: lib_catalog.list_footprints(_catalog(request), lib))

    @app.get("/api/catalog/footprint")
    def catalog_footprint(request: Request, lib: str = Query(...), name: str = Query(...)):
        return _catalog_call("Footprint", lambda: lib_catalog.footprint_preview(_catalog(request), lib, name))

    @app.get("/api/catalog/component")
    def catalog_component(
        request: Request,
        lib: str = Query(...),
        name: str = Query(...),
        project: str | None = Query(default=None),
    ):
        def run():
            catalog = _catalog(request)
            if project:
                return lib_catalog.project_component_info(
                    catalog, manager(request).resolve_project_dir(project), lib, name
                )
            return lib_catalog.component_info(catalog, lib, name)

        return _catalog_call("Symbol", run)

    @app.get("/api/catalog/footprint-users")
    def catalog_footprint_users(
        request: Request,
        lib: str | None = Query(default=None),
        name: str | None = Query(default=None),
        ref: str | None = Query(default=None),
    ):
        def run():
            catalog = _catalog(request)
            if ref:
                lib_name, sep, fp_name = ref.partition(":")
                if not sep or not lib_name or not fp_name:
                    raise ValueError("ref must be 'Library:Footprint'")
            elif lib and name:
                lib_name, fp_name = lib_catalog.get_library(catalog, lib, "footprint").name, name
            else:
                raise ValueError("Pass lib and name, or ref")
            return lib_catalog.footprint_users(catalog, lib_name, fp_name)

        return _catalog_call("Footprint", run)

    @app.get("/api/catalog/search")
    def catalog_search(
        request: Request,
        q: str = Query(default=""),
        kind: str = Query(default="symbol"),
        source: str | None = Query(default=None),
        limit: int = Query(default=200, ge=1, le=2000),
    ):
        sources = [s for s in source.split(",") if s] if source else None
        return _catalog_call(
            "Search", lambda: lib_catalog.search(_catalog(request), q, kind, sources, limit)
        )

    @app.get("/api/catalog/models")
    def catalog_models(request: Request, root: str = Query(...), folder: str | None = Query(default=None)):
        return _catalog_call("3D model folder", lambda: lib_catalog.list_models(_catalog(request), root, folder))

    @app.get("/api/catalog/model")
    def catalog_model(request: Request, id: str = Query(...)):
        return _catalog_call("3D model", lambda: lib_catalog.model_info(_catalog(request), id))

    @app.get("/api/catalog/model-file")
    def catalog_model_file(request: Request, id: str = Query(...)):
        def serve():
            path = lib_catalog.resolve_model_file(_catalog(request), id)
            media = {
                "step": "model/step",
                "wrl": "model/vrml",
                "wrz": "application/gzip",
            }.get(lib_catalog.model_format(path) or "", "application/octet-stream")
            return FileResponse(path, media_type=media, headers={"Cache-Control": "private, max-age=300"})

        return _catalog_call("3D model", serve)

    @app.get("/api/catalog/checks")
    def catalog_checks(request: Request, source: str | None = Query(default=None)):
        def run():
            catalog = _catalog(request)
            keys = [s for s in source.split(",") if s] if source else [s.key for s in catalog.sources if s.key != "kicad"]
            return lib_catalog.run_checks(catalog, keys)

        return _catalog_call("Library source", run)

    # Static frontend (production build).
    dist = settings.frontend_dist
    if dist.exists() and (dist / "index.html").exists():
        @app.get("/library", include_in_schema=False)
        async def library_page():
            return FileResponse(dist / "index.html")

        @app.get("/login", include_in_schema=False)
        async def login_page():
            return FileResponse(dist / "index.html")
        app.mount("/", StaticFiles(directory=str(dist), html=True), name="frontend")
    else:
        @app.get("/")
        async def dev_root():
            return JSONResponse(
                {
                    "name": "KicTarce API",
                    "version": VERSION,
                    "message": "Frontend build not found. Run `npm run build` in frontend/ or use the Vite dev server.",
                    "docs": "/docs",
                }
            )

    return app


def _now_iso() -> str:
    import datetime as _dt

    return _dt.datetime.now(_dt.timezone.utc).isoformat()


app = create_app()
