"""An infrared receiver and the remote control in the hand: a TSOP38238 or a VS1838B, and the
twenty-one keys of the little remote that comes in Arduino kits, which speaks NEC.

The receiver holds its output high and pulls it down while light flashing at 38 kHz falls on
it, so what a program sees is the remote's code turned over. Hangs off ``simparts`` and
``simsolver``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace

from .simparts import (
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

#: The remote's keys, row by row, and the byte each sends. Its address is nought.
REMOTE = (
    ("CH-", "CH", "CH+"), ("PREV", "NEXT", "PLAY"), ("VOL-", "VOL+", "EQ"),
    ("0", "100+", "200+"), ("1", "2", "3"), ("4", "5", "6"), ("7", "8", "9"),
)
CODES = {
    "CH-": 0x45, "CH": 0x46, "CH+": 0x47, "PREV": 0x44, "NEXT": 0x40, "PLAY": 0x43,
    "VOL-": 0x07, "VOL+": 0x15, "EQ": 0x09, "0": 0x16, "100+": 0x19, "200+": 0x0D,
    "1": 0x0C, "2": 0x18, "3": 0x5E, "4": 0x08, "5": 0x1C, "6": 0x5A, "7": 0x42, "8": 0x52,
    "9": 0x4A,
}

_UNIT = 562.5e-6
#: What is sent every so often while a key is held, instead of its code again.
_AGAIN = (9e-3, 2.25e-3, _UNIT)
_EVERY = 0.108


def nec(command: int) -> tuple[float, ...]:
    """How long the light flashes and how long it is dark, in turn, for one key."""
    out = [9e-3, 4.5e-3]
    for byte in (0x00, 0xFF, command, command ^ 0xFF):
        for k in range(8):
            out += [_UNIT, _UNIT * (3 if byte >> k & 1 else 1)]
    return (*out, _UNIT)


@dataclass(frozen=True, slots=True)
class _Sending:
    alive: bool = False
    #: How many presses it has begun with, so that a quick one is not lost.
    presses: int = 0
    #: What is being sent, how far it has got, where the clock began and where it next acts.
    times: tuple[float, ...] = ()
    at: int = 0
    began: float = 0.0
    until: float = math.inf


class Receiver(Discrete):
    """Its clock is a capacitor charged a volt a second while something is sent."""

    FARADS = 1e-7
    state: _Sending

    def __init__(self, plus: int, out: int, minus: int, clock: int) -> None:
        self.nodes = (plus, out, minus, clock)
        self.state = _Sending()
        self._presses = 0
        self._key: str | None = None
        self._last = ""
        self._now = 0.0
        self._shown = self.state

    def press(self, key: str, down: bool) -> None:
        if down:
            self._key = self._last = key
            self._presses += 1
        elif self._key == key:
            self._key = None

    def _at(self, v: Volts) -> tuple[float, float]:
        ground = v[self.nodes[2]]
        return v[self.nodes[0]] - ground, v[self.nodes[3]] - ground

    def next_state(self, v: Volts) -> _Sending:
        was = self.state
        span, now = self._at(v)
        if span < (2.3 if was.alive else 2.5):
            return _Sending(presses=self._presses)
        if not was.times:
            if not was.alive:
                return replace(was, alive=True)
            if was.presses == self._presses:
                return was
            times = nec(CODES[self._last])
            return _Sending(True, self._presses, times, 0, 0.0, times[0])
        if now < was.until:
            return was
        at = was.at + 1
        if at < len(was.times):
            return replace(was, at=at, until=was.until + was.times[at])
        if at == len(was.times):
            return replace(was, at=at, until=was.began + _EVERY)
        if was.presses != self._presses:
            times = nec(CODES[self._last])
            return _Sending(True, self._presses, times, 0, was.until, was.until + times[0])
        if self._key is None:
            return _Sending(True, was.presses)
        return _Sending(True, was.presses, _AGAIN, 0, was.until, was.until + _AGAIN[0])

    def margins(self, v: Volts) -> Sequence[float]:
        span, now = self._at(v)
        until = self.state.until
        return span - (2.3 if self.state.alive else 2.5), 0.0 if until == math.inf else now - until

    def accepted(self, v: Volts) -> None:
        self._now = self._at(v)[1]
        self._shown = self.state

    def due(self) -> float:
        if self.state is not self._shown:
            return 0.0
        return max(self.state.until - self._now, 0.0)

    @property
    def sees(self) -> bool:
        """Whether the light is flashing at it."""
        return self.state.at < len(self.state.times) and self.state.at % 2 == 0

    def _links(self) -> list[tuple[int, int, float]]:
        state = self.state
        # What it draws it draws below its lowest too, or a weak supply would come back up.
        links = [(0, 1, 1 / 3e4), (0, 2, 0.35e-3 / 5)]
        if self.sees:
            links.append((1, 2, 1 / 100.0))
        if not state.times:
            links.append((3, 2, 0.1))
        return links

    def _charge(self) -> float:
        return self.FARADS if self.state.times else 0.0

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        s = self._s
        for i, j, g in self._links():
            a[s[i * 4 + i]] += g
            a[s[j * 4 + j]] += g
            a[s[i * 4 + j]] -= g
            a[s[j * 4 + i]] -= g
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


def remote_receiver(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a receiver with its remote, or None for anything else."""
    if not re.match(r"(TSOP\d|VS1838|HX1838|1838B|KY0?22(?!\d))", part.text):
        return None
    plus = node_of(part, "VS", "VCC", "VDD", "5V", "+")
    minus, out = node_of(part, "GND", "-"), node_of(part, "OUT", "S", "SIGNAL")
    if plus is None or minus is None or out is None:
        return Unmodelled("pins-unnamed")
    clock = part.inner()
    chip = Receiver(plus, out, minus, clock)

    def presser(key: str) -> Control:
        return Control(part.ref, "key", 0.0, lambda value: chip.press(key, value > 0.5), which=key)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, 6.0)

    return PartModel(
        "sensor", [chip, Capacitor(clock, minus, Receiver.FARADS)],
        lambda v: Reading(v[out] - v[minus], chip.currents(v)[0],
                          "" if chip.state.alive else "unpowered"),
        [presser(key) for row in REMOTE for key in row], notes=["remote"], alarms=alarms,
        wants_volts=5.0, power=(plus, minus), due=chip.due,
    )


__all__ = ["CODES", "REMOTE", "Receiver", "nec", "remote_receiver"]
