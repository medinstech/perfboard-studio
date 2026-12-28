"""The ready programs on an ESP32, a Pico and the like, whose own chip is not simulated
(src/perfboard_studio/standin.py)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace

import pytest
from PySide6.QtWidgets import QPushButton

from perfboard_studio import boardtester
from perfboard_studio.catalog import catalog_part
from perfboard_studio.firmware import McuReport, detect_mcus
from perfboard_studio.jobs import find_job
from perfboard_studio.simchip import _STOOD_IN, Program, stand_in_amps, stand_in_pins
from perfboard_studio.simulation import Simulation
from perfboard_studio.standin import _places, board_test, job_program
from tests.test_jobs import given
from tests.test_livesheet import opened  # noqa: F401 -- a fixture
from tests.test_simulation import LOOKUP, R, circuit, part, stock

BOARDS = ("esp32-devkitc", "raspberry-pi-pico", "blue-pill")


def around(circuit_: str, board: str) -> tuple[Simulation, McuReport, Program]:
    doc = given(circuit_, board).document
    [report] = detect_mcus(doc, LOOKUP)
    job = find_job(doc, report)
    assert job is not None
    program = job_program(job, report)
    assert program is not None
    return Simulation(doc, LOOKUP, window=2.0, programs={report.ref: program}), report, program


@pytest.mark.parametrize("board", BOARDS)
def test_the_traffic_light_runs_from_the_boards_own_pins(board: str) -> None:
    run, report, _ = around("traffic-light", board)
    assert run.advance(0.5)
    assert run.chips[report.ref].take_sent() == b"red\r\n"
    volts = sorted(run.volts[run.node_of(report.ref, pin.pin_number)] for pin in report.pins if pin.role == "led")
    assert 2.8 < volts[-1] < 3.31 and volts[-2] < 0.2, "one lamp, and no 5 V on a 3.3 V board"
    assert not run.findings and ("chip-stand-in" in {code for _, code in run.notes})


@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize(("circuit_", "says"), [
    ("distance-alarm", b"29.0"), ("card-gate", b"hold a card"), ("oven-thermometer", b"25.00"),
    ("desk-clock", b"00:00:01"), ("plant-watering", b"soil "), ("mp3-player", b"playing"),
])
def test_what_is_on_each_kind_of_wire_answers(circuit_: str, says: bytes, board: str) -> None:
    run, report, _ = around(circuit_, board)
    assert run.advance(1.5)
    assert says in run.chips[report.ref].take_sent()


def test_what_it_needs_inside_the_chip_is_on_the_chips_own_pins() -> None:
    _, report, program = around("temperature-logger", "esp32-devkitc")
    named = {pin.pin_number: pin.pin_name for pin in report.pins}
    at = {named[number]: chip for chip, number in program.seat}
    # SCK, MOSI and MISO are PB5, PB3 and PB4; SDA and SCL PC4 and PC5.
    assert (at["IO18"], at["IO23"], at["IO19"], at["IO21"], at["IO22"]) == (5, 3, 4, 12, 13)
    assert len({chip for chip, _ in program.seat}) == len(program.seat) == len(report.pins)
    assert not {16, 17, 14} & set(at.values()), "its serial port and its reset are not given out"


def test_more_wires_than_it_has_pins_is_no_program() -> None:
    _, report, _ = around("traffic-light", "esp32-devkitc")
    many = replace(report, pins=tuple(
        replace(report.pins[0], macro_name=f"PIN_{k}", pin_number=str(k)) for k in range(21)))
    assert _places(many) is None and board_test(many) is None
    fits = replace(many, pins=many.pins[:18])
    places = _places(fits)
    assert places is not None and len(set(places.values())) == 18


def test_a_nanos_program_is_its_own() -> None:
    doc = given("traffic-light").document
    [report] = detect_mcus(doc, LOOKUP)
    job = find_job(doc, report)
    assert job is not None and job_program(job, report) == boardtester.job_program(job, report)
    assert board_test(report) == boardtester.board_test(report)


def test_without_a_ready_program_its_pins_are_set_by_hand() -> None:
    doc = given("traffic-light", "esp32-devkitc").document
    for programs in ({}, {"U1": Program("another", b"\xff" * 32768)}):
        run = Simulation(doc, LOOKUP, window=0.1, programs=programs)
        assert run.advance(0.05)
        assert [entry.ref for entry in run.stand_ins] == ["U1"] and not run.programmable
        assert not run.chips and run.drives_that_turn_on("U1")
        assert ("U1", "module") in {(entry.ref, entry.reason) for entry in run.skipped}


@pytest.mark.parametrize("id_", _STOOD_IN)
def test_every_board_it_stands_in_for_has_the_pins_named(id_: str) -> None:
    part = catalog_part(id_)
    assert part is not None
    names = {number: name.upper() for number, name in stock("U1", id_).pin_names}
    pins = stand_in_pins(id_, names, set())
    assert pins is not None and pins.supply is not None and pins.ground is not None
    assert (pins.raw is None) == (id_ == "esp-01") and 0.005 < stand_in_amps(id_) < 0.2
    # Of several, the one the circuit uses.
    grounds = [number for number, name in names.items() if name == "GND"]
    wired = stand_in_pins(id_, names, {grounds[-1]})
    assert wired is not None and wired.ground == grounds[-1]


def test_five_volts_on_its_pin_are_told_by_the_name_on_the_board() -> None:
    run, report, _ = around("traffic-light", "esp32-devkitc")
    names = {pin.pin_name: pin.pin_number for pin in report.pins}
    pin, number = next(iter(names.items()))
    doc = given("traffic-light", "esp32-devkitc").document
    [net] = [net for net in doc.nets if any((n.component_ref, n.pin) == ("U1", number) for n in net.nodes)]
    fed = circuit([stock("J9", "power-header-2", "5V")], A="J9.1", B="J9.2")
    ground = next(net for net in doc.nets if net.net_class == "ground")
    plus, minus = (n for made in fed.nets for n in made.nodes)
    doc = replace(doc, parts=(*doc.parts, *fed.parts), nets=tuple(
        replace(n, nodes=(*n.nodes, plus)) if n is net
        else replace(n, nodes=(*n.nodes, minus)) if n is ground else n for n in doc.nets))
    run = Simulation(doc, LOOKUP, window=0.1, programs=dict([(report.ref, around("traffic-light", "esp32-devkitc")[2])]))
    run.advance(0.1)
    assert pin in {finding.pin for finding in run.findings if finding.code in ("pin-overvoltage", "pin-overload")}


def test_the_window_offers_it_and_runs_it(opened) -> None:  # noqa: F811
    window = opened(given("traffic-light", "esp32-devkitc").document)
    try:
        said = [button.text() for button in window._knobs.findChildren(QPushButton)]
        assert "Try Every Part" in said and not {"Load Program…", "Write Your Own…"} & set(said)
        window.run_job("U1")
        window.timer.stop()
        assert window.simulation is not None and window.simulation.advance(0.4)
        assert window.simulation.chips["U1"].take_sent() == b"red\r\n"
        window._take_out("U1")
        assert not window.simulation.chips and window.simulation.drives_that_turn_on("U1")
    finally:
        window.close()


def test_a_board_with_nothing_ready_has_no_row(opened) -> None:  # noqa: F811
    doc = circuit([stock("U1", "esp32-devkitc"), stock("D1", "1n4007")],
                  GND="U1.14 D1.1", X="U1.29 D1.2")
    window = opened(doc)
    try:
        assert window.simulation is not None and window.simulation.stand_ins and not window._standing
        assert "Try Every Part" not in [b.text() for b in window._knobs.findChildren(QPushButton)]
    finally:
        window.close()


@pytest.mark.parametrize(("pin", "volts", "told"), [
    ("PB7", "5V", False), ("PB7", "9V", True), ("PA5", "5V", True), ("PB5", "5V", True)])
def test_a_blue_pills_pin_marked_for_five_volts_takes_them(pin: str, volts: str, told: bool) -> None:
    """Every ready circuit with a 5 V display on its I2C pins was told that it breaks the board."""
    board = stock("A1", "blue-pill")
    at = {name: number for number, name in board.pin_names}
    doc = circuit(
        [board, stock("J1", "power-header-2", "3.3V"), stock("J2", "power-header-2", volts),
         part("R1", "10k", R), part("R2", "1k", R), stock("D1", "led-5mm")],
        P3V3=f"J1.1 A1.{at['3V3']}", GND=f"J1.2 J2.2 D1.2 A1.{at['GND']}", HIGH="J2.1 R1.1", IN=f"R1.2 A1.{at[pin]}",
        LIT=f"A1.{at['PC13']} R2.1", LED="R2.2 D1.1")
    (report,) = detect_mcus(doc, LOOKUP)
    program = board_test(report)
    assert program is not None
    run = Simulation(doc, LOOKUP, window=0.5, programs={"A1": program})
    run.advance(0.5)
    assert (("pin-overvoltage", pin) in {(f.code, f.pin) for f in run.findings}) is told
