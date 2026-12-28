"""Which signals are too high for what takes them, and what brings them down.

An ESP32's pin takes its own 3.3 V and 0.3 V more (Espressif's ESP32 datasheet, 5.3), and a Pico's
or an ESP8266's is much the same. An HC-SR04 runs on 5 V and drives its ECHO to all of it, and the
picture most people wire from was drawn for an Uno. Nothing else here would say so: the circuit is
complete, and the board is the circuit.

A line that is only pulled up to 5 V through a few kilohms is told apart (``held_too_high``): an
LCD's SDA lets through less than half a milliamp and every tutorial wires it so, but a pin of 3.3 V
is still past what its maker allows for as long as the board is on.

The other way round is a 5 V controller and a part that is 3.3 V inside: an Uno's TX on an HC-05's
RXD, its SPI on an RC522 (``too_low_a_part``). Such a part often works so for a while, which is why
its maker's page has to be the one to say it.

Pure, like the rest of the engine. ``erc`` reports what the two find, ``quickfix`` mends it, and
``signalpin`` asks ``fits`` before it offers a pin.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from .catalog import catalog_part_of
from .commands import AddPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .i2caddress import holds_its_wires_up, lines_of
from .leadwiring import GIVERS
from .model import (
    ComponentInstance,
    Net,
    NetNode,
    PerfDocument,
    SchematicPart,
    pin_name_of,
    supply_kind,
)
from .simparts import volts_in
from .system import circuit_parts, references_in_use

type _Part = ComponentInstance | SchematicPart

#: The most a 3.3 V controller's pin takes.
MOST_V = 3.6

#: Outputs driven as high as the part's own supply, by catalogue id: a push-pull output, an
#: amplifier's, or a knob's wiper at the end of its track.
RISES: Mapping[str, tuple[str, ...]] = {
    "hc-sr04": ("ECHO",),
    "ttp223-touch": ("SIG",),
    "ky-023-joystick": ("VRX", "VRY"),
    "sparkfun-thumb-joystick": ("HORZ", "VERT"),
    "ss49e": ("VOUT",),
    "sparkfun-acs712": ("VOUT",),
    "sparkfun-soil-moisture": ("SIG",),
    "sparkfun-soil-moisture-cable": ("SIG",),
    "adafruit-max4466": ("OUT",),
    "max485-module": ("RO",),
    "mcp3008": ("DOUT",),
    "mcp3208": ("DOUT",),
    "max6675-module": ("SO",),
    "74hc165": ("QH",),
}

#: Parts nothing of which is too high for a 3.3 V pin, whatever they run on: what only listens and
#: hears 3.3 V (a servo; the relay module, whose maker drives its IN from an ESP32), what gives no
#: more than 3.3 V from any supply (the PIR sensor, by its sheet; the thermometers at 10 mV a
#: degree; the MAX9814, which is held to about 2.5 V; the serial modules, which are 3.3 V inside),
#: an LED strip and a MAX7219, which only listen (their sheets ask 3.5 V, and most hear 3.3), the
#: A3144, whose output only ever pulls down, and a keypad, which has no supply at all.
SAFE: frozenset[str] = frozenset({
    "servo-header", "irf520-module", "relay-module-1ch", "relay-module-2ch", "relay-module-4ch", "hc-sr501", "lm35", "tmp36", "adafruit-max9814", "keypad-4x4", "a3144",
    "dfplayer-mini", "adafruit-max98357", "hc-05", "hc-06", "hc-12", "gy-neo6mv2", "uln2003-board", "l298n-board", "adafruit-drv8871",
    "pololu-drv8825", "pololu-drv8833", "l293d", "ws2812b-strip", "max7219", "max7219-matrix",
    "max7219-matrix-4",
})

#: Inputs that take 3.3 V, whatever their part runs on, by the maker's page or the manual named in
#: ``catalog``: the serial modules are 3.3 V inside, an RC522's and a PCD8544's inputs take little
#: more than their own supply, and the ST7735 module's page gives its logic as 3.3 V.
TAKES_3V3: Mapping[str, tuple[str, ...]] = {
    "hc-05": ("RXD",),
    "hc-06": ("RXD",),
    "hc-12": ("RXD",),
    "gy-neo6mv2": ("RX",),
    "dfplayer-mini": ("RX",),
    "rc522-module": ("SCK", "MOSI", "SDA", "RST"),
    "st7735-tft-18": ("SCK", "SDA", "CS", "A0", "RESET"),
    "nokia-5110": ("CLK", "DIN", "CE", "DC", "RST"),
    "esp-01": ("RXD", "IO0", "IO2", "EN", "RST"),
}

#: The pins of a 3.3 V controller that take 5 V all the same, as inputs: an STM32F103's marked FT in its
#: datasheet's pin table, as controllerstech.com/stm32-blue-pill-pinout lists them.
TAKES_5V: Mapping[str, frozenset[str]] = {
    "blue-pill": frozenset({
        *(f"PA{n}" for n in (8, 9, 10, 11, 12, 15)), *(f"PB{n}" for n in (3, 4, *range(6, 16)))}),
}

#: Supply pins that say nothing of a part's signals where it has another.
_NOT_THE_SIGNALS = frozenset({"VMOT", "VM", "VCC2", "VBAT", "A"})

#: What takes 5 V to two thirds of it. ECHO gives under 2 mA into the two of them.
_UPPER, _LOWER = "1k", "2k"


@dataclass(frozen=True, slots=True)
class TooHigh:
    """A 5 V output wired straight to a 3.3 V controller."""

    pin: NetNode
    pin_name: str
    volts: float
    chip: NetNode
    chip_pin_name: str
    net: Net


@dataclass(frozen=True, slots=True)
class TooLowAPart:
    """A part of 3.3 V with pins straight on a controller of 5 V: each of its own, with its name,
    the controller's and the net."""

    ref: str
    controller: str
    volts: float
    pins: tuple[tuple[str, NetNode, NetNode, Net], ...]


