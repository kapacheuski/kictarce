"""Import KiCad projects from Git repositories or ZIP uploads into the internal folder."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

from .gitutil import allowed_schemes, git_command, git_env, last_line
from .service import MAX_SCAN_DEPTH, SKIP_DIRS, ProjectManager

MAX_ZIP_FILES = 20_000
MAX_ZIP_UNCOMPRESSED_BYTES = 1_000_000_000
MAX_UPLOAD_BYTES = 512 * 1024 * 1024
GIT_TIMEOUT_SECONDS = 180
# Archive members whose path contains one of these components are dropped on
# import: a ZIP must never be able to plant git metadata (``.git/config`` with
# ``core.fsmonitor`` etc.) that the server could later execute.
ZIP_STRIPPED_COMPONENTS = {".git", ".gitmodules"}


class ImportConflictError(Exception):
    """Target folder already exists."""


class ImportValidationError(Exception):
    """User-supplied import data is invalid."""


def sanitize_folder_name(raw: str | None) -> str:
    value = (raw or "").strip()
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", value)
    value = value.strip("._-")
    if len(value) > 80:
        value = value[:80].rstrip("._-")
    if not value or value in (".", ".."):
        raise ImportValidationError("Folder name is empty or invalid after sanitization")
    return value


def validate_git_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise ImportValidationError("Repository URL is required")
    if len(url) > 2000 or any(ch.isspace() for ch in url) or url.startswith("-"):
        raise ImportValidationError("Invalid repository URL")
    schemes = allowed_schemes()
    if "://" in url:
        parsed = urlparse(url)
        if parsed.scheme not in schemes:
            raise ImportValidationError(
                "Unsupported repository URL scheme (use https:// or ssh://)"
            )
        if parsed.scheme != "file" and not parsed.netloc:
            raise ImportValidationError("Repository URL is missing a host")
        if parsed.scheme == "file" and not parsed.path:
            raise ImportValidationError("Local repository URL is missing a path")
        if parsed.username and parsed.scheme != "ssh" or parsed.password:
            raise ImportValidationError(
                "Do not embed credentials in the repository URL; configure a GitHub token or GitHub App instead"
            )
        return url
    if "::" in url:
        raise ImportValidationError("Unsupported repository URL")
    # SCP-style SSH URL: git@github.com:user/repo.git
    if re.match(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:[^:].*$", url):
        return url
    raise ImportValidationError("Use an https://, ssh:// or git@host:path repository URL")


def validate_git_branch(branch: str | None) -> str | None:
    if branch is None:
        return None
    branch = branch.strip()
    if not branch:
        return None
    if branch.startswith("-") or not re.match(r"^[A-Za-z0-9._/-]+$", branch):
        raise ImportValidationError("Invalid branch name")
    return branch


def _redact_url(url: str) -> str:
    return re.sub(r"://([^/@]+)@", "://***@", url)


def _folder_from_git_url(url: str) -> str:
    cleaned = url.rstrip("/")
    tail = re.split(r"[/:]", cleaned)[-1]
    if tail.endswith(".git"):
        tail = tail[:-4]
    return sanitize_folder_name(tail or "project")


def _is_kicad_project_dir(directory: Path) -> bool:
    try:
        return any(directory.glob("*.kicad_pro")) or any(directory.glob("*.kicad_sch"))
    except OSError:
        return False


def find_project_subdirs(root: Path, include_root: bool = True) -> list[Path]:
    """Return KiCad project directories relative to root (or ['.'])."""
    if include_root and _is_kicad_project_dir(root):
        return [Path(".")]
    found: list[Path] = []
    base_depth = len(root.parts)
    for dirpath, dirnames, _filenames in os.walk(root):
        current = Path(dirpath)
        depth = len(current.parts) - base_depth
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        if depth >= MAX_SCAN_DEPTH:
            dirnames[:] = []
            continue
        if current == root:
            continue
        if _is_kicad_project_dir(current):
            found.append(current.relative_to(root))
            dirnames[:] = []
    return found


def _project_ids(folder_name: str, rels: list[Path]) -> list[str]:
    ids: list[str] = []
    for rel in rels:
        posix = rel.as_posix()
        pid = folder_name if posix in ("", ".") else f"{folder_name}/{posix}"
        if pid not in ids:
            ids.append(pid)
    return sorted(ids)


def _ensure_internal_dir(internal_dir: Path) -> None:
    try:
        internal_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ImportValidationError(f"Internal projects directory is not writable: {exc}") from exc


def import_git_project(
    url: str,
    branch: str | None,
    folder: str | None,
    internal_dir: Path,
    manager: ProjectManager,
    extra_env: dict[str, str] | None = None,
) -> dict[str, object]:
    url = validate_git_url(url)
    branch = validate_git_branch(branch)
    folder_name = sanitize_folder_name(folder) if folder and folder.strip() else _folder_from_git_url(url)
    _ensure_internal_dir(internal_dir)
    dest = internal_dir / folder_name
    if dest.exists():
        raise ImportConflictError(f"A folder named '{folder_name}' already exists in the internal projects folder")

    tmp = internal_dir / f".kicad-import-git-{uuid.uuid4().hex[:10]}"
    cmd = git_command(["clone", "--depth", "1", "--single-branch", "--no-recurse-submodules"])
    if branch:
        cmd.extend(["--branch", branch])
    cmd.extend(["--", url, str(tmp)])
    env = git_env(extra_env)
    try:
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=GIT_TIMEOUT_SECONDS,
                env=env,
                check=False,
            )
        except FileNotFoundError as exc:
            raise ImportValidationError("git is not installed on the server") from exc
        except subprocess.TimeoutExpired as exc:
            raise ImportValidationError("Git clone timed out") from exc
        if result.returncode != 0:
            detail = _redact_url(last_line(result.stderr or result.stdout or ""))
            raise ImportValidationError(f"Git clone failed: {detail[:300]}")
        if not tmp.is_dir():
            raise ImportValidationError("Git clone did not create a project directory")
        rels = find_project_subdirs(tmp)
        if not rels:
            raise ImportValidationError("No KiCad project (.kicad_pro or .kicad_sch) found in repository")
        if dest.exists():
            raise ImportConflictError(f"A folder named '{folder_name}' already exists in the internal projects folder")
        os.replace(tmp, dest)
        manager.rescan()
        return {"folder": folder_name, "projects": _project_ids(folder_name, rels)}
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)


def import_uploaded_zip(
    zip_path: Path,
    filename: str,
    folder: str | None,
    internal_dir: Path,
    manager: ProjectManager,
) -> dict[str, object]:
    _ensure_internal_dir(internal_dir)
    tmp = internal_dir / f".kicad-import-zip-{uuid.uuid4().hex[:10]}"
    tmp.mkdir(parents=True, exist_ok=False)
    try:
        try:
            is_zip = zipfile.is_zipfile(zip_path)
        except OSError:
            is_zip = False
        if not is_zip:
            raise ImportValidationError("Uploaded file is not a valid ZIP archive")
        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_FILES:
                raise ImportValidationError("ZIP archive contains too many files")
            total_size = sum(max(0, info.file_size) for info in infos)
            if total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ImportValidationError("ZIP archive is too large when extracted")
            tmp_resolved = tmp.resolve()
            for info in infos:
                name = info.filename.replace("\\", "/")
                if not name:
                    continue
                if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                    raise ImportValidationError("ZIP archive contains an absolute path")
                parts = [p for p in PurePosixPath(name).parts if p not in ("", ".")]
                if not parts or any(part == ".." for part in parts):
                    raise ImportValidationError("ZIP archive contains an unsafe path")
                if parts[0] == "__MACOSX" or parts[-1] == ".DS_Store":
                    continue
                if any(part.lower() in ZIP_STRIPPED_COMPONENTS for part in parts):
                    # Never extract git metadata from uploads (see ZIP_STRIPPED_COMPONENTS).
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    raise ImportValidationError("ZIP archive contains a symbolic link")
                target = tmp.joinpath(*parts)
                try:
                    target.resolve().relative_to(tmp_resolved)
                except ValueError as exc:
                    raise ImportValidationError("ZIP archive contains an unsafe path") from exc
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)

        entries = [p for p in tmp.iterdir() if p.name not in ("__MACOSX", ".DS_Store")]
        single_dir = len(entries) == 1 and entries[0].is_dir()
        content_root = entries[0] if single_dir else tmp
        rels = find_project_subdirs(content_root)
        if not rels:
            raise ImportValidationError("No KiCad project (.kicad_pro or .kicad_sch) found in archive")
        raw_name = folder.strip() if folder and folder.strip() else (content_root.name if single_dir else Path(filename or "project").stem)
        folder_name = sanitize_folder_name(raw_name)
        dest = internal_dir / folder_name
        if dest.exists():
            raise ImportConflictError(f"A folder named '{folder_name}' already exists in the internal projects folder")

        if single_dir:
            os.replace(entries[0], dest)
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            os.replace(tmp, dest)
        manager.rescan()
        return {"folder": folder_name, "projects": _project_ids(folder_name, rels)}
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
