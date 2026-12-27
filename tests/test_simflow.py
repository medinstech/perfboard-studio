"""The current in each piece of a board's copper (src/perfboard_studio/simflow.py): held to
Kirchhoff's law at every pad, on boards drawn here and on every example."""

from __future__ import annotations

import pathlib
from collections import defaultdict
from dataclasses import replace

import pytest

from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.model import (
    Board,
    ComponentInstance,
    DocumentMeta,
    HoleCoord,
    PerfDocument,
    SolderTraceConductor,
    WireConductor,
)
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.simflow import CopperFlow
from perfboard_studio.simulation import Drive, Simulation

LOOKUP = footprint_lookup()
EXAMPLES = sorted((pathlib.Path(__file__).resolve().parent.parent / "examples").glob("*.perf"))


def header(ref: str, col: int, row: int) -> ComponentInstance:
    return ComponentInstance(
        id=ref, ref=ref, value="", footprint_id="hdr-1x1", anchor=HoleCoord(col, row)
    )


def trace(name: str, *holes: tuple[int, int]) -> SolderTraceConductor:
    return SolderTraceConductor(
        id=name, path=tuple(HoleCoord(*h) for h in holes), side="bottom"
    )


def wire(name: str, *holes: tuple[int, int]) -> WireConductor:
    return WireConductor(id=name, path=tuple(HoleCoord(*h) for h in holes), side="bottom")


def board(components, conductors, **changes) -> PerfDocument:
    return PerfDocument(
        meta=DocumentMeta(name="t", created="", modified=""),
        board=replace(
            Board(type="perfboard", cols=20, rows=10, pitch=2.54, thickness=1.6,
                  material="FR4", pad_diameter=2.0, drill_diameter=1.0), **changes),
        components=tuple(components), conductors=tuple(conductors),
    )


def by_hop(flow: CopperFlow, amps: list[float]) -> dict[tuple[tuple[int, int], tuple[int, int]], float]:
    return {
        ((run.path[0].col, run.path[0].row), (run.path[-1].col, run.path[-1].row)): amp
        for run, amp in zip(flow.runs, amps, strict=True)
    }


def test_a_branch_of_a_trace_carries_what_is_past_it() -> None:
    doc = board(
        [header("A", 0, 0), header("B", 2, 0), header("C", 1, 2)],
        [trace("t", (0, 0), (1, 0), (2, 0)), trace("u", (1, 0), (1, 1), (1, 2))],
    )
    flow = CopperFlow(doc, LOOKUP)
    amps = by_hop(flow, flow.amps({("A", "1"): -0.03, ("B", "1"): 0.01, ("C", "1"): 0.02}))
    assert amps == pytest.approx({
        ((0, 0), (1, 0)): 0.03, ((1, 0), (2, 0)): 0.01,
        ((1, 0), (1, 1)): 0.02, ((1, 1), (1, 2)): 0.02,
    })


def test_two_ways_round_share_the_current_by_their_resistance() -> None:
    """The same metal, one way three times the other: a quarter goes the long way."""
    doc = board(
        [header("A", 0, 0), header("B", 1, 0)],
        [wire("short", (0, 0), (1, 0)), wire("long", (0, 0), (0, 1), (1, 1), (1, 0))],
    )
    flow = CopperFlow(doc, LOOKUP)
    amps = flow.amps({("A", "1"): -1.0, ("B", "1"): 1.0})
    assert amps == pytest.approx([0.75, 0.25])


def test_a_strip_carries_the_current_between_the_holes_used() -> None:
    doc = board(
        [header("A", 2, 3), header("B", 9, 3), header("C", 5, 3), header("D", 5, 4)], [],
        type="stripboard",
    )
    flow = CopperFlow(doc, LOOKUP)
    amps = by_hop(flow, flow.amps({("A", "1"): -0.5, ("B", "1"): 0.3, ("C", "1"): 0.2}))
    assert amps == pytest.approx({((2, 3), (5, 3)): 0.5, ((5, 3), (9, 3)): 0.3})


def test_what_a_part_joins_inside_itself_carries_current_too() -> None:
    doc = board(
        [header("A", 0, 0), header("M", 3, 0), header("N", 3, 5), header("B", 6, 5)],
        [trace("t", *((c, 0) for c in range(4))), trace("u", *((c, 5) for c in range(3, 7)))],
    )
    flow = CopperFlow(doc, LOOKUP, bonds=[(("M", "1"), ("N", "1"))])
    amps = flow.amps({("A", "1"): -0.1, ("B", "1"): 0.1})
    assert amps == pytest.approx([0.1] * 6)


