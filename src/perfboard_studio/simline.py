"""I2C as it is on the wires, for a program that works them itself.

An ATmega328P has a port that speaks I2C, and its bytes are handed over whole. An ATtiny85 has
none: its program puts SDA and SCL up and down one bit at a time, and so does one that has a second
bus on two ordinary pins. A :class:`WireEar` follows those two wires, tells whoever is called the
bytes it makes out, and holds SDA down where the other end would.

It stands on ``simbus`` alone. The chip tells it what its own pins do, so nothing waits for the
circuit; the pull-ups are the chip's to know of.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from .simbus import TwoWire


class WireEar:
    """The far end of two wires. ``call`` finds who is at an address, to be read or not, and
    ``told`` hears of every byte somebody has been given or asked for."""

    def __init__(
        self, call: Callable[[int, bool], TwoWire | None], told: Callable[[TwoWire, int], None],
    ) -> None:
        self._call = call
        self._told = told
        self.reset()

    def reset(self) -> None:
        #: Whether it holds SDA down.
        self.pulls = False
        self._data = self._clock = True
        self._phase: Literal["idle", "in", "ours", "out", "theirs"] = "idle"
        self._bits = self._value = 0
        self._called = self._reading = self._more = False
        self._found: TwoWire | None = None

    def moved(self, data: bool, clock: bool) -> None:
        """What the program's own end leaves the two wires at: up is only let go of."""
        line = data and not self.pulls
        was, ticked = self._data, clock is not self._clock
        self._data, self._clock = line, clock
        if not ticked:
            if clock and line is not was:
                # SDA moves while SCL is up for these two alone.
                self._phase = "idle" if line else "in"
                self._bits = self._value = 0
                self._called = False
            return
        if clock:
            self._rise(line)
        else:
            self._fall()
            self._data = data and not self.pulls

    def _rise(self, line: bool) -> None:
        if self._phase == "in":
            self._value = self._value << 1 | line
            self._bits += 1
        elif self._phase == "out":
            self._bits += 1
        elif self._phase == "theirs":
            self._more = not line

    def _fall(self) -> None:
        if self._phase == "in" and self._bits == 8:
            self._take()
        elif self._phase == "ours":
            if self._reading:
                self._give()
            else:
                self.pulls = False
                self._phase, self._bits, self._value = "in", 0, 0
        elif self._phase == "out":
            if self._bits == 8:
                self.pulls, self._phase = False, "theirs"
            else:
                self.pulls = not self._value >> 7 - self._bits & 1
        elif self._phase == "theirs":
            if self._more:
                self._give()
            else:
                self._phase = "idle"

    def _take(self) -> None:
        """A whole byte has come: an address, or something for whoever was called."""
        if not self._called:
            self._called, self._reading = True, bool(self._value & 1)
            self._found = self._call(self._value >> 1, self._reading)
            if self._found is not None:
                self._found.begin()
        elif self._found is not None:
            self._found.write(self._value)
            self._told(self._found, self._value)
        self.pulls = self._found is not None
        self._phase = "ours" if self.pulls else "idle"

    def _give(self) -> None:
        assert self._found is not None
        self._value, self._bits, self._phase = self._found.read() & 255, 0, "out"
        self._told(self._found, self._value)
        self.pulls = not self._value >> 7


__all__ = ["WireEar"]
