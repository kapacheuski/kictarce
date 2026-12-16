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


def load_settings() -> Settings:
    raw = os.environ.get("VIEWER_ROOTS", "").strip()
    if raw:
        parts = [p.strip() for p in raw.replace(",", os.pathsep).split(os.pathsep) if p.strip()]
        roots = [Path(p).expanduser().resolve() for p in parts]
    else:
        roots = [Path.cwd().resolve()]
    return Settings(
        roots=roots,
        host=os.environ.get("VIEWER_HOST", "0.0.0.0"),
        port=int(os.environ.get("VIEWER_PORT", "8000")),
        watch=os.environ.get("VIEWER_WATCH", "1") not in ("0", "false", "no"),
    )
