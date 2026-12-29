"""The sensors, the clock and the memory a program reads over I2C: a BMP280 or BME280, an
MPU-6050, an SHT31, an AHT20, a BH1750, a DS1307 and a 24LC256.

Each is its registers or its commands, as its maker's datasheet has them, and hears whole bytes
as everything in ``simbus`` does. What a sensor measures is what somebody sets; it is turned into
the numbers its own chip would give, so that the program's library makes the same sum of it as
it does on the bench.

Hangs off ``simbus`` and ``simparts``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from .simbus import Timely, TwoWire
from .simparts import (
    TEMPERATURE_RANGE,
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
    held_by_its_own,
    light_lux,
    name_of,
    node_of,
    pulled_up,
    supply_alarms,
)
from .simsolver import Element, Resistor

#: What a ``pressure`` control sets, in hectopascals, and how far over a ``tilt`` one tips.
PRESSURE_RANGE = (900.0, 1100.0)
MOST_TILT = 90.0


def hectopascals(value: float) -> float:
    low, high = PRESSURE_RANGE
    return low + (high - low) * value


def tilt_degrees(value: float) -> float:
    return MOST_TILT * (2 * value - 1)


@dataclass
class Around:
    """What there is to measure: degrees, percent, hectopascals, lux, and degrees tipped over
    along two axes."""

    warm: float = 22.0
    damp: float = 45.0
    press: float = 1013.0
    light: float = 100.0
    across: float = 0.0
    along: float = 0.0


class Registers:
    """A chip whose first byte says where, and which then goes on from there."""

    def __init__(self, address: int, around: Around) -> None:
        self.address = address
        self.around = around
        self.forget()

    def forget(self) -> None:
        self.held = dict(self.start())
        self._at = 0
        self._placed = False

    def start(self) -> dict[int, int]:
        """What is in it when its power comes."""
        return {}

    def begin(self) -> None:
        self._placed = False

    def write(self, value: int) -> None:
        if not self._placed:
            self._at, self._placed = value, True
            return
        self.store(self._at, value)
        self._at = self.follow(self._at)

    def read(self) -> int:
        value = self.fetch(self._at)
        self._at = self.follow(self._at)
        return value

    def follow(self, at: int) -> int:
        """The register after this one."""
        return at + 1 & 0xFF

    def store(self, at: int, value: int) -> None:
        self.held[at] = value

    def fetch(self, at: int) -> int:
        return self.held.get(at, 0)


def _solved(law: Callable[[float], float], wanted: float, low: int, high: int) -> int:
    """The whole number ``law`` makes nearest to ``wanted`` of, where it only rises or falls."""
    rises = law(high) > law(low)
    while high - low > 1:
        middle = (low + high) // 2
        if (law(middle) < wanted) is rises:
            low = middle
        else:
            high = middle
    return min((low, high), key=lambda raw: abs(law(raw) - wanted))


class Bosch(Registers):
    """A BMP280, or a BME280, which measures how damp it is too. Its trimming numbers are the
    ones of the BMP280 datasheet's own example, and usual ones for the humidity."""

    T = (27504, 26435, -1000)
    P = (36477, -10685, 3024, 2855, 140, -7, 15500, -14600, 6000)
    H = (75, 362, 0, 313, 50, 30)
    _NOTHING = 0x80000

    def __init__(self, address: int, around: Around, damp: bool) -> None:
        self.damp = damp
        super().__init__(address, around)

    def start(self) -> dict[int, int]:
        self._measured = (self._NOTHING, self._NOTHING, 0x8000)
        self._fresh = True
        held = {0xD0: 0x60 if self.damp else 0x58}
        for k, number in enumerate((*self.T, *self.P)):
            held[0x88 + 2 * k], held[0x89 + 2 * k] = (number & 0xFFFF).to_bytes(2, "little")
        if self.damp:
            h1, h2, h3, h4, h5, h6 = self.H
            held |= {
                0xA1: h1, 0xE1: h2 & 255, 0xE2: h2 >> 8, 0xE3: h3, 0xE4: h4 >> 4,
                0xE5: h4 & 15 | (h5 & 15) << 4, 0xE6: h5 >> 4, 0xE7: h6,
            }
        return held

    def begin(self) -> None:
        super().begin()
        self._fresh = True

    def _fine(self, raw: float) -> float:
        t1, t2, t3 = self.T
        return (raw / 16384 - t1 / 1024) * t2 + (raw / 131072 - t1 / 8192) ** 2 * t3

    def _pascals(self, raw: float, fine: float) -> float:
        p1, p2, p3, p4, p5, p6, p7, p8, p9 = self.P
        a = fine / 2 - 64000
        b = (a * a * p6 / 32768 + a * p5 * 2) / 4 + p4 * 65536
        a = (1 + (p3 * a * a / 524288 + p2 * a) / 524288 / 32768) * p1
        p = (1048576 - raw - b / 4096) * 6250 / a
        return p + (p9 * p * p / 2147483648 + p * p8 / 32768 + p7) / 16

    def _percent(self, raw: float, fine: float) -> float:
        h1, h2, h3, h4, h5, h6 = self.H
        h = fine - 76800
        h = (raw - (h4 * 64 + h5 / 16384 * h)) * (
            h2 / 65536 * (1 + h6 / 67108864 * h * (1 + h3 / 67108864 * h)))
        return h * (1 - h1 * h / 524288)

    def _measure(self) -> None:
        how = self.held.get(0xF4, 0)
        warm = min(max(self.around.warm, -40.0), 85.0)
        raw = _solved(lambda n: self._fine(n) / 5120, warm, 0, 0xFFFFF)
        fine = self._fine(raw)
        press = _solved(
            lambda n: self._pascals(n, fine), self.around.press * 100, 0, 0xFFFFF
        )
        damp = _solved(lambda n: self._percent(n, fine), self.around.damp, 0, 0xFFFF)
        self._measured = (
            press if how >> 2 & 7 else self._NOTHING,
            raw if how >> 5 else self._NOTHING,
            damp if self.held.get(0xF2, 0) & 7 else 0x8000,
        )

    def store(self, at: int, value: int) -> None:
        if at == 0xE0:
            if value == 0xB6:
                self.held = dict(self.start())
            return
        if not 0xF2 <= at <= 0xF5 or at == 0xF3:
            return
        self.held[at] = value
        if at == 0xF4 and value & 3 in (1, 2):
            # Told to measure once, and it is done by the time anybody asks.
            self._measure()
            self.held[at] = value & 0xFC

    def fetch(self, at: int) -> int:
        if not 0xF7 <= at <= (0xFE if self.damp else 0xFC):
            return super().fetch(at)
        if self._fresh and self.held.get(0xF4, 0) & 3 == 3:
            # Going on by itself: one reading is all of one moment, wherever it begins.
            self._measure()
        self._fresh = False
        press, warm, damp = self._measured
        whole = (press << 4).to_bytes(3) + (warm << 4).to_bytes(3) + damp.to_bytes(2)
        return whole[at - 0xF7]


