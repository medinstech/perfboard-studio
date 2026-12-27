"""The sensors that answer a program over ONE wire, by how long they hold it down: a DHT11 or
DHT22, and a DS18B20.

Unlike I2C (``simbus``) this goes by edges, in the circuit itself: the wire has a resistor
holding it up, or it does not and nothing is heard, and the program's own timing is what decides
whether a bit is read right.

A protocol here is a function of what it remembers, what happened and when, and it answers with
what it remembers now, whether it holds the wire down and when it next wants to be asked. It
changes nothing, because the solver asks about steps it may take back.

Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from .simparts import (
    TEMPERATURE_RANGE,
    Alarm,
    Control,
    PartModel,
    PartView,
    Reading,
    Unmodelled,
    Volts,
    node_of,
    supply_alarms,
)
from .simsolver import Capacitor, Discrete

type Event = Literal["down", "up", "time"]
#: What is remembered, whether the wire is held down, and when to ask again.
type Answer = tuple[Any, bool, float]

_NEVER = math.inf


@dataclass(frozen=True, slots=True)
class _Doing:
    alive: bool = False
    #: The wire is high, as this part hears it.
    high: bool = True
    memory: Any = None
    pulls: bool = False
    until: float = _NEVER


class _OnOneWire(Discrete):
    """A part on one wire. Its clock is a capacitor charged a volt a second; with nothing in
    its memory the clock stands at nought, and starts when the wire goes down."""

    FARADS = 1e-7
    state: _Doing

    def __init__(
        self, nodes: tuple[int, int, int, int], tell: Callable[[Any, Event, bool, float], Answer],
        *, lowest: float, idle: float,
    ) -> None:
        """``nodes`` are its supply, the wire, its ground and its clock."""
        self.nodes = nodes
        self.state = _Doing()
        self._tell = tell
        self._lowest = lowest
        self._idle = idle
        self._now = 0.0
        self._shown = self.state

    def _at(self, v: Volts) -> tuple[float, float, float]:
        plus, wire, minus, clock = self.nodes
        ground = v[minus]
        return v[plus] - ground, v[wire] - ground, v[clock] - ground

    def _level(self, span: float) -> float:
        return span * (0.3 if self.state.high else 0.6)

    def next_state(self, v: Volts) -> _Doing:
        was = self.state
        span, wire, now = self._at(v)
        if span < self._lowest * (0.95 if was.alive else 1.0):
            return _Doing()
        if not was.alive:
            # Whatever the wire does as the power comes is nobody speaking.
            return _Doing(alive=True, high=wire > 0.45 * span)
        high = wire > self._level(span)
        if high != was.high:
            event: Event = "up" if high else "down"
        elif now >= was.until:
            event = "time"
        else:
            return was
        since = now if was.memory is not None else 0.0
        memory, pulls, until = self._tell(was.memory, event, high, since)
        return _Doing(True, high, memory, pulls, until)

    def margins(self, v: Volts) -> Sequence[float]:
        was = self.state
        span, wire, now = self._at(v)
        return (
            span - self._lowest * (0.95 if was.alive else 1.0),
            wire - (self._level(span) if was.alive else 0.45 * span),
            0.0 if was.until == _NEVER else now - was.until,
        )

    def accepted(self, v: Volts) -> None:
        self._now = self._at(v)[2]
        self._shown = self.state

    def due(self) -> float:
        """How long until it lets go of the wire or takes hold of it, or listens."""
        if self.state is not self._shown:
            return 0.0
        return max(self.state.until - self._now, 0.0)

    def _links(self) -> list[tuple[int, int, float]]:
        # Drawn below its lowest too, or a weak supply would come back up and have it on and off.
        links = [(0, 2, self._idle)]
        if self.state.pulls:
            links.append((1, 2, 1 / 40.0))
        if self.state.memory is None:
            links.append((3, 2, 0.1))
        return links

    def _charge(self) -> float:
        return 0.0 if self.state.memory is None else self.FARADS

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        for i, j, g in self._links():
            a[self._s[i * 4 + i]] += g
            a[self._s[j * 4 + j]] += g
            a[self._s[i * 4 + j]] -= g
            a[self._s[j * 4 + i]] -= g
        b[self.nodes[3]] += self._charge()
        b[self.nodes[2]] -= self._charge()

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * 4
        for i, j, g in self._links():
            amps = g * (v[self.nodes[i]] - v[self.nodes[j]])
            out[i] += amps
            out[j] -= amps
        out[3] -= self._charge()
        out[2] += self._charge()
        return tuple(out)


def _bits(value: int, count: int) -> list[int]:
    """The bits of a number, the highest first."""
    return [value >> k & 1 for k in reversed(range(count))]


# ---------------------------------------------------------------------------
# DHT11 and DHT22
# ---------------------------------------------------------------------------


def dht_bits(kind: str, degrees: float, humidity: float) -> list[int]:
    """The forty bits one sends for what it measures, as its datasheet lays them out."""
    if kind == "DHT11":
        warm, wet = round(min(max(degrees, 0.0), 50.0)), round(min(max(humidity, 20.0), 90.0))
        parts = [wet, 0, warm, 0]
    else:
        tenths = round(min(max(degrees, -40.0), 80.0) * 10)
        wet = round(min(max(humidity, 0.0), 100.0) * 10)
        warm = abs(tenths) | (0x8000 if tenths < 0 else 0)
        parts = [wet >> 8, wet & 255, warm >> 8, warm & 255]
    parts.append(sum(parts) & 255)
    return [bit for part in parts for bit in _bits(part, 8)]


def dht_protocol(
    kind: str, measures: Callable[[], tuple[float, float]]
) -> Callable[[Any, Event, bool, float], Answer]:
    """Held down for long enough and let go of, it answers: 80 microseconds down and 80 up,
    then 50 down before each bit, which is 26 up for a 0 and 70 for a 1.

    It remembers when the wire went down, or the lengths it still has to send."""
    called = 0.015 if kind == "DHT11" else 0.0008

    def tell(memory: Any, event: Event, _high: bool, now: float) -> Answer:
        if memory is None:
            return (("held", now), False, _NEVER) if event == "down" else (None, False, _NEVER)
        doing, *rest = memory
        if doing == "held":
            if event != "up":
                return memory, False, _NEVER
            if now - rest[0] < called:
                return None, False, _NEVER
            # Every other length is one it holds the wire down for, the first being its answer.
            lengths = [80e-6, 80e-6]
            for bit in dht_bits(kind, *measures()):
                lengths += [50e-6, 70e-6 if bit else 26e-6]
            lengths.append(50e-6)
            return ("says", False, now + 30e-6, *lengths), False, now + 30e-6
        down, until, *lengths = rest
        if event != "time":
            return memory, down, until
        if not lengths:
            return None, False, _NEVER
        until += lengths[0]
        return ("says", not down, until, *lengths[1:]), not down, until

    return tell


_HUMIDITY = "RH"


def _dht(part: PartView) -> PartModel | Unmodelled:
    kind = "DHT11" if part.text.startswith("DHT11") else "DHT22"
    cold, hot = TEMPERATURE_RANGE
    now = [22.0, 45.0]

    def warm(value: float) -> None:
        now[0] = cold + (hot - cold) * value

    def wet(value: float) -> None:
        now[1] = 100 * value

    return _model(
        part, dht_protocol(kind, lambda: (now[0], now[1])), ("DATA", "SDA", "OUT", "S", "SIG"),
        [Control(part.ref, "temperature", (now[0] - cold) / (hot - cold), warm),
         Control(part.ref, "humidity", now[1] / 100, wet, which=_HUMIDITY)],
        most=5.5 if kind == "DHT11" else 6.0, idle=5e-5 / 5, note="humidity-sensor",
    )


# ---------------------------------------------------------------------------
# DS18B20
# ---------------------------------------------------------------------------


def crc8(data: Sequence[int]) -> int:
    """The check byte of a 1-Wire part."""
    crc = 0
    for byte in data:
        for k in range(8):
            mixed = (crc ^ byte >> k) & 1
            crc = crc >> 1 ^ (0x8C if mixed else 0)
    return crc


def _sent(data: Sequence[int]) -> tuple[int, ...]:
    """Bytes as they go over the wire: each with its lowest bit first."""
    return tuple(byte >> k & 1 for byte in data for k in range(8))


@dataclass(frozen=True, slots=True)
class _Thermometer:
    """What a DS18B20 remembers between two edges."""

    #: What the bits it hears mean: "rom", "match", "search", "command", "write"; "busy" and
    #: "deaf" are not listening until the next reset.
    mode: str = "deaf"
    #: What it is in the middle of: "listens" to a bit, "waits" before it says it is "here",
    #: or holds the wire for a "bit" that is 0; and until when.
    doing: str = ""
    until: float = _NEVER
    #: When the wire last went down.
    since: float = 0.0
    heard: tuple[int, ...] = ()
    says: tuple[int, ...] = ()
    #: Sixteenths of a degree: what it measured last, which is 85 degrees until it has, and
    #: what it is measuring now with when that will be done.
    measured: int = 85 * 16
    measuring: int | None = None
    ready: float = 0.0
    #: Its two alarm bytes and how finely it measures, as a program may write them.
    settings: tuple[int, int, int] = (0x4B, 0x46, 0x7F)


def _number(bits: Sequence[int]) -> int:
    return sum(bit << k for k, bit in enumerate(bits))


def ds18b20_protocol(
    rom: Sequence[int], degrees: Callable[[], float]
) -> Callable[[Any, Event, bool, float], Answer]:
    """Every slot begins with the program pulling the wire down. Down for half a millisecond is
    a reset, which is answered; otherwise a bit is listened to 30 microseconds in, or said by
    holding the wire down that long."""
    code = _sent(rom)

    def asked(m: _Thermometer, at: int) -> _Thermometer:
        """The next bit of a search: it says its own, then the other way round, and listens."""
        return replace(m, says=(code[at], 1 - code[at]))

    def heard(m: _Thermometer, bit: int, now: float) -> _Thermometer:
        bits = (*m.heard, bit)
        m = replace(m, heard=bits)
        if m.mode == "search":
            if bit != code[len(bits) - 1]:
                return replace(m, mode="deaf")
            if len(bits) == 64:
                return replace(m, mode="command", heard=())
            return asked(m, len(bits))
        if len(bits) < {"match": 64, "write": 24}.get(m.mode, 8):
            return m
        m = replace(m, heard=())
        if m.mode == "match":
            return replace(m, mode="command" if bits == code else "deaf")
        if m.mode == "write":
            high, low, how = (_number(bits[at:at + 8]) for at in (0, 8, 16))
            return replace(m, mode="deaf", settings=(high, low, how & 0x60 | 0x1F))
        byte = _number(bits)
        if m.mode == "rom":
            if byte == 0xF0:
                return asked(replace(m, mode="search"), 0)
            if byte == 0x33:
                return replace(m, mode="command", says=code)
            return replace(m, mode={0xCC: "command", 0x55: "match"}.get(byte, "deaf"))
        if byte == 0x44:
            step = 1 << 3 - (m.settings[2] >> 5 & 3)
            raw = math.floor(min(max(degrees(), -55.0), 125.0) * 16 / step + 0.5) * step
            return replace(m, mode="busy", measuring=raw, ready=now + 0.75 / step)
        if byte == 0xBE:
            raw = m.measured & 0xFFFF
            data = [raw & 255, raw >> 8, *m.settings, 0xFF, 0x0C, 0x10]
            return replace(m, mode="deaf", says=_sent([*data, crc8(data)]))
        return replace(m, mode="write" if byte == 0x4E else "deaf")

    def answer(m: _Thermometer) -> Answer:
        return m, m.doing in ("here", "bit"), m.until

    def busy(m: _Thermometer, doing: str, until: float) -> Answer:
        return answer(replace(m, doing=doing, until=until))

    def tell(memory: Any, event: Event, high: bool, now: float) -> Answer:
        m: _Thermometer = memory or _Thermometer()
        if m.measuring is not None and now >= m.ready:
            m = replace(m, measured=m.measuring, measuring=None)
        if event == "time":
            if m.doing == "waits":
                return busy(m, "here", now + 120e-6)
            if m.doing == "listens":
                m = heard(m, int(high), now)
            elif m.doing == "here":
                # Its own hold on the wire is not the program's.
                m = replace(m, since=now)
            return busy(m, "", _NEVER)
        if event == "up":
            if m.doing in ("", "listens") and now - m.since > 400e-6:
                return busy(replace(m, mode="rom", heard=(), says=()), "waits", now + 30e-6)
            return answer(m)
        if m.doing:
            return answer(m)
        m = replace(m, since=now)
        if m.says or m.mode == "busy":
            bit = m.says[0] if m.says else int(m.measuring is None)
            m = replace(m, says=m.says[1:])
            return answer(m) if bit else busy(m, "bit", now + 30e-6)
        return answer(m) if m.mode == "deaf" else busy(m, "listens", now + 30e-6)

    return tell


def rom_code(ref: str) -> list[int]:
    """The number a DS18B20 is known by, which no two have: made of the name the part has."""
    number = 0
    for letter in ref:
        number = (number * 131 + ord(letter)) & 0xFFFFFFFFFFFF
    data = [0x28, *number.to_bytes(6, "little")]
    return [*data, crc8(data)]


def _ds18b20(part: PartView) -> PartModel | Unmodelled:
    cold, hot = TEMPERATURE_RANGE
    now = [22.0]

    def warm(value: float) -> None:
        now[0] = cold + (hot - cold) * value

    return _model(
        part, ds18b20_protocol(rom_code(part.ref), lambda: now[0]), ("DQ", "DATA", "S", "SIG", "OUT"),
        [Control(part.ref, "temperature", (now[0] - cold) / (hot - cold), warm)],
        most=5.5, idle=1e-4 / 5, note="wire-thermometer",
    )


# ---------------------------------------------------------------------------
# The part
# ---------------------------------------------------------------------------


def _model(
    part: PartView, tell: Callable[[Any, Event, bool, float], Answer], wire_names: tuple[str, ...],
    controls: list[Control], *, most: float, idle: float, note: str,
) -> PartModel | Unmodelled:
    plus = node_of(part, "VDD", "VCC", "5V", "+5V", "+", "VIN")
    minus = node_of(part, "GND", "VSS", "-")
    wire = node_of(part, *wire_names)
    if plus is None or minus is None or wire is None:
        return Unmodelled("pins-unnamed")
    if plus == minus:
        return Unmodelled("fed-by-its-data-wire")
    for control in controls:
        control.apply(control.value)
    clock = part.inner()
    talker = _OnOneWire((plus, wire, minus, clock), tell, lowest=2.8, idle=idle)
    joined = wire not in part.open_nodes

    def read(v: Volts) -> Reading:
        state = "" if talker.state.alive else "unpowered"
        return Reading(v[plus] - v[minus], talker.currents(v)[0], state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, most)
        state = talker.state
        if joined and state.alive and not state.high and not state.pulls:
            yield "data-needs-pull-up", {}

    return PartModel(
        "sensor", [talker, Capacitor(clock, minus, _OnOneWire.FARADS)], read, controls,
        notes=[note], alarms=alarms, wants_volts=5.0, power=(plus, minus), due=talker.due,
    )


def talks_on_one_wire(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a DHT or a DS18B20, or None for anything else."""
    if re.match(r"DHT(11|2[012])|AM230[12]", part.text):
        return _dht(part)
    if re.match(r"(DS)?18B20", part.text):
        return _ds18b20(part)
    return None
