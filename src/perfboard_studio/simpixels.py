"""A strip of WS2812B LEDs, each a chip of its own that a program tells its colour.

Their one wire carries a bit in 1.25 microseconds, told by how long it is high, which the program
counts out in single instructions. Solving the circuit twice for every bit would take a second
for what the strip takes a millisecond, so the pulses go to the strip straight from the chip's
pin, whole, and that wire does not move on the scope: a note says so. What the strip lights is
drawn from its supply in the circuit all the same.

Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence

from .simbus import Lights
from .simparts import (
    Alarm,
    PartModel,
    PartView,
    Reading,
    Strip,
    Unmodelled,
    Volts,
    node_of,
    supply_alarms,
)
from .simsolver import Discrete

#: The most LEDs that are kept count of, for a strip whose value does not say how many it has.
MOST_LEDS = 300

#: How long a pulse is at least for a 1, and a silence for the end of a frame. Worldsemi: a 0 is
#: high for 0.4 us and a 1 for 0.8, each to within 0.15; older ones take 50 us for an end.
_ONE = 0.6e-6
_END = 50e-6

#: What one LED takes with nothing lit, and what each of its three colours takes at its brightest.
_IDLE_AMPS = 1e-3
_COLOUR_AMPS = 0.02


def leds_in(value: str | None) -> int | None:
    """How many LEDs a strip's value says it has: "WS2812B x8", "WS2812B 30 LED"."""
    text = re.sub(r"(WS28\d\d|SK68\d\d)[A-Z]?", " ", (value or "").upper())
    found = re.search(r"\bX\s*(\d{1,3})\b|\b(\d{1,3})\s*(?:X\b|LED|PIX|PX)", text)
    count = int(found[1] or found[2]) if found else 0
    return min(count, MOST_LEDS) if count else None


class Pixels:
    """What a strip has been sent, and what it makes of it."""

    def __init__(self, count: int | None) -> None:
        self._count = count
        self.forget()

    def forget(self) -> None:
        self._bytes = bytearray((self._count or 0) * 3)
        self._at = self._bits = self._value = 0
        self._rose = self._fell = -1.0

    def pulse(self, seconds: float, high: bool) -> None:
        """Its wire went up or down at this time."""
        if high:
            if seconds - self._fell > _END:
                self._at = self._bits = self._value = 0
            self._rose = seconds
            return
        self._fell = seconds
        if self._rose < 0:
            return
        self._value = self._value << 1 | (seconds - self._rose > _ONE)
        self._bits += 1
        if self._bits < 8:
            return
        if self._at < 3 * (self._count or MOST_LEDS):
            if self._at == len(self._bytes):
                self._bytes.append(0)
            self._bytes[self._at] = self._value
        self._at += 1
        self._bits = self._value = 0

    @property
    def colours(self) -> tuple[tuple[int, int, int], ...]:
        """Each LED's red, green and blue: green is what comes first on the wire."""
        data = self._bytes
        return tuple(
            (data[k + 1], data[k], data[k + 2]) for k in range(0, len(data) - 2, 3)
        )

    @property
    def amps(self) -> float:
        leds = self._count or len(self._bytes) // 3
        return _IDLE_AMPS * leds + _COLOUR_AMPS * sum(self._bytes) / 255


class _Load(Discrete):
    """What a strip draws. It wakes at 3.5 V and forgets everything without it."""

    state: tuple[bool, float]

    def __init__(self, plus: int, minus: int, pixels: Pixels) -> None:
        self.nodes = (plus, minus)
        self._pixels = pixels
        self.state = (False, 0.0)

    def _least(self) -> float:
        return 3.3 if self.state[0] else 3.5

    def next_state(self, v: Volts) -> tuple[bool, float]:
        if v[self.nodes[0]] - v[self.nodes[1]] < self._least():
            return False, 0.0
        return True, round(self._pixels.amps, 4)

    def margins(self, v: Volts) -> Sequence[float]:
        return (v[self.nodes[0]] - v[self.nodes[1]] - self._least(),)

    def accepted(self, v: Volts) -> None:
        if not self.state[0]:
            self._pixels.forget()

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        g = self.state[1] / 5.0
        a[self._s[0]] += g
        a[self._s[3]] += g
        a[self._s[1]] -= g
        a[self._s[2]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        amps = self.state[1] / 5.0 * (v[self.nodes[0]] - v[self.nodes[1]])
        return (amps, -amps)


def pixel_strip(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a strip of WS2812B, or None for anything else."""
    if not re.match(r"(WS281[123]|SK6812|NEOPIXEL)", part.text):
        return None
    plus = node_of(part, "+5V", "5V", "VCC", "VDD", "+")
    minus, data = node_of(part, "GND", "VSS", "-"), node_of(part, "DIN", "DI", "IN", "DATA")
    if plus is None or minus is None or data is None:
        return Unmodelled("pins-unnamed")
    pixels = Pixels(leds_in(part.value))
    load = _Load(plus, minus, pixels)

    def read(v: Volts) -> Reading:
        state = "" if load.state[0] else "unpowered"
        return Reading(v[plus] - v[minus], load.currents(v)[0], state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, 5.3)

    return PartModel(
        "led", [load], read, notes=["pixels"], alarms=alarms, wants_volts=5.0,
        power=(plus, minus),
        screen=lambda _v: Lights(pixels.colours if load.state[0] else ()),
        strip=Strip(data, pixels.pulse, lambda: load.state[0]),
    )


__all__ = ["MOST_LEDS", "Pixels", "leds_in", "pixel_strip"]
