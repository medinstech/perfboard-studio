"""The modules that are nothing but a serial port to the program: a NEO-6M GPS receiver, an HC-05
or HC-06 Bluetooth module and an HC-12 radio, each at the 9600 baud it is sold with.

Their two wires move in the circuit itself, as a DFPlayer's do (``simplayer``), so that they work
on the chip's own port and on any two pins alike, and one that is swapped or missing is heard as
that. What is at the far end of a Bluetooth module or an HC-12 is whoever runs the simulation: a
:class:`Far` holds what came out there and takes what is said back.

A GPS here says two of the six kinds of sentence a real one does, the two that hold the time, the
place and the speed (NMEA 0183's GGA and RMC), and always stands at one place. Commands are not
answered: no AT, no UBX. Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace

from .simparts import (
    Alarm,
    Control,
    Far,
    PartModel,
    PartView,
    Reading,
    Unmodelled,
    Volts,
    node_of,
    supply_alarms,
)
from .simsolver import Capacitor, Discrete, Element, Resistor

_NEVER = math.inf
_BIT = 1 / 9600
#: Where the GPS stands: the foot of the Eiffel Tower, by degrees and minutes, and how high up.
LATITUDE, LONGITUDE, HEIGHT_M = "4851.5000,N", "00217.6700,E", 35.0
#: The day it says it is, and the hour it starts at.
_DAY, _HOUR = "010126", 12


@dataclass(frozen=True, slots=True)
class _Port:
    alive: bool = False
    #: RX: whether it is high, since when, when the byte on it began, how far into it, its bits.
    high: bool = True
    since: float = 0.0
    begun: float | None = None
    bit: int = 0
    value: int = 0
    #: How many bytes have come, the last of them, and how often what came was none.
    came: int = 0
    last: int = 0
    odd: int = 0
    #: TX: how many bytes have gone out, whether it is held low, and which part of the byte that
    #: goes out now begins when.
    gone: int = 0
    low: bool = False
    turns: float = _NEVER
    place: int = 0


def _line(byte: int) -> tuple[bool, ...]:
    """A byte on the wire: a low, its bits from the lowest, and a high."""
    return (False, *(bool(byte >> k & 1) for k in range(8)), True)


class Port(Discrete):
    """One end of a serial line. Its clock is a capacitor charged a volt a second."""

    FARADS = 1e-7
    state: _Port

    def __init__(
        self, plus: int, minus: int, rx: int | None, tx: int, clock: int, *, lowest: float,
        beat: Callable[[int], bytes] | None = None, came: Callable[[int], None] | None = None,
    ) -> None:
        self.nodes = (plus, minus, tx, clock, *(() if rx is None else (rx,)))
        self.state = _Port()
        #: Everything that was ever to be sent. Only its end grows, so that a state can say how
        #: much of it has gone.
        self.said = bytearray()
        self._lowest = lowest
        self._beat, self._came = beat, came
        self._beats = 0
        self._now = 0.0
        self._rail = 3.3
        self._shown = self.state
        self.fought = False

    def _until(self, s: _Port) -> float:
        begins = 0.0 if s.turns == _NEVER and s.gone < len(self.said) else s.turns
        return min(begins, _NEVER if s.begun is None else s.begun + 9.5 * _BIT)

    def _on(self, s: _Port) -> float:
        return self._lowest * (0.95 if s.alive else 1.0)

    def _due(self, s: _Port, now: float) -> _Port:
        if s.begun is not None and s.begun + 9.5 * _BIT <= now:
            whole = self._filled(s, 9)
            if not s.high:
                return replace(whole, begun=None, odd=s.odd + 1)
            return replace(whole, begun=None, came=s.came + 1, last=whole.value)
        if s.turns == _NEVER:
            return replace(s, low=True, turns=now + _BIT, place=1)
        line = _line(self.said[s.gone])
        if s.place == len(line):
            return replace(s, turns=_NEVER, place=0, gone=s.gone + 1)
        place, high = s.place, line[s.place]
        while place < len(line) and line[place] == high:
            place += 1
        return replace(s, low=not high, turns=s.turns + (place - s.place) * _BIT, place=place)

    @staticmethod
    def _filled(s: _Port, upto: int) -> _Port:
        """The bits that have gone by since the line last moved, all of them as it was."""
        value = s.value
        if s.high:
            for k in range(max(s.bit, 1), min(upto, 9)):
                value |= 1 << k - 1
        return replace(s, bit=upto, value=value)

    def next_state(self, v: Volts) -> _Port:
        s, nodes = self.state, self.nodes
        ground = v[nodes[1]]
        if v[nodes[0]] - ground < self._on(s):
            return _Port(gone=len(self.said))
        now = v[nodes[3]] - ground
        if not s.alive:
            # A byte begins by the line falling. One that is low already is a program's that has
            # not begun yet, and its going high was heard as a letter nobody sent.
            high = len(nodes) < 5 or v[nodes[4]] - ground > 1.5
            return replace(s, alive=True, high=high, since=now - _BIT)
        while now >= self._until(s):
            s = self._due(s, now)
        if len(nodes) > 4 and (v[nodes[4]] - ground > (1.0 if s.high else 2.0)) != s.high:
            # Nothing at this speed is over in half a bit.
            hurried = now - s.since < 0.5 * _BIT
            if s.begun is not None:
                s = self._filled(s, round((now - s.begun) / _BIT))
            elif s.high:
                s = replace(s, begun=now, bit=0, value=0)
            s = replace(s, high=not s.high, since=now, odd=s.odd + hurried)
        return s

    def margins(self, v: Volts) -> Sequence[float]:
        s, nodes = self.state, self.nodes
        ground = v[nodes[1]]
        until = self._until(s)
        return (
            v[nodes[0]] - ground - self._on(s),
            0.0 if until == _NEVER else v[nodes[3]] - ground - until,
            *(v[node] - ground - (1.0 if s.high else 2.0) for node in nodes[4:]),
        )

    def accepted(self, v: Volts) -> None:
        s, ground = self.state, v[self.nodes[1]]
        self._now = v[self.nodes[3]] - ground
        self._rail = min(max(v[self.nodes[0]] - ground, 0.0), 3.3)
        if s.came > self._shown.came and self._came is not None:
            self._came(s.last)
        if s.alive and s is self._shown and not s.low and v[self.nodes[2]] - ground < 1.2:
            self.fought = True
        if not s.alive:
            self._beats = 0
        elif self._beat is not None and self._now >= self._beats + 1:
            self._beats += 1
            self.said += self._beat(self._beats)
        self._shown = s

    def due(self) -> float:
        """How long until TX moves by itself."""
        s = self.state
        if s is not self._shown:
            return 0.0
        begins = 0.0 if s.turns == _NEVER and s.gone < len(self.said) else s.turns
        beats = self._beats + 1 if self._beat is not None and s.alive else _NEVER
        return max(min(begins, beats) - self._now, 0.0)

    def _holds(self) -> list[tuple[int, float, float]]:
        """Where it holds a pin, at what voltage over its ground, and how firmly."""
        s = self.state
        if not s.alive:
            return [(3, 0.0, 0.1)]
        return [(2, 0.0 if s.low else self._rail, 0.01),
                *((k, self._rail, 1e-5) for k in range(4, len(self.nodes)))]

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        nodes, slots, count = self.nodes, self._s, len(self.nodes)
        for i, volts, g in self._holds():
            a[slots[i * count + i]] += g
            a[slots[count + 1]] += g
            a[slots[i * count + 1]] -= g
            a[slots[count + i]] -= g
            b[nodes[i]] += g * volts
            b[nodes[1]] -= g * volts
        if self.state.alive:
            b[nodes[3]] += self.FARADS
            b[nodes[1]] -= self.FARADS

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        ground = v[self.nodes[1]]
        for i, volts, g in self._holds():
            amps = g * (v[self.nodes[i]] - ground - volts)
            out[i] += amps
            out[1] -= amps
        if self.state.alive:
            out[3] -= self.FARADS
            out[1] += self.FARADS
        return tuple(out)


def sentence(words: str) -> bytes:
    """An NMEA sentence, with the check at its end."""
    check = 0
    for letter in words.encode("ascii"):
        check ^= letter
    return f"${words}*{check:02X}\r\n".encode("ascii")


@dataclass
class _Sky:
    seen: bool = True

    def says(self, second: int) -> bytes:
        """What it says every second. It has its place from the second one on, where a real one
        takes half a minute under the open sky, and far longer at a window."""
        minutes, seconds = divmod(second, 60)
        hours, minutes = divmod(minutes, 60)
        at = f"{(_HOUR + hours) % 24:02d}{minutes:02d}{seconds:02d}.00"
        if not self.seen or second < 2:
            return sentence(f"GPRMC,{at},V,,,,,,,{_DAY},,,N") + sentence(f"GPGGA,{at},,,,,0,00,99.99,,,,,,")
        return (sentence(f"GPRMC,{at},A,{LATITUDE},{LONGITUDE},0.000,,{_DAY},,,A")
                + sentence(f"GPGGA,{at},{LATITUDE},{LONGITUDE},1,08,1.01,{HEIGHT_M:.1f},M,47.0,M,,"))


_KINDS = (
    (r"(GY)?(GPS)?NEO[678]M|(GY)?NEO6MV2", "gps"),
    (r"HC0[56]", "bluetooth"),
    (r"HC12", "far-radio"),
)


def serial_module(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a GPS receiver, a Bluetooth module or an HC-12, or None for anything else."""
    kind = next((kind for pattern, kind in _KINDS if re.match(pattern, part.text)), None)
    if kind is None:
        return None
    plus, minus = node_of(part, "VCC", "VIN"), node_of(part, "GND")
    rx, tx = node_of(part, "RXD", "RX"), node_of(part, "TXD", "TX")
    if plus is None or minus is None or tx is None:
        return Unmodelled("pins-unnamed")
    clock, sky, far = part.inner(), _Sky(), Far()
    lowest = {"gps": 2.7, "bluetooth": 3.1}.get(kind, 3.0)
    port = Port(plus, minus, rx, tx, clock, lowest=lowest,
                beat=sky.says if kind == "gps" else None,
                came=None if kind == "gps" else far.came.append)
    far.says = port.said.extend
    draws = {"gps": 45e-3, "bluetooth": 30e-3}.get(kind, 16e-3)
    elements: list[Element] = [port, Capacitor(clock, minus, Port.FARADS),
                               Resistor(plus, minus, 5.0 / draws)]
    linked = node_of(part, "STATE") if kind == "bluetooth" else None
    if linked is not None and linked not in part.open_nodes:
        # High while somebody is connected, which somebody is.
        elements.append(Resistor(plus, linked, 2.2e3))
        elements.append(Resistor(linked, minus, 4.3e3))

    def meet(value: float) -> None:
        sky.seen = value > 0.5

    def read(v: Volts) -> Reading:
        return Reading(v[plus] - v[minus], draws * (v[plus] - v[minus]) / 5.0,
                       "" if port.state.alive else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, 6.0 if kind == "bluetooth" else 5.5)
        if port.fought:
            yield "serial-not-crossed", {}
        elif port.state.odd > 5 and port.state.odd > port.state.came / 4:
            yield "serial-speed", {"limit": 9600.0}

    return PartModel(
        "sensor", elements, read, [Control(part.ref, "sky", 1.0, meet)] if kind == "gps" else [],
        notes=[kind], alarms=alarms, wants_volts=5.0, due=port.due, power=(plus, minus),
        drives=(tx,), far=None if kind == "gps" else far,
    )


__all__ = ["HEIGHT_M", "LATITUDE", "LONGITUDE", "Port", "sentence", "serial_module"]
