"""Connectivity: bus semantics, KiCad net naming and the segment grid index."""

from __future__ import annotations

import itertools
import random
import time
from pathlib import Path

from kicad.connectivity import (
    InstanceRef,
    _point_on_segment,
    _SegmentGrid,
    build_connectivity,
    parse_bus_label,
)
from kicad.schematic import (
    LabelItem,
    LibPin,
    LibSubSymbol,
    LibSymbol,
    PlacedSymbol,
    SheetBlock,
    SheetFileData,
    SheetPin,
    WireItem,
)

_ids = itertools.count(1)


def _uid(prefix: str = "u") -> str:
    return f"{prefix}-{next(_ids)}"


def _lib(
    name: str, pins: list[tuple[str, str, str, bool]], power: bool = False, units: int = 1, stacked: bool = False
) -> LibSymbol:
    """pins: (number, name, electrical type, hidden).

    Pin i sits at library (10 * i, 0), i.e. 10 mm right of the previous one;
    with `stacked` all pins sit at the symbol origin.
    """
    subs = [
        LibSubSymbol(
            unit=u,
            body_style=1,
            pins=[
                LibPin(
                    number=n, name=nm, kind=k, x=0.0 if stacked else 10.0 * i, y=0.0, angle=0.0, length=2.54, hidden=h
                )
                for i, (n, nm, k, h) in enumerate(pins)
            ],
        )
        for u in range(1, units + 1)
    ]
    return LibSymbol(name=name, power_global=power, sub_symbols=subs)


def _sym(lib_id: str, ref: str, x: float, y: float, value: str = "", unit: int = 1) -> PlacedSymbol:
    return PlacedSymbol(
        uuid=_uid("sym"),
        lib_id=lib_id,
        x=x,
        y=y,
        angle=0.0,
        mirror=None,
        unit=unit,
        body_style=1,
        dnp=False,
        in_bom=True,
        on_board=True,
        properties={"Reference": {"value": ref}, "Value": {"value": value or ref}},
        instances={},
        raw=[],
    )


def _wire(*pts: tuple[float, float], kind: str = "wire") -> WireItem:
    return WireItem(uuid=_uid("w"), kind=kind, points=list(pts), width=0.0, stroke_type="default")


def _label(text: str, x: float, y: float, kind: str = "local") -> LabelItem:
    return LabelItem(
        uuid=_uid("l"), kind=kind, text=text, x=x, y=y, angle=0.0, shape="", font_size=1.27, justify="", hidden=False
    )


def _sheet(
    symbols=(), wires=(), labels=(), sheets=(), junctions=(), libs=None, aliases=None
) -> SheetFileData:
    data = SheetFileData(
        path=Path("x.kicad_sch"),
        uuid=_uid("sheet"),
        paper="A4",
        paper_size=(297.0, 210.0),
        title_block={},
        lib_symbols=dict(libs or {}),
        symbols=list(symbols),
        wires=list(wires),
        junctions=list(junctions),
        labels=list(labels),
        sheets=list(sheets),
        no_connects=[],
        texts=[],
        polylines=[],
        raw=[],
    )
    if aliases is not None:
        data.bus_aliases = aliases  # type: ignore[attr-defined]
    return data


def _block(name: str, pins: list[tuple[str, float, float]]) -> SheetBlock:
    return SheetBlock(
        uuid=_uid("blk"),
        name=name,
        file=f"{name}.kicad_sch",
        x=0.0,
        y=0.0,
        width=10.0,
        height=10.0,
        stroke_width=0.0,
        fill_color=None,
        pins=[SheetPin(name=n, kind="bidirectional", x=x, y=y, angle=0.0, uuid=_uid("sp")) for n, x, y in pins],
    )


def _project(root: SheetFileData, children: list[tuple[SheetBlock, SheetFileData]] = ()):
    instances = {"/": InstanceRef(id="/", path="/", name="root", path_names=[], data=root)}
    order = ["/"]
    for block, data in children:
        iid = f"/{block.uuid}"
        instances[iid] = InstanceRef(
            id=iid, path=iid, name=block.name, path_names=[block.name], data=data, parent_id="/", sheet_uuid=block.uuid
        )
        instances["/"].children.append(iid)
        order.append(iid)
    return build_connectivity(instances, order)


def _pin_nets(conn) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    for iid, info in conn["instance_items"].items():
        for sym_uuid, ref in info["symbol_refs"].items():
            for number, (_nid, name) in conn["instance_nets"][iid]["pins"].get(sym_uuid, {}).items():
                out[(ref, number)] = name
    return out


R = {"T:R": _lib("T:R", [("1", "~", "passive", False)])}


# --- bus label syntax ------------------------------------------------------