class Mpu6050(Registers):
    """An MPU-6050 that stands still: what its accelerometer feels is which way is down. It
    wakes asleep, with every reading nought."""

    def start(self) -> dict[int, int]:
        return {0x75: 0x68, 0x6B: 0x40}

    def store(self, at: int, value: int) -> None:
        if at == 0x75 or 0x3B <= at <= 0x48:
            return
        if at == 0x6B and value & 0x80:
            self.held = dict(self.start())
            return
        self.held[at] = value

    def fetch(self, at: int) -> int:
        if not 0x3B <= at <= 0x48:
            return super().fetch(at)
        if self.held.get(0x6B, 0) & 0x40:
            return 0
        across, along = math.radians(self.around.across), math.radians(self.around.along)
        to_one = 16384 >> (self.held.get(0x1C, 0) >> 3 & 3)
        felt = (math.sin(across), math.sin(along) * math.cos(across),
                math.cos(across) * math.cos(along))
        numbers = [min(round(g * to_one), 32767) for g in felt]
        numbers += [round((self.around.warm - 36.53) * 340), 0, 0, 0]
        whole = b"".join(number.to_bytes(2, signed=True) for number in numbers)
        return whole[at - 0x3B]


class Commands:
    """A chip told by whole commands, which has its answer ready when it is read."""

    def __init__(self, address: int, around: Around) -> None:
        self.address = address
        self.around = around
        self.forget()

    def forget(self) -> None:
        self._said: list[int] = []
        self._answer = b""
        self._at = 0

    def begin(self) -> None:
        self._said = []
        self._at = 0

    def write(self, value: int) -> None:
        self._said.append(value)
        self.told(self._said)

    def read(self) -> int:
        self._at += 1
        return self._answer[self._at - 1] if self._at <= len(self._answer) else 0xFF

    def told(self, said: Sequence[int]) -> None:
        raise NotImplementedError


