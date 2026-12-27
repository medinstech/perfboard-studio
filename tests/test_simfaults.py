"""A board with a fault in its wiring still runs, at the speed it should, and says what is wrong:
src/perfboard_studio/simulation.py on whole circuits with one wire left out."""

from __future__ import annotations

import os
from dataclasses import replace
from functools import cache

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from perfboard_studio.autoroute import plan_best_autoroute
from perfboard_studio.boardtester import job_program
from perfboard_studio.commands import document_on_preset
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.geometry import pin_hole
from perfboard_studio.jobs import find_job
from perfboard_studio.lightrow import place_design_in_rows
from perfboard_studio.model import PerfDocument, WireConductor
from perfboard_studio.placer import design_entries, recommended_board, suggest_boards
from perfboard_studio.simulation import Simulation

from .test_jobs import given
from .test_simulation import BY_ID, LOOKUP, R, circuit, codes, part, stock

#: Far more than any of these takes, and far fewer than one takes that is on and off at each step.
MOST_STEPS = 4000


def goes(simulation: Simulation, until: float) -> bool:
    left = [MOST_STEPS]

    def again() -> bool:
        left[0] -= 1
        return left[0] > 0

    return simulation.advance(until, again)


@cache
def built(id_: str) -> tuple[PerfDocument, PerfDocument]:
    """A ready circuit as drawn, and on the board the window would offer it, wired."""
    drawn = given(id_).document
    board = recommended_board(suggest_boards(drawn.board, design_entries(drawn), drawn.nets, LOOKUP))
    assert board is not None
    placed = place_design_in_rows(document_on_preset(drawn, board.preset, board.board), LOOKUP)
    assert not placed.unplaced
    return drawn, plan_best_autoroute(placed.document, LOOKUP).plan.document


def with_program(document: PerfDocument, wiring: str) -> Simulation:
    programs = {
        report.ref: job_program(job, report) for report in detect_mcus(document, LOOKUP)
        if (job := find_job(document, report)) is not None
    }
    return Simulation(document, LOOKUP, wiring=wiring, window=1.0, programs=programs)  # type: ignore[arg-type]


def behaves(simulation: Simulation) -> tuple[object, ...]:
    assert simulation.advance(1.5)
    readings = {ref: simulation.reading(ref) for ref in simulation.models}
    return (
        codes(simulation), {ref: run.take_sent() for ref, run in simulation.chips.items()},
        {ref: (it.state, round(it.volts or 0.0, 1)) for ref, it in readings.items() if it is not None},
    )


@pytest.mark.parametrize("id_", ["door-opener", "thermostat", "desk-clock"])
def test_a_ready_circuit_does_on_its_board_what_it_does_as_drawn(id_: str) -> None:
    drawn, board = built(id_)
    assert behaves(with_program(drawn, "circuit")) == behaves(with_program(board, "board"))


@pytest.mark.parametrize("id_", ["door-opener", "thermostat"])
def test_any_one_wire_left_out_is_run_and_told_of(id_: str) -> None:
    _, board = built(id_)
    for k, wire in enumerate(board.conductors):
        short = replace(board, conductors=(*board.conductors[:k], *board.conductors[k + 1:]))
        simulation = with_program(short, "board")
        assert goes(simulation, 0.3), wire
        if any(node.name.endswith(")") for node in simulation.nodes):
            assert codes(simulation), wire


def test_a_net_in_two_pieces_is_told_by_what_is_cut_off() -> None:
    """The lock and its diode on one piece of the 12 V and the socket on the other: every leg is
    joined to something, and it did nothing without a word."""
    _, board = built("door-opener")
    said = set()
    for k in range(len(board.conductors)):
        short = replace(board, conductors=(*board.conductors[:k], *board.conductors[k + 1:]))
        said |= {(f.code, f.ref, f.pin) for f in Simulation(short, LOOKUP, wiring="board").findings}
    assert ("net-in-pieces", "D1", "+12V") in said and ("nets-not-wired", "", "BUTTON") in said
    bare = Simulation(replace(board, conductors=()), LOOKUP, wiring="board")
    assert not codes(bare) & {"net-in-pieces", "nets-not-wired"}, "it is all still to be wired"


