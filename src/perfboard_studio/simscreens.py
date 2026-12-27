"""The graphic displays on SPI: the Nokia 5110's PCD8544, and the colour ones of an ST7735, an
ILI9341 or an ST7789.

A colour picture is some forty thousand bytes, and solving the circuit for each edge of each bit
would take a minute. So where such a display's clock, data and D/C are on the chip's own pins,
by themselves or behind a resistor, it hears them straight from the chip, in the chip's own time,
and a byte of its SPI port whole: those wires do not move on the scope, and a note says so. Where
anything else is between, it hears the edges in the circuit, slowly and just the same.

What each does with a byte is its controller's datasheet: Philips' PCD8544, Sitronix' ST7735S and
ST7789V, Ilitek's ILI9341. Of the settings of the glass itself, voltages and gamma, only the
contrast of the 5110 is kept, because a program can set that so that nothing is seen.

Hangs off ``simbus``, ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import re
from array import array
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Protocol

from .simbus import ColourScreen, DotScreen
from .simparts import (
    Alarm,
    PartModel,
    PartView,
    Reading,
    Spi,
    Unmodelled,
    Volts,
    node_of,
    supply_alarms,
)
from .simsolver import Capacitor, Discrete, Element, Resistor

#: How many bits a display may be sent and still show nothing before it says so. Starting one up
#: takes a hundred bytes at most.
_ENOUGH = 4000

#: What it hears, in the order that edges at the same moment are taken in: the clock last.
WIRES = ("reset", "cs", "dc", "data", "clock")


class Panel(Protocol):
    """A display's controller: what it makes of a byte."""

    def reset(self) -> None: ...
    def take(self, value: int, data: bool) -> None:
        """A byte, of the picture or a setting where ``data``, and otherwise a command."""
        ...

    @property
    def on(self) -> bool: ...


class Ear:
    """The end of the wires in a display: bits into bytes for its ``panel``."""

    def __init__(self, panel: Panel) -> None:
        self.panel = panel
        #: Where each wire stands now. Whoever joins it to a chip says where to look.
        self.level: Callable[[str], bool] = lambda _which: False
        #: Whether it hears a chip by itself, and the circuit's edges are not for it.
        self.direct = False
        self.heard = 0
        self._bits = self._count = 0

    def forget(self) -> None:
        self._bits = self._count = self.heard = 0
        self.panel.reset()

    def edge(self, which: str, high: bool) -> None:
        if which == "clock":
            if not high or self.level("cs") or not self.level("reset"):
                return
            self._bits = self._bits << 1 | self.level("data")
            self._count += 1
            if self._count == 8:
                value, self._bits, self._count = self._bits, 0, 0
                self.heard += 8
                self.panel.take(value, self.level("dc"))
        elif which == "cs":
            self._bits = self._count = 0
        elif which == "reset" and not high:
            # What it was sent before says nothing of whether it will be started again.
            self.forget()

    def byte(self, value: int) -> None:
        """Eight bits at once."""
        if self.level("cs") or not self.level("reset"):
            return
        self.heard += 8
        self.panel.take(value, self.level("dc"))


# ---------------------------------------------------------------------------
# The Nokia 5110
# ---------------------------------------------------------------------------


class Pcd8544:
    """84 x 48 dots, black on grey, eight to a byte."""

    def __init__(self) -> None:
        self.ram = bytearray(504)
        self.reset()

    def reset(self) -> None:
        # The RAM keeps what it had; after power-up that is noise, and here it is nothing.
        self._down = True
        self._column_first = self._extended = False
        self._x = self._y = 0
        self._shows = 0
        self.volts = 0

    def take(self, value: int, data: bool) -> None:
        if data:
            self.ram[self._y * 84 + self._x] = value
            if self._column_first:
                self._y = (self._y + 1) % 6
                self._x = (self._x + (self._y == 0)) % 84
            else:
                self._x = (self._x + 1) % 84
                self._y = (self._y + (self._x == 0)) % 6
        elif value & 0xF8 == 0x20:
            self._down = bool(value & 4)
            self._column_first = bool(value & 2)
            self._extended = bool(value & 1)
        elif self._extended:
            if value & 0x80:
                self.volts = value & 0x7F
        elif value & 0x80:
            self._x = min(value & 0x7F, 83)
        elif value & 0x40:
            self._y = min(value & 7, 5)
        elif value & 0xF8 == 8:
            self._shows = value & 5

    @property
    def on(self) -> bool:
        return not self._down and self._shows != 0

    def screen(self, light: float) -> DotScreen:
        """What is seen. Its liquid crystal wants some 5 to 7 V, which it makes itself from
        what the program says: too little and nothing shows, too much and all of it is black."""
        contrast = shade = 0.0
        if self.on:
            contrast = min(max((self.volts - 0x24) / 0x10, 0.0), 1.0)
            shade = min(max((self.volts - 0x48) / 0x20, 0.0), 1.0)
        pages = bytes(self.ram)
        if self._shows == 1:
            pages = b"\xff" * 504
        elif self._shows == 5:
            pages = bytes(byte ^ 255 for byte in pages)
        return DotScreen(84, 48, pages, round(contrast, 2), glass=light, shade=round(shade, 2))


