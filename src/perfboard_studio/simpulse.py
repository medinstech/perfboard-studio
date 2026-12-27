"""A heart as two kinds of sensor see it: the light that comes back from a finger on a MAX30105 or a
MAX30102, less of it at each beat, and the volts an AD8232 makes of what its electrodes pick up.

The first answers with the registers of Maxim's MAX30102 datasheet (19-7740), filled as fast as they say.
What it is not from there is the light itself: how much comes back from a finger is usual, not
measured, and set so that an infrared count over 50 000 is one, as SparkFun's own example has it.

Hangs off ``simbus``, ``simi2c`` and ``simparts``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Sequence

from .simbus import Timely
from .simi2c import Around, Registers, made_on_bus
from .simparts import (
    Alarm,
    Awake,
    Control,
    PartModel,
    PartView,
    Reading,
    Unmodelled,
    Volts,
    bus_pins,
    node_of,
    step,
    supply_alarms,
)
from .simsolver import Behaviour, Capacitor, Element, Resistor, Source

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


# ---------------------------------------------------------------------------
# The AD8232
# ---------------------------------------------------------------------------

#: The waves of a beat: the middle of each and how wide it is, in seconds from the R, and how high,
#: in millivolts at the skin. P, Q, R, S and T, as a chest gives them.
_WAVES = ((-0.17, 0.025, 0.12), (-0.028, 0.009, -0.12), (0.0, 0.011, 1.0), (0.03, 0.01, -0.25),
          (0.24, 0.045, 0.3))
#: What SparkFun's board makes of a millivolt, by the parts on it: a hundred times in the chip and
#: eleven after it.
_VOLTS_A_MILLIVOLT = 1.1


def _beaten(seconds: float) -> float:
    """What is on the skin that long after an R, in millivolts."""
    return sum(high * math.exp(-(((seconds - when) / wide) ** 2)) for when, wide, high in _WAVES)


class _Heart:
    """How far it is through its beats, for whatever order its time is asked in."""

    def __init__(self) -> None:
        self.on = True
        self._beats = _AT_REST
        self._from = self._gone = self._now = 0.0

    def set(self, beats: float) -> None:
        self._gone += (self._now - self._from) * self._beats / 60
        self._from, self._beats = self._now, beats

    def millivolts(self, t: float) -> float:
        self._now = t
        if not self.on:
            return 0.0
        each = 60 / self._beats
        since = (self._gone + (t - self._from) / each) % 1 * each
        # The P wave belongs to the R that is still to come.
        return _beaten(since) + _beaten(since - each)


def heart_monitor(part: PartView) -> PartModel | Unmodelled | None:
    """An AD8232 on its board, or None for anything else. Its output rests at half its supply. With
    an electrode off, LO+ and LO- are high and the output is up against its supply."""
    if re.match(r"(SPARKFUN)?AD8232", part.text) is None:
        return None
    plus, gnd = node_of(part, "3.3V", "3V3", "VCC", "VDD"), node_of(part, "GND")
    out = node_of(part, "OUTPUT", "OUT")
    if plus is None or gnd is None or out is None:
        return Unmodelled("pins-unnamed")
    heart = _Heart()
    shut = node_of(part, "!SDN", "SDN")
    off = [node for name in ("LO+", "LO-") if (node := node_of(part, name)) is not None]
    rest, wave = part.inner(), part.inner()
    awake = Awake(plus if shut is None else shut, gnd, 1.8 if shut is None else 1.2, lambda: None)

    def fitted(value: float) -> None:
        heart.on = value > 0.5

    def beats(value: float) -> None:
        heart.set(beats_a_minute(value))

    def makes(at: Volts) -> Sequence[float]:
        ground, span = at[1], max(at[0] - at[1], 0.0)
        going = step(span - 1.9, 0.05) * awake.state[0]
        # From rail to rail but for a tenth of a volt.
        wanted = min(max(at[3] - ground, 0.1), max(span - 0.1, 0.1)) if heart.on else span - 0.05
        amps = going * (wanted - (at[2] - ground)) / 1e3
        lost = [going * ((0.0 if heart.on else span) - (each - ground)) / 1e3 for each in at[4:]]
        given = [max(one, 0.0) for one in (amps, *lost)]
        taken = [min(one, 0.0) for one in (amps, *lost)]
        return (sum(given), sum(taken), -amps, 0.0, *(-one for one in lost))

    def middle(at: Volts) -> Sequence[float]:
        amps = ((at[0] - at[1]) / 2 - (at[2] - at[1])) / 1e3
        return (max(amps, 0.0), min(amps, 0.0), -amps)

    elements: list[Element] = [
        awake, Behaviour((plus, gnd, rest), middle),
        Source(wave, rest, lambda t: _VOLTS_A_MILLIVOLT * heart.millivolts(t), 100.0),
        Resistor(wave, gnd, 1e7), Behaviour((plus, gnd, out, wave, *off), makes),
        Capacitor(out, gnd, 1e-9), Resistor(plus, gnd, 1.8e4), *(Resistor(one, gnd, 1e7) for one in off),
    ]
    if shut is not None:
        elements.append(Resistor(plus, shut, 1e4))

    def read(v: Volts) -> Reading:
        volts = v[plus] - v[gnd]
        return Reading(v[out] - v[gnd], None, "unpowered" if volts < 1.9 else "" if awake.state[0] else "off")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[gnd], True, 3.5)

    return PartModel(
        "sensor", elements, read,
        [Control(part.ref, "contact", 1.0, fitted, which="EL", by="electrodes"),
         Control(part.ref, "pulse", (_AT_REST - _SLOWEST) / (_FASTEST - _SLOWEST), beats, which="BPM")],
        notes=["heart-monitor"], alarms=alarms, power=(plus, gnd), wants_volts=3.3,
        drives=(out, *off),
        # Its R is over in a fortieth of a second.
        waves=lambda: 10.0 if heart.on else 0.0,
    )


__all__ = ["Max3010x", "beats_a_minute", "heart_monitor", "pulse_sensor"]
