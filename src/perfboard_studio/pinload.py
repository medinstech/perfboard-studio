"""What a circuit asks of a controller's pin, where that pin cannot do it.

A pin is a small thing: it gives tens of milliamperes, some can only be read, some only know high and
low, and a few are taken by the chip itself. A circuit that forgets which is which looks right on the
sheet, passes every check of the board, and does nothing, or takes the pin with it. These are the
mistakes first circuits are made of: a motor on D3, a transistor with nothing before its base, an LED
on GPIO34, a potentiometer on D2.

Only a wire straight from a pin to a part is judged, or one through a resistor to what the pin is to
drive. Where anything else is on that wire, whoever drew it may mean it to do the work.

Pure, like the rest of the engine. ``erc`` reports what this finds and ``quickfix`` mends it.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from .catalog import catalog_part_of
from .commands import PowerPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .i2caddress import on_i2c
from .leadwiring import GIVERS, RECIPES, kind_of
from .model import ComponentInstance, Net, NetNode, PerfDocument, SchematicPart, pin_name_of
from .signalpin import DIVIDES, READ_AS_VOLTS, TOLD, signal_choices
from .system import circuit_parts

type _Part = ComponentInstance | SchematicPart

#: ``load``: more current than a pin has. ``base``: a transistor's base with nothing to hold its
#: current down. ``driven``: a part that waits to be driven by a pin that is only read. ``open``: a
#: button on such a pin, which has no pull-up inside. ``dropped``: a button up to a supply that nothing
#: brings down again. ``volts``: a voltage on a pin that knows only high and low. ``memory``: a pin the
#: chip reads its own program over. ``high`` and ``low``: something that holds a pin so while the chip
#: starts, where that pin decides how it does.
type AskKind = Literal["load", "base", "driven", "open", "dropped", "volts", "memory", "high", "low"]


@dataclass(frozen=True, slots=True)
class PinAsk:
    kind: AskKind
    #: The part that asks, and its lead on the wire.
    ref: str
    lead: NetNode
    controller: str
    pin: NetNode
    pin_name: str
    net: Net
    #: The supply a ``dropped`` button goes up to.
    supply: Net | None = None


#: What takes more than a pin has, a coil or a loudspeaker's 8 ohms, by any lead of it.
_LOADS = frozenset({
    "dc-motor-130", "vibration-motor", "water-pump-3v", "fan-5v", "fan-12v", "solenoid-lock-12v", "solenoid-valve-12v",
    "buzzer-passive-12mm", "speaker-40mm",
})
#: The same, by its coil's two only: a relay's contacts are somebody else's circuit.
_COILS = frozenset({"srd-05vdc-sl-c", "srd-12vdc-sl-c"})

#: Pins with no way to drive a wire and no pull-up inside, from the chips' own sheets.
READS_ONLY: Mapping[str, frozenset[str]] = {
    "arduino-nano": frozenset({"A6", "A7"}),
    "esp32-devkitc": frozenset({"IO34", "IO35", "VP", "VN"}),
    "esp32-devkit-v1": frozenset({"D34", "D35", "VP", "VN"}),
    **dict.fromkeys(("nodemcu-devkit-1.0", "wemos-d1-mini"), frozenset({"A0"})),
}
#: Pins on the wires between the chip and the flash its program is in, where the board brings them out.
ON_ITS_MEMORY: Mapping[str, frozenset[str]] = {
    "esp32-devkitc": frozenset({"D0", "D1", "D2", "D3", "CMD", "CLK"}),
    "nodemcu-devkit-1.0": frozenset({"SD0", "SD1", "CMD", "CLK"}),
}
#: Pins a chip looks at as it starts. Held high, an ESP32's GPIO12 gives its flash 1.8 V and an ESP8266's
#: GPIO15 stops it; held low, GPIO0 (and an ESP8266's GPIO2) makes either wait for a program. By
#: Espressif's page on each chip's boot mode. The board's own small resistors have them right.
_NOT_HIGH: Mapping[str, frozenset[str]] = {
    "esp32-devkitc": frozenset({"IO12"}), "esp32-devkit-v1": frozenset({"D12"}),
    "nodemcu-devkit-1.0": frozenset({"D8"}), "wemos-d1-mini": frozenset({"CS/D8"}),
}
_NOT_LOW: Mapping[str, frozenset[str]] = {
    "esp32-devkitc": frozenset({"IO0"}), **dict.fromkeys(("nodemcu-devkit-1.0", "wemos-d1-mini"), frozenset({"D3", "D4"})),
    "esp32-s3-devkitc-1": frozenset({"IO0"}), "esp32-c3-devkitm-1": frozenset({"IO9"}),
}
#: Outputs that are low until something happens.
_LOW_AT_REST: Mapping[str, tuple[str, ...]] = {"hc-sr501": ("OUT",), "ttp223-touch": ("SIG",), "hc-sr04": ("ECHO",)}
#: Pins that read a voltage beyond the ones ``leadwiring`` gives out for it: the I2C's two, an ESP32's
#: second converter, which stands still while Wi-Fi is on, and a pin that decides how a chip starts.
_ALSO_READS: Mapping[str, tuple[str, ...]] = {
    "arduino-nano": ("A4", "A5"),
    "sparkfun-pro-micro": ("D4", "D6", "D8", "D9", "D10"),
    "atmega328p": ("PC4", "PC5"),
    "esp32-devkitc": ("VP", "VN", *(f"IO{n}" for n in (0, 2, 4, 12, 13, 14, 15, 25, 26, 27))),
    "esp32-devkit-v1": ("VP", "VN", *(f"D{n}" for n in (2, 4, 12, 13, 14, 15, 25, 26, 27))),
    "esp32-s3-devkitc-1": tuple(f"IO{n}" for n in (3, *range(8, 21))),
    "esp32-c3-devkitm-1": ("IO2", "IO5"),
    "seeed-xiao-esp32c3": ("D0", "D3"),
}
#: Controllers whose pins can be held up from inside and not down.
_ONLY_UP = frozenset({
    "arduino-nano", "sparkfun-pro-mini", "sparkfun-pro-micro", "atmega328p", "attiny85", "nodemcu-devkit-1.0", "wemos-d1-mini",
})


def reads_volts(id_: str) -> frozenset[str]:
    """The pins of a controller ``analogRead`` works on, by their names."""
    giver = GIVERS.get(id_)
    return frozenset() if giver is None else frozenset((*giver.analog, *_ALSO_READS.get(id_, ())))


@dataclass(slots=True)
class Wires:
    """The circuit as this reads it: each lead's name, each pin's net."""

    parts: dict[str, _Part]
    kinds: dict[str, str]
    names: dict[NetNode, str]
    nets: dict[NetNode, Net]

    def others(self, node: NetNode) -> list[NetNode]:
        """What else that exists is on a pin's net."""
        net = self.nets.get(node)
        return [] if net is None else [one for one in net.nodes if one != node and one in self.names]

    def beyond(self, node: NetNode) -> NetNode | None:
        """The other end of the resistor ``node`` is one end of."""
        if not self.parts[node.component_ref].footprint_id.startswith("r-"):
            return None
        ends = [one for one in self.names if one.component_ref == node.component_ref and one != node]
        return ends[0] if len(ends) == 1 else None

    def is_io(self, node: NetNode) -> bool:
        """A pin of a controller that a program has, and not a supply or a reset."""
        part = self.parts[node.component_ref]
        known = catalog_part_of(part.footprint_id, part.value)
        return known is not None and dict(known.pin_roles).get(node.pin) in ("io", "in")

    def leads(self, ref: str) -> list[NetNode]:
        return [node for node in self.names if node.component_ref == ref]


