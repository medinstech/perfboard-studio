"""A finger on a MAX30105 or a MAX30102: how much of its red, infrared and green light comes back,
less of it at each beat of the heart.

It answers with the registers of Maxim's MAX30102 datasheet (19-7740), filled as fast as they say.
What it is not from there is the light itself: how much comes back from a finger is usual, not
measured, and set so that an infrared count over 50 000 is one, as SparkFun's own example has it.

Hangs off ``simbus``, ``simi2c`` and ``simparts``.
"""

from __future__ import annotations

import math
import re

from .simbus import Timely
from .simi2c import Around, Registers, made_on_bus
from .simparts import Control, PartModel, PartView, Unmodelled, bus_pins

#: How slow and how fast a heart a ``pulse`` control goes to, and where it starts, in beats a minute.
_SLOWEST, _FASTEST, _AT_REST = 40.0, 180.0, 72.0
#: Nanoamperes of light that come back for each milliampere of its LEDs, red, infrared and green:
#: off a finger, and off the air.
_FINGER, _AIR = (200.0, 252.0, 30.0), (2.4, 3.0, 1.0)
#: The share of it that comes and goes with the heart. Between red and infrared it stands for
#: blood with 98 % of the oxygen it could hold, by Maxim's formula.
_BEAT = (0.00275, 0.005, 0.02)


def beats_a_minute(value: float) -> float:
    """What a ``pulse`` control at ``value``, 0 to 1, stands for."""
    return _SLOWEST + (_FASTEST - _SLOWEST) * value


def _blood(phase: float) -> float:
    """How full of blood a finger is, 0 to about 1, ``phase`` of the way through a beat: it fills
    fast, and empties slowly with a second, small swell."""
    return math.exp(-(((phase - 0.2) / 0.1) ** 2)) + 0.3 * math.exp(-(((phase - 0.45) / 0.15) ** 2))