def test_parse_bus_label_vectors_groups_and_aliases():
    assert parse_bus_label("D0") is None
    assert parse_bus_label("~{RESET}") is None
    assert parse_bus_label("A_{sub}") is None
    assert parse_bus_label("EN{slash}") is None
    assert parse_bus_label("A{slash}B") is None
    assert [n for _k, n in parse_bus_label("D[0..2]")] == ["D0", "D1", "D2"]
    assert [n for _k, n in parse_bus_label("D[2..0]")] == ["D0", "D1", "D2"]
    assert [k for k, _n in parse_bus_label("LA_CTRL[1..2]")] == [("v", 1), ("v", 2)]
    assert [n for _k, n in parse_bus_label("{QSF_NCS,QSF_CLK,QSF_IO[0..1]}")] == [
        "QSF_NCS",
        "QSF_CLK",
        "QSF_IO0",
        "QSF_IO1",
    ]
    assert [n for _k, n in parse_bus_label("USB{DP DM}")] == ["USB.DP", "USB.DM"]
    assert [k for k, _n in parse_bus_label("USB{DP DM}")] == [("g", "DP"), ("g", "DM")]
    assert [n for _k, n in parse_bus_label("{~{CS} SCK}")] == ["~{CS}", "SCK"]
    aliases = {"SPI": ["MOSI", "MISO", "CS[0..1]"]}
    assert [n for _k, n in parse_bus_label("{SPI}", aliases)] == ["MOSI", "MISO", "CS0", "CS1"]
    assert [n for _k, n in parse_bus_label("SPI", aliases)] == ["MOSI", "MISO", "CS0", "CS1"]
    assert [n for _k, n in parse_bus_label("P{SPI}", aliases)] == ["P.MOSI", "P.MISO", "P.CS0", "P.CS1"]


# --- bus semantics -----------------------------------------------------------


def test_wire_touching_bus_does_not_connect():
    root = _sheet(
        libs=R,
        symbols=[_sym("T:R", "R1", 10, 10), _sym("T:R", "R2", 5, -10)],
        wires=[
            _wire((0, 0), (20, 0), kind="bus"),
            _wire((10, 0), (10, 10)),
            _wire((5, 0), (5, -10)),
        ],
    )
    conn = _project(root)
    nets = _pin_nets(conn)
    assert nets[("R1", "1")] != nets[("R2", "1")]
    bus = root.wires[0]
    assert bus.uuid not in conn["instance_nets"]["/"]["wires"]
    assert all("unconnected" != n["name"] for n in conn["nets"])


def test_bus_label_creates_no_net_and_members_join_local_labels():
    root = _sheet(
        libs=R,
        symbols=[_sym("T:R", "R1", 30, 10), _sym("T:R", "R2", 60, 10)],
        wires=[
            _wire((0, 0), (20, 0), kind="bus"),
            _wire((30, 0), (30, 10)),
            _wire((60, 0), (60, 10)),
        ],
        labels=[_label("D[0..3]", 5, 0), _label("D2", 30, 0), _label("D2", 60, 0)],
    )
    conn = _project(root)
    names = {n["name"] for n in conn["nets"]}
    assert not any("[" in n for n in names)
    nets = _pin_nets(conn)
    assert nets[("R1", "1")] == nets[("R2", "1")] == "/D2"
    bus_label = root.labels[0]
    assert bus_label.uuid not in conn["instance_nets"]["/"]["labels"]


def test_hierarchical_bus_connects_members_across_sheets():
    # Two child sheets export D[0..3] through hierarchical bus labels; the
    # root joins the two sheet pins with a bus. Member D2 must be one net.
    child_a = _sheet(
        libs=R,
        symbols=[_sym("T:R", "R1", 30, 10)],
        wires=[_wire((0, 0), (20, 0), kind="bus"), _wire((30, 0), (30, 10))],
        labels=[_label("D[0..3]", 0, 0, "hierarchical"), _label("D2", 30, 0)],
    )
    child_b = _sheet(
        libs=R,
        symbols=[_sym("T:R", "R2", 30, 10)],
        wires=[_wire((0, 0), (20, 0), kind="bus"), _wire((30, 0), (30, 10))],
        labels=[_label("D[0..3]", 0, 0, "hierarchical"), _label("D2", 30, 0)],
    )
    blk_a = _block("A", [("D[0..3]", 0, 50)])
    blk_b = _block("B", [("D[0..3]", 40, 50)])
    root = _sheet(sheets=[blk_a, blk_b], wires=[_wire((0, 50), (40, 50), kind="bus")])
    conn = _project(root, [(blk_a, child_a), (blk_b, child_b)])
    nets = _pin_nets(conn)
    assert nets[("R1", "1")] == nets[("R2", "1")] == "/A/D2"
    names = {n["name"] for n in conn["nets"]}
    assert not any("[" in n for n in names)
    assert not conn["instance_nets"]["/"]["sheetpins"]


