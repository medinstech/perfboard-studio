"""The LED displays a program clocks its bytes into itself: the four digits of a TM1637 module, the
8 x 8 dots of a MAX7219 one, and a MAX7219 alone with whatever LEDs are wired to it.

Both are heard edge by edge in the circuit, so the wires that carry them are seen on the scope
and one that is swapped or missing leaves the display dark, as it does on the bench.

What a chip remembers is a tuple that is never changed, because the solver asks about steps it
may take back. Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import math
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
    Spi,
    Unmodelled,
    Volts,
    node_of,
    supply_alarms,
)
from .simsolver import Clock, Diode, Discrete, Element, Resistor, Source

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
    #: What it hands on to the next one: a bit it heard sixteen clocks ago.
    out: bool = False

    #: What it hears: DIN, CS, CLK.
    INPUTS = 3

    def hear(self, which: int, high: bool, levels: Sequence[bool]) -> Max7219:
        if which == 2 and not high:
            return replace(self, out=bool(self.shifted >> 15))
        if not high or which == 0:
            return self
        if which == 2:
            # It shifts whatever CS is at, and takes the last sixteen when CS goes up.
            return replace(self, shifted=(self.shifted << 1 | levels[0]) & 0xFFFF,
                           count=min(self.count + 1, 16))
        if self.count < 16:
            return replace(self, count=0)
        register, value = self.shifted >> 8 & 15, self.shifted & 255
        # Sixteen noughts are an order to do nothing, and what it hears with CS where DIN belongs.
        told = replace(self, count=0, understood=self.understood or register > 0)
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

    def take(self, bits: int, value: int) -> Max7219:
        """``bits`` clocks at once, the highest of ``value`` first."""
        return replace(self, shifted=(self.shifted << bits | value) & 0xFFFF, count=min(self.count + bits, 16))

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


@dataclass(frozen=True, slots=True)
class Max7219Row:
    """Several of them on the same CS and CLK, each with its DIN on the DOUT of the one before:
    one long register, of which each takes its own sixteen bits when CS goes up."""

    chips: tuple[Max7219, ...]
    shifted: int = 0
    count: int = 0

    pulls = False

    def hear(self, which: int, high: bool, levels: Sequence[bool]) -> Max7219Row:
        if not high or which == 0:
            return self
        if which == 2:
            return self.take(1, int(levels[0]))
        return replace(self, count=0, chips=tuple(
            replace(chip, shifted=self.shifted >> 16 * k & 0xFFFF, count=self.count).hear(1, True, ())
            for k, chip in enumerate(self.chips)))

    def take(self, bits: int, value: int) -> Max7219Row:
        return replace(self, shifted=(self.shifted << bits | value) & (1 << 16 * len(self.chips)) - 1,
                       count=min(self.count + bits, 16))

    @property
    def understood(self) -> bool:
        return self.chips[0].understood


type _Chip = Tm1637 | Max7219 | Max7219Row


@dataclass(frozen=True, slots=True)
class _Heard:
    alive: bool = False
    levels: tuple[bool, ...] = ()
    chip: _Chip = field(default_factory=Tm1637)
    #: How often its wires have moved, up to ``_ENOUGH``.
    moves: int = 0


class _Straight:
    """A MAX7219's ears where a program's pins lead straight to it: each edge is told as it is
    made, and the circuit need not be solved for one."""

    WIRES = ("data", "load", "clock")

    def __init__(self, fresh: Max7219 | Max7219Row) -> None:
        self.direct = False
        self.level: Callable[[str], bool] = lambda _which: False
        self._fresh = self.chip = fresh
        self.moves = 0

    def edge(self, which: str, high: bool) -> None:
        self.moves = min(self.moves + 1, _ENOUGH)
        self.chip = self.chip.hear(
            self.WIRES.index(which), high, (which == "clock" and self.level("data"), False, False))

    def byte(self, value: int) -> None:
        self.moves = _ENOUGH
        self.chip = self.chip.take(8, value)

    def forget(self) -> None:
        self.chip = self._fresh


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
        #: Set where a program's own pins tell it what it hears, and the circuit's edges do not.
        self.straight: _Straight | None = None

    @property
    def chip(self) -> _Chip:
        """What it has been told."""
        if self.straight is not None and self.straight.direct:
            return self.straight.chip
        return self.state.chip

    @property
    def moves(self) -> int:
        direct = self.straight is not None and self.straight.direct
        return self.straight.moves if direct and self.straight is not None else self.state.moves

    def accepted(self, v: Volts) -> None:
        if self.straight is not None and not self.state.alive:
            self.straight.forget()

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
        if levels == was.levels or (self.straight is not None and self.straight.direct):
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
        # What it draws it draws below its lowest too, or a weak supply would come back up.
        links = [(0, 1, self._amps(self.chip) / 5.0)]
        if self.state.alive and self.chip.pulls:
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


@dataclass(frozen=True, slots=True)
class _Lighting:
    """Which digit's turn it is, and whether the clock that says when it is over runs up."""

    digit: int = 0
    up: bool = True


