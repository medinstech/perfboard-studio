"""A BNO055, which knows how it is turned: where it points, how it is tipped over, and which way is
down and north from there.

It answers with the registers of Bosch's datasheet (BST-BNO055-DS000-12), the ones Adafruit's own
library reads and writes among them. The angles go the way Android and Windows define theirs, which
is what the datasheet says it follows. It lies still however it is turned, so that nothing but the
pull of the earth is felt and nothing turns, and it counts as calibrated from the start.

Hangs off ``simbus``, ``simi2c`` and ``simparts``.
"""

from __future__ import annotations

import math
import re

from .simbus import Timely
from .simi2c import Around, Registers, made_on_bus, tilt_controls, warmth
from .simparts import Control, PartModel, PartView, Unmodelled, bus_pins, node_of

_GRAVITY = 9.80665
#: The earth's magnetism along the ground and down into it, in microtesla, about where Europe is.
_ALONG, _DOWN = 25.0, 40.0
#: Which of its three sensors each of its ways to work has: what they feel, the magnetism and the
#: turning. From the eighth on it works out how it is turned from them.
_FEELS, _POINTS, _TURNS = (
    frozenset({1, 4, 5, 7, 8, 9, 10, 11, 12}), frozenset({2, 4, 6, 7, 9, 10, 11, 12}),
    frozenset({3, 5, 6, 7, 8, 11, 12}))


class Bno055(Registers, Timely):
    #: How long it is gone after a program starts it over.
    _RESTARTS = 0.65

    def __init__(self, address: int, around: Around) -> None:
        #: Degrees clockwise from north, seen from above.
        self.heading = 0.0
        self._now = 0.0
        super().__init__(address, around)

    def start(self) -> dict[int, int]:
        self._back = 0.0
        return {0x00: 0xA0, 0x01: 0xFB, 0x02: 0x32, 0x03: 0x0F, 0x04: 0x11, 0x05: 0x03, 0x06: 0x15,
                0x36: 0x0F, 0x3B: 0x80, 0x3D: 0x10, 0x40: 0x02, 0x41: 0x24}

    def at(self, seconds: float) -> None:
        self._now = seconds
        self.deaf = seconds < self._back

    # -- how it is turned -----------------------------------------------------

    @property
    def _mode(self) -> int:
        return self.held.get(0x3D, 0) & 15 if self.held.get(0x3E, 0) & 3 != 2 else 0

    def _angles(self) -> tuple[float, float, float]:
        """How far it is turned about its z, its y and its x, each by the right hand, in that
        order and in radians."""
        return (-math.radians(self.heading), -math.radians(self.around.across),
                math.radians(self.around.along))

    def _in_its_own(self, east: float, north: float, up: float) -> tuple[float, float, float]:
        """What points that way, along its x, y and z. At no heading its y points north."""
        z, y, x = self._angles()
        ahead, left = (math.cos(z) * east + math.sin(z) * north,
                       math.cos(z) * north - math.sin(z) * east)
        front = math.cos(y) * ahead - math.sin(y) * up
        rises = math.sin(y) * ahead + math.cos(y) * up
        return (front, math.cos(x) * left + math.sin(x) * rises,
                math.cos(x) * rises - math.sin(x) * left)

    def _quaternion(self) -> tuple[float, float, float, float]:
        (cz, sz), (cy, sy), (cx, sx) = (
            (math.cos(angle / 2), math.sin(angle / 2)) for angle in self._angles())
        return (cx * cy * cz + sx * sy * sz, sx * cy * cz - cx * sy * sz,
                cx * sy * cz + sx * cy * sz, cx * cy * sz - sx * sy * cz)

    def _word(self, at: int) -> int:
        """The sixteen bits that begin at ``at``, by the units it is set to."""
        mode, units = self._mode, self.held.get(0x3B, 0)
        works_it_out = mode >= 8
        weight = 1000.0 if units & 1 else 100 * _GRAVITY
        if (0x08 <= at < 0x0E and mode in _FEELS) or (0x2E <= at < 0x34 and works_it_out):
            pulled = self._in_its_own(0.0, 0.0, 1.0)
            return round(weight * pulled[(at - (0x08 if at < 0x0E else 0x2E)) // 2])
        if 0x0E <= at < 0x14 and mode in _POINTS:
            return round(16 * self._in_its_own(0.0, _ALONG, -_DOWN)[(at - 0x0E) // 2])
        if not works_it_out:
            return 0
        if 0x1A <= at < 0x20:
            # Seen from its x the other way round for Android, and the same way for Windows.
            pitch = -self.around.along if units & 0x80 else self.around.along
            turned = (self.heading % 360, self.around.across, pitch)[(at - 0x1A) // 2]
            return round(math.radians(turned) * 900 if units & 4 else turned * 16)
        if 0x20 <= at < 0x28:
            return round((1 << 14) * self._quaternion()[(at - 0x20) // 2])
        return 0

    # -- what it is told and asked --------------------------------------------

    def store(self, at: int, value: int) -> None:
        if self.held.get(0x07, 0) & 1 and at != 0x07:
            self.held[0x100 + at] = value  # The settings of its three sensors, on a page behind.
        elif at == 0x3F and value & 0x20:
            self.held = self.start()
            self._back = self._now + self._RESTARTS
        elif at in (0x07, 0x3D, 0x3F) or (at >= 0x3B and self._mode == 0):
            # The rest it takes only while it is being set up.
            self.held[at] = value

    def fetch(self, at: int) -> int:
        if self.held.get(0x07, 0) & 1 and at != 0x07:
            return self.held.get(0x100 + at, 0)
        if 0x08 <= at < 0x34:
            return (self._word(at & ~1) & 0xFFFF).to_bytes(2, "little")[at & 1]
        if at == 0x34:
            warm = self.around.warm
            return round((warm * 1.8 + 32) / 2 if self.held.get(0x3B, 0) & 16 else warm) & 0xFF
        mode = self._mode
        if at == 0x35:
            there = (mode >= 8, mode in _TURNS, mode in _FEELS, mode in _POINTS)
            return sum(3 << 6 - 2 * k for k, sure in enumerate(there) if sure)
        if at == 0x39:
            return 5 if mode >= 8 else 6 if mode else 0
        return super().fetch(at)


def orientation_sensor(part: PartView) -> PartModel | Unmodelled | None:
    """The model of one, or None for anything else."""
    if re.match(r"(ADAFRUIT|GY)?BNO055", part.text) is None:
        return None
    pins = bus_pins(part)
    if pins is None:
        return Unmodelled("pins-unnamed")
    around = Around()
    other = node_of(part, "ADR", "ADD", "ADDR")
    device = Bno055(0x29 if other == pins[0] else 0x28, around)

    def turned(value: float) -> None:
        device.heading = 360 * value

    return made_on_bus(
        part, device,
        [Control(part.ref, "angle", 0.0, turned, which="N"), *tilt_controls(part, around),
         warmth(part, around)],
        pins=pins, idle=12.3e-3, notes=["orientation"], asleep=node_of(part, "RST", "RESET"))


__all__ = ["Bno055", "orientation_sensor"]