def wires_of(doc: PerfDocument, lookup: FootprintLookup) -> Wires:
    parts: dict[str, _Part] = {}
    for part in circuit_parts(doc):
        parts.setdefault(part.ref, part)
    names = {}
    for part in parts.values():
        footprint = lookup(part.footprint_id)
        for pin in footprint.pins if footprint is not None else ():
            names[NetNode(part.ref, pin.number)] = (pin_name_of(part, pin) or "").strip().upper()
    return Wires(parts, {ref: kind_of(part) for ref, part in parts.items()}, names,
                  {node: net for net in doc.nets for node in net.nodes})


def pin_asks(doc: PerfDocument, lookup: FootprintLookup) -> tuple[PinAsk, ...]:
    """Every such pin, each part once for one controller."""
    wires = wires_of(doc, lookup)
    found: dict[tuple[str, str, str], PinAsk] = {}
    for controller, id_ in wires.kinds.items():
        if id_ not in GIVERS:
            continue
        for pin in wires.leads(controller):
            net, name = wires.nets.get(pin), wires.names[pin]
            rest = [node for node in wires.others(pin) if node.component_ref != controller]
            if net is None or not rest or not wires.is_io(pin):
                continue
            asks: list[tuple[AskKind, NetNode, Net | None]] = ([("memory", rest[0], None)] if name in ON_ITS_MEMORY.get(id_, ()) else
                    [] if net.net_class != "signal" else _asked(wires, id_, name, pin, rest))
            for kind, lead, supply in asks:
                found.setdefault((kind, lead.component_ref, controller), PinAsk(
                    kind, lead.component_ref, lead, controller, pin, name, net, supply))
    return tuple(found.values())


