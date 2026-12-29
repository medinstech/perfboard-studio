"""What gives a program more pins, or volts for numbers: the PCF8574, MCP23008 and MCP23017
expanders, the MCP3008, MCP3208, ADS1115 and INA219 that measure the circuit, the MCP4725 that sets
a voltage and the MCP41010 that sets a resistance, and the PCA9685 that keeps sixteen servos or
lamps going.

Those on I2C hear whole bytes, as in ``simbus``; what they do to the circuit, and what they read
off it, happens once the circuit has got to the end of the byte. The MCP3008, the MCP3208 and the
MCP41010 hear the edges of their three wires.

Hangs off ``simbus``, ``simi2c`` and ``simparts``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace

from .simbus import OnPins
from .simi2c import Around, Registers, made_on_bus
from .simparts import (
    SERVO_MS,
    Alarm,
    Awake,
    Bus,
    PartModel,
    PartView,
    Powered,
    Reading,
    Unmodelled,
    Volts,
    bus_pins,
    name_of,
    node_of,
    pulled_up,
    supply_alarms,
)
from .simsolver import Discrete, Element, Resistor


class Port(Powered):
    """The pins of an expander: each led to its supply and to its ground by as much as ``ways``
    says, and heard as high or low. With a reset pin, that has to be high for any of it."""

    def __init__(
        self, vdd: int, vss: int, pins: Sequence[int], reset: int | None, *,
        levels: tuple[float, float], lowest: float, forget: Callable[[], None],
    ) -> None:
        inputs = (*pins, reset) if reset is not None else tuple(pins)
        super().__init__(
            vdd, vss, inputs, (), logic=lambda memory, _x: memory, drive=lambda _m, _x: (),
            memory=0, lowest=lowest, ohms=lambda _volts: 1.0, levels=levels,
        )
        self.count = len(pins)
        self.ways: list[tuple[float, float]] = [(0.0, 0.0)] * self.count
        self._has_reset = reset is not None
        self._forget = forget
        self._was = False

    @property
    def awake(self) -> bool:
        alive, levels, _, _ = self.state
        return alive and (not self._has_reset or levels[-1])

    def heard(self) -> int:
        """Its pins as a number, the first in the lowest bit."""
        return sum(high << k for k, high in enumerate(self.state[1][:self.count]))

    def accepted(self, v: Volts) -> None:
        super().accepted(v)
        if self._was and not self.awake:
            self._forget()
        self._was = self.awake

    def _links(self) -> Iterator[tuple[int, int, float]]:
        if self.awake:
            for k, (up, down) in enumerate(self.ways, 2):
                if up:
                    yield k, 0, up
                if down:
                    yield k, 1, down

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        s, count = self._s, len(self.nodes)
        for i, j, g in self._links():
            a[s[i * count + i]] += g
            a[s[j * count + j]] += g
            a[s[i * count + j]] -= g
            a[s[j * count + i]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        for i, j, g in self._links():
            amps = g * (v[self.nodes[i]] - v[self.nodes[j]])
            out[i] += amps
            out[j] -= amps
        return tuple(out)


class Pcf8574(OnPins):
    """Eight pins that are never quite one thing or the other: high is a hundred microamps and
    low a real pull, so a pin written high is also the one that can be read."""

    _HIGH = (1 / 5e4, 0.0)
    _LOW = (0.0, 1 / 40.0)

    def __init__(self, address: int) -> None:
        self.address = address
        self.port: Port | None = None
        self.latch = 0xFF
        self._done = 0xFF

    def forget(self) -> None:
        self.latch = self._done = 0xFF
        self._show()

    def _show(self) -> None:
        if self.port is not None:
            self.port.ways = [
                self._HIGH if self.latch >> k & 1 else self._LOW for k in range(self.port.count)
            ]

    def begin(self) -> None:
        """Every byte stands by itself."""

    def write(self, value: int) -> None:
        self.latch = value

    def act(self) -> Callable[[], None] | None:
        if self.latch == self._done:
            return None
        self._done = self.latch
        return self._show

    def read(self) -> int:
        return self.port.heard() if self.port is not None else 0xFF


#: The registers of an MCP23008, in their order, an MCP23017 having each twice, A then B: which way,
#: turned over, how it is laid out, pull-up, what the pins are at, and what they were last told.
_IODIR, _IPOL, _IOCON, _GPPU, _INTF, _INTCAP, _GPIO, _OLAT = 0, 1, 5, 6, 7, 8, 9, 10


class Mcp23017(Registers, OnPins):
    """Pins that are each an input, with a pull-up of 100k or without, or an output: sixteen of them,
    in two halves, or the eight of an MCP23008."""

    def __init__(self, address: int, halves: int = 2) -> None:
        self.port: Port | None = None
        self.halves = halves
        self._told = False
        super().__init__(address, Around())

    def start(self) -> dict[int, int]:
        return {_IODIR * self.halves + half: 0xFF for half in range(self.halves)}

    def forget(self) -> None:
        super().forget()
        self._told = False
        self._show()

    def follow(self, at: int) -> int:
        if self.held.get(_IOCON * self.halves, 0) & 0x20:
            return at ^ (self.halves - 1)
        return (at + 1) % (11 * self.halves)

    def store(self, at: int, value: int) -> None:
        which, half = divmod(at, self.halves)
        if which > _OLAT or which in (_INTF, _INTCAP):
            return
        if which == _IOCON:
            # The one that lays the registers out another way is not followed: no library's.
            for each in range(self.halves):
                self.held[_IOCON * self.halves + each] = value & 0x7E
            return
        self.held[(_OLAT if which == _GPIO else which) * self.halves + half] = value
        self._told = True

    def fetch(self, at: int) -> int:
        which, half = divmod(at, self.halves)
        if which != _GPIO:
            return super().fetch(at)
        heard = self.port.heard() if self.port is not None else 0
        return (heard >> 8 * half & 0xFF) ^ self.held.get(_IPOL * self.halves + half, 0)

    def _way(self, k: int) -> tuple[float, float]:
        half, bit = k >> 3, k & 7

        def told(which: int) -> int:
            return self.held.get(which * self.halves + half, 0) >> bit & 1

        if told(_IODIR):
            return (1e-5 if told(_GPPU) else 0.0, 0.0)
        high = told(_OLAT)
        return (1 / 50.0, 0.0) if high else (0.0, 1 / 40.0)

    def _show(self) -> None:
        if self.port is not None:
            self.port.ways = [self._way(k) for k in range(8 * self.halves)]

    def act(self) -> Callable[[], None] | None:
        if not self._told:
            return None
        self._told = False
        return self._show


def _expander(
    part: PartView, device: Pcf8574 | Mcp23017, names: Sequence[str], reset: int | None, *,
    levels: tuple[float, float], lowest: float, inputs: Sequence[str], ohms: float | None,
) -> PartModel | Unmodelled:
    pins = bus_pins(part)
    nodes = [node_of(part, name) for name in names]
    legs = [node for node in nodes if node is not None]
    if pins is None or len(legs) < len(names):
        return Unmodelled("pins-unnamed")
    vdd, vss, data, clock = pins
    port = device.port = Port(
        vdd, vss, legs, reset, levels=levels, lowest=lowest, forget=device.forget
    )
    device.forget()

    def read(v: Volts) -> Reading:
        state = "" if port.awake else "in-reset" if port.state[0] else "unpowered"
        return Reading(v[vdd] - v[vss], -port.currents(v)[1], state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vdd] - v[vss], port.state[0], 5.5)

    elements: list[Element] = [port, Resistor(vdd, vss, 5e4)]
    if ohms is not None:
        elements += pulled_up(vdd, data, clock, ohms)
    interrupt = [node_of(part, name) for name in ("INT", "INTA", "INTB")]
    notes = ["i2c-bytes"]
    if any(node is not None and node not in part.open_nodes for node in interrupt):
        notes.append("no-interrupt-pin")
    return PartModel(
        "logic", elements, read, notes=notes, alarms=alarms, wants_volts=5.0, power=(vdd, vss),
        inputs=[(pin, part.nodes[pin]) for pin, name in part.names.items() if name in inputs],
        bus=Bus(data, clock, device, lambda: port.awake), off_pin=name_of(part, "RESET", "RST"),
    )


# ---------------------------------------------------------------------------
# What measures
# ---------------------------------------------------------------------------


class Eyes(Awake):
    """The part of a chip that knows whether it has power, and what is on the pins it measures,
    in volts over its ground."""

    def __init__(
        self, vdd: int, vss: int, pins: Sequence[int], lowest: float, forget: Callable[[], None],
    ) -> None:
        super().__init__(vdd, vss, lowest, forget)
        self._pins = (vdd, *pins)
        self.supply = 0.0
        self.volts = [0.0] * len(pins)

    def accepted(self, v: Volts) -> None:
        super().accepted(v)
        ground = v[self.nodes[1]]
        self.supply, *self.volts = (v[node] - ground for node in self._pins)


class Words(OnPins):
    """A chip whose first byte says where, and whose registers are of two bytes each."""

    def __init__(self, address: int) -> None:
        self.address = address
        self.eyes: Eyes | None = None
        self.forget()

    def forget(self) -> None:
        self.held = dict(self.start())
        self._said: list[int] = []
        self._at = 0
        self._low: int | None = None

    def start(self) -> dict[int, int]:
        return {}

    def begin(self) -> None:
        self._said = []
        self._low = None

    def act(self) -> None:
        """Nothing it is told moves anything."""

    def write(self, value: int) -> None:
        self._said.append(value)
        if len(self._said) == 1:
            self._at = value
        elif len(self._said) == 3:
            self.store(self._at, self._said[1] << 8 | value)

    def read(self) -> int:
        if self._low is None:
            word = self.fetch(self._at) & 0xFFFF
            self._low = word & 0xFF
            return word >> 8
        low, self._low = self._low, None
        return low

    def store(self, at: int, value: int) -> None:
        self.held[at] = value

    def fetch(self, at: int) -> int:
        return self.held.get(at, 0)

    def on(self, pin: int) -> float:
        """What is on one of the pins it measures, within what its supply lets it see."""
        if self.eyes is None:
            return 0.0
        return min(max(self.eyes.volts[pin], -0.3), self.eyes.supply + 0.3)


class Ads1115(Words):
    """Four inputs, one after another or two against each other, in sixteen bits, or an
    ADS1015's twelve."""

    _FULL = (6.144, 4.096, 2.048, 1.024, 0.512, 0.256, 0.256, 0.256)
    _PAIRS = ((0, 1), (0, 3), (1, 3), (2, 3))

    def __init__(self, address: int, bits: int) -> None:
        self._drop = 16 - bits
        super().__init__(address)

    def start(self) -> dict[int, int]:
        self._asked = False
        return {1: 0x8583, 2: 0x8000, 3: 0x7FFF}

    def store(self, at: int, value: int) -> None:
        if at == 1:
            # Asked for one, or told to go on: it is there by the time anybody looks.
            self._asked = self._asked or bool(value & 0x8000) or not value & 0x100
            value |= 0x8000
        if 1 <= at <= 3:
            self.held[at] = value

    def fetch(self, at: int) -> int:
        how = self.held[1]
        if at == 0 and self._asked:
            self._asked = not how & 0x100
            which = how >> 12 & 7
            if which >= 4:
                volts = self.on(which - 4)
            else:
                one, other = self._PAIRS[which]
                volts = self.on(one) - self.on(other)
            code = round(volts / self._FULL[how >> 9 & 7] * 32768)
            code = min(max(code, -32768), 32767)
            self.held[0] = (code >> self._drop << self._drop) & 0xFFFF
        return super().fetch(at)


