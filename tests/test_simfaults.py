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
from perfboard_studio.model import NetNode, PerfDocument, WireConductor
from perfboard_studio.placer import design_entries, recommended_board, suggest_boards
from perfboard_studio.simulation import Simulation

from .test_jobs import given
from .test_powerup import bench
from .test_readycircuit import put
from .test_simulation import BY_ID, LOOKUP, R, circuit, codes, part, pins_of, stock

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
    assert ("net-in-pieces", "D1", "+12V") in said and ("leg-open", "SW1", "1") in said
    # What gives a voltage misses nothing itself when nobody listens.
    _, board = built("distance-alarm")
    (echo,) = (net for net in board.nets if "ECHO" in net.name)
    left = tuple(one for one in board.conductors if one.net_id != echo.id)
    short = Simulation(replace(board, conductors=left), LOOKUP, wiring="board")
    assert ("nets-not-wired", "", echo.name) in {(f.code, f.ref, f.pin) for f in short.findings}
    _, board = built("door-opener")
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


# -- one pin left off a ready circuit --------------------------------------------


def _off(id_: str, ref: str, pin: str) -> set[tuple[str, str, str]]:
    """What is told of a ready circuit, with its program, that has one pin off its net."""
    drawn = given(id_).document
    (report,) = detect_mcus(drawn, LOOKUP)
    job = find_job(drawn, report)
    assert job is not None
    assert any((node.component_ref, node.pin) == (ref, pin) for net in drawn.nets for node in net.nodes)
    short = replace(drawn, nets=tuple(
        replace(net, nodes=tuple(n for n in net.nodes if (n.component_ref, n.pin) != (ref, pin)))
        for net in drawn.nets))
    simulation = Simulation(short, LOOKUP, window=1.0, programs={report.ref: job_program(job, report)})
    assert goes(simulation, 0.3)
    return {(f.code, f.ref, f.pin) for f in simulation.findings}


@pytest.mark.parametrize(("id_", "ref", "pin", "told"), [
    ("button-lamp", "SW1", "2", ("leg-open", "SW1", "2")),
    ("knob-servo", "RV1", "1", ("pot-end-open", "RV1", "1")),
    ("knob-servo", "RV1", "3", ("pot-end-open", "RV1", "3")),
    ("desk-clock", "J1", "3", ("power-pin-open", "J1", "3 (SDA)")),
    ("desk-clock", "J1", "4", ("power-pin-open", "J1", "4 (SCL)")),
    ("mp3-player", "U1", "3", ("power-pin-open", "U1", "3 (RX)")),
])
def test_a_pin_left_off_is_told(id_: str, ref: str, pin: str, told: tuple[str, str, str]) -> None:
    assert told in _off(id_, ref, pin)


def test_a_potentiometer_used_as_a_resistor_may_have_an_end_open() -> None:
    """Between its wiper and one end it is a resistor that turns, and the contrast of a display is
    set by one too."""
    bus = [stock("J1", "power-header-2", "5V"), stock("RV1", "rv09-pot", "B10K"), stock("D1", "led-5mm", "red"),
           part("R1", "330", R)]
    simulation = Simulation(circuit(
        bus, P5V="J1.1 RV1.2", A="RV1.1 R1.1", L="R1.2 D1.1", GND="J1.2 D1.2"), LOOKUP)
    assert not simulation.findings


@pytest.mark.parametrize("feeds", [True, False])
def test_a_potentiometer_with_its_two_ends_joined_is_run(feeds: bool) -> None:
    """Solder or a wire between its two ends leaves two elements with both of their nodes in
    common, and looking for the wiper by what they share found two and raised."""
    bus = [stock("J1", "power-header-2", "5V"), stock("RV1", "rv09-pot", "B10K"), stock("D1", "led-5mm", "red"),
           part("R1", "330", R)]
    nets = {"P5V": "J1.1 RV1.1 RV1.3", "A": "RV1.2 R1.1"} if feeds else {"P5V": "J1.1 RV1.2", "A": "RV1.1 RV1.3 R1.1"}
    simulation = Simulation(circuit(bus, **nets, L="R1.2 D1.1", GND="J1.2 D1.2"), LOOKUP)
    assert "pot-end-open" not in codes(simulation)
    assert goes(simulation, 0.01)


