"""Outputs that only work one way, and LEDs that ask for more volts than there are.

An ULN2003, an LM393 or a Hall sensor pulls its output down and never brings it up, so what goes from it
to ground gets nothing. A CD4511 brings a segment up and a 74LS47 pulls one down, and each wants the
other kind of display. Three white LEDs in a row on 5 V stay dark. Each is wired whole, and does nothing.

Only what two leads carry on is followed: a resistor, an LED, a coil. Where a wire comes to anything
else, a controller with a pull-up inside or a socket somebody plugs a thing into, nothing is said.

Pure, like the rest of the engine. ``erc`` reports what this finds and ``quickfix`` mends what one click can.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from .catalog import catalog_part, free_reference
from .commands import AddPartPayload, PowerPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .ledcolour import led_colour
from .model import Net, NetNode, PerfDocument
from .pinload import Wires, transistor, wires_of
from .siglevel import controller_volts
from .simparts import led_volts
from .supplyrange import net_volts

#: Outputs that pull down and let go, by the numbers of their pins: a segment is called like an input.
_PULLS_DOWN: Mapping[str, tuple[str, ...]] = {
    "uln2003a": ("10", "11", "12", "13", "14", "15", "16"),
    "uln2803a": ("11", "12", "13", "14", "15", "16", "17", "18"),
    "lm393": ("1", "7"), "lm339": ("1", "2", "13", "14"), "a3144": ("3",),
}
#: What lights a display's segments, by those pins, and how: up for a common cathode, down for an anode.
_SEGMENTS: Mapping[str, tuple[bool, tuple[str, ...]]] = {
    "cd4511": (True, ("9", "10", "11", "12", "13", "14", "15")),
    "cd4026": (True, ("6", "7", "9", "10", "11", "12", "13")),
    "74ls47": (False, ("9", "10", "11", "12", "13", "14", "15")),
}
_COMMON_ANODE = frozenset({"sa56-11", "ca56-12"})
_COMMON_CATHODE = frozenset({"sc56-11", "cc56-12"})
#: The way out for a coil's current, on a chip that has the diodes for it inside.
_WAY_OUT = {"uln2003a": "9", "uln2803a": "10"}
#: Chips whose outputs drive a wire both ways, by how their numbers start; a 74LS47 only pulls down.
_DRIVES = ("74hc", "cd4", "l293d")
_TIMERS: Mapping[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # What drives both ways, and what only pulls down.
    "ne555": (("3",), ("7",)), "tlc555": (("3",), ("7",)), "ne556": (("5", "9"), ("1", "13")),
}
#: Two leads and nothing between them but what works when a current runs, whichever way that is.
_COILS = frozenset({"dc-motor-130", "vibration-motor", "water-pump-3v", "fan-5v", "fan-12v", "solenoid-lock-12v",
                    "solenoid-valve-12v", "buzzer-active-12mm", "buzzer-passive-12mm", "speaker-40mm"})
_RELAYS = frozenset({"srd-05vdc-sl-c", "srd-12vdc-sl-c"})
_LEDS = frozenset({"led-5mm", "led-3mm"})
#: How far under what it has at 20 mA an LED still shows anything at all.
_FAINT_V = 0.3

#: ``down``: a load between such an output and ground. ``base``: a transistor that such an output would have
#: to bring up. ``cathode`` and ``anode``: the kind of display that is there and is the wrong one.
type OneWayKind = Literal["down", "base", "cathode", "anode"]


@dataclass(frozen=True, slots=True)
class OneWay:
    kind: OneWayKind
    #: The chip's output and what it is called, and the lead of what gets nothing from it.
    out: NetNode
    name: str
    load: NetNode
    net: Net
    #: The other lead of a coil that is on ground, where that is all there is between.
    far: NetNode | None = None


@dataclass(frozen=True, slots=True)
class Dark:
    """LEDs in a row that ask for more than their supply gives."""

    leds: tuple[str, ...]
    needs: float
    net: Net
    volts: float


def one_way(doc: PerfDocument, lookup: FootprintLookup) -> tuple[OneWay, ...]:
    """Every such pair of a chip and a part, once."""
    wires = wires_of(doc, lookup)
    found: dict[tuple[str, str], OneWay] = {}
    for ref, id_ in wires.kinds.items():
        for number in _PULLS_DOWN.get(id_, ()):
            out = NetNode(ref, number)
            one = _brought_up(wires, out)
            if one is not None:
                found.setdefault((ref, one.load.component_ref), one)
        up, numbers = _SEGMENTS.get(id_, (False, ()))
        wrong = _COMMON_ANODE if up else _COMMON_CATHODE
        for number in numbers:
            out = NetNode(ref, number)
            for node in wires.others(out):
                far = wires.beyond(node)
                for lead in (node, *(wires.others(far) if far is not None else ())):
                    if wires.kinds[lead.component_ref] in wrong:
                        found.setdefault((ref, lead.component_ref), OneWay(
                            "anode" if up else "cathode", out, wires.names[out], lead, wires.nets[out]))
    return tuple(found.values())


@dataclass(frozen=True, slots=True)
class OnSupply:
    """An output with nothing between it and a supply, or ground, that it does not agree with."""

    out: NetNode
    name: str
    net: Net


def on_supply(doc: PerfDocument, lookup: FootprintLookup) -> tuple[OnSupply, ...]:
    """Every output that is a short circuit whenever it goes the other way."""
    wires = wires_of(doc, lookup)
    found = []
    for ref, id_ in wires.kinds.items():
        known = catalog_part(id_) if id_ else None
        both, down = _TIMERS.get(id_, ((), _PULLS_DOWN.get(id_, ())))
        if known is not None and id_.startswith(_DRIVES):
            both = tuple(number for number, role in known.pin_roles if role == "out")
        for number in (*both, *down):
            node = NetNode(ref, number)
            net = wires.nets.get(node)
            if net is not None and (net.net_class == "power" or (net.net_class == "ground" and number in both)) and wires.others(node):
                found.append(OnSupply(node, wires.names[node], net))
    return tuple(found)


def com_left_open(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> tuple[NetNode, NetNode, Net] | None:
    """For a coil between a supply and an ULN2003 whose COM is on nothing: the chip's output, its COM, and
    the supply that COM belongs on."""
    wires = wires_of(doc, lookup)
    leads = [node for node in wires.leads(ref) if wires.kinds[ref] in _COILS or wires.names[node] == "COIL"]
    supply = next((net for node in leads if (net := wires.nets.get(node)) is not None and net.net_class == "power"), None)
    for node in leads if supply is not None and len(leads) == 2 else ():
        beside = wires.others(node) if wires.nets.get(node) is not supply else ()
        if any(wires.parts[one.component_ref].footprint_id.startswith("d-") for one in beside):
            return None
        for out in beside:
            com = _WAY_OUT.get(wires.kinds[out.component_ref])
            if com is None or out.pin not in _PULLS_DOWN[wires.kinds[out.component_ref]] or supply is None:
                continue
            end = NetNode(out.component_ref, com)
            if not wires.others(end):
                return out, end, supply
    return None


def com_to_the_supply(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> PowerPartPayload | None:
    open_ = com_left_open(doc, lookup, ref)
    if open_ is None:
        return None
    _out, com, supply = open_
    return PowerPartPayload(ref=com.component_ref, wirings=(SupplyWiring(supply.name, "power", (com,), supply.id),))


def _carries_on(wires: Wires, node: NetNode) -> NetNode | None:
    """The other end of what ``node`` is one end of, where a current runs through that and does its work."""
    if (far := wires.beyond(node)) is not None:
        return far
    ref, id_ = node.component_ref, wires.kinds[node.component_ref]
    leads = [one for one in wires.leads(ref) if id_ not in _RELAYS or wires.names[one] == "COIL"]
    if id_ in _LEDS | _COILS | _RELAYS and len(leads) == 2 and node in leads:
        return next(one for one in leads if one != node)
    return None


def _brought_up(wires: Wires, out: NetNode) -> OneWay | None:
    """What an output that only pulls down would have to bring up, where nothing else on the way does."""
    first = wires.nets.get(out)
    if first is None or first.net_class != "signal" or out not in wires.names:
        return None
    found: OneWay | None = None
    seen = {first.id}
    route: list[tuple[Net, NetNode, NetNode | None]] = [(first, out, None)]
    while route:
        net, came, load = route.pop()
        for node in wires.others(came):
            part = wires.parts[node.component_ref]
            if node.component_ref == out.component_ref:
                if node.pin in _PULLS_DOWN[wires.kinds[out.component_ref]]:
                    continue
                return None  # Its COM, or an input that hears it: somebody means something by that.
            if part.footprint_id.startswith(("c-", "d-")):
                continue
            if transistor(wires, node) in ("npn", "nmos"):
                found = found or OneWay("base", out, wires.names[out], node, first)
                continue
            far = _carries_on(wires, node)
            there = wires.nets.get(far) if far is not None else None
            if far is None or (there is not None and there.net_class == "power"):
                return None
            if there is None or there.id in seen:
                continue
            does = load if wires.beyond(node) is not None else load or node
            if there.net_class == "ground":
                if does is not None and (found is None or found.kind == "base"):
                    alone = far if net is first and wires.kinds[node.component_ref] in _COILS | _RELAYS else None
                    found = OneWay("down", out, wires.names[out], does, first, alone)
                continue
            seen.add(there.id)
            route.append((there, far, does))
    return found


def stays_dark(doc: PerfDocument, lookup: FootprintLookup) -> tuple[Dark, ...]:
    """Every row of LEDs between a supply, or a controller's pin, and ground that its volts do not light."""
    wires = wires_of(doc, lookup)
    found = []
    for ref, id_ in wires.kinds.items():
        if id_ not in _LEDS:
            continue
        row: list[str] = []
        start = _along(wires, ref, "A", row)
        if start is None or row[:1] != [ref]:
            continue  # Another of the row is nearer to the supply, and is asked itself.
        end = _along(wires, ref, "K", row)
        if end is None or end.net_class != "ground":
            continue
        pins = [node for node in start.nodes if node in wires.names and wires.is_io(node)]
        volts = net_volts(doc, lookup, start) if start.net_class == "power" else (
            controller_volts(doc, lookup, wires.parts[pins[0].component_ref]) if len(pins) == 1 else None)
        needs = sum(led_volts(led_colour(wires.parts[one].value)) for one in row)
        if volts is not None and volts > 0 and needs - _FAINT_V * len(row) > volts:
            found.append(Dark(tuple(row), needs, start, volts))
    return tuple(found)