@pytest.mark.parametrize("missing", ["supply", "ground"])
def test_no_part_goes_on_and_off_for_want_of_a_supply_pin(missing: str) -> None:
    """A DHT22 with its ground forgotten took what it needs, had nothing left to work on, stopped
    taking it and had it again: on and off fifty million times a second, and the run stood still."""
    ran = 0
    for id_ in BY_ID:
        footprint = LOOKUP(BY_ID[id_].footprint_id)
        assert footprint is not None
        pins = [pin.number for pin in footprint.pins]
        alone = Simulation(
            circuit([stock("U1", id_)], **{f"P{k}": f"U1.{pin}" for k, pin in enumerate(pins)}), LOOKUP)
        model = alone.models.get("U1")
        if model is None or len(model.power) < 2:
            continue
        at = {pin: node.index for node in alone.nodes for _, pin in node.pins}
        ends = {name: [pin for pin in at if at[pin] == node]
                for name, node in zip(("supply", "ground"), model.power, strict=False)}
        rest = [pin for pin in at if pin not in ends["supply"] and pin not in ends["ground"]]
        parts = [stock("U1", id_), stock("J1", "power-header-2", "5V")]
        nets = {name: " ".join([f"J1.{k}", *(f"U1.{pin}" for pin in ends[name] if name != missing)])
                for k, name in ((1, "supply"), (2, "ground"))}
        # What is left out comes in by its other pins: up to the supply or down to the ground.
        there = "supply" if missing == "supply" else "ground"
        for k, pin in enumerate(rest):
            parts.append(part(f"R{k}", "10k", R))
            nets[f"S{k}"] = f"U1.{pin} R{k}.1"
            nets[there] += f" R{k}.2"
        simulation = Simulation(
            circuit(parts, P5V=nets["supply"], GND=nets["ground"], **{
                name: pins for name, pins in nets.items() if name.startswith("S")
            }), LOOKUP, window=1.0)
        assert goes(simulation, 0.05) and not simulation.lost, id_
        ran += 1
    assert ran > 100


def test_a_servo_costs_a_few_steps_a_pulse_and_a_line_left_high_is_no_pulse() -> None:
    """Emptying what each pulse is timed with took two thirds of all steps, for nothing seen: an
    arm of four servos ran at half its speed."""
    simulation = with_program(given("robot-arm").document, "circuit")
    assert simulation.advance(1.0)
    left = [2 * MOST_STEPS]

    def again() -> bool:
        left[0] -= 1
        return left[0] > 0

    assert simulation.advance(2.0, again)
    # Four servos, fifty pulses a second each.
    assert 2 * MOST_STEPS - left[0] < 25 * 200
    where = {ref: simulation.reading(ref) for ref in ("J1", "J2", "J3", "J4")}
    assert all(it is not None and it.state == "still" and 80 < (it.turned or 0) < 100 for it in where.values())
    held = Simulation(circuit([stock("J1", "power-header-2", "5V"), stock("M1", "servo-header")],
                              P5V="J1.1 M1.1 M1.2", GND="J1.2 M1.3"), LOOKUP, window=1.0)
    assert goes(held, 1.0) and max(map(abs, held._solver.v)) < 20


def test_two_nets_that_touch_on_the_board_are_told_of() -> None:
    """The button's pin and the lock's beside it on the controller: solder between them did
    something odd, and nothing said why."""
    _, board = built("door-opener")
    assert "nets-joined" not in codes(Simulation(board, LOOKUP, wiring="board"))
    chip = next(c for c in board.components if c.ref == "U1")
    footprint = LOOKUP(chip.footprint_id)
    assert footprint is not None
    ends = [pin_hole(chip, footprint, next(
        node.pin for net in board.nets if net.name == name for node in net.nodes if node.component_ref == "U1"
    )) for name in ("BUTTON", "LOCK")]
    assert ends[0] is not None and ends[1] is not None
    bridge = WireConductor(id="w-bridge", kind="insulated-wire", side="bottom", path=(ends[0], ends[1]))
    joined = Simulation(replace(board, conductors=(*board.conductors, bridge)), LOOKUP, wiring="board")
    assert [f.pin for f in joined.findings if f.code == "nets-joined"] == ["BUTTON + LOCK"]
