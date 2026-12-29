"""A leg nobody has wired on a part whose others are: the mistake that is made most often.

A resistor on one end, an LED with its cathode in the air, a display with no VCC. ``erc`` said it only
where the leg was on a net alone; on no net at all it was said nowhere until the board was built.
It waits until a supply or a ground joins something: before that a circuit is being drawn. A part with
nothing wired is another thing, and so is one leg alone on its net: ``erc`` says both.

Pure, like the rest of the engine.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from .commands import PowerPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .halfwired import side_of
from .leadwiring import GIVERS, kind_of
from .model import (
    BodyArchetype,
    ComponentInstance,
    Net,
    NetNode,
    PerfDocument,
    SchematicPart,
    pin_name_of,
)
from .pinload import Wires, is_coil, is_worked, wires_of
from .signalpin import asked_lines
from .simparts import cell_volts
from .supplyrange import inlets, net_volts

#: Bodies with two leads and one thing between them, whatever they are called.
_TWO_LEADS: frozenset[BodyArchetype] = frozenset({
    "axial-cylinder", "axial-upright", "radial-electrolytic", "disc-ceramic", "box-film", "led-round", "crystal-hc49",
})
_TRANSISTORS = frozenset({"npn", "pnp", "nmos", "pmos", "njf"})
#: The names of a supply's pin on the modules whose range nobody has read, with the 3.3 V some of them
#: may be given in its place.
_FED = frozenset({"VIN", "VCC", "VDD", "+", "+5V", "5V", "3V3", "3VO", "3V", "2V8"})
#: What gives a supply at a pin of such a name, or may.
_GIVES = frozenset({"db107", "2w10", "ftdi-basic", "esp32-cam"})
#: A player that is told what to play at any of these.
_TOLD_AT = frozenset({"RX", "IO1", "IO2", "IO_1", "IO_2", "ADKEY1", "ADKEY2", "ADKEY_1", "ADKEY_2"})

_SOURCES = frozenset({"battery", "jack"})
#: Two voltages closer than this are one.
_SAME_V = 0.4

type _Part = ComponentInstance | SchematicPart
type LegKind = Literal["leg", "transistor", "bus", "end", "told", "supply"]


@dataclass(frozen=True, slots=True)
class OpenLeg:
    kind: LegKind
    ref: str
    node: NetNode
    #: What the leg is called, or its number where it has no name.
    name: str


def open_legs(doc: PerfDocument, lookup: FootprintLookup) -> tuple[OpenLeg, ...]:
    wires = wires_of(doc, lookup)
    # With no supply in it yet it is being drawn, and what is next is no news.
    if not any(net.net_class != "signal" and wires.others(node) for node, net in wires.nets.items() if node in wires.names):
        return ()
    return tuple(one for ref in wires.parts if any(map(wires.others, wires.leads(ref))) for one in _open(wires, lookup, ref))


def fed_at(part: _Part, lookup: FootprintLookup) -> frozenset[NetNode]:
    """Where a part of the library takes its supply, at any one of these; nothing of a controller,
    which has its USB, nor of what gives a supply itself."""
    id_, footprint = kind_of(part), lookup(part.footprint_id)
    if not id_ or id_ in GIVERS or id_ in _GIVES or footprint is None:
        return frozenset()
    return inlets(part, lookup) or frozenset(
        NetNode(part.ref, pin.number) for pin in footprint.pins if (pin_name_of(part, pin) or "").strip().upper() in _FED)


def _open(wires: Wires, lookup: FootprintLookup, ref: str) -> Iterator[OpenLeg]:
    part, leads, names = wires.parts[ref], wires.leads(ref), wires.names
    footprint = lookup(part.footprint_id)
    known = wires.kinds[ref]
    nothing = [node for node in leads if node not in wires.nets]
    if footprint is None or not nothing or known in GIVERS:
        return

    def leg(kind: LegKind, node: NetNode) -> OpenLeg:
        return OpenLeg(kind, ref, node, names[node] or node.pin)

    by_name = {names[node]: node for node in leads}
    if part.symbol in _TRANSISTORS:
        yield from (leg("transistor", node) for node in nothing if names[node])
    elif part.symbol == "potentiometer" and len(leads) == 3:
        first, wiper, last = leads
        if len(nothing) == 1 and nothing[0] != wiper and (beside := wires.others(wiper)) and all(map(wires.is_io, beside)):
            kept = wires.nets.get(first if nothing[0] == last else last)
            if kept is not None and kept.net_class != "signal":
                yield leg("end", nothing[0])
    elif len(leads) == 2:
        # A plain header may have a pin to spare, and one that brings a supply has not.
        if footprint.body.archetype in _TWO_LEADS or known or all(names[node] for node in leads):
            yield leg("leg", nothing[0])
    elif part.symbol in ("button", "switch") or footprint.body.archetype == "tactile-switch":
        sides = set(by_name)
        if len(sides) == 2 and "" not in sides:
            for side in sorted(sides):
                own = [node for node in leads if names[node] == side]
                if all(node in nothing for node in own):
                    yield leg("leg", own[0])
    else:
        coils = [node for node in leads if names[node] == "COIL"]
        if len(coils) == 2 and len(lone := [node for node in coils if node in nothing]) == 1:
            yield leg("leg", lone[0])
        for name in by_name:
            # Lights in one body, each with a leg of its own at either end.
            if re.fullmatch(r"A\d+", name) and (cathode := by_name.get("K" + name[1:])) is not None and (
                    (by_name[name] in nothing) != (cathode in nothing)):
                yield leg("leg", by_name[name] if by_name[name] in nothing else cathode)
        ways = fed_at(part, lookup)
        if ways and all(node in nothing for node in ways):
            yield leg("supply", min(ways, key=lambda node: leads.index(node)))
        bus = [by_name[name] for name in ("SDA", "SCL") if name in by_name]
        if len(bus) == 2 and len(lone := [node for node in bus if node in nothing]) == 1:
            yield leg("bus", lone[0])
        # With none of them wired it waits to be joined at all, which is said of it already.
        if known == "dfplayer-mini" and "RX" in by_name and by_name["TX"] not in nothing and all(
                by_name[name] in nothing for name in _TOLD_AT if name in by_name):
            yield leg("told", by_name["RX"])


def the_missing_wire(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> PowerPartPayload | None:
    """The one wire to a supply or to ground that an open leg wants, where nothing else is likely: the
    minus of a part, an LED's cathode, an NPN's emitter, a button's far side, a knob's other end."""
    legs = [one for one in open_legs(doc, lookup) if one.ref == ref and one.kind in ("leg", "transistor", "end")]
    if len(legs) != 1:
        return None
    (leg,), wires = legs, wires_of(doc, lookup)
    rest = [net for node in wires.leads(ref) if (net := wires.nets.get(node)) is not None]
    grounds = {net.id: net for node, net in wires.nets.items() if net.net_class == "ground" and node in wires.names}
    ground = next(iter(grounds.values())) if len(grounds) == 1 else None
    to: Net | None = None
    if leg.kind == "end":
        middle = wires.nets.get(wires.leads(ref)[1])
        if middle is not None and middle.net_class != "signal":
            return None  # Turned to that end, it would join the two nets with nothing between them.
        wiper = wires.others(wires.leads(ref)[1])
        side: Literal["power", "ground"] = "power" if any(net.net_class == "ground" for net in rest) else "ground"
        to = side_of(wires, wiper[0].component_ref, side) if wiper else None
    elif leg.kind == "transistor":
        to = ground if (wires.parts[ref].symbol, leg.name) in (("npn", "E"), ("nmos", "S")) else None
    elif wires.parts[ref].footprint_id.startswith("d-"):
        to = _across_the_coil(wires, leg)
    elif leg.name == "+" and wires.parts[ref].symbol in _SOURCES:
        to = _fed_by_it(doc, lookup, wires, ref)
    elif leg.name == "-" and len(wires.leads(ref)) == 2 and any(net.net_class == "power" for net in rest):
        # A battery's or a capacitor's goes to ground. A buzzer's is for what switches it: on ground it never stops.
        to = None if is_worked(wires, leg.node) else ground
    elif leg.name in ("-", "GND") or (all(net.net_class == "signal" for net in rest) and (leg.name == "K" or (
            len(wires.leads(ref)) > 2 and wires.parts[ref].symbol != "relay" and any(
                wires.is_io(one) for node in wires.leads(ref) for one in wires.others(node))))):
        # An LED or a button with a supply at its other leg is not wired this way, nor an LED that is
        # fed from one over its resistor, nor a capacitor from a transistor's collector to the next.
        beside = [one for node in wires.leads(ref) for one in wires.others(node)]
        behind = {net.net_class for one in beside if (far := wires.beyond(one)) is not None and (net := wires.nets.get(far)) is not None}
        if leg.name == "K" and "power" in behind:
            return None
        if leg.name == "-" and any(wires.parts[one.component_ref].symbol in _TRANSISTORS and wires.names[one] in ("C", "D") for one in beside):
            return None
        chip = next((one.component_ref for one in beside if wires.is_io(one)), "")
        # A resistor holds the button's wire down, so the button is what brings it up.
        to = side_of(wires, chip, "power") if leg.name not in ("K", "-", "GND") and "ground" in behind else ground
    if to is None or any(net.id == to.id for net in rest):
        return None
    return PowerPartPayload(ref=ref, wirings=(SupplyWiring(to.name, to.net_class, (leg.node,), to.id),))


def _across_the_coil(wires: Wires, leg: OpenLeg) -> Net | None:
    """The net a diode's open end belongs on, where its other one is at a coil: that of the coil's other end."""
    there = [one for node in wires.leads(leg.ref) for one in wires.others(node) if is_coil(wires, one)]
    if len(there) != 1:
        return None
    far = [wires.nets.get(node) for node in wires.leads(there[0].component_ref) if node != there[0] and is_coil(wires, node)]
    to = far[0] if len(far) == 1 else None
    # Its banded end is the one on the supply.
    return to if to is not None and to.net_class == ("power" if leg.name == "K" else "signal") else None


def _fed_by_it(doc: PerfDocument, lookup: FootprintLookup, wires: Wires, ref: str) -> Net | None:
    """The one supply that has a battery's voltage."""
    volts = cell_volts(wires.parts[ref].value)
    alike = {net.id: net for net in doc.nets if net.net_class == "power" and net.nodes and volts is not None
             and (its := net_volts(doc, lookup, net)) is not None and abs(its - volts) < _SAME_V}
    return next(iter(alike.values())) if len(alike) == 1 else None


