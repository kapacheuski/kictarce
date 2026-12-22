"""Project-independent catalog of every accessible KiCad library.

Sources:

* ``uls``     — the shared ULS library (``KICAD_CURRENT_LIB`` / ``ULS_HWLIB`` or
  discovered under the viewer roots);
* ``kicad``   — KiCad stock libraries (``KICAD10_*_DIR`` / ``KICAD_*_DIR`` or
  /usr/share/kicad/...);
* ``extraN``  — extra library roots from ``KICTARCE_LIBRARY_DIRS``;
* ``project`` — project-local libraries referenced by the indexed projects'
  sym-lib-table / fp-lib-table (inside the allowed roots only).

Everything is read-only. Listings are cheap (directory globs); item summaries
are parsed lazily per library and cached by file signatures (see
``library.load_symbol_library`` / ``load_footprint_library``).
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from . import library as L
from . import stock3d

# Model-id key of stock KiCad models fetched on demand (see stock3d).
STOCK_KEY = "kicad-stock"

MODEL_EXTS = (".step", ".stp", ".wrl", ".wrz")
_MODEL_FORMATS = {".step": "step", ".stp": "step", ".wrl": "wrl", ".wrz": "wrz"}
MAX_ISSUES = 50000

SOURCE_LABELS = {
    "uls": "ULS shared library",
    "kicad": "KiCad stock libraries",
    "project": "Project-local libraries",
}


@dataclass(frozen=True)
class CatalogLibrary:
    id: str
    source: str
    kind: str  # "symbol" | "footprint"
    name: str
    path: Path
    fmt: str  # "file" | "directory"
    description: str = ""
    projects: tuple[str, ...] = ()
    project_dir: Path | None = None


@dataclass(frozen=True)
class ModelRoot:
    key: str
    source: str
    path: Path  # resolved
    label: str
    browsable: bool


@dataclass
class Source:
    key: str
    kind: str
    label: str
    paths: list[str] = field(default_factory=list)


@dataclass
class Catalog:
    sources: list[Source]
    libraries: dict[str, CatalogLibrary]
    model_roots: dict[str, ModelRoot]
    roots: list[Path]
    allowed: list[Path]
    table_issues: list[dict[str, Any]]
    signature: tuple

    def libs(self, kind: str | None = None, sources: Iterable[str] | None = None) -> list[CatalogLibrary]:
        wanted = set(sources) if sources is not None else None
        return [
            lib
            for lib in self.libraries.values()
            if (kind is None or lib.kind == kind) and (wanted is None or lib.source in wanted)
        ]


# --- discovery --------------------------------------------------------------


def _is_dir(path: Path | None) -> bool:
    try:
        return bool(path) and path.is_dir()  # type: ignore[union-attr]
    except OSError:
        return False


def _scan_symbol_libs(directory: Path) -> list[tuple[str, Path, str]]:
    found: dict[str, tuple[Path, str]] = {}
    try:
        children = sorted(directory.iterdir())
    except OSError:
        return []
    for child in children:
        if child.name.startswith("."):
            continue
        try:
            if child.name.endswith(".kicad_symdir") and child.is_dir():
                # KiCad 10 folder libraries win over a same-named legacy file.
                found[child.name[: -len(".kicad_symdir")]] = (child, "directory")
            elif child.suffix == ".kicad_sym" and child.is_file():
                found.setdefault(child.stem, (child, "file"))
        except OSError:
            continue
    return [(name, path, fmt) for name, (path, fmt) in found.items()]


def _scan_footprint_libs(directory: Path) -> list[tuple[str, Path, str]]:
    out: list[tuple[str, Path, str]] = []
    try:
        children = sorted(directory.iterdir())
    except OSError:
        return []
    for child in children:
        try:
            if child.suffix == ".pretty" and child.is_dir() and not child.name.startswith("."):
                out.append((child.stem, child, "directory"))
        except OSError:
            continue
    return out


def _lib_root_layout(root: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """(symbol dirs, footprint dirs, 3D dirs) of a library root folder."""
    sym_dirs = [d for d in (root, root / "symbols") if _is_dir(d)]
    fp_dirs = [d for d in (root, root / "footprints") if _is_dir(d)]
    model_dirs = [d for d in (root / "packages3d", root / "3dmodels", root / "3dshapes") if _is_dir(d)]
    return sym_dirs, fp_dirs, model_dirs


def _source_config(roots: list[Path]) -> list[dict[str, Any]]:
    """Configured library sources (without scanning library contents)."""
    configs: list[dict[str, Any]] = []
    _hwlib, kicad_lib = L._shared_library_roots(roots)
    if _is_dir(kicad_lib):
        sym, fp, models = _lib_root_layout(kicad_lib)  # type: ignore[arg-type]
        configs.append(
            {
                "key": "uls",
                "kind": "uls",
                "label": SOURCE_LABELS["uls"],
                "base": kicad_lib,
                "symbol_dirs": sym,
                "footprint_dirs": fp,
                "model_dirs": models,
            }
        )
    stock = L.stock_library_dirs()
    stock_sym = [stock["symbols"]] if _is_dir(stock.get("symbols")) else []
    stock_fp = [stock["footprints"]] if _is_dir(stock.get("footprints")) else []
    stock_3d = [stock["3dmodels"]] if _is_dir(stock.get("3dmodels")) else []
    if stock_sym or stock_fp or stock_3d:
        configs.append(
            {
                "key": "kicad",
                "kind": "kicad",
                "label": SOURCE_LABELS["kicad"],
                "base": None,
                "symbol_dirs": stock_sym,
                "footprint_dirs": stock_fp,
                "model_dirs": stock_3d,
            }
        )
    for idx, extra in enumerate(L.extra_library_dirs(), start=1):
        if not _is_dir(extra):
            continue
        sym, fp, models = _lib_root_layout(extra)
        configs.append(
            {
                "key": f"extra{idx}",
                "kind": "extra",
                "label": f"Extra: {extra.name}",
                "base": extra,
                "symbol_dirs": sym,
                "footprint_dirs": fp,
                "model_dirs": models,
            }
        )
    return configs


def _mtime(path: Path | None) -> int:
    if path is None:
        return 0
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def _catalog_signature(roots: list[Path], projects: dict[str, Path], configs: list[dict[str, Any]]) -> tuple:
    env = tuple(
        (name, os.environ.get(name, ""))
        for name in (
            "KICAD_CURRENT_LIB",
            "ULS_HWLIB",
            "KICAD10_SYMBOL_DIR",
            "KICAD_SYMBOL_DIR",
            "KICAD10_FOOTPRINT_DIR",
            "KICAD_FOOTPRINT_DIR",
            "KICAD10_3DMODEL_DIR",
            "KICAD_3DMODEL_DIR",
            "KICTARCE_LIBRARY_DIRS",
        )
    )
    dirs: list[tuple[str, int]] = []
    for cfg in configs:
        for d in [cfg.get("base"), *cfg["symbol_dirs"], *cfg["footprint_dirs"], *cfg["model_dirs"]]:
            if d is not None:
                dirs.append((str(d), _mtime(d)))
    tables = tuple(
        (pid, str(pdir), L._file_signature(pdir / "sym-lib-table"), L._file_signature(pdir / "fp-lib-table"))
        for pid, pdir in sorted(projects.items())
    )
    return (tuple(str(r) for r in roots), env, tuple(dirs), tables)


def _project_root_key(pid: str) -> str:
    return "p-" + hashlib.sha1(pid.encode("utf-8")).hexdigest()[:10]


def _stock_variable_uri(uri: str) -> bool:
    return any(f"_{kind}_DIR" in uri for kind in ("SYMBOL", "FOOTPRINT")) and "KICAD" in uri


def _build_catalog(roots: list[Path], projects: dict[str, Path], configs: list[dict[str, Any]], signature: tuple) -> Catalog:
    sources: list[Source] = []
    libraries: dict[str, CatalogLibrary] = {}
    model_roots: dict[str, ModelRoot] = {}
    seen_paths: set[str] = set()
    allowed = L.allowed_library_roots(roots)

    def unique_id(source: str, kind: str, name: str) -> str:
        base = f"{source}:{kind}:{name}"
        lib_id, n = base, 2
        while lib_id in libraries:
            lib_id = f"{base}~{n}"
            n += 1
        return lib_id

    def add_lib(source: str, kind: str, name: str, path: Path, fmt: str, **extra: Any) -> None:
        try:
            key = str(path.resolve())
        except OSError:
            return
        if key in seen_paths:
            return
        seen_paths.add(key)
        lib_id = unique_id(source, kind, name)
        libraries[lib_id] = CatalogLibrary(lib_id, source, kind, name, path, fmt, **extra)

    def add_model_root(key: str, source: str, path: Path, label: str, browsable: bool) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            return
        model_roots[key] = ModelRoot(key, source, resolved, label, browsable)

    for cfg in configs:
        src = Source(cfg["key"], cfg["kind"], cfg["label"])
        for d in cfg["symbol_dirs"]:
            src.paths.append(str(d))
            for name, path, fmt in _scan_symbol_libs(d):
                add_lib(cfg["key"], "symbol", name, path, fmt)
        for d in cfg["footprint_dirs"]:
            if str(d) not in src.paths:
                src.paths.append(str(d))
            for name, path, fmt in _scan_footprint_libs(d):
                add_lib(cfg["key"], "footprint", name, path, fmt)
        for idx, d in enumerate(cfg["model_dirs"]):
            if str(d) not in src.paths:
                src.paths.append(str(d))
            key = cfg["key"] if idx == 0 else f"{cfg['key']}-3d{idx + 1}"
            label = f"{cfg['label']} · {d.name}"
            add_model_root(key, cfg["key"], d, label, True)
        if cfg.get("base") is not None:
            # Footprints may reference models anywhere in their library root.
            add_model_root(f"{cfg['key']}-lib", cfg["key"], cfg["base"], cfg["label"], False)
        sources.append(src)

    # Project-local libraries (union over projects, deduplicated by path).
    project_libs: dict[str, dict[str, Any]] = {}
    table_issues: list[dict[str, Any]] = []
    for pid, pdir in sorted(projects.items()):
        add_model_root(_project_root_key(pid), "project", pdir, f"Project {pid}", False)
        for table, kind, resolver in (
            ("sym-lib-table", "symbol", L._resolve_symbol_target),
            ("fp-lib-table", "footprint", L._resolve_footprint_target),
        ):
            for entry, target, problem in L._table_targets(pdir, roots, table, resolver):
                if problem is not None:
                    table_issues.append(_table_issue(pid, table, entry, problem, roots, pdir))
                    continue
                path, fmt = target
                try:
                    key = str(path.resolve())
                except OSError:
                    continue
                if key in seen_paths:
                    continue  # already provided by the ULS / KiCad / extra sources
                item = project_libs.setdefault(
                    f"{kind}:{key}",
                    {
                        "kind": kind,
                        "name": entry["name"],
                        "path": path,
                        "fmt": fmt,
                        "description": entry.get("descr", ""),
                        "projects": [],
                        "project_dir": pdir,
                    },
                )
                if pid not in item["projects"]:
                    item["projects"].append(pid)
    if project_libs or table_issues:
        src = Source("project", "project", SOURCE_LABELS["project"])
        for item in sorted(project_libs.values(), key=lambda x: (x["kind"], x["name"].lower())):
            lib_id = unique_id("project", item["kind"], item["name"])
            libraries[lib_id] = CatalogLibrary(
                lib_id,
                "project",
                item["kind"],
                item["name"],
                item["path"],
                item["fmt"],
                item["description"],
                tuple(item["projects"]),
                item["project_dir"],
            )
        src.paths = sorted({str(p) for p in projects.values()})
        sources.append(src)

    return Catalog(sources, libraries, model_roots, list(roots), allowed, table_issues, signature)


def _table_issue(pid: str, table: str, entry: dict[str, str], problem: str, roots: list[Path], pdir: Path) -> dict[str, Any]:
    uri = entry["uri"]
    lib_kind = "symbol" if table == "sym-lib-table" else "footprint"
    if _stock_variable_uri(uri) and problem in ("unresolved", "missing", "outside_roots"):
        severity, kind = "info", "table_stock_library_unavailable"
        message = f"{table} entry {entry['name']} uses KiCad stock libraries that are not available here ({uri})"
    elif problem == "unresolved":
        _expanded, missing = L.expand_variables(uri, L.library_variables(roots, pdir))
        names = ", ".join("${" + m + "}" for m in missing) or uri
        severity, kind = "warning", "table_unresolved_var"
        message = f"{table} entry {entry['name']}: unresolved variable {names} in {uri}"
    elif problem == "outside_roots":
        severity, kind = "warning", "table_outside_roots"
        message = f"{table} entry {entry['name']} points outside the allowed roots ({uri}); not listed"
    else:
        severity, kind = "warning", "table_missing_library"
        message = f"{table} entry {entry['name']}: library not found at {uri}"
    return {
        "severity": severity,
        "kind": kind,
        "source": "project",
        "library": None,
        "libraryName": entry["name"],
        "libraryKind": lib_kind,
        "item": pid,
        "message": message,
        "target": None,
    }


_CATALOG_LOCK = threading.Lock()
_CATALOG: list[Catalog] = []


def get_catalog(roots: list[Path], projects: dict[str, Path]) -> Catalog:
    roots = [Path(r) for r in roots]
    projects = {pid: Path(p) for pid, p in projects.items()}
    configs = _source_config(roots)
    signature = _catalog_signature(roots, projects, configs)
    with _CATALOG_LOCK:
        if _CATALOG and _CATALOG[0].signature == signature:
            return _CATALOG[0]
    catalog = _build_catalog(roots, projects, configs, signature)
    with _CATALOG_LOCK:
        _CATALOG[:] = [catalog]
    return catalog


# --- library listing ----------------------------------------------------------


def _lib_count(lib: CatalogLibrary) -> int:
    try:
        if lib.kind == "symbol":
            return L.symbol_library_count(lib.path, lib.fmt)
        return L.footprint_library_count(lib.path)
    except Exception:
        return 0


def library_entry(lib: CatalogLibrary, catalog: Catalog | None = None) -> dict[str, Any]:
    count = _lib_count(lib)
    entry: dict[str, Any] = {
        "id": lib.id,
        "source": lib.source,
        "kind": lib.kind,
        "name": lib.name,
        "description": lib.description,
        "format": lib.fmt,
        "path": str(lib.path),
        "projects": list(lib.projects),
        "count": count,
        "available": True,
    }
    entry["symbolCount" if lib.kind == "symbol" else "footprintCount"] = count
    return entry


def catalog_index(catalog: Catalog) -> dict[str, Any]:
    started = time.perf_counter()
    symbol_libs = [library_entry(lib) for lib in catalog.libs("symbol")]
    footprint_libs = [library_entry(lib) for lib in catalog.libs("footprint")]
    for group in (symbol_libs, footprint_libs):
        group.sort(key=lambda x: (_source_order(catalog, x["source"]), x["name"].lower()))
    sources = []
    for src in catalog.sources:
        syms = [e for e in symbol_libs if e["source"] == src.key]
        fps = [e for e in footprint_libs if e["source"] == src.key]
        sources.append(
            {
                "key": src.key,
                "kind": src.kind,
                "label": src.label,
                "paths": src.paths,
                "symbolLibraries": len(syms),
                "symbols": sum(e["count"] for e in syms),
                "footprintLibraries": len(fps),
                "footprints": sum(e["count"] for e in fps),
                "modelRoots": [r.key for r in catalog.model_roots.values() if r.source == src.key and r.browsable],
            }
        )
    roots = [
        {"key": r.key, "source": r.source, "label": r.label, "path": str(r.path)}
        for r in catalog.model_roots.values()
        if r.browsable
    ]
    stock = L.stock_library_dirs()
    return {
        "sources": sources,
        "symbolLibraries": symbol_libs,
        "footprintLibraries": footprint_libs,
        "modelRoots": roots,
        "variables": L.library_variables(catalog.roots),
        "stock": {k: (str(v) if v else None) for k, v in stock.items()},
        "elapsedMs": round((time.perf_counter() - started) * 1000, 1),
    }


def _source_order(catalog: Catalog, key: str) -> int:
    for idx, src in enumerate(catalog.sources):
        if src.key == key:
            return idx
    return 99


def get_library(catalog: Catalog, lib_id: str, kind: str) -> CatalogLibrary:
    lib = catalog.libraries.get(lib_id)
    if lib is None or lib.kind != kind:
        raise KeyError(lib_id)
    if not L.path_within(lib.path, catalog.allowed):
        raise PermissionError(lib_id)
    return lib


def list_symbols(catalog: Catalog, lib_id: str) -> dict[str, Any]:
    lib = get_library(catalog, lib_id, "symbol")
    data = L.load_symbol_library(lib.path, lib.fmt)
    return {"library": library_entry(lib), "symbols": data["items"], "errors": data["errors"]}


def symbol_preview(catalog: Catalog, lib_id: str, name: str) -> dict[str, Any]:
    lib = get_library(catalog, lib_id, "symbol")
    preview = dict(L.symbol_preview_in(lib.path, lib.fmt, lib.name, name))
    preview["libraryId"] = lib.id
    preview["source"] = lib.source
    return preview


def list_footprints(catalog: Catalog, lib_id: str) -> dict[str, Any]:
    lib = get_library(catalog, lib_id, "footprint")
    data = L.load_footprint_library(lib.path)
    return {"library": library_entry(lib), "footprints": data["items"], "errors": data["errors"]}


def footprint_preview(catalog: Catalog, lib_id: str, name: str) -> dict[str, Any]:
    lib = get_library(catalog, lib_id, "footprint")
    preview = dict(L.footprint_preview_in(lib.path, lib.name, name))
    preview["libraryId"] = lib.id
    preview["source"] = lib.source
    preview["models"] = resolve_model_refs(
        catalog, preview.get("modelRefs", []), lib.project_dir, preview.get("embeddedFiles", [])
    )
    return preview


# --- 3D models -----------------------------------------------------------------


def model_format(path: str | Path) -> str | None:
    return _MODEL_FORMATS.get(Path(str(path)).suffix.lower())


def _model_root_for(catalog: Catalog, path: Path) -> tuple[ModelRoot, str] | None:
    """Longest model root containing ``path`` (already resolved)."""
    best: tuple[ModelRoot, str] | None = None
    for root in catalog.model_roots.values():
        if path == root.path or not path.is_relative_to(root.path):
            continue
        if best is None or len(root.path.parts) > len(best[0].path.parts):
            best = (root, path.relative_to(root.path).as_posix())
    return best


def model_id_for(catalog: Catalog, path: Path) -> str | None:
    found = _model_root_for(catalog, path)
    if found is None:
        return None
    root, rel = found
    return f"{root.key}:{rel}"


def _resolve_model_path(
    catalog: Catalog,
    raw: str,
    variables: dict[str, str],
    project_dir: Path | None,
    embedded: list[str] | None = None,
) -> dict[str, Any]:
    if raw.startswith(L.EMBED_PREFIX):
        name = raw[len(L.EMBED_PREFIX):]
        if embedded is not None and name in embedded:
            return {"status": "embedded", "unresolved": [], "path": None}
        return {"status": "missing", "unresolved": [], "path": None, "embeddedMissing": True}
    expanded, missing = L.expand_variables(raw, variables)
    if missing:
        return {"status": "unresolved", "unresolved": missing, "path": None}
    candidate = Path(expanded).expanduser()
    candidates: list[Path] = []
    if candidate.is_absolute():
        candidates.append(candidate)
    else:
        if project_dir is not None:
            candidates.append(project_dir / candidate)
        candidates.extend(r.path / candidate for r in catalog.model_roots.values() if r.browsable)
    outside = False
    for cand in candidates:
        if not L.path_within(cand, catalog.allowed):
            outside = True
            continue
        try:
            resolved = cand.resolve()
            if resolved.is_file():
                return {"status": "ok", "unresolved": [], "path": resolved}
        except OSError:
            continue
    if outside and len(candidates) == 1:
        return {"status": "outside_roots", "unresolved": [], "path": None}
    first = candidates[0] if candidates else None
    return {"status": "missing", "unresolved": [], "path": None, "expected": first}


def resolve_model_refs(
    catalog: Catalog,
    refs: list[dict[str, Any]],
    project_dir: Path | None,
    embedded: list[str] | None = None,
) -> list[dict[str, Any]]:
    variables = L.library_variables(catalog.roots, project_dir)
    out: list[dict[str, Any]] = []
    for ref in refs:
        res = _resolve_model_path(catalog, ref["path"], variables, project_dir, embedded or [])
        resolved_path: Path | None = res["path"]
        stock_rel = stock3d.stock_relpath(ref["path"]) if res["status"] != "ok" else None
        if stock_rel and stock3d.enabled():
            out.append(
                {
                    "path": ref["path"],
                    "resolved": f"KiCad 3D library (download)/{stock_rel}",
                    "exists": True,
                    "status": "ok",
                    "unresolved": [],
                    "format": model_format(ref["path"]),
                    "offset": ref.get("offset", [0.0, 0.0, 0.0]),
                    "scale": ref.get("scale", [1.0, 1.0, 1.0]),
                    "rotate": ref.get("rotate", [0.0, 0.0, 0.0]),
                    "hide": bool(ref.get("hide")),
                    "opacity": ref.get("opacity", 1.0),
                    "modelId": f"{STOCK_KEY}:{stock_rel}",
                    "remote": True,
                }
            )
            continue
        model_id = model_id_for(catalog, resolved_path) if resolved_path else None
        display = None
        if resolved_path is not None:
            found = _model_root_for(catalog, resolved_path)
            display = f"{found[0].label}/{found[1]}" if found else str(resolved_path)
        elif res.get("expected") is not None:
            display = str(res["expected"])
        out.append(
            {
                "path": ref["path"],
                "resolved": display,
                "exists": res["status"] in ("ok", "embedded"),
                "status": res["status"],
                "unresolved": res["unresolved"],
                "format": model_format(ref["path"]),
                "offset": ref.get("offset", [0.0, 0.0, 0.0]),
                "scale": ref.get("scale", [1.0, 1.0, 1.0]),
                "rotate": ref.get("rotate", [0.0, 0.0, 0.0]),
                "hide": bool(ref.get("hide")),
                "opacity": ref.get("opacity", 1.0),
                "modelId": model_id,
            }
        )
    return out


def _walk_models(root: ModelRoot) -> list[dict[str, Any]]:
    """All model files below a 3D root, cached by directory mtimes."""
    dirs: list[tuple[str, int]] = []
    file_paths: list[tuple[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root.path, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        dirs.append((dirpath, _mtime(Path(dirpath))))
        for name in filenames:
            if name.lower().endswith(MODEL_EXTS):
                file_paths.append((dirpath, name))
    signature = tuple(dirs)

    def load() -> list[dict[str, Any]]:
        files: list[dict[str, Any]] = []
        for dirpath, name in file_paths:
            full = Path(dirpath) / name
            try:
                if full.is_symlink() and not full.resolve().is_relative_to(root.path):
                    continue
                st = full.stat()
            except OSError:
                continue
            rel = full.relative_to(root.path).as_posix()
            folder = str(PurePosixPath(rel).parent)
            files.append(
                {
                    "id": f"{root.key}:{rel}",
                    "name": name,
                    "path": rel,
                    "folder": "" if folder == "." else folder,
                    "size": st.st_size,
                    "format": model_format(name),
                }
            )
        files.sort(key=lambda f: (f["folder"].lower(), f["name"].lower()))
        return files

    return L._index_cache_get(f"models:{root.key}:{root.path}", signature, load)


def get_model_root(catalog: Catalog, key: str) -> ModelRoot:
    root = catalog.model_roots.get(key)
    if root is None or not root.browsable:
        raise KeyError(key)
    return root


def list_models(catalog: Catalog, key: str, folder: str | None = None) -> dict[str, Any]:
    root = get_model_root(catalog, key)
    files = _walk_models(root)
    folders: dict[str, dict[str, Any]] = {}
    for f in files:
        item = folders.setdefault(f["folder"], {"path": f["folder"], "count": 0, "size": 0})
        item["count"] += 1
        item["size"] += f["size"]
    result: dict[str, Any] = {
        "root": {"key": root.key, "source": root.source, "label": root.label, "path": str(root.path)},
        "fileCount": len(files),
        "folders": sorted(folders.values(), key=lambda x: x["path"].lower()),
    }
    if folder is not None:
        result["folder"] = folder
        result["files"] = [f for f in files if f["folder"] == folder]
    return result


def _split_model_id(model_id: str) -> tuple[str, str]:
    key, sep, rel = (model_id or "").partition(":")
    if not sep or not key or not rel:
        raise KeyError(model_id)
    return key, rel


def resolve_model_file(catalog: Catalog, model_id: str) -> Path:
    """Map an opaque model id to a file strictly inside a known 3D root."""
    key, rel = _split_model_id(model_id)
    if key == STOCK_KEY:
        return stock3d.fetch(rel)
    root = catalog.model_roots.get(key)
    if root is None:
        raise KeyError(model_id)
    if "\\" in rel or "\x00" in rel or rel.startswith("/"):
        raise PermissionError(model_id)
    parts = PurePosixPath(rel).parts
    if not parts or any(p in ("..", ".", "") for p in parts):
        raise PermissionError(model_id)
    if not rel.lower().endswith(MODEL_EXTS):
        raise PermissionError(model_id)
    candidate = root.path.joinpath(*parts)
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        raise FileNotFoundError(model_id)
    if not resolved.is_relative_to(root.path) or not L.path_within(resolved, catalog.allowed):
        raise PermissionError(model_id)
    if not resolved.is_file():
        raise FileNotFoundError(model_id)
    return resolved


def model_info(catalog: Catalog, model_id: str) -> dict[str, Any]:
    path = resolve_model_file(catalog, model_id)
    key, rel = _split_model_id(model_id)
    root = catalog.model_roots[key]
    usage, scope = model_usage(catalog, include_kicad=root.source == "kicad")
    st = path.stat()
    return {
        "id": model_id,
        "name": path.name,
        "path": rel,
        "root": {"key": root.key, "label": root.label, "source": root.source},
        "size": st.st_size,
        "format": model_format(path),
        "usedBy": usage.get(str(path), []),
        "usedByScope": scope,
    }


# --- reverse index & checks -------------------------------------------------------


def _footprint_data(lib: CatalogLibrary) -> dict[str, Any]:
    try:
        return L.load_footprint_library(lib.path)
    except Exception as exc:  # unreadable directory
        return {"items": [], "errors": [{"file": lib.path.name, "message": str(exc)}]}


def _symbol_data(lib: CatalogLibrary) -> dict[str, Any]:
    try:
        return L.load_symbol_library(lib.path, lib.fmt)
    except Exception as exc:
        return {"items": [], "errors": [{"file": lib.path.name, "message": str(exc)}]}


class _Resolver:
    """Memoized model path resolution for one check / index run."""

    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog
        self._vars: dict[str | None, dict[str, str]] = {}
        self._memo: dict[tuple[str | None, str], dict[str, Any]] = {}

    def resolve(self, raw: str, project_dir: Path | None) -> dict[str, Any]:
        key = (str(project_dir) if project_dir else None, raw)
        hit = self._memo.get(key)
        if hit is None:
            variables = self._vars.get(key[0])
            if variables is None:
                variables = L.library_variables(self.catalog.roots, project_dir)
                self._vars[key[0]] = variables
            hit = _resolve_model_path(self.catalog, raw, variables, project_dir)
            self._memo[key] = hit
        return hit


_USAGE_CACHE: dict[str, tuple[tuple, Any]] = {}


def model_usage(catalog: Catalog, include_kicad: bool = False) -> tuple[dict[str, list[dict[str, str]]], list[str]]:
    """Reverse index: resolved model path -> footprints referencing it.

    The KiCad stock footprints (~15k) are only included when asked for.
    """
    libs = [lib for lib in catalog.libs("footprint") if include_kicad or lib.source != "kicad"]
    datas = [(lib, _footprint_data(lib)) for lib in libs]
    signature = (catalog.signature, tuple(id(d) for _lib, d in datas))
    scope = sorted({lib.source for lib in libs})

    def load() -> dict[str, list[dict[str, str]]]:
        resolver = _Resolver(catalog)
        usage: dict[str, list[dict[str, str]]] = {}
        for lib, data in datas:
            for fp in data["items"]:
                for raw in fp.get("models", []):
                    res = resolver.resolve(raw, lib.project_dir)
                    if res["status"] == "ok":
                        usage.setdefault(str(res["path"]), []).append(
                            {"libraryId": lib.id, "library": lib.name, "footprint": fp["file"], "source": lib.source}
                        )
        return usage

    cache_key = f"usage:{include_kicad}"
    cached = _USAGE_CACHE.get(cache_key)
    if cached is not None and cached[0] == signature:
        return cached[1], scope
    value = load()
    _USAGE_CACHE[cache_key] = (signature, value)
    return value, scope


def _issue(severity: str, kind: str, lib: CatalogLibrary | None, item: str | None, message: str, target: dict | None = None, source: str | None = None) -> dict[str, Any]:
    return {
        "severity": severity,
        "kind": kind,
        "source": source or (lib.source if lib else ""),
        "library": lib.id if lib else None,
        "libraryName": lib.name if lib else None,
        "libraryKind": lib.kind if lib else None,
        "item": item,
        "message": message,
        "target": target,
    }


def _fp_names(lib: CatalogLibrary) -> set[str]:
    """Footprint names (file stems) of a .pretty, cached by directory mtime."""
    return L._index_cache_get(
        f"fpnames:{lib.path}", (str(lib.path), _mtime(lib.path)), lambda: L.footprint_names(lib.path)
    )


# --- component view: symbol -> footprint, footprint -> symbols ----------------

_SOURCE_PREFERENCE = {"uls": 1, "project": 2, "kicad": 9}


def _fp_lib_rank(lib: CatalogLibrary, prefer: str | None) -> int:
    if prefer and lib.source == prefer:
        return 0
    return _SOURCE_PREFERENCE.get(lib.source, 3)


def _ci_match(name: str, names: Any) -> tuple[str | None, bool]:
    """Find ``name`` in ``names``: exact first, then ignoring case.

    Returns ``(matched_name, case_only)``; ``case_only`` is True when only a
    case-insensitive match exists (KiCad itself would not find it).
    """
    if name in names:
        return name, False
    low = name.casefold()
    for candidate in names:
        if candidate.casefold() == low:
            return candidate, True
    return None, False


def _case_message(ref: str, lib_name: str, name: str) -> str:
    return (
        f"Matched ignoring case: '{ref}' -> '{lib_name}:{name}'. "
        "KiCad looks footprints up case-sensitively, so fix the Footprint field."
    )


def resolve_footprint_ref(catalog: Catalog, ref: str, prefer_source: str | None = None) -> dict[str, Any]:
    """Resolve a symbol's "Library:Footprint" field across accessible libraries.

    Returns ``{status, ref, message, target, alternatives}`` where status is
    ok | empty | invalid | library_not_found | footprint_not_found (the same
    wording as the checks).
    """
    ref = (ref or "").strip()
    out: dict[str, Any] = {"status": "ok", "ref": ref, "message": "", "target": None, "alternatives": []}
    if not ref:
        out.update(status="empty", message="Footprint field is empty")
        return out
    lib_name, sep, name = ref.partition(":")
    if not sep or not lib_name or not name:
        out.update(status="invalid", message=f"Footprint field '{ref}' is not 'Library:Footprint'")
        return out
    all_fp_libs = catalog.libs("footprint")
    rank = lambda l: (_fp_lib_rank(l, prefer_source), l.id)  # noqa: E731
    exact_libs = sorted((l for l in all_fp_libs if l.name == lib_name), key=rank)
    ci_libs = sorted((l for l in all_fp_libs if l.name != lib_name and l.name.casefold() == lib_name.casefold()), key=rank)
    if not exact_libs and not ci_libs:
        out.update(
            status="library_not_found",
            message=f"Footprint library '{lib_name}' (from {ref}) is not in any accessible library",
        )
        return out
    # Exact-case matches first, then case-insensitive ones (library and/or
    # footprint name differing only in case).
    found: list[tuple[CatalogLibrary, str, bool]] = []
    for lib, lib_case in [(l, False) for l in exact_libs] + [(l, True) for l in ci_libs]:
        matched, fp_case = _ci_match(name, _fp_names(lib))
        if matched is not None:
            found.append((lib, matched, lib_case or fp_case))
    found.sort(key=lambda t: t[2])  # stable: exact before case-only
    if not found:
        shown = (exact_libs or ci_libs)[0].name
        out.update(status="footprint_not_found", message=f"Footprint '{name}' not found in library '{shown}'")
        return out
    targets = [
        {"library": l.id, "libraryId": l.id, "libraryName": l.name, "name": n, "source": l.source, "caseMismatch": c}
        for l, n, c in found
    ]
    out["target"] = targets[0]
    out["alternatives"] = targets[1:]
    if targets[0]["caseMismatch"]:
        out["caseMismatch"] = True
        out["message"] = _case_message(ref, targets[0]["libraryName"], targets[0]["name"])
    return out


def _filter_candidates(catalog: Catalog, filters: list[str], limit: int = 50) -> list[dict[str, Any]]:
    """Footprints matching KiCad ki_fp_filters patterns (name globs, optional Lib: prefix)."""
    import fnmatch

    if not filters:
        return []
    patterns = []
    for f in filters:
        lib_pat, sep, name_pat = f.partition(":")
        patterns.append((lib_pat if sep else "*", name_pat if sep else f))
    out: list[dict[str, Any]] = []
    libs = sorted(catalog.libs("footprint"), key=lambda l: (_fp_lib_rank(l, None), l.name.lower()))
    for lib in libs:
        lib_pats = [(lp, np) for lp, np in patterns if fnmatch.fnmatchcase(lib.name, lp)]
        if not lib_pats:
            continue
        for name in sorted(_fp_names(lib)):
            if any(fnmatch.fnmatchcase(name, np) for _lp, np in lib_pats):
                out.append({"library": lib.id, "libraryId": lib.id, "libraryName": lib.name, "name": name, "source": lib.source})
                if len(out) >= limit:
                    return out
    return out


def _symbol_footprint(items_by_name: dict[str, dict[str, Any]], sym: dict[str, Any]) -> str:
    fp = sym.get("footprint", "")
    if not fp and sym.get("extends"):
        base = items_by_name.get(sym["extends"])
        if base is not None:
            fp = base.get("footprint", "")
    return fp


def component_info(catalog: Catalog, lib_id: str, name: str) -> dict[str, Any]:
    """Symbol summary plus its resolved footprint (catalog scope)."""
    lib = get_library(catalog, lib_id, "symbol")
    items = L.load_symbol_library(lib.path, lib.fmt)["items"]
    by_name = {s["name"]: s for s in items}
    sym = by_name.get(name) or next((s for s in items if s["name"].split(":")[-1] == name), None)
    if sym is None:
        raise KeyError(name)
    ref = _symbol_footprint(by_name, sym)
    resolution = resolve_footprint_ref(catalog, ref, prefer_source=lib.source)
    filters = sym.get("fpFilters") or []
    if not filters and sym.get("extends") and sym["extends"] in by_name:
        filters = by_name[sym["extends"]].get("fpFilters") or []
    candidates = _filter_candidates(catalog, filters) if resolution["status"] == "empty" else []
    return {
        "symbol": {"libraryId": lib.id, "library": lib.name, "source": lib.source, "name": sym["name"], "footprint": ref, "fpFilters": filters},
        "footprint": resolution,
        "candidates": candidates,
    }


def project_component_info(catalog: Catalog, project_dir: Path, library: str, name: str) -> dict[str, Any]:
    """Like component_info, resolved through one project's library tables."""
    target, fmt = L._symbol_library_target(project_dir, catalog.roots, library)
    items = L.load_symbol_library(target, fmt)["items"]
    by_name = {s["name"]: s for s in items}
    sym = by_name.get(name) or next((s for s in items if s["name"].split(":")[-1] == name), None)
    if sym is None:
        raise KeyError(name)
    ref = _symbol_footprint(by_name, sym)
    out: dict[str, Any] = {"status": "ok", "ref": ref, "message": "", "target": None, "alternatives": []}
    lib_name, sep, fp_name = ref.partition(":")
    if not ref:
        out.update(status="empty", message="Footprint field is empty")
    elif not sep or not lib_name or not fp_name:
        out.update(status="invalid", message=f"Footprint field '{ref}' is not 'Library:Footprint'")
    else:
        fp_target = None
        known = False
        entries = list(L._table_targets(project_dir, catalog.roots, "fp-lib-table", L._resolve_footprint_target))
        table_name = lib_name
        lib_case = False
        for entry, tgt, _problem in entries:
            if entry["name"] == lib_name:
                known, fp_target = True, tgt
                break
        if not known:
            for entry, tgt, _problem in entries:
                if entry["name"].casefold() == lib_name.casefold():
                    known, fp_target, table_name, lib_case = True, tgt, entry["name"], True
                    break
        matched, fp_case = (None, False)
        if known and fp_target is not None:
            matched, fp_case = _ci_match(fp_name, L.footprint_names(fp_target[0]))
        if not known or fp_target is None:
            out.update(
                status="library_not_found",
                message=f"Footprint library '{lib_name}' (from {ref}) is not in this project's fp-lib-table",
            )
        elif matched is None:
            out.update(status="footprint_not_found", message=f"Footprint '{fp_name}' not found in library '{table_name}'")
        else:
            case_only = lib_case or fp_case
            out["target"] = {
                "library": table_name, "libraryId": None, "libraryName": table_name, "name": matched,
                "source": "project", "caseMismatch": case_only,
            }
            if case_only:
                out["caseMismatch"] = True
                out["message"] = _case_message(ref, table_name, matched)
    return {
        "symbol": {"libraryId": None, "library": library, "source": "project", "name": sym["name"], "footprint": ref, "fpFilters": sym.get("fpFilters") or []},
        "footprint": out,
        "candidates": [],
    }


