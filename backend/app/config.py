"""Runtime configuration."""

from __future__ import annotations

import os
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
    return Settings(
        roots=roots,
        host=os.environ.get("VIEWER_HOST", "0.0.0.0"),
        port=int(os.environ.get("VIEWER_PORT", "8000")),
        watch=os.environ.get("VIEWER_WATCH", "1") not in ("0", "false", "no"),
        internal_dir=internal_dir,
    )