def test_a_rail_nothing_feeds_is_told() -> None:
    nets = {"+5V": "J1.1 R1.1", "L1": "R1.2 D1.1", "+12V": "R2.1 M1.1", "L2": "R2.2 D2.1", "GND": "J1.2 D1.2 D2.2 M1.2"}
    parts = [stock("J1", "power-header-2", "5V"), part("R1", "330", R), part("R2", "1k", R),
             stock("D1", "led-5mm", "red"), stock("D2", "led-5mm", "red"), stock("M1", "dc-motor-130")]
    simulation = Simulation(circuit(parts, **nets), LOOKUP)
    assert [(f.code, f.ref, f.pin) for f in simulation.findings] == [("rail-unfed", "", "+12V")]
    # A connector on it may be where it comes in.
    fed = Simulation(circuit([*parts, stock("J2", "power-header-2", "12V")], **{
        **nets, "+12V": "R2.1 M1.1 J2.1", "GND": "J1.2 D1.2 D2.2 M1.2 J2.2"}), LOOKUP)
    assert "rail-unfed" not in codes(fed)


def test_a_rectifier_and_a_charger_miss_their_ground() -> None:
    for id_, ref, pin in (("ac-5v", "D1", "2"), ("ac-5v", "D1", "1"), ("li-ion-5v", "U1", "4"),
                          ("level-meter-lm3914", "U1", "7")):
        bus = bench()
        put(bus, id_)
        whole = bus.document
        short = replace(whole, nets=tuple(
            replace(net, nodes=tuple(n for n in net.nodes if (n.component_ref, n.pin) != (ref, pin)))
            for net in whole.nets))
        assert "power-pin-open" not in codes(Simulation(whole, LOOKUP))
        told = [f.pin for f in Simulation(short, LOOKUP).findings if f.code == "power-pin-open" and f.ref == ref]
        assert len(told) == 1 and told[0].split()[0] == pin


# -- two pins of one part the other way round ------------------------------------


def _swapped(id_: str, ref: str, one: str, other: str) -> list[tuple[str, str, str]]:
    drawn = given(id_).document
    (report,) = detect_mcus(drawn, LOOKUP)
    job = find_job(drawn, report)
    assert job is not None
    turned = {one: other, other: one}
    wrong = replace(drawn, nets=tuple(
        replace(net, nodes=tuple(
            replace(n, pin=turned.get(n.pin, n.pin)) if n.component_ref == ref else n for n in net.nodes))
        for net in drawn.nets))
    simulation = Simulation(wrong, LOOKUP, window=1.0, programs={report.ref: job_program(job, report)})
    assert goes(simulation, 0.3)
    # Nobody has a program for a circuit that is wrong yet, so it is told with none as well.
    bare = Simulation(wrong, LOOKUP, window=1.0)
    assert (bare.findings[0].code, bare.findings[0].pin) == (simulation.findings[0].code, simulation.findings[0].pin)
    return [(f.code, f.ref, f.pin) for f in simulation.findings]


@pytest.mark.parametrize(("id_", "ref", "one", "other", "told"), [
    ("distance-alarm", "U1", "1", "2", ("supply-on-wrong-pin", "U1", "2 (TRIG)")),
    ("distance-alarm", "U1", "2", "4", ("ground-on-wrong-pin", "U1", "2 (TRIG)")),
    # Its 5 V comes out of the controller, from a battery.
    ("robot-car", "U1", "1", "3", ("supply-on-wrong-pin", "U1", "3 (ECHO)")),
    ("knob-servo", "J1", "1", "2", ("supply-on-wrong-pin", "J1", "1")),
    ("button-lamp", "J1", "2", "3", ("ground-on-wrong-pin", "J1", "3")),
    ("plant-watering", "Q1", "1", "2", ("control-on-load", "Q1", "G")),
    ("door-alarm", "Q1", "1", "2", ("control-on-load", "Q1", "B")),
    ("motor-speed", "Q1", "1", "3", ("control-on-ground", "Q1", "G")),
])
def test_two_pins_swapped_are_told_first(id_: str, ref: str, one: str, other: str, told: tuple[str, str, str]) -> None:
    code, name, pin = _swapped(id_, ref, one, other)[0]
    assert (code, name) == told[:2] and pin.startswith(told[2])


