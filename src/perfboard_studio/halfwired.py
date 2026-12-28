"""One wire or one small part short, where the rest of the circuit looks finished.

A regulator with the supply on its output, a 555 whose DIS is forgotten, a light sensor straight between
5 V and A0, a crystal with no capacitors, four servos on a Nano's own 5 V. Everything there is joined to
something, and none of it works on the bench.

Pure, like the rest of the engine. ``erc`` reports what this finds and ``quickfix`` mends what one click can.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Literal

from .catalog import free_reference, typed_value
from .commands import AddPartPayload, PowerPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .leadwiring import GIVERS
from .model import Net, NetNode, PerfDocument
from .pinload import Wires, reads_volts, wires_of
from .signalpin import DIVIDES
from .simparts import volts_in
from .supplyrange import inlets, net_volts

#: What a regulator of one voltage makes.
_MAKES: Mapping[str, float] = {
    "7805": 5.0, "7808": 8.0, "7809": 9.0, "7812": 12.0, "lm2940-5": 5.0, "78l05": 5.0, "mcp1700-3302": 3.3, "ld1117v33": 3.3,
}
#: What a low-dropout regulator asks for from its output to ground to hold its voltage at all, in uF: from
#: ST's LD1117, TI's LM2940 and Microchip's MCP1700 data sheets. A 7805 is steady without.
_STEADIED: Mapping[str, float] = {"ld1117v33": 10.0, "lm2940-5": 22.0, "mcp1700-3302": 1.0}
#: A regulator that is set with two resistors: neither of its supplies belongs on its ADJ.
_SET = frozenset({"lm317t", "lm337t"})
#: What stands before the names of a timer's pins, once for each timer in the chip.
_TIMERS: Mapping[str, tuple[str, ...]] = {"ne555": ("",), "tlc555": ("",), "ne556": ("1", "2")}
#: The chips a crystal stands beside with nothing for it inside, and those two pins.
_CLOCKED: Mapping[str, tuple[str, str]] = {"atmega328p": ("XTAL1", "XTAL2"), "attiny85": ("PB3", "PB4"), "attiny84": ("PB0", "PB1")}
_CRYSTALS = frozenset({"crystal-hc49us", "crystal-hc49u"})
#: Servos on a controller's own 5 V from which its regulator or the USB port gives out: a small one takes
#: 0.2 A as it moves and over half an ampere where something holds it.
_SERVOS = 3

type HalfKind = Literal["swapped", "adj", "discharge", "trigger", "threshold", "divider", "crystal", "servos", "steady"]


@dataclass(frozen=True, slots=True)
class Half:
    kind: HalfKind
    ref: str
    #: The pin it is about, and what that is called.
    node: NetNode
    name: str
    #: The net that pin is on, or for a pin on nothing the one it is told by.
    net: Net
    #: A regulator's IN; the pin of a controller that a sensor is read by; a crystal's other lead.
    other: NetNode | None = None
    other_name: str = ""
    #: Where the part that is missing goes to.
    to: Net | None = None
    #: What a regulator makes, and what is on its output instead.
    volts: float = 0.0
    there: float = 0.0
    #: The least capacitor its output wants, in uF.
    least: float = 0.0
    #: The servos on one supply.
    refs: tuple[str, ...] = ()


def half_wired(doc: PerfDocument, lookup: FootprintLookup) -> tuple[Half, ...]:
    wires = wires_of(doc, lookup)
    found: list[Half] = []
    for ref, id_ in wires.kinds.items():
        if id_ in _MAKES or id_ in _SET:
            found += _regulator(doc, lookup, wires, ref, id_)
        elif id_ in _TIMERS:
            found += _timer(wires, ref, _TIMERS[id_])
        elif id_ in DIVIDES:
            found += _divider(wires, ref)
        elif id_ in _CLOCKED:
            found += _crystal(wires, ref, _CLOCKED[id_])
    return (*found, *_servos(wires, lookup))


def _called(wires: Wires, ref: str) -> dict[str, NetNode]:
    return {wires.names[node]: node for node in wires.leads(ref)}


def _is(wires: Wires, node: NetNode, *starts: str) -> bool:
    return wires.parts[node.component_ref].footprint_id.startswith(starts)


def _regulator(doc: PerfDocument, lookup: FootprintLookup, wires: Wires, ref: str, id_: str) -> Iterator[Half]:
    pins = _called(wires, ref)
    if id_ in _SET:
        node = pins.get("ADJ")
        net = wires.nets.get(node) if node is not None else None
        if node is not None and net is not None and net.net_class == "power" and wires.others(node):
            yield Half("adj", ref, node, "ADJ", net)
        return
    out, in_ = pins.get("OUT"), pins.get("IN")
    net = wires.nets.get(out) if out is not None else None
    if out is None or in_ is None or net is None:
        return
    enters = wires.nets.get(in_)
    there = net_volts(doc, lookup, net) if net.net_class == "power" else None
    # A supply that does not say its voltage may well be the one this makes.
    if there is not None and there > _MAKES[id_] + 0.7 and (enters is None or enters.net_class != "power"):
        yield Half("swapped", ref, out, "OUT", net, in_, "IN", volts=_MAKES[id_], there=there)
        return
    least, down = _STEADIED.get(id_), pins.get("GND")
    ground = wires.nets.get(down) if down is not None else None
    if least is None or ground is None or not all(wires.others(node) for node in (out, in_)):
        return
    there_now = [_microfarads(wires.parts[one.component_ref].value) for one in wires.others(out) if _is(wires, one, "c-")]
    if None not in there_now and sum(one for one in there_now if one is not None) < least * 0.99:
        yield Half("steady", ref, out, "OUT", net, to=ground, least=least)


def _microfarads(value: str) -> float | None:
    """What a capacitor's value says, or None where it says nothing that can be read."""
    typed = typed_value(value)
    return typed[2] * 1e6 if typed is not None and typed[0] == "capacitor" else None