def footprint_users(catalog: Catalog, lib_name: str, fp_name: str) -> dict[str, Any]:
    """Symbols whose Footprint field is "lib_name:fp_name".

    Scope: ULS, extra and project-local symbol libraries (indexed lazily); KiCad
    stock symbol libraries only when they are already indexed (e.g. after a search).
    """
    datas: list[tuple[CatalogLibrary, dict[str, Any]]] = []
    for lib in catalog.libs("symbol"):
        if lib.source == "kicad":
            data = L.cached_symbol_library(lib.path, lib.fmt)
            if data is None:
                continue
        else:
            data = _symbol_data(lib)
        datas.append((lib, data))
    signature = (catalog.signature, tuple(id(d) for _l, d in datas))
    cached = _USAGE_CACHE.get("fpusers")
    if cached is not None and cached[0] == signature:
        index = cached[1]
    else:
        index = {}
        for lib, data in datas:
            by_name = {s["name"]: s for s in data["items"]}
            for sym in data["items"]:
                ref = _symbol_footprint(by_name, sym)
                if ref:
                    # Keyed case-insensitively; the exact field is kept so
                    # case-only matches can be flagged.
                    index.setdefault(ref.casefold(), []).append(
                        {"libraryId": lib.id, "library": lib.name, "name": sym["name"], "source": lib.source, "footprintRef": ref}
                    )
        _USAGE_CACHE["fpusers"] = (signature, index)
    scope = sorted({lib.source for lib, _d in datas})
    wanted = f"{lib_name}:{fp_name}"
    users = sorted(
        (
            {**u, "caseMismatch": u.get("footprintRef") != wanted}
            for u in index.get(wanted.casefold(), [])
        ),
        key=lambda u: (_SOURCE_PREFERENCE.get(u["source"], 3), u["library"].lower(), u["name"].lower()),
    )
    return {"ref": f"{lib_name}:{fp_name}", "users": users, "scope": scope}


