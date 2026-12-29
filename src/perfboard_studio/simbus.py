"""What answers a program on its I2C wires: the expander on the back of a character display,
and the graphic displays with an SSD1306 or an SH1106.

A program's bytes come here whole, as the chip's own I2C hardware hands them over, and not as
edges on the wires: nothing on this bus is a level anybody could see on the scope. What stays
true is who is on which wires, whether it has power, and what address it answers at.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from .simlcd import LcdMemory, clock


class TwoWire(Protocol):
    """Something that answers at an I2C address."""

    address: int

    def begin(self) -> None:
        """It has been called, and what follows is a new message."""

    def write(self, value: int) -> None:
        """A byte of the message."""

    def read(self) -> int:
        """A byte it was asked for."""

    def forget(self) -> None:
        """Its power went."""


class Tap(Protocol):
    """Who writes down what goes by on a chip's wires (``simtraffic``), while anybody wants it."""

    def called(self, address: int, reading: bool, found: TwoWire | None) -> None:
        """An address on I2C, and who answered: a new message."""

    def passed(self, value: int) -> None:
        """A byte of that message, either way."""

    def exchanged(self, who: str, told: int, came: int | None = None, selected: bool = False) -> None:
        """A byte on SPI."""

    def over(self) -> None:
        """A select on SPI has moved."""


class Timely:
    """Something on I2C that goes by the time: it is told what that is each time it is called."""

    #: Whether it answers nobody just now, once it has been told the time: it is starting over.
    deaf = False

    def at(self, seconds: float) -> None:
        """The time it is now, as the circuit has it."""
        raise NotImplementedError


class OnPins:
    """Something on I2C that reads wires of the circuit, or moves them: it is asked for a byte
    once the circuit has got to where the byte is, and what it was told is done there too."""

    address: int

    def begin(self) -> None:
        raise NotImplementedError

    def write(self, value: int) -> None:
        raise NotImplementedError

    def read(self) -> int:
        raise NotImplementedError

    def forget(self) -> None:
        raise NotImplementedError

    def act(self) -> Callable[[], None] | None:
        """What the last byte it was told or asked for changes on the circuit, if anything."""
        raise NotImplementedError


class Backpack:
    """A PCF8574 with a character display on its eight pins: RS, RW, E and the light, and the
    upper four of the display's data."""

    def __init__(self, address: int, light: Callable[[bool], None]) -> None:
        self.address = address
        self._light = light
        self.port = 0xFF
        self.memory = LcdMemory()

    @property
    def before(self) -> LcdMemory:
        """What the next byte comes after: it may be the second half of a letter."""
        return self.memory

    def begin(self) -> None:
        """Every byte stands by itself."""

    def write(self, value: int) -> None:
        self.port = value
        bits = [bool(value >> k & 1) for k in range(8)]
        self.memory = clock(self.memory, (*bits[:3], *[False] * 4, *bits[4:]))
        self._light(bits[3])

    def read(self) -> int:
        return self.port

    def forget(self) -> None:
        # Its pins come up high, and the light with them.
        self.port, self.memory = 0xFF, LcdMemory()
        self._light(True)


@dataclass(frozen=True, slots=True)
class DotScreen:
    """A graphic display's dots as they are seen: ``pages`` is a byte to eight of them one under
    the other, its lowest bit on top, from the left and then from the top."""

    width: int
    height: int
    pages: bytes
    #: 0 is dark and 1 as bright as it gets.
    level: float
    #: A matrix of red LEDs, whose dots are round and stand apart.
    red: bool = False
    #: Dark dots on a liquid crystal's glass, and how brightly it is lit from behind; None for
    #: dots that light up themselves.
    glass: float | None = None
    #: How dark the dots between the dark ones are: a contrast set too high blackens them all.
    shade: float = 0.0

    @property
    def text(self) -> tuple[str, ...]:
        """No letters: what it shows is a picture."""
        return ()


