from pathlib import Path

import pytest

from kicad import sexpr as sx


def test_parse_nested_and_quoted_strings():
    root = sx.parse_one('(kicad_sch (title "Hello \\"world\\"") (flag yes) (nested (a 1) (b 2)))')
    assert root[0] == "kicad_sch"
    assert sx.atom(sx.child(root, "title"), 1) == 'Hello "world"'
    assert sx.flag_value(root, "flag") is True
    nested = sx.child(root, "nested")
    assert [sx.atom(x, 1) for x in sx.children(nested)] == ["1", "2"]


def test_parse_unclosed_reports_line_and_column():
    with pytest.raises(sx.ParseError) as exc:
        sx.parse("(kicad_sch\n  (paper \"A4\")\n")
    assert "line 3" in str(exc.value)


def test_prop_map_and_points():
    node = sx.parse_one('(node (property "Reference" "R1") (property "Value" "1k") (pts (xy 1 2) (xy 3.5 -4)))')
    assert sx.prop_map(node) == {"Reference": "R1", "Value": "1k"}
    assert sx.points_from_pts(node) == [(1.0, 2.0), (3.5, -4.0)]


def test_minimal_fixture_parses():
    fixture = Path(__file__).resolve().parents[2] / "fixtures" / "minimal" / "minimal.kicad_sch"
    root = sx.parse_one(fixture.read_text())
    assert root[0] == "kicad_sch"
    assert len(sx.children(root, "symbol")) == 3
    assert len(sx.children(root, "wire")) == 5
