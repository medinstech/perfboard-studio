"""More of what a program can feel: an ADXL345's or an LSM6DS3's tilt, a TCS34725's colour, an
APDS9960's colour and nearness, an AS5600's angle, the direction an HMC5883L or a QMC5883P points
in, a VL53L0X's or a VL53L1X's distance, a MAX31855's or a MAX6675's heat and a finger on an
MPR121.

Each answers with the registers its maker's own Arduino library reads and writes, so that the
library makes of them what somebody has set. All but the two thermocouple chips are on I2C and hear
whole bytes, as in ``simbus``; those give thirty-two bits, or sixteen, to the edges of a clock.

Hangs off ``simi2c``, ``simbus``, ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace

from .simbus import OnPins, Timely
from .simi2c import Around, Registers, made_on_bus, tilt_controls, warmth
from .simparts import (
    Alarm,
    Control,
    PartModel,
    PartView,
    Reading,
    Unmodelled,
    Volts,
    bus_pins,
    distance_cm,
    light_lux,
    node_of,
    supply_alarms,
)
from .simsolver import Behaviour, Capacitor, Discrete, Element, Resistor

#: What a ``colour`` control goes through: each one's name, and how much red, green and blue
#: light comes off it.
COLOURS: tuple[tuple[str, tuple[float, float, float]], ...] = (
    ("white", (1.0, 1.0, 1.0)), ("red", (1.0, 0.12, 0.1)), ("orange", (1.0, 0.4, 0.1)),
    ("yellow", (1.0, 0.85, 0.15)), ("green", (0.15, 1.0, 0.2)), ("cyan", (0.12, 0.8, 0.9)),
    ("blue", (0.08, 0.2, 1.0)), ("purple", (0.55, 0.15, 0.9)), ("black", (0.03, 0.03, 0.03)),
)
#: What a ``heat`` control goes up to, in degrees: a kiln.
HOTTEST = 1000.0
#: The earth's magnetism along the ground and down into it, in gauss, about where Europe is.
_ALONG_GAUSS, _DOWN_GAUSS = 0.25, 0.4


def seen_colour(value: float) -> str:
    """The colour in front of a sensor, for a ``colour`` control at ``value``."""
    return COLOURS[round(value * (len(COLOURS) - 1))][0]


def turned_degrees(value: float) -> float:
    """What an ``angle`` control stands for, 0 to 360."""
    return 360.0 * value


def heat_degrees(value: float) -> float:
    return HOTTEST * value


@dataclass
class _Felt(Around):
    #: Degrees clockwise: of a magnet over the sensor, or of the way the sensor points from north.
    angle: float = 0.0
    colour: tuple[float, float, float] = (1.0, 1.0, 1.0)
    millimetres: float = 300.0


class Adxl345(Registers):
    """An ADXL345 that stands still. It wakes on standby, with every reading nought."""

    around: _Felt

    def start(self) -> dict[int, int]:
        return {0x00: 0xE5, 0x2C: 0x0A}

    def store(self, at: int, value: int) -> None:
        if at >= 0x1D and not 0x32 <= at <= 0x37 and at != 0x30:
            self.held[at] = value

    def fetch(self, at: int) -> int:
        going = bool(self.held.get(0x2D, 0) & 8)
        if at == 0x30:
            return 0x83 if going else 0x02
        if not 0x32 <= at <= 0x37:
            return super().fetch(at)
        if not going:
            return 0
        how = self.held.get(0x31, 0)
        across, along = math.radians(self.around.across), math.radians(self.around.along)
        felt = (math.sin(across), math.sin(along) * math.cos(across),
                math.cos(across) * math.cos(along))[(at - 0x32) // 2]
        # Always 256 to one g in full resolution; or else ten bits, however far they reach.
        raw = round(felt * (256 if how & 8 else 256 >> (how & 3)))
        return raw.to_bytes(2, "little", signed=True)[at & 1]


class Lsm6ds3(Registers):
    """An LSM6DS3 or an LSM6DS3TR-C that stands still: which way is down, no turning, and how
    warm it is. Each half of it wakes switched off, with its readings nought."""

    _TR_C = False

    def __init__(self, address: int, around: Around, tr_c: bool = False) -> None:
        self._TR_C = tr_c
        super().__init__(address, around)

    def start(self) -> dict[int, int]:
        return {0x0F: 0x6A if self._TR_C else 0x69, 0x12: 0x04}

    def follow(self, at: int) -> int:
        return at + 1 & 0xFF if self.held.get(0x12, 0) & 4 else at

    def store(self, at: int, value: int) -> None:
        if at == 0x12 and value & 1:
            self.held = dict(self.start())
        elif at != 0x0F and not 0x1B <= at <= 0x2D:
            self.held[at] = value

    def fetch(self, at: int) -> int:
        feels, turns = self.held.get(0x10, 0) >> 4, self.held.get(0x11, 0) >> 4
        if at == 0x1E:
            return (1 if feels else 0) | (2 if turns else 0) | (4 if feels or turns else 0)
        if at in (0x20, 0x21) and (feels or turns):
            # Sixteen steps a degree on the first of them, and 256 on the one after it.
            step = 256 if self._TR_C else 16
            raw = min(max(round((self.around.warm - 25.0) * step), -32768), 32767)
        elif 0x28 <= at <= 0x2D and feels:
            across, along = math.radians(self.around.across), math.radians(self.around.along)
            felt = (math.sin(across), math.sin(along) * math.cos(across),
                    math.cos(across) * math.cos(along))[(at - 0x28) // 2]
            milli = (0.061, 0.488, 0.122, 0.244)[self.held[0x10] >> 2 & 3]
            raw = round(felt * 1000 / milli)
        elif 0x1B <= at <= 0x2D:
            raw = 0
        else:
            return super().fetch(at)
        return raw.to_bytes(2, "little", signed=True)[at & 1]


class Tcs34725(Registers):
    """A TCS34725: every message to it begins with a byte that says it is a command, where to,
    and whether to go on from there. What it counts grows with the light, the time it takes and
    its gain, by the sum its maker works lux out with."""

    around: _Felt

    def start(self) -> dict[int, int]:
        self._goes_on = False
        return {0x01: 0xFF, 0x03: 0xFF, 0x12: 0x44}

    def write(self, value: int) -> None:
        if not self._placed:
            self._goes_on = value >> 5 & 3 == 1
            value &= 0x1F
        super().write(value)

    def follow(self, at: int) -> int:
        # A number of two bytes comes whole, whichever way it was asked for.
        return at + 1 & 0x1F if self._goes_on else at ^ 1

    def store(self, at: int, value: int) -> None:
        if at < 0x10:
            self.held[at] = value

    def fetch(self, at: int) -> int:
        going = self.held.get(0x00, 0) & 3 == 3
        if at == 0x13:
            return int(going)
        if not 0x14 <= at <= 0x1B:
            return super().fetch(at)
        if not going:
            return 0
        rounds = 256 - self.held.get(0x01, 0xFF)
        gain = (1, 4, 16, 60)[self.held.get(0x0F, 0) & 3]
        each = self.around.light * rounds * 2.4 * gain / (310 * 0.692)
        red, green, blue = (each * part for part in self.around.colour)
        raw = (red + green + blue, red, green, blue)[(at - 0x14) // 2]
        return min(round(raw), 1024 * rounds, 0xFFFF).to_bytes(2, "little")[at & 1]


class Apds9960(Registers):
    """An APDS9960: a colour sensor, and an infrared lamp whose light it sees come back. What it
    counts follows its datasheet: 23.6 for each uW/cm2 at a gain of 16 and the 100 ms its other
    figures are given for, a uW/cm2 taken as 3 lux of white light; and 120 of 255 from a hand's
    width of grey card 10 cm away, with eight pulses of 8 us at 100 mA and a gain of 4. Nothing
    ever moves over it, so it has no gesture to tell."""

    around: _Felt

    def start(self) -> dict[int, int]:
        return {0x81: 0xFF, 0x83: 0xFF, 0x8D: 0x60, 0x8E: 0x40, 0x90: 0x01, 0x92: 0xAB, 0xA6: 0x40}

    def store(self, at: int, value: int) -> None:
        if at < 0x92 or 0x9D <= at <= 0xAB:
            self.held[at] = value

    def _near(self) -> int:
        pulses, how, boost = (self.held.get(at, 0) for at in (0x8E, 0x8F, 0x90))
        lit = ((pulses & 0x3F) + 1) / 8 * (4 << (pulses >> 6)) / 8
        lamp = 0.5 ** (how >> 6) * (1.0, 1.5, 2.0, 3.0)[boost >> 4 & 3]
        gain = (1 << (how >> 2 & 3)) / 4
        return min(round(120 * lit * lamp * gain * (100 / self.around.millimetres) ** 2), 255)

    def fetch(self, at: int) -> int:
        on = self.held.get(0x80, 0)
        sees, nears = on & 3 == 3, on & 5 == 5
        if at == 0x93:
            return int(sees) | (2 if nears else 0)
        if at == 0x9C:
            return self._near() if nears else 0
        if not 0x94 <= at <= 0x9B:
            return super().fetch(at)
        if not sees:
            return 0
        rounds = 256 - self.held.get(0x81, 0xFF)
        gain = (1, 4, 16, 64)[self.held.get(0x8F, 0) & 3]
        clear = 23.6 * self.around.light / 3 * gain / 16 * rounds / 37
        red, green, blue = (clear * part / 3 for part in self.around.colour)
        raw = (red + green + blue, red, green, blue)[(at - 0x94) // 2]
        return min(round(raw), 1025 * rounds, 0xFFFF).to_bytes(2, "little")[at & 1]


#: An MPR121's twelve electrodes, as its board's window shows them to be touched.
TOUCHES = (("0", "1", "2", "3"), ("4", "5", "6", "7"), ("8", "9", "10", "11"))


class Mpr121(Registers, OnPins):
    """An MPR121: twelve electrodes, each a number that falls when it is touched. Where the
    numbers lie is usual rather than measured: 250 with nobody near and 150 under a finger."""

    _FREE, _TOUCHED = 250, 150

    def __init__(self, address: int) -> None:
        self.fingers: set[int] = set()
        #: Its IRQ, which it only ever pulls down, and whether it does.
        self.line: Resistor | None = None
        self._told = 0
        self._calls = self._pulls = False
        super().__init__(address, Around())

    def start(self) -> dict[int, int]:
        return {0x5C: 0x10, 0x5D: 0x24}

    def forget(self) -> None:
        super().forget()
        self._told, self._calls = 0, False
        self.pull()

    def _on(self) -> int:
        """How many of its electrodes are looked at: none before it is told to run."""
        return min(self.held.get(0x5E, 0) & 15, 12)

    def _seen(self) -> int:
        fell = self._FREE - self._TOUCHED
        return sum(1 << k for k in self.fingers
                   if k < self._on() and fell > self.held.get(0x41 + 2 * k, 0))

    def look(self) -> None:
        """Say on its IRQ that something is touched or let go of, until it is asked what."""
        if (seen := self._seen()) != self._told:
            self._told, self._calls = seen, True

    def pull(self) -> None:
        self._pulls = self._calls
        if self.line is not None:
            self.line.set_ohms(100.0 if self._pulls else 1e10)

    def act(self) -> Callable[[], None] | None:
        return self.pull if self._calls is not self._pulls else None

    def store(self, at: int, value: int) -> None:
        if at == 0x80:
            if value == 0x63:
                self.forget()
        elif at == 0x5E or 0x73 <= at <= 0x7A or (at >= 0x1E and not self.held.get(0x5E, 0) & 0x3F):
            # While it runs, the rest of its registers cannot be written.
            self.held[at] = value
            self.look()

    def fetch(self, at: int) -> int:
        if at in (0x00, 0x01):
            self._calls = False
            return self._seen() >> 8 * at & 255
        which = (at - 0x04) // 2 if 0x04 <= at <= 0x1B else at - 0x1E
        if 0x04 <= at <= 0x1D or 0x1E <= at <= 0x2A:
            if which >= self._on():
                return 0
            if at >= 0x1E:
                return self._FREE >> 2
            now = self._TOUCHED if which in self.fingers else self._FREE
            return now >> 8 * (at & 1) & 255
        return super().fetch(at)


class As5600(Registers):
    """An AS5600 with a magnet over it: twelve bits of a turn, and the same again between the
    two ends a program may have given it."""

    around: _Felt

    def raw(self) -> int:
        return round(self.around.angle / 360 * 4096) & 0xFFF

    def angle(self) -> int:
        begin, end, wide = (
            (self.held.get(at, 0) << 8 | self.held.get(at + 1, 0)) & 0xFFF for at in (1, 3, 5))
        span = wide or (end - begin & 0xFFF if end else 0) or 4096
        turned = self.raw() - begin & 0xFFF
        if turned > span:
            # Past its end it stays there, until the start is nearer.
            return 0xFFF if turned - span < (4096 - span) / 2 else 0
        return min(round(turned * 4096 / span), 0xFFF) if span < 4096 else turned

    def store(self, at: int, value: int) -> None:
        if 1 <= at <= 8:
            self.held[at] = value

    def follow(self, at: int) -> int:
        # From the lower byte of what it measures it goes back to the higher.
        return at - 1 if at in (0x0D, 0x0F, 0x1C) else at + 1 & 0xFF

    def fetch(self, at: int) -> int:
        if at in (0x0C, 0x0D):
            return self.raw().to_bytes(2)[at - 0x0C]
        if at in (0x0E, 0x0F):
            return self.angle().to_bytes(2)[at - 0x0E]
        # A magnet is there, neither too strong nor too weak.
        return {0x0B: 0x20, 0x1A: 0x40, 0x1B: 0x07}.get(at, super().fetch(at))


class _Compass(Registers):
    around: _Felt

    def _gauss(self) -> tuple[float, float, float]:
        """Lying flat, its x along ``angle`` from north and its z up."""
        way = math.radians(self.around.angle)
        return _ALONG_GAUSS * math.cos(way), _ALONG_GAUSS * math.sin(way), -_DOWN_GAUSS


class Hmc5883(_Compass):
    """An HMC5883L. It measures once, or on and on where it is told to, and gives x, z and y."""

    _TO_ONE = (1370, 1090, 820, 660, 440, 390, 330, 230)

    def start(self) -> dict[int, int]:
        self._once = bytes(6)
        return {0x00: 0x10, 0x01: 0x20, 0x02: 0x01, 0x09: 0x01, 0x0A: 0x48, 0x0B: 0x34, 0x0C: 0x33}

    def _measured(self) -> bytes:
        x, y, z = self._gauss()
        to_one = self._TO_ONE[self.held[0x01] >> 5]
        return b"".join(round(g * to_one).to_bytes(2, signed=True) for g in (x, z, y))

    def store(self, at: int, value: int) -> None:
        if at < 3:
            self.held[at] = value
            if at == 2 and value & 3 == 1:
                self._once = self._measured()

    def follow(self, at: int) -> int:
        return 3 if at == 8 else 0 if at >= 0x0C else at + 1

    def fetch(self, at: int) -> int:
        if not 3 <= at <= 8:
            return super().fetch(at)
        return (self._once if self.held[2] & 3 else self._measured())[at - 3]


class Qmc5883p(_Compass):
    """A QMC5883P. It wakes stopped, and gives x, y and z, the lower byte first."""

    def start(self) -> dict[int, int]:
        return {0x00: 0x80}

    def store(self, at: int, value: int) -> None:
        if at >= 0x0A:
            self.held[at] = value

    def fetch(self, at: int) -> int:
        going = bool(self.held.get(0x0A, 0) & 3)
        if at == 9:
            return int(going)
        if not 1 <= at <= 6:
            return super().fetch(at)
        if not going:
            return 0
        to_one = (1000, 2500, 3750, 15000)[self.held.get(0x0B, 0) >> 2 & 3]
        raw = round(self._gauss()[(at - 1) // 2] * to_one)
        return raw.to_bytes(2, "little", signed=True)[(at - 1) & 1]


class Vl53l0x(Registers, Timely):
    """A VL53L0X. Its maker says what its registers are only by the program it gives out, so this
    holds what it is told, page by page, and answers what that program waits for: the number of
    its reference pixels, that it has measured, and how far away what it saw is."""

    around: _Felt
    #: How long one look takes as it is set to begin with, and the furthest it sees so.
    SECONDS, FARTHEST = 0.033, 1200.0
    #: What was written into it where it was made, four bytes each: five reference pixels, of the
    #: kind that is behind a hole, and which of them all are good.
    _BURNT_IN: Mapping[int, int] = {0x6B: 0x8500, 0x24: 0xFFFFFFFF, 0x25: 0xFFFF0000}

    def __init__(self, around: _Felt) -> None:
        self._now = 0.0
        super().__init__(0x29, around)

    def start(self) -> dict[int, int]:
        self.address = 0x29
        self._page = 0
        self._ready: float | None = None
        self._each: float | None = None
        self._seen = 8190
        held = {0xC0: 0xEE, 0xC1: 0xAA, 0xC2: 0x10, 0x01: 0xFF, 0x50: 0x06, 0x70: 0x04, 0x84: 0x10}
        held |= {0xB0 + k: 0xFF for k in range(6)}
        return held

    def at(self, seconds: float) -> None:
        self._now = seconds

    def _look(self) -> None:
        """Take what it has seen once the time for it has gone by."""
        if self._ready is not None and self._now >= self._ready and not self.held.get(0x13):
            far = self.around.millimetres
            self._seen = round(far) if far <= self.FARTHEST else 8190
            self.held[0x13] = 4
            self._ready = None if self._each is None else self._now + self._each

    def store(self, at: int, value: int) -> None:
        if at == 0xFF:
            self._page = value
            return
        if self._page:
            self.held[self._page << 8 | at] = value
            return
        if at == 0x00:
            self._each = None
            if value & 1:
                quick = self.held.get(0x01, 0xFF) in (0x01, 0x02)
                self._ready = self._now + (0.005 if quick else self.SECONDS)
            elif value & 6:
                between = int.from_bytes(bytes(self.held.get(k, 0) for k in range(4, 8)))
                self._each = max(self.SECONDS, between / 1000 if value & 4 else 0.0)
                self._ready = self._now + self.SECONDS
            else:
                self._ready = None
            self.held[0x13] = 0
            return
        if at == 0x0B:
            self._look()
            self.held[0x13] = 0
            return
        if at == 0x8A:
            self.address = value & 0x7F
        if at < 0xC0 and at not in (0x13, 0x14):
            self.held[at] = value

    def fetch(self, at: int) -> int:
        if at == 0xFF:
            return self._page
        if self._page:
            if self._page == 7 and at == 0x83:
                # What it was made with is ready as soon as it is asked for.
                return 1
            if self._page == 7 and 0x90 <= at <= 0x93:
                return self._BURNT_IN.get(self.held.get(0x794, 0), 0).to_bytes(4)[at - 0x90]
            if self._page == 1 and at in (0xB6, 0xB7):
                # Its own light on the reference pixels, more with each one that is let see it.
                pixels = sum(self.held.get(0xB0 + k, 0).bit_count() for k in range(6))
                return min(768 * pixels, 0xFFFF).to_bytes(2)[at - 0xB6]
            return self.held.get(self._page << 8 | at, 0)
        self._look()
        far = self._seen
        if at in (0x1E, 0x1F):
            return far.to_bytes(2)[at - 0x1E]
        if at == 0x14:
            # Eleven is a good look, and nine one it can make nothing of.
            return (11 if far < 8190 else 9) << 3
        if at == 0x16:
            # It sees with more pixels the further away, so that about as much light comes back.
            return 1 + round(9 * min(far, self.FARTHEST) / self.FARTHEST)
        if at in (0x1A, 0x1B):
            # In 1/128 of a million counts a second.
            return (2624 if far < 8190 else 0).to_bytes(2)[at - 0x1A]
        return self.held.get(at, 0)


class Vl53l1x(Registers, Timely):
    """A VL53L1X, whose registers go by two bytes. It holds the settings it is given, and answers
    what ST's driver and Pololu's library ask: which chip it is, whether it has looked, and what it
    saw. How long a look takes is worked out of the settings, as they work them out."""

    around: _Felt
    #: How far it sees in the dark in each of its modes, in millimetres, by its first light's
    #: period: short, medium and long.
    FARTHEST: Mapping[int, float] = {0x07: 1360.0, 0x0B: 2900.0, 0x0F: 3600.0}
    #: The clocks it says it has: the quick one, and the slow one's turns in a millisecond.
    _QUICK, _SLOW = 0xBCCC, 600
    #: What a look takes besides looking.
    _GUARD = 0.004528

    def __init__(self, around: _Felt) -> None:
        self._now = 0.0
        super().__init__(0x29, around)

    def start(self) -> dict[int, int]:
        self.address = 0x29
        self._high: int | None = None
        self._ready: float | None = None
        self._each: float | None = None
        self._looks = 0
        self._told = False
        held = {0x10F: 0xEA, 0x110: 0xCC, 0x111: 0x10, 0xE5: 0x03, 0x30: 0x11, 0x31: 0x02,
                0x5E: 0x01, 0x5F: 0xCC, 0x60: 0x0F, 0x61: 0x01, 0x62: 0xF1, 0x63: 0x0D}
        for at, clock in ((0x06, self._QUICK), (0xDE, self._SLOW)):
            held[at], held[at + 1] = clock.to_bytes(2)
        return held

    def begin(self) -> None:
        super().begin()
        self._high = None

    def write(self, value: int) -> None:
        if self._placed:
            super().write(value)
        elif self._high is None:
            self._high = value
        else:
            self._at, self._placed = self._high << 8 | value, True

    def follow(self, at: int) -> int:
        return at + 1 & 0xFFFF

    def at(self, seconds: float) -> None:
        self._now = seconds
        if self._ready is None or seconds < self._ready or self._told:
            return
        far = self.around.millimetres
        seen = far <= self.FARTHEST.get(self.held.get(0x60, 0), 3600.0)
        self._looks = self._looks % 255 + 1
        # Nine is a good look and four one that nothing came back from. Then how many looks, how
        # many of its pixels saw, how much light, how bright it is around, and how far away.
        light = round(0x0A00 * min(1.0, (1000 / max(far, 1.0)) ** 2)) if seen else 0
        results = bytes((9 if seen else 4, 0, self._looks)) + b"".join(
            word.to_bytes(2) for word in (0xC800, light, 0x10, 8 if seen else 0, 0,
                                          round(far) if seen else 0, light))
        self.held |= {0x89 + k: byte for k, byte in enumerate(results)}
        self._told = True
        self._ready = None if self._each is None else max(self._ready + self._each, seconds)

    def _look(self) -> float:
        """How long a look takes, in seconds: its two halves are so many turns of a light each."""
        def word(at: int) -> int:
            return self.held.get(at, 0) << 8 | self.held.get(at + 1, 0)

        whole = self._GUARD
        for period, turns in ((0x60, 0x5E), (0x63, 0x61)):
            turn = 2304 * 2 * (self.held.get(period, 0) + 1) * 64e-6 / self._QUICK
            whole += turn * (((word(turns) & 0xFF) << min(word(turns) >> 8, 16)) + 1)
        return whole

    def store(self, at: int, value: int) -> None:
        if at == 0x00:
            if not value & 1:  # Held in reset. What comes next is a chip that knows nothing.
                self.held = self.start()
        elif at == 0x01:
            self.address = value & 0x7F
        elif at == 0x86:
            self._told = self._told and not value & 1
        elif at == 0x87:
            self._each = self._ready = None
            if value & 0x70:
                look = self._look()
                self._ready = self._now + look
                self._told = False
                if not value & 0x10:
                    between = int.from_bytes(bytes(self.held.get(k, 0) for k in range(0x6C, 0x70)))
                    self._each = max(look, between / self._SLOW / 1000 if value & 0x40 else 0.0)
        elif at != 0x31 and not 0x88 <= at < 0x120:
            self.held[at] = value

    def fetch(self, at: int) -> int:
        if at == 0x31:
            # Its GPIO pin, low when it has looked unless it is told to be high then.
            return 0x02 | (self._told is not bool(self.held.get(0x30, 0) & 0x10))
        return self.held.get(at, 0)


# ---------------------------------------------------------------------------
# The MAX31855 and the MAX6675
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Told:
    alive: bool = False
    #: CS and CLK, high or low.
    levels: tuple[bool, bool] = (True, False)
    #: The thirty-two bits, what of them is still to come, and what DO is held at, in volts.
    bits: int = 0
    left: int = 0
    out: float | None = None
    #: Whether the clock has gone up since CS fell: libraries that leave it high between two
    #: questions let it fall first, and read the first bit after that.
    rose: bool = False
    #: Of a MAX6675: whether it has measured since CS last went high.
    measured: bool = False


class Max31855(Discrete):
    """Thirty-two bits, the highest as CS falls and the next at each fall of the clock: fourteen
    of the hot end in quarters of a degree, and twelve of the chip itself in sixteenths."""

    state: _Told

    def __init__(self, nodes: Sequence[int], says: Callable[[], int]) -> None:
        """``nodes`` are the supply, ground, CS, CLK and DO."""
        self.nodes = tuple(nodes)
        self._says = says
        self.state = _Told()

    def _levels(self, v: Volts) -> list[float]:
        return [v[node] - v[self.nodes[1]] - (1.2 if high else 1.8)
                for node, high in zip(self.nodes[2:4], self.state.levels, strict=True)]

    def _span(self, v: Volts) -> float:
        return v[self.nodes[0]] - v[self.nodes[1]] - (2.8 if self.state.alive else 3.0)

    def next_state(self, v: Volts) -> _Told:
        was = self.state
        if self._span(v) <= 0:
            return _Told()
        select, clock = (over > 0 for over in self._levels(v))
        if not was.alive:
            return _Told(True, (select, clock))
        if (select, clock) == was.levels:
            return was
        now = replace(was, levels=(select, clock))
        high = min(v[self.nodes[0]] - v[self.nodes[1]], 3.3)
        if select:
            return replace(now, left=0, out=None)
        if was.levels[0]:
            bits = self._says()
            return replace(now, bits=bits, left=31, out=high if bits >> 31 else 0.0, rose=False)
        if clock:
            return replace(now, rose=True)
        if was.levels[1] and was.rose:
            left = max(was.left - 1, -1)
            return replace(now, left=left,
                           out=high if left >= 0 and was.bits >> left & 1 else 0.0)
        return now

    def margins(self, v: Volts) -> Sequence[float]:
        return (self._span(v), *self._levels(v))

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        if (out := self.state.out) is None:
            return
        s, count, g = self._s, len(self.nodes), 1 / 150.0
        a[s[4 * count + 4]] += g
        a[s[1 * count + 1]] += g
        a[s[4 * count + 1]] -= g
        a[s[1 * count + 4]] -= g
        b[self.nodes[4]] += g * out
        b[self.nodes[1]] -= g * out

    def currents(self, v: Volts) -> tuple[float, ...]:
        if (out := self.state.out) is None:
            return (0.0,) * 5
        amps = (v[self.nodes[4]] - v[self.nodes[1]] - out) / 150.0
        return (0.0, -amps, 0.0, 0.0, amps)


class Max6675(Max31855):
    """Sixteen bits given the same way: a nought, twelve of the hot end in quarters of a degree,
    whether the thermocouple is off, a nought, and one it lets go of the line for (Analog's
    datasheet 19-2235). It measures while CS is high, which takes it a while; asked before that,
    it says what it said last. That it goes on measuring until it is asked is taken here, and so
    is that it says 0 before its first."""

    FARADS = 1e-7
    #: How long it takes to measure, typically; 0.22 s is the most.
    MEASURES_S = 0.17

    def __init__(self, nodes: Sequence[int], says: Callable[[], int]) -> None:
        """``nodes`` are the supply, ground, CS, SCK, SO and a node of its own for its clock."""
        super().__init__(nodes, says)
        self._now = 0.0
        self._shown = self.state

    def _levels(self, v: Volts) -> list[float]:
        # It has no regulator: 0.3 and 0.7 of its supply are sure, and what turns it is between.
        plus, minus = v[self.nodes[0]], v[self.nodes[1]]
        return [v[node] - minus - (plus - minus) * (0.45 if high else 0.55)
                for node, high in zip(self.nodes[2:4], self.state.levels, strict=True)]

    @property
    def _measuring(self) -> bool:
        s = self.state
        return s.alive and s.levels[0] and not s.measured

    def _clock(self, v: Volts) -> float:
        return v[self.nodes[5]] - v[self.nodes[1]] - self.MEASURES_S

    def next_state(self, v: Volts) -> _Told:
        was = self.state
        if self._span(v) <= 0:
            return _Told()
        select, clock = (over > 0 for over in self._levels(v))
        if not was.alive:
            return _Told(True, (select, clock))
        if self._measuring and self._clock(v) >= 0:
            was = replace(was, measured=True)
        if (select, clock) == was.levels:
            return was
        now = replace(was, levels=(select, clock))
        if select:
            return now if was.levels[0] else replace(now, left=0, out=None, measured=False)
        if was.levels[0]:
            return replace(now, bits=self._says() if was.measured else was.bits, left=15, out=0.0,
                           rose=False)
        if clock:
            return replace(now, rose=True)
        if was.levels[1] and was.rose:
            left = max(was.left - 1, 0)
            high = v[self.nodes[0]] - v[self.nodes[1]]
            return replace(now, left=left,
                           out=None if left == 0 else high if was.bits >> left & 1 else 0.0)
        return now

    def margins(self, v: Volts) -> Sequence[float]:
        return (*super().margins(v), self._clock(v) if self._measuring else 0.0)

    def accepted(self, v: Volts) -> None:
        self._now = v[self.nodes[5]] - v[self.nodes[1]]
        self._shown = self.state

    def due(self) -> float:
        if self.state is not self._shown:
            return 0.0
        return max(self.MEASURES_S - self._now, 0.0) if self._measuring else math.inf

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        super().stamp(a, b, v)
        if self._measuring:
            b[self.nodes[5]] += self.FARADS
            b[self.nodes[1]] -= self.FARADS
            return
        s, count, g = self._s, len(self.nodes), 0.1
        a[s[5 * count + 5]] += g
        a[s[1 * count + 1]] += g
        a[s[5 * count + 1]] -= g
        a[s[1 * count + 5]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        plus, minus, select, clock, out = super().currents(v)
        amps = -self.FARADS if self._measuring else 0.1 * (v[self.nodes[5]] - v[self.nodes[1]])
        return (plus, minus - amps, select, clock, out, amps)


def _thermocouple(part: PartView, sixteen: bool) -> PartModel | Unmodelled:
    wanted = (("VIN", "VCC", "VDD"), ("GND",), ("CS",), ("CLK", "SCK"), ("DO", "SO", "MISO"))
    nodes = [node for names in wanted if (node := node_of(part, *names)) is not None]
    if len(nodes) < len(wanted):
        return Unmodelled("pins-unnamed")
    hot, there = [25.0], [True]

    def says() -> int:
        # What the heat reads as with nothing connected is in neither datasheet: 0 here.
        quarters = round(hot[0] * 4) if there[0] else 0
        if sixteen:
            return (quarters & 0xFFF) << 3 | (not there[0]) << 2
        return (quarters & 0x3FFF) << 18 | (round(25.0 * 16) & 0xFFF) << 4 | (0 if there[0] else 0x10001)

    def heat(value: float) -> None:
        hot[0] = heat_degrees(value)

    def fitted(value: float) -> None:
        there[0] = value > 0.5

    vcc, gnd = nodes[:2]
    ohms = 7e3 if sixteen else 5e3
    more: list[Element] = [Resistor(vcc, gnd, ohms)]
    due: Callable[[], float] | None = None
    chip: Max31855
    if sixteen:
        clock = part.inner()
        chip = slow = Max6675([*nodes, clock], says)
        more.append(Capacitor(clock, gnd, Max6675.FARADS))
        due = slow.due
    else:
        chip = Max31855(nodes, says)

    def read(v: Volts) -> Reading:
        return Reading(v[vcc] - v[gnd], (v[vcc] - v[gnd]) / ohms, "" if chip.state.alive else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vcc] - v[gnd], True, 5.5)

    return PartModel(
        "sensor", [chip, *more], read,
        [Control(part.ref, "heat", 25.0 / HOTTEST, heat),
         Control(part.ref, "contact", 1.0, fitted, which="TC", by="thermocouple")],
        notes=["thermocouple-slow" if sixteen else "thermocouple"], alarms=alarms, due=due,
        wants_volts=5.0, power=(vcc, gnd),
        inputs=[(pin, part.nodes[pin]) for pin, name in part.names.items()
                if name.upper() in ("CS", "CLK", "SCK")],
    )


# ---------------------------------------------------------------------------
# The parts
# ---------------------------------------------------------------------------


def _turns(part: PartView, around: _Felt) -> Control:
    def apply(value: float) -> None:
        around.angle = turned_degrees(value) % 360.0

    return Control(part.ref, "angle", 0.0, apply)


def _touched(part: PartView, pins: tuple[int, int, int, int]) -> PartModel:
    """An MPR121 on its board. ADDR goes to ground, the supply, SDA or SCL, and to ground by the
    board where nobody wires it."""
    vcc, gnd, data, clock = pins
    chosen, line = node_of(part, "ADDR"), node_of(part, "IRQ")
    device = Mpr121({vcc: 0x5B, data: 0x5C, clock: 0x5D}.get(-1 if chosen is None else chosen, 0x5A))
    controls: list[Control] = []
    for name in (name for row in TOUCHES for name in row):
        def touch(value: float, which: int = int(name)) -> None:
            (device.fingers.add if value > 0.5 else device.fingers.discard)(which)
            device.look()
            device.pull()

        controls.append(Control(part.ref, "key", 0.0, touch, which=name))
    more: list[Element] = []
    if line is not None and line not in part.open_nodes:
        device.line = Resistor(line, gnd, 1e10)
        more = [device.line, Behaviour((vcc, gnd, line), lambda at: (
            i := (min(max(at[0] - at[1], 0.0), 3.3) - at[2] + at[1]) / 1e4, 0.0, -i))]
    return made_on_bus(part, device, controls, pins=pins, more=more, idle=1e-3,
                       notes=["touch-pads"])


def felt_part(part: PartView) -> PartModel | Unmodelled | None:
    """The model of one of these sensors, or None for anything else."""
    text = part.text.removeprefix("ADAFRUIT").removeprefix("GY")
    if (chip := re.match(r"MAX31855|MAX6675", text)) is not None:
        return _thermocouple(part, chip[0] == "MAX6675")
    named = re.match(r"(ADXL345|LSM6DS3|TCS34725|APDS9960|AS5600|HMC5883|QMC5883P|VL53L[01]X|MPR121)", text)
    if named is None:
        return None
    pins = bus_pins(part)
    if pins is None:
        return Unmodelled("pins-unnamed")
    vcc, gnd = pins[:2]
    around = _Felt()
    kind = named[1]
    if kind == "ADXL345":
        select = node_of(part, "CS")
        if select is not None and select not in part.open_nodes and select != vcc:
            return Unmodelled("wired-for-spi")
        high = node_of(part, "SDO") == vcc
        return made_on_bus(part, Adxl345(0x1D if high else 0x53, around),
                           tilt_controls(part, around), pins=pins)
    if kind == "LSM6DS3":
        select = node_of(part, "CS")
        if select is not None and select not in part.open_nodes and select != vcc:
            return Unmodelled("wired-for-spi")
        high = node_of(part, "DO", "SDO", "SA0") == vcc
        return made_on_bus(part, Lsm6ds3(0x6B if high else 0x6A, around, "TR" in text),
                           [*tilt_controls(part, around), warmth(part, around)], pins=pins,
                           idle=1.3e-3, notes=["stands-still"])
    if kind in ("TCS34725", "APDS9960"):
        def lit(value: float) -> None:
            around.light = light_lux(value)

        def shown(value: float) -> None:
            around.colour = COLOURS[round(value * (len(COLOURS) - 1))][1]

        def near(value: float) -> None:
            around.millimetres = 10 * distance_cm(value)

        seen = [Control(part.ref, "colour", 0.0, shown),
                Control(part.ref, "light", 0.6, lit, which="L")]
        if kind == "TCS34725":
            return made_on_bus(part, Tcs34725(0x29, around), seen, pins=pins)
        return made_on_bus(
            part, Apds9960(0x39, around),
            [*seen, Control(part.ref, "distance", 0.1, near, which="N")],
            pins=pins, notes=["gesture-none"])
    if kind == "MPR121":
        return _touched(part, pins)
    if kind == "AS5600":
        device = As5600(0x36, around)
        out = node_of(part, "OUT")
        more: list[Element] = []
        if out is not None:
            def follows(at: Volts) -> Sequence[float]:
                span = min(max(at[0] - at[1], 0.0), 3.3)
                amps = (span * device.angle() / 4096 - at[2] + at[1]) / 100.0
                return (max(amps, 0.0), min(amps, 0.0), -amps)

            more.append(Behaviour((vcc, gnd, out), follows))
        return made_on_bus(part, device, [_turns(part, around)], pins=pins, more=more,
                           idle=6.5e-3)
    if kind in ("VL53L0X", "VL53L1X"):
        def away(value: float) -> None:
            around.millimetres = 10 * distance_cm(value)

        shut = node_of(part, "SHDN", "XSHUT")
        short = kind == "VL53L0X"
        return made_on_bus(part, Vl53l0x(around) if short else Vl53l1x(around),
                           [Control(part.ref, "distance", 0.26, away)], pins=pins, idle=1.9e-2,
                           asleep=shut, notes=["laser-distance" if short else "laser-far"])
    compass: _Compass = Qmc5883p(0x2C, around) if kind == "QMC5883P" else Hmc5883(0x1E, around)
    return made_on_bus(part, compass, [_turns(part, around)], pins=pins, notes=["compass-flat"])


__all__ = [
    "COLOURS",
    "HOTTEST",
    "TOUCHES",
    "Adxl345",
    "Apds9960",
    "As5600",
    "Hmc5883",
    "Lsm6ds3",
    "Max6675",
    "Max31855",
    "Mpr121",
    "Qmc5883p",
    "Tcs34725",
    "Vl53l0x",
    "Vl53l1x",
    "felt_part",
    "heat_degrees",
    "seen_colour",
    "turned_degrees",
]
