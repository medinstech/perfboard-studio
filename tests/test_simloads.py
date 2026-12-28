"""Small loads of two wires people own (src/perfboard_studio/simparts.py): a vibration motor, a pump
that lies in the water and two fans, each held to what its sheet says it takes."""

from __future__ import annotations

from dataclasses import replace

import pytest

from perfboard_studio.model import PerfDocument
from perfboard_studio.simulation import Drive, Simulation

from .test_simulation import BY_ID, LOOKUP, circuit, codes, part, stock

COIN, PUMP, FAN5, FAN12 = "Vibration motor", "Water pump 3V", "Fan 5V", "Fan 12V"


def across(value: str, volts: str, *, turned: bool = False) -> PerfDocument:
    fan = value.startswith("Fan")
    load = replace(part("M1", value, "wire-2"), symbol="motor",
                   pin_names=(("1", "Red"), ("2", "Black")) if fan else (("1", "A"), ("2", "B")))
    plus, minus = ("2", "1") if turned else ("1", "2")
    return circuit([stock("J1", "power-header-2", volts), load], VP=f"J1.1 M1.{plus}", GND=f"J1.2 M1.{minus}")


def run(value: str, volts: str, *, turned: bool = False, seconds: float = 3.0) -> Simulation:
    simulation = Simulation(across(value, volts, turned=turned), LOOKUP, window=1.0)
    simulation.advance(seconds)
    return simulation


@pytest.mark.parametrize(("value", "volts", "milliamps", "state"), [
    (COIN, "2V", 40, "shaking"), (COIN, "3V", 60, "shaking"), (COIN, "4V", 80, "shaking"), (COIN, "5V", 100, "shaking"),
    (PUMP, "3V", 120, "pumping"), (PUMP, "4.5V", 180, "pumping"),
    (FAN5, "5V", 100, "turning"), (FAN12, "12V", 70, "turning"),
])
def test_each_takes_what_its_sheet_says(value: str, volts: str, milliamps: float, state: str) -> None:
    simulation = run(value, volts)
    reading = simulation.reading("M1")
    assert reading is not None and reading.amps is not None
    assert reading.amps * 1000 == pytest.approx(milliamps, rel=0.03)
    assert reading.state == state and not simulation.findings and not simulation.skipped
    assert (reading.rpm is not None) is value.startswith("Fan")
    if reading.rpm is not None:
        assert reading.rpm == pytest.approx(8000, rel=0.02)


@pytest.mark.parametrize(("value", "volts", "most"), [(COIN, "3V", 120), (FAN5, "5V", 300), (FAN12, "12V", 90)])
def test_it_takes_no_more_than_its_sheet_allows_as_it_starts(value: str, volts: str, most: float) -> None:
    simulation = Simulation(across(value, volts), LOOKUP, window=1.0)
    taken = []
    for k in range(1, 200):
        simulation.advance(k * 0.002)
        reading = simulation.reading("M1")
        assert reading is not None and reading.amps is not None
        taken.append(reading.amps * 1000)
    assert taken[-1] * 1.1 < max(taken) <= most * 1.01


@pytest.mark.parametrize(("value", "volts", "state"), [(COIN, "3V", "shaking"), (PUMP, "3V", "pumping")])
def test_a_brushed_one_goes_either_way_round(value: str, volts: str, state: str) -> None:
    simulation = run(value, volts, turned=True)
    reading = simulation.reading("M1")
    assert reading is not None and reading.state == state and not simulation.findings


@pytest.mark.parametrize(("value", "volts"), [(FAN5, "5V"), (FAN12, "12V")])
def test_a_fan_the_wrong_way_round_stands_still_and_says_so(value: str, volts: str) -> None:
    simulation = run(value, volts, turned=True)
    reading = simulation.reading("M1")
    assert reading is not None and reading.state == "still" and abs(reading.amps or 0.0) < 1e-3
    assert codes(simulation) == {"supply-reversed"}