class _Scan(Discrete):
    """The part of a MAX7219 that has its digits take turns: the one whose turn it is on ground,
    the others and every segment that is dark held where nothing flows."""

    FARADS = 1e-9
    state: _Lighting

    def __init__(self, heard: _Clocked, digits: Sequence[int], segments: Sequence[int], out: int,
                 clock: int, iset: tuple[int, int]) -> None:
        self._plus, self._minus = heard.nodes[:2]
        self.nodes = (self._plus, self._minus, clock, out, *digits, *segments)
        self._heard = heard
        self._clock = clock
        self._iset = iset
        #: The current a segment is given, as ISET asked for it a step ago: it hardly moves.
        self.amps = 0.0
        self._rows: tuple[Max7219 | None, tuple[int, ...]] = (None, ())
        self.state = _Lighting()

    def accepted(self, v: Volts) -> None:
        # A hundred times what flows through the hundred ohms between the two.
        self.amps = max(v[self._iset[0]] - v[self._iset[1]], 0.0)

    @property
    def told(self) -> Max7219 | None:
        """What it has been told, while it shows anything."""
        chip = self._heard.chip
        assert isinstance(chip, Max7219)
        return chip if self._heard.state.alive and (chip.awake or chip.test) else None

    @property
    def row(self) -> int:
        """The segments of the digit whose turn it is, a bit to each, the point's the highest."""
        told = self.told
        if told is None:
            return 0
        if self._rows[0] is not told:
            self._rows = (told, told.lit)
        return self._rows[1][self.state.digit]

    def _over(self, v: Volts) -> float:
        passed = v[self._clock] - v[self._minus]
        return passed - 2.0 if self.state.up else 1.0 - passed

    def next_state(self, v: Volts) -> _Lighting:
        was, told = self.state, self.told
        if told is None or self._over(v) < 0:
            return was
        return _Lighting((was.digit + 1) % (8 if told.test else told.last + 1), not was.up)

    def margins(self, v: Volts) -> Sequence[float]:
        return (self._over(v),)

    def _links(self) -> list[tuple[int, int, float]]:
        state = self._heard.state
        if not state.alive:
            return []
        chip = self._heard.chip
        assert isinstance(chip, Max7219)
        links = [(3, 0 if chip.out else 1, 0.02)]
        shows = self.told is not None
        links += [(4 + k, 1, 0.5) if shows and k == self.state.digit else (4 + k, 0, 5e-3)
                  for k in range(8)]
        row = self.row
        # Bit 7 is the point and bit 6 segment A, down to G.
        links += [(12 + k, 1, 1 / 60) for k in range(8) if not row >> (7 if k == 7 else 6 - k) & 1]
        return links

    def _charge(self) -> float:
        told = self.told
        if told is None:
            return 0.0
        turn = _ROUND_S / (8 if told.test else told.last + 1)
        return self.FARADS / turn * (1 if self.state.up else -1)

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        count = len(self.nodes)
        for i, j, g in self._links():
            a[self._s[i * count + i]] += g
            a[self._s[j * count + j]] += g
            a[self._s[i * count + j]] -= g
            a[self._s[j * count + i]] -= g
        charge = self._charge()
        b[self._clock] += charge
        b[self._minus] -= charge

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        for i, j, g in self._links():
            amps = g * (v[self.nodes[i]] - v[self.nodes[j]])
            out[i] += amps
            out[j] -= amps
        charge = self._charge()
        out[2] -= charge
        out[1] += charge
        return tuple(out)