def loose_ends_joined(doc: PerfDocument, lookup: FootprintLookup) -> PowerPartPayload | None:
    """The one pin that is alone on its wire joined to the one leg that is on nothing, where there
    is one of each: a wire that came off, or that was never finished."""
    wires = wires_of(doc, lookup)
    alone = [(net, ends[0]) for net in doc.nets if net.net_class == "signal"
             and len(ends := [node for node in net.nodes if node in wires.names]) == 1]
    if len(alone) != 1:
        return None
    (net, end), = alone
    legs = {leg.node for leg in open_legs(doc, lookup) if leg.kind != "supply"}
    for ref, id_ in wires.kinds.items():
        # A module's data lines, once it has its supply.
        if id_ not in GIVERS and any(node in wires.nets for node in fed_at(wires.parts[ref], lookup)):
            legs |= {node for node in wires.leads(ref) if wires.names[node] in asked_lines(id_) and node not in wires.nets}
    if len(legs) != 1:
        return None
    leg, = legs
    ours, its = wires.leads(leg.component_ref), wires.leads(end.component_ref)
    if leg.component_ref == end.component_ref or (len(ours) == len(its) == 2 and any(one in its for node in ours for one in wires.others(node))):
        return None  # Two parts in a ring of their own.
    return PowerPartPayload(ref=leg.component_ref, wirings=(SupplyWiring(net.name, net.net_class, (leg,), net.id),))


__all__ = ["OpenLeg", "fed_at", "loose_ends_joined", "open_legs", "the_missing_wire"]
