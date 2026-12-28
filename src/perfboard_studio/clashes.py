"""Two on one wire that do not agree, and more on one than it takes.

Each of these is a complete circuit with every lead on a net that exists, so nothing else has a word to
say: two sensors that both drive one pin, the 5 V of a board joined to its 3.3 V, a pin straight on the
supply, a knob that brings 5 V to an ESP32, an LED behind 10 ohms, a servo on a battery whose - is not
the controller's ground.

Pure, like the rest of the engine. ``erc`` reports what this finds and ``quickfix`` parts them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Literal

from .catalog import catalog_part_of
from .commands import PowerPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .leadwiring import GIVERS, RECIPES
from .ledcolour import led_colour
from .mixups import pins_on
from .model import Net, NetNode, PerfDocument, supply_kind
from .pinload import READS_ONLY, Wires, only_from_a_pin, presses, wires_of
from .resistorcode import parse_resistance
from .siglevel import MOST_V, RISES, TAKES_5V, controller_volts
from .simparts import led_volts, volts_in
from .spiwiring import spi_pins
from .supplyrange import net_volts

#: ``outputs``: two parts that both drive a wire, or two pins of one controller. ``supplies``: two of a
#: controller's own voltages on one net. ``held``: a program's pin straight on a supply or on ground.
#: ``high``: a knob or a switch that brings a 3.3 V controller more. ``bright``: a resistor that lets an
#: LED have more than it takes. ``dim``: one that leaves it nothing to see by. ``apart``: a part a controller talks to, on a ground that is not joined to
#: the controller's.
type ClashKind = Literal["outputs", "supplies", "held", "high", "bright", "dim", "apart"]


@dataclass(frozen=True, slots=True)
class Clash:
    kind: ClashKind
    #: The two leads, each with its part's name and its own. For ``bright`` and ``dim`` the resistor's and the LED's.
    node: NetNode
    lead: str
    other: NetNode
    other_lead: str
    net: Net
    #: What the wire has, where that is what is wrong, and what an LED gets in milliamperes.
    volts: float = 0.0
    milliamps: float = 0
    #: The controller's ground, where that is what is apart: ``node`` and ``other`` are the ground pins
    #: then, and the names those of the signal between the two.
    ground: Net | None = None


#: Outputs that drive their wire both ways. ``RISES`` has the ones that reach 5 V; these stay under 3.3.
_ALSO_DRIVE = {"hc-sr501": ("OUT",), "lm35": ("VOUT",), "tmp36": ("VOUT",), "adafruit-max9814": ("OUT",)}
#: The most a 5 mm or a 3 mm LED is let have. Their sheets say 30 mA for as long as you like; a resistor is
#: 5 % off and nobody measures a supply.
_LED_MA = 35
_LEDS = frozenset({"led-5mm", "led-3mm"})
#: Less than this does not show in a lit room: 15k at 5 V, where 330 ohms were meant.
_SEEN_MA = 0.25
#: What a pin of a controller has inside, in ohms: 0.9 V down at 20 mA by the ATmega328P's sheet at most.
_PIN_OHMS = 25.0
#: Two supplies further apart than this are not one.
_SAME_V = 0.4


def clashes(doc: PerfDocument, lookup: FootprintLookup) -> tuple[Clash, ...]:
    wires = wires_of(doc, lookup)
    if not any(id_ in GIVERS for id_ in wires.kinds.values()):
        return ()
    volts = {ref: controller_volts(doc, lookup, wires.parts[ref]) for ref, id_ in wires.kinds.items() if id_ in GIVERS}
    found: list[Clash] = []
    for net in doc.nets:
        nodes = [node for node in net.nodes if node in wires.names]
        found += _supplies(wires, net, nodes) if net.net_class != "signal" else _outputs(wires, net, nodes)
        found += _held(wires, net, nodes)
    known: dict[str, float | None] = {}

    def carries(net: Net) -> float | None:
        if net.id not in known:
            known[net.id] = 0.0 if net.net_class == "ground" else net_volts(doc, lookup, net) if net.net_class == "power" else None
        return known[net.id]

    for ref, id_ in wires.kinds.items():
        if id_ in _LEDS:
            found += _bright(wires, ref, volts, carries)
        elif wires.parts[ref].symbol == "potentiometer" or any(presses(wires, node) for node in wires.leads(ref)):
            found += _high(wires, ref, volts, carries)
    found += _apart(wires)
    return tuple(found)


type _Carries = Callable[[Net], float | None]


def _role(wires: Wires, node: NetNode) -> str:
    part = wires.parts[node.component_ref]
    known = catalog_part_of(part.footprint_id, part.value)
    return "" if known is None else dict(known.pin_roles).get(node.pin, "")


def _supplies(wires: Wires, net: Net, nodes: list[NetNode]) -> Iterator[Clash]:
    named = [(node, volts) for node in nodes if wires.kinds[node.component_ref] in GIVERS
             and _role(wires, node) in ("power-out", "power") and (volts := volts_in(wires.names[node])) is not None]
    for node, volts in named[1:]:
        first, its = named[0]
        if abs(volts - its) > _SAME_V:
            yield Clash("supplies", first, wires.names[first], node, wires.names[node], net)
            return


def _held(wires: Wires, net: Net, nodes: list[NetNode]) -> Iterator[Clash]:
    """One that only reads, or can read a voltage, may be there to look at the supply."""
    gives = {"ground": ("ground",), "power": ("power", "power-out")}.get(net.net_class, ())
    givers = [node for node in nodes if _role(wires, node) in gives]
    if nodes and only_from_a_pin(wires, nodes[0]):
        return
    for node in nodes:
        id_ = wires.kinds[node.component_ref]
        if id_ not in GIVERS or _role(wires, node) != "io":
            continue
        name = wires.names[node]
        source = next((one for one in givers), None)
        if source is None or name in GIVERS[id_].analog or name in READS_ONLY.get(id_, ()):
            continue
        yield Clash("held", node, name, source, wires.names[source], net)


def _apart(wires: Wires) -> Iterator[Clash]:
    """Once for two grounds, whatever is on them. A coil or a resistor between the two joins them."""
    grounds: dict[str, list[NetNode]] = {}
    ends = {one: {net.id for ref, part in wires.parts.items() if part.symbol in ("battery", "jack")
                  for node in wires.leads(ref) if wires.names[node] == one and (net := wires.nets.get(node)) is not None}
            for one in ("+", "-")}
    # A second battery's - drawn to what it feeds is a net of no name; where another's + is on it as well,
    # the two are in series.
    minus = ends["-"] - ends["+"]
    for node in wires.names:
        net = wires.nets.get(node)
        if net is not None and (net.net_class == "ground" or (net.net_class == "signal" and net.id in minus)):
            grounds.setdefault(node.component_ref, []).append(node)
    if len({wires.nets[node].id for nodes in grounds.values() for node in nodes}) < 2:
        return
    joined = [{wires.nets[node].id for node in nodes} for ref, nodes in grounds.items() if len(wires.leads(ref)) == 2]
    told = set()
    for ref, nodes in grounds.items():
        # What only lies between two wires has no ground of its own.
        if wires.parts[ref].footprint_id.startswith(("r-", "c-", "d-", "l-")):
            continue
        mine = {wires.nets[node].id for node in nodes}
        for lead in wires.leads(ref):
            net = wires.nets.get(lead)
            if net is None or net.net_class != "signal" or net.id in minus or supply_kind(wires.names[lead]) is not None:
                continue
            for pin in pins_on(wires, lead):
                theirs = [node for node in grounds.get(pin.component_ref, ()) if node.component_ref != ref]
                its = {wires.nets[node].id for node in theirs}
                if not its or its & mine or any(one & mine and one & its for one in joined) or (pair := frozenset(its | mine)) in told:
                    continue
                told.add(pair)
                yield Clash("apart", nodes[0], wires.names[lead], theirs[0], wires.names[pin], wires.nets[nodes[0]],
                            ground=wires.nets[theirs[0]])


def _outputs(wires: Wires, net: Net, nodes: list[NetNode]) -> Iterator[Clash]:
    drive = []
    for node in nodes:
        id_, name = wires.kinds[node.component_ref], wires.names[node]
        # On SPI each lets go of the wire while another is asked.
        if name in (*RISES.get(id_, ()), *_ALSO_DRIVE.get(id_, ())) and name not in {one.upper() for one in spi_pins(id_)}:
            drive.append(node)
    if len(drive) > 1:
        yield Clash("outputs", drive[0], wires.names[drive[0]], drive[1], wires.names[drive[1]], net)
    pins: dict[str, NetNode] = {}
    for node in nodes:
        if wires.kinds[node.component_ref] not in GIVERS or _role(wires, node) != "io":
            continue
        first = pins.setdefault(node.component_ref, node)
        if first != node and wires.names[first] != wires.names[node]:
            yield Clash("outputs", first, wires.names[first], node, wires.names[node], net)
            return


def _high(wires: Wires, ref: str, volts: dict[str, float | None], carries: _Carries) -> Iterator[Clash]:
    leads = wires.leads(ref)
    ends = [(node, given) for node in leads if (net := wires.nets.get(node)) is not None and net.net_class == "power"
            and (given := carries(net)) is not None and given > MOST_V + _SAME_V]
    for node in leads:
        for pin in wires.others(node) if ends and node not in [end for end, _given in ends] else ():
            takes = volts.get(pin.component_ref)
            if takes is not None and takes <= MOST_V and wires.is_io(pin) and wires.names[pin] not in TAKES_5V.get(
                    wires.kinds[pin.component_ref], ()):
                end, given = ends[0]
                yield Clash("high", end, wires.names[end], pin, wires.names[pin], wires.nets[end], volts=given)
                return


def _bright(wires: Wires, ref: str, volts: dict[str, float | None], carries: _Carries) -> Iterator[Clash]:
    leads = wires.leads(ref)
    if len(leads) != 2:
        return
    ends: list[tuple[float, float]] = []
    resistor = None
    for node in leads:
        beside = wires.others(node)
        if len(beside) == 1 and (far := wires.beyond(beside[0])) is not None and resistor is None:
            resistor, node = beside[0], far
            beside = wires.others(far)
        net = wires.nets.get(node)
        pins = [one for one in beside if wires.is_io(one)]
        given = carries(net) if net is not None and net.net_class != "signal" else None
        if given is not None:
            ends.append((given, 0.0))
        elif len(pins) == 1 and (high := volts.get(pins[0].component_ref)) is not None:
            ends.append((high, _PIN_OHMS))
    if resistor is None or len(ends) != 2:
        return
    ohms = parse_resistance(wires.parts[resistor.component_ref].value)
    pinned = [one for one in ends if one[1]]
    fixed = [one[0] for one in ends if not one[1]]
    # A pin is as low as ground when it is not high, so it is the other end that says which it is.
    across = abs(ends[0][0] - ends[1][0]) if not pinned else max(pinned[0][0], *fixed) if len(pinned) == 1 else max(pinned)[0]
    if ohms is None:
        return
    left = across - led_volts(led_colour(wires.parts[ref].value))
    milliamps = 1000 * left / max(ohms + sum(one[1] for one in ends), 0.1)
    if milliamps > _LED_MA or (left > _SAME_V and milliamps < _SEEN_MA):
        bright = milliamps > _LED_MA
        lead = next(node for node in leads if resistor in wires.others(node))
        yield Clash("bright" if bright else "dim", resistor, wires.names[resistor], lead, wires.names[lead], wires.nets[lead], volts=across,
                    milliamps=round(milliamps) if bright else round(milliamps, 2))


def on_its_own_pin(doc: PerfDocument, lookup: FootprintLookup, clash: Clash) -> PowerPartPayload | None:
    """The second of two outputs taken off the wire, and put on a pin of the controller that is free."""
    wires = wires_of(doc, lookup)
    chip = next((node.component_ref for node in clash.net.nodes if wires.kinds.get(node.component_ref) in GIVERS), "")
    if not chip or clash.other.component_ref == chip:
        return None
    id_ = wires.kinds[chip]
    analog = any(clash.other_lead in recipe.analog for recipe in RECIPES.get(wires.kinds[clash.other.component_ref], ())) or (
        any(node.component_ref == chip and wires.names.get(node) in GIVERS[id_].analog for node in clash.net.nodes))
    pins = GIVERS[id_].analog if analog else tuple(name for name in GIVERS[id_].digital if name not in READS_ONLY.get(id_, ()))
    theirs = {wires.names[node]: node for node in wires.leads(chip)}
    free = next((theirs[name] for name in pins if name in theirs and theirs[name] not in wires.nets), None)
    if free is None:
        return None
    name = f"{clash.other.component_ref}_{clash.other_lead}"
    if name.upper() in {net.name.strip().upper() for net in doc.nets}:
        return None
    return PowerPartPayload(ref=clash.other.component_ref, wirings=(SupplyWiring(name, "signal", (clash.other, free)),),
                            signals_of=chip, leaving=(clash.other,))


def at_its_own_volts(doc: PerfDocument, lookup: FootprintLookup, clash: Clash) -> PowerPartPayload | None:
    """The end of a knob or a switch that is on 5 V, on what the controller itself runs on."""
    wires = wires_of(doc, lookup)
    chip = clash.other.component_ref
    out = next((node for node in wires.leads(chip) if (volts := volts_in(wires.names[node])) is not None
                and volts <= MOST_V and _role(wires, node) == "power-out"), None)
    if out is None:
        return None
    net = wires.nets.get(out)
    if net is not None and (net.net_class != "power" or net.id == clash.net.id):
        return None
    ends = tuple(node for node in wires.leads(clash.node.component_ref)
                 if (on := wires.nets.get(node)) is not None and on.id == clash.net.id)
    name = net.name if net is not None else wires.names[out]
    if net is None and name.upper() in {one.name.strip().upper() for one in doc.nets}:
        return None
    return PowerPartPayload(ref=clash.node.component_ref, wirings=(
        SupplyWiring(name, "power", ends if net is not None else (out, *ends), net.id if net is not None else None),),
        leaving=ends)


__all__ = ["Clash", "ClashKind", "at_its_own_volts", "clashes", "on_its_own_pin"]
