"""Which free pins of a controller a sensor's, a knob's or a display's signal pins can go to.

``powerup`` gives a part its supply, its ground and its I2C, which have one right answer each. A
DHT22's DATA has twenty, and somebody who has never picked one stops there: any free pin will do,
and nothing says so. This picks one, the way most sketches do: from D2 up, and an analog pin for
what is read as a voltage. The pins somebody will want for something else go last or not at all --
the serial port's two, the I2C's two, and D13, which has the board's own LED on it.

An LED or a button has no signal pin to name, and ``leadwiring`` says how one is wired whole.

Pure, like the rest of the engine. ``part.power`` carries out what it finds.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .catalog import catalog_part_of
from .commands import PowerPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .leadwiring import lead_wirings
from .model import (
    ComponentInstance,
    NetNode,
    PerfDocument,
    SchematicPart,
    pin_name_of,
)
from .system import circuit_parts

#: A controller's pins in the order they are given out: for a signal that is on or off, and for
#: one read as a voltage. Only 5 V boards are here: a 5 V sensor's output is too much for a pin
#: of a 3.3 V one, and one click must not be the thing that breaks it.
_PINS: Mapping[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "arduino-nano": (
        ("D2", "D3", "D4", "D5", "D6", "D7", "D8", "D9", "D10", "D11", "D12",
         "A0", "A1", "A2", "A3", "D13"),
        ("A0", "A1", "A2", "A3", "A6", "A7"),
    ),
    "atmega328p": (
        ("PD2", "PD3", "PD4", "PD5", "PD6", "PD7", "PB0", "PB1", "PB2", "MOSI", "MISO",
         "PC0", "PC1", "PC2", "PC3", "SCK"),
        ("PC0", "PC1", "PC2", "PC3"),
    ),
    "sparkfun-pro-micro": (
        ("D4", "D5", "D6", "D7", "D8", "D9", "D10", "D16/MOSI", "D14/MISO", "D15/SCK",
         "A0", "A1", "A2", "A3"),
        ("A0", "A1", "A2", "A3"),
    ),
}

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
    "sparkfun-acs712": ((), ("VOUT",)),
    "adafruit-max4466": ((), ("OUT",)),
    "adafruit-max9814": ((), ("OUT",)),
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
    signals = _SIGNALS.get(_catalog_id(part)) if part is not None else None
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
        order = _PINS.get(_catalog_id(controller))
        if order is None or other == ref:
            continue
        theirs = _open_pins(controller, lookup, wired)
        # The voltages first: there are fewer pins that read one, and the rest take what is left.
        given: dict[str, str] = {}
        for names, pins in ((analog, order[1]), (digital, order[0])):
            free = [pin for pin in pins if pin in theirs and pin not in given.values()]
            given.update(zip(names, free, strict=False))
        if len(given) < len(digital) + len(analog):
            continue
        choices.append(SignalChoice(
            controller=other,
            pairs=tuple(given.items()),
            payload=PowerPartPayload(
                ref=ref,
                wirings=tuple(
                    SupplyWiring(
                        name=_net_name(ref, name, taken), net_class="signal",
                        nodes=(theirs[pin], mine[name.upper()]),
                    )
                    for name, pin in given.items()
                ),
                signals_of=other,
            ),
        ))
    return tuple(choices)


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
