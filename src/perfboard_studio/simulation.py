"""Running the board: a document as a circuit that is switched on.

A board that passes DRC and LVS is a faithful copy of a circuit. Whether the circuit DOES
anything -- whether the LED lights, how fast the 555 blinks, whether R3 burns -- was only ever
found out with the iron cold and the battery on. This module answers it first, from what the
document already knows: the parts, their values, their pins' names and how they are joined.

TWO WIRINGS, AND THE SECOND IS THE POINT. ``"circuit"`` runs the netlist, which is what any
schematic simulator does. ``"board"`` runs the COPPER: the nodes are the islands
``connectivity`` finds on the board as it is soldered in the document, so a pin nobody wired is
open, a bridge is a short, and a board whose rail is in two halves has one half dead. The same
circuit run both ways says what the unfinished wiring does, not only that it is unfinished.

WHAT IT WILL NOT DO IS PRETEND. A part with no model (``simparts``) is left out with its pins
open and is listed with the reason, every node it touches is marked ``uncertain``, and nothing
stands in for it. A microcontroller runs a program nobody gave us, so its pins are left to the
person: a :class:`Drive` holds one high, low or blinking. A supply whose voltage the document
never states is ``assumed``, and says so.

It is a host's job to say how long to run: ``advance`` takes a time to reach and a callable that
says whether to go on, because there is no clock here (CLAUDE.md, "The engine is pure"). Same
document, same settings, same steps, same answer.

Sits on ``connectivity`` and ``system`` for the wiring and on ``simparts`` for the parts;
``ui/simpanel.py`` is its consumer.
"""

from __future__ import annotations

import math
import re
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from typing import Literal

from .catalog import catalog_part_of
from .connectivity import FootprintLookup, extract_physical_nets
from .ledcolour import LedColour
from .model import (
    BodyArchetype,
    ComponentInstance,
    Footprint,
    Net,
    NetId,
    PerfDocument,
    SchematicPart,
    is_negative_rail,
    names_a_negative_rail,
    pin_name_of,
    supply_kind,
)
from .simparts import (
    LED_FULL_AMPS,
    Control,
    PartModel,
    PartView,
    Reading,
    Unmodelled,
    is_supply_name,
    model_for,
    volts_in,
)
from .simsolver import Element, Resistor, Solver, SolverError, Source
from .system import board_document, board_ids, circuit_parts, every_component

#: Whose word is taken for what is joined to what.
type Wiring = Literal["circuit", "board"]

#: Every message a run can carry, as an English template with named fields. The window says
#: each in its own language by its code, and a test holds it to having a sentence for each.
MESSAGES: dict[str, str] = {
    # Why a part was left out.
    "unknown-part": "there is no model for this part",
    "unknown-footprint": "its footprint is not known",
    "no-value": "its value cannot be read",
    "pins-unnamed": "nothing says which pin is which",
    "crystal": "a crystal only matters to the chip it clocks",
    "module": "it runs a program or a protocol, so set its pins by hand",
    "plugged-in": "what plugs in here is not simulated, so set its pins by hand",
    "not-on-board": "it is not on the board yet",
    # What was assumed about one that was not.
    "led-colour": "no colour in its value, so it is taken as red",
    "generic-diode": "not a type the simulation knows, so it is taken as an ordinary silicon diode",
    "generic-transistor": "not a type the simulation knows, so typical figures stand in for it",
    "starts-cleared": "starts from zero; a real one may wake up in any state",
    "light-sensor": "its resistance follows the light you set",
    "thermistor": "its resistance follows the temperature you set",
    "relay-contacts": "its contact pins have no names, so only the coil is simulated",
    "buzzer": "taken as a plain resistance",
    "fuse": "never blows in the simulation",
    # What goes wrong while it runs.
    "led-over-current": "{ref} carries {amps:.0f} mA; an LED is made for {limit:.0f} mA at most",
    "led-reversed": "{ref} has {volts:.1f} V across it backwards; an LED takes about 5 V",
    "over-current": "{ref} carries {amps:.0f} mA; it is rated for {limit:.0f} mA",
    "over-power": "{ref} turns {watts:.2f} W into heat; it is made for {limit:.2f} W",
    "capacitor-reversed": "{ref} is charged backwards, {volts:.1f} V the wrong way round",
    "capacitor-overvoltage": "{ref} has {volts:.1f} V on it and is rated for {limit:.0f} V",
    "breakdown": "{ref} has {volts:.0f} V across it and breaks down; it is rated for {limit:.0f} V",
    "gate-overvoltage": "{ref} has {volts:.0f} V on its gate; most take {limit:.0f} V",
    "regulator-dropout": "{ref} gets {volts:.1f} V and needs {limit:.1f} V to hold its output",
    "regulator-limit": "{ref} is at its current limit, {limit:.0f} mA",
    "over-voltage": "{ref} is supplied with {volts:.1f} V; it takes {limit:.1f} V at most",
    "supply-reversed": "{ref} is supplied backwards, {volts:.1f} V the wrong way round",
    "coil-overvoltage": "{ref}'s coil has {volts:.1f} V on it; it is made for {limit:.1f} V at most",
    "supply-overload": "The supply {ref} gives {amps:.0f} mA: look for a short circuit",
    "pin-overload": "{ref} pin {pin} would have to give {amps:.0f} mA; most pins give {limit:.0f} mA",
    "floating-input": "{ref} pin {pin} is an input connected to nothing: a real one drifts",
    # About the run.
    "no-supply": "Nothing powers this circuit: no battery, power connector or supply net was found",
    "no-ground": "There is no ground net, so voltages are measured from the supply's minus",
    "lost": "The simulation could not follow the circuit past this moment",
}

