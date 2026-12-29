"""What is in the air, over I2C: an SCD40 or SCD41, which counts carbon dioxide, and a CCS811,
which smells what people and paint give off and guesses from that.

The SCD4x is told by commands of two bytes, as in Sensirion's SCD4x datasheet 1.5, and has
something new every five seconds; the CCS811 by registers, as in ams' datasheet DS000459, and starts
in its boot loader with its program still to be started. A CCS811 answers only while its !WAKE pin
is low, which its board holds high: with that pin left open it is not found at all.

Of a CCS811's two numbers one slider sets the first, and the second goes with it, both from the
bottom of the range its datasheet gives to the top. Hangs off ``simi2c`` and ``simparts``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace

from .simbus import Timely
from .simi2c import Around, Commands, damp_control, made_on_bus, sensirion_crc, warmth
from .simparts import (
    Alarm,
    Awake,
    Bus,
    Control,
    PartModel,
    PartView,
    Reading,
    Unmodelled,
    Volts,
    bus_pins,
    name_of,
    node_of,
)
from .simsolver import Resistor

#: What a ``co2`` control sets, in parts per million.
CO2_RANGE = (400.0, 5000.0)
_AT_FIRST = 800.0
#: The tops of what a CCS811 gives: equivalent CO2 in ppm, and organic vapours in ppb.
_MOST_CO2, _MOST_VAPOUR = 8192.0, 1187.0


def co2_ppm(value: float) -> float:
    low, high = CO2_RANGE
    return low + (high - low) * value


@dataclass
class _Air(Around):
    co2: float = _AT_FIRST


class _Sampler(Commands, Timely):
    """Measures again and again, and knows whether the last time has been read."""

    air: _Air

    def __init__(self, address: int, air: _Air) -> None:
        self.air = air
        self._now = 0.0
        super().__init__(address, air)

    def forget(self) -> None:
        super().forget()
        self._goes_on(0.0)

    def at(self, seconds: float) -> None:
        self._now = seconds

    def _goes_on(self, every: float) -> None:
        self._every = every
        self._since = self._now
        self._taken = 0

    def _made(self) -> int:
        """How many times it has measured."""
        return int((self._now - self._since) / self._every + 1e-9) if self._every else 0

    @property
    def fresh(self) -> bool:
        return self._made() > self._taken


def _words(*numbers: int) -> bytes:
    """Numbers as Sensirion sends them, a check byte after each."""
    each = (number.to_bytes(2) for number in numbers)
    return b"".join(two + bytes([sensirion_crc(two)]) for two in each)


class Scd4x(_Sampler):
    """An SCD40 or SCD41."""

    _WHILE_MEASURING = frozenset({0xEC05, 0xE4B8, 0x3F86, 0xE000})
    _STOPS = 0.5

    def forget(self) -> None:
        self._settings = {0x2318: 1498, 0x2322: 0, 0x2313: 1, 0xE000: 1013}
        self._busy = 0.0
        self._once = False
        self._dry = False
        super().forget()

    @property
    def fresh(self) -> bool:
        return super().fresh and not (self._once and self._taken)

    def told(self, said: Sequence[int]) -> None:
        if len(said) < 2:
            return
        command = said[0] << 8 | said[1]
        if self._now < self._busy or (
            self._every and not self._once and command not in self._WHILE_MEASURING
        ):
            self._answer = b""
            return
        if len(said) == 5:
            self._set(command, said[2] << 8 | said[3])
        elif len(said) == 2:
            self._answer = self._told(command)

    def _set(self, command: int, value: int) -> None:
        # Each is written at another address than it is read at, but for the pressure.
        if (kept := {0x241D: 0x2318, 0x2427: 0x2322, 0x2416: 0x2313, 0xE000: 0xE000}.get(command)):
            self._settings[kept] = value

    def _told(self, command: int) -> bytes:
        if command in (0x21B1, 0x21AC):
            self._once = self._dry = False
            self._goes_on(5.0 if command == 0x21B1 else 30.0)
        elif command in (0x219D, 0x2196):
            self._once, self._dry = True, command == 0x2196
            self._goes_on(5.0 if command == 0x219D else 0.05)
        elif command == 0x3F86:
            self._goes_on(0.0)
            self._busy = self._now + self._STOPS
        elif command == 0xE4B8:
            return _words(0x8006 if self.fresh else 0x8000)
        elif command == 0xEC05:
            return self._measured()
        elif command == 0x3682:
            return _words(0xF896, 0x9F07, 0x3BBE)
        elif command == 0x3639:
            return _words(0)
        elif command in self._settings:
            return _words(self._settings[command])
        return b""

    def _measured(self) -> bytes:
        if not self.fresh:
            return b""
        self._taken = self._made()
        air = self.air
        warm = round((min(max(air.warm, -10.0), 60.0) + 45) / 175 * 65535)
        damp = round(min(max(air.damp, 0.0), 100.0) / 100 * 65535)
        return _words(0 if self._dry else round(air.co2), warm, damp)


class Ccs811(_Sampler):
    """A CCS811."""

    _EVERY = (0.0, 1.0, 10.0, 60.0)

    def forget(self) -> None:
        super().forget()
        self._runs = False
        self._mode = 0

    def told(self, said: Sequence[int]) -> None:
        where = said[0]
        if where == 0xF4:
            self._runs = True
        elif list(said) == [0xFF, 0x11, 0xE5, 0x72, 0x8A]:
            self.forget()
        elif where == 0x01 and len(said) == 2 and self._runs:
            self._mode = said[1]
            how = said[1] >> 4 & 7
            self._goes_on(self._EVERY[how] if how < 4 else 0.0)
        elif len(said) == 1:
            self._answer = self._held(where)

    def _held(self, where: int) -> bytes:
        status = 0x10 | self._runs << 7 | self.fresh << 3
        if where == 0x02 and self._runs:
            co2 = min(max(self.air.co2, 400.0), _MOST_CO2) if self._made() else 400.0
            vapour = (co2 - 400) / (_MOST_CO2 - 400) * _MOST_VAPOUR
            self._taken = self._made()
            return (round(co2).to_bytes(2) + round(vapour).to_bytes(2)
                    + bytes([status, 0, 0, 0]))
        return {0x00: bytes([status]), 0x01: bytes([self._mode]), 0x20: b"\x81", 0x21: b"\x12",
                0x23: b"\x10\x00", 0x24: b"\x11\x00", 0xE0: b"\x00"}.get(where, b"\x00\x00")


class _Woken(Awake):
    """Whether a CCS811 has power, is called awake by a low !WAKE and is not held in reset."""

    def __init__(self, vcc: int, gnd: int, wake: int, reset: int | None, device: Ccs811) -> None:
        super().__init__(vcc, gnd, 2.7, device.forget)
        self._pins, self._device = (gnd, wake, reset), device
        self.called = False

    def accepted(self, v: Volts) -> None:
        super().accepted(v)
        gnd, wake, reset = self._pins
        held = reset is not None and v[reset] - v[gnd] < 0.8
        if held:
            self._device.forget()
        self.called = bool(self.state[0]) and not held and v[wake] - v[gnd] < 0.8


def _co2(part: PartView, air: _Air) -> Control:
    low, high = CO2_RANGE

    def apply(value: float) -> None:
        air.co2 = co2_ppm(value)

    return Control(part.ref, "co2", (_AT_FIRST - low) / (high - low), apply, which="CO2")


def air_sensor(part: PartView) -> PartModel | Unmodelled | None:
    """The model of an SCD4x or a CCS811, or None for anything else."""
    kind = re.match(r"(ADAFRUIT|SPARKFUN)?(SCD4|CCS811)", part.text)
    if kind is None:
        return None
    pins = bus_pins(part)
    if pins is None:
        return Unmodelled("pins-unnamed")
    air = _Air()
    if kind[2] == "SCD4":
        return made_on_bus(
            part, Scd4x(0x62, air), [_co2(part, air), warmth(part, air), damp_control(part, air)],
            pins=pins, idle=15e-3, lowest=2.4)
    vcc, gnd, data, clock = pins
    wake = node_of(part, "!WAKE", "WAKE", "WAK", "NWAKE")
    if wake is None:
        return Unmodelled("pins-unnamed")
    reset = node_of(part, "!RST", "RST", "NRESET")
    select = node_of(part, "ADDR", "ADD")
    device = Ccs811(0x5B if select == vcc else 0x5A, air)
    up = _Woken(vcc, gnd, wake, reset, device)
    made = made_on_bus(
        part, device, [_co2(part, air)], pins=pins, idle=25e-3,
        more=[up, *(Resistor(vcc, pin, 1e4) for pin in (wake, reset) if pin is not None)])
    never = wake == vcc or wake in part.open_nodes
    usual, said = made.read, made.alarms

    def read(v: Volts) -> Reading:
        now = usual(v)
        return now if now.state or not never else replace(now, state="off")

    def alarms(v: Volts, watts: float) -> Iterator[Alarm]:
        if said is not None:
            yield from said(v, watts)
        if never and up.state[0]:
            yield "wake-not-low", {}

    return replace(made, read=read, alarms=alarms, off_pin=name_of(part, "!WAKE", "WAKE", "WAK", "NWAKE"),
                   bus=Bus(data, clock, device, lambda: up.called, wake != gnd))


__all__ = ["CO2_RANGE", "Ccs811", "Scd4x", "air_sensor", "co2_ppm"]