def _along(wires: Wires, ref: str, lead: str, row: list[str]) -> Net | None:
    """The supply, the ground or the pin's net at the end of the row on that side of an LED, which is put in
    ``row`` with those on the way. None where the row branches, or one of them is the other way round."""
    if ref not in row:
        row.append(ref)
    node = next((one for one in wires.leads(ref) if wires.names[one] == lead), None)
    for _step in range(len(wires.parts)):
        net = wires.nets.get(node) if node is not None else None
        if node is None or net is None or net.net_class != "signal":
            return net
        beside = wires.others(node)
        if len(beside) != 1:
            return None
        (other,) = beside
        if wires.is_io(other):
            return net
        far = wires.beyond(other)
        if far is None:
            if wires.kinds[other.component_ref] not in _LEDS or wires.names[other] == lead:
                return None
            far = next((one for one in wires.leads(other.component_ref) if one != other), None)
            if lead == "A":
                row.insert(0, other.component_ref)
            else:
                row.append(other.component_ref)
        node = far
    return None


def to_the_supply(doc: PerfDocument, lookup: FootprintLookup, ref: str, chip: str) -> PowerPartPayload | None:
    """The end of a coil that is on ground put on the supply; or a resistor that brings a base or a gate up."""
    one = next((it for it in one_way(doc, lookup) if it.load.component_ref == ref and it.out.component_ref == chip), None)
    if one is None:
        return None
    wires = wires_of(doc, lookup)
    if one.kind == "down" and one.far is not None:
        supplies = [net for net in doc.nets if net.net_class == "power"]
        # A second supply is there for something, and which of them this is made for is not known here.
        return None if len(supplies) != 1 else PowerPartPayload(
            ref=ref, wirings=(SupplyWiring(supplies[0].name, "power", (one.far,), supplies[0].id),), leaving=(one.far,))
    if one.kind != "base":
        return None
    own = next((net for node in wires.leads(chip) if (net := wires.nets.get(node)) is not None and net.net_class == "power"), None)
    if own is None:
        return None
    up = AddPartPayload(ref=free_reference(doc, "R", unwired=True), footprint_id="r-axial-4", value="10k")
    return PowerPartPayload(ref=chip, parts=(up,), wirings=(
        SupplyWiring(own.name, "power", (NetNode(up.ref, "1"),), own.id),
        SupplyWiring(one.net.name, one.net.net_class, (NetNode(up.ref, "2"),), one.net.id)))


__all__ = ["Dark", "OnSupply", "OneWay", "com_left_open", "com_to_the_supply", "on_supply", "one_way", "stays_dark",
           "to_the_supply"]
