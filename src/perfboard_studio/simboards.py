"""The boards that stand between a chip and something bigger, louder or fainter: level shifters,
voltage converters, motor drivers, a load cell's amplifier, microphones, an RS-485 driver and a
lithium cell's charger.

The supply ranges of the converters and the motor drivers, the pull-downs that leave a DRV8825
asleep, how a DRV8871 is told which way, what turns a 6N137 on and where a MAX9814 rests were
read in their makers' pages. The pull-ups of the level shifters, how far a microphone swings, how
strongly a MAX485 drives its wires and what a converter loses are usual figures, not read ones.
A driver whose motor is
on a screw terminal the part has no pins for says only which way it would turn.

Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Hashable, Iterator, Sequence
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
    pin_of,
    said_together,
    step,
    supply_alarms,
    volts_in,
    way,
)
from .simsolver import (
    VT,
    Behaviour,
    Capacitor,
    Clock,
    Diode,
    Discrete,
    Element,
    Mosfet,
    Resistor,
    Source,
)

_NEVER = math.inf

#: What a TP4056 module's protection cuts a cell off at: too empty, or too much taken from it.
_CELL_EMPTY = 2.4
_CELL_AMPS = 3.0
#: What the charger holds a cell at, and the most it puts into one: the module's 1.2k sets 1 A.
_CELL_FULL = 4.2
_CHARGE_AMPS = 1.0
#: Below this on its input there is no charger.
_CHARGE_FROM = 4.0


def _above(x: float, width: float) -> float:
    """0 below zero and x above, with a bend."""
    z = x / width
    return x if z > 40 else width * math.log1p(math.exp(z)) if z > -200 else 0.0


def _joined(part: PartView, *names: str) -> list[tuple[str, int]]:
    """The pins of these names, for the list of inputs that ought not to be left open."""
    pins = [pin_of(part, name) for name in names]
    return [(pin, part.nodes[pin]) for pin in pins if pin is not None]


# ---------------------------------------------------------------------------
# Level shifters
# ---------------------------------------------------------------------------


def _level_shifter(part: PartView) -> PartModel | Unmodelled:
    """Four transistors, each with its gate on the lower supply, and ten kilohms from both ends
    of each to that side's own supply: whichever end is pulled down takes the other with it. The
    chip on a KY-051 does the same, once its OE is high."""
    low, high = node_of(part, "LV", "VCCA"), node_of(part, "HV", "VCCB")
    gnd = node_of(part, "GND")
    if low is None or high is None or gnd is None:
        return Unmodelled("pins-unnamed")
    enable = node_of(part, "OE")
    gate = low if enable is None else enable
    elements: list[Element] = []
    passes: list[tuple[int, int]] = []
    for k in "1234":
        near, far = node_of(part, f"LV{k}", f"A{k}"), node_of(part, f"HV{k}", f"B{k}")
        if near is None or far is None:
            return Unmodelled("pins-unnamed")
        if near in part.open_nodes and far in part.open_nodes:
            continue
        elements += [
            Resistor(near, low, 1e4), Resistor(far, high, 1e4),
            Mosfet(far, gate, near, sign=1, threshold=1.1, k=0.4),
        ]
        if enable is None:
            # A transistor by itself has a diode across it, which the chip's has not.
            elements.append(Diode(near, far, 1e-12, VT))
        passes.append((near, far))
    elements.append(Resistor(low, gnd, 1e7))
    if enable is not None:
        elements.append(Resistor(enable, gnd, 1e6))

    def read(v: Volts) -> Reading:
        fed = min(v[low], v[high]) - v[gnd] > 1.0
        if not fed:
            return Reading(v[high] - v[gnd], None, "unpowered")
        return Reading(v[high] - v[gnd], None, "off" if v[gate] - v[gnd] < 1.0 else "")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[high] - v[gnd], True, 5.5 if enable is not None else 18.0)
        if v[high] - v[gnd] > 1.0 and v[low] - v[high] > 0.3:
            yield "shifter-backwards", {"volts": v[low] - v[gnd], "limit": v[high] - v[gnd]}

    return PartModel(
        "logic", elements, read, alarms=alarms, power=(low, high, gnd), passes=tuple(passes),
        inputs=_joined(part, "OE"),
    )


# ---------------------------------------------------------------------------
# Voltage converters
# ---------------------------------------------------------------------------

#: What a converter's trimmer goes from and to, each turn of it as many times more.
_TRIM = (1.25, 35.0)


def trimmed_volts(value: float) -> float:
    """What a converter's trimmer asks for, from 0 to 1."""
    low, high = _TRIM
    return low * math.pow(high / low, value)


def _trimmed(volts: float) -> float:
    low, high = _TRIM
    return math.log(volts / low) / math.log(high / low)


@dataclass(frozen=True, slots=True)
class _Converter:
    """``amps`` is what one that lowers gives, and what one that raises takes."""

    raises: bool
    lowest: float
    most: float
    out: tuple[float, float]
    amps: float
    #: What it is set to where its value does not say.
    volts: float


_CONVERTERS: tuple[tuple[str, _Converter], ...] = (
    (r"MT3608", _Converter(True, 2.0, 24.0, (5.0, 28.0), 2.0, 5.0)),
    (r"XL6009", _Converter(True, 3.2, 32.0, (5.0, 35.0), 4.0, 12.0)),
    (r"LM2596", _Converter(False, 4.5, 40.0, (1.25, 35.0), 3.0, 5.0)),
)