# ---------------------------------------------------------------------------
# The colour ones
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Glass:
    """A colour display's memory, and which part of it is behind the glass."""

    width: int
    height: int
    #: (first column, first row) of the memory that is seen, and how much.
    left: int
    top: int
    across: int
    down: int
    #: The program's top, with its own first setting, is the memory's last row.
    upside_down: bool
    #: Its colours are the right ones when the program asks for them inverted.
    inverted: bool = False


_ST7735 = Glass(128, 160, 0, 0, 128, 160, True)
#: The same chip with its memory's whole size in use, which some of the modules are made with.
_ST7735_WIDE = Glass(132, 162, 2, 1, 128, 160, True)
_ILI9341 = Glass(240, 320, 0, 0, 240, 320, False)
_ST7789_SMALL = Glass(240, 320, 52, 40, 135, 240, True, True)


class ColourPanel:
    """An ST7735, an ST7789 or an ILI9341, which take the same commands. Red is red however the
    program orders the colours: which order the glass wants differs from one module to the next
    and nothing on them says which."""

    def __init__(self, glass: Glass) -> None:
        self._first = glass
        self._fit(glass)
        self.reset()

    def _fit(self, glass: Glass) -> None:
        self.glass = glass
        self.memory = array("H", bytes(2 * glass.width * glass.height))
        self._shown: ColourScreen | None = None

    def reset(self) -> None:
        self._command = 0
        self._given: list[int] = []
        self._sleeps, self._shows, self._inverts = True, False, False
        self._way = 0
        self._three = False
        self._columns = (0, self.glass.width - 1)
        self._rows = (0, self.glass.height - 1)
        self._begin()

    @property
    def on(self) -> bool:
        return self._shows and not self._sleeps

    def take(self, value: int, data: bool) -> None:
        if not data:
            self._command = value
            self._given = []
            if value == 0x2C:
                self._begin()
            elif value in (0x01, 0x10, 0x11, 0x20, 0x21, 0x28, 0x29):
                self._shown = None
                if value == 0x01:
                    self.reset()
                elif value < 0x20:
                    self._sleeps = value == 0x10
                elif value < 0x28:
                    self._inverts = value == 0x21
                else:
                    self._shows = value == 0x29
            return
        given = self._given
        if self._command == 0x2C:
            given.append(value)
            if len(given) == 2 + self._three:
                self._dot(
                    (given[0] & 0xF8) << 8 | (given[1] & 0xFC) << 3 | given[2] >> 3
                    if self._three else given[0] << 8 | given[1]
                )
                given.clear()
        elif self._command in (0x2A, 0x2B):
            given.append(value)
            if len(given) == 4:
                span = (given[0] << 8 | given[1], given[2] << 8 | given[3])
                if self._command == 0x2A:
                    self._columns = span
                else:
                    self._rows = span
                long = (self._command == 0x2A) == bool(self._way & 0x20)
                if self._first is _ST7735 and self.glass is _ST7735 and span[1] >= (160 if long else 128):
                    self._fit(_ST7735_WIDE)
        elif self._command == 0x36:
            self._way = value
        elif self._command == 0x3A:
            self._three = value & 7 == 6

    # -- where the next dot goes -------------------------------------------

    def _place(self, column: int, row: int) -> tuple[int, int]:
        """Where in the memory a place of the program's is."""
        if self._way & 0x20:
            column, row = row, column
        if self._way & 0x40:
            column = self.glass.width - 1 - column
        if self._way & 0x80:
            row = self.glass.height - 1 - row
        return column, row

    def _begin(self) -> None:
        self._row = self._rows[0]
        self._line()

    def _line(self) -> None:
        """Find the first dot of a row, and how far apart its dots are in the memory."""
        first, last = self._columns
        self._left = max(last - first + 1, 1)
        across, down = self._place(first, self._row)
        next_across, next_down = self._place(first + 1, self._row)
        wide, high = self.glass.width, self.glass.height
        self._at = down * wide + across
        self._step = (next_down - down) * wide + next_across - across
        ends = (self._place(last, self._row), (across, down))
        self._inside = all(0 <= x < wide and 0 <= y < high for x, y in ends)

    def _dot(self, colour: int) -> None:
        if self._inside:
            self.memory[self._at] = colour
            self._shown = None
        self._at += self._step
        self._left -= 1
        if not self._left:
            self._row = self._row + 1 if self._row < self._rows[1] else self._rows[0]
            self._line()

    # -- what is seen ------------------------------------------------------

    def screen(self, light: float) -> ColourScreen:
        light = light if self.on else 0.0
        if self._shown is None or self._shown.level != light:
            self._shown = self._seen(light)
        return self._shown

    def _seen(self, light: float) -> ColourScreen:
        glass, memory = self.glass, self.memory
        lines = range(glass.top, glass.top + glass.down)
        seen = array("H")
        if light:
            for y in reversed(lines) if glass.upside_down else lines:
                start = y * glass.width + glass.left
                seen.extend(memory[start : start + glass.across][::-1])
        else:
            seen = array("H", bytes(2 * glass.across * glass.down))
        if light and self._inverts != glass.inverted:
            seen = array("H", (dot ^ 0xFFFF for dot in seen))
        return ColourScreen(glass.across, glass.down, seen.tobytes(), light, self._turned())

    def _turned(self) -> int:
        """Quarter turns to the right that the program's picture stands at on the glass."""
        across, down = self._place(0, 0)
        next_across, next_down = self._place(1, 0)
        right, under = across - next_across, next_down - down
        if self.glass.upside_down:
            under = -under
        return {(1, 0): 0, (0, 1): 1, (-1, 0): 2, (0, -1): 3}[right, under]


