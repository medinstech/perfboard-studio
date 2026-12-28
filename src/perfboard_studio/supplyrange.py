"""What each part runs on, and which parts a circuit gives another voltage than that.

A 9 V battery on a Nano's 5 V pin is the end of it, and a servo on 3.3 V stands still: two of the first
mistakes there are, and neither the sheet nor the board shows it. ``powerup`` offers a part no supply
outside these; what somebody wired by hand is held against them here.

Pure, like the rest of the engine. ``erc`` reports what ``off_range`` finds.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from .connectivity import FootprintLookup
from .leadwiring import kind_of
from .model import (
    ComponentInstance,
    Net,
    NetNode,
    PerfDocument,
    SchematicPart,
    is_negative_rail,
    pin_name_of,
)
from .siglevel import MOTOR_SUPPLY
from .simparts import cell_volts, volts_in
from .system import circuit_parts

type _Part = ComponentInstance | SchematicPart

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
    **dict.fromkeys(("cd4001", "cd4011", "cd4013", "cd4017", "cd4026", "cd4040", "cd4060", "cd4066", "cd4069", "cd4071",
                     "cd4081", "cd4093", "cd4094", "cd4511", "cd4051", "cd4053"), (3.0, 18.0)),
    "ne556": (4.5, 16.0),
    "tlc555": (2.0, 15.0),
    "lm3914": (3.0, 25.0),
    "icl7660": (1.5, 10.0),
    "tc1044s": (1.5, 12.0),
    "lt1054": (3.5, 15.0),
    "pt2399": (4.5, 5.5),
    "mc34063a": (3.0, 40.0),
    "max232": (4.5, 5.5),
    "74ls47": (4.75, 5.25),
    "uln2003-board": (5.0, 12.0),
    "ams1117-33-module": (4.75, 12.0),
    # From the least that keeps their output up to what their sheets run them at.
    "7805": (7.0, 25.0),
    "78l05": (7.0, 20.0),
    "7808": (10.5, 25.0),
    "7809": (11.5, 25.0),
    "lm2940-5": (6.0, 26.0),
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
    # It has no USB: 5 V goes straight to its chip, and anything over that through its regulator.
    "sparkfun-pro-mini": (("VCC", 4.7, 5.5), ("RAW", 6.0, 12.0)),
    # Its regulator's own range (TX6211B, by STM32-base): USB is on the same wire.
    "blue-pill": (("5V", 3.6, 5.5),),
    **dict.fromkeys(("seeed-xiao-esp32c3", "seeed-xiao-rp2040"), ()),
}

#: The most of parts that ``SUPPLY_V`` has nothing to say of, from their chips' own sheets. A board with
#: a regulator of its own is not here unless its maker says what that takes.
_ENDS_AT: Mapping[str, float] = {
    **dict.fromkeys(("ds18b20", "tmp36", "dht11", "attiny85", "atmega328p", "24lc256", "mcp3008", "mcp3208", "mcp41010",
                     "mcp23008", "mcp23017", "attiny84", "lcd-1602",
                     "tm1637-display", "ttp223-touch", "sparkfun-hx711", "adafruit-ads1115", "ky-053-ads1115", "hc-12",
                     "dfplayer-mini"), 5.5),
    **dict.fromkeys(("dht22", "pcf8574", "74hc00", "74hc02", "74hc04", "74hc08", "74hc14", "74hc32", "74hc74", "74hc86",
                     "74hc125", "74hc138", "74hc164", "74hc165", "74hc244", "74hc393", "74hc541", "74hc573",
                     "74hc245", "74hc595"), 6.0),
}
#: What a supply goes in at on the parts above, where no role says.
_INLETS = frozenset({"VCC", "VDD", "+", "+5V", "5V", "3.3V", "VIN", "IN", "IN+", "VIN+", "RAW", "+VS", "VS", "V+"})
#: A clock's coin cell, which is not what it runs on.
_CELLS = frozenset({"VBAT", "BAT"})
#: Where a supply comes in with no symbol that says so: a connector whose value is a voltage and nothing
#: else. "12 V fan" is what goes on it, and what it wants.
_CONNECTORS = frozenset({"pin-header", "pin-header-ra", "pin-socket", "pin-socket-ra", "screw-terminal",
                         "screw-terminal-vertical", "wire-to-board", "flying-leads", "box-header"})
_ONLY_VOLTS = re.compile(r"\s*(?:DC\s*)?(?:IN\s*)?\+?\d+(?:[.,]\d+)?\s*V(?:\s*DC)?(?:\s*IN)?\s*", re.IGNORECASE)
#: A battery is seldom what is printed on it, and most parts stand a little more than their sheet asks.
_LEEWAY = 0.3


@dataclass(frozen=True, slots=True)
class OffRange:
    """A part on a supply that is too much for it, or too little."""

    ref: str
    pin: NetNode
    pin_name: str
    net: Net
    volts: float
    #: The most it takes where the supply is over that, and the least where it is under.
    limit: float
    over: bool


def net_volts(doc: PerfDocument, lookup: FootprintLookup, net: Net) -> float | None:
    """What a supply's net carries: what somebody said, what the battery or the socket on it gives,
    or what it is called."""
    if net.voltage_v is not None:
        return net.voltage_v
    grounded = {node for one in doc.nets if one.net_class == "ground" for node in one.nodes}
    for part in circuit_parts(doc):
        if not _brings(part, lookup) or (volts := cell_volts(part.value)) is None:
            continue
        ends = _names(part, lookup)
        # One of two in series is only a part of what the net has.
        if any(ends[node] == "+" for node in net.nodes if node in ends) and any(
                name == "-" and node in grounded for node, name in ends.items()):
            return volts
    return volts_in(net.name)


def _brings(part: _Part, lookup: FootprintLookup) -> bool:
    if part.symbol in ("battery", "jack"):
        return True
    footprint = lookup(part.footprint_id) if _ONLY_VOLTS.fullmatch(part.value) else None
    return footprint is not None and footprint.body.archetype in _CONNECTORS and len(footprint.pins) == 2


def off_range(doc: PerfDocument, lookup: FootprintLookup) -> tuple[OffRange, ...]:
    """Every part whose supply is known and is not one it runs on, each pin once."""
    nets = {node: net for net in doc.nets if net.net_class == "power" and not is_negative_rail(net) for node in net.nodes}
    known: dict[str, float | None] = {}
    found = []
    for part in circuit_parts(doc) if nets else ():
        for node, name, least, most in _takes(part, lookup):
            net = nets.get(node)
            if net is None:
                continue
            if net.id not in known:
                known[net.id] = net_volts(doc, lookup, net)
            volts = known[net.id]
            if volts is None:
                continue
            if volts > most + _LEEWAY:
                found.append(OffRange(part.ref, node, name, net, volts, most, True))
            elif volts < least - _LEEWAY:
                found.append(OffRange(part.ref, node, name, net, volts, least, False))
    return tuple(found)


def inlets(part: _Part, lookup: FootprintLookup) -> frozenset[NetNode]:
    """The pins of a part a supply goes in at, where what it takes there is known."""
    return frozenset(node for node, _name, _least, _most in _takes(part, lookup))


def _takes(part: _Part, lookup: FootprintLookup) -> list[tuple[NetNode, str, float, float]]:
    """Each pin of a part a supply goes in at, with the least and the most it takes there. A
    controller's board has no least: it runs from its USB as well, and starts on less than its maker asks."""
    id_ = kind_of(part)
    names = _names(part, lookup)
    if id_ in WAYS_IN:
        ways = {name: most for name, _least, most in WAYS_IN[id_]}
        return [(node, name, 0.0, ways[name]) for node, name in names.items() if name in ways]
    pin, *motor = MOTOR_SUPPLY.get(id_, ("", 0.0, 0.0))
    takes = [(node, name, motor[0], motor[1]) for node, name in names.items() if pin and name == pin]
    least, most = SUPPLY_V.get(id_) or (0.0, _ENDS_AT.get(id_, 0.0))
    if not most:
        return takes
    if id_.startswith("sparkfun-pro-") or id_ in ("nodemcu-devkit-1.0", "esp32-devkit-v1"):
        least = 0.0
    roles = dict(part.pin_roles)
    return takes + [
        (node, name, least, most) for node, name in names.items()
        if name != pin and name not in _CELLS and (roles.get(node.pin) == "power" if roles else name in _INLETS)]


def _names(part: _Part, lookup: FootprintLookup) -> dict[NetNode, str]:
    footprint = lookup(part.footprint_id)
    return {} if footprint is None else {
        NetNode(part.ref, pin.number): (pin_name_of(part, pin) or "").strip().upper() for pin in footprint.pins}


__all__ = ["SUPPLY_V", "USUAL_V", "WAYS_IN", "OffRange", "inlets", "net_volts", "off_range"]