def _converter(part: PartView) -> PartModel | Unmodelled:
    """In and out as powers that are the same but for what is lost on the way: about a tenth. One
    that raises a voltage lets its input straight through when it is asked for less."""
    kind = next(kind for pattern, kind in _CONVERTERS if re.match(pattern, part.text))
    source, back = node_of(part, "VIN+", "IN+"), node_of(part, "VIN-", "IN-")
    out, common = node_of(part, "VOUT+", "OUT+"), node_of(part, "VOUT-", "OUT-")
    if source is None or back is None or out is None or common is None:
        return Unmodelled("pins-unnamed")
    said = volts_in(re.sub(r"^\S+", "", part.value.strip()))
    first = min(max(said or kind.volts, kind.out[0]), kind.out[1])
    asked = [first]

    def turn(value: float) -> None:
        asked[0] = min(max(trimmed_volts(value), kind.out[0]), kind.out[1])

    def law(at: Volts) -> Sequence[float]:
        vin, vout = at[0] - at[1], at[2] - at[1]
        works = step(vin - kind.lowest, 0.05)
        if kind.raises:
            wanted = max(vin - 0.4, 0.0) + works * _above(asked[0] - max(vin - 0.4, 0.0), 0.02)
            most = 0.9 * kind.amps * max(vin, 0.5) / max(vout, vin, 1.0)
        else:
            wanted = works * (asked[0] - _above(asked[0] - (vin - 1.2), 0.05))
            most = kind.amps
        given = most * math.tanh(_above(10.0 * (wanted - vout), 0.02) / most)
        taken = given * max(vout, 0.0) / (0.9 * max(vin, 1.0))
        if kind.raises:
            taken = max(taken, 0.0)
        taken += 5e-3 * works
        return (taken, given - taken, -given)

    element = Behaviour((source, back, out), law)

    def read(v: Volts) -> Reading:
        vin, vout = v[source] - v[back], v[out] - v[common]
        short = vout < asked[0] * 0.96
        state = "unpowered" if vin < kind.lowest else "dropping-out" if short else "regulating"
        return Reading(vout, -element.currents(v)[2], state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        vin, vout = v[source] - v[back], v[out] - v[common]
        yield from supply_alarms(vin, True, kind.most)
        if vin < kind.lowest:
            return
        if kind.raises and vin - 0.5 > asked[0]:
            yield "only-raises", {"volts": vin, "limit": asked[0]}
        elif not kind.raises and vin < asked[0] + 1.2:
            yield "regulator-set-high", {"volts": vin, "limit": asked[0] + 1.2, "output": asked[0]}
        elif vout < asked[0] * 0.9:
            amps = -element.currents(v)[2]
            most = kind.amps if not kind.raises else 0.9 * kind.amps * vin / max(vout, vin)
            if amps > 0.9 * most:
                yield "regulator-limit", {"amps": amps, "limit": most}

    return PartModel(
        "regulator", [element, Resistor(back, common, 1e-2)], read,
        [Control(part.ref, "output", _trimmed(first), turn)], notes=["trimmed-output"],
        alarms=alarms, drives=(out,), wants_volts=5.0 if kind.raises else 12.0,
        power=(source, back),
    )


# ---------------------------------------------------------------------------
# Motor drivers
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Step:
    awake: bool = False
    levels: tuple[bool, ...] = ()
    #: How far it has been stepped, in 32nds of a full step.
    at: float = 0.0
    #: Steps asked for while it was held in reset, asleep or switched off.
    lost: int = 0


@dataclass(frozen=True, slots=True)
class _StepKind:
    pins: tuple[tuple[str, ...], ...]
    #: What each of those has on the board or in the chip: True holds it up, False down.
    held: tuple[bool | None, ...]
    #: How many 32nds of a step a pulse is, by how its three mode pins stand.
    sizes: tuple[float, ...]
    lowest: float
    most: float
    amps: float


_STEP_PINS = (("STEP",), ("DIR",), ("ENABLE", "EN"), ("RESET", "RST"), ("SLEEP", "SLP"),
              ("MS1", "M0"), ("MS2", "M1"), ("MS3", "M2"))
_STEPPERS: tuple[tuple[str, _StepKind], ...] = (
    # Nothing holds an A4988's RESET: it is meant to be joined to SLEEP beside it, which is up.
    (r"(POLOLU)?A4988", _StepKind(
        _STEP_PINS, (None, None, False, None, True, False, False, False),
        (32, 16, 8, 4, 2, 2, 2, 2), 8.0, 35.0, 1.0)),
    (r"(POLOLU)?DRV8825", _StepKind(
        _STEP_PINS, (False,) * 8, (32, 16, 8, 4, 2, 1, 1, 1), 8.2, 45.0, 1.5)),
)
#: A TMC2209 has no RESET, no SLEEP and no third mode pin, and never steps coarser than an eighth.
_TMC2209 = _StepKind(
    (("STEP",), ("DIR",), ("EN", "ENN"), ("MS1",), ("MS2",)), (False,) * 5,
    (4, 1, 0.5, 2), 3.0, 5.5, 0.0)


class _Stepper(Discrete):
    """The part of a stepper driver that counts."""

    state: _Step

    def __init__(self, kind: _StepKind, inputs: Sequence[int], motor: int, gnd: int,
                 logic: int | None) -> None:
        self.nodes = (motor, gnd, *inputs, *(() if logic is None else (logic,)))
        self._count = len(inputs)
        self._kind = kind
        self._logic = logic
        self._rest = (False,) * self._count
        self.state = _Step(levels=self._rest)

    def _margins(self, v: Volts) -> list[float]:
        ground = v[self.nodes[1]]
        levels = self.state.levels
        nodes = self.nodes[2 : 2 + self._count]
        return [v[n] - ground - (0.9 if was else 1.7) for n, was in zip(nodes, levels, strict=True)]

    def _over(self, v: Volts) -> list[float]:
        ground, slack = v[self.nodes[1]], 0.9 if self.state.awake else 1.0
        over = [v[self.nodes[0]] - ground - self._kind.lowest * slack]
        if self._logic is not None:
            over.append(v[self._logic] - ground - 2.9 * slack)
        return over

    def next_state(self, v: Volts) -> _Step:
        was = self.state
        if min(self._over(v)) <= 0:
            return _Step(levels=self._rest)
        now = tuple(over > 0 for over in self._margins(v))
        if was.awake and now == was.levels:
            return was
        pulsed = was.awake and now[0] and not was.levels[0]
        at, lost = was.at, was.lost
        if now[2] or not now[3] or not now[4]:
            # Switched off its count would go on, and the motor it is about would not.
            lost += pulsed
        elif pulsed:
            size = self._kind.sizes[now[5] + 2 * now[6] + 4 * now[7]]
            at += size if now[1] else -size
        return _Step(True, now, at, lost)

    def margins(self, v: Volts) -> Sequence[float]:
        return (*self._over(v), *self._margins(v))

    @property
    def drives(self) -> bool:
        s = self.state
        return s.awake and s.levels[3] and s.levels[4] and not s.levels[2]

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        """Its inputs draw nothing."""

    def currents(self, v: Volts) -> tuple[float, ...]:
        return (0.0,) * len(self.nodes)


def _stepper_on_its_terminal(part: PartView) -> PartModel | Unmodelled:
    """A TMC2209 on Adafruit's board, whose motor is on a terminal the part has no pins for: it
    counts its steps."""
    kind = _TMC2209
    vdd, gnd = node_of(part, "VDD", "VIO"), node_of(part, "GND")
    inputs = [node_of(part, *names) for names in kind.pins]
    if vdd is None or gnd is None or None in inputs:
        return Unmodelled("pins-unnamed")
    pulse, way_, off, *sizes = wired = [node for node in inputs if node is not None]
    counter = _Stepper(kind, (pulse, way_, off, vdd, vdd, *sizes, gnd), vdd, gnd, None)

    def read(v: Volts) -> Reading:
        state = "unpowered" if not counter.state.awake else "" if counter.drives else "off"
        return Reading(v[vdd] - v[gnd], None, state, counter.state.at / 32 * 1.8)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vdd] - v[gnd], counter.state.awake, kind.most)
        if counter.state.lost > 3:
            yield "steps-while-off", {}

    return PartModel(
        "driver", [counter, Resistor(vdd, gnd, 1e3), *(Resistor(node, gnd, 1e5) for node in wired)],
        read, notes=["stepper-elsewhere"], alarms=alarms, power=(vdd, gnd), wants_volts=5.0,
        inputs=_joined(part, "STEP", "DIR"),
    )