def _asked(
    wires: Wires, id_: str, name: str, pin: NetNode, rest: list[NetNode],
) -> list[tuple[AskKind, NetNode, Net | None]]:
    # Two pins of the controller on one wire: the other may be the one that does it.
    alone = len(rest) == len(wires.others(pin))
    asks: list[tuple[AskKind, NetNode, Net | None]] = []
    only_read = name in READS_ONLY.get(id_, ())
    if only_read and alone and (driven := _driven(wires, rest)) is not None:
        return [("driven", driven, None)]
    if all(is_coil(wires, node) or _stores(wires, node) for node in rest):
        asks += [("load", node, None) for node in rest if is_coil(wires, node)]
    if not only_read:
        asks += [("base", node, None) for node in rest if transistor(wires, node) in ("npn", "pnp")]
    if alone and all(presses(wires, node) or _stores(wires, node) for node in rest):
        for node in rest:
            ways = {net.net_class: net for one in wires.leads(node.component_ref)
                    if (net := wires.nets.get(one)) is not None and pin not in net.nodes} if presses(wires, node) else {}
            if "power" in ways and "ground" not in ways and (id_ in _ONLY_UP or only_read):
                asks.append(("dropped", node, ways["power"]))
            elif "ground" in ways and "power" not in ways and only_read:
                asks.append(("open", node, None))
    asks += _starts(wires, id_, name, rest)
    if alone and name not in reads_volts(id_):
        asks += [("volts", node, None) for node in rest if _gives_volts(wires, node)]
    return asks


def _starts(wires: Wires, id_: str, name: str, rest: list[NetNode]) -> list[tuple[AskKind, NetNode, Net | None]]:
    """A resistor to the wrong side of a pin the chip starts by, a transistor's base behind one, or an
    output that is low until something happens."""
    for node in rest:
        far = wires.beyond(node)
        there = wires.nets.get(far) if far is not None else None
        if name in _NOT_HIGH.get(id_, ()) and there is not None and there.net_class == "power":
            return [("high", node, None)]
        if name in _NOT_LOW.get(id_, ()) and (
                (there is not None and there.net_class == "ground")
                or (far is not None and any(transistor(wires, one) == "npn" for one in wires.others(far)))
                or wires.names[node] in _LOW_AT_REST.get(wires.kinds[node.component_ref], ())):
            return [("low", node, None)]
    return []


def is_coil(wires: Wires, node: NetNode) -> bool:
    """An end of a motor, a fan, a loudspeaker or a relay's coil."""
    id_ = wires.kinds[node.component_ref]
    return id_ in _LOADS or (id_ in _COILS and wires.names[node] == "COIL")


def _stores(wires: Wires, node: NetNode) -> bool:
    """A capacitor or a diode: it is beside what does the work, and does none."""
    return wires.parts[node.component_ref].footprint_id.startswith(("c-", "d-"))


def transistor(wires: Wires, node: NetNode) -> str:
    """Which kind of transistor ``node`` turns on, or nothing for any other lead."""
    part = wires.parts[node.component_ref]
    known = catalog_part_of(part.footprint_id, part.value)
    kind = part.symbol or (known.symbol if known is not None else None) or ""
    return kind if wires.names[node] == {"npn": "B", "pnp": "B", "nmos": "G", "pmos": "G"}.get(kind) else ""


def only_from_a_pin(wires: Wires, node: NetNode) -> bool:
    """Whether a wire called a supply or a ground has nothing on it that is one: parts that take it,
    and a program's pin. Joining a sensor's VDD to a pin gives the wire that name."""
    roles = []
    for one in (node, *wires.others(node)):
        part = wires.parts[one.component_ref]
        known = catalog_part_of(part.footprint_id, part.value)
        role = "" if known is None else dict(known.pin_roles).get(one.pin, "")
        if role not in ("power", "ground", "io", "in") or (role in ("power", "ground") and wires.kinds[one.component_ref] in GIVERS):
            return False
        roles.append(role)
    return "io" in roles


def is_worked(wires: Wires, node: NetNode) -> bool:
    """A lead of what a transistor switches: a motor, a coil, a light, a buzzer."""
    return is_coil(wires, node) or _plain(wires, node)


