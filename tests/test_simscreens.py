"""The graphic displays on SPI, sent their bytes by a program."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from perfboard_studio.simbus import ColourScreen, DotScreen
from perfboard_studio.simscreens import _ILI9341, _ST7735, _ST7789_SMALL, ColourPanel, Ear, Pcd8544
from perfboard_studio.simulation import Simulation
from tests.test_simchip import on, program
from tests.test_simulation import LOOKUP, R, circuit, part, pins_of, stock

RED = 0xF800


def told(panel: ColourPanel, command: int, *data: int) -> None:
    panel.take(command, False)
    for value in data:
        panel.take(value, True)


def awake(glass, way: int = 0xC0) -> ColourPanel:
    panel = ColourPanel(glass)
    told(panel, 0x11)
    told(panel, 0x29)
    told(panel, 0x36, way)
    return panel


def dot(screen: ColourScreen, x: int, y: int) -> int:
    at = 2 * (y * screen.width + x)
    return int.from_bytes(screen.pixels[at : at + 2], "little")


def red_at(screen: ColourScreen) -> set[tuple[int, int]]:
    return {(x, y) for y in range(screen.height) for x in range(screen.width)
            if dot(screen, x, y) == RED}


def place(panel: ColourPanel, x: int, y: int) -> None:
    told(panel, 0x2A, 0, x, 0, x)
    told(panel, 0x2B, 0, y, 0, y)
    told(panel, 0x2C, RED >> 8, RED & 255)


# -- the controllers ----------------------------------------------------------


@pytest.mark.parametrize(
    ("glass", "way", "offset", "seen", "turned"),
    [
        # As Adafruit's libraries set each of them for rotation 0 and up.
        (_ST7735, 0xC0, (0, 0), (3, 5), 0),
        (_ST7735, 0xA0, (0, 0), (122, 3), 1),
        (_ST7735, 0x00, (0, 0), (124, 154), 2),
        (_ST7735, 0x60, (0, 0), (5, 156), 3),
        (_ILI9341, 0x48, (0, 0), (3, 5), 0),
        (_ILI9341, 0x28, (0, 0), (234, 3), 1),
        (_ILI9341, 0x88, (0, 0), (236, 314), 2),
        (_ILI9341, 0xE8, (0, 0), (5, 316), 3),
        (_ST7789_SMALL, 0xC0, (53, 40), (3, 5), 0),
        (_ST7789_SMALL, 0xA0, (40, 52), (129, 3), 1),
        (_ST7789_SMALL, 0x60, (40, 53), (5, 236), 3),
    ],
)
def test_a_dot_is_where_the_programs_way_up_puts_it(glass, way, offset, seen, turned) -> None:
    panel = awake(glass, way)
    if glass.inverted:
        told(panel, 0x21)
    place(panel, 3 + offset[0], 5 + offset[1])
    screen = panel.screen(1.0)
    assert red_at(screen) == {seen} and screen.turned == turned


def test_a_module_that_uses_the_chips_whole_memory_is_found_out_by_its_first_picture() -> None:
    panel = awake(_ST7735)
    told(panel, 0x2A, 0, 2, 0, 129)
    told(panel, 0x2B, 0, 1, 0, 160)
    told(panel, 0x2C, *(RED >> 8, RED & 255) * 128 * 160)
    assert len(red_at(panel.screen(1.0))) == 128 * 160


def test_a_colour_display_shows_nothing_asleep_unlit_or_switched_off() -> None:
    panel = awake(_ST7735)
    place(panel, 0, 0)
    assert panel.screen(1.0).level == 1.0 and panel.screen(0.0).level == 0.0
    told(panel, 0x10)
    assert not red_at(panel.screen(1.0))
    told(panel, 0x11)
    assert red_at(panel.screen(1.0))
    told(panel, 0x28)
    assert panel.screen(1.0).level == 0.0


def test_a_dot_may_come_in_three_bytes_and_be_turned_into_its_opposite() -> None:
    panel = awake(_ILI9341, 0x48)
    told(panel, 0x3A, 0x66)
    told(panel, 0x2C, 0xFC, 0, 0)
    assert dot(panel.screen(1.0), 0, 0) == RED
    told(panel, 0x21)
    assert dot(panel.screen(1.0), 0, 0) == RED ^ 0xFFFF


def test_the_5110_counts_along_or_down_and_shows_by_its_contrast() -> None:
    lcd = Pcd8544()
    lcd.take(0xFF, True)
    assert not lcd.on and lcd.screen(1.0).level == 0.0
    for command in (0x21, 0x80 | 0x38, 0x20, 0x0C, 0x80 | 83, 0x40):
        lcd.take(command, False)
    lcd.take(0x01, True)
    lcd.take(0x02, True)
    shown = lcd.screen(1.0)
    assert shown.level == 1.0 and shown.shade == 0.0
    assert (shown.pages[0], shown.pages[83], shown.pages[84]) == (0xFF, 1, 2)
    for command in (0x22, 0x80, 0x45):
        lcd.take(command, False)
    lcd.take(0x04, True)
    lcd.take(0x08, True)
    assert (lcd.ram[5 * 84], lcd.ram[1]) == (4, 8)
    for command in (0x21, 0x80 | 0x7F, 0x20, 0x0D):
        lcd.take(command, False)
    assert lcd.screen(1.0).shade == 1.0 and lcd.screen(1.0).pages[1] == 8 ^ 255


# -- in the circuit -----------------------------------------------------------

_TFT = pins_of("st7735-tft-18")
_LCD = pins_of("nokia-5110")


def drawn(module: str, more=(), low: tuple[str, ...] = (), swap: bool = False, **nets) -> Simulation:
    names = _TFT if module == "st7735-tft-18" else _LCD
    clock, data, dc, rst = (
        ("SCK", "SDA", "A0", "RESET") if names is _TFT else ("CLK", "DIN", "DC", "RST")
    )
    if swap:
        clock, data = data, clock
    lamp = names["LED" if names is _TFT else "LIGHT"]
    wires = {
        "SCK": f"{on('D13')} J1.{names[clock]}", "MOSI": f"{on('D11')} J1.{names[data]}",
        "SEL": f"{on('D10')} J1.{names['CS' if names is _TFT else 'CE']}",
        "DC": f"{on('D8')} J1.{names[dc]}", "RES": f"{on('D9')} J1.{names[rst]}",
        "P3V3": f"{on('3V3')} J1.{names['VCC']} J1.{lamp}",
        "GND": f"{on('GND', *low)} J1.{names['GND']}", "P5V": on("+5V"),
    }
    for name, pins in nets.items():
        wires[name] = f"{wires[name]} {pins}" if pins[0] != "=" else pins[1:]
    doc = circuit([stock("A1", "arduino-nano"), stock("J1", module), *more], **wires)
    simulation = Simulation(doc, LOOKUP, window=0.01, programs={"A1": program("draw")})
    assert simulation.advance(0.02)
    return simulation


def test_a_program_draws_on_a_colour_display() -> None:
    simulation = drawn("st7735-tft-18")
    screen = simulation.screen("J1")
    assert isinstance(screen, ColourScreen) and screen.level > 0.9 and screen.turned == 0
    assert red_at(screen) == {(x, y) for x in range(10, 22) for y in range(20, 26)}
    assert ("J1", "display-colour") in simulation.notes
    assert not simulation.findings
    lying = drawn("st7735-tft-18", low=("D3",)).screen("J1")
    assert lying.turned == 1
    assert red_at(lying) == {(127 - y, x) for x in range(10, 22) for y in range(20, 26)}


@pytest.mark.parametrize("low", [("D2",), ("D2", "D4")])
def test_a_program_draws_on_a_5110_by_its_port_and_by_hand(low: tuple[str, ...]) -> None:
    screen = drawn("nokia-5110", low=low).screen("J1")
    assert isinstance(screen, DotScreen) and screen.level == 1.0 and screen.glass == 1.0
    assert [at for at, byte in enumerate(screen.pages) if byte] == [168, 169, 170]


@pytest.mark.parametrize("low", [("D2",), ("D2", "D4"), ()])
def test_the_circuit_carries_the_picture_where_the_chip_cannot(
    low: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    module = "nokia-5110" if low else "st7735-tft-18"
    straight = drawn(module, low=low)
    monkeypatch.setattr(Simulation, "_pins_near", lambda *_: [])
    through = drawn(module, low=low)
    assert straight.models["J1"].spi.ear.direct and not through.models["J1"].spi.ear.direct
    assert through.screen("J1") == straight.screen("J1")


def test_what_else_is_on_its_wires_still_sees_them_move() -> None:
    simulation = drawn("st7735-tft-18", more=[part("R1", "1k", R), stock("U1", "mcp3008")],
                       SCK=f"U1.{pins_of('mcp3008')['CLK']}", P5V="R1.1")
    chip = simulation.chips["A1"].chip
    assert chip.shared == {5} and chip.on_byte is None
    assert len(red_at(simulation.screen("J1"))) == 72


def test_it_is_heard_behind_a_resistor_in_every_wire() -> None:
    names = pins_of("nokia-5110")
    wires = {"SCK": ("D13", "CLK"), "MOSI": ("D11", "DIN"), "SEL": ("D10", "CE"),
             "DC": ("D8", "DC"), "RES": ("D9", "RST")}
    more, nets = [], {}
    for k, (net, (pin, name)) in enumerate(wires.items(), 1):
        more.append(part(f"R{k}", "10k", R))
        nets[net] = f"{on(pin)} R{k}.1"
        nets[net + "_L"] = f"J1.{names[name]} R{k}.2"
    doc = circuit(
        [stock("A1", "arduino-nano"), stock("J1", "nokia-5110"), *more],
        P5V=on("+5V"), P3V3=f"{on('3V3')} J1.{names['VCC']}",
        GND=f"{on('GND', 'D2')} J1.{names['GND']}", **nets,
    )
    simulation = Simulation(doc, LOOKUP, window=0.01, programs={"A1": program("draw")})
    assert simulation.advance(0.02)
    screen = simulation.screen("J1")
    assert simulation.models["J1"].spi.ear.direct
    assert [at for at, byte in enumerate(screen.pages) if byte] == [168, 169, 170]
    assert screen.glass == 0.0  # LIGHT is left open


def codes(simulation: Simulation) -> list[str]:
    return [finding.code for finding in simulation.findings]


def test_a_colour_display_with_no_backlight_says_so() -> None:
    simulation = drawn("st7735-tft-18", P3V3=f"={on('3V3')} J1.{_TFT['VCC']}")
    assert simulation.screen("J1").level == 0.0
    assert "display-unlit" in codes(simulation)


def test_wires_the_wrong_way_round_are_said(monkeypatch: pytest.MonkeyPatch) -> None:
    from perfboard_studio import simscreens

    monkeypatch.setattr(simscreens, "_ENOUGH", 50)
    assert "display-hears-nothing-spi" in codes(drawn("st7735-tft-18", low=("D4",), swap=True))
    assert "display-hears-nothing-spi" not in codes(drawn("st7735-tft-18", low=("D4",)))


def test_a_display_reset_again_has_yet_to_hear_its_start() -> None:
    """A sketch that starts it anew every round was told that it hears nothing."""
    ear = Ear(Pcd8544())
    ear.level = lambda which: which == "reset"
    for _ in range(600):
        ear.byte(0)
    assert ear.heard == 4800
    ear.edge("reset", False)
    assert ear.heard == 0