def sensirion_crc(data: bytes) -> int:
    """The check byte Sensirion puts after every two of an SHT31's."""
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc << 1 ^ (0x31 if crc & 0x80 else 0)) & 0xFF
    return crc


class Sht31(Commands):
    """An SHT31: two bytes ask, and what comes back is checked two by two."""

    def told(self, said: Sequence[int]) -> None:
        if len(said) != 2:
            return
        command = said[0] << 8 | said[1]
        if said[0] in (0x24, 0x2C) or command == 0xE000 or 0x20 <= said[0] <= 0x27:
            warm = round((min(max(self.around.warm, -45.0), 130.0) + 45) / 175 * 65535)
            damp = round(min(max(self.around.damp, 0.0), 100.0) / 100 * 65535)
            self._answer = self._checked(warm) + self._checked(damp)
        elif command == 0xF32D:
            self._answer = self._checked(0)

    @staticmethod
    def _checked(number: int) -> bytes:
        two = number.to_bytes(2)
        return two + bytes([sensirion_crc(two)])


class Aht20(Commands):
    """An AHT20 or AHT10: a byte of how it is, and twenty bits each of damp and warm."""

    def forget(self) -> None:
        super().forget()
        self._answer = bytes([0x18])

    def told(self, said: Sequence[int]) -> None:
        if len(said) != 3 or said[0] != 0xAC:
            return
        damp = min(round(min(max(self.around.damp, 0.0), 100.0) / 100 * 2**20), 2**20 - 1)
        warm = round((min(max(self.around.warm, -40.0), 85.0) + 50) / 200 * 2**20)
        whole = bytes([0x18]) + (damp << 20 | warm).to_bytes(5)
        self._answer = whole + bytes([sensirion_crc(whole)])


class Bh1750(Commands):
    """A BH1750: one byte says how to measure, and two come back, 1.2 to a lux."""

    def forget(self) -> None:
        super().forget()
        self._how = 0
        self._long = 69

    def told(self, said: Sequence[int]) -> None:
        value = said[-1]
        if value >> 5 == 2:
            self._long = self._long & 0x1F | (value & 7) << 5
        elif value >> 5 == 3:
            self._long = self._long & 0xE0 | value & 0x1F
        elif value == 0x00:
            self._how = 0
        elif value >> 4 in (1, 2):
            self._how = value

    def read(self) -> int:
        if self._at == 0 and self._how:
            finer = 2 if self._how & 3 == 1 else 1
            raw = round(self.around.light * 1.2 * self._long / 69 * finer)
            self._answer = min(raw, 0xFFFF).to_bytes(2)
        elif not self._how:
            self._answer = b"\x00\x00"
        return super().read()


