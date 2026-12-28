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

An LED or a button has no signal pin to name, and ``leadwiring`` says how one is wired whole. One that
is on ground already, its resistor in place, waits for a pin as a transistor does for what switches it.

Pure, like the rest of the engine. ``part.power`` carries out what it finds.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from .catalog import free_reference
from .commands import AddPartPayload, PowerPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .i2caddress import lines_of, on_i2c
from .leadwiring import GIVERS, PWM, RECIPES, kind_of, lead_wirings
from .model import (
    ComponentInstance,
    Net,
    NetNode,
    PerfDocument,
    SchematicPart,
    pin_name_of,
)
from .siglevel import MOST_V, RISES, TAKES_3V3, controller_volts, divided, fits, supply_net
from .simparts import volts_in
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
    "irf520-module": (("SIG",), ()),
    "relay-module-2ch": (("IN1", "IN2"), ()),
    "relay-module-4ch": (("IN1", "IN2", "IN3", "IN4"), ()),
    "hc-sr501": (("OUT",), ()),
    "ttp223-touch": (("SIG",), ()),
    "sensor-board-3pin": (("S",), ()),
    "sensor-board-4pin": (("D0",), ("A0",)),
    "a3144": (("OUT",), ()),
    "tsop38238": (("OUT",), ()),
    "tm1637-display": (("CLK", "DIO"), ()),
    "max7219-matrix": (("DIN", "CS", "CLK"), ()),
    "max7219-matrix-4": (("DIN", "CS", "CLK"), ()),
    "max7219": (("DIN", "LOAD", "CLK"), ()),
    "keypad-4x4": (("R1", "R2", "R3", "R4", "C1", "C2", "C3", "C4"), ()),
    "ky-040-encoder": (("CLK", "DT", "SW"), ()),
    "ky-023-joystick": (("SW",), ("VRx", "VRy")),
    "sparkfun-thumb-joystick": (("SEL",), ("HORZ", "VERT")),
    "lm35": ((), ("VOUT",)),
    "tmp36": ((), ("VOUT",)),
    "ss49e": ((), ("VOUT",)),
    "sparkfun-temt6000": ((), ("SIG",)),
    "sparkfun-soil-moisture": ((), ("SIG",)),
    "sparkfun-soil-moisture-cable": ((), ("SIG",)),
    "uln2003-board": (("IN1", "IN2", "IN3", "IN4"), ()),
    "l298n-board": (("IN1", "IN2", "IN3", "IN4"), ()),
    "adafruit-drv8871": (("IN1", "IN2"), ()),
    "pololu-a4988": (("STEP", "DIR"), ()),
    "pololu-drv8825": (("STEP", "DIR"), ()),
    "adafruit-tmc2209": (("STEP", "DIR"), ()),
    "sparkfun-tb6612fng": (("PWMA", "AIN1", "AIN2", "PWMB", "BIN1", "BIN2", "STBY"), ()),
    "pololu-drv8833": (("AIN1", "AIN2", "BIN1", "BIN2"), ()),
    "l293d": (("EN12", "1A", "2A", "EN34", "3A", "4A"), ()),
    "dfplayer-mini": (("TX", "RX"), ()),
    "hc-05": (("TXD", "RXD"), ()),
    "hc-06": (("TXD", "RXD"), ()),
    "hc-12": (("TXD", "RXD"), ()),
    "gy-neo6mv2": (("TX",), ()),
    "74hc595": (("SER", "SRCLK", "RCLK"), ()),
    "sparkfun-hx711": (("DAT", "SCK"), ()),
    "sparkfun-acs712": ((), ("VOUT",)),
    "adafruit-max4466": ((), ("OUT",)),
    "adafruit-max9814": ((), ("OUT",)),
    "ws2812b-strip": (("DIN",), ()),
}