@dataclass(frozen=True, slots=True)
class ColourScreen:
    """A colour display's picture as it is on its glass, upright as the module stands."""

    width: int
    height: int
    #: Two bytes to a dot, the low one first: five bits of red, six of green and five of blue.
    pixels: bytes
    #: How bright it is, 0 to 1.
    level: float
    #: How many quarter turns to the right the program has turned what it draws.
    turned: int = 0

    @property
    def text(self) -> tuple[str, ...]:
        return ()


@dataclass(frozen=True, slots=True)
class Lights:
    """A row of LEDs of any colour: each one's red, green and blue, 0 to 255."""

    colours: tuple[tuple[int, int, int], ...]

    @property
    def text(self) -> tuple[str, ...]:
        return ()


#: How many bytes follow each SSD1306 command that has any.
_FOLLOW = {0x20: 1, 0x21: 2, 0x22: 2, 0x26: 6, 0x27: 6, 0x29: 5, 0x2A: 5, 0x81: 1, 0x8D: 1,
           0xA3: 2, 0xA8: 1, 0xD3: 1, 0xD5: 1, 0xD9: 1, 0xDA: 1, 0xDB: 1}
#: The same of an SH1106.
_FOLLOW_SH1106 = {0x81: 1, 0xA8: 1, 0xAD: 1, 0xD3: 1, 0xD5: 1, 0xD9: 1, 0xDA: 1, 0xDB: 1}

_TURNED = bytes(int(f"{k:08b}"[::-1], 2) for k in range(256))
_OPPOSITE = bytes(255 - k for k in range(256))


class Oled:
    """An SSD1306 with 128 by 64 dots. Scrolling by itself is taken and not done."""

    #: How many bytes follow each of its commands that has any.
    _FOLLOWED_BY = _FOLLOW

    def __init__(self, address: int) -> None:
        self.address = address
        self.forget()

    def forget(self) -> None:
        self._ram = bytearray(1024)
        self._on = self._charged = self._all = self._inverted = False
        self._across = self._upwards = False
        self._contrast = 0x7F
        #: How it moves on: 0 along the row and then down, 1 down and then along, 2 along only.
        self._mode = 2
        self._columns, self._pages = (0, 127), (0, 7)
        self._column = self._page = 0
        self._start = self._offset = 0
        self._waiting: list[int] = []
        self._control: int | None = None

    @property
    def before(self) -> tuple[int, ...]:
        """What the next byte comes after: a command that waits for its numbers."""
        return tuple(self._waiting)

    @property
    def followed_by(self) -> Mapping[int, int]:
        return self._FOLLOWED_BY

    def begin(self) -> None:
        self._control = None

    def read(self) -> int:
        return 0x00 if self._on else 0x40

    def write(self, value: int) -> None:
        if self._control is None:
            self._control = value
            return
        if self._control & 0x40:
            self._draw(value)
        else:
            self._command(value)
        if self._control & 0x80:
            # That was for one byte only, and another of these comes.
            self._control = None

    def _draw(self, value: int) -> None:
        self._ram[self._page * 128 + self._column] = value
        first, last = self._columns if self._mode != 2 else (0, 127)
        top, bottom = self._pages
        if self._mode == 1:
            self._page = top if self._page == bottom else self._page + 1 & 7
            if self._page != top:
                return
        if self._column != last:
            self._column = self._column + 1 & 127
            return
        self._column = first
        if self._mode == 0:
            self._page = top if self._page == bottom else self._page + 1 & 7

    def _command(self, value: int) -> None:
        if not self._waiting and value not in self._FOLLOWED_BY:
            self._told(value)
            return
        self._waiting.append(value)
        command, *after = self._waiting
        if len(after) < self._FOLLOWED_BY[command]:
            return
        self._waiting = []
        if command == 0x20:
            self._mode = min(after[0] & 3, 2)
        elif command == 0x21:
            self._columns = (after[0] & 127, after[1] & 127)
            self._column = self._columns[0]
        elif command == 0x22:
            self._pages = (after[0] & 7, after[1] & 7)
            self._page = self._pages[0]
        elif command == 0x81:
            self._contrast = after[0]
        elif command == 0x8D:
            self._charged = bool(after[0] & 4)
        elif command == 0xD3:
            self._offset = after[0] & 63

    def _told(self, value: int) -> None:
        if value < 0x10:
            self._column = self._column & 0x70 | value
        elif value < 0x20:
            self._column = self._column & 0x0F | (value & 7) << 4
        elif 0x40 <= value < 0x80:
            self._start = value & 63
        elif value in (0xA0, 0xA1):
            self._across = value == 0xA1
        elif value in (0xA4, 0xA5):
            self._all = value == 0xA5
        elif value in (0xA6, 0xA7):
            self._inverted = value == 0xA7
        elif value in (0xAE, 0xAF):
            self._on = value == 0xAF
        elif 0xB0 <= value < 0xB8:
            self._page = value & 7
        elif value in (0xC0, 0xC8):
            self._upwards = value == 0xC8

    def _rows(self) -> list[bytes]:
        """What its memory holds for the glass, page by page."""
        return [bytes(self._ram[k * 128 : k * 128 + 128]) for k in range(8)]

    def screen(self, powered: bool) -> DotScreen:
        """What it shows. Its panel is mounted head down, so upright is both ways turned."""
        if not (powered and self._on and self._charged):
            return DotScreen(128, 64, bytes(1024), 0.0)
        rows = [b"\xff" * 128] * 8 if self._all else self._rows()
        if self._inverted and not self._all:
            rows = [row.translate(_OPPOSITE) for row in rows]
        by = (self._start + self._offset) & 63
        if by:
            whole = by // 8
            rows = rows[whole:] + rows[:whole]
            if bits := by % 8:
                rows = [
                    bytes((one >> bits | two << 8 - bits) & 255
                          for one, two in zip(rows[k], rows[(k + 1) % 8], strict=True))
                    for k in range(8)
                ]
        if not self._across:
            rows = [row[::-1] for row in rows]
        if not self._upwards:
            rows = [row.translate(_TURNED) for row in reversed(rows)]
        return DotScreen(128, 64, b"".join(rows), 0.45 + 0.55 * self._contrast / 255)


