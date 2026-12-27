"""A strip of WS2812B LEDs (src/perfboard_studio/simpixels.py)."""

from __future__ import annotations

import pytest

from perfboard_studio.simbus import Lights
from perfboard_studio.simpixels import MOST_LEDS, Pixels, leds_in
from perfboard_studio.simulation import Simulation

from .test_simchip import on, program
from .test_simulation import LOOKUP, R, circuit, codes, part, pins_of, stock

US = 1e-6


def send(pixels: Pixels, at: float, *data: int) -> float:
    for byte in data:
        for k in reversed(range(8)):
            pixels.pulse(at, True)
            pixels.pulse(at + (0.8 if byte >> k & 1 else 0.4) * US, False)
            at += 1.25 * US
    return at


def test_green_comes_first_and_a_silence_starts_over() -> None:
    pixels = Pixels(None)
    at = send(pixels, 0.0, 1, 2, 3, 4, 5, 6)
    assert pixels.colours == ((2, 1, 3), (5, 4, 6))
    # Straight on it is the next LED; after a silence the first one again.
    at = send(pixels, at, 7, 8, 9)
    assert pixels.colours[2] == (8, 7, 9)
    send(pixels, at + 300 * US, 10, 11, 12)
    assert pixels.colours == ((11, 10, 12), (5, 4, 6), (8, 7, 9))


def test_a_strip_is_no_longer_than_it_says() -> None:
    pixels = Pixels(2)
    assert pixels.colours == ((0, 0, 0),) * 2
    send(pixels, 0.0, *range(1, 13))
    assert pixels.colours == ((2, 1, 3), (5, 4, 6))
    endless = Pixels(None)
    send(endless, 0.0, *([1] * (3 * MOST_LEDS + 30)))
    assert len(endless.colours) == MOST_LEDS


@pytest.mark.parametrize(("value", "count"), [
    ("WS2812B", None), ("WS2812B x8", 8), ("WS2812B 30 LED", 30), ("16x WS2812", 16),
    ("NeoPixel 24 pixels", 24), ("WS2812B 5V", None), (None, None),
])
def test_how_many_there_are_is_read_off_the_value(value: str | None, count: int | None) -> None:
    assert leds_in(value) == count


def board(value: str = "WS2812B x8", rail: str = "P5V"):
    p = pins_of("ws2812b-strip")
    return circuit(
        [stock("A1", "arduino-nano"), stock("J1", "ws2812b-strip", value), part("R1", "330", R)],
        **{rail: f"{on('+5V')} J1.{p['+5V']}"}, GND=f"{on('GND')} J1.{p['GND']}",
        OUT=f"{on('D6')} R1.1", IN=f"R1.2 J1.{p['DIN']}",
    )


@pytest.mark.parametrize("window", [0.05, 5.0])
def test_a_program_colours_a_strip_behind_its_resistor(window: float) -> None:
    simulation = Simulation(board(), LOOKUP, window=window, programs={"A1": program("pixels")})
    simulation.advance(0.1)
    screen = simulation.screen("J1")
    assert isinstance(screen, Lights)
    assert screen.colours == (
        (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (20, 0, 0),
        *((0, 0, 0),) * 3,
    )
    drawn = simulation.models["J1"].read(simulation.volts).amps
    assert drawn == pytest.approx(0.008 + 0.02 * (6 + 20 / 255), rel=0.02)
    assert not simulation.findings


def test_more_than_a_usb_port_gives_is_told() -> None:
    simulation = Simulation(
        board("WS2812B x30"), LOOKUP, window=0.5, programs={"A1": program("pixels")}
    )
    simulation.advance(0.5)
    assert not simulation.findings
    # Thirty at their whitest are 1.8 A.
    strip = simulation.models["J1"].strip
    assert strip is not None
    at = 0.6
    for _ in range(30 * 24):
        strip.pulse(at, True)
        strip.pulse(at + 0.8 * US, False)
        at += 1.25 * US
    simulation.advance(1.0)
    assert codes(simulation) == {"usb-overload"}
    [finding] = simulation.findings
    assert finding.ref == "A1" and finding.numbers["limit"] == 0.5


def test_a_strip_switched_off_forgets_and_is_dark() -> None:
    simulation = Simulation(board(), LOOKUP, window=0.5, programs={"A1": program("pixels")})
    simulation.advance(0.1)
    [supply] = simulation.supplies
    simulation.set_supply(supply.id, 5.0, False)
    simulation.advance(0.3)
    assert simulation.screen("J1") == Lights(())


def test_two_strips_on_one_pin_show_the_same() -> None:
    p = pins_of("ws2812b-strip")
    simulation = Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("J1", "ws2812b-strip"), stock("J2", "ws2812b-strip")],
        P5V=f"{on('+5V')} J1.{p['+5V']} J2.{p['+5V']}",
        GND=f"{on('GND')} J1.{p['GND']} J2.{p['GND']}",
        IN=f"{on('D6')} J1.{p['DIN']} J2.{p['DIN']}",
    ), LOOKUP, programs={"A1": program("pixels")})
    simulation.advance(0.02)
    first, second = simulation.screen("J1"), simulation.screen("J2")
    assert first == second and isinstance(first, Lights) and first.colours[0] == (255, 0, 0)
