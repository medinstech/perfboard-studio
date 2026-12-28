"""The sensors a person moves by hand while a board is simulated: something walks past, a finger
is on it, a magnet comes near, the soil is wet.

Each gives what its maker says it gives for what it is set to. Where the maker says little, or
nobody knows which sensor it is, the model carries a note that says what was assumed. The ones a
program has to talk to are in ``simparts``; these only hold a voltage or pull one down.

Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator, Sequence

from .simparts import (
    LED_FULL_AMPS,
    Alarm,
    Control,
    ControlKind,
    PartModel,
    PartView,
    Reading,
    Unmodelled,
    Volts,
    led_junction,
    node_of,
    photo_transistor,
    pin_of,
    step,
    supply_alarms,
)
from .simsolver import Behaviour, Element, Resistor

#: The most a ``field`` control sets, either way, in gauss, and a ``current`` one, in amps.
MOST_GAUSS = 1000.0
MOST_AMPS = 5.0


def gauss(value: float) -> float:
    """The field a control's 0 to 1 stands for: none in the middle."""
    return MOST_GAUSS * (2 * value - 1)


def sensed_amps(value: float) -> float:
    return MOST_AMPS * (2 * value - 1)


def _pins(part: PartView, *wanted: tuple[str, ...]) -> list[int] | None:
    found = [node_of(part, *names) for names in wanted]
    return None if None in found else [node for node in found if node is not None]


_PLUS = ("VCC", "VDD", "+VS", "VS", "VIN", "5V", "+5V", "+")
_MINUS = ("GND", "VSS", "-")
_OUT = ("OUT", "VOUT", "SIG", "S", "DO", "D0", "SIGNAL")


def _gives(
    part: PartView,
    control: tuple[ControlKind, float],
    volts: Callable[[float, float], float],
    *,
    lowest: float,
    most: float,
    idle: float,
    limit: float,
    ohms: float = 1.0,
    says: bool = False,
    note: str,
    second: Callable[[float, float], float] | None = None,
) -> PartModel | Unmodelled:
    """A sensor that holds its output at ``volts(what it is set to, its supply)``, through
    ``ohms`` and with no more than ``limit`` amps. ``says`` marks one that is only on or off;
    ``second`` is what a board with a digital output beside its analog one gives there."""
    outs = (("A0", "AO"), _OUT) if second is not None else (_OUT,)
    found = _pins(part, _PLUS, _MINUS, *outs)
    if found is None:
        return Unmodelled("pins-unnamed")
    supply, gnd, *held = found
    kind, start = control
    set_to = [start]

    def turn(value: float) -> None:
        set_to[0] = value

    def held_at(
        out: int, wanted: Callable[[float, float], float]
    ) -> Behaviour:
        def law(at: Volts) -> Sequence[float]:
            span = at[0] - at[2]
            alive = step(span - lowest * 0.95, 0.05)
            miss = wanted(set_to[0], max(span, 0.0)) - (at[1] - at[2])
            amps = alive * limit * math.tanh(miss / (limit * ohms))
            given = max(amps, 0.0)
            quiet = idle * alive
            return (given + quiet, -amps, amps - given - quiet)

        return Behaviour((supply, out, gnd), law)

    elements = [held_at(held[0], volts)]
    if second is not None:
        elements.append(held_at(held[1], second))
    out = held[0]

    def read(v: Volts) -> Reading:
        if v[supply] - v[gnd] <= lowest * 0.95:
            return Reading(v[out] - v[gnd], None, "unpowered")
        word = ("high" if set_to[0] > 0.5 else "low") if says else ""
        return Reading(v[out] - v[gnd], -elements[0].currents(v)[1], word)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[supply] - v[gnd], True, most)

    return PartModel(
        "sensor", list(elements), read, [Control(part.ref, kind, start, turn)], notes=[note],
        alarms=alarms, drives=tuple(held), power=(supply, gnd),
    )


def _motion(part: PartView) -> PartModel | Unmodelled:
    """An HC-SR501: 3.3 V out of a regulator of its own, through a kilohm."""
    return _gives(part, ("motion", 0.0), lambda on, _span: 3.3 if on > 0.5 else 0.0,
                  lowest=4.7, most=20.0, idle=6e-5, limit=0.0033, ohms=1e3, says=True,
                  note="motion-sensor")


def _touch(part: PartView) -> PartModel | Unmodelled:
    return _gives(part, ("touch", 0.0), lambda on, span: span if on > 0.5 else 0.0,
                  lowest=2.0, most=5.5, idle=1e-5, limit=0.008, ohms=50.0, says=True,
                  note="touch-sensor")


