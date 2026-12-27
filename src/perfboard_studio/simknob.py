"""What a person turns, presses or looks at on a module of its own: a rotary encoder, with or
without lights in its shaft, a keypad, and the small boards that hold one LED of several colours.

Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence

from .ledcolour import LedColour
from .simparts import (
    Control,
    PartModel,
    PartView,
    Reading,
    Unmodelled,
    Volts,
    all_lit,
    led_junction,
    node_of,
)
from .simsolver import Capacitor, Diode, Discrete, Element, Resistor

#: How many clicks a ``turn`` control goes either way from its middle.
MOST_CLICKS = 50


def clicks(value: float) -> int:
    """How far round a control's 0 to 1 stands for, clockwise positive."""
    return round((value * 2 - 1) * MOST_CLICKS)


class _Encoder(Discrete):
    """Two contacts that close to a common one in turn: a click is a closes, b closes, a opens,
    b opens, or the other way round when it is turned back. Its clock is a capacitor charged a
    volt a second while it turns. The state is how many quarters of a click it has gone, and
    where the clock will stand at the next."""

    FARADS = 1e-7
    #: A quarter of a click: a click takes 20 ms, a brisk turn of the hand.
    QUARTER = 5e-3
    state: tuple[int, float]

    def __init__(self, a: int, b: int, common: int, clock: int) -> None:
        self.nodes = (a, b, common, clock)
        self.state = (0, math.inf)
        self._goal = 0
        self._begun = False

    def turn_to(self, click: int) -> None:
        self._goal = 4 * click
        if not self._begun:
            # Where it stood before there was power is nothing anybody saw it turn to.
            self.state = (self._goal, math.inf)

    def next_state(self, v: Volts) -> tuple[int, float]:
        at, until = self.state
        now = v[self.nodes[3]] - v[self.nodes[2]]
        if until == math.inf:
            return self.state if at == self._goal else (at, self.QUARTER)
        if now < until:
            return self.state
        if at == self._goal:
            return at, math.inf
        return at + (1 if self._goal > at else -1), until + self.QUARTER

    def margins(self, v: Volts) -> Sequence[float]:
        until = self.state[1]
        return (0.0 if until == math.inf else v[self.nodes[3]] - v[self.nodes[2]] - until,)

    def accepted(self, v: Volts) -> None:
        self._begun = True

    @property
    def turning(self) -> bool:
        return self.state[1] != math.inf

    def _links(self) -> list[tuple[int, int, float]]:
        quarter = self.state[0] % 4
        links = [
            (0, 2, 20.0 if quarter in (1, 2) else 1e-10),
            (1, 2, 20.0 if quarter in (2, 3) else 1e-10),
        ]
        if not self.turning:
            links.append((3, 2, 0.1))
        return links

    def _charge(self) -> float:
        return self.FARADS if self.turning else 0.0

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        for i, j, g in self._links():
            a[self._s[i * 4 + i]] += g
            a[self._s[j * 4 + j]] += g
            a[self._s[i * 4 + j]] -= g
            a[self._s[j * 4 + i]] -= g
        b[self.nodes[3]] += self._charge()
        b[self.nodes[2]] -= self._charge()

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * 4
        for i, j, g in self._links():
            amps = g * (v[self.nodes[i]] - v[self.nodes[j]])
            out[i] += amps
            out[j] -= amps
        out[3] -= self._charge()
        out[2] += self._charge()
        return tuple(out)


def _encoder(part: PartView, a: int, b: int, common: int) -> PartModel:
    clock = part.inner()
    shaft = _Encoder(a, b, common, clock)
    return PartModel(
        "switch", [shaft, Capacitor(clock, common, _Encoder.FARADS)],
        lambda _v: Reading(None, None, "turning" if shaft.turning else "still"),
        [Control(part.ref, "turn", 0.5, lambda value: shaft.turn_to(clicks(value)))],
        notes=["encoder"],
    )


def _pushed(ref: str, one: int, other: int) -> tuple[Resistor, Control]:
    """The switch under a shaft that can be pushed."""
    push = Resistor(one, other, 1e10)
    return push, Control(
        ref, "button", 0.0, lambda value: push.set_ohms(0.05 if value > 0.5 else 1e10), which="SW"
    )


