"""The controller of a character display, Hitachi's HD44780 and everything made like it.

It is what a program writes to: letters into a memory of eighty places, eight characters of its
own drawing, and the commands that say which part of it is seen. :func:`clock` is one change of
its pins and :func:`read_out` what it puts on them when it is asked. Its electrical side, and
the contrast that decides whether anybody can read it, are in ``simparts``.

It is never busy: a program that does not wait for it as its datasheet asks is not caught.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

#: The pins :func:`clock` is told, in order.
LCD_PINS = ("RS", "RW", "E", "D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7")


class LcdMemory(NamedTuple):
    """All it remembers."""

    enable: bool = False
    #: Whether anything has been written to it since it was switched on.
    started: bool = False
    eight_bits: bool = True
    #: Half a byte that came in over four wires, and whether one has.
    half: int = 0
    halfway: bool = False
    letters: bytes = b" " * 80
    drawn: bytes = bytes(64)
    address: int = 0
    drawing: bool = False
    forwards: bool = True
    shifts: bool = False
    on: bool = False
    cursor: bool = False
    blinks: bool = False
    offset: int = 0
    two_lines: bool = False


@dataclass(frozen=True, slots=True)
class LcdScreen:
    """What it shows. ``rows`` are its character codes; 0 to 15 are the program's own eight,
    whose five by eight dots are ``drawn``, a byte to a row of them."""

    rows: tuple[bytes, ...]
    drawn: bytes
    #: 0 is a blank glass and 1 as black as it gets.
    contrast: float
    #: Never written to: its upper row stands there as black blocks.
    blocks: bool = False
    #: (column, row) of the cursor, where it is shown.
    cursor: tuple[int, int] | None = None
    #: White letters on blue, as the ones sold with a backpack are, and not black on green.
    blue: bool = False

    @property
    def text(self) -> tuple[str, ...]:
        """The rows as text, "" for each where nothing can be read."""
        if self.blocks or self.contrast < READABLE:
            return tuple("" for _ in self.rows)
        return tuple("".join(map(character, row)).rstrip() for row in self.rows)


#: The least contrast at which it can be read.
READABLE = 0.15


def character(code: int) -> str:
    """A character code as text: ASCII but for three, half-width katakana, and a few more of
    its ROM (code A00). One of the program's own is a small square."""
    if code < 16:
        return "▪"
    if 0x20 <= code < 0x7E and code != 0x5C:
        return chr(code)
    if 0xA1 <= code < 0xDF:
        return chr(0xFF61 + code - 0xA1)
    return _MORE.get(code, "?")


_MORE = {
    0x5C: "¥", 0x7E: "→", 0x7F: "←", 0xA0: " ", 0xDF: "°", 0xE0: "α", 0xE1: "ä", 0xE2: "β",
    0xE3: "ε", 0xE4: "µ", 0xE5: "σ", 0xE6: "ρ", 0xE8: "√", 0xEC: "¢", 0xEE: "ñ", 0xEF: "ö",
    0xF2: "θ", 0xF3: "∞", 0xF4: "Ω", 0xF5: "ü", 0xF6: "Σ", 0xF7: "π", 0xFD: "÷", 0xFF: "█",
}


def clock(memory: LcdMemory, pins: Sequence[bool]) -> LcdMemory:
    """Its memory after its pins are as ``pins`` says. It takes what they carry as E falls."""
    select, read, enable, *data = pins
    if enable == memory.enable:
        return memory
    if enable:
        return memory._replace(enable=True)
    memory = memory._replace(enable=False)
    if read:
        if not memory.eight_bits and not memory.halfway:
            return memory._replace(halfway=True)
        memory = memory._replace(halfway=False)
        return _moved(memory) if select else memory
    value = sum(bit << k for k, bit in enumerate(data))
    if not memory.eight_bits:
        if not memory.halfway:
            return memory._replace(halfway=True, half=value & 0xF0)
        value = memory.half | value >> 4
        memory = memory._replace(halfway=False)
    memory = memory._replace(started=True)
    return _written(memory, value) if select else _told(memory, value)


