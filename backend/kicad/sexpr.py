"""Minimal, tolerant S-expression reader for KiCad files.

KiCad files are large; this module avoids building per-token objects and keeps
the parsed tree as plain Python lists/strings so it is fast and easy to
inspect. Quoted strings are unescaped; atoms and strings are both `str`.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Iterator

# Same token language as r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()]+', with the quoted
# string written as an unrolled loop (measurably faster on large boards).
_TOKEN_RE = re.compile(r'[()]|"[^"\\]*(?:\\.[^"\\]*)*"|[^\s()]+')


@dataclass
class ParseError(ValueError):
    message: str
    line: int
    column: int
    position: int

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"{self.message} at line {self.line}, column {self.column}"


_ESCAPE_RE = re.compile(r"\\(.)", re.S)
_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}


def _escape_sub(match: re.Match) -> str:
    c = match.group(1)
    return _ESCAPES.get(c, c)


def _unescape(raw: str) -> str:
    inner = raw[1:-1]
    if "\\" not in inner:
        return inner
    return _ESCAPE_RE.sub(_escape_sub, inner)


def _line_col(text: str, pos: int) -> tuple[int, int]:
    line = text.count("\n", 0, pos) + 1
    last_nl = text.rfind("\n", 0, pos)
    return line, pos - last_nl


def _raise_unexpected_close(text: str) -> None:
    """Locate the first unbalanced ')' (slow path, only on malformed input)."""
    depth = 0
    for match in _TOKEN_RE.finditer(text):
        token = match.group(0)
        if token == "(":
            depth += 1
        elif token == ")":
            if depth == 0:
                line, col = _line_col(text, match.start())
                raise ParseError("Unexpected closing parenthesis", line, col, match.start())
            depth -= 1
    raise ParseError("Unexpected closing parenthesis", 1, 1, 0)  # pragma: no cover


def parse(text: str) -> list:
    """Parse a KiCad document and return the top-level nodes.

    A normal KiCad file has one root node, so the result is a list of length 1.
    """
    stack: list = []
    roots: list = []
    cur: list | None = None
    push = stack.append
    pop = stack.pop
    unescape = _unescape
    for token in _TOKEN_RE.findall(text):
        c = token[0]
        if c == "(":
            node: list = []
            if cur is not None:
                cur.append(node)
            else:
                roots.append(node)
            push(cur)
            cur = node
        elif c == ")":
            if cur is None:
                _raise_unexpected_close(text)
            cur = pop()
        elif cur is not None:
            cur.append(unescape(token) if c == '"' else token)
    if cur is not None:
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
    if name is None:
        return [x for x in node[1:] if type(x) is list and x and isinstance(x[0], str)]
    # x[0] == name (a str) already implies x[0] is a string.
    return [x for x in node[1:] if type(x) is list and x and x[0] == name]


def child(node: list, name: str) -> list | None:
    for x in node[1:]:
        if type(x) is list and x and x[0] == name:
            return x
    return None


def child_all(node: list, name: str) -> list[list]:
    return [x for x in node[1:] if type(x) is list and x and x[0] == name]


def atom(node: list | None, index: int = 1, default: str | None = None) -> str | None:
    if not node or len(node) <= index:
        return default
    value = node[index]
    return value if isinstance(value, str) else default


# Nodes whose leading atoms are user text (name/value/text); a bare flag word
# is only recognised after them so a text literally equal to "hide" does not
# count as the flag.
_TEXT_NODES = frozenset(
    {
        "property", "fp_text", "gr_text", "text", "label", "global_label", "hierarchical_label",
        "fp_text_box", "gr_text_box", "text_box", "name", "number",
    }
)


def has_bare_atom(node: list | None, name: str) -> bool:
    """True when `name` appears as a bare atom in `node` (KiCad <= 8 style flags).

    KiCad 7/8 write some flags as bare keywords, e.g. ``(effects (font ...) hide)``,
    ``(pin_numbers hide)`` or ``(fp_text value "X" (at 0 0) hide ...)``; KiCad 9+
    writes ``(hide yes)``.
    """
    if not node:
        return False
    start = 3 if node[0] in _TEXT_NODES else 1
    for item in node[start:]:
        if item == name:
            return True
    return False


def has_flag(node: list, name: str) -> bool:
    """Return True when a KiCad yes/no style child flag is enabled.

    Supports both ``(name yes)`` / ``(name)`` children and a bare ``name`` atom.
    """
    c = child(node, name)
    if c is None:
        return has_bare_atom(node, name)
    if len(c) == 1:
        return True
    return (atom(c, 1, "") or "").lower() in ("yes", "true", "1")


def flag_value(node: list, name: str, default: bool = False) -> bool:
    c = child(node, name)
    if c is None:
        if has_bare_atom(node, name):
            return True
        return default
    if len(c) == 1:
        return True
    v = (atom(c, 1, "") or "").lower()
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


def arc_points(
    start: tuple[float, float],
    mid: tuple[float, float],
    end: tuple[float, float],
    segments: int = 16,
) -> list[tuple[float, float]]:
    """Sample a KiCad 3-point arc into polyline points."""
    x1, y1 = start
    x2, y2 = mid
    x3, y3 = end
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return [start, end]
    ux = (
        (x1 * x1 + y1 * y1) * (y2 - y3)
        + (x2 * x2 + y2 * y2) * (y3 - y1)
        + (x3 * x3 + y3 * y3) * (y1 - y2)
    ) / d
    uy = (
        (x1 * x1 + y1 * y1) * (x3 - x2)
        + (x2 * x2 + y2 * y2) * (x1 - x3)
        + (x3 * x3 + y3 * y3) * (x2 - x1)
    ) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1 = math.atan2(y1 - uy, x1 - ux)
    a2 = math.atan2(y2 - uy, x2 - ux)
    a3 = math.atan2(y3 - uy, x3 - ux)

    def norm(a: float) -> float:
        while a < 0:
            a += 2 * math.pi
        while a >= 2 * math.pi:
            a -= 2 * math.pi
        return a

    # Determine direction so the sweep passes through the mid point.
    ccw_2 = norm(a2 - a1)
    ccw_3 = norm(a3 - a1)
    clockwise = ccw_2 > ccw_3 and ccw_3 > 0
    if clockwise:
        sweep = -(2 * math.pi - ccw_3)
    else:
        sweep = ccw_3
    pts: list[tuple[float, float]] = []
    for i in range(segments + 1):
        a = a1 + sweep * i / segments
        pts.append((ux + r * math.cos(a), uy + r * math.sin(a)))
    return pts


def pts_points(pts: list | None) -> list[tuple[float, float]]:
    """Points of a ``(pts ...)`` node; ``(arc (start)(mid)(end))`` entries are sampled."""
    if not pts:
        return []
    out: list[tuple[float, float]] = []
    for p in pts[1:]:
        if not isinstance(p, list) or not p:
            continue
        k = p[0]
        if k == "xy":
            try:
                out.append((float(p[1]), float(p[2])))
            except (IndexError, TypeError, ValueError):
                out.append(xy(p))
        elif k == "arc":
            sampled = arc_points(xy(child(p, "start")), xy(child(p, "mid")), xy(child(p, "end")))
            if out and sampled and abs(out[-1][0] - sampled[0][0]) < 1e-9 and abs(out[-1][1] - sampled[0][1]) < 1e-9:
                sampled = sampled[1:]
            out.extend(sampled)
    return out


def points_from_pts(node: list | None) -> list[tuple[float, float]]:
    if not node:
        return []
    return pts_points(child(node, "pts"))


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