@pytest.mark.parametrize(("value", "volts", "code"), [
    (FAN12, "5V", "fan-starved"), (FAN5, "12V", "over-voltage"), (COIN, "9V", "over-voltage"), (PUMP, "12V", "over-voltage")])
def test_a_supply_for_another_one_is_told(value: str, volts: str, code: str) -> None:
    simulation = run(value, volts)
    assert codes(simulation) == {code}
    if code == "fan-starved":
        reading = simulation.reading("M1")
        assert reading is not None and reading.state == "still"


@pytest.mark.parametrize("value", ["Fan 24V", "Pump 12V", "Air pump"])
def test_another_fan_or_pump_is_not_taken_for_a_toy_motor(value: str) -> None:
    simulation = run(value, "12V", seconds=0.1)
    assert not simulation.models.keys() & {"M1"}
    assert [(one.ref, one.reason) for one in simulation.skipped] == [("M1", "plugged-in")]


def test_a_terminal_named_after_a_fan_is_not_the_fan() -> None:
    doc = circuit([part("J1", "Fan 12V", "screw-terminal-2"), part("R1", "1k", "r-axial-4")],
                  VM="J1.1 R1.1", GND="J1.2 R1.2")
    assert "J1" not in Simulation(doc, LOOKUP).models


@pytest.mark.parametrize("diode", [True, False])
@pytest.mark.parametrize(("value", "state"), [(COIN, "shaking"), (FAN5, "turning"), (PUMP, "pumping")])
def test_a_transistor_turns_it_on_and_off(value: str, state: str, diode: bool) -> None:
    """As a ready circuit has it: behind a MOSFET that a program's pin works, at once and with PWM."""
    legs = {name: number for number, name in BY_ID["irlz44n"].pin_names}
    load = replace(part("M1", value, "wire-2"), symbol="motor", pin_names=(("1", "+"), ("2", "-")))
    parts = [stock("J1", "power-header-2", "5V"), part("J2", "SIG", "hdr-1x2"), load, stock("Q1", "irlz44n"),
             part("R1", "220", "r-axial-4")]
    nets = {"P5V": "J1.1 M1.1", "LOW": f"M1.2 Q1.{legs['D']}", "SIG": "J2.1 R1.1", "IN": f"R1.2 Q1.{legs['G']}",
            "GND": f"J1.2 J2.2 Q1.{legs['S']}"}
    if diode:
        ends = {name: number for number, name in BY_ID["1n4007"].pin_names}
        parts.append(stock("D1", "1n4007"))
        nets["LOW"] += f" D1.{ends['A']}"
        nets["P5V"] += f" D1.{ends['K']}"
    simulation = Simulation(circuit(parts, **nets), LOOKUP, window=1.0)

    def does(drive: Drive, until: float) -> str | None:
        simulation.set_drive("J2.1", drive)
        assert simulation.advance(until) and not simulation.lost
        reading = simulation.reading("M1")
        assert reading is not None
        return reading.state

    assert does(Drive("low"), 0.5) == "still"
    assert does(Drive("high"), 1.5) == state
    assert does(Drive("low"), 3.5) == "still"
    # The pump's winding wants its diode. A fan has none that kicks, and the coin motor's is small.
    assert codes(simulation) == ({"breakdown"} if value == PUMP and not diode else set())
    if diode:
        assert does(Drive("square", 5.0, 490.0), 4.0) == state
        assert not simulation.findings


@pytest.mark.parametrize("names", [("Black", "Red"), ("-", "+")])
def test_a_fan_is_read_by_its_wires_and_not_by_their_order(names: tuple[str, str]) -> None:
    doc = across(FAN12, "12V", turned=True)
    doc = replace(doc, parts=tuple(
        replace(one, pin_names=(("1", names[0]), ("2", names[1]))) if one.ref == "M1" else one for one in doc.parts))
    simulation = Simulation(doc, LOOKUP, window=1.0)
    simulation.advance(3.0)
    reading = simulation.reading("M1")
    assert reading is not None and reading.state == "turning" and not simulation.findings