#: The same for parts the board's own test has nothing to ask.
_UNASKED: Mapping[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "sparkfun-ad8232": (("LO+", "LO-"), ("OUTPUT",)),
    "max485-module": (("RO", "DI", "DE"), ()),
    "adafruit-max98357": (("BCLK", "LRC", "DIN"), ()),
    "74hc165": (("SH/LD", "CLK", "QH"), ()),
}
#: Digital pins of these that a program only hears, and of what has contacts of its own.
_HEARD: Mapping[str, tuple[str, ...]] = {
    "hc-sr04": ("ECHO",), "hc-sr501": ("OUT",), "ttp223-touch": ("SIG",), "sensor-board-3pin": ("S",),
    "sensor-board-4pin": ("D0",), "a3144": ("OUT",), "tsop38238": ("OUT",), "dfplayer-mini": ("TX",),
    **dict.fromkeys(("hc-05", "hc-06", "hc-12"), ("TXD",)), "gy-neo6mv2": ("TX",), "sparkfun-hx711": ("DAT",),
    "sparkfun-ad8232": ("LO+", "LO-"), "max485-module": ("RO",), "74hc165": ("QH",),
    "keypad-4x4": ("R1", "R2", "R3", "R4", "C1", "C2", "C3", "C4"), "ky-040-encoder": ("CLK", "DT", "SW"),
    "ky-023-joystick": ("SW",), "sparkfun-thumb-joystick": ("SEL",),
}
#: The pins of each part a program drives, in capitals.
TOLD: Mapping[str, tuple[str, ...]] = {
    id_: tuple(name.upper() for name in digital if name not in _HEARD.get(id_, ()))
    for id_, (digital, _analog) in (*_SIGNALS.items(), *_UNASKED.items())}
#: The ones that give a voltage to be read. A line sensor's is a high or a low as often as not.
READ_AS_VOLTS: Mapping[str, tuple[str, ...]] = {
    **{id_: tuple(name.upper() for name in analog) for id_, (_digital, analog) in (*_SIGNALS.items(), *_UNASKED.items()) if analog},
    **{id_: tuple(name.upper() for one in recipes for name in one.analog)
       for id_, recipes in RECIPES.items() if id_ != "tcrt5000" and any(one.analog for one in recipes)}}
