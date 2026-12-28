"""Leads that are wired the wrong way round, where only the circuit round them can say so.

``erc`` knows an electrolytic drawn backwards by its own two nets. A transistor with its emitter up, an
LED turned from the pin that should light it, a TX on a TX and a button from the supply to ground have
nothing wrong on any one net: it takes what is at the other end to see it. Each is among the first things
to go wrong on a bench, and to the board they are all the same circuit, faithfully soldered.

Pure, like the rest of the engine. ``erc`` reports what this finds and ``quickfix`` turns it round.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Literal

from .connectivity import FootprintLookup
from .leadwiring import GIVERS
from .model import Net, NetNode, PerfDocument, is_negative_rail, supply_kind
from .pinload import Wires, is_worked, only_from_a_pin, presses, transistor, wires_of
from .signalpin import asked_lines
from .simparts import volts_in
from .spiwiring import own_spi, spi_data

#: What a controller's pin does on a pair of data wires: by the controller and the pin's name.
type _Port = Callable[[str, str], str]
#: ``transistor``: its output leg where its other one belongs. ``light``: an LED turned from the pin that
#: lights it. ``serial`` and ``spi``: two that both talk, or both listen. ``closed`` and ``turned``: a
#: supply on ground as soon as a button is pressed, or a knob is at its end. ``fed``: a supply or a ground
#: pin where one of the part's data lines belongs, and that line on the rail.
#: ``control``: a transistor whose signal comes to its load's leg or to its rail's, with the load or the
#: rail on its base or gate: another make of it may have its legs in another order.
#: ``other-kind``: a PNP or a P-MOSFET whose emitter or source is on ground, or an NPN or an N-MOSFET with
#: its on a supply: the one beside it in the drawer.
type MixupKind = Literal["transistor", "light", "serial", "spi", "closed", "turned", "fed", "control", "other-kind"]


@dataclass(frozen=True, slots=True)
class Mixup:
    kind: MixupKind
    ref: str
    #: The lead that is wrong and the one it changes places with, by name and by pin. For a short, the two
    #: that meet.
    lead: str
    other: str
    nodes: tuple[NetNode, NetNode]
    nets: tuple[Net, ...]
    controller: str = ""
    pin_name: str = ""
    #: Changing the two leads' places is all it takes.
    swaps: bool = True
    #: Which kind of transistor it is, where that is what is wrong.
    made: str = ""


#: The two serial leads of a part, what it says and what it hears, by the names its own board gives them.
_TALKERS: Mapping[str, tuple[str, str]] = {
    "hc-05": ("TXD", "RXD"), "hc-06": ("TXD", "RXD"), "hc-12": ("TXD", "RXD"), "gy-neo6mv2": ("TX", "RX"),
    "dfplayer-mini": ("TX", "RX"),
}
_PORT = re.compile(r"(?:^|/)([TR])X[DOI0-9]?$")
#: Controllers whose SPI is on pins inside the chip. The others take what a program names.
_SPI_FIXED = frozenset({
    "arduino-nano", "sparkfun-pro-mini", "sparkfun-pro-micro", "atmega328p", "nodemcu-devkit-1.0", "wemos-d1-mini"})
#: Lines that may well be on a rail for good.
_MAY_BE_TIED = frozenset({"RST", "RESET", "STBY", "CS", "CSN", "CE", "EN", "TFTCS", "DE"})
#: The leg that goes to what a transistor switches, and the one that goes to the rail.
#: The transistor of the other kind that is made to go with each, its legs in the same order.
_PAIRS = (
    ("bc547", "bc557"), ("bc548", "bc558"), ("bc337", "bc327"), ("2n3904", "2n3906"), ("2n2222a", "2n2907a"),
    ("s8050", "s8550"), ("c1815", "a1015"), ("2n5551", "2n5401"), ("tip122", "tip127"), ("tip31c", "tip32c"),
    ("tip41c", "tip42c"), ("bd139", "bd140"), ("irlz44n", "irf9540n"),
)
COUNTERPART: Mapping[str, str] = {
    **dict(_PAIRS), **{p: n for n, p in _PAIRS},
    "bc549": "bc557", "2n5088": "2n3906", "2n5089": "2n3906", "c945": "a1015", "tip120": "tip127",
    **dict.fromkeys(("irf540n", "irfz44n", "irf520n", "irf3205"), "irf9540n"),
    **dict.fromkeys(("irf4905", "irf9z34n"), "irlz44n"),
}
_LEGS: Mapping[str, tuple[str, str]] = {"npn": ("C", "E"), "nmos": ("D", "S"), "pnp": ("C", "E"), "pmos": ("D", "S")}


def mixups(doc: PerfDocument, lookup: FootprintLookup) -> tuple[Mixup, ...]:
    wires = wires_of(doc, lookup)
    found: list[Mixup] = []
    for ref in wires.parts:
        leads: dict[str, NetNode] = {}
        for node in wires.leads(ref):
            leads.setdefault(wires.names[node], node)
        found += _shorted(wires, ref, leads)
        if not any(id_ in GIVERS for id_ in wires.kinds.values()):
            continue
        for look in (_legs, _light, _serial, _spi, _fed):
            found += look(wires, ref, leads)
    return tuple(found)


def pins_on(wires: Wires, node: NetNode, straight: bool = False) -> list[NetNode]:
    """The controllers' pins a lead goes to, on its own wire or through one resistor."""
    direct = wires.others(node)
    far = [] if straight else [end for one in direct if (end := wires.beyond(one)) is not None]
    return [one for one in (*direct, *(other for end in far for other in wires.others(end)))
            if wires.kinds[one.component_ref] in GIVERS and wires.is_io(one)]