class Ina219(Words):
    """What goes through its shunt, and what is left on the far side of it. Its pins are VIN+
    and VIN-."""

    def start(self) -> dict[int, int]:
        return {0: 0x399F}

    def store(self, at: int, value: int) -> None:
        if at == 0 and value & 0x8000:
            self.held = dict(self.start())
        elif at in (0, 5):
            self.held[at] = value

    def fetch(self, at: int) -> int:
        if self.eyes is None or not 1 <= at <= 4:
            return super().fetch(at)
        plus, minus = self.eyes.volts
        most = 4000 << (self.held[0] >> 11 & 3)
        shunt = min(max(round((plus - minus) / 1e-5), -most), most)
        bus = min(max(int(minus / 4e-3), 0), 8000 if self.held[0] & 0x2000 else 4000)
        amps = min(max(shunt * (self.held.get(5, 0) & 0xFFFE) // 4096, -32768), 32767)
        return (shunt, bus << 3 | 2, abs(amps) * bus // 5000, amps)[at - 1]


def _measures(
    part: PartView, device: Words, eyes: Eyes, extra: list[Element], *, most: float,
    kind: str = "sensor", limit: tuple[int, float] | None = None, ohms: float | None = 1e4,
    notes: Sequence[str] = (),
) -> PartModel:
    pins = bus_pins(part)
    assert pins is not None
    vdd, vss, data, clock = pins
    device.eyes = eyes

    def read(v: Volts) -> Reading:
        return Reading(v[vdd] - v[vss], (v[vdd] - v[vss]) / 5e3,
                       "" if eyes.state[0] else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vdd] - v[vss], True, most)
        if limit is not None:
            node, volts = limit
            yield from supply_alarms(v[node] - v[vss], True, volts)

    elements: list[Element] = [eyes, Resistor(vdd, vss, 5e3), *extra]
    if ohms is not None:
        elements += pulled_up(vdd, data, clock, ohms)
    return PartModel(
        kind, elements, read, notes=["i2c-bytes", *notes], alarms=alarms, wants_volts=5.0,
        power=(vdd, vss), bus=Bus(data, clock, device, lambda: eyes.state[0]),
    )


def _ads1115(part: PartView) -> PartModel | Unmodelled:
    pins, inputs = bus_pins(part), [node_of(part, f"A{k}", f"AIN{k}") for k in range(4)]
    legs = [node for node in inputs if node is not None]
    if pins is None or len(legs) < 4:
        return Unmodelled("pins-unnamed")
    chosen = node_of(part, "ADDR", "ADR")
    # Its address is what ADDR is tied to: ground, its supply, SDA or SCL.
    order = (pins[1], pins[0], pins[2], pins[3])
    address = 0x48 + (order.index(chosen) if chosen in order else 0)
    device = Ads1115(address, 12 if "1015" in part.text else 16)
    eyes = Eyes(pins[0], pins[1], legs, 2.0, device.forget)
    extra: list[Element] = [Resistor(leg, pins[1], 1e7) for leg in legs]
    # An analog supply and ground of its own is the same one, through a ferrite bead.
    for name, rail in (("AVDD", pins[0]), ("AGND", pins[1])):
        if (own := node_of(part, name)) is not None and own != rail:
            extra.append(Resistor(own, rail, 0.5))
    return _measures(part, device, eyes, extra, most=5.5)


def _ina219(part: PartView) -> PartModel | Unmodelled:
    pins = bus_pins(part)
    plus = node_of(part, "VIN+", "IN+", "V+")
    minus = node_of(part, "VIN-", "IN-", "V-")
    if pins is None or plus is None or minus is None:
        return Unmodelled("pins-unnamed")
    device = Ina219(0x40)
    eyes = Eyes(pins[0], pins[1], (plus, minus), 3.0, device.forget)
    made = _measures(part, device, eyes, [Resistor(plus, minus, 0.1)], most=5.5,
                     limit=(plus, 26.0))
    made.shunt = (plus, minus)
    return made


# ---------------------------------------------------------------------------
# What sets a voltage
# ---------------------------------------------------------------------------


class Follower(Awake):
    """An output held at a part of the supply, through a few ohms."""

    def __init__(
        self, vdd: int, vss: int, out: int, lowest: float, forget: Callable[[], None],
    ) -> None:
        super().__init__(vdd, vss, lowest, forget)
        self.nodes = (vdd, vss, out)
        self.part = 0.0
        self.on = True

    def _weights(self) -> tuple[float, float, float]:
        """What the current into the output is made of, by node."""
        if not self.state[0]:
            return 0.0, 0.0, 0.0
        g = 1 / 5.0 if self.on else 1 / 1e5
        share = self.part if self.on else 0.0
        return -g * share, -g * (1 - share), g

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        s = self._s
        for j, g in enumerate(self._weights()):
            a[s[6 + j]] += g
            # What it gives comes out of its supply, and what it takes goes to its ground.
            a[s[(0 if self._gives else 3) + j]] -= g

    _gives = True

    def accepted(self, v: Volts) -> None:
        super().accepted(v)
        self._gives = self._into(v) <= 0

    def _into(self, v: Volts) -> float:
        return sum(g * v[node] for g, node in zip(self._weights(), self.nodes, strict=True))

    def currents(self, v: Volts) -> tuple[float, ...]:
        amps = self._into(v)
        return (-amps, 0.0, amps) if self._gives else (0.0, -amps, amps)


class Mcp4725(OnPins):
    """A twelve-bit number held as a voltage. A new one starts in the middle."""

    def __init__(self, address: int) -> None:
        self.address = address
        self.out: Follower | None = None
        self.value = self.kept = 0x800
        self.off = 0
        self._said: list[int] = []
        self._new = False

    def forget(self) -> None:
        self.value, self.off, self._new = self.kept, 0, False
        self._show()

    def begin(self) -> None:
        self._said = []
        self._at = 0

    def write(self, value: int) -> None:
        self._said.append(value)
        first = self._said[0]
        if first >> 6 == 0:
            if len(self._said) == 2:
                self._set(first >> 4 & 3, (first & 15) << 8 | value)
                self._said = []
        elif len(self._said) == 3:
            self._set(first >> 1 & 3, self._said[1] << 4 | value >> 4)
            if first >> 5 == 3:
                self.kept = self.value
            self._said = [first]

    def _set(self, off: int, value: int) -> None:
        self.off, self.value, self._new = off, value, True

    def _show(self) -> None:
        if self.out is not None:
            self.out.part, self.out.on = self.value / 4096, not self.off

    def act(self) -> Callable[[], None] | None:
        if not self._new:
            return None
        self._new = False
        return self._show

    def read(self) -> int:
        answer = (0xC0 | self.off << 1, self.value >> 4, (self.value & 15) << 4,
                  self.kept >> 8, self.kept & 0xFF)
        self._at += 1
        return answer[(self._at - 1) % 5]


def _mcp4725(part: PartView) -> PartModel | Unmodelled:
    pins, out = bus_pins(part), node_of(part, "VOUT", "OUT")
    if pins is None or out is None:
        return Unmodelled("pins-unnamed")
    vdd, vss, data, clock = pins
    # The bare modules sell with an A0 chip, at 0x60, and Adafruit's with an A1, at 0x62.
    device = Mcp4725((0x60 if "0X60" in part.text else 0x62) | (node_of(part, "A0") == vdd))
    out_stage = device.out = Follower(vdd, vss, out, 2.7, device.forget)
    device.forget()

    def read(v: Volts) -> Reading:
        return Reading(v[out] - v[vss], -out_stage.currents(v)[2],
                       "" if out_stage.state[0] else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vdd] - v[vss], True, 5.5)

    return PartModel(
        "logic", [out_stage, Resistor(vdd, vss, 2e4), *pulled_up(vdd, data, clock, 1e4)], read,
        notes=["i2c-bytes"], alarms=alarms, wants_volts=5.0, power=(vdd, vss),
        bus=Bus(data, clock, device, lambda: out_stage.state[0]),
    )


# ---------------------------------------------------------------------------
# The MCP3008 and the MCP3208
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Asked:
    alive: bool = False
    #: CS, CLK and DIN, high or low.
    levels: tuple[bool, bool, bool] = (True, False, False)
    #: Clock edges up since CS fell and the start bit came, the start bit's own among them.
    count: int = 0
    #: The four bits that say which input, or which two.
    which: int = 0
    value: int = 0
    out: bool | None = None


class Mcp3008(Discrete):
    """Ten bits of one of eight inputs, or the twelve of an MCP3208. A start bit, four that say
    which, and the answer comes out from the second falling edge after them, its highest bit first."""

    state: _Asked

    def __init__(self, nodes: Sequence[int], inputs: Sequence[int], bits: int = 10) -> None:
        """``nodes`` are VDD, VREF, ground, CS, CLK, DIN and DOUT."""
        self._bits = bits
        self.nodes = (*nodes, *inputs)
        self._inputs = tuple(inputs)
        self.state = _Asked()

    def _levels(self, v: Volts) -> list[float]:
        ground = v[self.nodes[2]]
        span = v[self.nodes[0]] - ground
        return [
            v[node] - ground - span * (0.3 if high else 0.7)
            for node, high in zip(self.nodes[3:6], self.state.levels, strict=True)
        ]

    def _span(self, v: Volts) -> float:
        return v[self.nodes[0]] - v[self.nodes[2]] - (2.55 if self.state.alive else 2.7)

    def _measured(self, which: int, v: Volts) -> int:
        """The inputs against the reference; without the first bit, one against its neighbour."""
        k = which & 7
        volts = v[self._inputs[k]] if k < len(self._inputs) else v[self.nodes[2]]
        other = self.nodes[2] if which & 8 else self._inputs[min(k ^ 1, len(self._inputs) - 1)]
        full = max(v[self.nodes[1]] - v[self.nodes[2]], 1e-3)
        steps = 1 << self._bits
        return min(max(int((volts - v[other]) / full * steps), 0), steps - 1)

    def next_state(self, v: Volts) -> _Asked:
        was = self.state
        if self._span(v) <= 0:
            return _Asked()
        levels = tuple(over > 0 for over in self._levels(v))
        select, clock, data = levels
        if not was.alive:
            return _Asked(True, (select, clock, data))
        if levels == was.levels:
            return was
        now = replace(was, levels=(select, clock, data))
        if select:
            return replace(now, count=0, which=0, out=None)
        if clock and not was.levels[1]:
            if was.count == 0:
                return replace(now, count=int(data))
            count = was.count + 1
            which = was.which << 1 | data if count <= 5 else was.which
            return replace(now, count=count, which=which)
        if not clock and was.levels[1] and was.count >= 6:
            if was.count == 6:
                return replace(now, value=self._measured(was.which, v), out=False)
            # Highest first down to the lowest, back up again if it is still clocked, then low.
            at = was.count - 7
            top = self._bits - 1
            bit = top - at if at <= top else at - top
            return replace(now, out=bool(was.value >> bit & 1) if bit <= top else False)
        return now

    def margins(self, v: Volts) -> Sequence[float]:
        return (self._span(v), *self._levels(v))

    def _link(self) -> tuple[int, float] | None:
        out = self.state.out
        return None if out is None else (0 if out else 2, 1 / 150.0)

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        if (link := self._link()) is None:
            return
        rail, g = link
        s, count = self._s, len(self.nodes)
        a[s[6 * count + 6]] += g
        a[s[rail * count + rail]] += g
        a[s[6 * count + rail]] -= g
        a[s[rail * count + 6]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        if (link := self._link()) is not None:
            rail, g = link
            out[6] = g * (v[self.nodes[6]] - v[self.nodes[rail]])
            out[rail] = -out[6]
        return tuple(out)


def _mcp3008(part: PartView) -> PartModel | Unmodelled:
    wanted = (("VDD",), ("VREF",), ("DGND", "AGND", "VSS"), ("CS/SHDN", "CS"), ("CLK",),
              ("DIN",), ("DOUT",))
    found = [node_of(part, *names) for names in wanted]
    nodes = [node for node in found if node is not None]
    inputs = [node for k in range(8) if (node := node_of(part, f"CH{k}")) is not None]
    if len(nodes) < len(wanted) or len(inputs) < 4:
        return Unmodelled("pins-unnamed")
    chip = Mcp3008(nodes, inputs, 12 if "MCP32" in part.text else 10)
    vdd, reference, vss = nodes[:3]
    elements: list[Element] = [chip, Resistor(vdd, vss, 1.2e4), Resistor(reference, vss, 5e4)]
    elements += [Resistor(node, vss, 1e9) for node in inputs]

    def read(v: Volts) -> Reading:
        return Reading(v[vdd] - v[vss], (v[vdd] - v[vss]) / 1.2e4,
                       "" if chip.state.alive else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vdd] - v[vss], True, 5.5)

    return PartModel(
        "logic", elements, read, alarms=alarms, wants_volts=5.0, power=(vdd, vss),
        inputs=[(pin, part.nodes[pin]) for pin, name in part.names.items()
                if name in ("CS/SHDN", "CS", "CLK", "DIN", "VREF")],
    )


# ---------------------------------------------------------------------------
# The MCP41010
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Set:
    alive: bool = False
    #: CS, SCK and SI, high or low.
    levels: tuple[bool, bool, bool] = (True, False, False)
    #: The bits that came since CS fell, and how many: the last sixteen of them.
    came: int = 0
    count: int = 0
    #: Where the wiper stands, 0 at B to 255, and whether the A end is let go of.
    at: int = 0x80
    off: bool = False


class Mcp41010(Discrete):
    """A row of 256 resistors with a wiper a program sets: a byte that says what to do and one that
    says where to, done as CS goes up. It starts in the middle."""

    state: _Set

    def __init__(self, nodes: Sequence[int], ohms: float) -> None:
        """``nodes`` are VDD, ground, CS, SCK, SI, A, B, the wiper's and the one inside it is on."""
        self.nodes = tuple(nodes)
        self._ohms = ohms
        self.state = _Set()

    def _levels(self, v: Volts) -> list[float]:
        ground = v[self.nodes[1]]
        span = v[self.nodes[0]] - ground
        return [
            v[node] - ground - span * (0.3 if high else 0.7)
            for node, high in zip(self.nodes[2:5], self.state.levels, strict=True)
        ]

    def _span(self, v: Volts) -> float:
        return v[self.nodes[0]] - v[self.nodes[1]] - (2.4 if self.state.alive else 2.7)

    def next_state(self, v: Volts) -> _Set:
        was = self.state
        if self._span(v) <= 0:
            return _Set()
        select, clock, data = (over > 0 for over in self._levels(v))
        if not was.alive:
            return _Set(True, (select, clock, data))
        if (select, clock, data) == was.levels:
            return was
        now = replace(was, levels=(select, clock, data))
        if select:
            # Only whole sixteens are taken, and only a word for its one resistor.
            if not was.levels[0] and was.count and was.count % 16 == 0 and was.came >> 8 & 1:
                what = was.came >> 12 & 3
                if what == 1:
                    now = replace(now, at=was.came & 0xFF, off=False)
                elif what == 2:
                    now = replace(now, off=True)
            return replace(now, came=0, count=0)
        if clock and not was.levels[1]:
            return replace(now, came=(was.came << 1 | data) & 0xFFFF, count=was.count + 1)
        return now

    def margins(self, v: Volts) -> Sequence[float]:
        return (self._span(v), *self._levels(v))

    def _links(self) -> Iterator[tuple[int, int, float]]:
        below = self._ohms * self.state.at / 256
        if not self.state.off:
            yield 5, 8, 1 / (self._ohms - below)
        yield 6, 8, 1 / max(0.0 if self.state.off else below, 0.1)
        yield 7, 8, 1 / 52.0

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        s, count = self._s, len(self.nodes)
        for i, j, g in self._links():
            a[s[i * count + i]] += g
            a[s[j * count + j]] += g
            a[s[i * count + j]] -= g
            a[s[j * count + i]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        for i, j, g in self._links():
            amps = g * (v[self.nodes[i]] - v[self.nodes[j]])
            out[i] += amps
            out[j] -= amps
        return tuple(out)


def _set_resistance(part: PartView, ohms: float) -> PartModel | Unmodelled:
    wanted = ("VDD", "VSS", "CS", "SCK", "SI", "PA0", "PB0", "PW0")
    nodes = [node for name in wanted if (node := node_of(part, name)) is not None]
    if len(nodes) < len(wanted):
        return Unmodelled("pins-unnamed")
    chip = Mcp41010([*nodes, part.inner()], ohms)
    vdd, vss, wiper = nodes[0], nodes[1], nodes[7]

    def read(v: Volts) -> Reading:
        return Reading(v[wiper] - v[vss], chip.currents(v)[7], "" if chip.state.alive else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vdd] - v[vss], True, 5.5)
        if (amps := abs(chip.currents(v)[7])) > 1.05e-3:
            yield "over-current", {"amps": amps, "limit": 1e-3}

    return PartModel(
        "logic", [chip, Resistor(vdd, vss, 2e4)], read, alarms=alarms, wants_volts=5.0, power=(vdd, vss),
        inputs=[(pin, part.nodes[pin]) for pin, name in part.names.items() if name in ("CS", "SCK", "SI")],
    )


# ---------------------------------------------------------------------------
# The PCA9685
# ---------------------------------------------------------------------------


class Pca9685(Registers):
    """Sixteen outputs, each up from one count of 4096 to another, over and over. By NXP's
    datasheet: it wakes asleep with every output off, and its speed can be set only asleep."""

    def start(self) -> dict[int, int]:
        return {0: 0x11, 1: 0x04, 0xFE: 0x1E, **{at: 0x10 for at in range(9, 0x46, 4)}}

    def follow(self, at: int) -> int:
        if not self.held[0] & 0x20:
            return at
        return 0 if at in (0x45, 0xFE) else at + 1 & 0xFF

    def store(self, at: int, value: int) -> None:
        if at == 0xFE and not self.held[0] & 0x10:
            return
        if 0xFA <= at <= 0xFD:
            for channel in range(16):
                self.held[at - 0xFA + 6 + 4 * channel] = value
            return
        # The first bit of the first is a button: it starts the outputs again.
        self.held[at] = value & 0x7F if at == 0 else value

    @property
    def hertz(self) -> float:
        return 25e6 / 4096 / (max(self.held[0xFE], 3) + 1)

    def channels(self) -> tuple[tuple[int, float | None, float], ...]:
        """The outputs that are on: which, how far a servo there is turned, how much it is up."""
        if self.held[0] & 0x10:
            return ()
        out: list[tuple[int, float | None, float]] = []
        for channel in range(16):
            on, off = (self.fetch(at) | self.fetch(at + 1) << 8
                       for at in (6 + 4 * channel, 8 + 4 * channel))
            up = 0 if off & 0x1000 else 4096 if on & 0x1000 else (off - on) % 4096
            if up:
                ms = 1e3 * up / 4096 / self.hertz
                low, high = SERVO_MS
                servo = 35 <= self.hertz <= 70 and 0.3 <= ms <= 3.0
                turned = 180 * min(max((ms - low) / (high - low), 0.0), 1.0)
                out.append((channel, turned if servo else None, up / 4096))
        return tuple(out)


def _servo_driver(part: PartView) -> PartModel | Unmodelled:
    """A PCA9685 on its board, by the header at its end. What it drives is on headers of the
    board's own, and so is a screw terminal for their power, which V+ is joined to."""
    pins, servos, off = bus_pins(part), node_of(part, "V+"), node_of(part, "OE")
    if pins is None or servos is None:
        return Unmodelled("pins-unnamed")
    vcc, gnd = pins[:2]
    device = Pca9685(0x40, Around())
    more = [] if off is None else [Resistor(off, gnd, 1e4)]
    made = made_on_bus(part, device, [], pins=pins, kind="driver", idle=6e-3, lowest=2.3,
                       notes=["servo-channels"], more=more)
    usual, said = made.read, made.alarms

    def channels(v: Volts) -> tuple[tuple[int, float | None, float], ...]:
        if off is not None and v[off] - v[gnd] > (v[vcc] - v[gnd]) / 2:
            return ()
        return device.channels()

    def read(v: Volts) -> Reading:
        now = usual(v)
        if now.state:
            return now
        there = channels(v)
        return replace(now, state="running" if there else "off", channels=there)

    def alarms(v: Volts, watts: float) -> Iterator[Alarm]:
        if said is not None:
            yield from said(v, watts)
        volts = v[servos] - v[gnd]
        yield from supply_alarms(volts, True, 6.0)
        if servos not in part.open_nodes and volts < 4.0 and any(
                turned is not None for _, turned, _ in read(v).channels):
            yield "servos-unpowered", {"volts": max(volts, 0.0)}

    assert made.bus is not None
    return replace(made, read=read, alarms=alarms, bus=replace(made.bus, also=0x70))


class Tca9548:
    """Eight channels of I2C, joined to its own wires by the bits of its one register: the last byte
    it was told. By TI's datasheet none of them is after a reset."""

    def __init__(self, address: int) -> None:
        self.address = address
        self.forget()

    def forget(self) -> None:
        self.chosen = 0

    def begin(self) -> None:
        pass

    def write(self, value: int) -> None:
        self.chosen = value

    def read(self) -> int:
        return self.chosen


def _multiplexer(part: PartView, address: int) -> PartModel | Unmodelled:
    pins = bus_pins(part)
    pairs = [(node_of(part, f"SD{k}"), node_of(part, f"SC{k}")) for k in range(8)]
    if pins is None:
        return Unmodelled("pins-unnamed")
    vdd, vss, data, clock = pins
    device = Tca9548(address)
    reset = node_of(part, "RST", "RESET")
    port = Port(vdd, vss, (), reset, levels=(0.3, 0.7), lowest=1.65, forget=device.forget)

    def read(v: Volts) -> Reading:
        state = "" if port.awake else "in-reset" if port.state[0] else "unpowered"
        return Reading(v[vdd] - v[vss], None, state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vdd] - v[vss], port.state[0], 5.5)

    def joined(k: int) -> Callable[[], bool]:
        return lambda: port.awake and bool(device.chosen >> k & 1)

    held_up = [Resistor(vdd, reset, 1e4)] if reset is not None else []
    return PartModel(
        "logic", [port, Resistor(vdd, vss, 1e5), *held_up, *pulled_up(vdd, data, clock, 1e4)], read,
        notes=["i2c-bytes"], alarms=alarms, power=(vdd, vss), bus=Bus(data, clock, device, lambda: port.awake),
        off_pin=name_of(part, "RESET", "RST"), lanes=tuple(
            (sda, scl, joined(k))
            for k, (sda, scl) in enumerate(pairs) if sda is not None and scl is not None
        ),
    )


