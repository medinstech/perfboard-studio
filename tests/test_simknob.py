"""Rotary encoders and the small LED boards (src/perfboard_studio/simknob.py)."""

from __future__ import annotations

import pytest

from perfboard_studio.simknob import MOST_CLICKS, clicks
from perfboard_studio.simulation import Simulation

from .test_simchip import on, program
from .test_simulation import LOOKUP, R, circuit, codes, part, pins_of, stock


def at(click: int) -> float:
    return 0.5 + click / MOST_CLICKS / 2


def encoder(kind: str = "ky-040-encoder"):
    """An encoder read by a program: the module on its own, the bare one held up by resistors."""
    p = pins_of(kind)
    parts = [stock("A1", "arduino-nano"), stock("J1", kind)]
    if kind == "ky-040-encoder":
        return circuit(
            parts, P5V=f"{on('+5V')} J1.{p['+']}", GND=f"{on('GND')} J1.{p['GND']}",
            A=f"{on('D2')} J1.{p['CLK']}", B=f"{on('D3')} J1.{p['DT']}",
            SW=f"{on('D4')} J1.{p['SW']}",
        )
    return circuit(
        [*parts, part("R1", "10k", R), part("R2", "10k", R)],
        P5V=f"{on('+5V')} R1.1 R2.1", GND=f"{on('GND')} J1.{p['C']}",
        A=f"{on('D2')} J1.{p['A']} R1.2", B=f"{on('D3')} J1.{p['B']} R2.2",
    )


def said(simulation: Simulation, seconds: float) -> list[str]:
    simulation.advance(simulation.time + seconds)
    return simulation.chips["A1"].take_sent().decode("ascii").split()


@pytest.mark.parametrize("kind", ["ky-040-encoder", "ec11-encoder"])
def test_a_program_counts_the_clicks_it_is_turned(kind: str) -> None:
    simulation = Simulation(encoder(kind), LOOKUP, window=1.0, programs={"A1": program("turn")})
    assert said(simulation, 0.05) == []
    simulation.set_control("J1", at(3))
    assert said(simulation, 0.1) == ["1", "2", "3"]
    simulation.set_control("J1", at(1))
    assert said(simulation, 0.1) == ["2", "1"]
    assert not simulation.findings


def test_its_button_reaches_the_program_and_springs_back() -> None:
    simulation = Simulation(encoder(), LOOKUP, window=1.0, programs={"A1": program("turn")})
    assert [(c.key, c.kind) for c in simulation.controls] == [("J1", "turn"), ("J1 SW", "button")]
    assert said(simulation, 0.05) == []
    simulation.set_control("J1 SW", 1.0)
    assert said(simulation, 0.05) == ["push"]
    simulation.set_control("J1 SW", 0.0)
    assert said(simulation, 0.05) == []


def test_where_it_stood_before_the_start_is_no_turn() -> None:
    simulation = Simulation(encoder(), LOOKUP, window=1.0, programs={"A1": program("turn")})
    simulation.set_control("J1", at(7))
    assert said(simulation, 0.2) == []
    simulation.set_control("J1", at(6))
    assert said(simulation, 0.05) == ["-1"]


def test_a_click_is_one_step_of_the_slider() -> None:
    assert [clicks(k / 100) for k in (0, 49, 50, 51, 100)] == [-MOST_CLICKS, -1, 0, 1, MOST_CLICKS]


def lights(kind: str, **pins: str):
    p = pins_of(kind)
    wired = {name: f"R{k}" for k, name in enumerate(pins, 1)}
    nets = {f"N{ref}": f"{ref}.2 J1.{p[name]}" for name, ref in wired.items()}
    return p, [stock("J1", kind), *(part(ref, "330", R) for ref in wired.values())], nets, wired


@pytest.mark.parametrize("kind", ["ky-009-rgb-led", "ky-016-rgb-led", "ky-011-two-colour-led"])
def test_each_colour_of_an_led_board_is_its_own_pin(kind: str) -> None:
    p, parts, nets, wired = lights(kind, R="", G="")
    simulation = Simulation(circuit(
        parts, P5V=f"{wired['G']}.1", GND=f"J1.{p['GND']} {wired['R']}.1", **nets
    ), LOOKUP)
    simulation.advance(0.05)
    lit = {lamp.which: lamp.level > 0.05 for lamp in simulation.lamps()}
    assert lit["G"] and not lit["R"]
    assert {lamp.colour for lamp in simulation.lamps() if lamp.which == "G"} == {"green"}


def test_an_led_board_with_no_resistor_is_told() -> None:
    p = pins_of("ky-016-rgb-led")
    simulation = Simulation(circuit(
        [stock("J1", "ky-016-rgb-led")], P5V=f"J1.{p['R']}", GND=f"J1.{p['GND']}"
    ), LOOKUP)
    simulation.advance(0.5)
    assert "led-over-current" in codes(simulation)


def test_the_lit_encoder_shares_its_supply_with_its_button() -> None:
    kind = "sparkfun-encoder-breakout"
    p, parts, nets, wired = lights(kind, BLUE="")
    simulation = Simulation(circuit(
        [*parts, part("R9", "10k", R)], P5V=f"J1.{p['COMMON']}",
        GND=f"{wired['BLUE']}.1 R9.1 J1.{p['C']}", PUSH=f"R9.2 J1.{p['SWITCH']}", **nets,
    ), LOOKUP)
    simulation.advance(0.05)
    assert [(lamp.which, lamp.colour) for lamp in simulation.lamps() if lamp.level > 0.05] == [("B", "blue")]
    node = next(n for n in simulation.nodes if n.name == "PUSH")
    assert simulation.trace[-1][1][node.index] < 0.1
    simulation.set_control("J1 SW", 1.0)
    simulation.advance(0.1)
    assert simulation.trace[-1][1][node.index] > 4.9