def _timer(wires: Wires, ref: str, which: tuple[str, ...]) -> Iterator[Half]:
    pins = _called(wires, ref)
    for each in which:
        trig, thr, dis, out = (pins.get(each + name) for name in ("TRIG", "THR", "DIS", "OUT"))
        if trig is None or thr is None or dis is None or out is None or not wires.others(out):
            continue
        driven = wires.nets[out]
        if not wires.others(trig):
            if not wires.others(thr) and not wires.others(dis):
                continue  # Nobody has begun with what times it.
            yield Half("trigger", ref, trig, wires.names[trig], driven)
            continue
        if not wires.others(thr):
            yield Half("threshold", ref, thr, wires.names[thr], driven)
            continue
        net = wires.nets[thr]
        if wires.others(dis) or not any(_is(wires, one, "c-") for one in wires.others(thr)):
            continue
        # Filled from the supply, and by nothing emptied. An OUT that fills it empties it as well.
        reached = _through(wires, net)
        if any(one.net_class == "power" for one in reached) and driven not in reached and not any(
                one.net_class == "ground" for one in reached):
            yield Half("discharge", ref, dis, wires.names[dis], net)


def _through(wires: Wires, start: Net) -> list[Net]:
    """The nets that ``start`` reaches through resistors, knobs and diodes, up to a supply or ground."""
    seen, route = [start], [start]
    while route:
        for node in route.pop().nodes:
            part = wires.parts.get(node.component_ref)
            if node not in wires.names or part is None or not (
                    part.footprint_id.startswith(("r-", "d-")) or part.symbol == "potentiometer"):
                continue
            for one in wires.leads(node.component_ref):
                net = wires.nets.get(one)
                if net is not None and net not in seen:
                    seen.append(net)
                    if net.net_class == "signal":
                        route.append(net)
    return seen


def _divider(wires: Wires, ref: str) -> Iterator[Half]:
    """A sensor that is a resistor, from a supply to a pin that reads volts, and nothing from there on."""
    leads = wires.leads(ref)
    for node in leads if len(leads) == 2 else ():
        end = next(one for one in leads if one != node)
        far = wires.nets.get(end)
        beside = [one for one in wires.others(node) if not _is(wires, one, "c-")]
        if far is None or far.net_class == "signal" or len(beside) != 1 or not wires.is_io(beside[0]):
            continue
        (pin,) = beside
        id_, name = wires.kinds[pin.component_ref], wires.names[pin]
        if id_ not in GIVERS or name not in reads_volts(id_):
            continue
        to = side_of(wires, pin.component_ref, "power" if far.net_class == "ground" else "ground")
        if to is not None:
            yield Half("divider", ref, node, name, wires.nets[node], pin, name, to)
            return