def _plain(wires: Wires, node: NetNode) -> bool:
    """A lead of something plain that a pin works by itself: a light, a buzzer, a digit."""
    return any(one.word in ("LED", "BUZZER", "DIGIT", "BAR", "LCD") for one in RECIPES.get(wires.kinds[node.component_ref], ()))


def _driven(wires: Wires, rest: list[NetNode]) -> NetNode | None:
    """What a pin's wire drives, straight or through a resistor, where nothing on it could be
    driving it instead."""
    first = None
    for node in rest:
        far = wires.beyond(node)
        net = wires.nets.get(far) if far is not None else None
        ends = [node] if far is None else [] if net is None or net.net_class != "signal" else wires.others(far)
        for end in ends:
            if is_coil(wires, end) or transistor(wires, end) or _plain(wires, end) or _listens(wires, end):
                first = first or end
            elif not _stores(wires, end) and wires.beyond(end) is None:
                return None
    return first


def _listens(wires: Wires, node: NetNode) -> bool:
    """A lead of a module that a program has to drive: an input of it, or a wire both talk on."""
    id_, name = wires.kinds[node.component_ref], wires.names[node]
    return name in TOLD.get(id_, ()) or (name in ("SDA", "SCL") and on_i2c(id_))


def presses(wires: Wires, node: NetNode) -> bool:
    return any(one.word in ("BUTTON", "SWITCH", "SENSOR") and one.digital
               for one in RECIPES.get(wires.kinds[node.component_ref], ()))


def _gives_volts(wires: Wires, node: NetNode) -> bool:
    id_, name = wires.kinds[node.component_ref], wires.names[node]
    return id_ in DIVIDES or name in READ_AS_VOLTS.get(id_, ())


def _ask(doc: PerfDocument, lookup: FootprintLookup, ref: str, kinds: tuple[AskKind, ...]) -> PinAsk | None:
    return next((one for one in pin_asks(doc, lookup) if one.ref == ref and one.kind in kinds), None)


def to_another_pin(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> PowerPartPayload | None:
    """The wire a part has on a pin that cannot do it, on the first free one that can."""
    ask = _ask(doc, lookup, ref, ("driven", "open", "volts", "memory", "high", "low"))
    if ask is None:
        return None
    wires = wires_of(doc, lookup)
    id_ = wires.kinds[ask.controller]
    volts = ask.kind == "volts" or (ask.kind == "memory" and _gives_volts(wires, ask.lead))
    pins = GIVERS[id_].analog if volts else tuple(
        name for name in GIVERS[id_].digital if name not in READS_ONLY.get(id_, ()))
    theirs = {wires.names[node]: node for node in wires.leads(ask.controller)}
    free = next((theirs[name] for name in pins if name in theirs and theirs[name] not in wires.nets), None)
    return None if free is None else PowerPartPayload(
        ref=ref, wirings=(SupplyWiring(ask.net.name, ask.net.net_class, (free,), ask.net.id),),
        signals_of=ask.controller, leaving=(ask.pin,))


def by_a_transistor(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> PowerPartPayload | None:
    """A load taken off the pin it is straight on, and wired the way it is switched: the pin that
    had it keeps it, so a program that names that pin still does."""
    ask = _ask(doc, lookup, ref, ("load",))
    if ask is None:
        return None
    own = {node for net in doc.nets for node in net.nodes if node.component_ref == ref}
    if any(node not in own and node != ask.pin for node in ask.net.nodes):
        return None
    leaving = (*sorted(own, key=lambda node: node.pin), ask.pin)
    bare = dataclasses.replace(doc, nets=tuple(
        dataclasses.replace(net, nodes=tuple(node for node in net.nodes if node not in leaving)) for net in doc.nets))
    choice = next((one for one in signal_choices(bare, lookup, ref) if one.controller == ask.controller and one.payload.parts), None)
    if choice is None:
        return None
    given = [node for wiring in choice.payload.wirings if wiring.net_class == "signal"
             for node in wiring.nodes if node.component_ref == ask.controller]
    wirings = choice.payload.wirings
    if len(given) == 1:
        wirings = tuple(dataclasses.replace(
            wiring, nodes=tuple(ask.pin if node == given[0] else node for node in wiring.nodes)) for wiring in wirings)
    return dataclasses.replace(choice.payload, wirings=wirings, leaving=leaving)


__all__ = ["ON_ITS_MEMORY", "READS_ONLY", "AskKind", "PinAsk", "Wires", "by_a_transistor", "pin_asks", "presses", "reads_volts",
           "to_another_pin", "transistor", "wires_of"]
