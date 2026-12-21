"""Hardened helpers for running git subprocesses.

Every git invocation made by KicTarce goes through :func:`git_command` /
:func:`git_env` so that:

* configuration cannot execute programs through ``core.fsmonitor``, hooks or
  ``core.sshCommand``. Credential helpers are disabled when KicTarce sends its
  own GitHub credentials; otherwise the server user's own helpers (e.g.
  ``gh auth git-credential`` in ``~/.gitconfig``) are kept. Only repositories
  KicTarce cloned itself are synced, so their local config is trusted,
* only the https and ssh transports are allowed (``file://``, ``ext::`` and
  friends are refused unless ``KICTARCE_GIT_ALLOW_FILE=1`` enables local
  ``file://`` remotes, which is meant for tests and local experiments),
* the subprocess gets a minimal environment, so server secrets such as
  ``KICTARCE_GITHUB_TOKEN`` or the GitHub App private key never reach git or
  any program git might start.
"""

from __future__ import annotations

import os

# Environment variables passed through to git. Everything else is dropped.
_PASSTHROUGH_ENV = (
    "PATH",
    "HOME",
    "XDG_CONFIG_HOME",
    "GH_CONFIG_DIR",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "TMPDIR",
    "SSH_AUTH_SOCK",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "GIT_SSL_CAINFO",
    "HTTPS_PROXY",
    "https_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "NO_PROXY",
    "no_proxy",
)


def file_protocol_allowed() -> bool:
    return os.environ.get("KICTARCE_GIT_ALLOW_FILE", "").strip().lower() in ("1", "true", "yes", "on")


def allowed_schemes() -> set[str]:
    schemes = {"https", "ssh"}
    if file_protocol_allowed():
        schemes.add("file")
    return schemes


def hardening_args(keep_credential_helpers: bool = False) -> list[str]:
    """``-c`` options placed before the git sub-command."""
    args = [
        "-c", "core.fsmonitor=",
        "-c", "core.hooksPath=/dev/null",
    ]
    if not keep_credential_helpers:
        args += ["-c", "credential.helper="]
    args += [
        "-c", "core.sshCommand=ssh -o BatchMode=yes",
        "-c", "protocol.allow=never",
        "-c", "protocol.https.allow=always",
        "-c", "protocol.ssh.allow=always",
        "-c", "submodule.recurse=false",
    ]
    if file_protocol_allowed():
        args += ["-c", "protocol.file.allow=always"]
    return args


def git_command(args: list[str], keep_credential_helpers: bool = False) -> list[str]:
    return ["git", *hardening_args(keep_credential_helpers), *args]


def git_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {key: os.environ[key] for key in _PASSTHROUGH_ENV if key in os.environ}
    env.setdefault("PATH", os.defpath)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    env["GIT_ASKPASS"] = "/bin/false"
    env["SSH_ASKPASS"] = "/bin/false"
    env["GIT_PROTOCOL_FROM_USER"] = "0"
    if extra:
        env.update(extra)
    return env


def last_line(text: str, default: str = "unknown git error") -> str:
    """Last non-empty line of git output (safe on empty output)."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else default