def _stepper(part: PartView) -> PartModel | Unmodelled:
    """An A4988 or a DRV8825. Each coil is given the current its place in the step asks for, as
    much of it as the motor's supply can push through."""
    kind = next(kind for pattern, kind in _STEPPERS if re.match(pattern, part.text))
    inputs = [node_of(part, *names) for names in kind.pins]
    motor, gnd = node_of(part, "VMOT", "VM"), node_of(part, "GND")
    a4988 = "A4988" in part.text
    logic = node_of(part, "VDD") if a4988 else None
    coils = [
        (node_of(part, one, other), node_of(part, two, another))
        for one, other, two, another in (("1A", "A1", "1B", "A2"), ("2A", "B1", "2B", "B2"))
    ]
    if motor is None or gnd is None or None in inputs or (a4988 and logic is None):
        return Unmodelled("pins-unnamed")
    wired = [node for node in inputs if node is not None]
    counter = _Stepper(kind, wired, motor, gnd, logic)
    elements: list[Element] = [counter, Resistor(motor, gnd, 4e3)]
    if logic is not None:
        elements.append(Resistor(logic, gnd, 1e3))
    for node, held in zip(wired, kind.held, strict=True):
        if held is not None:
            sleeps = not a4988 and node == wired[4]
            elements.append(Resistor(
                node, gnd if not held or logic is None else logic, 1e6 if sleeps else 1e5))

    fault = node_of(part, "FLT")
    if fault is not None:
        # Its FLT is held up from SLP, so one put where an A4988 was is awake: what was VDD
        # there is on FLT here.
        elements.append(Resistor(fault, wired[4], 1.15e4))

    def coil(which: int) -> Callable[[Sequence[float]], Sequence[float]]:
        def law(at: Volts) -> Sequence[float]:
            supply, ground, one, two = at
            if not counter.drives:
                return (0.0, 0.0, 0.0, 0.0)
            angle = math.pi / 4 + counter.state.at / 32 * math.pi / 2
            amps = kind.amps * (math.cos(angle) if which == 0 else math.sin(angle))
            up, down = (one, two) if amps >= 0 else (two, one)
            given = abs(amps) * math.tanh(_above(supply - up, 0.02) / 0.4)
            taken = (down - ground) / 0.4
            flows = (-given, taken) if amps >= 0 else (taken, -given)
            return (given, -taken, *flows)

        return law

    outs: list[int] = []
    bridges: list[Behaviour] = []
    for which, (one, two) in enumerate(coils):
        if one is None or two is None:
            return Unmodelled("pins-unnamed")
        outs += [one, two]
        if one in part.open_nodes or two in part.open_nodes:
            continue
        bridges.append(Behaviour((motor, gnd, one, two), coil(which)))
        for end in (one, two):
            elements += [Resistor(end, gnd, 1e6), Diode(end, motor, 1e-9, 2.5 * VT),
                         Diode(gnd, end, 1e-9, 2.5 * VT)]
    elements += bridges

    def read(v: Volts) -> Reading:
        state = "unpowered" if not counter.state.awake else "" if counter.drives else "off"
        amps = max((abs(b.currents(v)[2]) for b in bridges), default=0.0)
        # A motor of the usual kind has 200 steps to a turn.
        return Reading(v[motor] - v[gnd], amps, state, counter.state.at / 32 * 1.8)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        volts = v[motor] - v[gnd]
        yield from supply_alarms(volts, True, kind.most)
        if logic is not None:
            yield from supply_alarms(v[logic] - v[gnd], True, 5.5)
        if 1.0 < volts < kind.lowest * 0.9:
            yield "motor-supply-low", {"volts": volts, "limit": kind.lowest}
        if counter.state.lost > 3:
            yield "steps-lost", {}

    return PartModel(
        "driver", elements, read, notes=["stepper"], alarms=alarms, power=(motor, gnd),
        drives=tuple(outs), wants_volts=12.0,
        inputs=_joined(part, "STEP", "DIR", *(("RESET",) if a4988 else ())),
    )


def _bridge(at: Volts, lowest: float) -> tuple[float, float, float, float]:
    """How far each half of an H-bridge pulls up and down, by its two inputs: neither lets go of
    the motor, one or the other turns it, and both hold it still."""
    motor, ground, one, two = at
    on = step(motor - ground - lowest, 0.1)
    first, second = step(one - ground - 1.4, 0.05), step(two - ground - 1.4, 0.05)
    return on * first * (1 - second), on * second, on * second * (1 - first), on * first


def _two_motors(part: PartView) -> PartModel | Unmodelled:
    """A DRV8833: two H-bridges of 0.36 ohms a side, 1.2 A each (TI's datasheet and Pololu's
    page). The board holds its SLP up."""
    motor = node_of(part, "VIN", "VM")
    behind, gnd, sleep = node_of(part, "VMM"), node_of(part, "GND"), node_of(part, "SLP")
    if motor is None or gnd is None:
        return Unmodelled("pins-unnamed")
    elements: list[Element] = [Resistor(motor, gnd, 5e3)]
    if behind is not None:
        elements.append(Resistor(motor, behind, 0.03))
    if sleep is not None:
        # Held up, and never further than an input takes.
        elements.append(Behaviour((motor, gnd, sleep), lambda at: (
            i := (min(max(at[0] - at[1], 0.0), 3.3) - at[2] + at[1]) / 4.7e4, 0.0, -i)))
    awake = gnd if sleep is None else sleep

    def law(at: Volts) -> Sequence[float]:
        supply, ground, one, two, out1, out2, waking = at
        up1, down1, up2, down2 = _bridge((supply, ground, one, two), 2.7)
        on = step(waking - ground - 1.4, 0.05) if sleep is not None else 1.0
        i1, i2 = on * up1 * (supply - out1) / 0.18, on * up2 * (supply - out2) / 0.18
        j1, j2 = on * down1 * (out1 - ground) / 0.18, on * down2 * (out2 - ground) / 0.18
        return (i1 + i2, -j1 - j2, 0.0, 0.0, j1 - i1, j2 - i2, 0.0)

    bridges: list[Behaviour] = []
    used: list[str] = []
    ins: list[tuple[int, int]] = []
    for letter in "AB":
        one, two = node_of(part, f"{letter}IN1"), node_of(part, f"{letter}IN2")
        out1, out2 = node_of(part, f"{letter}OUT1"), node_of(part, f"{letter}OUT2")
        if one is None or two is None or out1 is None or out2 is None:
            return Unmodelled("pins-unnamed")
        elements += [Resistor(one, gnd, 1.5e5), Resistor(two, gnd, 1.5e5)]
        if out1 in part.open_nodes or out2 in part.open_nodes:
            continue
        bridges.append(Behaviour((motor, gnd, one, two, out1, out2, awake), law))
        used += [f"{letter}IN1", f"{letter}IN2"]
        ins.append((one, two))
        for end in (out1, out2):
            elements += [Resistor(end, gnd, 1e6), Diode(end, motor, 1e-9, 2.5 * VT),
                         Diode(gnd, end, 1e-9, 2.5 * VT)]
    elements += bridges

    def most(v: Volts) -> float:
        return max((max(map(abs, b.currents(v)[4:6])) for b in bridges), default=0.0)

    def read(v: Volts) -> Reading:
        if v[motor] - v[gnd] < 2.6:
            return Reading(v[motor] - v[gnd], None, "unpowered")
        turns = [way(v[a] - v[gnd] > 1.4, v[b] - v[gnd] > 1.4) for a, b in ins]
        return Reading(v[motor] - v[gnd], most(v), said_together(turns))

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[motor] - v[gnd], True, 10.8)
        if (amps := most(v)) > 1.2:
            # By 3.3 A at the latest it cuts itself off, for a millisecond at a time.
            yield "over-current", {"amps": amps, "limit": 1.2, "peak": 3.3}

    return PartModel(
        "driver", elements, read, alarms=alarms, power=(motor, gnd), wants_volts=6.0,
        inputs=_joined(part, *used),
    )


