"""What joins a colour display, a card socket, an RFID reader or a radio to a controller over SPI.

Two or three of the wires are not a matter of choice: the clock and the data go to the pins the
board's Arduino core gives ``SPI``, and every part on them shares those. What is left -- the select
of its own, a display's D/C and its reset -- goes to any free pin, the board's own SS first: on an
AVR that one has to be an output for SPI to work at all, and a select makes it one.

A part is offered where its pins take what the controller gives them. An nRF24L01+ and the boards
with a level shifter take 5 V; an RC522, a Nokia 5110 and the common ST7735 module are made for
3.3 V by the sheets the catalogue names (``siglevel.TAKES_3V3``), and so a 5 V board's signals
come to each of their pins over two resistors.

Pure, like the rest of the engine. ``signalpin`` lists what this finds beside its own.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .catalog import catalog_part_of
from .commands import AddPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .leadwiring import GIVERS
from .model import (
    ComponentInstance,
    Net,
    NetNode,
    PerfDocument,
    SchematicPart,
    pin_name_of,
)
from .siglevel import (
    MOST_V,
    RISES,
    TAKES_3V3,
    controller_volts,
    divided,
    fits,
    supply_net,
    supply_volts,
)
from .system import circuit_parts

type _Part = ComponentInstance | SchematicPart


@dataclass(frozen=True, slots=True)
class _Port:
    """A controller's SPI, by its pins' names."""

    clock: str
    out: str
    back: str
    #: Where a select, a D/C and a reset go first; its other free pins come after them.
    first: tuple[str, ...] = ()
    #: Nothing after them: the others are for what the chip does as it starts.
    only: bool = False


#: Read from ``pins_arduino.h`` of each board in its Arduino core, the same cores as
#: ``pinfunctions.I2C_PINS``. An ESP8266's three pins left over have to be let alone as it starts,
#: which a pin that only listens does; D8 has to be low then, and some selects are held high.
_PORTS: Mapping[str, _Port] = {
    "arduino-nano": _Port("D13", "D11", "D12", ("D10", "D9", "D8", "D7", "D6")),
    "sparkfun-pro-mini": _Port("D13", "D11", "D12", ("D10", "D9", "D8", "D7", "D6")),
    "sparkfun-pro-micro": _Port("D15/SCK", "D16/MOSI", "D14/MISO", ("D10", "D9", "D8", "D7", "D6")),
    "atmega328p": _Port("SCK", "MOSI", "MISO", ("PB2", "PB1", "PB0", "PD7", "PD6")),
    "esp32-devkitc": _Port("IO18", "IO23", "IO19"),
    "esp32-devkit-v1": _Port("D18", "D23", "D19"),
    "esp32-s3-devkitc-1": _Port("IO12", "IO11", "IO13", ("IO10",)),
    "esp32-c3-devkitm-1": _Port("IO4", "IO6", "IO5", ("IO7",)),
    "raspberry-pi-pico": _Port("GP18", "GP19", "GP16", ("GP17", "GP20", "GP21", "GP22")),
    "seeed-xiao-esp32c3": _Port("D8/SCK", "D10/MOSI", "D9/MISO"),
    "blue-pill": _Port("PA5", "PA7", "PA6", ("PB12", "PB13", "PB14", "PB15")),
    "seeed-xiao-rp2040": _Port("D8/SCK", "D10/MOSI", "D9/MISO"),
    "nodemcu-devkit-1.0": _Port("D5", "D7", "D6", ("D0", "D4", "D3"), only=True),
    "wemos-d1-mini": _Port("SCK/D5", "MOSI/D7", "MISO/D6", ("D0", "D4", "D3"), only=True),
}


@dataclass(frozen=True, slots=True)
class _Talks:
    """A part's end of it, by its pins' names."""

    clock: str
    #: What it is told on, and what it answers on: a thermocouple amplifier is told nothing, and a
    #: display says nothing.
    out: str = ""
    back: str = ""
    #: The pins of its own that it listens on, and the ones it speaks on.
    hears: tuple[str, ...] = ()
    says: tuple[str, ...] = ()
    #: A backlight that its maker says to tie to 3.3 V.
    lamp: str = ""
    #: It drives its answer when nobody asked it, so no other part's answer is heard beside it.
    alone: bool = False
    #: Read by moving its wires one at a time, so where the bus is not free any three pins will do.
    by_hand: bool = False


_TALKS: Mapping[str, _Talks] = {
    "st7735-tft-18": _Talks("SCK", "SDA", hears=("CS", "A0", "RESET"), lamp="LED"),
    "adafruit-ili9341-tft": _Talks("CLK", "MOSI", "MISO", ("CS", "D/C", "RST")),
    "adafruit-tft-1-14": _Talks("SCK", "MOSI", "MISO", ("TFTCS", "DC", "RST")),
    "nokia-5110": _Talks("CLK", "DIN", hears=("CE", "DC", "RST")),
    "micro-sd-module": _Talks("SCK", "MOSI", "MISO", ("CS",), alone=True),
    "rc522-module": _Talks("SCK", "MOSI", "MISO", ("SDA", "RST")),
    "nrf24l01": _Talks("SCK", "MOSI", "MISO", ("CSN", "CE")),
    "max6675-module": _Talks("SCK", "", "SO", ("CS",), by_hand=True),
    "adafruit-max31855": _Talks("CLK", "", "DO", ("CS",), by_hand=True),
    **dict.fromkeys(("mcp3008", "mcp3208"), _Talks("CLK", "DIN", "DOUT", ("CS/SHDN",))),
    "adafruit-rfm9x-lora": _Talks("SCK", "MOSI", "MISO", ("CS", "RST"), ("G0",)),
}


@dataclass(frozen=True, slots=True)
class SpiWiring:
    """A controller a part's SPI can go to, and everything that takes."""

    controller: str
    #: The part's pin and the controller's, by the names printed on them.
    pairs: tuple[tuple[str, str], ...]
    wirings: tuple[SupplyWiring, ...]
    #: The resistors that bring a 5 V controller's signals down to what a part of 3.3 V takes.
    parts: tuple[AddPartPayload, ...] = ()