#: Which of a warning's numbers are amps, and so are said in milliamps.
_MILLI = ("amps",)
_MILLI_LIMITS = frozenset({"led-over-current", "over-current", "regulator-limit", "pin-overload"})


def message_fields(finding: SimFinding) -> dict[str, object]:
    """A finding's numbers as its template wants them, for :data:`MESSAGES` or a translation."""
    fields: dict[str, object] = {"ref": finding.ref, "pin": finding.pin}
    for name, number in finding.numbers.items():
        milli = name in _MILLI or (name == "limit" and finding.code in _MILLI_LIMITS)
        fields[name] = number * 1000 if milli else number
    return fields


@dataclass(frozen=True, slots=True)
class SimFinding:
    """One thing a run found wrong, the first time it did."""

    code: str
    ref: str = ""
    pin: str = ""
    numbers: dict[str, float] = field(default_factory=dict)
    #: When, in simulated seconds.
    at: float = 0.0

    @property
    def message(self) -> str:
        return MESSAGES[self.code].format(**message_fields(self))


@dataclass(slots=True)
class Supply:
    """Where the circuit's power comes in."""

    #: Stable across a rebuild: the part it is, or the net it is put on.
    id: str
    #: The part's reference, or the net's name where no part brings it in.
    label: str
    volts: float
    #: Whether the document says the voltage, or it was assumed.
    assumed: bool
    plus: int
    minus: int
    ohms: float = 0.1
    on: bool = True


#: ``pullup`` is an input with its weak pull-up on, which is how a button is usually read.
type DriveKind = Literal["open", "low", "high", "pullup", "square", "sine"]
DRIVE_KINDS: tuple[DriveKind, ...] = ("open", "low", "high", "pullup", "square", "sine")


@dataclass(frozen=True, slots=True)
class Drive:
    """What a pin is made to do by hand. ``volts`` is a square wave's top or a sine's peak."""

    kind: DriveKind = "open"
    volts: float = 5.0
    hz: float = 1.0


@dataclass(frozen=True, slots=True)
class DrivePin:
    """A pin whose signal comes from outside the simulation, and may be set by hand."""

    id: str
    ref: str
    pin: str
    name: str
    node: int
    #: The voltage its high is, by default.
    volts: float


@dataclass(frozen=True, slots=True)
class Node:
    """One electrical node of the run."""

    index: int
    name: str
    #: The net it is, or the first of several it shorts together; None for one with no net.
    net_id: NetId | None
    pins: tuple[tuple[str, str], ...]
    #: A part with no model is on it, so what it really does there is not known.
    uncertain: bool
    #: The rail or ground of the circuit, rather than one of its signals.
    supply: bool


@dataclass(frozen=True, slots=True)
class Skipped:
    """A part left out of the run, and why (a code of :data:`MESSAGES`)."""

    ref: str
    value: str
    reason: str


@dataclass(frozen=True, slots=True)
class Lamp:
    """An LED, and how brightly it glows: 1 at twenty milliamps, averaged over the last
    stretch of time ``advance`` covered."""

    ref: str
    which: str
    colour: LedColour | None
    level: float


type _Part = ComponentInstance | SchematicPart
type _PinKey = tuple[str, str]

#: Packages that only pass wires through. Whether one is also where power comes in is asked of
#: its pins.
_CONNECTORS: frozenset[BodyArchetype] = frozenset(
    {
        "pin-header", "pin-socket", "pin-header-ra", "pin-socket-ra", "screw-terminal",
        "screw-terminal-vertical", "box-header", "wire-to-board", "flying-leads",
    }
)
_MINUS = frozenset({"-", "NEG", "MINUS", "IN-", "VIN-", "V-", "SLEEVE"})
#: A supply is this stiff unless it is a battery, which is not.
_SUPPLY_OHMS = 0.1
#: A supply giving more than this is feeding a short.
_SHORT_AMPS = 3.0
_BATTERY_SHORT_AMPS = 0.8
#: A microcontroller's pin: about 25 ohms, and 40 mA is where most of them are damaged.
_DRIVE_OHMS = 25.0
_DRIVE_LIMIT = 0.04
_PULLUP_OHMS = 35e3
#: Boards whose pins are 3.3 V whatever feeds them.
_THREE_VOLT = re.compile(r"ESP|PICO|RP2040|XIAO|NODEMCU|WEMOS|D1MINI|STM32|NRF|BLUEPILL")