def _tb6612(part: PartView) -> PartModel | Unmodelled:
    """A TB6612FNG: two H-bridges of 0.5 ohms from supply to ground, 1.2 A each, with a pin that
    takes the speed and a supply of its own for its logic. It pulls every input down, STBY too,
    so that it does nothing until STBY is held up (Toshiba's datasheet)."""
    motor, logic = node_of(part, "VM"), node_of(part, "VCC")
    gnd, standby = node_of(part, "GND"), node_of(part, "STBY")
    if motor is None or logic is None or gnd is None or standby is None:
        return Unmodelled("pins-unnamed")
    elements: list[Element] = [Resistor(logic, gnd, 3e3), Resistor(standby, gnd, 2e5)]

    def high(volts: float, logic: float) -> float:
        return step(volts - logic / 2, 0.05)

    def law(at: Volts) -> Sequence[float]:
        supply, ground, vcc, awake, first, second, speed, out1, out2 = at
        vcc -= ground
        on = step(vcc - 2.2, 0.1) * step(supply - ground - 2.5, 0.1) * high(awake - ground, vcc)
        one, two, goes = (high(volts - ground, vcc) for volts in (first, second, speed))
        up1, up2 = on * goes * one * (1 - two), on * goes * two * (1 - one)
        # Told both ways at once, or told a way and held at no speed, it shorts the motor.
        down1 = on * (two + one * (1 - two) * (1 - goes))
        down2 = on * (one + two * (1 - one) * (1 - goes))
        i1, i2 = up1 * (supply - out1) / 0.25, up2 * (supply - out2) / 0.25
        j1, j2 = down1 * (out1 - ground) / 0.25, down2 * (out2 - ground) / 0.25
        return (i1 + i2, -j1 - j2, 0.0, 0.0, 0.0, 0.0, 0.0, j1 - i1, j2 - i2)

    bridges: list[Behaviour] = []
    used: list[str] = []
    ins: list[tuple[int, int, int]] = []
    for letter in "AB":
        names = [f"{letter}IN1", f"{letter}IN2", f"PWM{letter}"]
        given = [node_of(part, name) for name in names]
        # SparkFun prints a nought where the chip has the letter.
        ends = [node_of(part, f"{letter}O{k}", f"{letter}0{k}") for k in (1, 2)]
        nodes = [node for node in (*given, *ends) if node is not None]
        if len(nodes) < 5:
            return Unmodelled("pins-unnamed")
        one, two, speed, out1, out2 = nodes
        elements += [Resistor(node, gnd, 2e5) for node in (one, two, speed)]
        if out1 in part.open_nodes or out2 in part.open_nodes:
            continue
        bridges.append(Behaviour((motor, gnd, logic, standby, *nodes), law))
        used += names
        ins.append((one, two, speed))
        for end in (out1, out2):
            elements += [Resistor(end, gnd, 1e6), Diode(end, motor, 1e-9, 2.5 * VT),
                         Diode(gnd, end, 1e-9, 2.5 * VT)]
    elements += bridges

    def most(v: Volts) -> float:
        return max((max(map(abs, b.currents(v)[7:9])) for b in bridges), default=0.0)

    def read(v: Volts) -> Reading:
        ground, half = v[gnd], (v[logic] - v[gnd]) / 2
        if v[motor] - ground < 2.4 or half < 1.1:
            return Reading(v[motor] - ground, None, "unpowered")
        if v[standby] - ground < half:
            return Reading(v[motor] - ground, None, "off")
        turns = []
        for one, two, speed in ins:
            first, second = v[one] - ground > half, v[two] - ground > half
            still = first is not second and v[speed] - ground < half
            turns.append("braking" if still else way(first, second))
        return Reading(v[motor] - ground, most(v), said_together(turns))

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        volts = v[motor] - v[gnd]
        yield from supply_alarms(volts, True, 15.0)
        yield from supply_alarms(v[logic] - v[gnd], True, 6.0)
        # Toshiba's own table goes down to 2.5 V, with less current below 4.5.
        if 1.0 < volts < 2.5 * 0.95:
            yield "motor-supply-low", {"volts": volts, "limit": 2.5}
        half = (v[logic] - v[gnd]) / 2
        if half > 1.1 and v[standby] - v[gnd] < half and any(
                v[pin] - v[gnd] > half for pair in ins for pin in pair[:2]):
            yield "motor-asleep", {}
        if (amps := most(v)) > 1.2:
            yield "over-current", {"amps": amps, "limit": 1.2, "peak": 3.2}

    return PartModel(
        "driver", elements, read, alarms=alarms, power=(motor, gnd), wants_volts=6.0,
        inputs=_joined(part, *used),
    )


