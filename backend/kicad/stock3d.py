"""On-demand KiCad stock 3D models.

Boards reference stock models as ``${KICADn_3DMODEL_DIR}/<Lib>.3dshapes/<file>``.
When the server has no local copy of the KiCad 3D library (several GB), the
files actually used are downloaded from KiCad's official library repository
and cached on disk.

Configuration (environment):
  KICTARCE_STOCK_3D_URL    base URL of the raw repository files; "off" disables.
  KICTARCE_STOCK_3D_CACHE  cache directory (default: <data>/cache/kicad-3d).
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

logger = logging.getLogger(__name__)

DEFAULT_URL = "https://gitlab.com/kicad/libraries/kicad-packages3D/-/raw/master/"
MODEL_EXTS = (".step", ".stp", ".wrl", ".wrz")
MAX_BYTES = 80 * 1024 * 1024
NEGATIVE_TTL = 3600.0

_STOCK_PREFIX = re.compile(r"^(?:\$\{KICAD\d*_3DMODEL_DIR\}|\$\(KICAD\d*_3DMODEL_DIR\)|\$\{KISYS3DMOD\}|\$\(KISYS3DMOD\))[/\\]+")
_SAFE_PART = re.compile(r"^[A-Za-z0-9_.,+()\-# ]+$")

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
_missing: dict[str, float] = {}


def base_url() -> str | None:
    raw = os.environ.get("KICTARCE_STOCK_3D_URL")
    if raw is None:
        return DEFAULT_URL
    raw = raw.strip()
    if not raw or raw.lower() in ("off", "0", "false", "no", "none"):
        return None
    return raw if raw.endswith("/") else raw + "/"


def enabled() -> bool:
    return base_url() is not None


def cache_dir() -> Path:
    explicit = os.environ.get("KICTARCE_STOCK_3D_CACHE")
    if explicit:
        return Path(explicit).expanduser()
    internal = os.environ.get("KICTARCE_INTERNAL_DIR")
    base = Path(internal).expanduser().parent if internal else Path.cwd() / "data"
    return base / "cache" / "kicad-3d"


def stock_relpath(raw: str) -> str | None:
    """``Pkg.3dshapes/file.step`` for a stock-library model reference, else None."""
    m = _STOCK_PREFIX.match(raw or "")
    if not m:
        return None
    rel = raw[m.end():].replace("\\", "/")
    return rel if valid_relpath(rel) else None


def valid_relpath(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    if len(parts) != 2 or not parts[0].endswith(".3dshapes"):
        return False
    if not rel.lower().endswith(MODEL_EXTS):
        return False
    return all(p not in ("", ".", "..") and _SAFE_PART.match(p) for p in parts)


def _lock_for(rel: str) -> threading.Lock:
    with _locks_guard:
        lock = _locks.get(rel)
        if lock is None:
            lock = _locks[rel] = threading.Lock()
        return lock


def fetch(rel: str) -> Path:
    """Local path of a stock model, downloading it on first use.

    Raises PermissionError for invalid paths, FileNotFoundError when the model
    is unavailable (disabled, not in the repository, or download failed).
    """
    if not valid_relpath(rel):
        raise PermissionError(rel)
    root = cache_dir()
    target = root.joinpath(*PurePosixPath(rel).parts)
    if target.is_file():
        return target
    url = base_url()
    if url is None:
        raise FileNotFoundError(rel)
    with _lock_for(rel):
        if target.is_file():
            return target
        failed = _missing.get(rel)
        if failed is not None and time.monotonic() - failed < NEGATIVE_TTL:
            raise FileNotFoundError(rel)
        full_url = url + "/".join(urllib.parse.quote(p) for p in PurePosixPath(rel).parts)
        try:
            req = urllib.request.Request(full_url, headers={"User-Agent": "KicTrace"})
            with urllib.request.urlopen(req, timeout=60) as res:
                data = res.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                _missing[rel] = time.monotonic()
            logger.info("Stock 3D model %s unavailable: HTTP %s", rel, exc.code)
            raise FileNotFoundError(rel) from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            logger.warning("Stock 3D model %s download failed: %s", rel, exc)
            raise FileNotFoundError(rel) from exc
        if len(data) > MAX_BYTES or not data:
            _missing[rel] = time.monotonic()
            raise FileNotFoundError(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
        logger.info("Cached stock 3D model %s (%d bytes)", rel, len(data))
        return target