_CHECK_CACHE: dict[str, tuple[tuple, Any]] = {}
_CHECK_LOCKS: dict[str, threading.Lock] = {}
_CHECK_LOCKS_GUARD = threading.Lock()


def _source_libs(catalog: Catalog, source: str) -> list[CatalogLibrary]:
    return [lib for lib in catalog.libraries.values() if lib.source == source]


def check_source(catalog: Catalog, source: str) -> dict[str, Any]:
    """Run consistency checks for one source; cached by summary signatures."""
    if source not in {s.key for s in catalog.sources}:
        raise KeyError(source)
    with _CHECK_LOCKS_GUARD:
        lock = _CHECK_LOCKS.setdefault(source, threading.Lock())
    with lock:
        started = time.perf_counter()
        own = _source_libs(catalog, source)
        # Libraries the checks look at besides the source itself: everything
        # except the (large) KiCad stock set, unless that is the checked source.
        context = [lib for lib in catalog.libraries.values() if lib.source != "kicad" or source == "kicad"]
        datas: dict[str, dict[str, Any]] = {}
        for lib in {lib.id: lib for lib in [*own, *context]}.values():
            datas[lib.id] = _symbol_data(lib) if lib.kind == "symbol" else _footprint_data(lib)
        roots = [r for r in catalog.model_roots.values() if r.browsable and r.source == source]
        model_files = {r.key: _walk_models(r) for r in roots}
        fp_dirs = tuple((lib.id, _mtime(lib.path)) for lib in catalog.libs("footprint"))
        signature = (
            catalog.signature,
            tuple((k, id(v)) for k, v in sorted(datas.items())),
            tuple((k, id(v)) for k, v in sorted(model_files.items())),
            fp_dirs,
        )
        cached = _CHECK_CACHE.get(source)
        if cached is not None and cached[0] == signature:
            result = dict(cached[1])
            result["cached"] = True
            result["elapsedMs"] = round((time.perf_counter() - started) * 1000, 1)
            return result
        issues = _run_checks(catalog, source, own, context, datas, model_files)
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        result = {
            "source": source,
            "issues": issues,
            "libraries": len(own),
            "symbols": sum(len(datas[l.id]["items"]) for l in own if l.kind == "symbol"),
            "footprints": sum(len(datas[l.id]["items"]) for l in own if l.kind == "footprint"),
            "models": sum(len(v) for v in model_files.values()),
            "computeMs": elapsed,
        }
        _CHECK_CACHE[source] = (signature, result)
        out = dict(result)
        out["cached"] = False
        out["elapsedMs"] = elapsed
        return out