def _moisture(part: PartView) -> PartModel | Unmodelled:
    """SparkFun's: the soil feeds a transistor's base, whose emitter is the output."""
    return _gives(part, ("moisture", 0.4), lambda wet, span: wet * max(span - 0.7, 0.0),
                  lowest=1.0, most=5.5, idle=1e-6, limit=0.02, ohms=100.0, note="moisture-sensor")


def _linear_hall(part: PartView) -> PartModel | Unmodelled:
    """An SS49E: half its supply with no field, and more or less by the field."""

    def volts(value: float, span: float) -> float:
        wanted = span / 2 + gauss(value) * 1.8e-3 * span / 5
        return min(max(wanted, 0.95), max(span - 0.95, 0.95))

    return _gives(part, ("field", 0.5), volts, lowest=2.7, most=6.5, idle=6e-3, limit=1.5e-3,
                  ohms=60.0, note="field-sensor")


def _current(part: PartView) -> PartModel | Unmodelled:
    """An ACS712 for 5 A: half its supply at no current and 185 mV for each amp."""
    return _gives(
        part, ("current", 0.5), lambda value, span: span / 2 + sensed_amps(value) * 0.185 * span / 5,
        lowest=4.5, most=5.5, idle=0.01, limit=3e-3, note="current-sensor",
    )


def _unknown_board(part: PartView) -> PartModel | Unmodelled:
    """A three- or four-pin sensor board that nobody said the kind of."""
    four = node_of(part, "A0", "AO") is not None
    return _gives(
        part, ("signal", 0.5), lambda value, span: value * span, lowest=2.0, most=math.inf,
        idle=1e-3, limit=0.01, ohms=1e3, note="signal-sensor-two" if four else "signal-sensor",
        second=(lambda value, span: span if value > 0.5 else 0.0) if four else None,
    )


def _hall_switch(part: PartView) -> PartModel | Unmodelled:
    """An A3144: its output is a transistor to ground, on while a magnet is near."""
    found = _pins(part, _PLUS, _MINUS, _OUT)
    if found is None:
        return Unmodelled("pins-unnamed")
    supply, gnd, out = found
    number = next((n for n in part.pins if part.nodes[n] == out), None)
    pulls = [(number, out)] if number is not None and out not in part.open_nodes else []
    near = [False]

    def bring(value: float) -> None:
        near[0] = value > 0.5

    def law(at: Volts) -> Sequence[float]:
        alive = step(at[0] - at[2] - 4.2, 0.05)
        # 0.18 V at 20 mA, and no more than some 60.
        pulled = alive * 0.06 * math.tanh((at[1] - at[2]) / 0.52) if near[0] else 0.0
        quiet = 5e-3 * alive
        return (quiet, pulled, -quiet - pulled)

    element = Behaviour((supply, out, gnd), law)

    def read(v: Volts) -> Reading:
        state = "unpowered" if v[supply] - v[gnd] < 4.2 else "closed" if near[0] else "open"
        return Reading(v[out] - v[gnd], element.currents(v)[1], state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[supply] - v[gnd], True, 24.0)
        if (amps := element.currents(v)[1]) > 0.025:
            yield "over-current", {"amps": amps, "limit": 0.025}

    return PartModel(
        "sensor", [element], read, [Control(part.ref, "magnet", 0.0, bring)],
        notes=["hall-switch"], alarms=alarms, power=(supply, gnd), pulls=pulls,
    )


def _ambient_light(part: PartView) -> PartModel | Unmodelled:
    """A TEMT6000 board: a phototransistor of half a microamp to the lux, and 10k under it."""
    found = _pins(part, _PLUS, _MINUS, _OUT)
    if found is None:
        return Unmodelled("pins-unnamed")
    supply, gnd, out = found
    amps = [0.0]

    def shine(value: float) -> None:
        amps[0] = 0.5e-6 * 10 ** (4 * value)

    shine(0.5)

    def law(at: Volts) -> Sequence[float]:
        flows = amps[0] * math.tanh(max(at[0] - at[1], 0.0) / 0.1)
        return (flows, -flows)

    eye = Behaviour((supply, out), law)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[supply] - v[gnd], True, 6.0)

    return PartModel(
        "sensor", [eye, Resistor(out, gnd, 1e4)],
        lambda v: Reading(v[out] - v[gnd], eye.currents(v)[0]),
        [Control(part.ref, "light", 0.5, shine)], notes=["ambient-sensor"], alarms=alarms,
        power=(supply, gnd),
    )