def test_hierarchical_bus_without_root_bus_stays_split():
    child_a = _sheet(
        libs=R,
        symbols=[_sym("T:R", "R1", 30, 10)],
        wires=[_wire((30, 0), (30, 10))],
        labels=[_label("D[0..3]", 0, 0, "hierarchical"), _label("D2", 30, 0)],
    )
    child_b = _sheet(
        libs=R,
        symbols=[_sym("T:R", "R2", 30, 10)],
        wires=[_wire((30, 0), (30, 10))],
        labels=[_label("D[0..3]", 0, 0, "hierarchical"), _label("D2", 30, 0)],
    )
    blk_a = _block("A", [("D[0..3]", 0, 50)])
    blk_b = _block("B", [("D[0..3]", 40, 50)])
    root = _sheet(sheets=[blk_a, blk_b])
    nets = _pin_nets(_project(root, [(blk_a, child_a), (blk_b, child_b)]))
    assert nets[("R1", "1")] == "/A/D2"
    assert nets[("R2", "1")] == "/B/D2"


def test_vector_bus_members_match_by_index_across_labels():
    # A bus carrying both LA[1..2] and CTRL[1..2] joins LA2 and CTRL2.
    root = _sheet(
        libs=R,
        symbols=[_sym("T:R", "R1", 30, 10), _sym("T:R", "R2", 60, 10)],
        wires=[
            _wire((0, 0), (20, 0), kind="bus"),
            _wire((20, 0), (20, 20), kind="bus"),
            _wire((30, 0), (30, 10)),
            _wire((60, 0), (60, 10)),
        ],
        labels=[_label("LA[1..2]", 5, 0), _label("CTRL[1..2]", 20, 15), _label("LA2", 30, 0), _label("CTRL2", 60, 0)],
    )
    nets = _pin_nets(_project(root))
    assert nets[("R1", "1")] == nets[("R2", "1")]


def test_bus_alias_label_is_bus():
    root = _sheet(
        libs=R,
        symbols=[_sym("T:R", "R1", 30, 10)],
        wires=[_wire((0, 0), (20, 0), kind="bus"), _wire((30, 0), (30, 10))],
        labels=[_label("{USB}", 5, 0), _label("DP", 30, 0)],
        aliases={"USB": ["DP", "DM"]},
    )
    conn = _project(root)
    assert {n["name"] for n in conn["nets"]} == {"/DP"}


# --- naming ----------------------------------------------------------------


def test_auto_net_names_follow_kicad():
    libs = {
        "T:R": _lib("T:R", [("1", "~", "passive", False), ("2", "~", "passive", False)]),
        "T:U": _lib(
            "T:U",
            [("3", "IN", "input", False), ("4", "GND", "power_in", False), ("5", "GND", "power_in", False)],
            units=2,
        ),
        "T:D": _lib("T:D", [("A", "A", "passive", False)]),
    }
    # R1.1 alone; R2.1 (at 0, 20) wired to U1.3 (at 10, 20): the named pin
    # wins over "-Pad" names; D1.A alone.
    r1 = _sym("T:R", "R1", 0, 0)
    r2 = _sym("T:R", "R2", 0, 20)
    u1 = _sym("T:U", "U1", 10, 20, unit=2)
    d1 = _sym("T:D", "D1", 0, 40)
    root = _sheet(libs=libs, symbols=[r1, r2, u1, d1], wires=[_wire((0, 20), (10, 20))])
    names = {n["name"] for n in _project(root)["nets"]}
    assert "Net-(U1B-IN)" in names  # unit letter, pin name
    assert "unconnected-(R1-Pad1)" in names
    assert "unconnected-(D1-PadA)" in names  # name equal to number -> PadN
    assert not any(n.startswith("Net-(R2") for n in names)


def test_shared_pin_name_and_unconnected_suffix():
    libs = {
        "T:U": _lib(
            "T:U", [("4", "GND", "passive", False), ("5", "GND", "passive", False), ("6", "A/B", "input", False)]
        )
    }
    root = _sheet(libs=libs, symbols=[_sym("T:U", "U1", 0, 0)])
    names = {n["name"] for n in _project(root)["nets"]}
    # Every pin is alone: "unconnected-(REF-NAME-PadN)"; '/' is kept as is
    # (KiCad 10 netlists; older boards may carry "{slash}").
    assert names == {
        "unconnected-(U1-GND-Pad4)",
        "unconnected-(U1-GND-Pad5)",
        "unconnected-(U1-A/B-Pad6)",
    }


