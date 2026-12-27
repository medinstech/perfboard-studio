"""Which free pins of a controller a sensor's, a knob's or a display's signal pins can go to.

``powerup`` gives a part its supply, its ground and its I2C, which have one right answer each. A
DHT22's DATA has twenty, and somebody who has never picked one stops there: any free pin will do,
and nothing says so. This picks one, the way most sketches do: from D2 up, and an analog pin for
what is read as a voltage. The pins somebody will want for something else go last or not at all --
the serial port's two, the I2C's two, and D13, which has the board's own LED on it.

A 3.3 V controller is offered to what gives its pins no more than that (``siglevel``): a part run on
3.3 V, one that only listens, or an HC-SR04, whose ECHO comes down over two resistors on the way.

A colour display, a card socket or a radio has its clock and its data on pins that are the board's to
say, and ``spiwiring`` joins those with the rest.

An LED or a button has no signal pin to name, and ``leadwiring`` says how one is wired whole.

Pure, like the rest of the engine. ``part.power`` carries out what it finds.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from .catalog import catalog_part_of, free_reference
from .commands import AddPartPayload, PowerPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .i2caddress import lines_of, on_i2c
from .leadwiring import GIVERS, lead_wirings
from .model import (
    ComponentInstance,
    NetNode,
    PerfDocument,
    SchematicPart,
    pin_name_of,
)
from .siglevel import MOST_V, RISES, TAKES_3V3, controller_volts, divided, fits, supply_net
from .spiwiring import spi_pins, spi_wirings
from .system import circuit_parts

#: A part's signal pins by its catalogue id: the ones that are on or off, and the ones read as a
#: voltage. Only parts whose other pins are a supply and a ground: a knob's two ends or a light
#: sensor's second lead are a circuit of their own, which one click would leave half made.
_SIGNALS: Mapping[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "dht11": (("DATA",), ()),
    "dht22": (("DATA",), ()),
    "ds18b20": (("DQ",), ()),
    "hc-sr04": (("TRIG", "ECHO"), ()),
    "servo-header": (("PWM",), ()),
    "relay-module-1ch": (("IN",), ()),
    "hc-sr501": (("OUT",), ()),
    "ttp223-touch": (("SIG",), ()),
    "sensor-board-3pin": (("S",), ()),
    "sensor-board-4pin": (("D0",), ("A0",)),
    "a3144": (("OUT",), ()),
    "tsop38238": (("OUT",), ()),
    "tm1637-display": (("CLK", "DIO"), ()),
    "max7219-matrix": (("DIN", "CS", "CLK"), ()),
    "keypad-4x4": (("R1", "R2", "R3", "R4", "C1", "C2", "C3", "C4"), ()),
    "ky-040-encoder": (("CLK", "DT", "SW"), ()),
    "ky-023-joystick": (("SW",), ("VRx", "VRy")),
    "sparkfun-thumb-joystick": (("SEL",), ("HORZ", "VERT")),
    "lm35": ((), ("VOUT",)),
    "tmp36": ((), ("VOUT",)),
    "ss49e": ((), ("VOUT",)),
    "sparkfun-temt6000": ((), ("SIG",)),
    "sparkfun-soil-moisture": ((), ("SIG",)),
    "dfplayer-mini": (("TX", "RX"), ()),
    "sparkfun-acs712": ((), ("VOUT",)),
    "adafruit-max4466": ((), ("OUT",)),
    "adafruit-max9814": ((), ("OUT",)),
}


#: The same for parts the board's own test has nothing to ask: what a serial module hears is up to
#: who is at the other end of it, and a motor driver answers nobody. An L298N's ENA and ENB are on
#: the jumpers it comes with, and most programs only listen to a GPS.
_UNASKED: Mapping[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "hc-05": (("TXD", "RXD"), ()),
    "hc-06": (("TXD", "RXD"), ()),
    "hc-12": (("TXD", "RXD"), ()),
    "gy-neo6mv2": (("TX",), ()),
    "uln2003-board": (("IN1", "IN2", "IN3", "IN4"), ()),
    "l298n-board": (("IN1", "IN2", "IN3", "IN4"), ()),
    "adafruit-drv8871": (("IN1", "IN2"), ()),
    "sparkfun-hx711": (("DAT", "SCK"), ()),
    "sparkfun-ad8232": (("LO+", "LO-"), ("OUTPUT",)),
    "pololu-a4988": (("STEP", "DIR"), ()),
    "pololu-drv8825": (("STEP", "DIR"), ()),
    "sparkfun-tb6612fng": (("PWMA", "AIN1", "AIN2", "PWMB", "BIN1", "BIN2", "STBY"), ()),
    "pololu-drv8833": (("AIN1", "AIN2", "BIN1", "BIN2"), ()),
    "l293d": (("EN12", "1A", "2A", "EN34", "3A", "4A"), ()),
    "max485-module": (("RO", "DI", "DE"), ()),
    "adafruit-max98357": (("BCLK", "LRC", "DIN"), ()),
}
#: A pin that shares another's wire: a MAX485 listens with RE low and speaks with DE high, and its
#: maker joins the two.
_TOGETHER: Mapping[str, tuple[str, str]] = {"max485-module": ("DE", "RE")}
#: Inputs a motor's speed is set at, and the pins that do that where not every pin does: these six
#: of an ATmega328P, and of a Pro Micro's 32U4 the ones on its header.
_SETS_SPEED: Mapping[str, tuple[str, ...]] = {
    "sparkfun-tb6612fng": ("PWMA", "PWMB"), "l293d": ("EN12", "EN34"), "pololu-drv8833": ("AIN1", "AIN2", "BIN1", "BIN2"),
    "adafruit-drv8871": ("IN1", "IN2"),
}
_PWM: Mapping[str, tuple[str, ...]] = {
    **dict.fromkeys(("arduino-nano", "sparkfun-pro-mini"), ("D3", "D5", "D6", "D9", "D10", "D11")),
    "sparkfun-pro-micro": ("D5", "D6", "D9", "D10"),
    "atmega328p": ("PD3", "PD5", "PD6", "PB1", "PB2", "MOSI"),
}
#: Controllers whose I2S goes to any pins, for an amplifier that takes that. An RP2040's needs the
#: word select on the pin after the bit clock's.
_I2S: Mapping[str, bool] = {
    "esp32-devkitc": False, "esp32-devkit-v1": False, "esp32-s3-devkitc-1": False, "esp32-c3-devkitm-1": False,
    "seeed-xiao-esp32c3": False, "raspberry-pi-pico": True,
}
#: Where ``SoftwareSerial`` hears, on a chip where that is not everywhere (its own notes say so).
_HEARS_SERIAL: Mapping[str, tuple[str, ...]] = {
    "sparkfun-pro-micro": ("D8", "D9", "D10", "D16/MOSI", "D14/MISO", "D15/SCK"),
}


#: Pins that only ever pull their wire down, and what their datasheets hold it up with. An Arduino's
#: own pull-up is about ten times weaker, and not every library asks for it.
_HELD_UP: Mapping[str, tuple[str, str]] = {
    "dht11": ("DATA", "4.7k"), "dht22": ("DATA", "4.7k"), "ds18b20": ("DQ", "4.7k"),
}


@dataclass(frozen=True, slots=True)
class SignalChoice:
    """A controller a part's signal pins can go to, and which of its pins each goes to."""

    controller: str
    #: The part's pin and the controller's, by the names printed on them.
    pairs: tuple[tuple[str, str], ...]
    payload: PowerPartPayload
    #: The part is a plain one with no wire yet, and this is all of its wiring.
    whole: bool = False


