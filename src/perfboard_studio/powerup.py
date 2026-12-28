"""What can power a part, and the one step that wires it there.

Most of what is joined on a board with a module on it is the same two wires over again: its
supply and its ground. They are also the two a beginner gets wrong, so they are not guessed at
here. What gives a supply is listed with its voltage, and somebody chooses.

The two wires after those, a module's SDA and SCL, go to the same two pins of a controller every
time, and ``bus_choices`` lists them the same way.

Pure, like the rest of the engine: ``power_choices`` reads the circuit and every choice carries
the payload of ``part.power``, one step on the undo stack.
"""

from __future__ import annotations

from collections.abc import Container, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace

from .catalog import catalog_part, catalog_part_of, free_reference
from .commands import (
    AddNetPayload,
    AddPartPayload,
    ConnectPinsPayload,
    InsertSnippetPayload,
    PowerPartPayload,
    SupplyWiring,
    next_net_name,
)
from .connectivity import FootprintLookup
from .erc import KIND_BY_ARCHETYPE
from .firmware import is_ground_net
from .i2caddress import SHIFTERS, lines_of, on_i2c, other_side
from .leadwiring import GIVERS, USB_5V
from .model import (
    ComponentInstance,
    Net,
    NetId,
    NetNode,
    PerfDocument,
    SchematicPart,
    declared_pin_name,
    is_negative_rail,
    pin_name_of,
    supply_kind,
    supply_net_class,
)
from .pinfunctions import I2C_PINS
from .siglevel import (
    HELD_DOWN,
    HELD_HIGH,
    MOST_V,
    MOTOR_SUPPLY,
    ONE_FOR_ITS_MOTOR,
    held_too_high,
    supply_net,
    supply_volts,
)
from .signalpin import HELD_UP
from .simparts import cell_volts, volts_in
from .system import circuit_parts

type _Part = ComponentInstance | SchematicPart

#: Supply pins of one chip that are one supply, whatever each is called: a core and its
#: analogue half. Any other two names are two voltages (a stepper driver's VDD and VMOT).
_CELL_PINS = frozenset({"VBAT", "BAT"})
_ONE_SUPPLY = frozenset({"VCC", "AVCC", "DVCC", "VDD", "AVDD", "DVDD", "VDDA", "VCCA"})
#: The most two voltages may differ by and still be called the same: 3 V for 3.3 V.
_SAME_V = 0.4
#: The most that is still a 3.3 V supply.
_LOW_V = 3.6
#: What hears a signal by its own supply: an A4988 wants seven tenths of its VDD, which on 5 V is
#: more than a 3.3 V controller gives.
_HEARS_ITS_OWN = frozenset({"pololu-a4988", "sparkfun-tb6612fng", "adafruit-tmc2209"})

#: What a part is taken to run on where nothing below says: any supply a small board has, and
#: never a battery's or an adapter's own voltage.
USUAL_V = (2.7, 5.5)

#: What each part runs on, least and most, where that is not ``USUAL_V``: by catalog id, from
#: its maker's data. Wrong on the high side it is a dead module, so a part is offered no supply
#: outside these, and the test holds the simulator's own limits against them.
SUPPLY_V: Mapping[str, tuple[float, float]] = {
    # 3.3 V parts. 5 V is the end of them.
    **dict.fromkeys(("nrf24l01", "esp-01", "gy-bmp280", "gy-bme280-3v3", "nokia-5110",
                     "rc522-module"), (2.7, 3.6)),
    "sparkfun-ad8232": (2.7, 3.5),
    # 5 V parts, which 3.3 V does not start.
    **dict.fromkeys(("hc-sr04", "lcd-1602-i2c", "6n137", "mcp2551", "max485", "max485-module", "ds1307",
                     "relay-module-1ch", "relay-module-2ch", "relay-module-4ch", "ds1307-tiny-rtc", "micro-sd-module", "sparkfun-acs712",
                     "ws2812b-strip"), (4.5, 5.5)),
    # Its pad says 5V, and its maker's readme that the red and infrared light run on 3.3.
    "sparkfun-max30105": (3.2, 5.5),
    "max6675-module": (3.0, 5.5),
    "servo-header": (4.5, 6.0),
    "hc-05": (3.6, 6.0),
    "hc-06": (3.6, 6.0),
    "max7219": (4.0, 5.5),
    "max7219-matrix": (4.0, 5.5),
    "max7219-matrix-4": (4.0, 5.5),
    # What a battery may be put on.
    "lm35": (4.0, 30.0),
    "a3144": (4.5, 24.0),
    "hc-sr501": (4.5, 20.0),
    "ne555": (4.5, 16.0),
    "lm386": (4.0, 12.0),
    "lm358": (3.0, 32.0),
    "lm324": (3.0, 32.0),
    "lm393": (2.0, 36.0),
    "lm339": (2.0, 36.0),
    **dict.fromkeys(("cd4011", "cd4013", "cd4017", "cd4060", "cd4066", "cd4093"), (3.0, 18.0)),
    "uln2003-board": (5.0, 12.0),
    "ams1117-33-module": (4.75, 12.0),
    # From the least that keeps their output up to what their sheets run them at.
    "7805": (7.0, 25.0),
    "78l05": (7.0, 20.0),
    "7809": (11.5, 25.0),
    "7812": (14.5, 27.0),
    "mcp1700-3302": (3.7, 6.0),
    "ld1117v33": (4.75, 15.0),
    # Converters, from their chips' sheets: what goes in, whatever is trimmed to come out.
    "mt3608-boost": (2.0, 24.0),
    "xl6009-boost": (5.0, 32.0),
    "lm2596-module": (4.5, 40.0),
    # A board with its regulator behind this pin.
    "sparkfun-pro-mini": (6.0, 12.0),
    "sparkfun-pro-micro": (6.0, 12.0),
    "nodemcu-devkit-1.0": (4.5, 10.0),
    "esp32-devkit-v1": (4.5, 10.0),
    # The logic's; the motor's is in ``MOTOR_SUPPLY``.
    "pololu-a4988": (3.0, 5.5),
    "l293d": (4.5, 7.0),
    # What holds it awake, which is all the logic supply it has.
    "pololu-drv8825": (2.2, 5.25),
    # A motor driver's one supply is the motor's.
    "pololu-drv8833": (2.7, 10.8),
    "adafruit-drv8871": (6.5, 45.0),
}
#: Drivers whose maker asks for a large capacitor beside the motor's supply: the wire to it and
#: the board's own small ones ring higher than the chip stands.
_RINGS = frozenset({"pololu-a4988", "pololu-drv8825"})
#: A part that takes more than an AVR board's own 3.3 V has to give, which is 50 mA on a Nano.
_HUNGRY = frozenset({"esp-01"})
_WEAK_3V3 = frozenset({"arduino-nano", "sparkfun-pro-mini", "sparkfun-pro-micro"})
#: Two knobs and a button, with "+5V" printed beside the pin: what they are given is what comes out,
#: and a 3.3 V controller has to give them its own.
_PRINTED_ONLY = frozenset({"ky-023-joystick", "sparkfun-max30105"})
#: Parts a supply pin of which is not to be put on a supply: a buzzer is switched, and a serial
#: adapter's VCC gives.
#: A chip's second supply that is ground in every circuit whose signals stay above that.
_BELOW: Mapping[str, str] = {"74hc4051": "VEE"}
NOT_POWERED: frozenset[str] = frozenset({"buzzer-active-12mm", "buzzer-passive-12mm", "ftdi-basic"})