def _reflective(part: PartView) -> PartModel | Unmodelled:
    """A TCRT5000: with 10 mA in its LED a milliamp comes back off something white close by,
    and next to nothing off black or off nothing at all."""
    found = _pins(part, ("A", "ANODE"), ("K", "CATHODE"), ("C", "COLLECTOR"), ("E", "EMITTER"))
    if found is None:
        return Unmodelled("pins-unnamed")
    anode, cathode, collector, emitter = found
    back = [0.0]

    def turn(value: float) -> None:
        back[0] = 0.002 + 0.098 * value

    turn(0.5)
    elements, led = photo_transistor(
        part, anode, cathode, collector, emitter, lambda: back[0], drop=1.25, at=0.06
    )

    def read(v: Volts) -> Reading:
        amps = elements[-1].currents(v)[0]
        return Reading(v[collector] - v[emitter], amps, "conducting" if amps > 1e-6 else "off")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        if (amps := led.currents(v)[0]) > 0.06:
            yield "over-current", {"amps": amps, "limit": 0.06}

    return PartModel("optocoupler", elements, read, [Control(part.ref, "reflection", 0.5, turn)],
                     notes=["reflective-sensor"], max_watts=0.2, alarms=alarms)


def _relay_board(part: PartView) -> PartModel | Unmodelled:
    """A relay with its driver, whose input pulls it in when it is LOW, or several of them on one
    board, each with an input of its own."""
    supply, gnd = node_of(part, *_PLUS), node_of(part, *_MINUS)
    several = [(n, node) for n in range(1, 17) if (node := node_of(part, f"IN{n}")) is not None]
    inlets = several if len(several) > 1 else [(1, node_of(part, "IN", "IN1", "SIG", "S"))]
    relays = [(n, node) for n, node in inlets if node is not None]
    if supply is None or gnd is None or not relays:
        return Unmodelled("pins-unnamed")

    def law(at: Volts) -> Sequence[float]:
        span = at[0] - at[2]
        alive = step(span - 3.75, 0.05)
        # An optocoupler's LED and a small one beside it, with a kilohm.
        lit = max(at[0] - at[1] - 2.2, 0.0) / 1e3
        coil = alive * step(at[0] - at[1] - 2.6, 0.1) * max(span, 0.0) / 70
        return (lit + coil, -lit, -coil)

    elements = [(n, Behaviour((supply, inlet, gnd), law)) for n, inlet in relays]

    def read(v: Volts) -> Reading:
        coils = [(n, -element.currents(v)[2]) for n, element in elements]
        alive = v[supply] - v[gnd] > 3.75
        pulled = [n for n, amps in coils if amps > 0.03]
        return Reading(
            v[relays[0][1]] - v[gnd] if len(relays) == 1 else v[supply] - v[gnd],
            sum(amps for _, amps in coils),
            "unpowered" if not alive else "energised" if pulled else "released",
            channels=tuple((n, None, 1.0) for n in pulled) if len(relays) > 1 else ())

    def glows(v: Volts) -> dict[str, float]:
        """The LED beside each relay, which its input lights as it pulls the relay in."""
        return {str(n): -element.currents(v)[1] / LED_FULL_AMPS if -element.currents(v)[2] > 0.03 else 0.0
                for n, element in elements}

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[supply] - v[gnd], True, 6.0)

    # An input left open leaves its relay off, and on a board with several that is a spare.
    pin = pin_of(part, "IN", "IN1", "SIG", "S") if len(relays) == 1 else None
    return PartModel("relay", [element for _, element in elements], read, notes=["relay-board"],
                     alarms=alarms, glows=glows, wants_volts=5.0, power=(supply, gnd),
                     inputs=[(pin, relays[0][1])] if pin is not None else [])


#: The gate voltage an IRF520 starts to conduct at, at the least, and one that turns it on well
#: enough for a few amperes: its maker promises neither below 10 V.
_GATE_OPENS, _GATE_ENOUGH = 2.0, 4.2