def _rail(wires: Wires, node: NetNode) -> Net | None:
    """The supply or the ground a lead goes to, on its own wire or through one resistor."""
    nets = [wires.nets.get(node), *(wires.nets.get(end) for one in wires.others(node) if (end := wires.beyond(one)) is not None)]
    rails = [net for net in nets if net is not None and net.net_class != "signal" and not is_negative_rail(net)]
    return rails[0] if len(rails) == 1 else None


def _legs(wires: Wires, ref: str, leads: dict[str, NetNode]) -> Iterator[Mixup]:
    kind = next((said for node in leads.values() if (said := transistor(wires, node))), "")
    if not kind:
        return
    told = next(node for node in leads.values() if transistor(wires, node))
    (load, rail), own = _LEGS[kind], "ground" if kind in ("npn", "nmos") else "power"
    if load not in leads or rail not in leads:
        return
    if not pins_on(wires, told):
        held = wires.nets.get(told)
        if held is None:
            return
        for name, wrong in ((rail, held.net_class == own),
                            (load, held.net_class == "signal" and any(is_worked(wires, one) for one in wires.others(told)))):
            if wrong and (pins := pins_on(wires, leads[name])):
                yield Mixup("control", ref, name, wires.names[told], (leads[name], told), (held,),
                            pins[0].component_ref, wires.names[pins[0]])
                return
        return
    a, b = wires.nets.get(leads[load]), wires.nets.get(leads[rail])
    if a is not None and b is not None and a.net_class == own and b.net_class == "signal":
        yield Mixup("transistor", ref, load, rail, (leads[load], leads[rail]), (a, b))
    elif a is not None and b is not None and a.net_class == "signal" and b.net_class == (
            "power" if own == "ground" else "ground") and wires.others(leads[load]) and not is_negative_rail(b):
        yield Mixup("other-kind", ref, rail, load, (leads[rail], leads[load]), (b,), swaps=False, made=kind)


def _light(wires: Wires, ref: str, leads: dict[str, NetNode]) -> Iterator[Mixup]:
    # A diode from a pin to a supply is a clamp, or a coil's own: it is never lit.
    if leads.keys() != {"A", "K"} or len(wires.leads(ref)) != 2 or wires.parts[ref].footprint_id.startswith("d-"):
        return
    for lead, other, wrong in (("A", "K", "ground"), ("K", "A", "power")):
        rail, pins = _rail(wires, leads[lead]), pins_on(wires, leads[other])
        if rail is not None and rail.net_class == wrong and pins and _rail(wires, leads[other]) is None:
            yield Mixup("light", ref, lead, other, (leads[lead], leads[other]), (rail,),
                        pins[0].component_ref, wires.names[pins[0]])


