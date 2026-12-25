"""``sheetflow``: the current along the wires of a drawing."""

from __future__ import annotations

import dataclasses
import pathlib
from collections import defaultdict

import pytest

from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import Net, NetNode, Point2
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.schematic import Rail, SchematicDrawing, Symbol, Wire, build_schematic
from perfboard_studio.schsymbols import SymbolPin
from perfboard_studio.sheetflow import SheetFlow
from perfboard_studio.simulation import Simulation

EXAMPLES = pathlib.Path(__file__).resolve().parent.parent / "examples"


def net(*pins: str) -> Net:
    return Net(
        id="n", name="N",
        nodes=tuple(NetNode(component_ref=pin.split(".")[0], pin=pin.split(".")[1]) for pin in pins),
    )


def wire(*corners: tuple[float, float]) -> Wire:
    return Wire("n", "N", "signal", tuple(Point2(x, y) for x, y in corners))


def flow(drawing: SchematicDrawing, pins: dict[str, tuple[float, float]]) -> SheetFlow:
    """``drawing`` with one pin at each of the points, all of them on its net."""
    symbols = []
    for name, (x, y) in pins.items():
        ref, number = name.split(".")
        symbols.append(Symbol(
            ref=ref, value="", kind="ic", footprint_id=None, at=Point2(x, y), shapes=(),
            pins=(SymbolPin(number=number, name=None, at=Point2(0, 0), side="left"),),
            width=0, height=0,
        ))
    return SheetFlow(dataclasses.replace(drawing, symbols=tuple(symbols)), [net(*pins)])


def test_a_branch_halfway_along_a_wire_takes_its_share_there() -> None:
    drawing = SchematicDrawing(wires=(wire((0, 0), (20, 0)), wire((10, 10), (10, 0))))
    made = flow(drawing, {"A.1": (0, 0), "B.1": (20, 0), "C.1": (10, 10)})
    amps = made.amps({("A", "1"): -3.0, ("B", "1"): 2.0, ("C", "1"): 1.0})
    by_path = {
        ((r.path[0].x, r.path[0].y), (r.path[1].x, r.path[1].y)): a
        for r, a in zip(made.runs, amps, strict=True)
    }
    assert by_path[(0, 0), (10, 0)] == pytest.approx(3)
    assert by_path[(10, 0), (20, 0)] == pytest.approx(2)
    assert by_path[(10, 10), (10, 0)] == pytest.approx(-1)


def test_two_wires_along_one_line_are_one_line() -> None:
    drawing = SchematicDrawing(wires=(wire((0, 0), (20, 0)), wire((0, 0), (10, 0), (10, 10))))
    made = flow(drawing, {"A.1": (0, 0), "B.1": (20, 0), "C.1": (10, 10)})
    assert len(made.runs) == 3
    amps = made.amps({("A", "1"): -3.0, ("B", "1"): 2.0, ("C", "1"): 1.0})
    assert max(amps) == pytest.approx(3)


def test_what_goes_in_at_one_ground_symbol_comes_out_at_another() -> None:
    rails = tuple(
        Rail("n", "N", "ground", (Point2(x, 0), Point2(x, 5)), Point2(x, 5), "down")
        for x in (0, 50)
    )
    made = flow(SchematicDrawing(rails=rails), {"A.1": (0, 0), "B.1": (50, 0)})
    amps = made.amps({("A", "1"): -1.0, ("B", "1"): 1.0})
    assert amps == [pytest.approx(1), pytest.approx(-1)]


@pytest.mark.parametrize("name", [
    "ne555-blinker/ne555-blinker", "lm317-supply", "atmega328-relay", "lpb1-booster",
])
def test_nothing_is_lost_on_the_way_through_a_real_sheet(name: str) -> None:
    """At every place where lines meet and no pin is, as much comes in as goes out."""
    doc = parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))
    lookup = footprint_lookup()
    run = Simulation(doc, lookup, wiring="circuit", window=1.0)
    run.watch_currents = True
    run.advance(0.02)
    drawing = build_schematic(doc, lookup)
    made = SheetFlow(drawing, doc.nets, run.bonds, run.ways_in())
    drawn = run.pin_amps()
    amps = made.amps(drawn)
    assert made.runs
    assert max(map(abs, amps)) > 1e-4
    sums: dict[tuple[str, int, int], list[float]] = defaultdict(list)
    for part, current in zip(made.runs, amps, strict=True):
        for at, way in zip(part.path, (1, -1), strict=True):
            sums[(part.net_id, round(at.x * 10), round(at.y * 10))].append(way * current)
    ends = {(round((s.at.x + p.at.x) * 10), round((s.at.y + p.at.y) * 10))
            for s in drawing.symbols for p in s.pins}
    ends |= {(round(r.at.x * 10), round(r.at.y * 10)) for r in drawing.rails}
    meetings = [at for (_, *spot), at in sums.items() if tuple(spot) not in ends and len(at) > 1]
    assert meetings
    assert all(abs(sum(at)) < 1e-7 for at in meetings)