class _Segment(Diode):
    """What a MAX7219 lights one segment with: a current, for as long as V+ is above what the LED
    takes. A diode the wrong way round gives just that, and has no corner for a solve to hang on
    where nothing is wired to the pin and it stands at V+."""

    #: How far below V+ the current starts to give way.
    KNEE = 0.25

    def __init__(self, pin: int, plus: int, scan: _Scan, bit: int) -> None:
        super().__init__(pin, plus, 0.01, self.KNEE)
        self._scan = scan
        self._bit = bit

    def _law(self, vd: float) -> tuple[float, float]:
        told = self._scan.told
        if told is None or not self._scan.row >> self._bit & 1:
            return 0.0, 0.0
        most = self._scan.amps * told.duty
        e = math.exp(min(vd / self.KNEE, 200.0))
        return most * (e - 1.0), most * e / self.KNEE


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
        if chip.moves >= _ENOUGH and not chip.chip.understood and any(joined):
            yield f"display-hears-nothing-{wires}", {}

    return PartModel("display", [chip, *extra], read, notes=notes, alarms=alarms,
                     wants_volts=5.0, power=(plus, minus))


def _told_by_a_program(made: PartModel, chip: _Clocked, wires: Sequence[int]) -> None:
    """Let a program's pins tell a MAX7219 what it hears."""
    fresh = chip.chip
    assert not isinstance(fresh, Tm1637)
    chip.straight = _Straight(fresh)
    made.spi = Spi(dict(zip(_Straight.WIRES, wires, strict=True)), chip.straight,
                   lambda: chip.state.alive)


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
        told = chip.chip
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


