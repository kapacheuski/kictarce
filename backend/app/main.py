"""FastAPI application for the KiCad viewer."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings, load_settings
from .events import EventHub, watch_projects
from .projects_io import (
    MAX_UPLOAD_BYTES,
    ImportConflictError,
    ImportValidationError,
    import_git_project,
    import_uploaded_zip,
)
from .service import ProjectManager
from kicad.library import (
    get_footprint_preview,
    get_symbol_preview,
    library_index,
    list_footprints,
    list_symbols,
)

logger = logging.getLogger("kicad_viewer")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

VERSION = "0.1.0"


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
        stop_event = asyncio.Event()
        watcher_task: asyncio.Task | None = None
        if settings.watch:
            watcher_task = asyncio.create_task(watch_projects(manager, hub, stop_event))
        try:
            yield
        finally:
            stop_event.set()
            if watcher_task is not None:
                watcher_task.cancel()
                try:
                    await watcher_task
                except (asyncio.CancelledError, Exception):
                    pass

    app = FastAPI(title="KicTarce", version=VERSION, lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=800)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    def manager(request: Request) -> ProjectManager:
        return request.app.state.manager

    def error_response(status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)

    @app.get("/api/health")
    async def health(request: Request) -> dict[str, Any]:
        mgr = manager(request)
        return {
            "status": "ok",
            "version": VERSION,
            "projects": len(mgr._project_index()),
            "roots": [str(r) for r in mgr.roots],
        }

    @app.get("/api/projects")
    async def projects(request: Request) -> dict[str, Any]:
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
    async def import_info(request: Request) -> dict[str, Any]:
        internal = _internal_projects_dir(request)
        return {
            "internalDir": str(internal) if internal is not None else None,
            "gitAvailable": shutil.which("git") is not None,
            "maxUploadBytes": MAX_UPLOAD_BYTES,
        }

    @app.post("/api/projects/import/git")
    async def project_import_git(request: Request):
        internal = _internal_projects_dir(request)
        if internal is None:
            return error_response(400, "internal_dir_missing", "Internal projects directory is not configured")
        try:
            payload = await request.json()
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return error_response(400, "bad_request", "Expected a JSON object with repository url")
        try:
            result = await asyncio.to_thread(
                import_git_project,
                str(payload.get("url") or ""),
                payload.get("branch") if isinstance(payload.get("branch"), str) else None,
                payload.get("folder") if isinstance(payload.get("folder"), str) else None,
                internal,
                manager(request),
            )
        except ImportConflictError as exc:
            return error_response(409, "folder_exists", str(exc))
        except ImportValidationError as exc:
            return error_response(422, "import_failed", str(exc))
        except Exception as exc:
            logger.exception("Git project import failed")
            return error_response(500, "import_failed", str(exc))
        return {"ok": True, **result}

    @app.post("/api/projects/import/upload")
    async def project_import_upload(
        request: Request,
        filename: str = Query(...),
        folder: str | None = Query(default=None),
    ):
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
            finally:
                await hub.unsubscribe(q)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    # --- project-scoped routes (more specific first) -------------------
    @app.get("/api/projects/{project_id:path}/files")
    async def project_files(project_id: str, request: Request):
        try:
            entry = manager(request).get_entry(project_id)
        except KeyError:
            return error_response(404, "project_not_found", f"Project not found: {project_id}")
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

    @app.get("/api/projects/{project_id:path}/scenes/{file_name}")
    async def project_scene(
        project_id: str,
        file_name: str,
        request: Request,
        sheet: str | None = Query(default=None),
    ):
        mgr = manager(request)
        try:
            entry = mgr.get_entry(project_id)
            project = entry.project
            board_name = project.board_file.name if project.board_file else None
            if file_name in ("pcb", "board") or (board_name and file_name == board_name):
                scene = mgr.get_pcb_scene(project_id)
            elif file_name in ("schematic", "sch", "root") or file_name == project.root_sch.name:
                scene = mgr.get_schematic_scene(project_id, sheet_id=sheet, file=None)
            else:
                if sheet:
                    scene = mgr.get_schematic_scene(project_id, sheet_id=sheet)
                else:
                    scene = mgr.get_schematic_scene(project_id, file=file_name)
        except KeyError as exc:
            return error_response(404, "not_found", f"Not found: {exc}")
        except FileNotFoundError as exc:
            return error_response(404, "not_found", str(exc))
        except PermissionError:
            return error_response(403, "forbidden", "Path is outside configured roots")
        except Exception as exc:
            logger.exception("Scene build failed")
            return error_response(422, "parse_error", str(exc))
        resp = JSONResponse(scene)
        resp.headers["Cache-Control"] = "private, no-store"
        resp.headers["ETag"] = f'"{scene.get("revision", "")}-{scene.get("kind", "")}-{scene.get("sheetId", "pcb")}"'
        return resp

    @app.get("/api/projects/{project_id:path}/link-map")
    async def project_link_map(project_id: str, request: Request):
        try:
            return manager(request).get_link_map(project_id)
        except KeyError:
            return error_response(404, "project_not_found", f"Project not found: {project_id}")
        except Exception as exc:
            logger.exception("Link map failed")
            return error_response(422, "link_map_error", str(exc))

    @app.get("/api/projects/{project_id:path}/bom")
    async def project_bom(project_id: str, request: Request, variant: str | None = Query(default=None)):
        try:
            return manager(request).get_bom(project_id, variant)
        except KeyError:
            return error_response(404, "project_not_found", f"Project not found: {project_id}")

    @app.get("/api/projects/{project_id:path}/stackup")
    async def project_stackup(project_id: str, request: Request):
        try:
            return manager(request).get_stackup(project_id)
        except KeyError:
            return error_response(404, "project_not_found", f"Project not found: {project_id}")
        except FileNotFoundError as exc:
            return error_response(404, "no_board", str(exc))

    @app.get("/api/projects/{project_id:path}/nets")
    async def project_nets(project_id: str, request: Request):
        try:
            return manager(request).get_nets(project_id)
        except KeyError:
            return error_response(404, "project_not_found", f"Project not found: {project_id}")

    @app.get("/api/projects/{project_id:path}/scenes")
    async def project_scene_query(
        project_id: str,
        request: Request,
        kind: str = Query(default="schematic"),
        sheet: str | None = Query(default=None),
    ):
        mgr = manager(request)
        try:
            if kind in ("pcb", "board"):
                return mgr.get_pcb_scene(project_id)
            return mgr.get_schematic_scene(project_id, sheet_id=sheet)
        except KeyError:
            return error_response(404, "not_found", "Scene not found")
        except FileNotFoundError as exc:
            return error_response(404, "no_board", str(exc))

    @app.get("/api/projects/{project_id:path}")
    async def project_detail(project_id: str, request: Request):
        try:
            entry = manager(request).get_entry(project_id)
            return manager(request).get_summary(project_id)
        except KeyError:
            return error_response(404, "project_not_found", f"Project not found: {project_id}")
        except Exception as exc:
            logger.exception("Project load failed")
            return error_response(422, "parse_error", str(exc))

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
    async def libraries(request: Request, project: str | None = Query(default=None)):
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
    async def library_symbols(
        request: Request,
        library: str = Query(...),
        project: str | None = Query(default=None),
    ):
        project_dir, err = _project_dir(request, project)
        if err is not None or project_dir is None:
            return err
        try:
            return list_symbols(project_dir, manager(request).roots, library)
        except KeyError:
            return error_response(404, "library_not_found", f"Symbol library not found: {library}")
        except FileNotFoundError as exc:
            return error_response(404, "library_not_found", str(exc))
        except Exception as exc:
            logger.exception("Library symbol listing failed")
            return error_response(422, "library_error", str(exc))

    @app.get("/api/libraries/symbol")
    async def library_symbol(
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
        except KeyError:
            return error_response(404, "symbol_not_found", f"Symbol not found: {symbol}")
        except FileNotFoundError as exc:
            return error_response(404, "library_not_found", str(exc))
        except Exception as exc:
            logger.exception("Symbol preview failed")
            return error_response(422, "library_error", str(exc))

    @app.get("/api/libraries/footprints")
    async def library_footprints(
        request: Request,
        library: str = Query(...),
        project: str | None = Query(default=None),
    ):
        project_dir, err = _project_dir(request, project)
        if err is not None or project_dir is None:
            return err
        try:
            return list_footprints(project_dir, manager(request).roots, library)
        except KeyError:
            return error_response(404, "library_not_found", f"Footprint library not found: {library}")
        except FileNotFoundError as exc:
            return error_response(404, "library_not_found", str(exc))
        except Exception as exc:
            logger.exception("Footprint listing failed")
            return error_response(422, "library_error", str(exc))

    @app.get("/api/libraries/footprint")
    async def library_footprint(
        request: Request,
        library: str = Query(...),
        footprint: str = Query(...),
        project: str | None = Query(default=None),
    ):
        project_dir, err = _project_dir(request, project)
        if err is not None or project_dir is None:
            return err
        try:
            return get_footprint_preview(project_dir, manager(request).roots, library, footprint)
        except KeyError:
            return error_response(404, "footprint_not_found", f"Footprint not found: {footprint}")
        except FileNotFoundError as exc:
            return error_response(404, "library_not_found", str(exc))
        except Exception as exc:
            logger.exception("Footprint preview failed")
            return error_response(422, "library_error", str(exc))

    # Static frontend (production build).
    dist = settings.frontend_dist
    if dist.exists() and (dist / "index.html").exists():
        @app.get("/library", include_in_schema=False)
        async def library_page():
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
