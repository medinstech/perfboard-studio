"""A transistor on the supply's side that its controller cannot switch off.

A PNP or a P-channel MOSFET between a supply and a load goes off when its base or gate is brought up to
that supply. A pin of 5 V cannot do that on 12 V, nor one of 3.3 V on 5: the transistor stays on whatever
the program says, and the supply pushes a current into the pin through the resistor between them. What
does it is a small NPN that pulls the base down for the pin, with a resistor that brings it up again.

Pure, like the rest of the engine. ``erc`` reports what this finds and ``quickfix`` mends it.
"""

from __future__ import annotations

from dataclasses import dataclass

from .catalog import catalog_part, free_reference
from .commands import AddPartPayload, PowerPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .model import Net, NetNode, PerfDocument
from .pinload import Wires, transistor, wires_of
from .siglevel import controller_volts
from .simparts import volts_in

#: How far under its supply a base or a gate has to stay for the transistor to be on for certain. A PNP is
#: with 0.7 V; the P-channel MOSFETs sold with legs may ask for 2, and less than that is not said of them.
_ON_BY = {"pnp": ("E", 0.8), "pmos": ("S", 2.0)}
_NPN = "bc547"


@dataclass(frozen=True, slots=True)
class StaysOn:
    ref: str
    #: Its base or gate, and the lead that is on the supply, with what that is called.
    control: NetNode
    supplied: NetNode
    lead: str
    supply: Net
    volts: float
    controller: str
    pin: NetNode
    pin_name: str
    #: What the pin gives when it is high.
    high: float
    #: The net the pin is on, and the resistor between that and the base or gate.
    net: Net
    resistor: NetNode | None


def stay_on(doc: PerfDocument, lookup: FootprintLookup) -> tuple[StaysOn, ...]:
    """Every such transistor whose supply's voltage is known, straight on a pin or behind a resistor."""
    wires = wires_of(doc, lookup)
    high = {ref: volts for ref, part in wires.parts.items()
            if (volts := controller_volts(doc, lookup, part)) is not None}
    found = []
    for control in wires.names if high else ():
        way = _ON_BY.get(transistor(wires, control))
        net = wires.nets.get(control)
        if way is None or net is None or net.net_class != "signal":
            continue
        lead, gap = way
        supplied = next((node for node in wires.leads(control.component_ref) if wires.names[node] == lead), None)
        supply = wires.nets.get(supplied) if supplied is not None else None
        if supplied is None or supply is None or supply.net_class != "power":
            continue
        volts = supply.voltage_v if supply.voltage_v is not None else volts_in(supply.name)
        if volts is None:
            continue
        for on, resistor in _reached(wires, control, net):
            pin = next((node for node in on.nodes if node in wires.names and node.component_ref in high
                        and wires.is_io(node)), None)
            if pin is not None and volts - high[pin.component_ref] >= gap:
                found.append(StaysOn(control.component_ref, control, supplied, lead, supply, volts, pin.component_ref,
                                     pin, wires.names[pin], high[pin.component_ref], on, resistor))
                break
    return tuple(found)


def _reached(wires: Wires, control: NetNode, net: Net) -> list[tuple[Net, NetNode | None]]:
    """The net a base or gate is on, and the signals behind one resistor from it, each with that
    resistor's end on it."""
    reached: list[tuple[Net, NetNode | None]] = [(net, None)]
    for node in wires.others(control):
        far = wires.beyond(node)
        there = wires.nets.get(far) if far is not None else None
        if there is not None and there.net_class == "signal" and there is not net:
            reached.append((there, far))
    return reached


def by_a_small_npn(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> PowerPartPayload | None:
    """An NPN between the pin and the base or gate, with the resistors it needs. The pin keeps its net,
    so a program that names it still does; only what is high turns the load on now. None where the
    controller has no ground yet, something else is on the pin's wire, or a gate would get more than
    the 20 V it stands."""
    one = next((it for it in stay_on(doc, lookup) if it.ref == ref), None)
    wires = wires_of(doc, lookup)
    npn = catalog_part(_NPN)
    if one is None or npn is None:
        return None
    ground = next((net for net in doc.nets if net.net_class == "ground"
                   and any(node.component_ref == one.controller for node in net.nodes)), None)
    # Without a resistor of its own the base of a PNP would go to ground through the new transistor.
    if ground is None or (one.lead == "E" and one.resistor is None) or (one.lead == "S" and one.volts > 18):
        return None

    def brings_up(node: NetNode) -> bool:
        far = wires.beyond(node)
        return far is not None and wires.nets.get(far) is one.supply

    moved = [node for node in one.net.nodes if node != one.pin]
    if any(node not in (one.control, one.resistor) and not brings_up(node) for node in moved):
        return None
    control_net = wires.nets[one.control]
    held = any(brings_up(node) for node in (*moved, *control_net.nodes) if node in wires.names)
    base = free_reference(doc, "R", unwired=True)
    small = AddPartPayload(
        ref=free_reference(doc, "Q", unwired=True), footprint_id=npn.footprint_id, value=npn.placed_value,
        pin_names=npn.pin_names, symbol=npn.symbol, pin_roles=npn.pin_roles)
    legs = {name: NetNode(small.ref, number) for number, name in npn.pin_names}
    parts = [small, AddPartPayload(ref=base, footprint_id="r-axial-4", value="4.7k")]
    names = {net.name.strip().upper() for net in doc.nets}
    low = next(name for n in range(1, len(names) + 2)
               if (name := f"{ref}_DOWN" + (f"_{n}" if n > 1 else "")).upper() not in names)
    wirings = [
        SupplyWiring(one.net.name, one.net.net_class, (NetNode(base, "1"),), one.net.id),
        SupplyWiring(f"{small.ref}_B", "signal", (NetNode(base, "2"), legs["B"])),
        SupplyWiring(low, "signal", (*moved, legs["C"])),
        SupplyWiring(ground.name, "ground", (legs["E"],), ground.id),
    ]
    if not held:
        used = {*wires.parts, *(node.component_ref for net in doc.nets for node in net.nodes), base}
        up = next(name for n in range(1, len(used) + 2) if (name := f"R{n}") not in used)
        parts.append(AddPartPayload(ref=up, footprint_id="r-axial-4", value="10k"))
        wirings.append(SupplyWiring(one.supply.name, "power", (NetNode(up, "1"),), one.supply.id))
        # Beside the transistor's own two legs, whatever resistor its base has.
        if one.resistor is None:
            wirings[2] = SupplyWiring(low, "signal", (*moved, legs["C"], NetNode(up, "2")))
        else:
            wirings.append(SupplyWiring(control_net.name, control_net.net_class, (NetNode(up, "2"),), control_net.id))
    return PowerPartPayload(ref=ref, wirings=tuple(wirings), signals_of=one.controller, parts=tuple(parts), leaving=tuple(moved))


__all__ = ["StaysOn", "by_a_small_npn", "stay_on"]
