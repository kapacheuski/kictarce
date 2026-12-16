"""Minimal, tolerant S-expression reader for KiCad files.

KiCad files are large; this module avoids building per-token objects and keeps
the parsed tree as plain Python lists/strings so it is fast and easy to
inspect. Quoted strings are unescaped; atoms and strings are both `str`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterator

_TOKEN_RE = re.compile(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()]+')


@dataclass
class ParseError(ValueError):
    message: str
    line: int
    column: int
    position: int

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"{self.message} at line {self.line}, column {self.column}"


def _unescape(raw: str) -> str:
    inner = raw[1:-1]
    if "\\" not in inner:
        return inner
    out: list[str] = []
    i = 0
    while i < len(inner):
        c = inner[i]
        if c == "\\" and i + 1 < len(inner):
            nxt = inner[i + 1]
            mapping = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
            out.append(mapping.get(nxt, nxt))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _line_col(text: str, pos: int) -> tuple[int, int]:
    line = text.count("\n", 0, pos) + 1
    last_nl = text.rfind("\n", 0, pos)
    return line, pos - last_nl


def parse(text: str) -> list:
    """Parse a KiCad document and return the top-level nodes.

    A normal KiCad file has one root node, so the result is a list of length 1.
    """
    stack: list[list] = []
    roots: list = []
    for match in _TOKEN_RE.finditer(text):
        token = match.group(0)
        if token == "(":
            node: list = []
            stack.append(node)
        elif token == ")":
            if not stack:
                line, col = _line_col(text, match.start())
                raise ParseError("Unexpected closing parenthesis", line, col, match.start())
            node = stack.pop()
            if stack:
                stack[-1].append(node)
            else:
                roots.append(node)
        else:
            if not stack:
                continue
            if token.startswith('"'):
                stack[-1].append(_unescape(token))
            else:
                stack[-1].append(token)
    if stack:
        line, col = _line_col(text, len(text))
        raise ParseError("Unclosed parenthesis", line, col, len(text))
    return roots


def parse_one(text: str) -> list:
    roots = parse(text)
    if not roots:
        raise ParseError("Empty file", 1, 1, 0)
    return roots[0]


# --- tree helpers ---------------------------------------------------------


def is_node(value: object) -> bool:
    return isinstance(value, list) and bool(value) and isinstance(value[0], str)


def key(node: list) -> str:
    return node[0] if node else ""


def children(node: list, name: str | None = None) -> list[list]:
    out = [x for x in node[1:] if is_node(x) and (name is None or x[0] == name)]
    return out


def child(node: list, name: str) -> list | None:
    for x in node[1:]:
        if is_node(x) and x[0] == name:
            return x
    return None


def child_all(node: list, name: str) -> list[list]:
    return [x for x in node[1:] if is_node(x) and x[0] == name]


def atom(node: list | None, index: int = 1, default: str | None = None) -> str | None:
    if not node or len(node) <= index:
        return default
    value = node[index]
    return value if isinstance(value, str) else default


def has_flag(node: list, name: str) -> bool:
    """Return True when a KiCad yes/no style child flag is enabled."""
    c = child(node, name)
    if c is None:
        return False
    if len(c) == 1:
        return True
    return atom(c, 1, "").lower() in ("yes", "true", "1")


def flag_value(node: list, name: str, default: bool = False) -> bool:
    c = child(node, name)
    if c is None:
        return default
    if len(c) == 1:
        return True
    v = atom(c, 1, "").lower()
    if v in ("yes", "true", "1"):
        return True
    if v in ("no", "false", "0"):
        return False
    return default


def to_float(value: str | None, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def xy(node: list | None, default: tuple[float, float] = (0.0, 0.0)) -> tuple[float, float]:
    if not node:
        return default
    if len(node) >= 3:
        return to_float(atom(node, 1)), to_float(atom(node, 2))
    return default


def points_from_pts(node: list | None) -> list[tuple[float, float]]:
    if not node:
        return []
    pts = child(node, "pts")
    if not pts:
        return []
    return [xy(p) for p in children(pts, "xy")]


def prop_map(node: list) -> dict[str, str]:
    props: dict[str, str] = {}
    for p in children(node, "property"):
        name = atom(p, 1)
        value = atom(p, 2, "")
        if name:
            props[name] = value or ""
    return props


def iter_nodes(node: list, name: str) -> Iterator[list]:
    """Recursively yield all nodes with the given key."""
    for item in node[1:]:
        if is_node(item):
            if item[0] == name:
                yield item
            yield from iter_nodes(item, name)