def _run_checks(
    catalog: Catalog,
    source: str,
    own: list[CatalogLibrary],
    context: list[CatalogLibrary],
    datas: dict[str, dict[str, Any]],
    model_files: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    resolver = _Resolver(catalog)

    # Parse errors.
    for lib in own:
        for err in datas[lib.id]["errors"]:
            issues.append(
                _issue("error", "parse_error", lib, err["file"], f"{err['file']} failed to parse: {err['message']}")
            )

    # Symbols: footprint field.
    fp_by_name: dict[str, list[CatalogLibrary]] = {}
    fp_by_folded: dict[str, list[CatalogLibrary]] = {}
    for lib in catalog.libs("footprint"):
        fp_by_name.setdefault(lib.name, []).append(lib)
        fp_by_folded.setdefault(lib.name.casefold(), []).append(lib)
    fp_names = _fp_names

    for lib in own:
        if lib.kind != "symbol":
            continue
        items = datas[lib.id]["items"]
        by_name = {s["name"]: s for s in items}
        for sym in items:
            fp = sym.get("footprint", "")
            base = by_name.get(sym.get("extends") or "")
            if not fp and base is not None:
                fp = base.get("footprint", "")
            target = {"mode": "symbols", "library": lib.id, "name": sym["name"]}
            if not fp:
                if sym.get("power") or (base is not None and base.get("power")):
                    continue
                issues.append(_issue("info", "symbol_no_footprint", lib, sym["name"], "Footprint field is empty", target))
                continue
            fp_lib, sep, fp_name = fp.partition(":")
            if not sep or not fp_lib or not fp_name:
                issues.append(
                    _issue("warning", "symbol_footprint_invalid", lib, sym["name"], f"Footprint field '{fp}' is not 'Library:Footprint'", target)
                )
                continue
            libs = fp_by_name.get(fp_lib, [])
            if any(fp_name in fp_names(l) for l in libs):
                continue
            # Not found with exact case: try ignoring case (library and name).
            ci_libs = libs + [l for l in fp_by_folded.get(fp_lib.casefold(), []) if l not in libs]
            case_hit = None
            for l in ci_libs:
                matched, _ = _ci_match(fp_name, fp_names(l))
                if matched is not None:
                    case_hit = (l, matched)
                    break
            if case_hit is not None:
                issues.append(
                    _issue("warning", "footprint_case_mismatch", lib, sym["name"], _case_message(fp, case_hit[0].name, case_hit[1]), target)
                )
            elif not ci_libs:
                issues.append(
                    _issue("error", "footprint_library_not_found", lib, sym["name"], f"Footprint library '{fp_lib}' (from {fp}) is not in any accessible library", target)
                )
            else:
                issues.append(
                    _issue("error", "footprint_not_found", lib, sym["name"], f"Footprint '{fp_name}' not found in library '{fp_lib}'", target)
                )

    # Footprints: 3D models.
    unresolved_vars: dict[tuple[str, str], int] = {}
    for lib in own:
        if lib.kind != "footprint":
            continue
        broken = {e["file"] for e in datas[lib.id]["errors"]}
        for fp in datas[lib.id]["items"]:
            if f"{fp['file']}.kicad_mod" in broken:
                continue  # already reported as parse_error
            target = {"mode": "footprints", "library": lib.id, "name": fp["file"]}
            models = fp.get("models", [])
            if not models:
                issues.append(_issue("info", "footprint_no_model", lib, fp["file"], "No 3D model", target))
                continue
            for raw in models:
                if raw.startswith(L.EMBED_PREFIX):
                    if raw[len(L.EMBED_PREFIX):] in fp.get("embedded", []):
                        continue
                    issues.append(
                        _issue("error", "model_missing", lib, fp["file"], f"3D model {raw}: embedded file is missing", target)
                    )
                    continue
                res = resolver.resolve(raw, lib.project_dir)
                if res["status"] == "ok":
                    continue
                if res["status"] == "unresolved":
                    for var in res["unresolved"]:
                        unresolved_vars[(lib.id, var)] = unresolved_vars.get((lib.id, var), 0) + 1
                    continue
                reason = "outside the allowed roots" if res["status"] == "outside_roots" else "file not found"
                issues.append(_issue("error", "model_missing", lib, fp["file"], f"3D model {raw}: {reason}", target))
    for (lib_id, var), count in sorted(unresolved_vars.items()):
        lib = catalog.libraries[lib_id]
        issues.append(
            _issue("warning", "model_unresolved_var", lib, None, f"{count} 3D model reference(s) use undefined ${{{var}}}")
        )

    # Unreferenced model files in this source's 3D roots.
    if model_files:
        usage, _scope = model_usage(catalog, include_kicad=source == "kicad")
        for key, files in model_files.items():
            root = catalog.model_roots[key]
            for f in files:
                path = str((root.path / f["path"]).resolve())
                if path not in usage:
                    issues.append(
                        _issue(
                            "warning",
                            "model_unreferenced",
                            None,
                            f["path"],
                            f"3D model {f['path']} is not referenced by any footprint",
                            {"mode": "models", "modelId": f["id"], "root": key, "folder": f["folder"]},
                            source=source,
                        )
                    )

    # Duplicate names across libraries (this source vs. itself and the context).
    for kind, key_name, mode in (("symbol", "name", "symbols"), ("footprint", "file", "footprints")):
        owners: dict[str, list[CatalogLibrary]] = {}
        for lib in {l.id: l for l in [*own, *context]}.values():
            if lib.kind != kind:
                continue
            for item in datas[lib.id]["items"]:
                owners.setdefault(item[key_name], []).append(lib)
        own_ids = {l.id for l in own if l.kind == kind}
        for name, libs in owners.items():
            if len(libs) < 2:
                continue
            mine = [l for l in libs if l.id in own_ids]
            if not mine:
                continue
            first = mine[0]
            others = ", ".join(l.id for l in libs if l is not first)
            issues.append(
                _issue(
                    "info",
                    f"duplicate_{kind}",
                    first,
                    name,
                    f"'{name}' also exists in {others}",
                    {"mode": mode, "library": first.id, "name": name},
                )
            )

    if source == "project":
        issues.extend(catalog.table_issues)
    return issues


def run_checks(catalog: Catalog, sources: list[str]) -> dict[str, Any]:
    started = time.perf_counter()
    results = [check_source(catalog, s) for s in sources]
    issues: list[dict[str, Any]] = [i for r in results for i in r["issues"]]
    by_severity: dict[str, int] = {"error": 0, "warning": 0, "info": 0}
    by_kind: dict[str, int] = {}
    by_source: dict[str, int] = {}
    for issue in issues:
        by_severity[issue["severity"]] = by_severity.get(issue["severity"], 0) + 1
        by_kind[issue["kind"]] = by_kind.get(issue["kind"], 0) + 1
        by_source[issue["source"]] = by_source.get(issue["source"], 0) + 1
    severity_rank = {"error": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: (severity_rank.get(i["severity"], 3), i["kind"], i["libraryName"] or "", i["item"] or ""))
    truncated = len(issues) > MAX_ISSUES
    return {
        "sources": [{k: v for k, v in r.items() if k != "issues"} | {"issueCount": len(r["issues"])} for r in results],
        "summary": {"total": len(issues), "bySeverity": by_severity, "byKind": by_kind, "bySource": by_source},
        "issues": issues[:MAX_ISSUES],
        "truncated": truncated,
        "elapsedMs": round((time.perf_counter() - started) * 1000, 1),
    }


# --- search ---------------------------------------------------------------------


def _haystacks(kind: str, data: dict[str, Any]) -> list[str]:
    key = f"hay:{kind}:{id(data)}"
    hit = _HAY.get(key)
    if hit is not None and hit[0] is data:
        return hit[1]
    if kind == "symbol":
        hay = [
            f"{s['name']} {s.get('value', '')} {s.get('description', '')} {s.get('keywords', '')} {s.get('footprint', '')}".lower()
            for s in data["items"]
        ]
    else:
        hay = [f"{f['name']} {f.get('description', '')} {f.get('tags', '')}".lower() for f in data["items"]]
    if len(_HAY) > 4096:
        _HAY.clear()
    _HAY[key] = (data, hay)
    return hay


_HAY: dict[str, tuple[Any, list[str]]] = {}


def search(catalog: Catalog, query: str, kind: str, sources: list[str] | None = None, limit: int = 200) -> dict[str, Any]:
    started = time.perf_counter()
    tokens = [t for t in query.lower().split() if t]
    if not tokens:
        return {"query": query, "kind": kind, "results": [], "total": 0, "truncated": False, "elapsedMs": 0.0, "librariesSearched": 0}
    first = tokens[0]
    scored: list[tuple[int, str, dict[str, Any]]] = []
    searched = 0
    if kind in ("symbol", "footprint"):
        libs = catalog.libs(kind, sources)
        libs.sort(key=lambda l: (_source_order(catalog, l.source), l.name.lower()))
        for lib in libs:
            data = _symbol_data(lib) if kind == "symbol" else _footprint_data(lib)
            searched += 1
            for item, hay in zip(data["items"], _haystacks(kind, data)):
                if not all(t in hay for t in tokens):
                    continue
                name = item["name"].lower()
                score = 0 if name == first else 1 if name.startswith(first) else 2 if first in name else 3
                result = {
                    "libraryId": lib.id,
                    "library": lib.name,
                    "source": lib.source,
                    "name": item["name"] if kind == "symbol" else item["file"],
                    "description": item.get("description", ""),
                }
                if kind == "symbol":
                    result["value"] = item.get("value", "")
                    result["pinCount"] = item.get("pinCount", 0)
                else:
                    result["padCount"] = item.get("padCount", 0)
                    result["layer"] = item.get("layer", "")
                scored.append((score, item["name"].lower(), result))
    elif kind == "model":
        for root in catalog.model_roots.values():
            if not root.browsable or (sources is not None and root.source not in sources):
                continue
            searched += 1
            for f in _walk_models(root):
                hay = f["path"].lower()
                if not all(t in hay for t in tokens):
                    continue
                name = f["name"].lower()
                score = 0 if name.rsplit(".", 1)[0] == first else 1 if name.startswith(first) else 2
                scored.append((score, name, {**f, "root": root.key, "source": root.source}))
    else:
        raise ValueError(f"Unknown kind: {kind}")
    scored.sort(key=lambda x: (x[0], x[1]))
    return {
        "query": query,
        "kind": kind,
        "results": [r for _s, _n, r in scored[:limit]],
        "total": len(scored),
        "truncated": len(scored) > limit,
        "elapsedMs": round((time.perf_counter() - started) * 1000, 1),
        "librariesSearched": searched,
    }


_MODEL_ALT_EXTS = (".step", ".stp", ".wrl", ".wrz")


def _alt_ext_paths(raw: str) -> list[str]:
    stem, dot, ext = raw.rpartition(".")
    if not dot or f".{ext.lower()}" not in _MODEL_ALT_EXTS:
        return []
    return [stem + alt for alt in _MODEL_ALT_EXTS if alt != f".{ext.lower()}"]


def _resolve_with_fallbacks(
    catalog: Catalog, raw: str, variables: dict[str, str], project_dir: Path | None
) -> tuple[dict[str, Any], bool]:
    """Resolve ``raw``; on failure try sibling extensions, then path tails.

    Path tails cover boards saved on another machine (``C:/Users/.../packages3d/X.step``)
    and unknown variables (``${MY_3D}/Pkg.3dshapes/X.wrl``): the last one to three
    components are looked up below the browsable 3D roots.
    """
    res = _resolve_model_path(catalog, raw, variables, project_dir)
    if res["status"] in ("ok", "embedded") or raw.startswith(L.EMBED_PREFIX):
        return res, False
    for alt in _alt_ext_paths(raw):
        alt_res = _resolve_model_path(catalog, alt, variables, project_dir)
        if alt_res["status"] == "ok":
            return alt_res, True
    parts = [p for p in raw.replace("\\", "/").split("/") if p and not p.startswith("${") and not p.endswith(":")]
    browsable = [r.path for r in catalog.model_roots.values() if r.browsable]
    for n in range(min(3, len(parts)), 0, -1):
        tail = "/".join(parts[-n:])
        for cand_raw in (tail, *_alt_ext_paths(tail)):
            for root in browsable:
                cand = root / cand_raw
                try:
                    if L.path_within(cand, catalog.allowed) and cand.is_file():
                        return {"status": "ok", "unresolved": [], "path": cand.resolve()}, True
                except OSError:
                    continue
    return res, False


def _models_by_name(catalog: Catalog) -> dict[str, Path]:
    """Case-folded file name -> model path over the browsable 3D roots."""
    out: dict[str, Path] = {}
    for root in catalog.model_roots.values():
        if not root.browsable:
            continue
        for f in _walk_models(root):
            out.setdefault(f["name"].casefold(), root.path / f["path"])
    return out


def resolve_board_models(catalog: Catalog, footprints: list[dict[str, Any]], project_dir: Path | None) -> dict[str, Any]:
    """Resolve every distinct 3D model path referenced by a board's footprints.

    When the referenced file is missing but a sibling with another 3D extension
    exists (``.wrl`` referenced, only ``.step`` shipped, or the reverse) the
    sibling is used and flagged ``substituted``.
    """
    variables = L.library_variables(catalog.roots, project_dir)
    out: dict[str, dict[str, Any]] = {}
    by_name: dict[str, Path] | None = None
    for fp in footprints:
        for ref in fp.get("models") or []:
            raw = ref.get("path") or ""
            if not raw or raw in out:
                continue
            res, substituted = _resolve_with_fallbacks(catalog, raw, variables, project_dir)
            if res["status"] != "ok" and raw.startswith(L.EMBED_PREFIX):
                # KiCad keeps only the name/checksum of library-embedded models
                # in the board: look the file up by name in the 3D libraries.
                if by_name is None:
                    by_name = _models_by_name(catalog)
                found = by_name.get(raw[len(L.EMBED_PREFIX):].casefold())
                if found is not None:
                    res, substituted = {"status": "ok", "unresolved": [], "path": found}, True
            stock_rel = stock3d.stock_relpath(raw) if res["status"] != "ok" else None
            if stock_rel and stock3d.enabled():
                out[raw] = {"status": "ok", "modelId": f"{STOCK_KEY}:{stock_rel}", "format": model_format(stock_rel), "remote": True}
                continue
            path: Path | None = res["path"]
            model_id = model_id_for(catalog, path) if path is not None else None
            entry: dict[str, Any] = {
                "status": "ok" if model_id else ("outside_roots" if path is not None else res["status"]),
                "modelId": model_id,
                "format": model_format(path) if path is not None else model_format(raw),
            }
            if res.get("unresolved"):
                entry["unresolved"] = res["unresolved"]
            if substituted:
                entry["substituted"] = True
            out[raw] = entry
    return {"models": out}