class Ds1307(Registers, Timely):
    """A DS1307. It wakes stopped at the first of January 2000 and goes once a program sets it,
    by the simulated time. Fifty-six bytes behind its clock are the program's own."""

    def __init__(self, around: Around, goes: bool) -> None:
        self._goes = goes
        super().__init__(0x68, around)

    def start(self) -> dict[int, int]:
        self._now = self._since = self._told_at = 0.0
        self._from = datetime(2000, 1, 1)
        self._stopped = True
        self._twelve = False
        self._weekday = 1
        self._told: dict[int, int] = {}
        return {7: 0x03}

    def at(self, seconds: float) -> None:
        """The time it is now, as the circuit has it."""
        self._now = seconds

    def begin(self) -> None:
        self._set()
        super().begin()

    def _shown(self) -> tuple[datetime, int]:
        gone = 0 if self._stopped or not self._goes else int(self._now - self._since + 1e-6)
        now = self._from + timedelta(seconds=gone)
        days = (now.date() - self._from.date()).days
        return now, (self._weekday - 1 + days) % 7 + 1

    def _set(self) -> None:
        """Take what has been written of the time, all of it together."""
        if not self._told:
            return
        asked, self._now = self._now, self._told_at
        now = [self.fetch(k) for k in range(7)]
        self._now = asked
        for at, value in self._told.items():
            now[at] = value
        self._told = {}
        self._stopped = bool(now[0] & 0x80)
        self._twelve = bool(now[2] & 0x40)
        hour = _plain(now[2] & 0x1F) % 12 + (12 if now[2] & 0x20 else 0) if self._twelve \
            else _plain(now[2] & 0x3F)
        self._weekday = max(now[3] & 7, 1)
        try:
            self._from = datetime(
                2000 + _plain(now[6]), _plain(now[5] & 0x1F), _plain(now[4] & 0x3F),
                hour, _plain(now[1] & 0x7F), _plain(now[0] & 0x7F),
            )
        except ValueError:
            # The thirtieth of February: the real one counts on from it in its own way.
            self._from = datetime(2000, 1, 1)
        self._since = self._told_at

    def store(self, at: int, value: int) -> None:
        if at < 7:
            if not self._told:
                # Its seconds start over as they are written, whenever anybody next asks.
                self._told_at = self._now
            self._told[at] = value
        else:
            self.held[at] = value

    def follow(self, at: int) -> int:
        return at + 1 & 0x3F

    def read(self) -> int:
        self._set()
        return super().read()

    def fetch(self, at: int) -> int:
        if at > 6:
            return super().fetch(at)
        now, weekday = self._shown()
        hour = _packed(now.hour)
        if self._twelve:
            hour = 0x40 | (0x20 if now.hour >= 12 else 0) | _packed((now.hour + 11) % 12 + 1)
        return (
            _packed(now.second) | (0x80 if self._stopped else 0), _packed(now.minute), hour,
            weekday, _packed(now.day), _packed(now.month), _packed(now.year % 100),
        )[at]


class Ds3231(Ds1307):
    """A DS3231: the same clock with its crystal inside, going from the moment it has power, and
    a thermometer beside it. A bit says that it has been without power and has yet to be set.
    Its own beginning is the first of January 2000 too; with ``starts`` it is that instead."""

    def __init__(self, around: Around, goes: bool, starts: datetime | None = None) -> None:
        self._starts = starts
        super().__init__(around, goes)

    def start(self) -> dict[int, int]:
        super().start()
        self._stopped = False
        if self._starts is not None:
            self._from = self._starts.replace(microsecond=0)
            self._weekday = self._starts.isoweekday()  # as RTClib counts them
        return {0x0E: 0x1C, 0x0F: 0x88}

    def follow(self, at: int) -> int:
        return (at + 1) % 0x13

    def store(self, at: int, value: int) -> None:
        # Its clock has no bit to stop it by, and nobody writes to a thermometer.
        if at < 0x11:
            super().store(at, value & 0x7F if at == 0 else value)

    def fetch(self, at: int) -> int:
        if at not in (0x11, 0x12):
            return super().fetch(at)
        quarters = round(min(max(self.around.warm, -40.0), 85.0) * 4)
        return quarters >> 2 & 0xFF if at == 0x11 else (quarters & 3) << 6


def _packed(number: int) -> int:
    return number // 10 << 4 | number % 10


def _plain(packed: int) -> int:
    return (packed >> 4) * 10 + (packed & 15)


class Eeprom:
    """A 24LC256: two bytes say where, and a page of sixty-four is written round and round. It
    keeps what is in it without power."""

    def __init__(self, address: int, locked: bool) -> None:
        self.address = address
        self._locked = locked
        self.data = bytearray(b"\xff" * 32768)
        self._at = 0
        self._heard = 0

    def begin(self) -> None:
        self._heard = 0

    def write(self, value: int) -> None:
        self._heard += 1
        if self._heard == 1:
            self._at = (value & 0x7F) << 8 | self._at & 0xFF
        elif self._heard == 2:
            self._at = self._at & 0x7F00 | value
        elif not self._locked:
            self.data[self._at] = value
            self._at = self._at & ~63 | self._at + 1 & 63

    def read(self) -> int:
        value = self.data[self._at]
        self._at = self._at + 1 & 0x7FFF
        return value

    def forget(self) -> None:
        self._heard = 0