def controller_volts(doc: PerfDocument, lookup: FootprintLookup, part: _Part) -> float | None:
    """What a controller's pins work at, or None for one nobody has said that of."""
    giver = GIVERS.get(_catalog_id(part))
    if giver is None:
        return None
    if giver.volts:
        return 3.3 if giver.volts == "+3V3" else 5.0
    return supply_volts(doc, lookup, part)


def supply_volts(doc: PerfDocument, lookup: FootprintLookup, part: _Part) -> float | None:
    """What a part is wired to run on, where its supply's net says."""
    net = supply_net(doc, lookup, part)
    return None if net is None else net.voltage_v if net.voltage_v is not None else volts_in(net.name)


def supply_net(doc: PerfDocument, lookup: FootprintLookup, part: _Part) -> Net | None:
    """The net a part's supply pin is on: the one its signals go by, where a motor, a backlight or
    a clock's coin cell has a second."""
    nets = {node: net for net in doc.nets for node in net.nodes if node.component_ref == part.ref}
    roles = dict(part.pin_roles)
    pins = [(name.upper(), node) for name, node in _pins(part, lookup) if (
        roles.get(node.pin) == "power" if roles else (
            supply_kind(name) == "positive" or name.upper() in ("+", "VIN") or bool(volts_in(name))))]
    for _name, node in [pin for pin in pins if pin[0] not in _NOT_THE_SIGNALS] or pins:
        net = nets.get(node)
        if net is not None and net.net_class == "power":
            return net
    return None


def fits(
    doc: PerfDocument, lookup: FootprintLookup, part: _Part, controller: _Part,
) -> Literal["straight", "divided", "no"]:
    """Whether ``part``'s signals can go to ``controller`` as they are, or with the one that is too
    high brought down on the way. A part whose supply nobody knows is not put on a 3.3 V pin."""
    volts = controller_volts(doc, lookup, controller)
    id_ = _catalog_id(part)
    if volts is None or volts > MOST_V or id_ in SAFE:
        return "straight"
    own = supply_volts(doc, lookup, part)
    if own is not None and own <= MOST_V:
        return "straight"
    # Only what 3.3 V does not start: anything else is better run on that.
    return "divided" if own is not None and own <= 5.5 and id_ in (
        "hc-sr04", "sparkfun-acs712", "max485-module") else "no"