def _mosfet_board(part: PartView) -> PartModel | Unmodelled:
    """An IRF520 whose gate is its input, with a kilohm to ground, and a small LED on the same input.
    Its VCC goes nowhere. Its load is on its screw terminals, so nothing of that is here."""
    gate, gnd = node_of(part, "SIG", "S", "IN"), node_of(part, *_MINUS)
    if gate is None or gnd is None:
        return Unmodelled("pins-unnamed")
    middle = part.inner()
    light = led_junction(middle, gnd, "red")
    # The highest it has been since it was last low, how long it has been low, and how many times
    # in a row it came up and not far enough: a dimmed one is up too briefly to be told by one.
    peak, rest, short = 0.0, 0.0, 0
    seen = [0.0]

    def hears(v: Volts, h: float) -> None:
        nonlocal peak, rest, short
        volts = v[gate] - v[gnd]
        if volts > _GATE_OPENS:
            peak, rest = max(peak, volts), 0.0
            return
        if peak > 0:
            short = short + 1 if peak < _GATE_ENOUGH else 0
        peak, rest = 0.0, rest + h
        if rest > 0.05:
            short = 0

    def read(v: Volts) -> Reading:
        volts = v[gate] - v[gnd]
        return Reading(volts, None, "conducting" if volts > _GATE_OPENS else "off")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        volts = v[gate] - v[gnd]
        if abs(volts) > 20:
            yield "gate-overvoltage", {"volts": abs(volts), "limit": 20.0}
        elif _GATE_OPENS < volts < _GATE_ENOUGH:
            seen[0] = volts
            yield "gate-too-low", {"volts": volts}
        elif volts <= _GATE_OPENS and short >= 3:
            yield "gate-too-low", {"volts": seen[0]}

    return PartModel("driver", [Resistor(gate, gnd, 1e3), Resistor(gate, middle, 1e3), light], read,
                     notes=["mosfet-board"], alarms=alarms, hears=hears, lamps=[("light", "red", light)])


def _joystick(part: PartView) -> PartModel | Unmodelled:
    """Two ten-kilohm tracks across its supply, and a button from SW to ground."""
    found = _pins(part, _PLUS, _MINUS, ("VRX", "HORZ", "X"), ("VRY", "VERT", "Y"),
                  ("SW", "SEL", "S"))
    if found is None:
        return Unmodelled("pins-unnamed")
    supply, gnd, across, along, button = found
    elements: list[Element] = []
    controls = []
    for node, names in ((across, ("VRX", "HORZ", "X")), (along, ("VRY", "VERT", "Y"))):
        below, above = Resistor(gnd, node, 5e3), Resistor(node, supply, 5e3)

        def lean(value: float, below: Resistor = below, above: Resistor = above) -> None:
            below.set_ohms(10.0 + 1e4 * value)
            above.set_ohms(10.0 + 1e4 * (1 - value))

        lean(0.5)
        elements += [below, above]
        pin = pin_of(part, *names)
        assert pin is not None
        controls.append(Control(part.ref, "lean", 0.5, lean, which=part.names[pin]))
    push = Resistor(button, gnd, 1e10)
    down = [False]

    def press(value: float) -> None:
        down[0] = value > 0.5
        push.set_ohms(0.05 if down[0] else 1e10)

    controls.append(Control(part.ref, "button", 0.0, press))
    return PartModel(
        "sensor", [*elements, push],
        lambda v: Reading(v[across] - v[gnd], None, "closed" if down[0] else ""),
        controls, notes=["joystick"], power=(supply, gnd),
    )


type _Maker = Callable[[PartView], PartModel | Unmodelled]

_BY_VALUE: tuple[tuple[str, _Maker], ...] = (
    (r"HCSR501|HCSR505|AM312|PIR(?![A-Z])", _motion),
    (r"TTP223", _touch),
    (r"(SPARKFUN)?SOILMOISTURE", _moisture),
    (r"(SS|AH|OH)?49E(?!\d)", _linear_hall),
    (r"(SPARKFUN)?ACS712", _current),
    (r"(A|OH|KY00|AH)?3144(?!\d)|A314[123](?!\d)", _hall_switch),
    (r"TEMT6000", _ambient_light),
    (r"TCRT5000|CNY70", _reflective),
    (r"SRD0?5VDC|(\d+(CH(ANNEL)?)?)?RELAY(MODULE|BOARD)", _relay_board),
    (r"(IRF5[234]0N?|MOSFET|IRF5[234]0N?MOSFET)(DRIVER)?(MODULE|BOARD)", _mosfet_board),
    (r"(SPARKFUN)?(THUMB)?JOYSTICK|KY023", _joystick),
    (r"KY[34]PIN", _unknown_board),
)

#: What only makes sense on pins that say what they are: a relay by itself is an SRD-05VDC too.
_NEEDS_NAMES = {_relay_board: ("IN", "IN1", "SIG", "S"), _mosfet_board: ("SIG", "S", "IN")}


def sensor_for(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a sensor a person sets, or None for anything else."""
    if part.symbol == "relay":
        return None
    for pattern, make in _BY_VALUE:
        if re.match(pattern, part.text):
            if make in _NEEDS_NAMES and node_of(part, *_NEEDS_NAMES[make]) is None:
                return None
            return make(part)
    return None