def more_pins(part: PartView) -> PartModel | Unmodelled | None:
    """The model of an expander, an ADC, a DAC or a current meter, or None for anything else."""
    text = part.text.removeprefix("ADAFRUIT")
    pins = bus_pins(part)

    def picked(*names: str) -> int:
        """The low bits of an address, from the pins that are tied to the supply."""
        return sum(
            1 << k for k, name in enumerate(names)
            if pins is not None and node_of(part, name) == pins[0]
        )

    if re.match(r"PCF8574", text):
        bare = part.names.get("1") == "A0"
        base = 0x38 if re.match(r"PCF8574A", text) else 0x20
        return _expander(
            part, Pcf8574(base | picked("A0", "A1", "A2")), [f"P{k}" for k in range(8)], None,
            levels=(0.3, 0.7), lowest=2.5, inputs=("A0", "A1", "A2") if bare else (),
            ohms=None if bare else 1e4,
        )
    if re.match(r"MCP23008", text):
        return _expander(
            part, Mcp23017(0x20 | picked("A0", "A1", "A2"), 1), [f"GP{k}" for k in range(8)],
            node_of(part, "RESET", "RST"),
            levels=(0.2, 0.8), lowest=1.8, inputs=("A0", "A1", "A2", "RESET"), ohms=None,
        )
    if ends := re.match(r"MCP41(010|050|100)", text):
        return _set_resistance(part, float(ends[1]) * 1e3)
    if re.match(r"MCP23017", text):
        return _expander(
            part, Mcp23017(0x20 | picked("A0", "A1", "A2")),
            [f"GP{side}{k}" for side in "AB" for k in range(8)], node_of(part, "RESET", "RST"),
            levels=(0.2, 0.8), lowest=1.8, inputs=("A0", "A1", "A2", "RESET"), ohms=None,
        )
    if re.match(r"(ADS1[01]15|KY0?53)", text):
        return _ads1115(part)
    if re.match(r"(TCA|PCA)9548", text):
        return _multiplexer(part, 0x70 | picked("A0", "A1", "A2"))
    if re.match(r"INA219", text):
        return _ina219(part)
    if re.match(r"PCA9685", text):
        return _servo_driver(part)
    if re.match(r"MCP4725", text):
        return _mcp4725(part)
    if re.match(r"MCP3[02]0[48]", text):
        return _mcp3008(part)
    return None


__all__ = [
    "Ads1115",
    "Eyes",
    "Follower",
    "Ina219",
    "Mcp3008",
    "Mcp4725",
    "Mcp23017",
    "Pca9685",
    "Pcf8574",
    "Port",
    "Words",
    "more_pins",
]