def _ky040(part: PartView) -> PartModel | Unmodelled:
    plus, minus = node_of(part, "+", "VCC", "5V", "+5V"), node_of(part, "GND", "-")
    a, b, button = node_of(part, "CLK", "A"), node_of(part, "DT", "B"), node_of(part, "SW")
    if plus is None or minus is None or a is None or b is None or button is None:
        return Unmodelled("pins-unnamed")
    made = _encoder(part, a, b, minus)
    push, control = _pushed(part.ref, button, minus)
    made.elements += [Resistor(a, plus, 1e4), Resistor(b, plus, 1e4), push]
    made.controls.append(control)
    made.notes.append("encoder-button-floats")
    made.power = (plus, minus)
    return made


def _bare_encoder(part: PartView) -> PartModel | Unmodelled:
    a, b, common = node_of(part, "A"), node_of(part, "B"), node_of(part, "C")
    if a is None or b is None or common is None:
        return Unmodelled("pins-unnamed")
    made = _encoder(part, a, b, common)
    lights, button = node_of(part, "COMMON"), node_of(part, "SWITCH")
    if lights is None or button is None:
        return made
    push, control = _pushed(part.ref, button, lights)
    made.elements.append(push)
    made.controls.append(control)
    _light(made, part, {"RED": "red", "GREEN": "green", "BLUE": "blue"}, anode=lights)
    return made


def _light(
    made: PartModel, part: PartView, colours: dict[str, LedColour], *,
    anode: int | None = None, cathode: int | None = None,
) -> None:
    """Give it the LEDs whose pins are called so, each against the lead they share."""
    for name, colour in colours.items():
        pin = node_of(part, name)
        if pin is None:
            continue
        ends = (anode, pin) if anode is not None else (pin, cathode)
        assert ends[0] is not None and ends[1] is not None
        junction: Diode = led_junction(ends[0], ends[1], colour)
        made.elements.append(junction)
        made.lamps.append((name[0], colour, junction))


def _coloured(part: PartView) -> PartModel | Unmodelled:
    ground = node_of(part, "GND", "-")
    if ground is None:
        return Unmodelled("pins-unnamed")
    elements: list[Element] = []
    made = PartModel("led", elements, lambda _v: Reading(), notes=["led-board-bare"])
    _light(made, part, {"R": "red", "G": "green", "B": "blue"}, cathode=ground)
    if not made.lamps:
        return Unmodelled("pins-unnamed")
    made.read = all_lit(made.lamps)
    return made


#: A keypad's keys, row by row.
KEYS = ("123A", "456B", "789C", "*0#D")


def _keypad(part: PartView) -> PartModel | Unmodelled:
    """A sheet of switches, each between its row's wire and its column's."""
    rows = [node_of(part, f"R{k}") for k in (1, 2, 3, 4)]
    columns = [node_of(part, f"C{k}") for k in (1, 2, 3, 4)]
    elements: list[Element] = []
    controls: list[Control] = []
    down: set[str] = set()
    for row, names in zip(rows, KEYS, strict=True):
        for column, name in zip(columns, names, strict=True):
            if row is None or column is None:
                continue
            contact = Resistor(row, column, 1e10)

            def press(value: float, contact: Resistor = contact, name: str = name) -> None:
                contact.set_ohms(50.0 if value > 0.5 else 1e10)
                (down.add if value > 0.5 else down.discard)(name)

            elements.append(contact)
            controls.append(Control(part.ref, "key", 0.0, press, which=name))
    if not controls:
        return Unmodelled("pins-unnamed")
    return PartModel(
        "switch", elements, lambda _v: Reading(None, None, "closed" if down else "open"), controls
    )


def turned_or_lit(part: PartView) -> PartModel | Unmodelled | None:
    """The model of an encoder, a keypad or a board with an LED on it, or None for anything else."""
    if re.match(r"KY0?40", part.text):
        return _ky040(part)
    if re.match(r"KY0?(09|11|16|29)(?!\d)", part.text):
        return _coloured(part)
    if re.match(r"(4X[34]|3X4)?(MATRIX|MEMBRANE)?KEYPAD", part.text):
        return _keypad(part)
    if re.match(r"EC1[12]|(SPARKFUN)?BOB11722", part.text):
        return _bare_encoder(part)
    return None


__all__ = ["KEYS", "MOST_CLICKS", "clicks", "turned_or_lit"]