class _Joins:
    """Which pins are one node: a union-find over (reference, pin)."""

    def __init__(self) -> None:
        self._parent: dict[_PinKey, _PinKey] = {}

    def find(self, x: _PinKey) -> _PinKey:
        parent = self._parent.setdefault(x, x)
        while parent != x:
            x, parent = parent, self._parent[parent]
        return x

    def join(self, a: _PinKey, b: _PinKey) -> None:
        ra, rb = sorted((self.find(a), self.find(b)))
        self._parent[rb] = ra


def _is_rail(name: str) -> bool:
    """Whether a pin of this name is a supply or a ground rather than a signal."""
    return supply_kind(name) is not None or is_supply_name(name)


def _names(part: _Part, footprint: Footprint) -> dict[str, str]:
    return {pin.number: (pin_name_of(part, pin) or "").strip().upper() for pin in footprint.pins}


def _bond(joins: _Joins, ref: str, footprint: Footprint, names: dict[str, str]) -> None:
    """Join the pins a part joins inside itself: a tactile switch's two legs a side, and every
    ground and every supply pin of one name."""
    switch = footprint.body.archetype == "tactile-switch"
    first: dict[str, str] = {}
    for number, name in names.items():
        if not name or not (switch or _is_rail(name)):
            continue
        if name in first:
            joins.join((ref, first[name]), (ref, number))
        else:
            first[name] = number


def _wire(doc: PerfDocument, lookup: FootprintLookup, wiring: Wiring, joins: _Joins) -> None:
    if wiring == "circuit":
        for net in doc.nets:
            for node in net.nodes[1:]:
                first = net.nodes[0]
                joins.join((first.component_ref, first.pin), (node.component_ref, node.pin))
        return
    for board in board_ids(doc):
        for island in extract_physical_nets(board_document(doc, board), lookup):
            for pin in island.pins[1:]:
                first_pin = island.pins[0]
                joins.join((first_pin.component_ref, first_pin.pin), (pin.component_ref, pin.pin))
    refs = {component.id: component.ref for component in every_component(doc)}
    for cable in doc.cables:
        a, b = refs.get(cable.a.connector), refs.get(cable.b.connector)
        if a is not None and b is not None:
            for wire in cable.wires:
                joins.join((a, wire.a_pin), (b, wire.b_pin))