def read_out(memory: LcdMemory, pins: Sequence[bool]) -> list[bool | None]:
    """What it drives D0 to D7 to: nothing, but while it is read."""
    select, read, enable = pins[:3]
    if not (read and enable):
        return [None] * 8
    if not select:
        value = memory.address & 0x7F
    elif memory.drawing:
        value = memory.drawn[memory.address & 0x3F]
    else:
        value = memory.letters[_place(memory)]
    if not memory.eight_bits:
        value = (value << 4 if memory.halfway else value) & 0xF0
    return [bool(value >> k & 1) for k in range(8)]


def screen(memory: LcdMemory, contrast: float, columns: int, rows: int) -> LcdScreen:
    lines = []
    for row in range(rows):
        if not memory.on or (row and not memory.two_lines):
            lines.append(b" " * columns)
            continue
        wide = 40 if memory.two_lines else 80
        # The third and fourth rows of a taller one are the ends of the first two.
        start = row % 2 * 40
        lines.append(bytes(
            memory.letters[start + (row // 2 * columns + k + memory.offset) % wide]
            for k in range(columns)
        ))
    cursor = None
    if memory.on and (memory.cursor or memory.blinks) and not memory.drawing:
        line, column = divmod(_place(memory), 40 if memory.two_lines else 80)
        column = (column - memory.offset) % (40 if memory.two_lines else 80)
        line, column = line + 2 * (column // columns), column % columns
        cursor = (column, line) if line < rows else None
    return LcdScreen(tuple(lines), memory.drawn, contrast, not memory.started, cursor)


def _place(memory: LcdMemory) -> int:
    """Where in ``letters`` the address is: the second line's begin at 40, not at 64."""
    at = memory.address
    if not memory.two_lines:
        return at % 80
    return 40 + (at - 64) % 40 if at >= 64 else at % 40


def _moved(memory: LcdMemory) -> LcdMemory:
    by = 1 if memory.forwards else -1
    if memory.drawing:
        return memory._replace(address=(memory.address + by) % 64)
    at = (_place(memory) + by) % 80
    if memory.two_lines and at >= 40:
        at += 24
    return memory._replace(address=at)


def _written(memory: LcdMemory, value: int) -> LcdMemory:
    if memory.drawing:
        at = memory.address & 0x3F
        drawn = memory.drawn[:at] + bytes([value & 0x1F]) + memory.drawn[at + 1:]
        return _moved(memory._replace(drawn=drawn))
    at = _place(memory)
    letters = memory.letters[:at] + bytes([value]) + memory.letters[at + 1:]
    memory = _moved(memory._replace(letters=letters))
    if memory.shifts:
        memory = _shifted(memory, 1 if memory.forwards else -1)
    return memory


def _shifted(memory: LcdMemory, by: int) -> LcdMemory:
    return memory._replace(offset=(memory.offset + by) % (40 if memory.two_lines else 80))


def _told(memory: LcdMemory, value: int) -> LcdMemory:
    """A command: the highest bit set says which."""
    if value & 0x80:
        return memory._replace(address=value & 0x7F, drawing=False)
    if value & 0x40:
        return memory._replace(address=value & 0x3F, drawing=True)
    if value & 0x20:
        return memory._replace(eight_bits=bool(value & 0x10), two_lines=bool(value & 0x08))
    if value & 0x10:
        right = bool(value & 0x04)
        if value & 0x08:
            return _shifted(memory, -1 if right else 1)
        return _moved(memory._replace(forwards=right))._replace(forwards=memory.forwards)
    if value & 0x08:
        return memory._replace(
            on=bool(value & 0x04), cursor=bool(value & 0x02), blinks=bool(value & 0x01)
        )
    if value & 0x04:
        return memory._replace(forwards=bool(value & 0x02), shifts=bool(value & 0x01))
    if value & 0x02:
        return memory._replace(address=0, offset=0, drawing=False)
    if value & 0x01:
        return memory._replace(
            letters=b" " * 80, address=0, offset=0, drawing=False, forwards=True
        )
    return memory


__all__ = [
    "LCD_PINS",
    "READABLE",
    "LcdMemory",
    "LcdScreen",
    "character",
    "clock",
    "read_out",
    "screen",
]
