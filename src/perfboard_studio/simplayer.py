"""A DFPlayer Mini: the little board that plays music off a memory card because a program tells
it to, over two serial wires.

What it is told and what it says back is Flyron's FN-M16P datasheet: 9600 baud, a message of ten
bytes with a check in it or eight without. There is no card and no music here. In their place
every folder has ten tracks of five seconds, and each is one steady tone, a note of the scale by
its number, so that whoever listens can tell them apart.

Everything goes by edges in the circuit itself, as on a sensor's one wire (``simwire``): what
the program sends is read off the RX pin whichever pin of the chip it comes from, and the answer
is put on TX. Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace

from .simparts import (
    Alarm,
    PartModel,
    PartView,
    Reading,
    Unmodelled,
    Volts,
    node_of,
    step,
    supply_alarms,
)
from .simsolver import Behaviour, Clock, Discrete, Resistor

_NEVER = math.inf
_BIT = 1 / 9600
#: How many tracks a folder has, how many folders there are, and how long a track is.
TRACKS, FOLDERS, SECONDS = 10, 10, 5.0
#: How long it takes to start, for a card with little on it, and to begin an answer.
_STARTS, _THINKS = 0.5, 2e-3
#: How long a button is held before it is held for long, and how often the volume moves then.
_LONG, _AGAIN = 1.0, 0.2
#: How far the tone swings at full volume, of what the supply allows: about what music does.
_LOUD = 0.4
_SCALE = (0, 2, 4, 5, 7, 9, 11, 12, 14, 16)

_SLEEPING, _BAD_CHECK, _NO_SUCH, _NOT_THERE, _NOTHING_PLAYS = 2, 4, 5, 6, 7


def message(command: int, parameter: int, answer: bool = False) -> bytes:
    """The ten bytes of one message, either way."""
    said = bytes([0xFF, 6, command, answer, parameter >> 8 & 255, parameter & 255])
    return b"\x7e" + said + (-sum(said) & 0xFFFF).to_bytes(2, "big") + b"\xef"


def _runs(said: bytes) -> tuple[float, ...]:
    """How long the wire is low and how long it is high, in turn, for these bytes."""
    out: list[float] = []
    was = 1
    for byte in said:
        for bit in (0, *(byte >> k & 1 for k in range(8)), 1):
            if bit == was and out:
                out[-1] += _BIT
            else:
                out.append(_BIT)
            was = bit
    return tuple(out)


@dataclass(frozen=True, slots=True)
class _Doing:
    alive: bool = False
    #: Whether it has started, and when it will have.
    ready: bool = False
    wakes: float = _NEVER
    #: RX: whether it is high, when the byte on it began, how far into it, and what has come.
    high: bool = True
    begun: float | None = None
    bit: int = 0
    value: int = 0
    heard: bytes = b""
    #: TX: whether it is held low, when that changes, and how long each turn after that is.
    low: bool = False
    turns: float = _NEVER
    runs: tuple[float, ...] = ()
    #: "" is stopped, else "playing", "paused" or "asleep".
    doing: str = ""
    track: int = 0
    ends: float = _NEVER
    left: float = SECONDS
    #: What happens at the end of a track: "" for nothing, "one" again, "all", "random".
    how: str = ""
    #: The track and what was left of it that an advertisement has cut into.
    cut: tuple[int, float] | None = None
    volume: int = 30
    sound: int = 0
    #: Which way the tone swings now, and when it swings back.
    up: bool = True
    swings: float = _NEVER
    #: Nobody listens: with nothing on its outputs no tone is worked out.
    mute: bool = False
    #: For each button pin that is down, since when, and when it next does something by itself.
    keys: tuple[tuple[float, float] | None, ...] = (None,) * 4

    @property
    def until(self) -> float:
        return min(
            self.wakes, self.turns, self.ends, self.swings,
            _NEVER if self.begun is None else self.begun + 9.5 * _BIT,
            *(key[1] for key in self.keys if key is not None),
        )


def _half(track: int) -> float:
    return 0.5 / (261.63 * 2 ** (_SCALE[(track - 1) % len(_SCALE)] / 12))


def _say(s: _Doing, now: float, command: int, parameter: int) -> _Doing:
    runs = _runs(message(command, parameter))
    if s.turns != _NEVER:
        return replace(s, runs=s.runs + runs)
    return replace(s, low=False, turns=now + _THINKS, runs=runs)


def _stop(s: _Doing, doing: str = "") -> _Doing:
    return replace(s, doing=doing, ends=_NEVER, swings=_NEVER, cut=None)


def _play(s: _Doing, now: float, track: int, how: str = "", left: float = SECONDS) -> _Doing:
    return replace(s, doing="playing", track=track, how=how, ends=now + left, up=True,
                   swings=_NEVER if s.mute else now + _half(track))


def _pause(s: _Doing, now: float) -> _Doing:
    if s.doing != "playing":
        return s
    return replace(s, doing="paused", left=s.ends - now, ends=_NEVER, swings=_NEVER)


def _go_on(s: _Doing, now: float) -> _Doing:
    if s.doing == "paused":
        return _play(s, now, s.track, s.how, s.left)
    return s if s.doing == "playing" else _play(s, now, s.track or 1)


def _finish(s: _Doing, now: float) -> _Doing:
    """The track is over."""
    s = _say(s, now, 0x3D, s.track)
    if s.cut is not None:
        track, left = s.cut
        return _play(replace(s, cut=None), now, track, s.how, left)
    if s.how == "one":
        return _play(s, now, s.track, s.how)
    if s.how == "all":
        return _play(s, now, s.track % TRACKS + 1, s.how)
    if s.how == "random":
        return _play(s, now, s.track * 7 % 11, s.how)
    return _stop(s)


def _asked(s: _Doing, command: int, parameter: int) -> int | None:
    """What it says to a question, or None where that is no question."""
    if command == 0x42:
        return 0x1000 if s.doing == "asleep" else 0x0200 | ("", "playing", "paused").index(s.doing)
    return {
        0x3F: 2, 0x43: s.volume, 0x44: s.sound, 0x47: 0, 0x48: TRACKS, 0x4B: 0, 0x4C: s.track,
        0x4E: TRACKS if 1 <= parameter <= FOLDERS else 0, 0x4F: FOLDERS,
    }.get(command)


def _told(s: _Doing, now: float, said: bytes) -> _Doing:
    """What it does about one message."""
    command, wants, high, low = said[3:7]
    parameter = high << 8 | low
    if len(said) == 10 and message(command, parameter, bool(wants))[7:9] != said[7:9]:
        return _say(s, now, 0x40, _BAD_CHECK)
    if command == 0x0C:
        s = _Doing(alive=True, high=s.high, wakes=now + _STARTS, low=s.low, turns=s.turns,
                   runs=s.runs, mute=s.mute)
        return _say(s, now, 0x41, 0) if wants else s
    if s.doing == "asleep" and command not in (0x09, 0x42):
        return _say(s, now, 0x40, _SLEEPING)
    if wants:
        s = _say(s, now, 0x41, 0)
    if (answer := _asked(s, command, parameter)) is not None:
        if command == 0x4E and not answer:
            return _say(s, now, 0x40, _NOT_THERE)
        return _say(s, now, command, answer)
    if command in (0x03, 0x08):
        if not 1 <= parameter <= TRACKS:
            return _say(s, now, 0x40, _NO_SUCH)
        return _play(replace(s, cut=None), now, parameter, "one" if command == 0x08 else "")
    if command in (0x0F, 0x12, 0x13, 0x14):
        folder, track = {0x0F: (high, low), 0x14: (parameter >> 12, parameter & 0xFFF)}.get(
            command, (1, parameter))
        if command == 0x13 and s.doing != "playing":
            return _say(s, now, 0x40, _NOTHING_PLAYS)
        if not (1 <= folder <= FOLDERS and 1 <= track <= TRACKS):
            return _say(s, now, 0x40, _NOT_THERE)
        if command == 0x13:
            return _play(replace(s, cut=s.cut or (s.track, s.ends - now)), now, track, s.how)
        return _play(replace(s, cut=None), now, track)
    if command == 0x01:
        return _play(replace(s, cut=None), now, s.track % TRACKS + 1)
    if command == 0x02:
        return _play(replace(s, cut=None), now, (s.track - 2) % TRACKS + 1 if s.track else TRACKS)
    if command == 0x04:
        return replace(s, volume=min(s.volume + 1, 30))
    if command == 0x05:
        return replace(s, volume=max(s.volume - 1, 0))
    if command == 0x06:
        return replace(s, volume=min(parameter, 30))
    if command == 0x07:
        return replace(s, sound=min(parameter, 5))
    if command == 0x09:
        return _stop(s)
    if command == 0x0A:
        return _stop(s, "asleep")
    if command == 0x0D:
        return _go_on(s, now)
    if command == 0x0E:
        return _pause(s, now)
    if command in (0x11, 0x17):
        return _play(s, now, 1, "all") if parameter else _stop(s)
    if command == 0x15 and s.cut is not None:
        track, left = s.cut
        return _play(replace(s, cut=None), now, track, s.how, left)
    if command == 0x16:
        return _stop(s)
    if command == 0x18:
        return _play(s, now, 1, "random")
    if command == 0x19 and s.doing == "playing":
        return replace(s, how="" if parameter else "one")
    return s


def _came(s: _Doing, now: float, byte: int) -> _Doing:
    """One byte has come."""
    heard = s.heard + bytes([byte])
    if heard[:3] != b"\x7e\xff\x06"[:len(heard)]:
        heard = b"\x7e" if byte == 0x7E else b""
    whole = len(heard) in (8, 10) and byte == 0xEF
    s = replace(s, heard=b"" if whole or len(heard) >= 10 else heard)
    return _told(s, now, heard) if whole and s.ready else s


def _filled(s: _Doing, upto: int) -> _Doing:
    """The bits of a byte that have gone by since it last changed, all of them as it was."""
    value = s.value
    if s.high:
        for k in range(max(s.bit, 1), min(upto, 9)):
            value |= 1 << k - 1
    return replace(s, bit=upto, value=value)


def _due(s: _Doing, now: float) -> _Doing:
    """The first of what its own clock has come to."""
    at = s.until
    if s.begun is not None and s.begun + 9.5 * _BIT == at:
        whole = _filled(s, 9)
        s = replace(whole, begun=None)
        # With no stop bit it was never a byte: noise, or another speed.
        return _came(s, now, whole.value) if s.high else replace(s, heard=b"")
    if s.turns == at:
        if not s.runs:
            return replace(s, turns=_NEVER, low=False)
        return replace(s, low=not s.low, turns=at + s.runs[0], runs=s.runs[1:])
    if s.swings == at:
        return replace(s, up=not s.up, swings=at + _half(s.track))
    if s.ends == at:
        return _finish(s, now)
    if s.wakes == at:
        return _say(replace(s, ready=True, wakes=_NEVER), now, 0x3F, 2)
    for k, key in enumerate(s.keys):
        if key is not None and key[1] == at:
            keys = (*s.keys[:k], (key[0], at + _AGAIN if k < 2 else _NEVER), *s.keys[k + 1:])
            s = replace(s, keys=keys)
            return replace(s, volume=min(max(s.volume + (-1, 1, 0, 0)[k], 0), 30))
    return s


def _pressed(s: _Doing, now: float, k: int, down: bool) -> _Doing:
    """A button on IO1, IO2, ADKEY1 or ADKEY2: the one before, the next, the first, the fifth."""
    was = s.keys[k]
    s = replace(s, keys=(*s.keys[:k], (now, now + _LONG) if down else None, *s.keys[k + 1:]))
    if down or was is None or not s.ready or s.doing == "asleep":
        return s
    if now - was[0] < 0.02 or was[1] != was[0] + _LONG:
        return s
    if k < 2:
        return _told(s, now, message((0x02, 0x01)[k], 0))
    return _play(replace(s, cut=None), now, (1, 5)[k - 2])


class Player(Discrete):
    """Its clock is a capacitor charged a volt a second for as long as it has power."""

    FARADS = 1e-7
    state: _Doing

    def __init__(
        self, plus: int, rx: int, tx: int, busy: int, keys: Sequence[int], minus: int, clock: int,
        tone: int, *, mute: bool,
    ) -> None:
        self.nodes = (plus, minus, rx, *keys, tx, busy, clock, tone)
        self.state = _Doing(mute=mute)
        self._now = 0.0
        self._rail = 3.3
        self._shown = self.state
        #: Whether somebody has pulled its TX down while it held it high.
        self.fought = False

    def next_state(self, v: Volts) -> _Doing:
        s = self.state
        nodes = self.nodes
        ground = v[nodes[1]]
        if v[nodes[0]] - ground < (2.8 if s.alive else 3.0):
            return _Doing(mute=s.mute)
        if not s.alive:
            return replace(s, alive=True, high=v[nodes[2]] - ground > 1.6, wakes=_STARTS)
        now = v[nodes[9]] - ground
        while now >= s.until:
            s = _due(s, now)
        rx = v[nodes[2]] - ground
        if (rx > (1.0 if s.high else 2.3)) != s.high:
            if s.begun is not None:
                s = _filled(s, round((now - s.begun) / _BIT))
            elif s.high:
                s = replace(s, begun=now, bit=0, value=0)
            s = replace(s, high=not s.high)
        for k in range(4):
            down = v[nodes[3 + k]] - ground < (2.3 if s.keys[k] else 1.0)
            if down != (s.keys[k] is not None):
                s = _pressed(s, now, k, down)
        return s

    def margins(self, v: Volts) -> Sequence[float]:
        s, nodes = self.state, self.nodes
        ground = v[nodes[1]]
        until = s.until
        return (
            v[nodes[0]] - ground - (2.8 if s.alive else 3.0),
            v[nodes[2]] - ground - (1.0 if s.high else 2.3),
            *(v[nodes[3 + k]] - ground - (2.3 if s.keys[k] else 1.0) for k in range(4)),
            0.0 if until == _NEVER else v[nodes[9]] - ground - until,
        )

    def accepted(self, v: Volts) -> None:
        s, ground = self.state, v[self.nodes[1]]
        self._now = v[self.nodes[9]] - ground
        self._rail = min(max(v[self.nodes[0]] - ground, 0.0), 3.3)
        if s.alive and s is self._shown and not s.low and v[self.nodes[7]] - ground < 1.2:
            self.fought = True
        self._shown = s

    def due(self) -> float:
        """How long until TX moves, or BUSY. Its tone is nothing a program reads."""
        s = self.state
        if s is not self._shown:
            return 0.0
        return max(min(s.turns, s.ends, s.wakes) - self._now, 0.0)

    def _holds(self) -> list[tuple[int, float, float]]:
        """Where it holds a pin, at what voltage over its ground, and how firmly."""
        s = self.state
        if not s.alive:
            return [(9, 0.0, 0.1), (10, 0.0, 1.0)]
        swing = _LOUD * s.volume / 30 if s.doing == "playing" else 0.0
        return [
            (7, 0.0 if s.low else self._rail, 0.01),
            (8, 0.0 if s.doing == "playing" else self._rail, 0.01),
            (10, swing if s.up else -swing, 1.0),
            *((k, self._rail, 1e-5) for k in range(2, 7)),
        ]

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
            b[nodes[9]] += self.FARADS
            b[nodes[1]] -= self.FARADS

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        ground = v[self.nodes[1]]
        for i, volts, g in self._holds():
            amps = g * (v[self.nodes[i]] - ground - volts)
            out[i] += amps
            out[1] -= amps
        if self.state.alive:
            out[9] -= self.FARADS
            out[1] += self.FARADS
        return tuple(out)


def _amplifier(at: Volts) -> Sequence[float]:
    """Both ends of the speaker rest at half the supply and are pushed opposite ways."""
    plus, minus, one, two, tone = at
    span = max(plus - minus, 0.0)
    on = step(span - 2.8, 0.05)
    amps = [
        on * 1.5 * math.tanh((minus + span / 2 * (1 + way * (tone - minus)) - out) / 0.6)
        for way, out in ((1, one), (-1, two))
    ]
    from_plus = sum(max(each, 0.0) for each in amps)
    return (from_plus, sum(amps) - from_plus, -amps[0], -amps[1], 0.0)


def music_player(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a DFPlayer Mini, or None for anything else."""
    if not re.match(r"DFPLAYER|DFR0299|FNM16P|MP3TF16P", part.text):
        return None
    pins = [node_of(part, name) for name in ("VCC", "GND", "RX", "TX")]
    if None in pins:
        return Unmodelled("pins-unnamed")
    plus, minus, rx, tx = (node for node in pins if node is not None)

    def pin(name: str) -> int:
        node = node_of(part, name)
        return part.inner() if node is None else node

    one, two, clock, tone = pin("SPK1"), pin("SPK2"), part.inner(), part.inner()
    player = Player(plus, rx, tx, pin("BUSY"), [pin(n) for n in ("IO1", "IO2", "ADKEY1", "ADKEY2")],
                    minus, clock, tone, mute=all(
                        node_of(part, name) in {None, *part.open_nodes}
                        for name in ("SPK1", "SPK2", "DAC_R", "DAC_L")))
    grounds = {part.nodes[p] for p in part.pins if part.names.get(p) == "GND"} - {minus}

    def read(v: Volts) -> Reading:
        s = player.state
        volts = v[plus] - v[minus]
        if not s.alive:
            return Reading(volts, None, "unpowered")
        playing = s.doing in ("playing", "paused")
        return Reading(volts, None, s.doing if playing else "silent",
                       track=s.track if playing else None)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, 5.5)
        if minus in (one, two):
            yield "speaker-grounded", {}
        if player.fought:
            yield "serial-not-crossed", {}

    return PartModel(
        "sensor",
        [player, Clock(clock, minus, Player.FARADS), Resistor(plus, minus, 330.0),
         Behaviour((plus, minus, one, two, tone), _amplifier),
         *(Resistor(pin(name), tone, 100.0) for name in ("DAC_R", "DAC_L")),
         *(Resistor(node, minus, 0.01) for node in grounds)],
        read, notes=["music-player"], alarms=alarms, wants_volts=5.0, due=player.due,
        power=(plus, minus), drives=(tx,),
        # With no button on it, what it is told is all that has it play.
        needs=(rx, minus) if all(
            pin(name) in part.open_nodes for name in ("IO1", "IO2", "ADKEY1", "ADKEY2")) else (),
    )


__all__ = ["FOLDERS", "SECONDS", "TRACKS", "Player", "message", "music_player"]