def test_shared_pin_name_adds_pad_number_on_connected_nets():
    libs = {
        "T:U": _lib("T:U", [("4", "GND", "passive", False), ("5", "GND", "passive", False)]),
        "T:R": R["T:R"],
    }
    # U1 pin 4 at (0, 0), pin 5 at (10, 0); X1 sits on pin 5. Both candidate
    # names contain "-Pad", so the alphabetically lower one wins.
    root = _sheet(libs=libs, symbols=[_sym("T:U", "U1", 0, 0), _sym("T:R", "X1", 10, 0)])
    nets = _pin_nets(_project(root))
    assert nets[("U1", "5")] == nets[("X1", "1")] == "Net-(U1-GND-Pad5)"


def test_hidden_power_input_pin_joins_global_net():
    libs = {
        "T:IC": _lib("T:IC", [("14", "VCC", "power_in", True), ("1", "A", "input", False)]),
        "power:VCC": _lib("power:VCC", [("1", "VCC", "power_in", True)], power=True),
        "T:R": R["T:R"],
    }
    ic = _sym("T:IC", "U1", 0, 0)  # pin 14 at (0, 0), pin 1 at (10, 0)
    pwr = _sym("power:VCC", "#PWR01", 50, 50, value="VCC")
    r = _sym("T:R", "R1", 50, 50)
    nets = _pin_nets(_project(_sheet(libs=libs, symbols=[ic, pwr, r])))
    assert nets[("U1", "14")] == nets[("R1", "1")] == "VCC"
    assert nets[("U1", "1")] != "VCC"


def test_stacked_no_connect_pins_stay_separate():
    libs = {"T:U": _lib("T:U", [("1", "NC", "no_connect", True), ("2", "NC", "no_connect", True)], stacked=True)}
    nets = _pin_nets(_project(_sheet(libs=libs, symbols=[_sym("T:U", "U1", 0, 0)])))
    assert nets[("U1", "1")] == "unconnected-(U1-NC-Pad1)"
    assert nets[("U1", "2")] == "unconnected-(U1-NC-Pad2)"


def test_local_label_name_prefers_shallowest_sheet():
    child = _sheet(
        libs=R,
        symbols=[_sym("T:R", "R2", 30, 10)],
        wires=[_wire((30, 0), (30, 10))],
        labels=[_label("X", 0, 0, "hierarchical"), _label("AAA", 30, 0)],
    )
    child.wires.append(_wire((0, 0), (30, 0)))
    blk = _block("Sub", [("X", 0, 50)])
    root = _sheet(
        libs=R,
        sheets=[blk],
        symbols=[_sym("T:R", "R1", 20, 50)],
        wires=[_wire((0, 50), (20, 50))],
        labels=[_label("ZZZ", 10, 50)],
    )
    nets = _pin_nets(_project(root, [(blk, child)]))
    assert nets[("R1", "1")] == nets[("R2", "1")] == "/ZZZ"


# --- segment grid ----------------------------------------------------------


def test_segment_grid_matches_brute_force():
    rng = random.Random(7)
    segs = []
    for _ in range(300):
        ax, ay = rng.choice([rng.uniform(-50, 50), round(rng.uniform(-50, 50) / 1.27) * 1.27]), rng.uniform(-50, 50)
        kind = rng.random()
        if kind < 0.4:
            bx, by = ax + rng.uniform(-200, 200), ay
        elif kind < 0.8:
            bx, by = ax, ay + rng.uniform(-200, 200)
        elif kind < 0.95:
            bx, by = ax + rng.uniform(-30, 30), ay + rng.uniform(-30, 30)
        else:
            bx, by = ax, ay  # degenerate
        segs.append(((ax, ay), (bx, by)))
    grid = _SegmentGrid()
    for i, (a, b) in enumerate(segs):
        grid.add(i, a, b)
    probes = [a for a, _b in segs] + [b for _a, b in segs]
    for (a, b) in segs[:100]:
        for t in (0.0, 0.25, 0.5, 1.0, 1.0 + 5e-5, -5e-5):
            probes.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    for px, py in probes:
        expected = sorted({i for i, (a, b) in enumerate(segs) if _point_on_segment(px, py, a[0], a[1], b[0], b[1])})
        assert sorted(grid.owners_at(px, py)) == expected


def test_large_sheet_connectivity_is_fast():
    # 3000 wires in a comb: a long spine with many short stubs.
    wires = [_wire((0, 0), (3000 * 1.27, 0))]
    wires += [_wire((i * 1.27, 0), (i * 1.27, 5.08)) for i in range(3000)]
    root = _sheet(wires=wires)
    t0 = time.perf_counter()
    conn = _project(root)
    elapsed = time.perf_counter() - t0
    assert len({v for v in conn["instance_nets"]["/"]["wires"].values()}) == 1
    assert elapsed < 5.0