#: A converter's four wires, whose names are not a supply's: what each is. Its two minuses are one
#: piece of copper.
_CONVERTERS: Mapping[str, Mapping[str, str]] = {
    "mt3608-boost": {"VIN+": "power", "VIN-": "ground", "VOUT+": "power-out", "VOUT-": "ground"},
    "xl6009-boost": {"IN+": "power", "IN-": "ground", "OUT+": "power-out", "OUT-": "ground"},
    "lm2596-module": {"IN+": "power", "IN-": "ground", "OUT+": "power-out", "OUT-": "ground"},
    **{id_: {"IN": "power", "GND": "ground", "OUT": "power-out"}
       for id_ in ("7805", "7809", "7812", "78l05", "mcp1700-3302", "ld1117v33")},
    # What the load gets, through the charger's own switch.
    "tp4056-module": {"OUT+": "power-out", "OUT-": "ground"},
}

#: A board whose supply's two pins are printed "+" and "-", among others.
_PLUS_MINUS: Mapping[str, Mapping[str, str]] = {
    id_: {"+": "power", "-": "ground"}
    for id_ in ("uln2003-board", "servo-header", "sensor-board-3pin", "sensor-board-4pin")}

#: What a regulator in a three-legged package gives, and the capacitor its sheet asks for at its
#: input and at its output: without them it may sing instead of holding still.
_REGULATORS: Mapping[str, tuple[float, str, str]] = {
    **dict.fromkeys(("7805", "78l05"), (5.0, "330nF", "100nF")),
    "7809": (9.0, "330nF", "100nF"),
    "7812": (12.0, "330nF", "100nF"),
    "mcp1700-3302": (3.3, "1uF", "1uF"),
    "ld1117v33": (3.3, "100nF", "10uF"),
}

#: Where a supply goes INTO a controller board that has its own USB: the pin, and the least and the
#: most it takes there. From the makers' own pages; on most of them it is the pin their 5 V comes
#: out of as well. A XIAO has none: its maker asks for a diode in that wire.
WAYS_IN: Mapping[str, tuple[tuple[str, float, float], ...]] = {
    "raspberry-pi-pico": (("VSYS", 1.8, 5.5),),
    **dict.fromkeys(("esp32-devkitc", "esp32-s3-devkitc-1", "esp32-c3-devkitm-1", "wemos-d1-mini"),
                    (("5V", 4.7, 5.5),)),
    # Its USB comes to this pin over a diode, and its regulator is behind it.
    **dict.fromkeys(("esp32-devkit-v1", "nodemcu-devkit-1.0"), (("VIN", 4.5, 10.0),)),
    "arduino-nano": (("+5V", 4.7, 5.5), ("VIN", 7.0, 12.0)),
    "sparkfun-pro-micro": (("RAW", 6.0, 12.0),),
    **dict.fromkeys(("seeed-xiao-esp32c3", "seeed-xiao-rp2040"), ()),
}
#: A board's pin that is on the same wire as its USB, or a diode away from it.
_ON_ITS_USB: Mapping[str, str] = {
    **{id_: ways[0][0] for id_, ways in WAYS_IN.items() if ways and id_ != "sparkfun-pro-micro"},
    "seeed-xiao-esp32c3": "5V", "seeed-xiao-rp2040": "5V",
}
#: What to know about a board that has a supply of its own from then on.
ONE_AT_A_TIME = (
    "Take this supply off while the board's own USB cable is in: two supplies on one pin can "
    "harm the board."
)
#: The converters whose output a screw sets, and what to do with it before a board is on it.
_TURNED = frozenset({"mt3608-boost", "lm2596-module"})
TURN_IT_FIRST = (
    "Turn the converter's screw until a meter reads 5 V at its output, and only then connect the "
    "board. Take this supply off while the board's own USB cable is in."
)
#: Everything a ``PowerChoice.note`` can say.
POWER_NOTES = (ONE_AT_A_TIME, TURN_IT_FIRST)
#: What looks after one lithium cell, and what a cell is said to give.
_CHARGER = "tp4056-module"
_CELL = 3.7


@dataclass(frozen=True, slots=True)
class BusChoice:
    """A controller a part's SDA and SCL can go to, and the pins they go to there."""

    controller: str
    pins: tuple[str, str]
    payload: PowerPartPayload


@dataclass(frozen=True, slots=True)
class PowerChoice:
    """One thing a part can be powered from."""

    #: What the supply is called: its net's name, or the one it is about to have.
    name: str
    #: What it gives, where anything says.
    volts: float | None
    #: The part it comes from: the one whose pin gives it, or the first on the net.
    source: str
    payload: PowerPartPayload
    #: What somebody has to know who takes it, in English: the interface says it in its language.
    note: str = ""


@dataclass(frozen=True, slots=True)
class _Lead:
    node: NetNode
    name: str
    role: str
    net: Net | None

    @property
    def ground(self) -> bool:
        return self.role == "ground" or (not self.role and supply_net_class(self.name) == "ground")


@dataclass(frozen=True, slots=True)
class _Source:
    name: str
    volts: float | None
    ref: str
    net: Net | None
    node: NetNode | None