def _one_motor(part: PartView) -> PartModel | Unmodelled:
    """A DRV8871 on its board, whose motor is on a terminal the part has no pins for."""
    motor, gnd = node_of(part, "VM"), node_of(part, "GND")
    one, two = node_of(part, "IN1"), node_of(part, "IN2")
    if motor is None or gnd is None or one is None or two is None:
        return Unmodelled("pins-unnamed")

    def read(v: Volts) -> Reading:
        volts = v[motor] - v[gnd]
        state = way(v[one] - v[gnd] > 1.5, v[two] - v[gnd] > 1.5)
        return Reading(volts, None, state if volts > 6.4 else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        volts = v[motor] - v[gnd]
        yield from supply_alarms(volts, True, 45.0)
        if 1.0 < volts < 6.4:
            yield "motor-supply-low", {"volts": volts, "limit": 6.5}

    return PartModel(
        "driver", [Resistor(motor, gnd, 4e3), Resistor(one, gnd, 1e5), Resistor(two, gnd, 1e5)],
        read, notes=["motor-on-its-terminal"], alarms=alarms, power=(motor, gnd),
        wants_volts=12.0, inputs=_joined(part, "IN1", "IN2"),
    )


# ---------------------------------------------------------------------------
# A load cell's amplifier
# ---------------------------------------------------------------------------

#: The load cell that is sold with it: 5 kg, and a thousandth of its supply at that.
_FULL_KG, _FULL_SHARE = 5.0, 1e-3


def weighed_kg(value: float) -> float:
    """The weight a load cell's slider puts on it."""
    return _FULL_KG * value


@dataclass(frozen=True, slots=True)
class _Weighing:
    alive: bool = False
    clock: bool = False
    #: How many of a reading's bits have been asked for, and all of them as one number.
    asked: int = 0
    word: int = 0
    #: When the next reading is there, and when a clock left high puts it to sleep, by its own
    #: clock, which stands at nought while there is nothing to wait for.
    ready: float = _NEVER
    sleeps: float = _NEVER
    asleep: bool = False

    @property
    def waits(self) -> bool:
        return self.ready < _NEVER or self.sleeps < _NEVER


class _Hx711(Discrete):
    """24 bits, the highest first, each given as the clock goes up; a 25th pulse and up to two
    more choose the next gain. DAT is low while there is something to read."""

    FARADS = 1e-7
    state: _Weighing

    def __init__(self, nodes: tuple[int, int, int, int, int], weighs: Callable[[Volts, int], int]
                 ) -> None:
        """``nodes`` are its supply, SCK, DAT, its ground and its clock."""
        self.nodes = nodes
        self.state = _Weighing()
        self._weighs = weighs
        self._now = 0.0
        self._shown = self.state

    def _at(self, v: Volts) -> tuple[float, float, float]:
        plus, clock, _dat, minus, now = self.nodes
        return v[plus] - v[minus], v[clock] - v[minus], v[now] - v[minus]

    def next_state(self, v: Volts) -> _Weighing:
        was = self.state
        span, wire, now = self._at(v)
        if span < (2.4 if was.alive else 2.6):
            return _Weighing()
        if not was.alive:
            return _Weighing(True, ready=0.1)
        clock = wire > span * (0.3 if was.clock else 0.6)
        if was.asleep:
            return was if clock else _Weighing(True, ready=now + 0.1)
        if clock != was.clock:
            if not clock:
                return replace(was, clock=False, sleeps=_NEVER)
            asked = was.asked + (was.ready == _NEVER or was.asked > 24)
            word = self._weighs(v, 128) if asked == 1 and was.asked == 0 else was.word
            # The reading after this one is a tenth of a second away.
            ready = now + 0.1 if asked == 25 and was.ready == _NEVER else was.ready
            return replace(was, clock=True, asked=asked, word=word, sleeps=now + 6e-5, ready=ready)
        if now >= was.sleeps:
            return _Weighing(True, clock=True, asleep=True)
        if now >= was.ready:
            return replace(was, asked=0, ready=_NEVER)
        return was

    def margins(self, v: Volts) -> Sequence[float]:
        was = self.state
        span, wire, now = self._at(v)
        return (
            span - (2.4 if was.alive else 2.6),
            wire - span * (0.3 if was.clock else 0.6),
            0.0 if was.ready == _NEVER else now - was.ready,
            0.0 if was.sleeps == _NEVER else now - was.sleeps,
        )

    def accepted(self, v: Volts) -> None:
        self._now = self._at(v)[2]
        self._shown = self.state

    def due(self) -> float:
        if self.state is not self._shown:
            return 0.0
        return max(min(self.state.ready, self.state.sleeps) - self._now, 0.0)

    @property
    def low(self) -> bool:
        """Whether DAT is held down."""
        now = self.state
        if not now.alive or now.asleep:
            return False
        if 1 <= now.asked <= 24:
            return not now.word >> 24 - now.asked & 1
        return now.asked == 0 and now.ready == _NEVER

    def _links(self) -> list[tuple[int, int, float]]:
        links = [(0, 3, 3e-4)]
        if self.state.alive:
            links.append((2, 3, 0.02) if self.low else (2, 0, 0.02))
        if not self.state.waits:
            links.append((4, 3, 0.1))
        return links

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        for i, j, g in self._links():
            a[self._s[i * 5 + i]] += g
            a[self._s[j * 5 + j]] += g
            a[self._s[i * 5 + j]] -= g
            a[self._s[j * 5 + i]] -= g
        charge = self.FARADS if self.state.waits else 0.0
        b[self.nodes[4]] += charge
        b[self.nodes[3]] -= charge

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * 5
        for i, j, g in self._links():
            amps = g * (v[self.nodes[i]] - v[self.nodes[j]])
            out[i] += amps
            out[j] -= amps
        charge = self.FARADS if self.state.waits else 0.0
        out[4] -= charge
        out[3] += charge
        return tuple(out)


def _load_cell(part: PartView) -> PartModel | Unmodelled:
    plus, analog = node_of(part, "VDD"), node_of(part, "VCC")
    gnd, dat, sck = node_of(part, "GND"), node_of(part, "DAT", "DT", "DOUT"), node_of(part, "SCK", "CLK")
    plus = analog if plus is None else plus
    if plus is None or gnd is None or dat is None or sck is None:
        return Unmodelled("pins-unnamed")
    ends = node_of(part, "A+"), node_of(part, "A-")
    bridge = node_of(part, "AVDD")
    weight = [0.0]

    def turn(value: float) -> None:
        weight[0] = value

    def weighs(v: Volts, gain: int) -> int:
        share = weight[0] * _FULL_SHARE
        if None not in ends:
            across = v[plus] - v[gnd]
            share += (v[ends[0] or 0] - v[ends[1] or 0]) / max(across, 1.0)
        # Its whole range is half its supply either way, over the gain.
        raw = round(share * gain / 0.5 * 2**23)
        return min(max(raw, -(2**23)), 2**23 - 1) & 0xFFFFFF

    clock = part.inner()
    chip = _Hx711((plus, sck, dat, gnd, clock), weighs)
    elements: list[Element] = [chip, Clock(clock, gnd, _Hx711.FARADS)]
    if analog is not None and bridge is not None:
        elements.append(Resistor(analog, bridge, 10.0))
    elements += [Resistor(end, gnd, 1e8) for end in ends if end is not None]

    def read(v: Volts) -> Reading:
        return Reading(v[plus] - v[gnd], None, "" if chip.state.alive else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[gnd], True, 5.5)

    return PartModel(
        "sensor", elements, read, [Control(part.ref, "weight", 0.0, turn)], notes=["load-cell"],
        alarms=alarms, power=(plus, gnd), due=chip.due, wants_volts=5.0,
        inputs=_joined(part, "SCK", "CLK"),
    )


# ---------------------------------------------------------------------------
# Microphones
# ---------------------------------------------------------------------------

_HUM_HZ = 200.0


class _Lively(Discrete):
    """Only knows whether there is power."""

    state: bool

    def __init__(self, plus: int, minus: int, lowest: float) -> None:
        self.nodes = (plus, minus)
        self.state = False
        self._lowest = lowest

    def next_state(self, v: Volts) -> bool:
        return self.margins(v)[0] > 0

    def margins(self, v: Volts) -> Sequence[float]:
        return (v[self.nodes[0]] - v[self.nodes[1]] - self._lowest * (0.9 if self.state else 1.0),)

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        """Nothing hangs on it."""

    def currents(self, v: Volts) -> tuple[float, ...]:
        return (0.0, 0.0)


def _microphone(part: PartView) -> PartModel | Unmodelled:
    """A sound as loud as it is set to: a hum around the middle its output rests at, which is
    half the supply of a MAX4466 and 1.23 V of a MAX9814."""
    plus, gnd = node_of(part, "VCC", "VDD"), node_of(part, "GND")
    out = node_of(part, "OUT")
    if plus is None or gnd is None or out is None:
        return Unmodelled("pins-unnamed")
    halves = "MAX4466" in part.text
    loud = [0.0]

    def turn(value: float) -> None:
        loud[0] = value

    power = _Lively(plus, gnd, 2.4)
    rest = part.inner()

    def middle(at: Volts) -> Sequence[float]:
        span = max(at[0] - at[1], 0.0)
        amps = (step(span - 2.3, 0.05) * (span / 2 if halves else 1.23) - (at[2] - at[1])) / 50.0
        return (max(amps, 0.0) + 2e-4, min(amps, 0.0) - 2e-4, -amps)

    def hum(t: float) -> float:
        if not loud[0] or not power.state:
            return 0.0
        return loud[0] * (1.5 if halves else 1.0) * math.sin(2 * math.pi * _HUM_HZ * t)

    def read(v: Volts) -> Reading:
        state = "unpowered" if not power.state else "" if loud[0] else "silent"
        return Reading(v[out] - v[gnd], None, state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[gnd], True, 5.5)

    return PartModel(
        "sensor",
        [power, Behaviour((plus, gnd, rest), middle), Source(out, rest, hum, 200.0),
         Capacitor(out, gnd, 1e-9)],
        read, [Control(part.ref, "loudness", 0.0, turn)], notes=["microphone"], alarms=alarms,
        power=(plus, gnd), drives=(out,), waves=lambda: _HUM_HZ if loud[0] else 0.0,
    )


#: An electret capsule by Same Sky's sheet for the CMA-4544PF-W: 44 dB under a volt for a pascal, with
#: 2.2 kilohms in front of it. The sheet gives its own current as half a milliampere at most, and half
#: of that is a usual one.
_CAPSULE_AMPS, _CAPSULE_HEARS = 2.5e-4, 10 ** (-44 / 20) / 2200
#: What it hears, in pascals: a voice at the lips with the slider all the way up, and two hands
#: clapped a step away, gone in a few hundredths of a second. Usual figures, not read ones.
_LOUD_VOICE, _CLAP, _CLAP_HZ, _CLAP_FADES = 2.0, 12.0, 500.0, 0.012


def _capsule(part: PartView) -> PartModel | Unmodelled:
    """A microphone's capsule on its two legs, a transistor in it with nothing on its gate but what it
    hears: a steady current that a sound makes more or less of, which a resistor to the supply
    makes a voltage."""
    if len(part.pins) != 2:
        return Unmodelled("pins-unnamed")
    plus, minus = (pin_of(part, name) for name in "+-")
    a, b = part.nodes[plus or part.pins[0]], part.nodes[minus or part.pins[1]]
    heard = part.inner()
    loud, now, clapped = [0.0], [0.0], [-1.0]

    def turn(value: float) -> None:
        loud[0] = value

    def clap(value: float) -> None:
        if value > 0.5:
            clapped[0] = now[0]

    def fading(t: float) -> bool:
        return 0 <= clapped[0] <= t < clapped[0] + 6 * _CLAP_FADES

    def sound(t: float) -> float:
        now[0] = t
        air = _LOUD_VOICE * loud[0] * math.sin(2 * math.pi * _HUM_HZ * t)
        if fading(t):
            since = t - clapped[0]
            air += _CLAP * math.exp(-since / _CLAP_FADES) * math.sin(2 * math.pi * _CLAP_HZ * since)
        return air

    def law(at: Volts) -> Sequence[float]:
        amps = (_CAPSULE_AMPS + _CAPSULE_HEARS * at[2]) * math.tanh((at[0] - at[1]) / 0.4)
        return (amps, -amps, 0.0)

    element = Behaviour((a, b, heard), law)

    def read(v: Volts) -> Reading:
        across = v[a] - v[b]
        return Reading(across, element.currents(v)[0],
                       "unpowered" if across < 0.5 else "" if loud[0] or fading(now[0]) else "silent")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[a] - v[b], True, 10.0)

    return PartModel(
        "sensor", [element, Source(heard, 0, sound, 1.0)], read,
        [Control(part.ref, "loudness", 0.0, turn), Control(part.ref, "clap", 0.0, clap, which="clap")],
        notes=["capsule"], alarms=alarms,
        waves=lambda: _CLAP_HZ if fading(now[0]) else _HUM_HZ if loud[0] else 0.0, needs=(a, b),
    )