#: What goes in a line on the way to an input: Adafruit's 300 to 500 ohm before the first NeoPixel.
_ON_THE_WAY: Mapping[str, tuple[str, str]] = {"ws2812b-strip": ("DIN", "330")}
#: Plain by its wiring, every wire at once, and of no use with nothing to tell it what to show.
_TOLD_WHOLE = frozenset({
    "lcd-1602", "sa56-11", "sc56-11", "tcrt5000", "ec11-encoder", "buzzer-passive-12mm", "ky-009-rgb-led", "ky-016-rgb-led",
    "ky-011-two-colour-led", "led-bargraph-10",
})
#: The same, but a circuit has them without a controller too, so only beside something that waits for one.
_KNOBS = frozenset({"rv09-pot", "pot-panel"})
#: A pin that shares another's wire: a MAX485 listens with RE low and speaks with DE high, and its
#: maker joins the two.
_TOGETHER: Mapping[str, tuple[str, str]] = {"max485-module": ("DE", "RE")}
#: Inputs a motor's speed is set at.
_SETS_SPEED: Mapping[str, tuple[str, ...]] = {
    "irf520-module": ("SIG",),
    "sparkfun-tb6612fng": ("PWMA", "PWMB"), "l293d": ("EN12", "EN34"), "pololu-drv8833": ("AIN1", "AIN2", "BIN1", "BIN2"),
    "adafruit-drv8871": ("IN1", "IN2"),
}
#: The outputs of a motor driver, a motor to a pair.
_DRIVES: Mapping[str, tuple[tuple[str, str], ...]] = {
    "l293d": (("1Y", "2Y"), ("3Y", "4Y")),
    "sparkfun-tb6612fng": (("A01", "A02"), ("B01", "B02")),
    "pololu-drv8833": (("AOUT1", "AOUT2"), ("BOUT1", "BOUT2")),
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
HELD_UP: Mapping[str, tuple[str, str]] = {
    "dht11": ("DATA", "4.7k"), "dht22": ("DATA", "4.7k"), "ds18b20": ("DQ", "4.7k"),
}


#: Sensors that are a resistor, read as the voltage between them and another, and what closes and
#: opens, on two wires.
DIVIDES = ("gl5528", "ntc-mf52")
_PRESSED = ("tact-6x6", "tact-12x12", "push-button-panel", "reed-switch-glass", "sw-520d", "door-contact", "float-switch")
#: What ``leadwiring`` calls the parts that are read and not switched.
_READ = frozenset({"BUTTON", "SWITCH", "SENSOR"})


def _driven(
    doc: PerfDocument, lookup: FootprintLookup, motor: ComponentInstance | SchematicPart,
    parts: Mapping[str, ComponentInstance | SchematicPart],
) -> tuple[SignalChoice, ...]:
    """A motor with neither wire joined, on the first two outputs of each driver that are free.
    Never on a controller: it stalls at more than one can give."""
    wired = {node for net in doc.nets for node in net.nodes}
    mine = _open_pins(motor, lookup, wired)
    if not {"A", "B"} <= mine.keys():
        return ()
    taken = {net.name.strip().upper() for net in doc.nets}
    found = []
    for ref, driver in parts.items():
        theirs = _open_pins(driver, lookup, wired)
        pair = next((pair for pair in _DRIVES.get(kind_of(driver), ()) if all(pin in theirs for pin in pair)), None)
        if pair is None:
            continue
        wirings = []
        for lead, pin in zip(("A", "B"), pair, strict=True):
            name, again = f"{motor.ref}_{lead}", 1
            while name.upper() in taken:
                again += 1
                name = f"{motor.ref}_{lead}_{again}"
            wirings.append(SupplyWiring(name, "signal", (theirs[pin], mine[lead])))
        found.append(SignalChoice(ref, (("A", pair[0]), ("B", pair[1])), PowerPartPayload(
            ref=motor.ref, wirings=tuple(wirings), signals_of=ref), whole=True))
    return tuple(found)


def talked_to(id_: str) -> bool:
    """A part a program tells something or asks something, by its catalogue id: a sensor's board, a
    display, a player. It runs on a supply and gives none."""
    return id_ in _SIGNALS or id_ in _UNASKED or bool(spi_pins(id_)) or on_i2c(id_)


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
    id_ = kind_of(part) if part is not None else ""
    signals = _SIGNALS.get(id_) or _UNASKED.get(id_)
    if spi_pins(id_):
        return tuple(
            SignalChoice(one.controller, one.pairs, PowerPartPayload(
                ref=ref, wirings=one.wirings, signals_of=one.controller, parts=one.parts))
            for one in spi_wirings(doc, lookup, ref))
    if part is not None and (inlet := _inlet(doc, lookup, part)) is not None:
        return _switched(doc, lookup, part, inlet)
    if part is not None and (outlet := _outlet(doc, lookup, part)) is not None:
        return _read(doc, lookup, ref, outlet)
    # On a driver where there is one with room, and a small one on a transistor else.
    if part is not None and id_ in ("dc-motor-130", "vibration-motor", "water-pump-3v") and (
            (driven := _driven(doc, lookup, part, parts)) or id_ not in RECIPES):
        return driven
    if part is None or signals is None:
        return tuple(
            SignalChoice(one.controller, one.pairs, PowerPartPayload(
                ref=ref, wirings=one.wirings, signals_of=one.controller, parts=one.parts), whole=True)
            for one in lead_wirings(doc, lookup, ref))
    wired = {node for net in doc.nets for node in net.nodes}
    pulled = _pulled_up(doc, lookup, part)
    mine = _open_pins(part, lookup, wired - set(pulled))
    digital, analog = ([name for name in names if name.upper() in mine] for names in signals)
    if not digital and not analog:
        return ()
    taken = {net.name.strip().upper() for net in doc.nets}
    choices = []
    for other, controller in parts.items():
        order = GIVERS.get(kind_of(controller))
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
        ears = _HEARS_SERIAL.get(kind_of(controller), order.digital)
        fast = [name for name in digital if name in _SETS_SPEED.get(id_, ())]
        steady = PWM.get(kind_of(controller), ())
        for names, pins in ((analog, order.analog), (heard, ears), (fast, (*steady, *order.digital)),
                            ([name for name in digital if name not in heard and name not in fast], order.digital)):
            # Once each: a pin that sets a speed is among the plain ones too.
            free = [pin for pin in dict.fromkeys(pins) if pin in theirs and pin not in given.values()]
            given.update(zip(names, free, strict=False))
        if len(given) < len(digital) + len(analog):
            continue
        if id_ == "adafruit-max98357":
            follows = _I2S.get(kind_of(controller))
            if follows is None or (follows and not _next_to(given["BCLK"], given["LRC"])):
                continue
        wirings: list[SupplyWiring] = []
        added: tuple[AddPartPayload, ...] = ()
        held, ohms = HELD_UP.get(id_, ("", ""))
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
            elif (there := pulled.get(mine[name.upper()])) is not None:
                wirings.append(SupplyWiring(there.name, "signal", (theirs[pin],), there.id))
            elif supply is not None and name == held:
                resistor = AddPartPayload(
                    ref=free_reference(doc, "R", unwired=True), footprint_id="r-axial-4", value=ohms)
                added = (resistor,)
                wirings += [
                    SupplyWiring(net, "signal", (theirs[pin], mine[name.upper()], NetNode(resistor.ref, "2"))),
                    SupplyWiring(supply.name, "power", (NetNode(resistor.ref, "1"),), supply.id)]
            elif _ON_THE_WAY.get(id_, ("", ""))[0] == name:
                resistor = AddPartPayload(
                    ref=free_reference(doc, "R", unwired=True), footprint_id="r-axial-4", value=_ON_THE_WAY[id_][1])
                added = (resistor,)
                wirings += [
                    SupplyWiring(net, "signal", (theirs[pin], NetNode(resistor.ref, "1"))),
                    SupplyWiring(_net_name(ref, f"{name}_R", taken), "signal", (NetNode(resistor.ref, "2"), mine[name.upper()]))]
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
    chip = next((part.ref for part in circuit_parts(doc) if kind_of(part) in GIVERS), None)
    return () if chip is None else _idle(doc, lookup, chip)


def crowded_out(doc: PerfDocument, lookup: FootprintLookup) -> tuple[str, tuple[str, ...]]:
    """The controller, and the parts that would be joined to it if what is on its pins were not:
    none of these is left for them, or none of the few that read a voltage."""
    parts = circuit_parts(doc)
    chips = [part.ref for part in parts if kind_of(part) in GIVERS]
    if not chips:
        return "", ()
    on = {node.component_ref for net in doc.nets if len(net.nodes) > 1 for node in net.nodes}
    bare = [part.ref for part in parts if part.ref not in on and kind_of(part) in _KNOBS | _TOLD_WHOLE]
    kept_out = [ref for ref in (*(one.ref for one in _idle(doc, lookup, chips[0], every=True)), *bare)
                if not signal_choices(doc, lookup, ref)]
    if not kept_out:
        return chips[0], ()
    empty = replace(doc, nets=tuple(
        net if net.net_class in ("power", "ground") else replace(
            net, nodes=tuple(node for node in net.nodes if node.component_ref not in chips)) for net in doc.nets))
    return chips[0], tuple(ref for ref in dict.fromkeys(kept_out) if signal_choices(empty, lookup, ref))


def waiting(doc: PerfDocument, lookup: FootprintLookup) -> tuple[str, ...]:
    """The same parts in a design with no controller at all, with a supply yet or not, by
    reference: nothing is wrong with it, since theirs may be off the board, and one can be offered."""
    if any(kind_of(part) in GIVERS for part in circuit_parts(doc)):
        return ()
    return tuple(one.ref for one in _idle(doc, lookup, ""))


def untold(doc: PerfDocument, lookup: FootprintLookup) -> dict[NetNode, tuple[str, bool]]:
    """Where each transistor or LED nothing switches yet is to be told from, and each button nothing
    reads: which one that is, and whether it is one to be read."""
    return {inlet.end: (part.ref, inlet.reads) for part in circuit_parts(doc)
            if (inlet := _inlet(doc, lookup, part)) is not None}


def asked_lines(id_: str) -> frozenset[str]:
    """What a part of the library is asked or told at, by the names of its pins in capitals."""
    digital, analog = {**_UNASKED, **_SIGNALS}.get(id_, (lines_of(id_) if on_i2c(id_) else spi_pins(id_), ()))
    return frozenset(name.upper() for name in (*digital, *analog))


def _idle(doc: PerfDocument, lookup: FootprintLookup, chip: str, *, every: bool = False) -> tuple[Unjoined, ...]:
    """Those that wait for ``chip``; and with ``every`` the ones there is nothing to offer, too."""
    parts = circuit_parts(doc)
    known = {**_UNASKED, **_SIGNALS}
    wired = {node for net in doc.nets if len(net.nodes) > 1 for node in net.nodes}
    found = []
    for part in parts:
        id_ = kind_of(part)
        if (inlet := _inlet(doc, lookup, part)) is not None:
            found.append(Unjoined(part.ref, chip, ((inlet.name, inlet.end),)))
            continue
        if (outlet := _outlet(doc, lookup, part)) is not None:
            if not chip or every or signal_choices(doc, lookup, part.ref):
                found.append(Unjoined(part.ref, chip, ((outlet.net.name, outlet.node),)))
            continue
        if not chip and id_ in _TOLD_WHOLE and not any(node.component_ref == part.ref for node in wired):
            found.append(Unjoined(part.ref, chip, ()))
            continue
        digital, analog = known.get(id_, (lines_of(id_) if on_i2c(id_) else spi_pins(id_), ()))
        names = (*digital, *analog)
        mine = _open_pins(part, lookup, wired - set(_pulled_up(doc, lookup, part)))
        if not names or any(name.upper() not in mine for name in names):
            continue
        supply = supply_net(doc, lookup, part)
        if chip and not every and (spi_pins(id_) or id_ in _UNASKED) and not signal_choices(doc, lookup, part.ref):
            continue  # Made for less than this controller gives, or no pin is left for it.
        if not chip or (supply is not None and len(supply.nodes) > 1):
            found.append(Unjoined(part.ref, chip, tuple((name, mine[name.upper()]) for name in names)))
    if found and not chip:
        # What its ends go on is the controller's to say: the voltage its pins read up to.
        on = {node.component_ref for node in wired}
        found += [Unjoined(part.ref, chip, ()) for part in parts if kind_of(part) in _KNOBS and part.ref not in on]
    return tuple(found)


@dataclass(frozen=True, slots=True)
class _Inlet:
    """Where a part that has all its other wires is told from: the free end of the resistor on a
    transistor's base or gate, an LED's or a button's own lead or its resistor's end, and the net
    somebody gave that end already."""

    name: str
    end: NetNode
    net: Net | None
    #: A button, which tells and is not told.
    reads: bool = False
    #: What a new net there is called after the part, where not by ``name``.
    word: str = ""


def _inlet(doc: PerfDocument, lookup: FootprintLookup, part: ComponentInstance | SchematicPart) -> _Inlet | None:
    """A transistor, an LED, a buzzer or a button with everything on it but a pin, or None."""
    return _half_wired(doc, lookup, part) if kind_of(part) in RECIPES else _base_or_gate(doc, lookup, part)


def _half_wired(doc: PerfDocument, lookup: FootprintLookup, part: ComponentInstance | SchematicPart) -> _Inlet | None:
    """One of the two-wire parts a controller switches or reads, on ground at one end."""
    recipe = next((one for one in RECIPES[kind_of(part)] if len(one.digital) == len(one.ground) == 1
                   and not one.supply and not one.driven), None)
    footprint = lookup(part.footprint_id)
    if recipe is None or footprint is None:
        return None
    nets = {node: net for net in doc.nets for node in net.nodes}
    leads: dict[str, list[NetNode]] = {}
    for pin in footprint.pins:
        leads.setdefault((pin_name_of(part, pin) or pin.number).strip().upper(), []).append(NetNode(part.ref, pin.number))
    reads = recipe.word in _READ
    ways = [(recipe.digital[0], recipe.ground[0])]
    if reads:
        ways.append((recipe.ground[0], recipe.digital[0]))
    for name, low in ways:
        down = [nets[node] for node in leads.get(low, ()) if node in nets]
        mine = [node for node in leads.get(name, ()) if node in nets] or leads.get(name, [])[:1]
        if not down or not mine or len({nets[node].id for node in mine if node in nets}) > 1:
            continue
        direct = any(net.net_class == "ground" for net in down)
        over = any((end := _over_resistor(doc, lookup, node)) is not None and end in nets
                   and nets[end].net_class == "ground" for net in down for node in net.nodes)
        end, net = mine[0], nets.get(mine[0])
        others = [node for node in net.nodes if node.component_ref != part.ref] if net is not None else []
        if len(others) == 1 and net is not None and net.net_class == "signal":
            far = _over_resistor(doc, lookup, others[0])
            if far is None:
                continue
            end, net, over = far, nets.get(far), direct
            others = [node for node in net.nodes if node != far] if net is not None else []
        if others or (net is not None and net.net_class != "signal"):
            continue
        if over or (direct and not recipe.in_line):
            return _Inlet(name, end, net, reads, recipe.word)
    return None


def _base_or_gate(
    doc: PerfDocument, lookup: FootprintLookup, part: ComponentInstance | SchematicPart,
) -> _Inlet | None:
    """A transistor with everything on it but what switches it, or None."""
    footprint = lookup(part.footprint_id)
    if footprint is None or len(footprint.pins) != 3:
        return None
    nets = {node: net for net in doc.nets for node in net.nodes}
    names = {(pin_name_of(part, pin) or "").strip().upper(): NetNode(part.ref, pin.number) for pin in footprint.pins}
    if set(names) not in ({"B", "C", "E"}, {"G", "D", "S"}) or any(node not in nets for node in names.values()):
        return None
    name = "B" if "B" in names else "G"
    ends = []
    for node in nets[names[name]].nodes:
        if (other := _over_resistor(doc, lookup, node)) is not None:
            net = nets.get(other)
            if net is None or (net.net_class == "signal" and net.nodes == (other,)):
                ends.append(_Inlet(name, other, net))
    return ends[0] if len(ends) == 1 else None


def _switched(
    doc: PerfDocument, lookup: FootprintLookup, part: ComponentInstance | SchematicPart, inlet: _Inlet,
) -> tuple[SignalChoice, ...]:
    """The controllers with a pin free to switch it, one that can dim or slow first, or to read it."""
    wired = {node for net in doc.nets for node in net.nodes}
    taken = {net.name.strip().upper() for net in doc.nets}
    choices = []
    for controller in circuit_parts(doc):
        id_ = kind_of(controller)
        if (order := GIVERS.get(id_)) is None:
            continue
        theirs = _open_pins(controller, lookup, wired)
        pin = next((one for one in (*(() if inlet.reads else PWM.get(id_, ())), *order.digital) if one in theirs), None)
        if pin is None:
            continue
        wiring = (SupplyWiring(_net_name(part.ref, inlet.word or inlet.name, taken), "signal", (theirs[pin], inlet.end))
                  if inlet.net is None else SupplyWiring(inlet.net.name, "signal", (theirs[pin],), inlet.net.id))
        choices.append(SignalChoice(controller.ref, ((inlet.name, pin),), PowerPartPayload(
            ref=part.ref, wirings=(wiring,), signals_of=controller.ref)))
    return tuple(choices)


@dataclass(frozen=True, slots=True)
class _Outlet:
    """The wire that says how light it is, or whether a button is down, and that nothing reads."""

    net: Net
    #: The sensor's or the button's own pin that says so, there or through a resistor.
    node: NetNode
    #: What it rises to.
    volts: float | None
    analog: bool


def _outlet(doc: PerfDocument, lookup: FootprintLookup, part: ComponentInstance | SchematicPart) -> _Outlet | None:
    """A light sensor, a thermistor or a button between a supply and ground with a resistor on its
    other side, and nothing on the wire between the two but a capacitor, or a second resistor on
    the way to one."""
    id_ = kind_of(part)
    if id_ not in DIVIDES and id_ not in _PRESSED:
        return None
    nets = {node: net for net in doc.nets for node in net.nodes}
    own = {net.id: (net, node) for node, net in nets.items() if node.component_ref == part.ref}
    if len(own) != 2:
        return None
    (one, first), (other, second) = own.values()
    middle, node, far = (one, first, other) if one.net_class == "signal" else (other, second, one)
    rails, out = [far], middle
    for there in middle.nodes:
        if there.component_ref == part.ref or _to_ground(doc, lookup, nets, there):
            continue
        end = _over_resistor(doc, lookup, there)
        net = nets.get(end) if end is not None else None
        if net is None:
            return None
        if net.net_class != "signal":
            rails.append(net)
        elif out is middle and all(more == end or _to_ground(doc, lookup, nets, more) for more in net.nodes):
            out = net
        else:
            return None
    if middle.net_class != "signal" or {net.net_class for net in rails} != {"power", "ground"} or len(rails) != 2:
        return None
    supply = next(net for net in rails if net.net_class == "power")
    return _Outlet(out, node, supply.voltage_v if supply.voltage_v is not None else volts_in(supply.name), id_ in DIVIDES)


def _to_ground(doc: PerfDocument, lookup: FootprintLookup, nets: Mapping[NetNode, Net], node: NetNode) -> bool:
    """Whether ``node`` is a capacitor's whose other end is on ground."""
    end = _other_end(doc, lookup, node, "c-")
    return end is not None and end in nets and nets[end].net_class == "ground"


def _read(doc: PerfDocument, lookup: FootprintLookup, ref: str, outlet: _Outlet) -> tuple[SignalChoice, ...]:
    """The controllers with a pin free to read it that takes as much as it rises to."""
    wired = {node for net in doc.nets for node in net.nodes}
    choices = []
    for controller in circuit_parts(doc):
        if (order := GIVERS.get(kind_of(controller))) is None:
            continue
        volts = controller_volts(doc, lookup, controller)
        if volts is None or outlet.volts is None or outlet.volts > max(volts, MOST_V):
            continue
        theirs = _open_pins(controller, lookup, wired)
        pin = next((one for one in (order.analog if outlet.analog else order.digital) if one in theirs), None)
        if pin is not None:
            choices.append(SignalChoice(controller.ref, ((outlet.net.name, pin),), PowerPartPayload(
                ref=ref, wirings=(SupplyWiring(outlet.net.name, "signal", (theirs[pin],), outlet.net.id),),
                signals_of=controller.ref)))
    return tuple(choices)


#: The N-channel MOSFETs whose makers give what they carry at 10 V on the gate, by the pin that is the
#: gate: on 3.3 V they are at the edge of switching. A 5 V pin is short of 10 V as well, and turns them
#: on far enough for what most people switch.
_WANTS_10V: Mapping[str, str] = {
    **dict.fromkeys(("irf520n", "irf540n", "irfz44n", "irf3205"), "G"), "irf520-module": "SIG",
}
#: The one with the same legs in the same order that 5 V and less turn on.
LOGIC_LEVEL = "irlz44n"


@dataclass(frozen=True, slots=True)
class WeakGate:
    """A MOSFET for 10 V on its gate that a 3.3 V controller switches."""

    ref: str
    gate: NetNode
    controller: str
    pin: NetNode
    pin_name: str
    net: Net


def weak_gates(doc: PerfDocument, lookup: FootprintLookup) -> tuple[WeakGate, ...]:
    """Every such MOSFET, whether the pin is straight on its gate or behind a resistor. One whose
    gate something else holds up to a supply gets that supply's voltage, and is not told of."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    low = {ref: part for ref, part in parts.items()
           if (volts := controller_volts(doc, lookup, part)) is not None and volts <= MOST_V}
    nets = {node: net for net in doc.nets for node in net.nodes} if low else {}
    found = []
    for part in parts.values() if low else ():
        gate = _open_pins(part, lookup, set()).get(_WANTS_10V.get(kind_of(part), ""))
        net = nets.get(gate) if gate is not None else None
        if gate is None or net is None or net.net_class != "signal":
            continue
        ends = [end for node in net.nodes if (end := _over_resistor(doc, lookup, node)) is not None]
        beyond = [nets[end] for end in ends if end in nets]
        if any(one.net_class == "power" for one in beyond):
            continue
        for node in (node for one in (net, *beyond) if one.net_class == "signal" for node in one.nodes):
            name = next((name for name, its in _open_pins(low[node.component_ref], lookup, set()).items()
                         if its == node), "") if node.component_ref in low else ""
            if name:
                found.append(WeakGate(part.ref, gate, node.component_ref, node, name, net))
                break
    return tuple(found)


def _over_resistor(doc: PerfDocument, lookup: FootprintLookup, node: NetNode) -> NetNode | None:
    """The other end of the resistor ``node`` is one end of, or None for any other part."""
    return _other_end(doc, lookup, node, "r-")


def _other_end(doc: PerfDocument, lookup: FootprintLookup, node: NetNode, kind: str) -> NetNode | None:
    part = next((one for one in circuit_parts(doc) if one.ref == node.component_ref), None)
    footprint = lookup(part.footprint_id) if part is not None else None
    if footprint is None or not footprint.id.startswith(kind) or len(footprint.pins) != 2 or (
            kind == "r-" and footprint.body.archetype not in ("axial-cylinder", "axial-upright")):
        return None
    return next(NetNode(node.component_ref, pin.number) for pin in footprint.pins if pin.number != node.pin)


def _pulled_up(
    doc: PerfDocument, lookup: FootprintLookup, part: ComponentInstance | SchematicPart,
) -> dict[NetNode, Net]:
    """The pin that wants a pull-up and has it, and nothing else, with the net the two are on:
    whoever put the resistor there still wants the wire."""
    name, _ohms = HELD_UP.get(kind_of(part), ("", ""))
    node = _open_pins(part, lookup, set()).get(name) if name else None
    net = next((net for net in doc.nets if node in net.nodes), None)
    if node is None or net is None:
        return {}
    supply = supply_net(doc, lookup, part)
    others = [_over_resistor(doc, lookup, other) for other in net.nodes if other != node]
    if others and supply is not None and all(end is not None and end in supply.nodes for end in others):
        return {node: net}
    return {}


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