# ---------------------------------------------------------------------------
# The parts
# ---------------------------------------------------------------------------


def made_on_bus(
    part: PartView, device: TwoWire, controls: list[Control], *, pins: tuple[int, int, int, int],
    kind: str = "sensor", ohms: float | None = 1e4, most: float = 5.5, lowest: float = 2.7,
    idle: float = 1e-3, notes: Sequence[str] = (), more: Sequence[Element] = (),
    asleep: int | None = None, own_3v3: bool = False,
) -> PartModel:
    """A part of one chip on I2C. ``more`` is what else it does to the circuit, and ``asleep`` a
    pin its board holds up and that puts it to sleep, and out of mind, when it is held down. The
    ``ohms`` that hold its wires up go to its supply, or with ``own_3v3`` to its own regulator."""
    vcc, gnd, data, clock = pins
    for control in controls:
        control.apply(control.value)
    awake = Awake(*((vcc, gnd, lowest) if asleep is None else (asleep, gnd, 1.2)), device.forget)
    draws = Resistor(vcc, gnd, 5.0 / idle)

    def read(v: Volts) -> Reading:
        off = "unpowered" if asleep is None or v[vcc] - v[gnd] < lowest else "off"
        state = "" if awake.state[0] else off
        return Reading(v[vcc] - v[gnd], draws.currents(v)[0], state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vcc] - v[gnd], True, most)

    elements: list[Element] = [awake, draws, *more]
    if asleep is not None:
        elements.append(Resistor(vcc, asleep, 1e4))
    if ohms is not None:
        elements += held_by_its_own(vcc, gnd, data, clock, ohms) if own_3v3 else pulled_up(vcc, data, clock, ohms)
    return PartModel(
        kind, elements, read, controls, notes=["i2c-bytes", *notes], alarms=alarms,
        wants_volts=3.3 if most < 4 else 5.0, power=(vcc, gnd),
        bus=Bus(data, clock, device, lambda: awake.state[0],
                asleep is not None and asleep not in part.open_nodes),
        off_pin="" if asleep is None else name_of(part, "XSHUT", "SHDN", "RST", "RESET"),
    )


def warmth(part: PartView, around: Around) -> Control:
    cold, hot = TEMPERATURE_RANGE

    def apply(value: float) -> None:
        around.warm = cold + (hot - cold) * value

    return Control(part.ref, "temperature", (around.warm - cold) / (hot - cold), apply)


def damp_control(part: PartView, around: Around) -> Control:
    def apply(value: float) -> None:
        around.damp = 100 * value

    return Control(part.ref, "humidity", around.damp / 100, apply, which="RH")


def _press(part: PartView, around: Around) -> Control:
    low, high = PRESSURE_RANGE

    def apply(value: float) -> None:
        around.press = hectopascals(value)

    return Control(part.ref, "pressure", (around.press - low) / (high - low), apply, which="P")


def tilt_controls(part: PartView, around: Around) -> list[Control]:
    def across(value: float) -> None:
        around.across = tilt_degrees(value)

    def along(value: float) -> None:
        around.along = tilt_degrees(value)

    return [Control(part.ref, "tilt", 0.5, across, which="X"),
            Control(part.ref, "tilt", 0.5, along, which="Y")]


def _lit(part: PartView, around: Around) -> Control:
    def apply(value: float) -> None:
        around.light = light_lux(value)

    return Control(part.ref, "light", 0.5, apply)