class Simulation:
    """A circuit, switched on at time zero with every capacitor empty.

    Built once for a document and a wiring; ``advance`` runs it on. What a person sets --
    a supply's voltage, a button, a pin -- is set on it while it runs, as it would be on the
    bench, and ``settings``/``restore`` carry all of that over to the next one built.
    """

    def __init__(
        self,
        doc: PerfDocument,
        lookup: FootprintLookup,
        *,
        wiring: Wiring = "circuit",
        window: float = 10.0,
    ) -> None:
        """``window`` is how many seconds a picture of the run covers: it decides the longest
        step, and how far back ``trace`` reaches."""
        self.wiring = wiring
        self.window = window
        self.skipped: list[Skipped] = []
        #: (reference, code) of what was assumed about parts that are in the run.
        self.notes: list[tuple[str, str]] = []
        self.findings: list[SimFinding] = []
        self.models: dict[str, PartModel] = {}
        self.supplies: list[Supply] = []
        self.controls: list[Control] = []
        self.drive_pins: list[DrivePin] = []
        #: Set when the solver gave up; nothing advances after it.
        self.lost = False

        self._doc = doc
        self._drives: dict[str, Drive] = {}
        self._drive_sources: dict[str, Source] = {}
        self._supply_sources: dict[str, Source] = {}
        self._raised: set[tuple[str, str, str]] = set()
        #: Alarm -> when it was last on, and for how long without a break.
        self._alarm_since: dict[tuple[str, str], tuple[float, float]] = {}
        self._elements: list[Element] = []
        self._build(doc, lookup)
        self._start()

    # -- building ----------------------------------------------------------

    def _build(self, doc: PerfDocument, lookup: FootprintLookup) -> None:
        on_board = {component.ref for component in every_component(doc)}
        parts: list[tuple[_Part, Footprint, dict[str, str]]] = []
        for part in circuit_parts(doc):
            footprint = lookup(part.footprint_id)
            if self.wiring == "board" and part.ref not in on_board:
                self.skipped.append(Skipped(part.ref, part.value, "not-on-board"))
            elif footprint is None:
                self.skipped.append(Skipped(part.ref, part.value, "unknown-footprint"))
            else:
                parts.append((part, footprint, _names(part, footprint)))

        joins = _Joins()
        _wire(doc, lookup, self.wiring, joins)
        for part, footprint, names in parts:
            _bond(joins, part.ref, footprint, names)

        members: dict[_PinKey, list[_PinKey]] = {}
        for part, footprint, _ in parts:
            for pin in footprint.pins:
                key = (part.ref, pin.number)
                members.setdefault(joins.find(key), []).append(key)
        self._members = members
        self._net_of = {
            (node.component_ref, node.pin): net for net in doc.nets for node in net.nodes
        }
        ground = self._find_ground(parts)
        numbers: dict[_PinKey, int] = {}
        if ground is not None:
            numbers[ground] = 0
        for root in members:
            numbers.setdefault(root, len(numbers) + (0 if ground is not None else 1))
        self._node_of = {pin: numbers[root] for root, pins in members.items() for pin in pins}
        self._count = max(numbers.values(), default=0) + 1
        has_pins = len(members)
        self._grounded = ground is not None or not has_pins
        lone = frozenset(numbers[root] for root, pins in members.items() if len(pins) == 1)

        connectors: list[tuple[_Part, Footprint, dict[str, str]]] = []
        uncertain: set[int] = set()
        for part, footprint, names in parts:
            nodes = {number: self._node_of[(part.ref, number)] for number in names}
            made = self._model(part, footprint, names, nodes, lone)
            if isinstance(made, PartModel):
                self.models[part.ref] = made
                self._elements += made.elements
                self.controls += made.controls
                self.notes += ((part.ref, code) for code in made.notes)
                for number, node in made.inputs:
                    if node in lone:
                        self._raise("floating-input", part.ref, pin=number)
            elif made is None:
                connectors.append((part, footprint, names))
            else:
                self.skipped.append(Skipped(part.ref, part.value, made.reason))
                # A crystal between two clock pins changes nothing anybody would read there.
                for number, node in nodes.items():
                    if made.reason != "crystal" and not _is_rail(names[number]):
                        uncertain.add(node)

        self._find_supplies(connectors, parts)
        if not self.supplies:
            self._raise("no-supply")
        elif not self._grounded:
            self._raise("no-ground")
        self._offer_drives(connectors, parts)
        self._name_nodes(uncertain)

    def _new_node(self) -> int:
        self._count += 1
        return self._count - 1

    def _model(
        self,
        part: _Part,
        footprint: Footprint,
        names: dict[str, str],
        nodes: dict[str, int],
        lone: frozenset[int],
    ) -> PartModel | Unmodelled | None:
        """The part's model, why it has none, or None for a connector, which is only wires."""
        archetype = footprint.body.archetype
        view = PartView(
            ref=part.ref, value=part.value, symbol=part.symbol, footprint=footprint,
            pins=tuple(pin.number for pin in footprint.pins), names=names, nodes=nodes,
            open_nodes=lone, inner=self._new_node,
        )
        if part.symbol in ("battery", "jack"):
            return None
        if archetype == "module-board":
            return Unmodelled("module")
        if archetype in _CONNECTORS or part.symbol == "motor":
            if part.symbol is not None:
                return model_for(view)
            known = catalog_part_of(part.footprint_id, part.value)
            if known is not None and known.category not in ("connector", "power"):
                return Unmodelled("plugged-in")
            return None
        made = model_for(view)
        if isinstance(made, Unmodelled) and made.reason == "unknown-part":
            if _is_cell(part, names):
                return None
            # An IC with an instruction set, or anything else that talks: its pins may be set.
            if any(n.startswith(("RXD", "PB", "PD", "PA", "GP", "IO", "SDA")) for n in names.values()):
                return Unmodelled("module")
        return made

    def _find_ground(
        self, parts: Iterable[tuple[_Part, Footprint, dict[str, str]]]
    ) -> _PinKey | None:
        """The node everything is measured from: the ground net with the most pins on it, or
        the node the most pins called GND are on, or a battery's minus."""
        best: tuple[int, _PinKey] | None = None
        named: dict[_PinKey, int] = {}
        minus: _PinKey | None = None
        for part, _footprint, names in parts:
            for number, name in names.items():
                if supply_kind(name) == "ground":
                    key = (part.ref, number)
                    named[key] = named.get(key, 0) + 1
                if name in _MINUS and part.symbol in ("battery", "jack") and minus is None:
                    minus = (part.ref, number)
        minus_root = None
        for root, pins in self._members.items():
            score = 0
            for pin in pins:
                net = self._net_of.get(pin)
                if net is not None and net.net_class == "ground":
                    score += 100
                score += 10 if pin in named else 0
                if pin == minus:
                    minus_root = root
            if score >= 10 and len(pins) > 1 and (best is None or score > best[0]):
                best = (score, root)
        return best[1] if best is not None else minus_root

    # -- power -------------------------------------------------------------

    def _find_supplies(
        self,
        connectors: Sequence[tuple[_Part, Footprint, dict[str, str]]],
        parts: Sequence[tuple[_Part, Footprint, dict[str, str]]],
    ) -> None:
        """Work out where the power comes in.

        A battery or a jack is one. So is a connector with one pin on ground and another on a
        supply -- unless a regulator here already holds that rail, which makes the connector
        where power goes OUT. Failing those, a rail a module holds up by itself (an Arduino's
        5V from its USB socket), or, on a circuit with no way in at all, its positive rails.
        """
        held = {node for model in self.models.values() for node in model.drives}
        wants = max((m.wants_volts or 0.0 for m in self.models.values()), default=0.0)

        def add(key: str, label: str, plus: int, minus: int, said: Sequence[str], cell: bool,
                net: Net | None) -> None:
            # What the net declares is somebody's answer to this very question.
            volts = net.voltage_v if net is not None else None
            if volts is None:
                volts = next((v for text in said if (v := volts_in(text)) is not None), None)
            if volts is None and any(re.search(r"CR20(16|25|32)", text.upper()) for text in said):
                volts = 3.0
            assumed = volts is None
            if volts is None:
                negative = any(names_a_negative_rail(text) for text in said)
                volts = -12.0 if negative else wants or (9.0 if cell else 5.0)
            held.add(plus)
            ohms = 1.5 if cell else _SUPPLY_OHMS
            self.supplies.append(Supply(key, label, volts, assumed, plus, minus, ohms))

        for part, footprint, names in connectors:
            nodes = {number: self._node_of[(part.ref, number)] for number in names}
            nets = {number: self._net_of.get((part.ref, number)) for number in names}
            cell = _is_cell(part, names)
            minus_pin = next((n for n, name in names.items() if name in _MINUS), None)
            if cell and minus_pin is None and len(names) == 2:
                minus_pin = list(names)[1]
            if cell and minus_pin is not None:
                plus_pin = next(n for n in names if n != minus_pin)
                net = nets[plus_pin]
                add(part.ref, part.ref, nodes[plus_pin], nodes[minus_pin],
                    [part.value, names[plus_pin], net.name if net else ""],
                    footprint.body.archetype in ("flying-leads", "generic-box")
                    and part.symbol != "jack", net)
                continue
            if 0 not in nodes.values() or not self._grounded:
                continue
            for number, name in names.items():
                net = nets[number]
                node = nodes[number]
                if node == 0 or node in held or net is None or len(net.nodes) < 2:
                    continue
                rail = net.net_class == "power" or is_supply_name(net.name) or is_supply_name(name)
                if rail:
                    # The connector's own value names its voltage only when it is the one way in.
                    said = [name, net.name, *([part.value] if len(names) == 2 else [])]
                    many = sum(s.label == part.ref for s in self.supplies)
                    key = part.ref if not many else f"{part.ref}.{number}"
                    add(key, part.ref, node, 0, said, False, net)

        if not self._grounded:
            return
        skipped = {entry.ref for entry in self.skipped}
        for part, _footprint, names in parts:
            if part.ref not in skipped or not isinstance(part, ComponentInstance | SchematicPart):
                continue
            roles = dict(part.pin_roles)
            for number, name in names.items():
                pin = (part.ref, number)
                node = self._node_of[pin]
                net = self._net_of.get(pin)
                gives = roles.get(number) == "power-out" and is_supply_name(name)
                if gives and net is not None and len(net.nodes) > 1 and node not in held:
                    add(f"net:{net.id}", net.name, node, 0, [name, net.name], False, net)
        if self.supplies:
            return
        for net in self._doc.nets:
            if net.net_class != "power" or not net.nodes:
                continue
            first = (net.nodes[0].component_ref, net.nodes[0].pin)
            rail_node = self._node_of.get(first)
            if rail_node and rail_node not in held:
                said = [net.name] if not is_negative_rail(net) else [net.name, "-12V"]
                add(f"net:{net.id}", net.name, rail_node, 0, said, False, net)

    def _offer_drives(
        self,
        connectors: Sequence[tuple[_Part, Footprint, dict[str, str]]],
        parts: Sequence[tuple[_Part, Footprint, dict[str, str]]],
    ) -> None:
        """The pins whose signal comes from outside: a module's, and a connector's. Not one on
        ground or a supply, and one per node -- driving two pins of a node is one short."""
        outside = {entry.ref for entry in self.skipped if entry.reason in ("module", "plugged-in",
                                                                           "unknown-part")}
        taken = {0, *(s.plus for s in self.supplies), *(s.minus for s in self.supplies)}
        taken |= {node for model in self.models.values() for node in model.drives}
        plugs = {part.ref for part, _, _ in connectors}
        modules_first = sorted(parts, key=lambda entry: entry[0].ref not in outside)
        for part, _footprint, names in modules_first:
            if part.ref not in outside and part.ref not in plugs:
                continue
            three = _THREE_VOLT.search(re.sub(r"[\s\-_]", "", part.value.upper())) is not None
            for number, name in names.items():
                key = (part.ref, number)
                node = self._node_of[key]
                net = self._net_of.get(key)
                if node in taken or _is_rail(name):
                    continue
                if len(self._members_at(node)) < 2 or (net and net.net_class != "signal"):
                    continue
                taken.add(node)
                self.drive_pins.append(
                    DrivePin(f"{part.ref}.{number}", part.ref, number, name, node,
                             3.3 if three else 5.0)
                )

    def _members_at(self, node: int) -> list[_PinKey]:
        return [pin for pin, at in self._node_of.items() if at == node]

    def _name_nodes(self, uncertain: set[int]) -> None:
        by_node: dict[int, list[_PinKey]] = {}
        for pin, node in self._node_of.items():
            by_node.setdefault(node, []).append(pin)
        rails = {0, *(s.plus for s in self.supplies)}
        pieces: dict[NetId, int] = {}
        for pins in by_node.values():
            for net_id in {net.id for pin in pins if (net := self._net_of.get(pin)) is not None}:
                pieces[net_id] = pieces.get(net_id, 0) + 1
        self.nodes: list[Node] = []
        for index in sorted(by_node):
            pins = sorted(by_node[index])
            nets = {net.id: net for pin in pins if (net := self._net_of.get(pin)) is not None}
            if len(pins) < 2 and not nets:
                continue
            if nets:
                name = " + ".join(sorted(net.name for net in nets.values()))
                if len(nets) == 1 and pieces[next(iter(nets))] > 1:
                    # One net in several pieces of copper: say which piece this is.
                    name += f" ({pins[0][0]}.{pins[0][1]})"
            else:
                name = f"{pins[0][0]}.{pins[0][1]}"
            power = any(net.net_class != "signal" for net in nets.values())
            self.nodes.append(
                Node(index, name, min(nets) if nets else None, tuple(pins), index in uncertain,
                     index in rails or power)
            )

    # -- running -----------------------------------------------------------

    def _start(self) -> None:
        elements = list(self._elements)
        for supply in self.supplies:
            source = Source(supply.plus, supply.minus, supply.volts, supply.ohms)
            self._supply_sources[supply.id] = source
            elements.append(source)
            if not self._grounded and supply is self.supplies[0]:
                elements.append(Resistor(supply.minus, 0, 1.0))
        for pin in self.drive_pins:
            source = Source(pin.node, 0, 0.0, _DRIVE_OHMS)
            source.on = False
            self._drive_sources[pin.id] = source
            elements.append(source)
        self._solver = Solver(self._count, elements, max_step=self.window / 500)
        self._solver.breaks.append(self._next_edge)
        self._watts = {ref: 0.0 for ref in self.models}
        self._supply_amps = {supply.id: 0.0 for supply in self.supplies}
        self._drive_amps: dict[str, float] = {}
        self._lit: dict[tuple[str, str], float] = {}
        #: (time, every node's voltage), oldest first.
        self.trace: deque[tuple[float, tuple[float, ...]]] = deque()
        #: Where ``trace`` left samples out for being closer than a pixel: the time of the
        #: sample that stands for them, and each node's lowest and highest among them.
        self.folds: deque[tuple[float, tuple[float, ...], tuple[float, ...]]] = deque()

    @property
    def time(self) -> float:
        return self._solver.t

    @property
    def volts(self) -> Sequence[float]:
        """Every node's voltage now, by index."""
        return self._solver.v

    def advance(self, until: float, keep_going: Callable[[], bool] | None = None) -> bool:
        """Run to ``until`` simulated seconds. ``keep_going`` is asked every few steps, and
        False from it stops short, which is how a window keeps answering while a fast circuit
        runs slower than its clock. Returns whether ``until`` was reached."""
        solver = self._solver
        started = solver.t
        lamps = [
            (ref, which, junction)
            for ref, model in self.models.items()
            for which, _colour, junction in model.lamps
        ]
        charge = [0.0] * len(lamps)
        gap = self.window / 4000
        done = 0
        while solver.t < until and not self.lost:
            before = solver.t
            try:
                solver.step()
            except (SolverError, OverflowError, ZeroDivisionError):
                self.lost = True
                self._raise("lost")
                break
            h = solver.t - before
            v = solver.v
            self._average(v, h)
            for k, (_ref, _which, junction) in enumerate(lamps):
                charge[k] += max(0.0, junction.currents(v)[0]) * h
            trace = self.trace
            # Steps bunch up at an edge; two samples closer than a pixel are one. The last
            # one always stands, so an edge keeps both its ends.
            if len(trace) >= 2 and solver.t - trace[-2][0] < gap:
                self._fold(*trace.pop())
            trace.append((solver.t, tuple(v)))
            done += 1
            if keep_going is not None and done % 8 == 0 and not keep_going():
                break
        while self.trace and self.trace[0][0] < solver.t - self.window * 1.05:
            self.trace.popleft()
        while self.folds and self.trace and self.folds[0][0] < self.trace[0][0]:
            self.folds.popleft()
        covered = solver.t - started
        if covered > 0:
            self._lit = {
                (ref, which): charge[k] / covered for k, (ref, which, _) in enumerate(lamps)
            }
        return solver.t >= until

    def _fold(self, was: float, v: tuple[float, ...]) -> None:
        """Take a sample out of the trace and keep how far it reached, under the time of the
        one that takes its place."""
        low = high = v
        if self.folds and self.folds[-1][0] == was:
            _, lower, higher = self.folds.pop()
            low, high = tuple(map(min, lower, v)), tuple(map(max, higher, v))
        self.folds.append((self._solver.t, low, high))

    def _average(self, v: Sequence[float], h: float) -> None:
        """Keep each part's heat averaged over a tenth of the window, and look at its limits:
        an LED flashed at 60 mA for a microsecond at power-on is not an LED being burnt."""
        share = 1.0 - math.exp(-h / (self.window / 10))
        for ref, model in self.models.items():
            watts = 0.0
            for element in model.elements:
                currents = element.currents(v)
                for node, amps in zip(element.nodes, currents, strict=True):
                    watts += v[node] * amps
            # What a capacitor or a coil takes it gives back, so only the average is heat.
            self._watts[ref] += (watts - self._watts[ref]) * share
            average = self._watts[ref]
            if model.max_watts is not None and average > model.max_watts * 1.05:
                self._raise("over-power", ref, {"watts": average, "limit": model.max_watts})
            if model.alarms is not None:
                for code, numbers in model.alarms(v, average):
                    if self._lasts(code, ref, h):
                        self._raise(code, ref, numbers)
                    break
        for supply in self.supplies:
            now = -self._supply_sources[supply.id].currents(v)[0]
            now = now if supply.volts >= 0 else -now
            self._supply_amps[supply.id] += (now - self._supply_amps[supply.id]) * share
            most = _BATTERY_SHORT_AMPS if supply.ohms > 1 else _SHORT_AMPS
            if self._supply_amps[supply.id] > most:
                self._raise("supply-overload", supply.label,
                            {"amps": self._supply_amps[supply.id]})
        for pin in self.drive_pins:
            source = self._drive_sources[pin.id]
            if source.on:
                amps = abs(source.currents(v)[0])
                was = self._drive_amps.get(pin.id, 0.0)
                self._drive_amps[pin.id] = was + (amps - was) * share
                if self._drive_amps[pin.id] > _DRIVE_LIMIT:
                    self._raise(
                        "pin-overload", pin.ref,
                        {"amps": self._drive_amps[pin.id], "limit": _DRIVE_LIMIT},
                        pin=pin.name or pin.pin,
                    )

    def _lasts(self, code: str, ref: str, h: float) -> bool:
        """Whether an alarm has gone on for a hundredth of the window, power-on's first rush
        aside. A coil's kick is over in microseconds and is the exception: once is enough."""
        if code == "breakdown":
            return True
        held = self._alarm_since
        key = (code, ref)
        last, total = held.get(key, (-1.0, 0.0))
        total = total + h if last >= self.time - h * 1.001 else h
        held[key] = (self.time, total)
        return total > self.window / 100

    def _raise(
        self, code: str, ref: str = "", numbers: dict[str, float] | None = None, pin: str = ""
    ) -> None:
        if (code, ref, pin) in self._raised:
            return
        self._raised.add((code, ref, pin))
        at = self._solver.t if hasattr(self, "_solver") else 0.0
        self.findings.append(SimFinding(code, ref, pin, numbers or {}, at))

    def set_window(self, seconds: float) -> None:
        """How much time the run is looked at over: the longest step, how far back ``trace``
        goes and how long an average is taken over all follow it. The run goes on."""
        self.window = seconds
        self._pace()
        self._solver.restart()

    def _pace(self) -> None:
        """The longest step: fine enough for the picture, and for the fastest sine put in. A
        sine has no edge to land on, so nothing else would stop a step jumping whole cycles
        and showing a slow wave that is not there."""
        sines = [
            drive.hz for pin_id, drive in self._drives.items()
            if drive.kind == "sine" and pin_id in self._drive_sources
        ]
        self._solver.max_step = min([self.window / 500, *(1 / (20 * hz) for hz in sines)])

    def frequency(self, node: int) -> float | None:
        """How often a node goes up and down, over the trace: hertz, or None for one that
        does not repeat, or repeats too fast for the time shown -- counting the samples that
        are left would then name a slower wave than the real one. A swing under half a volt
        is not called a signal."""
        trace = self.trace
        if len(trace) < 3:
            return None
        folds = {t: (lower[node], higher[node]) for t, lower, higher in self.folds}
        low = min([v[node] for _, v in trace] + [least for least, _ in folds.values()])
        high = max([v[node] for _, v in trace] + [most for _, most in folds.values()])
        if high - low < 0.5:
            return None
        # Up is past two thirds and down is under one, so a ripple on the way is not a cycle.
        up, down = low + (high - low) * 2 / 3, low + (high - low) / 3
        for (_, a), (t, b) in pairwise(trace):
            if t in folds:
                # A cycle hidden between two samples: down and back up, or up and back down.
                least, most = folds[t]
                ends = a[node], b[node]
                if (least < down and min(ends) > up) or (most > up and max(ends) < down):
                    return None
        rises: list[float] = []
        armed = False
        for t, v in trace:
            if v[node] < down:
                armed = True
            elif armed and v[node] > up:
                rises.append(t)
                armed = False
        if len(rises) < 3:
            return None
        gaps = [b - a for a, b in pairwise(rises)]
        mean = sum(gaps) / len(gaps)
        if mean <= 0 or max(gaps) > 1.3 * min(gaps):
            return None
        return 1 / mean

    def settle(self) -> bool:
        """Jump to where the circuit rests, every capacitor charged: a multimeter's answer
        rather than a scope's. False for one that never rests, an oscillator, and one the
        solver cannot settle; the run is then where it was."""
        solver = self._solver
        put_back = solver.kept()
        try:
            rests = solver.operating_point()
        except (SolverError, OverflowError, ZeroDivisionError):
            rests = False
        if not rests:
            put_back()
        return rests

    # -- reading -----------------------------------------------------------

    def reading(self, ref: str) -> Reading | None:
        """What a part is doing now; None for one with no model."""
        model = self.models.get(ref)
        return None if model is None else model.read(self._solver.v)

    def watts(self, ref: str) -> float:
        """The heat a part makes, averaged over a tenth of the window."""
        return self._watts.get(ref, 0.0)

    def supply_amps(self, supply_id: str) -> float:
        """What a supply is giving, averaged over a tenth of the window."""
        if not any(supply.id == supply_id and supply.on for supply in self.supplies):
            return 0.0
        return self._supply_amps.get(supply_id, 0.0)

    def lamps(self) -> list[Lamp]:
        return [
            Lamp(ref, which, colour,
                 min(1.0, self._lit.get((ref, which), 0.0) / LED_FULL_AMPS))
            for ref, model in self.models.items()
            for which, colour, _junction in model.lamps
        ]

    def node_of(self, ref: str, pin: str) -> int | None:
        return self._node_of.get((ref, pin))

    def node_named(self, name: str) -> Node | None:
        return next((node for node in self.nodes if node.name == name), None)

    # -- turning the knobs -------------------------------------------------

    def set_supply(self, supply_id: str, volts: float, on: bool = True) -> None:
        for k, supply in enumerate(self.supplies):
            if supply.id == supply_id:
                assumed = supply.assumed and volts == supply.volts
                self.supplies[k] = replace(supply, volts=volts, on=on, assumed=assumed)
                source = self._supply_sources[supply_id]
                source.set_wave(volts)
                source.on = on
                self._solver.restart()

    def set_control(self, ref: str, value: float) -> None:
        for control in self.controls:
            if control.ref == ref:
                control.value = value
                control.apply(value)
                self._solver.restart()

    def drive(self, pin_id: str) -> Drive:
        return self._drives.get(pin_id, Drive())

    def set_drive(self, pin_id: str, drive: Drive) -> None:
        source = self._drive_sources.get(pin_id)
        if source is None:
            return
        self._drives[pin_id] = drive
        source.on = drive.kind != "open"
        source.ohms = _PULLUP_OHMS if drive.kind == "pullup" else _DRIVE_OHMS
        if drive.kind == "square":
            period = 1 / drive.hz
            source.set_wave(
                lambda t: drive.volts if (t / period) % 1.0 < 0.5 else 0.0, self._solver.t
            )
        elif drive.kind == "sine":
            source.set_wave(
                lambda t: drive.volts * math.sin(2 * math.pi * drive.hz * t), self._solver.t
            )
        else:
            source.set_wave(drive.volts if drive.kind in ("high", "pullup") else 0.0)
        self._pace()
        self._solver.restart()

    def _next_edge(self, t: float) -> float | None:
        """When a driven pin next jumps."""
        soonest: float | None = None
        for pin_id, drive in self._drives.items():
            if pin_id not in self._drive_sources:
                continue
            if drive.kind != "square":
                continue
            half = 0.5 / drive.hz
            at = (math.floor(t / half + 1e-9) + 1) * half
            soonest = at if soonest is None else min(soonest, at)
        return soonest

    def settings(self) -> SimSettings:
        """Everything set by hand, to put back on the run built from the next document."""
        return SimSettings(
            {s.id: (s.volts, s.on) for s in self.supplies if not s.assumed or not s.on},
            {c.ref: c.value for c in self.controls},
            dict(self._drives),
        )

    def restore(self, settings: SimSettings) -> None:
        for supply in list(self.supplies):
            if supply.id in settings.supplies:
                self.set_supply(supply.id, *settings.supplies[supply.id])
        for control in self.controls:
            # A button held down when the board changed is a button let go of.
            if control.ref in settings.controls and control.kind != "button":
                self.set_control(control.ref, settings.controls[control.ref])
        for pin_id, drive in settings.drives.items():
            self.set_drive(pin_id, drive)


@dataclass(frozen=True, slots=True)
class SimSettings:
    supplies: dict[str, tuple[float, bool]] = field(default_factory=dict)
    controls: dict[str, float] = field(default_factory=dict)
    drives: dict[str, Drive] = field(default_factory=dict)


def _is_cell(part: _Part, names: dict[str, str]) -> bool:
    """Whether the part is itself a source: a battery, its holder or clip, or a panel's jack."""
    if part.symbol in ("battery", "jack"):
        return True
    if set(names.values()) != {"+", "-"} or part.symbol is not None:
        return False
    return re.search(r"BAT|CELL|HOLDER|CR20\d\d|\d\s*V\b|DC|SUPPLY|POWER", part.value.upper()) is not None