# ---------------------------------------------------------------------------
# In the circuit
# ---------------------------------------------------------------------------


class _Wires(Discrete):
    """A display's supply and its wires, as the circuit has them."""

    state: tuple[bool, tuple[bool, ...]]

    def __init__(self, plus: int, minus: int, wires: Sequence[int | None], ear: Ear, lowest: float) -> None:
        self.nodes = (plus, minus, *(node for node in wires if node is not None))
        self._at = [k for k, node in enumerate(wires) if node is not None]
        #: One that has no such pin is never reset, or is always spoken to.
        self._rest = tuple(node is None and WIRES[k] == "reset" for k, node in enumerate(wires))
        self._ear = ear
        self._lowest = lowest
        self.state = (False, self._rest)
        self._fed = self._rest

    def level(self, which: str) -> bool:
        return self.state[1][WIRES.index(which)]

    def _margins(self, v: Volts) -> list[float]:
        ground = v[self.nodes[1]]
        # Behind its regulator or a level shifter it is at 3.3 V, whatever the board is fed.
        span = min(max(v[self.nodes[0]] - ground, 0.0), 3.3)
        levels = self.state[1]
        return [
            v[node] - ground - span * (0.3 if levels[k] else 0.7)
            for k, node in zip(self._at, self.nodes[2:], strict=True)
        ]

    def _over(self, v: Volts) -> float:
        return v[self.nodes[0]] - v[self.nodes[1]] - self._lowest * (0.95 if self.state[0] else 1.0)

    def next_state(self, v: Volts) -> tuple[bool, tuple[bool, ...]]:
        if self._over(v) <= 0:
            return False, self._rest
        levels = list(self._rest)
        for k, over in zip(self._at, self._margins(v), strict=True):
            levels[k] = over > 0
        return True, tuple(levels)

    def margins(self, v: Volts) -> Sequence[float]:
        return (self._over(v), *self._margins(v))

    def accepted(self, v: Volts) -> None:
        alive, levels = self.state
        if not alive:
            if self._ear.heard:
                self._ear.forget()
        elif levels != self._fed and not self._ear.direct:
            for which, was, now in zip(WIRES, self._fed, levels, strict=True):
                if was != now:
                    self._ear.edge(which, now)
        self._fed = levels

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        """It draws next to nothing."""

    def currents(self, v: Volts) -> tuple[float, ...]:
        return (0.0,) * len(self.nodes)