def side_of(wires: Wires, chip: str, side: Literal["power", "ground"]) -> Net | None:
    """The ground of a controller, or the supply its own pins work at."""
    volts = {name: value for name in _called(wires, chip) if (value := volts_in(name)) is not None}
    for node in sorted(wires.leads(chip), key=lambda one: volts.get(wires.names[one], 99.0)):
        net = wires.nets.get(node)
        if net is not None and net.net_class == side and (side == "ground" or wires.names[node] in volts or len(volts) == 0):
            return net
    return None


def _crystal(wires: Wires, ref: str, at: tuple[str, str]) -> Iterator[Half]:
    pins = _called(wires, ref)
    first, second = (pins.get(name) for name in at)
    ground = side_of(wires, ref, "ground")
    if first is None or second is None or ground is None:
        return
    for node in wires.others(first):
        crystal = node.component_ref
        if wires.kinds[crystal] not in _CRYSTALS:
            continue
        other = next((one for one in wires.others(second) if one.component_ref == crystal), None)
        if other is not None and not any(_is(wires, one, "c-") for lead in (first, second) for one in wires.others(lead)):
            yield Half("crystal", crystal, node, "", wires.nets[node], other, to=ground)


def _servos(wires: Wires, lookup: FootprintLookup) -> Iterator[Half]:
    fed: dict[str, list[NetNode]] = {}
    for ref, id_ in wires.kinds.items():
        if id_ == "servo-header":
            for node in inlets(wires.parts[ref], lookup):
                if (net := wires.nets.get(node)) is not None and net.net_class == "power":
                    fed.setdefault(net.id, []).append(node)
    for nodes in fed.values():
        net = wires.nets[nodes[0]]
        rest = [node for node in net.nodes if node in wires.names and node not in nodes and not _is(wires, node, "r-", "c-", "d-", "led-")]
        chips = [node for node in rest if wires.kinds[node.component_ref] in GIVERS]
        # Where a terminal, a battery or a regulator is on it as well, that may be what feeds them.
        if len(nodes) >= _SERVOS and len(chips) == len(rest) == 1:
            yield Half("servos", chips[0].component_ref, chips[0], wires.names[chips[0]], net,
                       refs=tuple(node.component_ref for node in nodes))


def the_missing_part(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> PowerPartPayload | None:
    """The resistor that makes a voltage of what a sensor does, a crystal's two capacitors or the one a
    regulator's output wants."""
    one = next((it for it in half_wired(doc, lookup) if it.ref == ref and it.kind in ("divider", "crystal", "steady")), None)
    if one is None or one.to is None:
        return None
    def end(net: Net, *nodes: NetNode) -> SupplyWiring:
        return SupplyWiring(net.name, net.net_class, nodes, net.id)
    if one.kind == "divider":
        half = AddPartPayload(ref=free_reference(doc, "R", unwired=True), footprint_id="r-axial-4", value="10k")
        return PowerPartPayload(ref=ref, parts=(half,), wirings=(
            end(one.net, NetNode(half.ref, "1")), end(one.to, NetNode(half.ref, "2"))))
    if one.kind == "steady":
        held = AddPartPayload(ref=free_reference(doc, "C", unwired=True), footprint_id="c-elec-d5-p2", value=f"{one.least:g}uF")
        return PowerPartPayload(ref=ref, parts=(held,), wirings=(
            end(one.net, NetNode(held.ref, "1")), end(one.to, NetNode(held.ref, "2"))))
    wires = wires_of(doc, lookup)
    if one.other is None:
        return None
    first = AddPartPayload(ref=free_reference(doc, "C", unwired=True), footprint_id="c-disc-p2", value="22pF")
    taken = {part.ref for part in wires.parts.values()} | {first.ref}
    number = next(k for k in range(1, len(taken) + 2) if f"C{k}" not in taken)
    second = AddPartPayload(ref=f"C{number}", footprint_id="c-disc-p2", value="22pF")
    return PowerPartPayload(ref=ref, parts=(first, second), wirings=(
        end(one.net, NetNode(first.ref, "1")), end(wires.nets[one.other], NetNode(second.ref, "1")),
        end(one.to, NetNode(first.ref, "2"), NetNode(second.ref, "2"))))


__all__ = ["Half", "half_wired", "side_of", "the_missing_part"]