class Max3010x(Registers, Timely):
    """A MAX30105, or a MAX30102, which has no green LED."""

    #: Samples a second and picoamperes a count, by what is in 0x0A.
    RATES = (50, 100, 200, 400, 800, 1000, 1600, 3200)
    COUNTS = (7.81, 15.63, 31.25, 62.5)
    #: How long it takes over its own temperature.
    _WARM = 0.029

    def __init__(self, around: Around, green: bool = True) -> None:
        self.finger = False
        self.beats = _AT_REST
        self._green = green
        self._now = self._phase = 0.0
        super().__init__(0x57, around)

    def start(self) -> dict[int, int]:
        self._kept: list[tuple[int, ...]] = [()] * 32
        #: How many of them nobody has read.
        self._new = 0
        self._begun = self._now
        self._byte = 0
        self._warm: float | None = None
        return {0x00: 0x01, 0xFE: 0x03, 0xFF: 0x15}

    # -- what it sees ---------------------------------------------------------

    def _lights(self) -> tuple[int, ...]:
        """Which LEDs a sample is of: 0 red, 1 infrared and 2 green."""
        how = self.held.get(0x09, 0)
        if how & 0x80:
            return ()
        if how & 7 != 7:
            return {2: (0,), 3: (0, 1)}.get(how & 7, ())
        slots = (self.held.get(0x11, 0), self.held.get(0x12, 0))
        picked = [slot >> turn & 7 for slot in slots for turn in (0, 4)]
        return tuple((one - 1) % 4 for one in picked if one & 3)

    def _sample(self, lights: tuple[int, ...]) -> tuple[int, ...]:
        how = self.held.get(0x0A, 0)
        fine = 3 - (how & 3)
        found = []
        for light in lights:
            milliamps = 0.2 * self.held.get(0x0C + light, 0) * (self._green or light != 2)
            each = (_FINGER if self.finger else _AIR)[light]
            beat = _BEAT[light] * _blood(self._phase) if self.finger else 0.0
            counts = round(1000 * milliamps * each * (1 - beat) / self.COUNTS[how >> 5 & 3])
            found.append(min(counts, 0x3FFFF) >> fine << fine)
        return tuple(found)

    def at(self, seconds: float) -> None:
        self._now = seconds
        if self._warm is not None and seconds >= self._warm:
            sixteenths = round(16 * self.around.warm)
            self.held |= {0x01: 2, 0x1F: sixteenths >> 4 & 0xFF, 0x20: sixteenths & 15, 0x21: 0}
            self._warm = None
        lights = self._lights()
        if not lights:
            self._begun = seconds
            return
        # Every so many looks are made one sample, by the top of 0x08.
        gathers = 1 << min(self.held.get(0x08, 0) >> 5, 5)
        each = gathers / self.RATES[self.held.get(0x0A, 0) >> 2 & 7]
        due = int((seconds - self._begun) / each + 1e-9)
        if due <= 0:
            return
        self._begun += due * each
        turns = each * self.beats / 60
        rolls = bool(self.held.get(0x08, 0) & 0x10)
        room = 32 - self._new
        takes = min(due, 32 if rolls else room)
        at = self.held.get(0x04, 0)
        if rolls:  # What would be written over at once is only counted.
            at += due - takes
            self._phase = (self._phase + (due - takes) * turns) % 1
        for _ in range(takes):
            self._phase = (self._phase + turns) % 1
            self._kept[at & 31] = self._sample(lights)
            at += 1
        if not rolls:
            self._phase = (self._phase + (due - takes) * turns) % 1
        self.held[0x04] = at & 31
        self.held[0x05] = min(self.held.get(0x05, 0) + max(due - room, 0), 31)
        self._new = min(self._new + due, 32)
        full = self._new >= 32 - (self.held.get(0x08, 0) & 15)
        if takes:
            self.held[0x00] = self.held.get(0x00, 0) | 0x40 | 0x80 * full

    # -- what it is asked -----------------------------------------------------

    def write(self, value: int) -> None:
        if not self._placed:
            self._byte = 0
        super().write(value)

    def follow(self, at: int) -> int:
        return at if at in (0x07, 0xFF) else at + 1

    def store(self, at: int, value: int) -> None:
        if at in (0x04, 0x06):
            self.held[at] = value & 31
            self._new = self.held.get(0x04, 0) - self.held.get(0x06, 0) & 31
        elif at == 0x09 and value & 0x40:
            self.held = self.start()
            del self.held[0x00]
        elif at == 0x21:
            if value & 1:
                self._warm = self._now + self._WARM
                self.held[at] = 1
        elif at in (0x02, 0x03, 0x05, 0x08, 0x09, 0x0A, 0x0C, 0x0D, 0x0E, 0x10, 0x11, 0x12, 0x30):
            if at in (0x08, 0x09, 0x0A) and value != self.held.get(at, 0):
                self._begun = self._now
            self.held[at] = value

    def fetch(self, at: int) -> int:
        if at == 0x07:
            return self._next()
        found = self.held.get(at, 0)
        if at in (0x00, 0x01):
            self.held[at] = 0
        elif at == 0x20:
            self.held[0x01] = 0
        return found

    def _next(self) -> int:
        """The next byte of the oldest sample, three for each light. The first one takes it."""
        self.held[0x00] = self.held.get(0x00, 0) & ~0x40
        at = self.held.get(0x06, 0)
        if self._byte == 0:
            if not self._new:
                return 0
            self.held[0x06] = at + 1 & 31
            self.held[0x05] = 0
            self._new -= 1
        else:
            at = at - 1 & 31
        sample = self._kept[at]
        which, byte = divmod(self._byte, 3)
        self._byte = (self._byte + 1) % (3 * len(sample) or 1)
        return sample[which].to_bytes(3)[byte] if which < len(sample) else 0


def pulse_sensor(part: PartView) -> PartModel | Unmodelled | None:
    """The model of one, or None for anything else."""
    named = re.search(r"MAX3010([25])", part.text)
    if named is None:
        return None
    pins = bus_pins(part)
    if pins is None:
        return Unmodelled("pins-unnamed")
    device = Max3010x(Around(), named[1] == "5")

    def laid(value: float) -> None:
        device.finger = value > 0.5

    def beats(value: float) -> None:
        device.beats = beats_a_minute(value)

    rest = (_AT_REST - _SLOWEST) / (_FASTEST - _SLOWEST)
    return made_on_bus(
        part, device,
        [Control(part.ref, "finger", 0.0, laid), Control(part.ref, "pulse", rest, beats, which="BPM")],
        pins=pins, ohms=4.7e3, idle=3e-3, notes=["pulse-sensor"])


__all__ = ["Max3010x", "beats_a_minute", "pulse_sensor"]