def own_spi(controller_id: str) -> tuple[str, str, str] | None:
    """The pins a controller's own SPI is on, clock, out and in, by their names on the board: the
    ones its core's ``SPI.begin()`` takes."""
    port = _PORTS.get(controller_id)
    return None if port is None else (port.clock, port.out, port.back)


def spi_data(part_id: str) -> tuple[str, str]:
    """A part's data lead a controller talks on and the one it hears on, for a part on the controller's
    own SPI. One that a library clocks by hand is on any pins."""
    talks = _TALKS.get(part_id)
    return ("", "") if talks is None or talks.by_hand else (talks.out, talks.back)


def spi_pins(part_id: str) -> tuple[str, ...]:
    """Every pin a part's SPI takes, or nothing for a part that has none here."""
    talks = _TALKS.get(part_id)
    return () if talks is None else tuple(
        name for name in (talks.clock, talks.out, talks.back, *talks.hears, *talks.says) if name)


def spi_wirings(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> tuple[SpiWiring, ...]:
    """The controllers whose SPI ``ref`` can join, for a part none of whose pins for it is wired."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    part = parts.get(ref)
    talks = _TALKS.get(_catalog_id(part)) if part is not None else None
    if part is None or talks is None:
        return ()
    nets = {node: net for net in doc.nets for node in net.nodes}
    mine = _pins(part, lookup)
    if any(name not in mine or mine[name] in nets for name in spi_pins(_catalog_id(part))):
        return ()
    found = []
    for other, controller in parts.items():
        port, giver = _PORTS.get(_catalog_id(controller)), GIVERS.get(_catalog_id(controller))
        volts = controller_volts(doc, lookup, controller)
        takes_3v3 = TAKES_3V3.get(_catalog_id(part), ())
        if port is None or giver is None or (takes_3v3 and volts is None):
            continue  # Nobody has said whether its pins are 5 V or 3.3 V.
        if _catalog_id(part) in RISES and fits(doc, lookup, part, controller) == "no":
            continue  # What it answers is as high as its supply.
        lowered = takes_3v3 if volts is not None and volts > MOST_V else ()
        theirs = _pins(controller, lookup)
        lines = [(own, its) for own, its in (
            (talks.clock, port.clock), (talks.out, port.out), (talks.back, port.back)) if own]
        taken = {net.name.strip().upper() for net in doc.nets}
        wirings: list[SupplyWiring] = []
        added: tuple[AddPartPayload, ...] = ()
        for (own, its), line in zip(lines, _lines(talks), strict=True):
            net = nets.get(theirs[its]) if its in theirs else None
            if its not in theirs or (net is not None and not _shared(doc, lookup, net, theirs[its], line, talks, parts)):
                break
            name = net.name if net is not None else next(
                (one for one in (line, f"{line} {other}") if one.upper() not in taken), "")
            if not name:
                break
            if own in lowered:
                halves = divided(doc, lookup, theirs[its], name, other, SupplyWiring(
                    _free_name(f"{ref}_{own}", taken), "signal", (mine[own],)), on=net, beside=added)
                if halves is None:
                    break
                added += halves[0]
                wirings += halves[1]
            else:
                wirings.append(SupplyWiring(name, "signal", (mine[own],), net.id) if net is not None
                               else SupplyWiring(name, "signal", (theirs[its], mine[own])))
        else:
            bus = {port.clock, port.out, port.back}
            rest = [pin for pin in giver.digital if pin not in port.first and pin not in bus]
            free = [pin for pin in (*port.first, *(() if port.only else rest))
                    if pin in theirs and theirs[pin] not in nets]
            given = dict(zip(talks.hears, free, strict=False))
            spoken = [pin for pin in rest if pin in theirs and theirs[pin] not in nets and pin not in given.values()]
            given.update(zip(talks.says, spoken, strict=False))
            if len(given) < len(talks.hears) + len(talks.says):
                continue
            for name, pin in given.items():
                called = _free_name(f"{ref}_{name}", taken)
                if name not in lowered:
                    wirings.append(SupplyWiring(called, "signal", (theirs[pin], mine[name])))
                    continue
                halves = divided(doc, lookup, theirs[pin], _free_name(f"{ref}_{name}_5V", taken), other,
                                 SupplyWiring(called, "signal", (mine[name],)), beside=added)
                if halves is None:
                    break
                added += halves[0]
                wirings += halves[1]
            else:
                if talks.lamp and mine.get(talks.lamp) not in nets:
                    wirings += _lit(doc, lookup, part, mine[talks.lamp], theirs, nets, taken)
                found.append(SpiWiring(other, (*lines, *given.items()), tuple(wirings), added))
            continue
        if talks.by_hand and not lowered and not port.only:
            bus = {port.clock, port.out, port.back}
            names = [own for own, _its in lines] + list(talks.hears)
            free = [pin for pin in (*port.first, *(one for one in giver.digital if one not in port.first))
                    if pin in theirs and theirs[pin] not in nets and pin not in bus]
            if len(free) >= len(names):
                pairs = tuple(zip(names, free, strict=False))
                found.append(SpiWiring(other, pairs, tuple(
                    SupplyWiring(_free_name(f"{ref}_{name}", taken), "signal", (theirs[pin], mine[name]))
                    for name, pin in pairs)))
    return tuple(found)


@dataclass(frozen=True, slots=True)
class TalkedOver:
    """A part whose answer is not heard, for the one that drives the same wire all the time."""

    ref: str
    loud: str
    controller: str
    net: Net


def talked_over(doc: PerfDocument, lookup: FootprintLookup) -> tuple[TalkedOver, ...]:
    """The parts on a controller's MISO beside one that never lets go of it (``_Talks.alone``), and
    those that have their supply and are on no wire of the bus, since nothing here joins them to it."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    nets = {node: net for net in doc.nets if len(net.nodes) > 1 for node in net.nodes}
    answering = {ref: talks for ref, part in parts.items()
                 if (talks := _TALKS.get(_catalog_id(part))) is not None and talks.back}
    found = []
    for chip, controller in parts.items():
        port = _PORTS.get(_catalog_id(controller))
        net = nets.get(_pins(controller, lookup).get(port.back, NetNode("", ""))) if port is not None else None
        if net is None:
            continue
        on = [there.ref for node in net.nodes if node.component_ref in parts and node.component_ref != chip
              for end, there in _past(doc, parts[node.component_ref], node, parts)
              if there.ref in answering and _pins(there, lookup).get(answering[there.ref].back) == end]
        for ref, talks in answering.items():
            if ref not in on:
                pins = _pins(parts[ref], lookup)
                supply = supply_net(doc, lookup, parts[ref])
                if supply is None or len(supply.nodes) < 2 or any(
                        pins.get(name) in nets for name in spi_pins(_catalog_id(parts[ref]))) or spi_wirings(doc, lookup, ref):
                    continue
            loud = next((one for one in on if one != ref and answering[one].alone), None)
            if loud is not None and not (talks.alone and ref in on and on.index(ref) < on.index(loud)):
                found.append(TalkedOver(ref, loud, chip, net))
            elif talks.alone and ref not in on and on:
                found.append(TalkedOver(on[0], ref, chip, net))
    return tuple(found)


def _lit(
    doc: PerfDocument, lookup: FootprintLookup, part: _Part, lamp: NetNode, theirs: Mapping[str, NetNode],
    nets: Mapping[NetNode, Net], taken: set[str],
) -> tuple[SupplyWiring, ...]:
    """A display's backlight on 3.3 V: the supply it runs on, or else the controller's own."""
    supply, volts = supply_net(doc, lookup, part), supply_volts(doc, lookup, part)
    if supply is not None and volts is not None and volts <= MOST_V:
        return (SupplyWiring(supply.name, "power", (lamp,), supply.id),)
    pin = theirs.get("3V3")
    if pin is None:
        return ()
    net = nets.get(pin)
    return (SupplyWiring(_free_name("3V3", taken), "power", (pin, lamp)) if net is None
            else SupplyWiring(net.name, net.net_class, (lamp,), net.id),)


def _free_name(name: str, taken: set[str]) -> str:
    called, again = name, 1
    while called.upper() in taken:
        again += 1
        called = f"{name}_{again}"
    return called


def _lines(talks: _Talks) -> tuple[str, ...]:
    return tuple(line for line, own in (("SCK", talks.clock), ("MOSI", talks.out), ("MISO", talks.back)) if own)


def _shared(
    doc: PerfDocument, lookup: FootprintLookup, net: Net, its: NetNode, line: str, talks: _Talks,
    parts: Mapping[str, _Part],
) -> bool:
    """Whether a net on the controller's pin is that line of other parts' SPI and nothing more."""
    for node in net.nodes:
        part = parts.get(node.component_ref)
        if node == its or part is None:
            continue
        for end, there in _past(doc, part, node, parts):
            other = _TALKS.get(_catalog_id(there))
            if other is None or (line == "MISO" and (other.alone or talks.alone)):
                return False
            own = {"SCK": other.clock, "MOSI": other.out, "MISO": other.back}[line]
            if not own or _pins(there, lookup).get(own) != end:
                return False
    return True


def _past(doc: PerfDocument, part: _Part, node: NetNode, parts: Mapping[str, _Part]) -> list[tuple[NetNode, _Part]]:
    """Whose a node is: its part, or where that is the upper of two resistors that bring a signal
    down, the parts on the other side of it."""
    far = next((net for net in doc.nets for end in net.nodes
                if end.component_ref == part.ref and end != node), None)
    if not part.footprint_id.startswith("r-") or far is None or far.net_class != "signal":
        return [(node, part)]
    return [(end, parts[end.component_ref]) for end in far.nodes
            if end.component_ref in parts and not parts[end.component_ref].footprint_id.startswith("r-")]


def _pins(part: _Part, lookup: FootprintLookup) -> dict[str, NetNode]:
    footprint = lookup(part.footprint_id)
    return {} if footprint is None else {
        (pin_name_of(part, pin) or "").strip(): NetNode(part.ref, pin.number) for pin in footprint.pins}


def _catalog_id(part: _Part) -> str:
    known = catalog_part_of(part.footprint_id, part.value)
    return known.id if known is not None else ""


__all__ = ["SpiWiring", "TalkedOver", "own_spi", "spi_pins", "spi_wirings", "talked_over"]