def _matrices(value: str) -> int:
    """How many matrices a module has side by side, by its size: "8x32" has four."""
    size = re.search(r"\b(?:8\s*[xX×]\s*(\d+)|(\d+)\s*[xX×]\s*8)\b", value)
    dots = int(size[1] or size[2]) if size is not None else 8
    return min(dots // 8, 16) if dots % 8 == 0 and dots else 1


def _matrix(part: PartView) -> PartModel | Unmodelled:
    plus, minus = node_of(part, "VCC", "V+", "5V", "+"), node_of(part, "GND", "-")
    data, load = node_of(part, "DIN"), node_of(part, "CS", "LOAD")
    clock = node_of(part, "CLK")
    if plus is None or minus is None or data is None or load is None or clock is None:
        return Unmodelled("pins-unnamed")

    def amps(chip: _Chip) -> float:
        # 40 mA to a segment, one row in eight at a time, with the 10k most modules have.
        return sum(1e-3 + 0.04 / 8 * one.duty * sum(row.bit_count() for row in one.lit) for one in row(chip))

    def row(chip: _Chip) -> tuple[Max7219, ...]:
        assert not isinstance(chip, Tm1637)
        return chip.chips if isinstance(chip, Max7219Row) else (chip,)

    many = _matrices(part.value)
    chip = _Clocked(plus, minus, (data, load, clock), Max7219Row((Max7219(),) * many) if many > 1 else Max7219(),
                    amps, lowest=4.0)
    made = _shown_by(part, chip, [], most=5.5, notes=["display-matrices" if many > 1 else "display-matrix"],
                     wires="din-cs-clk")
    _told_by_a_program(made, chip, (data, load, clock))

    def screen(_v: Volts) -> DotScreen:
        # The wires come in on the right, and the matrix beside them is the first chip's.
        told = [(one.lit if chip.state.alive else (0,) * 8, one.duty) for one in reversed(row(chip.chip))]
        columns = bytes(
            sum((line >> 7 - x & 1) << y for y, line in enumerate(lit)) for lit, _ in told for x in range(8)
        )
        level = max((0.3 + 0.7 * duty for lit, duty in told if any(lit)), default=0.0)
        return DotScreen(8 * many, 8, columns, level, red=True)

    made.screen = screen
    return made


#: How long the digits take for a turn each: the real one some 1.2 ms, too short to solve a
#: circuit for every one of, and at this length they are still lit fifty times a second.
_ROUND_S = 0.02
#: Where the chip holds ISET, below V+, so that 9.53k has it give a segment 40 mA: a hundred times
#: what flows there.
_ISET_BELOW = 3.81


def _driver(part: PartView) -> PartModel | Unmodelled:
    """A MAX7219 itself, with digits or a matrix on its pins that are parts of their own."""
    plus, minus = node_of(part, "V+", "VCC"), node_of(part, "GND")
    inputs = [node_of(part, name) for name in ("DIN", "LOAD", "CLK")]
    digits = [node_of(part, f"DIG{k}") for k in range(8)]
    segments = [node_of(part, f"SEG{name}") for name in SEGMENTS]
    out, iset = node_of(part, "DOUT"), node_of(part, "ISET")
    if plus is None or minus is None or out is None or iset is None or None in (
            *inputs, *digits, *segments):
        return Unmodelled("pins-unnamed")
    rows = [node for node in segments if node is not None]
    chip = _Clocked(plus, minus, [node for node in inputs if node is not None], Max7219(),
                    lambda _chip: 4e-3, lowest=4.0)
    clock, below = part.inner(), part.inner()
    scan = _Scan(chip, [node for node in digits if node is not None], rows, out, clock,
                 (iset, below))

    made = _shown_by(part, chip, [
        scan, Clock(clock, minus, _Scan.FARADS), Source(plus, below, _ISET_BELOW, 1.0),
        Resistor(iset, below, 100.0),
        *(_Segment(node, plus, scan, 7 if k == 7 else 6 - k) for k, node in enumerate(rows)
          if node not in part.open_nodes),
    ], most=5.5, notes=["display-driver"], wires="din-cs-clk")
    if out in part.open_nodes:
        # With another one behind it, that one has to hear its bits as they come out.
        _told_by_a_program(made, chip, chip.nodes[2:])
    heard = made.alarms
    assert heard is not None

    def alarms(v: Volts, watts: float) -> Iterator[Alarm]:
        yield from heard(v, watts)
        if scan.told is not None:
            if scan.amps < 1e-3:
                yield "iset-open", {}
            elif scan.amps > 0.043:
                yield "iset-too-low", {"amps": scan.amps}

    made.alarms = alarms
    made.kind = "driver"
    made.drives = tuple(rows)
    made.inputs = [(pin, node) for pin, node in ((n, part.nodes[n]) for n in part.pins)
                   if part.names[pin] in ("DIN", "LOAD", "CLK")]
    return made


def clocked_display(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a TM1637 or a MAX7219 module, or None for anything else."""
    if re.match(r"TM1637", part.text):
        return _four_digits(part)
    if re.match(r"MAX7219", part.text) and node_of(part, "SEGA") is None:
        return _matrix(part)
    if re.match(r"MAX72(19|21)", part.text):
        return _driver(part)
    return None


__all__ = ["Max7219", "Max7219Row", "Tm1637", "clocked_display"]