def test_what_the_parts_do_not_account_for_goes_out_where_it_may() -> None:
    doc = board([header("A", 0, 0), header("B", 2, 0), header("C", 1, 2)],
                [trace("t", (0, 0), (1, 0), (2, 0)), trace("u", (1, 0), (1, 1), (1, 2))])
    flow = CopperFlow(doc, LOOKUP, returns=[("C", "1")])
    amps = by_hop(flow, flow.amps({("A", "1"): -0.01}))
    assert amps[((1, 1), (1, 2))] == pytest.approx(0.01)
    assert amps[((1, 0), (2, 0))] == pytest.approx(0.0, abs=1e-12)


def test_what_a_pulsed_pin_gives_is_averaged_like_what_it_feeds() -> None:
    doc = parse_document_or_throw(next(p for p in EXAMPLES if p.stem == "nano-relay").read_text(encoding="utf-8"))
    simulation = Simulation(doc, LOOKUP, wiring="board", window=0.01)
    simulation.watch_currents = True
    for pin in simulation.drive_pins:
        simulation.set_drive(pin.id, Drive("square", 5.0, 1000.0))
    simulation.advance(0.02)
    simulation.advance(0.0223)
    nets: dict[int | None, float] = defaultdict(float)
    drawn = simulation.pin_amps()
    for key, amps in drawn.items():
        nets[simulation.node_of(*key)] += amps
    # What a pin set by hand gives comes back by the ground, off the board.
    nets.pop(0)
    assert max(map(abs, drawn.values())) > 1e-3
    assert max(map(abs, nets.values())) < 1e-5


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_what_reaches_a_pad_leaves_it(path: pathlib.Path) -> None:
    doc = parse_document_or_throw(path.read_text(encoding="utf-8"))
    simulation = Simulation(doc, LOOKUP, wiring="board", window=1.0)
    simulation.watch_currents = True
    for control in simulation.controls:
        simulation.set_control(control.ref, 1.0)
    simulation.advance(0.3)
    simulation.advance(0.32)
    drawn = simulation.pin_amps()
    # Every net is accounted for: nothing has to be sent out where it does not go.
    nets: dict[int | None, float] = defaultdict(float)
    for pin, amps in drawn.items():
        nets[simulation.node_of(*pin)] += amps
    assert max(map(abs, nets.values()), default=0.0) < 1e-5

    flow = CopperFlow(doc, LOOKUP, simulation.bonds, simulation.ways_in())
    left: dict[tuple[int, int], float] = defaultdict(float)
    for run, amps in zip(flow.runs, flow.amps(drawn), strict=True):
        left[(run.path[0].col, run.path[0].row)] -= amps
        left[(run.path[-1].col, run.path[-1].row)] += amps
    bonded = {pin for pair in simulation.bonds for pin in pair}
    skip = set()
    for component in doc.components:
        footprint = LOOKUP(component.footprint_id)
        assert footprint is not None
        for pin, hole in all_pin_holes(component, footprint):
            key = (component.ref, pin.number)
            left[(hole.col, hole.row)] -= drawn.get(key, 0.0)
            # A cable's pin has what the board at its other end draws.
            if key in bonded or (doc.cables and key in simulation.ways_in()):
                skip.add((hole.col, hole.row))
    assert all(abs(amps) < 1.1e-5 for hole, amps in left.items() if hole not in skip)


def test_a_supply_and_what_it_feeds_meet_in_the_copper() -> None:
    path = next(p for p in EXAMPLES if p.stem == "ne555-astable")
    doc = parse_document_or_throw(path.read_text(encoding="utf-8"))
    simulation = Simulation(doc, LOOKUP, wiring="board", window=1.0)
    simulation.watch_currents = True
    simulation.advance(0.3)
    supply = simulation.supplies[0]
    drawn = simulation.pin_amps()
    flow = CopperFlow(doc, LOOKUP, simulation.bonds, simulation.ways_in())
    most = max(map(abs, flow.amps(drawn)))
    assert most == pytest.approx(abs(simulation.supply_amps(supply.id)), rel=0.35)
    assert most > 1e-3


def test_nobody_pays_for_currents_nobody_looks_at() -> None:
    doc = parse_document_or_throw(EXAMPLES[0].read_text(encoding="utf-8"))
    simulation = Simulation(doc, LOOKUP, wiring="board", window=1.0)
    simulation.advance(0.1)
    assert simulation.pin_amps() == {}