def too_high(doc: PerfDocument, lookup: FootprintLookup) -> tuple[TooHigh, ...]:
    """Every pin that puts more on a controller's than that takes."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    low = {ref for ref, part in parts.items()
           if (volts := controller_volts(doc, lookup, part)) is not None and volts <= MOST_V}
    if not low:
        return ()
    nets = {node: net for net in doc.nets for node in net.nodes}
    found = []
    for part in parts.values():
        names = RISES.get(_catalog_id(part), ())
        volts = supply_volts(doc, lookup, part) if names else None
        if volts is None or volts <= MOST_V + 0.4:
            continue
        for name, node in _pins(part, lookup):
            net = nets.get(node)
            if name.upper() not in names or net is None:
                continue
            for other in net.nodes:
                chip = parts.get(other.component_ref)
                if chip is None or other.component_ref not in low:
                    continue
                called = next((n for n, its in _pins(chip, lookup) if its == other), "")
                if called in TAKES_5V.get(_catalog_id(chip), ()):
                    break
                if called and supply_kind(called) is None:
                    found.append(TooHigh(node, name, volts, other, called, net))
                    break
    return tuple(found)


@dataclass(frozen=True, slots=True)
class HeldTooHigh:
    """A part that pulls the two I2C wires of a 3.3 V controller up to its own 5 V."""

    ref: str
    volts: float
    controller: str
    #: SDA and then SCL: the part's pin, the controller's with its name, and the net.
    lines: tuple[tuple[NetNode, NetNode, str, Net], ...]


def held_too_high(doc: PerfDocument, lookup: FootprintLookup) -> tuple[HeldTooHigh, ...]:
    """Every part that does, on a bus that goes straight to the controller."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    low = {ref: {node: name for name, node in _pins(part, lookup)} for ref, part in parts.items()
           if (volts := controller_volts(doc, lookup, part)) is not None and volts <= MOST_V}
    if not low:
        return ()
    nets = {node: net for net in doc.nets for node in net.nodes}
    found = []
    for part in parts.values():
        id_ = _catalog_id(part)
        if not holds_its_wires_up(id_) or (volts := supply_volts(doc, lookup, part)) is None or volts <= MOST_V + 0.4:
            continue
        mine = {name.upper(): node for name, node in _pins(part, lookup)}
        lines = []
        for line in lines_of(id_):
            net = nets.get(mine[line]) if line in mine else None
            chip = next((node for node in net.nodes if node.component_ref in low), None) if net is not None else None
            if net is not None and net.net_class == "signal" and chip is not None and low[chip.component_ref].get(
                    chip) not in TAKES_5V.get(_catalog_id(parts[chip.component_ref]), ()):
                lines.append((mine[line], chip, low[chip.component_ref].get(chip, ""), net))
        if len(lines) == 2 and lines[0][1].component_ref == lines[1][1].component_ref and lines[0][3].id != lines[1][3].id:
            found.append(HeldTooHigh(part.ref, volts, lines[0][1].component_ref, tuple(lines)))
    return tuple(found)


#: The second supply of a driver that has one, and the least and the most of it: a step of its own,
#: and never from what a controller has left.
MOTOR_SUPPLY: Mapping[str, tuple[str, float, float]] = {
    "pololu-a4988": ("VMOT", 8.0, 35.0),
    "sparkfun-tb6612fng": ("VM", 2.5, 13.5),
    "l293d": ("VCC2", 4.5, 36.0),
    "pololu-drv8825": ("VMOT", 8.2, 45.0),
    "pca9685-servo-driver": ("V+", 4.5, 6.0),
}
#: The pin of a driver whose one supply is the motor's.
ONE_FOR_ITS_MOTOR: Mapping[str, str] = {"pololu-drv8833": "VIN", "adafruit-drv8871": "VM"}
#: Pins that have to be high for the part to do anything: a DRV8825 pulls both of its own down, an
#: A4988's RESET floats, and an ESP8266 waits for its EN. From their makers' pages.
HELD_HIGH: Mapping[str, tuple[str, ...]] = {
    "pololu-a4988": ("RESET",), "pololu-drv8825": ("RST", "SLP"), "esp-01": ("EN",),
    "74hc595": ("SRCLR",), "74hc138": ("G1",), "mcp3008": ("VREF",),
    "mcp3208": ("VREF",), "mcp23008": ("RESET",), "mcp23017": ("RESET",), "74hc164": ("~CLR",), "cd4026": ("DEI",), "cd4094": ("OE",),
    "cd4511": ("~LT", "~BL"), "ne555": ("RESET",), "tlc555": ("RESET",),
}
#: Pins that have to be low for the part to answer at all, and that its board holds high.
HELD_DOWN: Mapping[str, tuple[str, ...]] = {
    "adafruit-ccs811": ("!WAKE",),
    "74hc595": ("OE",), "74hc245": ("OE",), "74hc165": ("CLKINH",), "74hc138": ("~G2A", "~G2B"), "74hc4051": ("~E",), "cd4051": ("INH",), "cd4053": ("INH",),
    "cd4017": ("INH", "RESET"), "cd4060": ("RESET",), "cd4026": ("INH", "RESET"), "cd4040": ("RESET",),
    "cd4511": ("LE",), "74hc244": ("~1OE", "~2OE"), "74hc541": ("~OE1", "~OE2"), "74hc573": ("~OE",),
}
#: Chips nothing inside holds those pins of, so that one left open is high at one moment and low at
#: the next: TI's sheets ask for every unused input to be held at VCC or GND.
_DRIFTS = frozenset({
    "74hc595", "74hc138", "mcp3008", "74hc245", "74hc165", "74hc4051", "cd4017", "cd4060",
    "mcp3208", "mcp23008", "mcp23017", "74hc164", "cd4026", "cd4094", "cd4511", "cd4040", "74hc244", "74hc573", "74hc541", "cd4051", "cd4053", "ne555", "tlc555"})


@dataclass(frozen=True, slots=True)
class HeldOff:
    """A part that is wired and does nothing, for a pin of it left open."""

    ref: str
    #: The open pins, by name, and whether they want to be high.
    pins: tuple[tuple[str, NetNode], ...]
    high: bool
    #: Nothing holds the pin either way, so the part works at one moment and not at the next.
    drifts: bool = False