@dataclass(frozen=True, slots=True)
class _Kind:
    """A module: its pins' names, its supply, and what is on it."""

    names: dict[str, tuple[str, ...]]
    light: tuple[str, ...]
    glass: Glass | None
    lowest: float
    most: float
    note: str
    #: Its light is on until it is pulled down.
    pulled_up: bool = False


_KINDS: tuple[tuple[str, _Kind], ...] = (
    (r"NOKIA5110|PCD8544", _Kind(
        {"reset": ("RST", "RESET"), "cs": ("CE", "CS", "SCE"), "dc": ("DC", "D/C"),
         "data": ("DIN", "SDIN", "MOSI"), "clock": ("CLK", "SCLK", "SCK")},
        ("LIGHT", "BL", "LED"), None, 2.7, 3.6, "display-5110")),
    (r"ST7735", _Kind(
        {"reset": ("RESET", "RST"), "cs": ("CS",), "dc": ("A0", "DC", "RS", "D/C"),
         "data": ("SDA", "DIN", "MOSI"), "clock": ("SCK", "SCL", "CLK")},
        ("LED", "BL", "BLK"), _ST7735, 2.9, 5.5, "display-colour")),
    (r"(ADAFRUIT)?ILI9341", _Kind(
        {"reset": ("RST", "RESET"), "cs": ("CS",), "dc": ("D/C", "DC"),
         "data": ("MOSI", "SDI"), "clock": ("CLK", "SCK")},
        ("LITE", "LED"), _ILI9341, 2.9, 5.5, "display-colour", True)),
    (r"ADAFRUIT1\.14TFT", _Kind(
        {"reset": ("RST",), "cs": ("TFTCS", "CS"), "dc": ("DC",), "data": ("MOSI",),
         "clock": ("SCK",)},
        ("LIT",), _ST7789_SMALL, 2.9, 5.5, "display-colour", True)),
)


def spi_display(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a graphic display on SPI, or None for anything else."""
    kind = next((kind for pattern, kind in _KINDS if re.match(pattern, part.text)), None)
    if kind is None:
        return None
    plus, minus = node_of(part, "VIN", "VCC", "VDD"), node_of(part, "GND", "VSS")
    wires = {which: node_of(part, *names) for which, names in kind.names.items()}
    if plus is None or minus is None or any(
        node is None for which, node in wires.items() if which not in ("reset", "cs")
    ):
        return Unmodelled("pins-unnamed")
    mono = Pcd8544() if kind.glass is None else None
    colour = ColourPanel(kind.glass) if kind.glass is not None else None
    panel: Panel | None = mono or colour
    assert panel is not None
    ear = Ear(panel)
    inputs = _Wires(plus, minus, [wires[which] for which in WIRES], ear, kind.lowest)
    ear.level = inputs.level
    elements: list[Element] = [inputs]
    lamp = node_of(part, *kind.light)
    seen = part.inner() if lamp is not None else minus
    joined = lamp is not None and lamp not in part.open_nodes
    if lamp is not None:
        # As the eye has it: a pin that switches it fast makes it dimmer and not flicker.
        elements += [Resistor(lamp, seen, 1e4), Capacitor(seen, minus, 1e-6)]
        if kind.pulled_up:
            elements.append(Resistor(lamp, plus, 1e5))

    def bright(v: Volts) -> float:
        if mono is not None:
            # Some of these modules are lit by a high LIGHT and some by a low one.
            return float(joined)
        return round(min(max((v[seen] - v[minus]) / 3.0, 0.0), 1.0), 2)

    def read(v: Volts) -> Reading:
        state = "" if inputs.state[0] else "unpowered"
        return Reading(v[plus] - v[minus], None, state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, kind.most)
        if ear.heard >= _ENOUGH and not panel.on:
            yield "display-hears-nothing-spi", {}
        elif colour is not None and panel.on and inputs.state[0] and bright(v) < 0.02:
            yield "display-unlit", {}

    def screen(v: Volts) -> DotScreen | ColourScreen:
        light = bright(v) if inputs.state[0] else 0.0
        if colour is not None:
            return colour.screen(light)
        assert mono is not None
        return mono.screen(light)

    names = {node: number for number, node in part.nodes.items()}
    return PartModel(
        "display", elements, read, notes=[kind.note], alarms=alarms, wants_volts=3.3,
        power=(plus, minus), screen=screen,
        spi=Spi({which: node for which, node in wires.items() if node is not None}, ear,
                lambda: inputs.state[0]),
        inputs=[(names[node], node) for node in wires.values() if node is not None],
    )


__all__ = ["ColourPanel", "Ear", "Panel", "Pcd8544", "spi_display"]
