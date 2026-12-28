"""What is wrong with a board that was built and does not work (src/perfboard_studio/faultfinder.py)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from perfboard_studio import faultfinder
from perfboard_studio.faultfinder import Fault, Measured, expected, find_faults, points
from perfboard_studio.geometry import format_hole
from perfboard_studio.model import PerfDocument
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.simulation import Simulation, Wiring
from tests.test_simulation import LOOKUP

EXAMPLES = Path(__file__).parent.parent / "examples"


def board(name: str) -> PerfDocument:
    return parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))


def faults(doc: PerfDocument) -> list[tuple[Fault, PerfDocument, Wiring]]:
    return list(faultfinder._faults(doc, LOOKUP, Simulation(doc, LOOKUP)))


def the(doc: PerfDocument, kind: str, *refs: str, **fields: object) -> tuple[Fault, PerfDocument, Wiring]:
    (found,) = [
        entry for entry in faults(doc) if entry[0].kind == kind and entry[0].refs == refs
        and all(getattr(entry[0], name) == value for name, value in fields.items())
    ]
    return found


def followed(doc: PerfDocument, broken: PerfDocument, wiring: Wiring = "circuit") -> tuple[faultfinder.Findings, int]:
    """Measure what is asked for on ``broken``, one after the other, until nothing is."""
    everywhere = points(Simulation(doc, LOOKUP))
    there = expected(Simulation(broken, LOOKUP, wiring=wiring), [point.pin for point in everywhere])
    readings: list[Measured] = []
    found = find_faults(doc, LOOKUP, readings)
    while found is not None and found.measure_next is not None:
        low, high = there.get(found.measure_next.pin, (0.0, 0.0))
        # A meter is two parts in a hundred out, and shows two places.
        readings.append(Measured(found.measure_next.pin, round((low + high) / 2 * 1.02, 2)))
        found = find_faults(doc, LOOKUP, readings)
        assert len(readings) <= len(everywhere)
    assert found is not None
    return found, len(readings)


@pytest.mark.parametrize(("name", "kind", "refs", "most"), [
    ("night-light", "turned-round", ("LED1",), 4),
    ("night-light", "wrong-value", ("R1",), 4),
    ("lpb1-booster", "turned-round", ("Q1",), 5),
    ("two-led-flasher", "turned-round", ("Q2",), 6),
])
def test_a_fault_is_found_by_measuring_what_is_asked_for(
    name: str, kind: str, refs: tuple[str, ...], most: int
) -> None:
    doc = board(name)
    fault, broken, wiring = next(entry for entry in faults(doc) if entry[0].kind == kind and entry[0].refs == refs)
    found, asked = followed(doc, broken, wiring)
    assert fault in [suspect.fault for suspect in found.suspects] and not found.healthy
    # Not by measuring everything, and it leaves few to look at.
    assert asked <= most and len(found.suspects) <= 7


def test_either_leg_of_a_part_that_makes_no_contact_is_one_suspect() -> None:
    doc = board("two-led-flasher")
    _, broken, _ = the(doc, "open-joint", "R1", pins=(("R1", "1"),))
    found, _ = followed(doc, broken)
    legs = next(s.fault for s in found.suspects if s.fault.refs == ("R1",) and s.fault.kind == "open-joint")
    assert sorted(legs.pins) == [("R1", "1"), ("R1", "2")] and len(legs.holes) == 2


def test_solder_between_two_holes_is_told_with_every_place_to_look() -> None:
    doc = board("night-light")
    bridges = [fault for fault, _, _ in faults(doc) if fault.kind == "bridge"]
    assert bridges and len({frozenset(fault.nets) for fault in bridges}) == len(bridges)
    node = Simulation(doc, LOOKUP).holes(doc, LOOKUP)
    for fault in bridges:
        for a, b in zip(fault.holes[::2], fault.holes[1::2], strict=True):
            assert abs(a.col - b.col) + abs(a.row - b.row) == 1, (format_hole(a, doc.board), format_hole(b, doc.board))
            assert node[(a.col, a.row)] != node[(b.col, b.row)]


def test_a_run_that_does_not_reach_is_told_by_its_two_ends() -> None:
    doc = board("lpb1-booster")
    runs = [entry for entry in faults(doc) if entry[0].kind == "broken-run"]
    assert runs
    fault, broken, wiring = runs[0]
    assert wiring == "board" and len(broken.conductors) == len(doc.conductors) - 1 and len(fault.holes) == 2


def test_a_board_that_reads_as_it_should_is_said_to() -> None:
    doc = board("night-light")
    simulation = Simulation(doc, LOOKUP)
    everywhere = points(simulation)
    there = expected(simulation, [point.pin for point in everywhere])
    readings = [Measured(point.pin, round(there[point.pin][0], 2)) for point in everywhere]
    found = find_faults(doc, LOOKUP, readings)
    assert found is not None and found.healthy


def test_a_tired_battery_is_no_fault() -> None:
    doc = board("night-light")
    vcc = points(Simulation(doc, LOOKUP))[0]
    nominal = Simulation(doc, LOOKUP).supplies[0].volts
    found = find_faults(doc, LOOKUP, [Measured(vcc.pin, round(nominal * 0.8, 2))])
    assert found is not None and found.healthy
    # A supply that is not there at all is one.
    found = find_faults(doc, LOOKUP, [Measured(vcc.pin, 0.0)])
    assert found is not None and not found.healthy and found.suspects


def test_readings_no_single_fault_gives_leave_nothing() -> None:
    doc = board("night-light")
    everywhere = points(Simulation(doc, LOOKUP))
    found = find_faults(doc, LOOKUP, [Measured(point.pin, 40.0 + k) for k, point in enumerate(everywhere)])
    assert found is not None and found.suspects == () and not found.healthy and found.measure_next is None


def test_a_555_that_blinks_shows_a_meter_both_ends_and_a_fast_one_its_average() -> None:
    doc = board("ne555-astable")
    simulation = Simulation(doc, LOOKUP)
    out = next(point.pin for point in points(simulation) if point.net == "OUT")
    low, high = expected(simulation, [out])[out]
    assert low < 0.5 and high > 2.5
    fast = replace(doc, components=tuple(
        replace(c, value="10nF") if c.ref == "C1" else c for c in doc.components))
    low, high = expected(Simulation(fast, LOOKUP), [out])[out]
    assert low == high and 1.0 < low < 4.5


def test_looking_can_be_stopped() -> None:
    said: list[float] = []
    assert find_faults(board("night-light"), LOOKUP, [], keep_going=lambda share: said.append(share) or len(said) < 3) is None
    assert said[0] == 0 and said == sorted(said) and said[-1] < 1