def _serial(wires: Wires, ref: str, leads: dict[str, NetNode]) -> Iterator[Mixup]:
    says, hears = _TALKERS.get(wires.kinds[ref], ("", ""))
    yield from _crossed(wires, "serial", ref, leads, (says, hears), lambda _chip, name: (
        said[1] if (said := _PORT.search(name)) is not None else ""), ("T", "R"))


def _spi(wires: Wires, ref: str, leads: dict[str, NetNode]) -> Iterator[Mixup]:
    out, back = spi_data(wires.kinds[ref])

    def port(chip: str, name: str) -> str:
        own = own_spi(wires.kinds[chip]) if wires.kinds[chip] in _SPI_FIXED else None
        return "" if own is None else {own[1].upper(): "back", own[2].upper(): "out"}.get(name, "")

    yield from _crossed(wires, "spi", ref, leads, (out, back), port, ("out", "back"))


def _fed(wires: Wires, ref: str, leads: dict[str, NetNode]) -> Iterator[Mixup]:
    """The two wires of a part that changed places: its VCC on a controller's pin and its data on 5 V."""
    id_ = wires.kinds[ref]
    lines = asked_lines(id_) - _MAY_BE_TIED if id_ not in GIVERS else frozenset()
    if not lines:
        return
    for node in wires.leads(ref):
        name = wires.names[node]
        rail = "ground" if name == "-" or supply_kind(name) == "ground" else (
            "power" if name in ("+", "VIN") or supply_kind(name) == "positive" or volts_in(name) else "")
        net = wires.nets.get(node)
        pins = pins_on(wires, node)
        if not rail or net is None or not pins or (net.net_class != "signal" and not only_from_a_pin(wires, node)):
            continue
        for line in sorted(lines & leads.keys()):
            other = wires.nets.get(leads[line])
            # Both on one wire: nothing changed places, and changing them over would change nothing.
            if other is not None and other.id != net.id and other.net_class == rail and wires.others(leads[line]):
                yield Mixup("fed", ref, name, line, (node, leads[line]), (other,), pins[0].component_ref, wires.names[pins[0]])
                return


def _crossed(wires: Wires, kind: Literal["serial", "spi"], ref: str, leads: dict[str, NetNode], pair: tuple[str, str],
             port: _Port, wrong: tuple[str, str]) -> Iterator[Mixup]:
    """A part's two data leads on pins that do what they do. ``wrong`` is what ``port`` says of a pin the
    first of them, and the second, has no business on."""
    first, second = (name.upper() for name in pair)
    hits = []
    for lead, bad in ((first, wrong[0]), (second, wrong[1])):
        node = leads.get(lead) if lead else None
        pin = None if node is None else next((one for one in pins_on(wires, node)
                                              if port(one.component_ref, wires.names[one]) == bad), None)
        if node is not None and pin is not None:
            hits.append((lead, node, pin))
    if not hits:
        return
    lead, node, pin = hits[0]
    other = second if lead == first else first
    both = len(hits) == 2 and all(end in wires.others(one) for _lead, one, end in hits) and (
        wires.nets[hits[0][1]].id != wires.nets[hits[1][1]].id)
    yield Mixup(kind, ref, lead, other, (node, leads.get(other, node)), (wires.nets[node],),
                pin.component_ref, wires.names[pin], both)


def _shorted(wires: Wires, ref: str, leads: dict[str, NetNode]) -> Iterator[Mixup]:
    """What joins a supply to ground when it is pressed or turned: its common lead on one, another on the other."""
    turns = wires.parts[ref].symbol == "potentiometer" and "W" in leads
    if not turns and not any(presses(wires, node) for node in leads.values()):
        return
    common = "W" if turns else "COM" if "COM" in leads else next(iter(leads))
    here = wires.nets.get(leads[common])
    for name, node in leads.items():
        there = wires.nets.get(node)
        if name == common or here is None or there is None or is_negative_rail(here) or is_negative_rail(there):
            continue
        if {here.net_class, there.net_class} == {"power", "ground"}:
            supply, ground = (here, there) if here.net_class == "power" else (there, here)
            yield Mixup("turned" if turns else "closed", ref, common, name, (leads[common], node), (supply, ground), swaps=False)
            return


__all__ = ["COUNTERPART", "Mixup", "MixupKind", "mixups", "pins_on"]