def held_off(doc: PerfDocument, lookup: FootprintLookup) -> tuple[HeldOff, ...]:
    """Every part with a supply and with such a pin on nothing."""
    nets = {node: net for net in doc.nets if len(net.nodes) > 1 for node in net.nodes}
    found = []
    for part in circuit_parts(doc):
        id_ = _catalog_id(part)
        for table, high in ((HELD_HIGH, True), (HELD_DOWN, False)):
            names = table.get(id_, ())
            pins = _pins(part, lookup) if names else ()
            left = tuple((name, node) for name, node in pins if name in names and node not in nets)
            if left and any(nets[node].net_class == "power" for _name, node in pins if node in nets):
                found.append(HeldOff(part.ref, left, high, id_ in _DRIFTS))
    return tuple(found)


def too_low_a_part(doc: PerfDocument, lookup: FootprintLookup) -> tuple[TooLowAPart, ...]:
    """Every part a controller puts more on than its inputs take, once for each controller."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    high = {ref: volts for ref, part in parts.items()
            if (volts := controller_volts(doc, lookup, part)) is not None and volts > MOST_V + 0.4}
    if not high:
        return ()
    nets = {node: net for net in doc.nets for node in net.nodes}
    found = []
    for part in parts.values():
        takes = TAKES_3V3.get(_catalog_id(part), ())
        pins: dict[str, list[tuple[str, NetNode, NetNode, Net]]] = {}
        for name, node in _pins(part, lookup) if takes else ():
            net = nets.get(node)
            # An EN held up by the supply is on no pin that a program drives.
            if name not in takes or net is None or net.net_class != "signal":
                continue
            for other in net.nodes:
                chip = parts.get(other.component_ref)
                if chip is None or other.component_ref not in high or chip is part:
                    continue
                called = next((n for n, its in _pins(chip, lookup) if its == other), "")
                if called and supply_kind(called) is None:
                    pins.setdefault(chip.ref, []).append((name, node, other, net))
                    break
        found += [TooLowAPart(part.ref, chip, high[chip], tuple(its)) for chip, its in pins.items()]
    return tuple(found)


def divided(
    doc: PerfDocument, lookup: FootprintLookup, high: NetNode, name: str, controller: str,
    pin: SupplyWiring, *, on: Net | None = None, beside: tuple[AddPartPayload, ...] = (),
) -> tuple[tuple[AddPartPayload, ...], tuple[SupplyWiring, ...]] | None:
    """The two resistors between ``high`` and the net ``pin`` is about, and all the wiring of them;
    None where there is no ground to go to yet. ``name`` is a net's, for the 5 V side, or that is
    the net ``on``, which has ``high`` already. ``beside`` comes with them, so its names are taken."""
    ground = next((net for net in doc.nets if net.net_class == "ground"
                   and any(node.component_ref == controller for node in net.nodes)), None)
    if ground is None:
        return None
    # A reference a net still names is a deleted part's, with its wires.
    used = {ref.strip().upper() for ref in (
        *references_in_use(doc), *(one.ref for one in beside),
        *(node.component_ref for net in doc.nets for node in net.nodes))}
    upper, lower = (f"R{n}" for n in [n for n in range(1, len(used) + 3) if f"R{n}" not in used][:2])
    return (
        (AddPartPayload(ref=upper, footprint_id="r-axial-4", value=_UPPER),
         AddPartPayload(ref=lower, footprint_id="r-axial-4", value=_LOWER)),
        (SupplyWiring(pin.name, pin.net_class, (*pin.nodes, NetNode(upper, "2"), NetNode(lower, "1")), pin.net_id),
         SupplyWiring(name, "signal", (high, NetNode(upper, "1"))) if on is None
         else SupplyWiring(on.name, on.net_class, (NetNode(upper, "1"),), on.id),
         SupplyWiring(ground.name, "ground", (NetNode(lower, "2"),), ground.id)),
    )


def _pins(part: _Part, lookup: FootprintLookup) -> list[tuple[str, NetNode]]:
    footprint = lookup(part.footprint_id)
    return [] if footprint is None else [
        ((pin_name_of(part, pin) or "").strip(), NetNode(part.ref, pin.number)) for pin in footprint.pins]


def _catalog_id(part: _Part) -> str:
    known = catalog_part_of(part.footprint_id, part.value)
    return known.id if known is not None else ""


__all__ = [
    "MOST_V", "RISES", "SAFE", "TAKES_3V3", "TAKES_5V", "HeldTooHigh", "TooHigh", "TooLowAPart", "controller_volts", "divided", "fits",
    "held_too_high", "supply_net",
    "too_high", "too_low_a_part",
]