def test_a_sensor_fed_from_a_pin_of_the_controller_is_no_mistake() -> None:
    """Many a soil sensor is, so that its fingers do not rust; and its ground may well be one too."""
    bus = given("plant-watering")
    drawn = bus.document
    fed = next(net for net in drawn.nets for n in net.nodes if (n.component_ref, n.pin) == ("J1", "3"))
    free = NetNode("U1", next(
        number for name, number in pins_of("arduino-nano").items() if name.startswith("D")
        and not any((n.component_ref, n.pin) == ("U1", number) for net in drawn.nets for n in net.nodes)))
    apart = replace(fed, nodes=tuple(n for n in fed.nodes if n.component_ref != "J1"))
    own = replace(fed, id="net-own", name="SENSOR_ON", net_class="signal", nodes=(NetNode("J1", "3"), free))
    changed = replace(drawn, nets=(*(apart if net.id == fed.id else net for net in drawn.nets), own))
    assert not codes(Simulation(changed, LOOKUP)) & {"supply-on-wrong-pin", "ground-on-wrong-pin"}


def test_a_p_channel_mosfet_with_its_gate_on_the_ground_is_on_as_it_should_be() -> None:
    bus = bench()
    put(bus, "rev-polarity-pfet")
    assert not codes(Simulation(bus.document, LOOKUP)) & {"control-on-ground", "control-on-load"}


@pytest.mark.parametrize(("id_", "ref", "value", "told"), [
    ("traffic-light", "R1", "33k", True), ("traffic-light", "R1", "3.3k", False),
    ("eight-leds", "R3", "100k", True), ("led-dimmer", "R1", "33k", True),
])
def test_an_led_a_program_lights_through_too_much_is_told(id_: str, ref: str, value: str, told: bool) -> None:
    """An orange band read as a brown one: 33 kilohms where 330 ohms were meant."""
    drawn = given(id_).document
    (report,) = detect_mcus(drawn, LOOKUP)
    job = find_job(drawn, report)
    assert job is not None
    changed = replace(drawn, parts=tuple(replace(p, value=value) if p.ref == ref else p for p in drawn.parts))
    simulation = Simulation(changed, LOOKUP, window=1.0, programs={report.ref: job_program(job, report)})
    assert simulation.advance(1.5)
    assert [f.pin for f in simulation.findings if f.code == "led-too-little"] == ([ref] if told else [])


@pytest.mark.parametrize(("id_", "other", "told"), [
    ("door-alarm", "bc557", "pnp-for-npn"), ("motor-speed", "irf9540n", "pmos-for-nmos"),
    ("door-alarm", "bc547", None), ("motor-speed", "irlz44n", None),
])
def test_a_transistor_of_the_other_kind_is_told_as_that(id_: str, other: str, told: str | None) -> None:
    """A BC557 out of the same drawer as the BC547: its legs are where they ought to be, and to look
    for two that are swapped would lead nowhere."""
    drawn = given(id_).document
    changed = replace(drawn, parts=tuple(stock("Q1", other) if p.ref == "Q1" else p for p in drawn.parts))
    (report,) = detect_mcus(changed, LOOKUP)
    job = find_job(drawn, report)
    assert job is not None
    simulation = Simulation(changed, LOOKUP, window=1.0, programs={report.ref: job_program(job, report)})
    assert simulation.advance(0.5)
    assert codes(simulation) == ({told} if told else set())
