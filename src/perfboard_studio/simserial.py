"""The LED displays a program clocks its bytes into itself: the four digits of a TM1637 module and
the 8 x 8 dots of a MAX7219 one.

Both are heard edge by edge in the circuit, so the wires that carry them are seen on the scope
and one that is swapped or missing leaves the display dark, as it does on the bench.

What a chip remembers is a tuple that is never changed, because the solver asks about steps it
may take back. Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace

from .simbus import DotScreen
from .simparts import (
    SEGMENTS,
    Alarm,
    PartModel,
    PartView,
    Reading,
    Unmodelled,
    Volts,
    node_of,
    supply_alarms,
)
from .simsolver import Discrete, Element, Resistor

#: How many times its wires may move before one that has understood nothing says so.
_ENOUGH = 120


@dataclass(frozen=True, slots=True)
class Tm1637:
    """What a TM1637 has been told."""

    ram: tuple[int, ...] = (0,) * 6
    #: How brightly, 0 to 7, or None while it is off.
    bright: int | None = None
    #: Between a start and a stop; the bits of the byte that is coming, and whether it has just
    #: taken one and holds DIO down to say so.
    listening: bool = False
    bits: tuple[int, ...] = ()
    acks: bool = False
    #: Where the next byte goes, and whether the one after goes to the next place.
    at: int | None = None
    fixed: bool = False
    understood: bool = False

    #: What it hears: CLK, then DIO.
    INPUTS = 2

    def hear(self, which: int, high: bool, levels: Sequence[bool]) -> Tm1637:
        clock = levels[0]
        if which == 1:
            if not clock or self.acks:
                return self
            # DIO moves while CLK is up only to begin and to end.
            return replace(self, listening=not high, bits=(), at=None)
        if not self.listening:
            return self
        if high:
            return self if self.acks else replace(self, bits=(*self.bits, int(levels[1])))
        if self.acks:
            return replace(self, acks=False, bits=())
        if len(self.bits) < 8:
            return self
        return replace(self._take(sum(b << k for k, b in enumerate(self.bits))), acks=True)

    def _take(self, byte: int) -> Tm1637:
        if self.at is not None:
            ram = list(self.ram)
            ram[self.at] = byte
            after = self.at if self.fixed else (self.at + 1) % 6
            return replace(self, ram=tuple(ram), at=after, understood=True)
        kind = byte >> 6
        if kind == 1:
            return replace(self, fixed=bool(byte & 4))
        if kind == 2:
            return replace(self, bright=byte & 7 if byte & 8 else None, understood=True)
        if kind == 3 and byte & 15 < 6:
            return replace(self, at=byte & 15)
        return self

    @property
    def pulls(self) -> bool:
        return self.acks


#: The share of the time a TM1637 lights a digit at each of its eight brightnesses, in sixteenths.
_TM1637_DUTY = (1, 2, 4, 10, 11, 12, 13, 14)

#: The MAX7219's own letters, code B: 0 to 9, a dash, E, H, L, P and nothing. Bit 6 is segment A.
_CODE_B = (0x7E, 0x30, 0x6D, 0x79, 0x33, 0x5B, 0x5F, 0x70, 0x7F, 0x7B, 0x01, 0x4F, 0x37, 0x0E,
           0x67, 0x00)


@dataclass(frozen=True, slots=True)
class Max7219:
    """What a MAX7219 has been told. It wakes switched off, showing one digit of eight."""

    rows: tuple[int, ...] = (0,) * 8
    decodes: int = 0
    bright: int = 0
    last: int = 0
    awake: bool = False
    test: bool = False
    shifted: int = 0
    count: int = 0
    understood: bool = False

    #: What it hears: DIN, CS, CLK.
    INPUTS = 3

    def hear(self, which: int, high: bool, levels: Sequence[bool]) -> Max7219:
        if not high or which == 0:
            return self
        if which == 2:
            # It shifts whatever CS is at, and takes the last sixteen when CS goes up.
            return replace(self, shifted=(self.shifted << 1 | levels[0]) & 0xFFFF,
                           count=min(self.count + 1, 16))
        if self.count < 16:
            return replace(self, count=0)
        told = replace(self, count=0, understood=True)
        register, value = self.shifted >> 8 & 15, self.shifted & 255
        if 1 <= register <= 8:
            rows = list(self.rows)
            rows[register - 1] = value
            return replace(told, rows=tuple(rows))
        if register == 9:
            return replace(told, decodes=value)
        if register == 10:
            return replace(told, bright=value & 15)
        if register == 11:
            return replace(told, last=value & 7)
        if register == 12:
            return replace(told, awake=bool(value & 1))
        if register == 15:
            return replace(told, test=bool(value & 1))
        return told

    pulls = False

    @property
    def lit(self) -> tuple[int, ...]:
        """The eight rows as they are lit, a dot to a bit."""
        if self.test:
            return (255,) * 8
        if not self.awake:
            return (0,) * 8
        return tuple(
            0 if k > self.last
            else _CODE_B[row & 15] | row & 128 if self.decodes >> k & 1 else row
            for k, row in enumerate(self.rows)
        )

    @property
    def duty(self) -> float:
        return 31 / 32 if self.test else (2 * self.bright + 1) / 32


type _Chip = Tm1637 | Max7219


@dataclass(frozen=True, slots=True)
class _Heard:
    alive: bool = False
    levels: tuple[bool, ...] = ()
    chip: _Chip = field(default_factory=Tm1637)
    #: How often its wires have moved, up to ``_ENOUGH``.
    moves: int = 0


class _Clocked(Discrete):
    """A chip that hears its inputs move. It draws ``amps`` of what it has been told."""

    state: _Heard

    def __init__(
        self, plus: int, minus: int, inputs: Sequence[int], fresh: _Chip,
        amps: Callable[[_Chip], float], *, lowest: float,
    ) -> None:
        self.nodes = (plus, minus, *inputs)
        self._fresh = fresh
        self._amps = amps
        self._lowest = lowest
        self.state = _Heard(chip=fresh)

    def _span(self, v: Volts) -> float:
        return v[self.nodes[0]] - v[self.nodes[1]]

    def _least(self) -> float:
        return self._lowest * (0.95 if self.state.alive else 1.0)

    def next_state(self, v: Volts) -> _Heard:
        was = self.state
        span, ground = self._span(v), v[self.nodes[1]]
        if span < self._least():
            return _Heard(chip=self._fresh) if was.alive else was
        volts = [v[node] - ground for node in self.nodes[2:]]
        if not was.alive:
            return _Heard(True, tuple(x > 0.5 * span for x in volts), self._fresh)
        levels = tuple(
            x > span * (0.3 if high else 0.7) for x, high in zip(volts, was.levels, strict=True)
        )
        if levels == was.levels:
            return was
        chip, moves = was.chip, was.moves
        # Data first where it moves together with its clock, as a shift register's is set up.
        for which, high in enumerate(levels):
            if high is not was.levels[which]:
                chip = chip.hear(which, high, levels)
                moves = min(moves + 1, _ENOUGH)
        return _Heard(True, levels, chip, moves)

    def margins(self, v: Volts) -> Sequence[float]:
        span, ground = self._span(v), v[self.nodes[1]]
        found = [span - self._least()]
        for k, node in enumerate(self.nodes[2:]):
            high = self.state.levels[k] if self.state.alive else False
            share = (0.3 if high else 0.7) if self.state.alive else 0.5
            found.append(v[node] - ground - share * span)
        return found

    def _links(self) -> list[tuple[int, int, float]]:
        state = self.state
        if not state.alive:
            return []
        links = [(0, 1, self._amps(state.chip) / 5.0)]
        if state.chip.pulls:
            links.append((3, 1, 1 / 50.0))
        return links

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        count = len(self.nodes)
        for i, j, g in self._links():
            a[self._s[i * count + i]] += g
            a[self._s[j * count + j]] += g
            a[self._s[i * count + j]] -= g
            a[self._s[j * count + i]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        for i, j, g in self._links():
            amps = g * (v[self.nodes[i]] - v[self.nodes[j]])
            out[i] += amps
            out[j] -= amps
        return tuple(out)


def _shown_by(
    part: PartView, chip: _Clocked, extra: list[Element], *, most: float, notes: list[str],
    wires: str,
) -> PartModel:
    plus, minus = chip.nodes[:2]
    joined = [node not in part.open_nodes for node in chip.nodes[2:]]

    def read(v: Volts) -> Reading:
        state = "" if chip.state.alive else "unpowered"
        return Reading(v[plus] - v[minus], chip.currents(v)[0], state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, most)
        if chip.state.moves >= _ENOUGH and not chip.state.chip.understood and any(joined):
            yield f"display-hears-nothing-{wires}", {}

    return PartModel("display", [chip, *extra], read, notes=notes, alarms=alarms,
                     wants_volts=5.0, power=(plus, minus))


def _four_digits(part: PartView) -> PartModel | Unmodelled:
    plus, minus = node_of(part, "VCC", "VDD", "5V", "+"), node_of(part, "GND", "VSS", "-")
    clock, data = node_of(part, "CLK", "SCL"), node_of(part, "DIO", "SDA")
    if plus is None or minus is None or clock is None or data is None:
        return Unmodelled("pins-unnamed")

    def amps(chip: _Chip) -> float:
        # Some 80 mA with every segment of the four as bright as it goes.
        assert isinstance(chip, Tm1637)
        if chip.bright is None:
            return 1e-3
        lit = sum(byte.bit_count() for byte in chip.ram[:4])
        return 1e-3 + 0.08 * lit / 32 * _TM1637_DUTY[chip.bright] / 14

    chip = _Clocked(plus, minus, (clock, data), Tm1637(), amps, lowest=3.0)
    made = _shown_by(
        part, chip, [Resistor(clock, plus, 1e4), Resistor(data, plus, 1e4)], most=5.5,
        notes=["display-digits"], wires="clk-dio",
    )

    def glows(_v: Volts) -> dict[str, float]:
        told = chip.state.chip
        assert isinstance(told, Tm1637)
        level = 0.0
        if chip.state.alive and told.bright is not None:
            level = _TM1637_DUTY[told.bright] / 14
        return {
            f"{number}{segment}": level * (told.ram[number - 1] >> k & 1)
            for number in range(1, 5) for k, segment in enumerate(SEGMENTS)
        }

    made.digits = 4
    made.colon = True
    made.glows = glows
    return made


def _matrix(part: PartView) -> PartModel | Unmodelled:
    plus, minus = node_of(part, "VCC", "V+", "5V", "+"), node_of(part, "GND", "-")
    data, load = node_of(part, "DIN"), node_of(part, "CS", "LOAD")
    clock = node_of(part, "CLK")
    if plus is None or minus is None or data is None or load is None or clock is None:
        return Unmodelled("pins-unnamed")

    def amps(chip: _Chip) -> float:
        # 40 mA to a segment, one row in eight at a time, with the 10k most modules have.
        assert isinstance(chip, Max7219)
        return 1e-3 + 0.04 / 8 * chip.duty * sum(row.bit_count() for row in chip.lit)

    chip = _Clocked(plus, minus, (data, load, clock), Max7219(), amps, lowest=4.0)
    made = _shown_by(part, chip, [], most=5.5, notes=["display-matrix"], wires="din-cs-clk")

    def screen(_v: Volts) -> DotScreen:
        told = chip.state.chip
        assert isinstance(told, Max7219)
        lit = told.lit if chip.state.alive else (0,) * 8
        columns = bytes(
            sum((row >> 7 - x & 1) << y for y, row in enumerate(lit)) for x in range(8)
        )
        return DotScreen(8, 8, columns, 0.3 + 0.7 * told.duty if any(columns) else 0.0, red=True)

    made.screen = screen
    return made


def clocked_display(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a TM1637 or a MAX7219 module, or None for anything else."""
    if re.match(r"TM1637", part.text):
        return _four_digits(part)
    if re.match(r"MAX7219", part.text) and node_of(part, "SEGA") is None:
        return _matrix(part)
    return None


__all__ = ["Max7219", "Tm1637", "clocked_display"]