def power_choices(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> tuple[PowerChoice, ...]:
    """What ``ref`` can be powered from, the likeliest first, and nothing that would harm it:
    empty where it needs nothing, has two different supplies, or no supply there is suits it. A part whose supply is wired and whose
    ground is not has one choice, with no voltage: the ground."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    part = parts.get(ref)
    if part is None:
        return ()
    leads = _leads(doc, lookup, part)
    if not leads or _brings_power(part, lookup, leads):
        return ()
    id_ = _catalog_id(part)
    if id_ in _LAMPS:
        return _lamp_choices(doc, lookup, part, leads, parts)
    if id_ in WAYS_IN:
        return _board_choices(doc, lookup, part, leads, parts)
    if id_ == _CHARGER:
        return _charger_choices(doc, lookup, part, leads, parts)
    if id_ in NOT_POWERED:
        return ()
    least, most = SUPPLY_V.get(id_, USUAL_V)
    if id_ in _HEARS_ITS_OWN and _only_3v3(parts):
        most = _LOW_V
    turning = False
    if (motor := MOTOR_SUPPLY.get(id_)) is not None:
        its = [lead for lead in leads if lead.name == motor[0]]
        rest = [lead for lead in leads if lead.name != motor[0]]
        wanted: list[_Lead] | None = _supply_pins(part, lookup, rest)
        if wanted is None and id_ in HELD_HIGH:
            wanted = [lead for lead in rest if lead.net is None and lead.name in HELD_HIGH[id_]]
        if not wanted and not any(lead.net for lead in its):
            turning, (least, most), wanted = True, motor[1:], its
    else:
        wanted = _supply_pins(part, lookup, leads)
    if wanted is None:
        return ()
    grounds = [lead for lead in leads if lead.ground]
    bare = grounds if not any(lead.net for lead in grounds) else []
    bare += [lead for lead in leads if lead.net is None and lead.name in HELD_DOWN.get(id_, ())]
    if not any(is_negative_rail(net) for net in doc.nets):
        bare += [lead for lead in leads if lead.net is None and lead.name == _BELOW.get(id_)]
    if (turning or not wanted) and (up := [lead for lead in leads if lead.net is None and lead.name in HELD_HIGH.get(id_, ())]):
        # Its supply is there, and the pin that switches it on was left out: they go together.
        net = next((lead.net for lead in leads if lead.role == "power" and lead.net is not None
                    and (motor is None or lead.name != motor[0])), None)
        if net is not None:
            down = _ground(doc, lookup, bare, None) if bare else None
            return (PowerChoice(net.name, net.voltage_v or volts_in(net.name), _first_ref(SupplyWiring(
                net.name, "power", net.nodes), ref), PowerPartPayload(ref=ref, wirings=(SupplyWiring(
                    name=net.name, net_class="power", nodes=tuple(lead.node for lead in up), net_id=net.id),
                    *(() if down is None else (down,))))),)
    if not wanted:
        # Only a part that is powered already: on its own, a ground is half an answer.
        ground = _ground(doc, lookup, bare, None) if bare and any(
            lead.net is not None and lead.net.net_class == "power" for lead in leads) else None
        if ground is None:
            return ()
        return (PowerChoice(ground.name, None, _first_ref(ground, ref),
                            PowerPartPayload(ref=ref, wirings=(ground,))),)

    asks = next((volts for lead in wanted if (volts := volts_in(lead.name)) is not None), None)
    if id_ in _PRINTED_ONLY:
        asks = None
    choices = []
    sources = list(_sources(doc, lookup, ref))
    if wanted and not turning:
        wanted += [lead for lead in leads if lead.net is None and lead.name in HELD_HIGH.get(id_, ())
                   and lead not in wanted]
    if id_ in _HUNGRY:
        sources = [one for one in sources if _from_beside(doc, lookup, parts, one, _WEAK_3V3)]
    if turning or id_ in ONE_FOR_ITS_MOTOR:
        own = [one for one in sources if _from_beside(doc, lookup, parts, one, GIVERS)]
        # A small motor turns on a controller's 5 V, which is its USB's; its 3.3 V is for sensors.
        sources = own if own or turning else [one for one in sources if one.volts is None or one.volts > _LOW_V]
    if id_ in _CONVERTERS:
        # What is made of a battery is not made of what the controller has left.
        sources = [one for one in sources if one.net is not None or _catalog_id(parts[one.ref]) not in GIVERS] or sources
    for source in sources:
        if source.volts is None:
            # Nobody knows what it is, so a part 5 V would end is not put on it.
            if most < 5:
                continue
        elif not least <= source.volts <= most or (
            asks is not None and abs(asks - source.volts) > _SAME_V):
            continue
        nodes = tuple(lead.node for lead in wanted)
        wirings = [SupplyWiring(
            name=source.name, net_class="power", net_id=source.net.id if source.net is not None else None,
            nodes=nodes if source.node is None else (source.node, *nodes))]
        giver = parts.get(source.ref)
        brought: tuple[AddPartPayload, ...] = ()
        if id_ in _REGULATORS:
            brought, wirings = _with_capacitors(doc, parts, _REGULATORS[id_], leads, source, wirings)
        if turning and id_ in _RINGS and not _has_capacitor(source.net, parts):
            brought = (_capacitor(doc, parts, "100uF"),)
            wirings = [replace(wirings[0], nodes=(*wirings[0].nodes, NetNode(brought[0].ref, "1")))]
        ground = _ground(doc, lookup, bare + [
            _Lead(NetNode(one.ref, "2"), "-", "ground", None) for one in brought], giver)
        if ground is not None:
            wirings.append(ground)
        choices.append(PowerChoice(
            source.name, source.volts, source.ref,
            PowerPartPayload(ref=ref, wirings=tuple(wirings), parts=brought),
            ONE_AT_A_TIME if id_ in USB_5V else ""))
    # A regulated supply before a battery's own voltage; one that says nothing is last. Beside a
    # 3.3 V controller its own voltage is first: what a part gives back is as high as its supply.
    low = _only_3v3(parts)
    return tuple(sorted(choices, key=lambda c: (
        c.volts is None, (c.volts or 0.0) > 5.5, low and (c.volts or 0.0) > 3.6, -(c.volts or 0.0))))


def _from_beside(
    doc: PerfDocument, lookup: FootprintLookup, parts: Mapping[str, _Part], source: _Source, boards: Container[str],
) -> bool:
    """Whether a supply comes from something other than one of ``boards``: a battery, a jack, and
    not what a controller has left."""
    if source.net is None:
        return _catalog_id(parts[source.ref]) not in boards
    return any(_gives_to(doc, lookup, parts, node) and _catalog_id(parts[node.component_ref]) not in boards
               for node in source.net.nodes)


def _board_choices(
    doc: PerfDocument, lookup: FootprintLookup, part: _Part, leads: list[_Lead], parts: Mapping[str, _Part],
) -> tuple[PowerChoice, ...]:
    """What a controller board can run from, each at the pin that takes it. Its USB runs it as well,
    so nothing is missing where there is none, and another controller's own supply is not one. A
    supply net nobody feeds is last, where its voltage is what the board gives: it is joined to that."""
    ways = [(lead, least, most) for name, least, most in WAYS_IN[_catalog_id(part)]
            for lead in [next((one for one in leads if one.name == name), None)] if lead is not None]
    grounds = [lead for lead in leads if lead.ground]
    bare = grounds if not any(lead.net for lead in grounds) else []

    def from_outside(net: Net) -> bool:
        return any(node.component_ref != part.ref and _gives_to(doc, lookup, parts, node) for node in net.nodes)

    def given() -> list[PowerChoice]:
        """The supply nets nobody feeds, at the pin that gives what they ask for."""
        found = []
        fed_by = {net.id for net in doc.nets if any(
            _gives_to(doc, lookup, parts, node) or (
                node.component_ref in parts and _catalog_id(parts[node.component_ref]) in GIVERS) for node in net.nodes)}
        gives = [one for one in _sources(replace(doc, nets=()), lookup, "") if one.ref == part.ref and one.node is not None]
        for net in doc.nets:
            volts = net.voltage_v if net.voltage_v is not None else volts_in(net.name)
            pin = next((one.node for one in gives if volts is not None and one.volts is not None
                        and abs(one.volts - volts) <= _SAME_V), None)
            if net.net_class != "power" or not net.nodes or net.id in fed_by or pin is None or any(
                    lead.node == pin and lead.net is not None for lead in leads):
                continue
            ground = _ground(doc, lookup, bare, None)
            wiring = SupplyWiring(name=net.name, net_class="power", net_id=net.id, nodes=(pin,))
            found.append(PowerChoice(net.name, volts, part.ref, PowerPartPayload(
                ref=part.ref, wirings=(wiring,) if ground is None else (wiring, ground), gives=True)))
        return found

    if any(lead.net is not None and from_outside(lead.net) for lead, _least, _most in ways):
        # It has its supply, and may still have to give the rest theirs: 12 V at VIN and 5 V to a sensor.
        if more := given():
            return tuple(more)
        ground = _ground(doc, lookup, bare, None) if bare else None
        return () if ground is None else (PowerChoice(
            ground.name, None, _first_ref(ground, part.ref), PowerPartPayload(ref=part.ref, wirings=(ground,))),)
    choices = []
    taken = {net.name.strip().upper() for net in doc.nets}
    for source in _sources(doc, lookup, part.ref):
        turned = source.volts is None and source.net is None and _catalog_id(parts[source.ref]) in _TURNED
        if turned:
            # It gives what its screw is turned to, and the board says what that has to be.
            source = replace(source, name="+5V" if "+5V" not in taken else next_net_name(doc), volts=5.0)
        way = next((lead for lead, least, most in ways
                    if source.volts is not None and least <= source.volts <= most), None)
        if way is None or _catalog_id(parts[source.ref]) in GIVERS or (
            source.net is not None and not from_outside(source.net)):
            continue
        if way.net is None:
            wiring = SupplyWiring(
                name=source.name, net_class="power", net_id=source.net.id if source.net is not None else None,
                nodes=(way.node,) if source.node is None else (source.node, way.node))
        elif source.node is not None:
            # The board gives its 5 V to the rest already: what feeds it goes on the same net.
            wiring = SupplyWiring(name=way.net.name, net_class="power", net_id=way.net.id, nodes=(source.node,))
        else:
            continue
        ground = _ground(doc, lookup, bare, parts.get(source.ref))
        choices.append(PowerChoice(
            wiring.name, source.volts, source.ref,
            PowerPartPayload(ref=part.ref, wirings=(wiring,) if ground is None else (wiring, ground)),
            TURN_IT_FIRST if turned else ONE_AT_A_TIME if way.name == _ON_ITS_USB.get(_catalog_id(part)) else ""))
    choices.sort(key=lambda choice: abs((choice.volts or 0.0) - 5.0))
    choices += given()
    if not choices and bare and any(net.net_class == "ground" and net.nodes for net in doc.nets):
        # Nothing here is a supply for it, a motor's battery say, and its USB runs it: what it tells
        # the rest is told against their ground all the same.
        ground = _ground(doc, lookup, bare, None)
        if ground is not None:
            choices.append(PowerChoice(
                ground.name, None, _first_ref(ground, part.ref), PowerPartPayload(ref=part.ref, wirings=(ground,))))
    return tuple(choices)


def fed_beside_usb(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> NetNode | None:
    """The pin of a controller board a supply of the circuit's comes in at, where the board's own
    USB is on the same wire: the two are never to be there at once."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    part = parts.get(ref)
    if part is None or (pin := _ON_ITS_USB.get(_catalog_id(part))) is None:
        return None
    return next((lead.node for lead in _leads(doc, lookup, part) if lead.name == pin and lead.net is not None and any(
        node.component_ref != ref and _gives_to(doc, lookup, parts, node) for node in lead.net.nodes)), None)


def power_entry(doc: PerfDocument, lookup: FootprintLookup) -> InsertSnippetPayload | None:
    """What a circuit with a supply net and nothing on it to feed it could have there, joined to it
    and to the ground: a USB-C socket for 5 V, a battery for 9 V or one cell's 3.7 V, a barrel jack
    for more. None where nobody can say how much it wants."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    nets = [net for net in doc.nets if net.nodes]
    ground = next((net for net in nets if net.net_class == "ground"), None)
    if ground is None:
        return None
    for net in nets:
        if net.net_class != "power" or is_negative_rail(net) or any(
                _gives_to(doc, lookup, parts, node) for node in net.nodes):
            continue
        volts = net.voltage_v if net.voltage_v is not None else volts_in(net.name)
        if volts == 5.0 and any(_from_its_usb(parts, node) for node in net.nodes):
            continue
        if volts is None:
            # What everything on it can run from, 5 V before 9.
            takes = [SUPPLY_V.get(id_, USUAL_V) for node in net.nodes if node.component_ref in parts
                     and (id_ := _catalog_id(parts[node.component_ref])) and KIND_BY_ARCHETYPE[
                         footprint.body.archetype if (footprint := lookup(parts[node.component_ref].footprint_id))
                         else "module-board"] in ("chip", "module")]
            volts = next((one for one in (5.0, 9.0) if takes and all(a <= one <= b for a, b in takes)), None)
        id_ = {5.0: "usb-c-panel", 9.0: "battery-9v-clip", 3.7: "battery-lipo"}.get(
            volts or 0.0, "dc-jack-panel" if volts is not None and 6.0 <= volts <= 24.0 else "")
        part = catalog_part(id_)
        if part is None:
            continue
        ref = free_reference(doc, "BT" if part.symbol == "battery" else "J", unwired=True)
        return InsertSnippetPayload(
            name=part.name, brings_power=True,
            parts=(AddPartPayload(ref=ref, footprint_id=part.footprint_id, value=part.placed_value,
                                  pin_names=part.pin_names, symbol=part.symbol, pin_roles=part.pin_roles),),
            connect_existing=(ConnectPinsPayload(id=net.id, nodes=(NetNode(ref, "1"),)),
                              ConnectPinsPayload(id=ground.id, nodes=(NetNode(ref, "2"),))))
    return None


def motor_entry(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> InsertSnippetPayload | None:
    """What a driver could have on the supply of what it drives, with that on nothing and no supply
    here that suits it: 12 V for a stepper's, which wants more than it is rated for, four AA cells
    where their 6 V will do, and 9 V from an adapter where it will not."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    part = parts.get(ref)
    if part is None:
        return None
    id_ = _catalog_id(part)
    name, least, most = MOTOR_SUPPLY.get(id_) or (ONE_FOR_ITS_MOTOR.get(id_, ""), *SUPPLY_V.get(id_, USUAL_V))
    leads = _leads(doc, lookup, part)
    its = [lead for lead in leads if lead.name == name]
    if not its or any(lead.net for lead in its):
        return None
    volts = 12.0 if id_ in _RINGS else 6.0 if least <= 6.0 <= most else 9.0
    brings = catalog_part("battery-aa-holder" if volts == 6.0 else "dc-jack-panel")
    if brings is None:
        return None
    plus = NetNode(free_reference(doc, "BT" if volts == 6.0 else "J", unwired=True), "1")
    new = [AddPartPayload(ref=plus.component_ref, footprint_id=brings.footprint_id,
                          # How many cells there are is the volts, and how many are drawn.
                          value="4xAA" if volts == 6.0 else brings.placed_value, pin_names=brings.pin_names,
                          symbol=brings.symbol, pin_roles=brings.pin_roles)]
    if id_ in _RINGS:
        new.append(_capacitor(doc, parts, "100uF"))
    taken = {net.name.strip().upper() for net in doc.nets}
    rail = _rail(volts)
    bare = [lead.node for lead in leads if lead.ground] if not any(lead.net for lead in leads if lead.ground) else []
    ground = _ground(doc, lookup, [_Lead(node, "GND", "ground", None) for node in (
        *(NetNode(one.ref, "2") for one in new), *bare)], next(
            (one for one in parts.values() if _catalog_id(one) in GIVERS), None))
    if ground is None:
        ground = SupplyWiring(name="GND", net_class="ground", nodes=(NetNode(plus.component_ref, "2"),))
    supply = AddNetPayload(name=rail if rail not in taken else next_net_name(doc), net_class="power", voltage_v=volts,
                           nodes=(*(NetNode(one.ref, "1") for one in new), *(lead.node for lead in its)))
    return InsertSnippetPayload(
        name=brings.name, parts=tuple(new), brings_power=True,
        new_nets=(supply,) if ground.net_id is not None else (supply, AddNetPayload(
            name=ground.name, net_class="ground", nodes=ground.nodes)),
        connect_existing=() if ground.net_id is None else (ConnectPinsPayload(id=ground.net_id, nodes=ground.nodes),))


def _turns(part: AddPartPayload, pin: str) -> bool:
    """Whether a motor runs from what is on this pin."""
    known = catalog_part_of(part.footprint_id, part.value)
    if known is None:
        return False
    name = dict(known.pin_names).get(pin, "")
    return name == MOTOR_SUPPLY[known.id][0] if known.id in MOTOR_SUPPLY else (
        name == ONE_FOR_ITS_MOTOR.get(known.id))


def fed(doc: PerfDocument, lookup: FootprintLookup, block: InsertSnippetPayload) -> InsertSnippetPayload:
    """A ready circuit on what there is already: its +5V on the controller's 5 V or on the net that
    has it under another name, and its ground with theirs. A supply it makes itself is left alone,
    and beside a 3.3 V controller what only gives that a signal runs on 3.3 V."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    brought = {known.id for part in block.parts
               if (known := catalog_part_of(part.footprint_id, part.value)) is not None}
    if any(part.symbol == "battery" for part in block.parts) or brought & ({*_CONVERTERS, _CHARGER} - _REGULATORS.keys()):
        made: set[float] | None = None
    else:
        made = {_REGULATORS[id_][0] for id_ in brought if id_ in _REGULATORS}
    low, its_own = _only_3v3(parts), bool(brought & _HEARS_ITS_OWN)
    new, existing = list(block.new_nets), list(block.connect_existing)
    giver = next((part for part in parts.values() if _catalog_id(part) in GIVERS), None)

    def lower(nodes: Sequence[NetNode]) -> bool:
        """Whether what is on them is better off on 3.3 V here than on the 5 V it was drawn for."""
        # A resistor there may be on its way to an LED: then all of the circuit has to do with less.
        on_it = [part for part in block.parts if any(node.component_ref == part.ref for node in nodes)]
        sensed = any(part.pin_roles for part in on_it)
        return low and (its_own or all(_only_signals(part, lookup) for part in (on_it if sensed else block.parts)))

    named = {net.id: net for net in doc.nets if net.net_class == "power"}
    for one in block.connect_existing:
        # A 5 V net that is there already took it by its name.
        there = named.get(one.id)
        if there is None or made is None or not lower(one.nodes) or (
                there.voltage_v if there.voltage_v is not None else volts_in(there.name)) != 5.0:
            continue
        less = next((source for source in _sources(doc, lookup, "") if source.volts is not None
                     and abs(source.volts - 3.3) <= _SAME_V), None)
        if less is not None and less.net is not None:
            existing[existing.index(one)] = ConnectPinsPayload(id=less.net.id, nodes=one.nodes)
        elif less is not None and less.node is not None:
            existing.remove(one)
            new.append(AddNetPayload(name=less.name, net_class="power", nodes=(less.node, *one.nodes)))
    for net in block.new_nets:
        volts = net.voltage_v if net.voltage_v is not None else volts_in(net.name)
        if net.net_class != "power" or volts is None or volts <= 0 or made is None or volts in made:
            continue
        wanted = 3.3 if volts == 5.0 and lower(net.nodes) else volts
        turns = any(_turns(part, node.pin) for part in block.parts for node in net.nodes if node.component_ref == part.ref)
        source = next((one for one in _sources(doc, lookup, "") if one.volts is not None
                       and abs(one.volts - wanted) <= _SAME_V
                       and (not turns or _from_beside(doc, lookup, parts, one, GIVERS))), None)
        if source is None:
            continue
        giver = parts[source.ref]
        new.remove(net)
        if source.net is not None:
            existing.append(ConnectPinsPayload(id=source.net.id, nodes=net.nodes))
        elif source.node is not None:
            new.append(replace(net, name=net.name if wanted == volts else source.name, nodes=(source.node, *net.nodes)))
    if giver is None:
        return block
    grounds = [net for net in new if net.net_class == "ground"]
    ground = next((net for net in grounds if net.name.strip().upper() == "GND"), next(iter(grounds), None))
    joined = {net.id for net in doc.nets if net.net_class == "ground"}
    wiring = _ground(doc, lookup, [
        _Lead(node, "GND", "ground", None) for node in (ground.nodes if ground is not None else ())], giver)
    if wiring is None:
        pass
    elif ground is None:
        # Its own ground joins one that is there: the controller's with it, where that was on nothing.
        if any(one.id == wiring.net_id for one in existing) and wiring.net_id in joined:
            existing.append(ConnectPinsPayload(id=wiring.net_id, nodes=wiring.nodes))
    else:
        new.remove(ground)
        if wiring.net_id is not None:
            existing.append(ConnectPinsPayload(id=wiring.net_id, nodes=wiring.nodes))
        else:
            new.append(replace(ground, nodes=wiring.nodes))
    return replace(block, new_nets=tuple(new), connect_existing=tuple(existing))


#: What runs on 3.3 V as well as on 5, and answers at the height of its supply or hears by it.
_READ_ON_3V3 = frozenset({
    "sparkfun-soil-moisture", "sparkfun-soil-moisture-cable", "sparkfun-temt6000", "mcp3008", "74hc595", "74hc165",
    "max6675-module"})


def could_be_3v3(doc: PerfDocument, lookup: FootprintLookup, net: Net) -> bool:
    """Whether a net named for 5 V has nothing to give it that yet, and only what 3.3 V is as good
    for: beside a 3.3 V controller it is better off on that."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    volts = net.voltage_v if net.voltage_v is not None else volts_in(net.name)
    return net.net_class == "power" and volts == 5.0 and bool(net.nodes) and all(
        node.component_ref in parts and _only_signals(parts[node.component_ref], lookup)
        and not _gives_to(doc, lookup, parts, node) for node in net.nodes)


def _only_signals(part: AddPartPayload | _Part, lookup: FootprintLookup) -> bool:
    """A resistor, a capacitor, a button, a sensor that is a resistor or one that runs on 3.3 V as
    well, or a driver that hears against its logic supply: what is between a supply and a pin that
    reads it."""
    known, footprint = catalog_part_of(part.footprint_id, part.value), lookup(part.footprint_id)
    if known is not None and (
            on_i2c(known.id) or known.id in HELD_UP or known.id in _READ_ON_3V3 or known.id in _HEARS_ITS_OWN):
        # What pulls its own wire up: to the voltage that is on it.
        return SUPPLY_V.get(known.id, USUAL_V)[0] <= 3.3
    return (known is not None and known.id in ("gl5528", "ntc-mf52", "tcrt5000")) or (
        footprint is not None and footprint.body.archetype not in ("led-round", "relay-box")
        and KIND_BY_ARCHETYPE[footprint.body.archetype] == "passive")


def _gives_to(doc: PerfDocument, lookup: FootprintLookup, parts: Mapping[str, _Part], node: NetNode) -> bool:
    """Whether a supply comes in or out at this pin: a battery's plus, a converter's output."""
    part = parts.get(node.component_ref)
    if part is None:
        return False
    leads = _leads(doc, lookup, part)
    lead = next((one for one in leads if one.node == node), None)
    return lead is not None and (lead.role == "power-out" or (_gives(lead) and _brings_power(part, lookup, leads)))


def _from_its_usb(parts: Mapping[str, _Part], node: NetNode) -> bool:
    """Whether a controller board's USB gives 5 V at this pin, one that is not marked as giving."""
    part = parts.get(node.component_ref)
    pin = USB_5V.get(_catalog_id(part)) if part is not None else None
    return part is not None and pin is not None and (declared_pin_name(part, node.pin) or "").upper() == pin


def _charger_choices(
    doc: PerfDocument, lookup: FootprintLookup, part: _Part, leads: list[_Lead], parts: Mapping[str, _Part],
) -> tuple[PowerChoice, ...]:
    """The cell a charger looks after, on two wires of their own: its minus is not the circuit's
    ground, which is behind the switch that saves the cell. Its 5 V comes in at its own socket."""
    ends = _pair(leads, ("B+", "B-"))
    if ends is None or any(lead.net for lead in ends):
        return ()
    taken = {net.name.strip().upper() for net in doc.nets}
    names = ("CELL+", "CELL-")
    if taken & set(names):
        names = (f"{part.ref} CELL+", f"{part.ref} CELL-")
    choices = []
    for ref, cell in parts.items():
        theirs = _leads(doc, lookup, cell)
        poles = _pair(theirs, ("+", "-"))
        if poles is None or any(lead.net for lead in poles) or not _is_cell(cell):
            continue
        choices.append(PowerChoice(names[0], _CELL, ref, PowerPartPayload(ref=part.ref, wirings=(
            SupplyWiring(name=names[0], net_class="power", nodes=(poles[0].node, ends[0].node)),
            SupplyWiring(name=names[1], net_class="ground", nodes=(poles[1].node, ends[1].node))))))
    return tuple(choices)


def _makes(part: _Part) -> float | None:
    """What a part's output is, where its pin's name does not say and the part does."""
    id_ = _catalog_id(part)
    return _REGULATORS[id_][0] if id_ in _REGULATORS else _CELL if id_ == _CHARGER else None


def _behind_a_charger(doc: PerfDocument, lookup: FootprintLookup) -> set[NetId]:
    """The two nets between a cell and its charger, which are nothing else's supply or ground."""
    return {lead.net.id for part in circuit_parts(doc) if _catalog_id(part) == _CHARGER
            for lead in _leads(doc, lookup, part) if lead.name in ("B+", "B-") and lead.net is not None}


def _is_cell(part: _Part) -> bool:
    """Whether it is one lithium cell: 3.6 or 3.7 V."""
    volts = cell_volts(part.value) if part.symbol == "battery" else None
    return volts is not None and 3.5 <= volts <= 4.3


def _capacitor(doc: PerfDocument, parts: Mapping[str, _Part], value: str, after: int = 0) -> AddPartPayload:
    """A capacitor nobody has a name for yet, ``after`` others that come with it."""
    number = int(free_reference(doc, "C", unwired=True)[1:]) + after
    while any(node.component_ref == f"C{number}" for net in doc.nets for node in net.nodes) or f"C{number}" in parts:
        number += 1
    can = {"10uF": "c-elec-d5-p2", "100uF": "c-elec-d6.3-p2"}.get(value)
    return AddPartPayload(ref=f"C{number}", footprint_id=can or "c-disc-p2", value=value,
                          pin_names=(("1", "+"), ("2", "-")) if can else ())


def _has_capacitor(net: Net | None, parts: Mapping[str, _Part]) -> bool:
    return net is not None and any(
        node.component_ref.startswith("C") and node.component_ref in parts for node in net.nodes)


def _with_capacitors(
    doc: PerfDocument, parts: Mapping[str, _Part], regulator: tuple[float, str, str], leads: list[_Lead],
    source: _Source, wirings: list[SupplyWiring],
) -> tuple[tuple[AddPartPayload, ...], list[SupplyWiring]]:
    """The two capacitors a regulator wants beside it, and its output on a net of its own; neither
    where one is there already."""
    volts, at_input, at_output = regulator
    brought: list[AddPartPayload] = []

    def one_more(value: str) -> NetNode:
        brought.append(_capacitor(doc, parts, value, len(brought)))
        return NetNode(brought[-1].ref, "1")

    if not _has_capacitor(source.net, parts):
        wirings = [replace(wirings[0], nodes=(*wirings[0].nodes, one_more(at_input)))]
    out = next(lead for lead in leads if lead.name == "OUT")
    if not _has_capacitor(out.net, parts):
        pin = one_more(at_output)
        if out.net is not None:
            wirings.append(SupplyWiring(
                name=out.net.name, net_class="power", net_id=out.net.id, nodes=(pin,)))
        else:
            taken = {net.name.strip().upper() for net in doc.nets}
            name = _rail(volts)
            wirings.append(SupplyWiring(
                name=name if name not in taken and name != source.name.upper() else next_net_name(doc),
                net_class="power", nodes=(out.node, pin)))
    return tuple(brought), wirings


def _rail(volts: float) -> str:
    """What a supply of so much is called: "+5V", "+3V3"."""
    whole = f"{volts:g}"
    return f"+{whole.replace('.', 'V')}" if "." in whole else f"+{whole}V"


#: LEDs one of a circuit's supplies may light by itself, which is what one is for where no
#: controller switches it.
_LAMPS = frozenset({"led-5mm", "led-3mm"})
#: What an LED is given, and what is left of the supply across it.
_LAMP_A, _LAMP_V = 0.01, 2.0
_E12 = (10, 12, 15, 18, 22, 27, 33, 39, 47, 56, 68, 82)


def _lamp_choices(
    doc: PerfDocument, lookup: FootprintLookup, part: _Part, leads: list[_Lead], parts: Mapping[str, _Part],
) -> tuple[PowerChoice, ...]:
    """An LED with nothing on its leads, lit by a supply through a resistor of its own. Not beside
    a controller: there ``leadwiring`` gives it a pin."""
    if any(_catalog_id(one) in GIVERS for one in parts.values()) or any(lead.net for lead in leads):
        return ()
    anode, cathode = (next((lead for lead in leads if lead.name == name), None) for name in "AK")
    if anode is None or cathode is None:
        return ()
    ref = part.ref
    taken = {net.name.strip().upper() for net in doc.nets}
    name = f"{ref}_LED"
    choices = []
    for source in _sources(doc, lookup, ref):
        # Below 3 V many of them stay dark, and above 24 V the resistor gets hot.
        if source.volts is None or not 3.0 <= source.volts <= 24.0 or name.upper() in taken:
            continue
        ground = _ground(doc, lookup, [cathode], parts.get(source.ref))
        if ground is None:
            continue
        line = AddPartPayload(ref=free_reference(doc, "R", unwired=True), footprint_id="r-axial-4",
                              value=_lamp_ohms(source.volts))
        end = NetNode(line.ref, "1")
        choices.append(PowerChoice(source.name, source.volts, source.ref, PowerPartPayload(ref=ref, wirings=(
            SupplyWiring(name=source.name, net_class="power", net_id=source.net.id if source.net is not None else None,
                         nodes=(end,) if source.node is None else (source.node, end)),
            SupplyWiring(name=name, net_class="signal", nodes=(NetNode(line.ref, "2"), anode.node)),
            ground), parts=(line,))))
    return tuple(sorted(choices, key=lambda choice: choice.volts or 0.0))


def _lamp_ohms(volts: float) -> str:
    """The next resistor sold above the one that gives an LED its 10 mA."""
    ohms = (volts - _LAMP_V) / _LAMP_A
    sold = next(step * scale for scale in (1, 10, 100) for step in _E12 if step * scale >= ohms - 1e-6)
    return f"{sold / 1000:g}k" if sold >= 1000 else str(sold)


def _only_3v3(parts: Mapping[str, _Part]) -> bool:
    """Whether every controller there is works at 3.3 V, and there is one."""
    volts = [giver.volts for part in parts.values() if (giver := GIVERS.get(_catalog_id(part))) is not None]
    return bool(volts) and all(one == "+3V3" for one in volts)


def bus_choices(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> tuple[BusChoice, ...]:
    """The controllers whose I2C ``ref``'s SDA and SCL can join; nothing for a part without the two,
    with either wired already, or where the controller's own two are in use for something else."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    part = parts.get(ref)
    if part is None or _catalog_id(part) in I2C_PINS:
        return ()
    own = _pair(_leads(doc, lookup, part), lines_of(_catalog_id(part)))
    if own is None or any(lead.net for lead in own):
        return ()
    choices = []
    for other, controller in parts.items():
        names = I2C_PINS.get(_catalog_id(controller))
        theirs = _pair(_leads(doc, lookup, controller), names) if names is not None else None
        if names is None or theirs is None:
            continue
        taken = {net.name.strip().upper() for net in doc.nets}
        wirings = []
        for line, mine, its in zip(("SDA", "SCL"), own, theirs, strict=True):
            if its.net is None:
                name = line if line not in taken else f"{line} {other}"
                if name.upper() in taken:
                    break
                wirings.append(SupplyWiring(name=name, net_class="signal", nodes=(its.node, mine.node)))
            elif its.net.net_class == "signal" and _is_line(doc, lookup, its.net, its.node, line, parts):
                wirings.append(SupplyWiring(
                    name=its.net.name, net_class="signal", net_id=its.net.id, nodes=(mine.node,)))
        if len(wirings) == 2:
            choices.append(BusChoice(other, names, PowerPartPayload(
                ref=ref, wirings=tuple(wirings), bus_of=other)))
    return tuple(choices)


#: The level converter that is offered, and its pins in the words of ``SHIFTERS``.
_CONVERTER = "sparkfun-logic-level-converter"


def level_converter(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> PowerPartPayload | None:
    """The bus ``ref`` holds up to 5 V, taken off a 3.3 V controller's pins and joined to them through
    a level converter: the one that is on those wires already, or a new one. All that runs on 5 V
    there goes to its far side. None where nothing is wrong or a supply it wants is not there."""
    high = next((one for one in held_too_high(doc, lookup) if one.ref == ref), None)
    known = catalog_part(_CONVERTER)
    if high is None or known is None:
        return None
    parts = {part.ref: part for part in circuit_parts(doc)}
    supply = supply_net(doc, lookup, parts[ref])
    if supply is None:
        return None
    moved: list[tuple[NetNode, ...]] = []
    for _mine, _its, _name, net in high.lines:
        moved.append(tuple(node for node in net.nodes if (part := parts.get(node.component_ref)) is not None and (
            (on_i2c(_catalog_id(part)) and (supply_volts(doc, lookup, part) or 0.0) > MOST_V + _SAME_V)
            # What holds the wire up from there as well.
            or any(NetNode(node.component_ref, other) in supply.nodes for other in ("1", "2") if other != node.pin
                   and _catalog_id(part) == "" and part.pin_roles == () and part.footprint_id.startswith("r-")))))
    leaving = tuple(node for nodes in moved for node in nodes)
    there = [_far_side(doc, lookup, parts, net) for _mine, _its, _name, net in high.lines]
    if there[0] is not None and there[1] is not None:
        return PowerPartPayload(ref=ref, signals_of=high.controller, leaving=leaving, wirings=tuple(
            SupplyWiring(net.name, "signal", nodes, net.id) for net, nodes in zip(there, moved, strict=True) if net is not None))
    low = sorted((one for one in _sources(doc, lookup, "") if one.volts is not None and abs(one.volts - 3.3) <= _SAME_V),
                 key=lambda one: one.ref != high.controller)
    ground = next((net for net in doc.nets if net.net_class == "ground"
                   and any(node.component_ref == high.controller for node in net.nodes)), None)
    if not low or ground is None:
        return None
    new = free_reference(doc, known.ref_prefix, unwired=True)
    pin = {name: NetNode(new, number) for number, name in reversed(known.pin_names)}
    taken = {net.name.strip().upper() for net in doc.nets}
    wirings = []
    for k, (line, nodes, (_mine, _its, _name, net)) in enumerate(zip(("SDA", "SCL"), moved, high.lines, strict=True), 1):
        name = next(one for one in (f"{line}_5V", f"{ref}_{line}_5V", f"{new}_{line}_5V") if one.upper() not in taken)
        wirings += [SupplyWiring(net.name, net.net_class, (pin[f"LV{k}"],), net.id),
                    SupplyWiring(name, "signal", (*nodes, pin[f"HV{k}"]))]
    source = low[0]
    wirings += [
        SupplyWiring(supply.name, "power", (pin["HV"],), supply.id),
        SupplyWiring(source.name, "power", (pin["LV"],) if source.node is None else (source.node, pin["LV"]),
                     source.net.id if source.net is not None else None),
        SupplyWiring(ground.name, "ground", tuple(
            NetNode(new, number) for number, name in known.pin_names if name == "GND"), ground.id)]
    return PowerPartPayload(ref=ref, signals_of=high.controller, leaving=leaving, wirings=tuple(wirings), parts=(
        AddPartPayload(ref=new, footprint_id=known.footprint_id, value=known.placed_value, pin_names=known.pin_names,
                       symbol=known.symbol, pin_roles=known.pin_roles),))


def _far_side(doc: PerfDocument, lookup: FootprintLookup, parts: Mapping[str, _Part], net: Net) -> Net | None:
    """The net on the 5 V side of a level converter that ``net`` is on the 3.3 V side of."""
    for node in net.nodes:
        part = parts.get(node.component_ref)
        if part is None or _catalog_id(part) not in SHIFTERS:
            continue
        leads = _leads(doc, lookup, part)
        name = next((lead.name for lead in leads if lead.node == node), "")
        over = other_side(_catalog_id(part), name)
        if over is not None and over.startswith(SHIFTERS[_catalog_id(part)][1]):
            return next((lead.net for lead in leads if lead.name.upper() == over), None)
    return None


def _is_line(doc: PerfDocument, lookup: FootprintLookup, net: Net, its: NetNode, line: str,
             parts: Mapping[str, _Part]) -> bool:
    """Whether a net is the bus's own already: nothing on it but that line of other parts, and
    what holds it up."""
    for node in net.nodes:
        part = parts.get(node.component_ref)
        if node == its or part is None:
            continue
        if _catalog_id(part) in SHIFTERS:
            continue
        lead = next((one for one in _leads(doc, lookup, part) if one.node == node), None)
        footprint = lookup(part.footprint_id)
        if lead is None or footprint is None:
            return False
        called = dict(zip(lines_of(_catalog_id(part)), ("SDA", "SCL"), strict=True)).get(lead.name.upper())
        if called != line and KIND_BY_ARCHETYPE[footprint.body.archetype] not in (
            "passive", "connector"):
            return False
    return True


def _pair(leads: list[_Lead], names: tuple[str, str]) -> tuple[_Lead, _Lead] | None:
    first, second = (next((lead for lead in leads if lead.name.upper() == name.upper()), None)
                     for name in names)
    return None if first is None or second is None else (first, second)


def _catalog_id(part: _Part) -> str:
    known = catalog_part_of(part.footprint_id, part.value)
    return known.id if known is not None else ""


def _leads(doc: PerfDocument, lookup: FootprintLookup, part: _Part) -> list[_Lead]:
    footprint = lookup(part.footprint_id)
    if footprint is None:
        return []
    nets = {node: net for net in doc.nets for node in net.nodes}
    roles: Mapping[str, str] = dict(part.pin_roles)
    named = _CONVERTERS.get(_catalog_id(part)) or _PLUS_MINUS.get(_catalog_id(part), {})
    return [
        _Lead(node, name, roles.get(pin.number, "") or named.get(name, ""), nets.get(node))
        for pin in footprint.pins
        for node, name in ((NetNode(part.ref, pin.number), (pin_name_of(part, pin) or "").strip()),)
    ]


def _brings_power(part: _Part, lookup: FootprintLookup, leads: list[_Lead]) -> bool:
    """Whether a part is where power comes in: a battery, a jack, or a connector with nothing
    but a supply on it. A module's own header has its signals on it as well."""
    if part.symbol in ("battery", "jack"):
        return True
    footprint = lookup(part.footprint_id)
    if footprint is None or part.pin_roles or KIND_BY_ARCHETYPE[footprint.body.archetype] != "connector":
        return False
    return any(_gives(lead) for lead in leads) and all(_gives(lead) or lead.ground or not lead.name or
                                                        lead.name in ("+", "-") for lead in leads)


def _gives(lead: _Lead) -> bool:
    """Whether a connector's pin is named as a supply: "+5V", "VCC", "VIN", "+"."""
    volts = volts_in(lead.name)
    return (supply_kind(lead.name) == "positive" or lead.name == "+" or lead.name.upper() == "VIN"
            or (volts is not None and volts > 0))


def _supply_pins(part: _Part, lookup: FootprintLookup, leads: list[_Lead]) -> list[_Lead] | None:
    """The pins to be powered, none of them if one is already, or None where there is no saying."""
    if any(lead.role == "power-neg" and lead.name != _BELOW.get(_catalog_id(part)) for lead in leads):
        return None
    if any(lead.role for lead in leads):
        pins = [lead for lead in leads if lead.role == "power"]
    else:
        pins = [lead for lead in leads if _gives(lead)]
        # What a board makes for itself is on the pins beside its VIN: 3Vo, 2v8, AVDD.
        pins = [lead for lead in pins if lead.name.upper() == "VIN"] or pins
    # A clock's second supply is its coin cell's.
    pins = [lead for lead in pins if lead.name.upper() not in _CELL_PINS] or pins
    names = {lead.name.upper() for lead in pins}
    if not pins or (len(names) > 1 and not names <= _ONE_SUPPLY):
        return None
    if any(lead.net for lead in pins):
        return []
    return pins


def _sources(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> Iterator[_Source]:
    parts = {part.ref: part for part in circuit_parts(doc)}
    leads = {other: _leads(doc, lookup, part) for other, part in parts.items()}
    own = {lead.net.id for lead in leads.get(ref, ()) if lead.net is not None} | _behind_a_charger(doc, lookup)
    given = {lead.net.id: (other, lead) for other in parts for lead in leads[other]
             if lead.net is not None and lead.name == "+" and _brings_power(parts[other], lookup, leads[other])}
    for net in doc.nets:
        if net.net_class != "power" or is_negative_rail(net) or not net.nodes or net.id in own:
            continue
        volts = net.voltage_v if net.voltage_v is not None else volts_in(net.name)
        if volts is None and net.id in given:
            volts = cell_volts(parts[given[net.id][0]].value)
        if volts is None:
            volts = next((made for other in parts for lead in leads[other] if lead.role == "power-out"
                          and lead.net == net and (made := _makes(parts[other])) is not None), None)
        yield _Source(net.name, volts, net.nodes[0].component_ref, net, None)
    taken = {net.name.strip().upper() for net in doc.nets}
    minded = any(_catalog_id(part) == _CHARGER for part in parts.values())
    for other, part in parts.items():
        if other == ref:
            continue
        brings = _brings_power(part, lookup, leads[other])
        seen: set[str] = set()
        if part.symbol == "battery" and minded and _is_cell(part):
            continue  # Its charger looks after it, and the circuit has it through that.
        for lead in leads[other]:
            if lead.net is not None or not (lead.role == "power-out" or (brings and _gives(lead))):
                continue
            volts = volts_in(lead.name)
            if volts is None:
                volts = _makes(part)
            if volts is None and brings:
                volts = cell_volts(part.value) if part.symbol == "battery" else volts_in(part.value)
            name = lead.name if lead.name != "+" else "V+"
            if (regulator := _REGULATORS.get(_catalog_id(part))) is not None:
                name = _rail(regulator[0])
            if name == "V+" and volts == 5.0:
                name = "+5V"  # What everything after it asks for by that name.
            if name.upper() in taken:
                name = f"+{volts:g}V" if volts is not None and f"+{volts:g}V" not in taken else next_net_name(doc)
            if lead.name in seen:
                continue  # A second pin of the same supply, joined to the first inside.
            seen.add(lead.name)
            yield _Source(name, volts, other, None, lead.node)
        # A Pico's 5 V is on a pin its battery could be on instead: it gives where nothing feeds it.
        usb = USB_5V.get(_catalog_id(part))
        ways_in = [lead for lead in leads[other] if lead.name.upper() in ("VIN", "VBUS", "VSYS")]
        if usb is not None and not any(lead.net for lead in ways_in):
            node = next(lead.node for lead in ways_in if lead.name.upper() == usb)
            yield _Source("5V" if "5V" not in taken else next_net_name(doc), 5.0, other, None, node)


def _ground(
    doc: PerfDocument, lookup: FootprintLookup, bare: list[_Lead], giver: _Part | None
) -> SupplyWiring | None:
    """The ground to put ``bare`` on, with the ground of what gives the supply: a supply from a
    module whose own ground is on nothing gives no current. None where there is nothing to do.
    ``giver`` is only the first part on the supply where that is wired already, and may as well be a
    buzzer that takes it: its "-" is on whatever switches it, and that is no ground."""
    open_: list[NetNode] = [lead.node for lead in bare]
    net: Net | None = None
    if giver is not None:
        its = _leads(doc, lookup, giver)
        brings = _brings_power(giver, lookup, its)
        theirs = [lead for lead in its if (brings and (lead.ground or lead.name == "-"))
                  or (lead.ground and (lead.net is None or is_ground_net(lead.net)))]
        net = next((lead.net for lead in theirs if lead.net is not None), None)
        if net is None:
            open_ = [lead.node for lead in theirs[:1]] + open_
    shut = _behind_a_charger(doc, lookup)
    net = net or next((n for n in doc.nets if n.net_class == "ground" and n.nodes and n.id not in shut), None)
    if not open_ or (net is None and len(open_) < 2):
        return None
    if net is None:
        net = next((n for n in doc.nets if n.name.strip().upper() == "GND"), None)
    return SupplyWiring(
        name=net.name if net is not None else "GND", net_class="ground",
        net_id=net.id if net is not None else None, nodes=tuple(dict.fromkeys(open_)))


def _first_ref(wiring: SupplyWiring, ref: str) -> str:
    return next((node.component_ref for node in wiring.nodes if node.component_ref != ref), ref)