# ---------------------------------------------------------------------------
# RS-485, and an optocoupler that is quick
# ---------------------------------------------------------------------------


def _rs485(part: PartView) -> PartModel | Unmodelled:
    """A MAX485: with DE high it says DI on A and, the other way round, on B; with RE low it says
    on RO which of the two is higher, and high where neither is."""
    names = (("VCC",), ("GND",), ("DE",), ("DI",), ("RE",), ("RO",), ("A",), ("B",))
    found = [node_of(part, *each) for each in names]
    if None in found:
        return Unmodelled("pins-unnamed")
    vcc, gnd, de, di, re_, ro, a, b = (node for node in found if node is not None)

    def says(at: Volts) -> Sequence[float]:
        plus, ground, enable, data, one, two = at
        on = step(plus - ground - 4.0, 0.1) * step(enable - ground - 1.4, 0.05)
        up = step(data - ground - 1.4, 0.05)

        def end(volts: float, share: float) -> tuple[float, float]:
            # About 3.5 V and 1 V into the 54 ohms it is made for, and never over 0.25 A.
            given = on * share * 0.25 * math.tanh((plus - 0.6 - volts) / 6.0)
            taken = on * (1 - share) * 0.25 * math.tanh((volts - ground - 0.4) / 6.0)
            return given, taken

        g1, t1 = end(one, up)
        g2, t2 = end(two, 1 - up)
        return (g1 + g2, -t1 - t2, 0.0, 0.0, t1 - g1, t2 - g2)

    def hears(at: Volts) -> Sequence[float]:
        plus, ground, off, out, one, two = at
        on = step(plus - ground - 4.0, 0.1) * step(1.4 - (off - ground), 0.05)
        up = step(one - two + 0.1, 0.02)
        given, taken = on * up * (plus - out) / 100.0, on * (1 - up) * (out - ground) / 100.0
        return (given, -taken, 0.0, taken - given, 0.0, 0.0)

    driver = Behaviour((vcc, gnd, de, di, a, b), says)

    def read(v: Volts) -> Reading:
        if v[vcc] - v[gnd] < 4.0:
            return Reading(v[vcc] - v[gnd], None, "unpowered")
        return Reading(v[a] - v[b], None, "high" if v[a] - v[b] > -0.1 else "low")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vcc] - v[gnd], True, 5.5)

    return PartModel(
        "driver",
        [driver, Behaviour((vcc, gnd, re_, ro, a, b), hears), Resistor(vcc, gnd, 1e4),
         Resistor(a, gnd, 1.2e4), Resistor(b, gnd, 1.2e4)],
        read, alarms=alarms, power=(vcc, gnd), wants_volts=5.0,
        inputs=_joined(part, "DE", "DI", "RE"),
    )