def i2c_part(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a sensor, a clock or a memory on I2C, or None for anything else."""
    text = part.text.removeprefix("ADAFRUIT")
    around = Around()
    pins = bus_pins(part)

    def high(*names: str) -> bool:
        node = node_of(part, *names)
        return pins is not None and node == pins[0]

    def low(*names: str) -> bool:
        node = node_of(part, *names)
        return pins is not None and node == pins[1]

    if (bosch := re.match(r"(GY)?BM([EP])280", text)) is not None:
        if pins is None:
            return Unmodelled("pins-unnamed")
        select = node_of(part, "CS", "CSB")
        if select is not None and select not in part.open_nodes and select != pins[0]:
            return Unmodelled("wired-for-spi")
        damp = bosch[2] == "E"
        # The bare modules are the chip and nothing else, 3.6 V at most. The one with four pins
        # and a VIN has a regulator and takes 5 V; it brings CSB and SDO out to nobody.
        fed = select is None and "VIN" in part.names.values()
        own = part.text.startswith("ADAFRUIT")
        # Adafruit holds SDO up on its boards, and the bare modules hold it down.
        address = (0x76 if low("SDO") else 0x77) if own else 0x77 if high("SDO") else 0x76
        controls = [warmth(part, around), _press(part, around)]
        if damp:
            controls.append(damp_control(part, around))
        return made_on_bus(part, Bosch(address, around, damp), controls, pins=pins,
                     most=5.5 if own or fed else 3.6, lowest=2.7 if own or fed else 1.8)
    if re.match(r"(GY521|MPU60[05]0)", text):
        if pins is None:
            return Unmodelled("pins-unnamed")
        # The board's schematic: 4.7 kilohms from each wire to what its 3.3 V regulator makes.
        return made_on_bus(part, Mpu6050(0x69 if high("AD0") else 0x68, around),
                     [*tilt_controls(part, around), warmth(part, around)], pins=pins,
                     idle=4e-3, notes=["stands-still"], ohms=4.7e3, own_3v3=True)
    if re.match(r"(GY)?SHT3[015]", text):
        if pins is None:
            return Unmodelled("pins-unnamed")
        return made_on_bus(part, Sht31(0x45 if high("ADR", "AD", "ADDR") else 0x44, around),
                     [warmth(part, around), damp_control(part, around)], pins=pins)
    if re.match(r"AHT[12]\d", text):
        if pins is None:
            return Unmodelled("pins-unnamed")
        return made_on_bus(part, Aht20(0x38, around),
                     [warmth(part, around), damp_control(part, around)], pins=pins)
    if re.match(r"(GY302|(GY)?BH1750)", text):
        if pins is None:
            return Unmodelled("pins-unnamed")
        return made_on_bus(part, Bh1750(0x5C if high("ADDR", "ADD") else 0x23, around),
                     [_lit(part, around)], pins=pins)
    if re.match(r"DS3231", text):
        if pins is None:
            return Unmodelled("pins-unnamed")
        return made_on_bus(part, Ds3231(around, goes=True, starts=part.starts), [warmth(part, around)],
                     pins=pins, kind="logic", lowest=2.3,
                     notes=["clock-goes" if part.starts is None else "clock-now"])
    if re.match(r"(DS1307|TINYRTC)", text):
        if pins is None:
            return Unmodelled("pins-unnamed")
        crystal = {node_of(part, "X1"), node_of(part, "X2")}
        goes = None in crystal or not crystal & part.open_nodes
        board = None in crystal
        return made_on_bus(part, Ds1307(around, goes), [], pins=pins, kind="logic",
                     ohms=3.3e3 if board else None,
                     lowest=4.0, notes=["clock-from-zero" if goes else "clock-no-crystal"])
    if re.match(r"(AT)?24L?[CF]?C?256", text):
        if pins is None:
            return Unmodelled("pins-unnamed")
        address = 0x50 | sum(1 << k for k in range(3) if high(f"A{k}"))
        return made_on_bus(part, Eeprom(address, high("WP")), [], pins=pins, kind="logic", ohms=None,
                     lowest=2.5, notes=["memory-empty"])
    return None


__all__ = [
    "MOST_TILT", "PRESSURE_RANGE", "Aht20", "Around", "Bh1750", "Bosch", "Commands", "Ds1307", "Ds3231",
    "Eeprom", "Mpu6050", "Registers", "Sht31", "damp_control", "hectopascals", "i2c_part", "made_on_bus",
    "sensirion_crc", "tilt_controls", "tilt_degrees", "warmth",
]