class Sh1106(Oled):
    """An SH1106 behind the same 128 by 64 dots, by Sino Wealth's sheet (V2.6). It is spoken to
    much as an SSD1306 is and holds 132 columns, of which the glass has the middle 128. It is
    written a page at a time: the column stops after the last, and the page is only what it is
    told. What an SSD1306 is told its way of moving, its window and its pump with it does not
    know, and takes the bytes after them for commands of their own; its own pump is on from the
    start."""

    _FOLLOWED_BY = _FOLLOW_SH1106
    _WIDE = 132

    def forget(self) -> None:
        super().forget()
        self._ram = bytearray(self._WIDE * 8)
        self._charged = True
        self._contrast = 0x80
        self._past = 0
        #: A whole row and more was sent past the end of one, as an SSD1306 is written all at once.
        self.overrun = False

    def _draw(self, value: int) -> None:
        if self._column < self._WIDE:
            self._ram[self._page * self._WIDE + self._column] = value
            self._column += 1
            return
        self._past += 1
        self.overrun = self.overrun or self._past >= 128

    def _command(self, value: int) -> None:
        if not self._waiting and value < 0x20:
            self._past = 0
            self._column = (
                self._column & 0xF0 | value if value < 0x10 else self._column & 0x0F | (value & 15) << 4)
        elif self._waiting == [0xAD]:
            self._waiting = []
            self._charged = value == 0x8B
        else:
            super()._command(value)

    def _rows(self) -> list[bytes]:
        return [bytes(self._ram[k * self._WIDE + 2 : k * self._WIDE + 130]) for k in range(8)]


__all__ = ["Backpack", "DotScreen", "Lights", "Oled", "Sh1106", "TwoWire"]
