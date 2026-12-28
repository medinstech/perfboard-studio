"""An LM3914 in the simulation (src/perfboard_studio/simmeter.py), with its ten LEDs and the two
resistors of its sheet's first circuit: a meter with no program."""

from __future__ import annotations

import pytest

from perfboard_studio.simulation import Simulation

from .test_simulation import LOOKUP, R, circuit, codes, part, pins_of, stock, volts


def meter(signal: str, *, dot: bool = False, supply: str = "9V", top: str = "REF") -> Simulation:
    """1.2k and 3.6k: some 5.4 V at the top of the scale, and 15 mA for each LED."""
    u, bar = pins_of("lm3914"), pins_of("led-bargraph-10")
    rail = f"P{supply}"
    nets = {
        rail: f"J1.1 U1.{u['V+']} " + " ".join(f"D1.{bar[f'A{k}']}" for k in range(1, 11)),
        "GND": f"J1.2 J2.2 U1.{u['V-']} U1.{u['RLO']} R2.2",
        "SIG": f"J2.1 U1.{u['SIG']}", "REF": f"U1.{u['REFOUT']} R1.1", "ADJ": f"U1.{u['REFADJ']} R1.2 R2.1",
        **{f"K{k}": f"D1.{bar[f'K{k}']} U1.{u[f'LED{k}']}" for k in range(1, 11)},
    }
    nets[rail if top == "supply" else top] += f" U1.{u['RHI']}"
    if not dot:
        nets[rail] += f" U1.{u['MODE']}"
    simulation = Simulation(circuit(
        [stock("J1", "power-header-2", supply), stock("J2", "power-header-2", signal), stock("U1", "lm3914"),
         stock("D1", "led-bargraph-10"), part("R1", "1.2k", R), part("R2", "3.6k", R)], **nets), LOOKUP)
    assert simulation.advance(0.4), simulation.error
    assert not simulation.skipped
    return simulation


def lit(simulation: Simulation, least: float = 1e-3) -> list[int]:
    lamps = simulation.models["D1"].lamps
    return [k for k, (_, _, diode) in enumerate(lamps, 1) if diode.currents(simulation.volts)[0] > least]


@pytest.mark.parametrize(("signal", "count"), [("0.3V", 0), ("0.6V", 1), ("2.6V", 4), ("4.9V", 9), ("6V", 10)])
def test_as_many_leds_are_lit_as_the_voltage_is_high(signal: str, count: int) -> None:
    bar, dot = meter(signal), meter(signal, dot=True)
    assert lit(bar) == list(range(1, count + 1))
    assert lit(dot) == [count] * (count > 0)
    assert not bar.findings and not dot.findings


def test_two_resistors_set_the_top_of_the_scale_and_the_current() -> None:
    simulation = meter("6V")
    # 1.28 V on R1, the same current through R2, and what comes out of REFADJ through it as well.
    top = volts(simulation, "REF")
    assert top == pytest.approx(1.28 * (1 + 3.6 / 1.2) + 75e-6 * 3600, abs=0.01)
    drawn = 1.28 / 1200 + top / 12e3
    for _, _, diode in simulation.models["D1"].lamps:
        assert diode.currents(simulation.volts)[0] == pytest.approx(10 * drawn, rel=0.02)
    amps = simulation.reading("U1").amps
    assert amps == pytest.approx(100 * drawn, rel=0.02)


def test_a_dot_is_never_dark_between_two_leds() -> None:
    simulation = meter("2.6964V", dot=True)
    lamps = simulation.models["D1"].lamps
    amps = [diode.currents(simulation.volts)[0] for _, _, diode in lamps]
    assert lit(simulation, 1e-4) and sum(amps[3:5]) == pytest.approx(15.2e-3, rel=0.05)


def test_a_scale_up_to_its_own_supply_never_fills() -> None:
    """SIG is followed up to a volt and a half under the supply, and no further."""
    assert lit(meter("5V", supply="5V", top="supply")) == list(range(1, 8))


def test_a_bar_from_twenty_volts_is_too_hot_for_the_chip() -> None:
    hot = meter("6V", supply="20V")
    assert hot.advance(1.0) and "over-power" in codes(hot)
    assert "over-voltage" in codes(meter("6V", supply="30V"))