def _quick_optocoupler(part: PartView) -> PartModel | Unmodelled:
    """A 6N137: five milliamps through its LED pull its output down, which wants a resistor of
    its own to its supply. Left open, VE is up."""
    names = (("A", "ANODE"), ("K", "CATHODE"), ("VO", "OUT"), ("GND",), ("VCC",))
    found = [node_of(part, *each) for each in names]
    if None in found:
        return Unmodelled("pins-unnamed")
    anode, cathode, out, gnd, vcc = (node for node in found if node is not None)
    enable = node_of(part, "VE", "EN")
    scale = 1.8 * VT
    leak = 0.01 * math.exp(-1.45 / scale)
    lights = scale * math.log(0.005 / leak)
    diode = Diode(anode, cathode, leak, scale)
    elements: list[Element] = [diode, Resistor(vcc, gnd, 700.0)]
    if enable is not None:
        elements.append(Resistor(enable, vcc, 1e4))
    allowed = vcc if enable is None else enable

    def pulled(at: Volts) -> float:
        a, k, _out, ground, plus, on = at
        return (step(a - k - lights, 2e-3) * step(plus - ground - 4.0, 0.1)
                * step(on - ground - 1.4, 0.05))

    def law(at: Volts) -> Sequence[float]:
        amps = pulled(at) * 0.05 * math.tanh((at[2] - at[3]) / 1.5)
        return (0.0, 0.0, amps, -amps, 0.0, 0.0)

    gate = Behaviour((anode, cathode, out, gnd, vcc, allowed), law)
    elements.append(gate)

    def read(v: Volts) -> Reading:
        if v[vcc] - v[gnd] < 4.0:
            return Reading(v[vcc] - v[gnd], None, "unpowered")
        on = pulled([v[n] for n in gate.nodes]) > 0.5
        return Reading(v[out] - v[gnd], gate.currents(v)[2], "conducting" if on else "off")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vcc] - v[gnd], True, 5.5)
        if (amps := diode.currents(v)[0]) > 0.02:
            yield "over-current", {"amps": amps, "limit": 0.02}

    return PartModel("optocoupler", elements, read, max_watts=0.2, alarms=alarms,
                     power=(vcc, gnd), wants_volts=5.0)


# ---------------------------------------------------------------------------
# A lithium cell's charger
# ---------------------------------------------------------------------------


class _Guard(Discrete):
    """The protection's switch, in the wire from the cell's minus to OUT-. ``judged`` goes from 0
    to 1 while something is wrong, slowly enough that a capacitor may fill. Open, it waits for
    the load to be gone, which is when its two sides are at one voltage, or for the charger."""

    state: bool

    def __init__(self, cell: int, out: int, judged: int, charger: int) -> None:
        self.nodes = (cell, out, judged, charger)
        self.state = True

    def next_state(self, v: Volts) -> Hashable:
        cell, out, judged, charger = (v[n] for n in self.nodes)
        if self.state:
            return judged - cell < 0.6
        # A switch that has just opened has yet to forget why.
        return judged - cell < 0.4 and (out - cell < 0.15 or charger - out > _CHARGE_FROM)

    def margins(self, v: Volts) -> Sequence[float]:
        cell, out, judged, charger = (v[n] for n in self.nodes)
        return [judged - cell - (0.6 if self.state else 0.4), out - cell - 0.15,
                charger - out - _CHARGE_FROM]

    def _g(self) -> float:
        return 1 / 0.05 if self.state else 1e-5

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        g, s = self._g(), self._s
        a[s[0]] += g
        a[s[5]] += g
        a[s[1]] -= g
        a[s[4]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        amps = self._g() * (v[self.nodes[0]] - v[self.nodes[1]])
        return (amps, -amps, 0.0, 0.0)


def _cell_charger(part: PartView) -> PartModel | Unmodelled:
    """A TP4056 with its protection: the cell on B comes out on OUT, by way of a switch in its
    minus, and with 5 V on IN it is charged. IN- is taken for the same wire as OUT-, as it has to
    be for the switch to stop a charge; no maker's drawing of the module was read for it."""
    ends = [node_of(part, name) for name in ("IN+", "IN-", "OUT+", "OUT-", "B+", "B-")]
    if None in ends:
        return Unmodelled("pins-unnamed")
    into, into_minus, out, minus, cell, cell_minus = (n for n in ends if n is not None)
    judged = part.inner()
    guard = _Guard(cell_minus, minus, judged, into)

    def charge(at: Volts) -> Sequence[float]:
        given = at[0] - at[1]
        wanted = _CELL_FULL - _above(_CELL_FULL - (given - 0.1), 0.01)
        amps = 10.0 * _above(wanted - (at[2] - at[1]), 2e-3) * step(given - _CHARGE_FROM, 0.02)
        amps = _CHARGE_AMPS * math.tanh(amps / _CHARGE_AMPS)
        return (amps, 0.0, -amps)

    def judge(at: Volts) -> Sequence[float]:
        # At rest its capacitor is empty, and a cell nobody has put in is nothing wrong.
        held, drawn = at[0] - at[1], (at[1] - at[3]) / 0.05 if guard.state else 0.0
        wrong = max(step(_CELL_EMPTY - held, 0.01), step(drawn - _CELL_AMPS, 0.01))
        amps = 1e-4 * (at[2] - at[1] - wrong)
        return (0.0, -amps, amps, 0.0)

    charger = Behaviour((into, minus, cell), charge)

    def taken(v: Volts) -> float:
        return guard.currents(v)[1] if guard.state else 0.0

    def read(v: Volts) -> Reading:
        charging = charger.currents(v)[0] > 0.01
        state = "charging" if charging else "" if guard.state else "off"
        return Reading(v[out] - v[minus], abs(taken(v)), state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        if not guard.state and v[cell] - v[cell_minus] > 0.5:
            yield "cell-cut-off", {"limit": _CELL_EMPTY, "amps": _CELL_AMPS}
        if v[into] - v[into_minus] > 8.0:
            yield "over-voltage", {"volts": v[into] - v[into_minus], "limit": 8.0}

    return PartModel(
        "regulator",
        [charger, guard, Resistor(cell, out, 0.01), Resistor(into_minus, minus, 0.01),
         Resistor(into, minus, 5e3), Behaviour((cell, cell_minus, judged, minus), judge),
         Capacitor(judged, cell_minus, 1e-6)],
        read, alarms=alarms, drives=(out,), wants_volts=5.0, needs=(out, minus),
    )


#: How long a 28BYJ-48's rotor takes to follow its coils: it stands still from about 600 full
#: steps a second on, which is the most its maker's sheet has it start at.
_FOLLOWS = 2e-3
#: How strong a pull of the coils has to be, against one coil's, to hold the rotor.
_HOLDS = 0.6
_COIL_OHMS = 50.0
_SECTORS = tuple((math.cos(a), math.sin(a)) for a in (math.radians(22.5 + 45 * k) for k in range(4)))


@dataclass(frozen=True, slots=True)
class _Turned:
    """Which of its eight half steps the rotor stands at, and how many it has gone."""

    sector: int | None = None
    at: int = 0
    #: How often the coils pulled it straight away from where it stood, and whether they do now.
    against: int = 0
    away: bool = False
    #: What its inputs say, and how often they changed since it last moved.
    levels: tuple[bool, ...] = (False,) * 4
    idle: int = 0


class _Rotor(Discrete):
    """The rotor of a 28BYJ-48, drawn after the pull of its four coils, which ``across`` and
    ``along`` have as voltages."""

    state: _Turned

    def __init__(self, across: int, along: int, inputs: Sequence[int], ground: int) -> None:
        self.nodes = (across, along, ground, *inputs)
        self.state = _Turned()

    def _inputs(self, v: Volts) -> list[float]:
        ground = v[self.nodes[2]]
        return [v[n] - ground - (1.4 if was else 2.0)
                for n, was in zip(self.nodes[3:], self.state.levels, strict=True)]

    def margins(self, v: Volts) -> Sequence[float]:
        x, y = v[self.nodes[0]], v[self.nodes[1]]
        return (math.hypot(x, y) - _HOLDS, *(x * s - y * c for c, s in _SECTORS), *self._inputs(v))

    def next_state(self, v: Volts) -> _Turned:
        was = self.state
        levels = tuple(over > 0 for over in self._inputs(v))
        now = replace(was, levels=levels, idle=was.idle + (levels != was.levels))
        x, y = v[self.nodes[0]], v[self.nodes[1]]
        if math.hypot(x, y) < _HOLDS:
            return now
        sector = round(math.atan2(y, x) / (math.pi / 4)) % 8
        if was.sector is None:
            return replace(now, sector=sector, idle=0)
        gone = (sector - was.sector + 4) % 8 - 4
        if gone == -4:
            return replace(now, away=True, against=was.against + (not was.away))
        if gone:
            return replace(now, sector=sector, at=was.at + gone, idle=0, away=False)
        return replace(now, away=False)

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        """It turns no current back."""

    def currents(self, v: Volts) -> tuple[float, ...]:
        return (0.0,) * len(self.nodes)


def _geared_stepper(part: PartView) -> PartModel | Unmodelled:
    """The ULN2003 board of a 28BYJ-48, with that motor in its socket: four coils of 50 ohms to
    its +, and 4096 half steps to a turn of the shaft."""
    inputs = [node_of(part, f"IN{k}") for k in (1, 2, 3, 4)]
    plus, minus = node_of(part, "+", "VCC", "5V"), node_of(part, "-", "GND")
    if plus is None or minus is None or None in inputs:
        return Unmodelled("pins-unnamed")
    ins = [node for node in inputs if node is not None]
    across, along = part.inner(), part.inner()

    def pulls(at: Volts) -> list[float]:
        supply, ground, *levels = at
        on = step(supply - ground - 3.0, 0.2)
        return [on * step(volts - ground - 1.7, 0.1) for volts in levels[:4]]

    def coils(at: Volts) -> Sequence[float]:
        taken = sum(pulls(at)) * _above(at[0] - at[1] - 0.9, 0.05) / _COIL_OHMS
        return (taken, -taken, 0.0, 0.0, 0.0, 0.0)

    def drawn(at: Volts) -> Sequence[float]:
        one, two, three, four = pulls(at)
        return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, three - one, four - two)

    load, rotor = Behaviour((plus, minus, *ins), coils), _Rotor(across, along, ins, minus)
    elements: list[Element] = [
        load, Behaviour((plus, minus, *ins, across, along), drawn), rotor,
        *(Resistor(node, minus, 5e3) for node in ins)]
    for node in (across, along):
        elements += [Resistor(node, 0, 1.0), Capacitor(node, 0, _FOLLOWS)]

    def read(v: Volts) -> Reading:
        volts, amps = v[plus] - v[minus], load.currents(v)[0]
        state = "unpowered" if volts < 3.0 else "" if amps > 1e-3 else "off"
        return Reading(volts, amps, state, rotor.state.at * 360 / 4096)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, 12.6)
        if rotor.state.against > 3:
            yield "coils-out-of-order", {}
        elif rotor.state.idle > 40:
            yield "steps-too-fast", {}

    return PartModel(
        "driver", elements, read, notes=["geared-stepper"], alarms=alarms, power=(plus, minus),
        wants_volts=5.0, inputs=_joined(part, "IN1", "IN2", "IN3", "IN4"),
    )


