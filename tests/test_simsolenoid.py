"""A solenoid lock and a solenoid valve on their two wires, switched by a MOSFET."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from perfboard_studio.model import PerfDocument
from perfboard_studio.simulation import Simulation

from .test_simulation import R, circuit, codes, part, run, stock

LOCK, VALVE = "Solenoid lock 12V", "Solenoid valve 12V"
STATES = {LOCK: ("locked", "unlocked"), VALVE: ("valve-shut", "valve-open")}


def switched(what: str, diode: bool = True, on: str = "wire-2") -> PerfDocument:
    parts = [stock("J1", "power-header-2", "12V"), part("SOL1", what, on),
             stock("Q1", "irlz44n"), stock("SW1", "tact-6x6"), part("R1", "10k", R)]
    high, low = "J1.1 SOL1.1 SW1.1", "SOL1.2 Q1.2"
    if diode:
        parts.append(stock("D1", "1n4007"))
        low, high = f"{low} D1.2", f"{high} D1.1"
    return circuit(parts, P12V=high, LOW=low, GATE="Q1.1 SW1.2 R1.1", GND="J1.2 Q1.3 R1.2")


def straight(what: str, volts: str) -> PerfDocument:
    parts = [stock("J1", "power-header-2", volts), part("SOL1", what, "wire-2")]
    return circuit(parts, PLUS="J1.1 SOL1.1", GND="J1.2 SOL1.2")


def state(simulation: Simulation) -> str:
    reading = simulation.reading("SOL1")
    assert reading is not None
    return reading.state


@pytest.mark.parametrize("what", [LOCK, VALVE])
def test_it_moves_while_its_button_is_held(what: str) -> None:
    simulation = run(switched(what), 0.05, window=0.2)
    assert state(simulation) == STATES[what][0]
    simulation.set_control("SW1", 1)
    simulation.advance(0.15)
    assert state(simulation) == STATES[what][1]
    reading = simulation.reading("SOL1")
    assert reading is not None and reading.amps == pytest.approx(0.65 if what == LOCK else 0.32, rel=0.03)
    simulation.set_control("SW1", 0)
    simulation.advance(0.3)
    assert state(simulation) == STATES[what][0] and not codes(simulation)
    assert ("SOL1", "solenoid") in simulation.notes


@pytest.mark.parametrize("what", [LOCK, VALVE])
def test_without_a_diode_its_kick_breaks_the_transistor_down(what: str) -> None:
    simulation = run(switched(what, diode=False), 0.05, window=0.2)
    simulation.set_control("SW1", 1)
    simulation.advance(0.15)
    assert "breakdown" not in codes(simulation)
    simulation.set_control("SW1", 0)
    simulation.advance(0.25)
    assert [f.ref for f in simulation.findings if f.code == "breakdown"] == ["Q1"]


@pytest.mark.parametrize(("what", "volts", "moves"), [
    (LOCK, "9V", True), (LOCK, "7V", False), (VALVE, "6V", True), (VALVE, "5V", False)])
def test_it_moves_from_the_voltage_its_maker_says(what: str, volts: str, moves: bool) -> None:
    simulation = run(straight(what, volts), 0.1, window=0.2)
    assert state(simulation) == STATES[what][moves]
    assert set(codes(simulation)) == (set() if moves else {"coil-undervoltage"})


def test_too_high_a_voltage_is_told() -> None:
    assert "coil-overvoltage" in codes(run(straight(VALVE, "24V"), 0.3, window=0.2))
    assert not codes(run(straight("Solenoid valve 24V", "24V"), 0.3, window=0.2))


@pytest.mark.parametrize("what", [LOCK, VALVE])
def test_a_lock_held_too_long_is_told(what: str) -> None:
    simulation = run(straight(what, "12V"), 9.5, window=1.0)
    assert "lock-held" not in codes(simulation)
    simulation.advance(10.6)
    assert ("lock-held" in codes(simulation)) is (what == LOCK)


def test_a_terminal_that_speaks_of_one_does_not_feed_the_board() -> None:
    """A valve's own terminal, whose 12 V is what the valve is made for."""
    simulation = run(switched("Valve 12V", on="screw-terminal-2"), 0.05)
    assert [supply.label for supply in simulation.supplies] == ["J1"]
    assert [(one.ref, one.reason) for one in simulation.skipped] == [("SOL1", "plugged-in")]


@pytest.mark.parametrize(("value", "states"), [
    ("Solenoid kilit 12V", STATES[LOCK]), ("Selenoid vana 12V", STATES[VALVE]),
    ("Solenoid Valve", STATES[VALVE])])
def test_it_is_known_by_what_people_write(value: str, states: tuple[str, str]) -> None:
    assert state(run(straight(value, "12V"), 0.1)) == states[1]