def signal_choices(
    doc: PerfDocument, lookup: FootprintLookup, ref: str,
) -> tuple[SignalChoice, ...]:
    """The controllers with pins free for every signal pin of ``ref`` that has no wire yet, or for
    the whole of a plain part."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    part = parts.get(ref)
    id_ = _catalog_id(part) if part is not None else ""
    signals = _SIGNALS.get(id_) or _UNASKED.get(id_)
    if spi_pins(id_):
        return tuple(
            SignalChoice(one.controller, one.pairs, PowerPartPayload(
                ref=ref, wirings=one.wirings, signals_of=one.controller, parts=one.parts))
            for one in spi_wirings(doc, lookup, ref))
    if part is None or signals is None:
        return tuple(
            SignalChoice(one.controller, one.pairs, PowerPartPayload(
                ref=ref, wirings=one.wirings, signals_of=one.controller, parts=one.parts), whole=True)
            for one in lead_wirings(doc, lookup, ref))
    wired = {node for net in doc.nets for node in net.nodes}
    mine = _open_pins(part, lookup, wired)
    digital, analog = ([name for name in names if name.upper() in mine] for names in signals)
    if not digital and not analog:
        return ()
    taken = {net.name.strip().upper() for net in doc.nets}
    choices = []
    for other, controller in parts.items():
        order = GIVERS.get(_catalog_id(controller))
        if order is None or other == ref:
            continue
        how = fits(doc, lookup, part, controller)
        if how == "no":
            continue
        volts = controller_volts(doc, lookup, controller)
        lowered = {name for name in digital if name in TAKES_3V3.get(id_, ()) and (volts is None or volts > MOST_V)}
        if lowered and volts is None:
            continue  # Nobody has said whether its pins are 5 V or 3.3 V.
        theirs = _open_pins(controller, lookup, wired)
        # The voltages first: there are fewer pins that read one, and the rest take what is left.
        given: dict[str, str] = {}
        heard = [name for name in digital if name in ("TX", "TXD", "RO")]
        ears = _HEARS_SERIAL.get(_catalog_id(controller), order.digital)
        fast = [name for name in digital if name in _SETS_SPEED.get(id_, ())]
        steady = _PWM.get(_catalog_id(controller), ())
        for names, pins in ((analog, order.analog), (heard, ears), (fast, (*steady, *order.digital)),
                            ([name for name in digital if name not in heard and name not in fast], order.digital)):
            free = [pin for pin in pins if pin in theirs and pin not in given.values()]
            given.update(zip(names, free, strict=False))
        if len(given) < len(digital) + len(analog):
            continue
        if id_ == "adafruit-max98357":
            follows = _I2S.get(_catalog_id(controller))
            if follows is None or (follows and not _next_to(given["BCLK"], given["LRC"])):
                continue
        wirings: list[SupplyWiring] = []
        added: tuple[AddPartPayload, ...] = ()
        held, ohms = _HELD_UP.get(id_, ("", ""))
        supply = supply_net(doc, lookup, part) if held else None
        for name, pin in given.items():
            net = _net_name(ref, name, taken)
            if name in lowered:
                halves = divided(doc, lookup, theirs[pin], _net_name(ref, f"{name}_5V", taken), other,
                                 SupplyWiring(net, "signal", (mine[name.upper()],)))
                if halves is None:
                    break
                added = halves[0]
                wirings += halves[1]
            elif how == "divided" and name.upper() in RISES[id_]:
                halves = divided(doc, lookup, mine[name.upper()], _net_name(ref, f"{name}_5V", taken), other,
                                 SupplyWiring(net, "signal", (theirs[pin],)))
                if halves is None:
                    break
                added = halves[0]
                wirings += halves[1]
            elif supply is not None and name == held:
                resistor = AddPartPayload(
                    ref=free_reference(doc, "R", unwired=True), footprint_id="r-axial-4", value=ohms)
                added = (resistor,)
                wirings += [
                    SupplyWiring(net, "signal", (theirs[pin], mine[name.upper()], NetNode(resistor.ref, "2"))),
                    SupplyWiring(supply.name, "power", (NetNode(resistor.ref, "1"),), supply.id)]
            else:
                wirings.append(SupplyWiring(net, "signal", (theirs[pin], mine[name.upper()])))
        else:
            lead, rider = _TOGETHER.get(id_, ("", ""))
            if lead in given and rider in mine:
                wirings = [replace(one, nodes=(*one.nodes, mine[rider])) if mine[lead] in one.nodes else one
                           for one in wirings]
                given[rider] = given[lead]
            choices.append(SignalChoice(other, tuple(given.items()), PowerPartPayload(
                ref=ref, wirings=tuple(wirings), signals_of=other, parts=added)))
    return tuple(choices)


@dataclass(frozen=True, slots=True)
class Unjoined:
    """A part with a supply that no controller can use: every signal pin of it goes nowhere."""

    ref: str
    controller: str
    pins: tuple[tuple[str, NetNode], ...]


def unjoined(doc: PerfDocument, lookup: FootprintLookup) -> tuple[Unjoined, ...]:
    """The powered parts nothing asks and nothing hears. One with a single wire is left alone: a
    stick whose switch nobody wants is wired as its builder means it."""
    parts = circuit_parts(doc)
    known = {**_UNASKED, **_SIGNALS}
    chip = next((part.ref for part in parts if _catalog_id(part) in GIVERS), None)
    if chip is None:
        return ()
    wired = {node for net in doc.nets if len(net.nodes) > 1 for node in net.nodes}
    found = []
    for part in parts:
        id_ = _catalog_id(part)
        digital, analog = known.get(id_, (lines_of(id_) if on_i2c(id_) else spi_pins(id_), ()))
        names = (*digital, *analog)
        mine = _open_pins(part, lookup, wired)
        if not names or any(name.upper() not in mine for name in names):
            continue
        supply = supply_net(doc, lookup, part)
        if (spi_pins(id_) or id_ in _UNASKED) and not signal_choices(doc, lookup, part.ref):
            continue  # Made for less than this controller gives, or no pin is left for it.
        if supply is not None and len(supply.nodes) > 1:
            found.append(Unjoined(part.ref, chip, tuple((name, mine[name.upper()]) for name in names)))
    return tuple(found)


def _next_to(pin: str, after: str) -> bool:
    return pin[:2] == after[:2] and pin[2:].isdigit() and after[2:].isdigit() and int(after[2:]) == int(pin[2:]) + 1


def _net_name(ref: str, pin: str, taken: set[str]) -> str:
    """``U2_DATA``, and ``U2_DATA_2`` where somebody has a net of that name."""
    name, again = f"{ref}_{pin}", 1
    while name.upper() in taken:
        again += 1
        name = f"{ref}_{pin}_{again}"
    return name


def _open_pins(
    part: ComponentInstance | SchematicPart, lookup: FootprintLookup, wired: set[NetNode],
) -> dict[str, NetNode]:
    """A part's pins that no net has, by name."""
    footprint = lookup(part.footprint_id)
    if footprint is None:
        return {}
    return {
        name: node
        for pin in footprint.pins
        for name, node in (
            ((pin_name_of(part, pin) or "").strip().upper(), NetNode(part.ref, pin.number)),
        )
        if name and node not in wired
    }


def _catalog_id(part: ComponentInstance | SchematicPart) -> str:
    known = catalog_part_of(part.footprint_id, part.value)
    return known.id if known is not None else ""