def _two_motors_of_its_own(part: PartView) -> PartModel | Unmodelled:
    """The signal header of an L298N board, whose motors and their supply are on its own screw
    terminals: which way each is told to turn. An ENA or ENB left alone is on its jumper, which
    holds it up."""
    motors: list[tuple[int, int, int | None]] = []
    used: list[str] = []
    elements: list[Element] = []
    for enable, first, second in (("ENA", "IN1", "IN2"), ("ENB", "IN3", "IN4")):
        one, two, on = node_of(part, first), node_of(part, second), node_of(part, enable)
        if one is None or two is None:
            return Unmodelled("pins-unnamed")
        elements += [Resistor(node, 0, 1e6) for node in (one, two, on) if node is not None]
        if one in part.open_nodes and two in part.open_nodes:
            continue
        motors.append((one, two, None if on in part.open_nodes else on))
        used += [first, second]

    def read(v: Volts) -> Reading:
        return Reading(None, None, said_together([
            way(v[one] > 1.5, v[two] > 1.5) if on is None or v[on] > 1.5 else "off"
            for one, two, on in motors]))

    return PartModel("driver", elements, read, notes=["motors-elsewhere"],
                     inputs=_joined(part, *used))


_BY_VALUE: tuple[tuple[str, Callable[[PartView], PartModel | Unmodelled]], ...] = (
    (r"LOGICLEVEL(CONVERTER|SHIFTER)|LEVELSHIFTER|KY051|TXS010[48]", _level_shifter),
    (r"MT3608|XL6009|LM2596MODULE", _converter),
    (r"(POLOLU)?(A4988|DRV8825)", _stepper),
    (r"(ADAFRUIT)?TMC2209", _stepper_on_its_terminal),
    (r"(POLOLU)?DRV8833", _two_motors),
    (r"ULN2003(DRIVER)?(BOARD|MODULE)", _geared_stepper),
    (r"L298N?(DRIVER)?(BOARD|MODULE)", _two_motors_of_its_own),
    (r"(ADAFRUIT)?DRV8871", _one_motor),
    (r"(SPARKFUN)?TB6612", _tb6612),
    (r"(SPARKFUN)?HX711", _load_cell),
    (r"(ADAFRUIT)?MAX(4466|9814)", _microphone),
    (r"ELECTRET|CMA4544|MICROPHONE|MICCAPSULE", _capsule),
    (r"(MAX|SP|ADM)485", _rs485),
    (r"6N137", _quick_optocoupler),
    (r"TP4056", _cell_charger),
)


def between(part: PartView) -> PartModel | Unmodelled | None:
    """The model of one of these boards, or None for anything else."""
    make = next((make for pattern, make in _BY_VALUE if re.match(pattern, part.text)), None)
    return None if make is None else make(part)


__all__ = ["between", "trimmed_volts", "weighed_kg"]
