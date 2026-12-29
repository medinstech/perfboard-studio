"""Which address a part answers at on the two I2C wires, as it is wired.

A part's address is fixed in the chip but for a pin or three of it, and two parts at one address
are a trap of the first shared bus: an accelerometer and a clock module are both at 0x68, and
nothing about the wiring looks wrong. ``erc`` reads this to say so, and ``quickfix`` to say which
pin moves one of them, and ``firmware`` to ask each part where it is. The simulator works its addresses out in its own models; a test holds the
two to one answer.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal

from .catalog import catalog_part_placed_as
from .connectivity import FootprintLookup
from .model import NetId, NetNode, PerfDocument, pin_name_of
from .pinfunctions import FIXED_I2C, I2C_PINS
from .system import circuit_parts

#: Where an address pin is: on the supply; on ground, or on nothing, which a board holds down
#: itself; or on one of the two wires, which a few chips tell apart.
type Place = Literal["up", "down", "SDA", "SCL"]

#: Where a PCF8574 may be and where a PCF8574A, by NXP's sheet of the two (tables 4 and 5).
_PCF8574, _PCF8574A = tuple(range(0x20, 0x28)), tuple(range(0x38, 0x40))

#: The parts whose address is moved by solder on their back, and where that may be: what somebody has
#: written of it in the value, "LCD1602 I2C 0x3F", is what it is. A display's backpack has either of
#: the two chips, and three pads that pull its address down from the highest it has.
_SOLDERED: Mapping[str, tuple[int, ...]] = {
    "lcd-1602-i2c": (*_PCF8574, *_PCF8574A),
    **dict.fromkeys(("ssd1306-i2c-gnd-vcc", "ssd1306-i2c-vcc-gnd", "sh1106-i2c-gnd-vcc", "sh1106-i2c-vcc-gnd"),
                    (0x3C, 0x3D)),
}
_TYPED = re.compile(r"\b0[xX]([0-9A-Fa-f]{2})\b")

#: What the two wires are called on a board that prints its chip's SPI names, SDA and then SCL.
_LINES: Mapping[str, tuple[str, str]] = dict.fromkeys(
    ("adafruit-bme280", "adafruit-bmp280", "adafruit-bmp280-stemma-qt"), ("SDI", "SCK"))

_ONE: Mapping[Place, int] = {"up": 1}
_THREE: Mapping[str, Mapping[Place, int]] = {f"A{k}": {"up": 1 << k} for k in range(3)}
_FOUR_WAYS: Mapping[Place, int] = {"up": 1, "SDA": 2, "SCL": 3}

#: By catalogue id: the address with every address pin down, and what each pin adds to it. A part
#: whose address is set by a solder jumper is here as it is sold.
_ANSWERS: Mapping[str, tuple[int, Mapping[str, Mapping[Place, int]]]] = {
    "gy-521": (0x68, {"AD0": _ONE}),
    "gy-bmp280": (0x76, {"SDO": _ONE}),
    "gy-bme280": (0x76, {}),
    # Adafruit's own hold SDO up, so what moves one is a wire to ground.
    **{id_: (0x77, {"SDO": {"down": -1}}) for id_ in _LINES},
    "gy-bme280-3v3": (0x76, {"SDO": _ONE}),
    "adafruit-sht31": (0x44, {"ADR": _ONE}),
    "adafruit-bh1750": (0x23, {"ADDR": {"up": 0x5C - 0x23}}),
    "adafruit-aht20": (0x38, {}),
    "adafruit-bno055": (0x28, {}),
    "adafruit-ads1115": (0x48, {"ADDR": _FOUR_WAYS}),
    "ky-053-ads1115": (0x48, {"ADDR": _FOUR_WAYS}),
    "adafruit-ina219": (0x40, {}),
    "adafruit-ina219-stemma-qt": (0x40, {}),
    "adafruit-mcp4725": (0x62, {"A0": _ONE}),
    "pca9685-servo-driver": (0x40, {}),
    "adafruit-scd4x": (0x62, {}),
    "adafruit-ccs811": (0x5A, {}),
    "adafruit-vl53l0x": (0x29, {}),
    "adafruit-vl53l1x": (0x29, {}),
    "sparkfun-max30105": (0x57, {}),
    "adafruit-tca9548a": (0x70, _THREE),
    "adafruit-tcs34725": (0x29, {}),
    "adafruit-adxl345": (0x53, {"SDO": {"up": 0x1D - 0x53}}),
    "adafruit-hmc5883l": (0x1E, {}),
    "adafruit-qmc5883p": (0x2C, {}),
    "adafruit-as5600": (0x36, {}),
    "adafruit-lsm6ds3": (0x6A, {"DO": _ONE}),
    "adafruit-apds9960": (0x39, {}),
    "adafruit-mpr121": (0x5A, {"ADDR": _FOUR_WAYS}),
    "ds1307": (0x68, {}),
    "ds1307-tiny-rtc": (0x68, {}),
    "ds3231-rtc": (0x68, {}),
    "24lc256": (0x50, _THREE),
    "mcp23017": (0x20, _THREE),
    "mcp23008": (0x20, _THREE),
    "pcf8574": (0x20, _THREE),
    "adafruit-pcf8574-qt": (0x20, {"A0": _ONE}),
    "lcd-1602-i2c": (0x27, {}),
    "ssd1306-i2c-gnd-vcc": (0x3C, {}),
    "ssd1306-i2c-vcc-gnd": (0x3C, {}),
    "sh1106-i2c-gnd-vcc": (0x3C, {}),
    "sh1106-i2c-vcc-gnd": (0x3C, {}),
}


#: Where else a part may be than its pins say here: by a jumper on its back, on another maker's board
#: with the same chip, or for one a program can move, anywhere (None). Each from its maker's sheet.
_ELSEWHERE: Mapping[str, tuple[int, ...] | None] = {
    "gy-bme280": (0x76, 0x77),  # Bosch BST-BME280-DS002, 6.2: 111011x, x being SDO
    # TI INA219, 8.5.5.1: 100 and four bits, sixteen of them from A0 and A1
    **dict.fromkeys(("adafruit-ina219", "adafruit-ina219-stemma-qt"), tuple(range(0x40, 0x50))),
    # NXP PCA9685, 7.1.1: 1 and A5 to A0. All of them answer at 0x70 too, until told not to (7.1.2).
    "pca9685-servo-driver": tuple(range(0x40, 0x80)),
    "adafruit-bno055": (0x28, 0x29),  # Bosch BST-BNO055-DS000, 4.6: 0x29, or 0x28 with COM3 low
    "adafruit-ccs811": (0x5A, 0x5B),  # ams CCS811 DS000459: ADDR low, ADDR high
    # Microchip MCP4725 DS22039, 7.2: 1100, A2 and A1 as made (00 unless ordered), A0 a pin
    "adafruit-mcp4725": tuple(range(0x60, 0x68)),
    "pcf8574": (*_PCF8574, *_PCF8574A),
    "adafruit-pcf8574-qt": _PCF8574,
    "adafruit-vl53l0x": None,
    "adafruit-vl53l1x": None,
}


#: The parts on a bus with no resistors of their own up to their supply: bare chips, and a GY-521,
#: whose own go to the 3.3 V it makes for itself.
BARE_CHIPS: frozenset[str] = frozenset({"ds1307", "24lc256", "mcp23017", "mcp23008", "pcf8574"})
_HOLDS_NOTHING_UP: frozenset[str] = BARE_CHIPS | {"gy-521"}

#: The level converters, by catalogue id, with what their pins are called on the side of the lower
#: supply and of the higher: a wire that comes in at one goes on at the other with its number.
SHIFTERS: Mapping[str, tuple[str, str]] = {
    "sparkfun-logic-level-converter": ("LV", "HV"), "ky-051-level-shifter": ("A", "B")}


def holds_its_wires_up(part_id: str) -> bool:
    """Whether a part pulls SDA and SCL up to the supply it is on."""
    return part_id in _ANSWERS and part_id not in _HOLDS_NOTHING_UP


def other_side(part_id: str, pin_name: str) -> str | None:
    """The pin of a level converter that is this one of it at the other level."""
    for here, there in ((low, high) for one in SHIFTERS.items() if one[0] == part_id for low, high in (one[1], one[1][::-1])):
        name = pin_name.strip().upper()
        if name[:-1] == here and name[-1:].isdigit():
            return there + name[-1]
    return None


def address_pins(part_id: str) -> tuple[str, ...]:
    """The pins of a part that move its address, by name."""
    return tuple(_ANSWERS[part_id][1]) if part_id in _ANSWERS else ()


def on_i2c(part_id: str) -> bool:
    """Whether the part talks over SDA and SCL, and so is no use without them."""
    return part_id in _ANSWERS


def lines_of(part_id: str) -> tuple[str, str]:
    """What a part calls its SDA and its SCL."""
    return _LINES.get(part_id, ("SDA", "SCL"))


def _may_say(part_id: str, value: str) -> tuple[int, ...]:
    if part_id == "lcd-1602-i2c" and "8574A" in value.upper():
        return _PCF8574A
    return _SOLDERED.get(part_id, ())


def impossible_address(part_id: str, value: str) -> int | None:
    """The address a value gives a part that has it soldered on its back, where it cannot be there:
    it is then taken to be where it is sold."""
    typed = _TYPED.search(value)
    if typed is None or not (may := _may_say(part_id, value)) or int(typed[1], 16) in may:
        return None
    return int(typed[1], 16)


def could_answer(part_id: str, address: int) -> bool:
    """Whether a part could be at an address, however its address pins or jumpers are: where it
    could not, a program that calls that one wants another part. True where nobody has said."""
    if part_id in _SOLDERED:
        return address in _SOLDERED[part_id]
    if part_id not in _ANSWERS:
        return True
    if part_id in _ELSEWHERE:
        elsewhere = _ELSEWHERE[part_id]
        return elsewhere is None or address in elsewhere
    base, pins = _ANSWERS[part_id]
    at = {base}
    for adds in pins.values():
        at |= {one + more for one in at for more in adds.values()}
    return address in at


def i2c_address(part_id: str, value: str, places: Mapping[str, Place]) -> int | None:
    """Where the part answers, its address pins being where ``places`` says; one it does not
    name is on nothing. None for a part this has no address for."""
    if part_id not in _ANSWERS:
        return None
    base, pins = _ANSWERS[part_id]
    if "8574A" in value.upper():
        base = 0x3F if part_id == "lcd-1602-i2c" else 0x38
    typed = _TYPED.search(value)
    if typed is not None and int(typed[1], 16) in _may_say(part_id, value):
        base = int(typed[1], 16)
    return base + sum(adds.get(places[name], 0) for name, adds in pins.items() if name in places)


@dataclass(frozen=True, slots=True)
class Answering:
    """A part on the I2C wires, and where it answers."""

    ref: str
    address: int
    #: The nets of its SDA and its SCL.
    bus: tuple[NetId, NetId]


@dataclass(frozen=True, slots=True)
class SameAddress:
    """Parts that answer at one address on one pair of wires."""

    address: int
    refs: tuple[str, ...]
    #: Every address in use on those wires.
    taken: frozenset[int]


def _joined(doc: PerfDocument, lookup: FootprintLookup) -> dict[NetId, NetId]:
    """Both sides of a level converter are one wire: what is on either answers there."""
    nets = {node: net for net in doc.nets for node in net.nodes}
    same: dict[NetId, NetId] = {}
    for part in circuit_parts(doc):
        known, footprint = catalog_part_placed_as(part), lookup(part.footprint_id)
        if known is None or known.id not in SHIFTERS or footprint is None:
            continue
        by_name = {(pin_name_of(part, pin) or "").strip().upper(): nets.get(NetNode(part.ref, pin.number))
                   for pin in footprint.pins}
        for name, net in by_name.items():
            over = by_name.get(other_side(known.id, name) or "")
            if name.startswith(SHIFTERS[known.id][1]) and net is not None and over is not None:
                same[net.id] = over.id
    return same


def answering(doc: PerfDocument, lookup: FootprintLookup) -> tuple[Answering, ...]:
    """Every part on a pair of I2C wires whose address can be told. One whose address pin a
    program drives, or something holds through a resistor, is not here."""
    nets = {node: net for net in doc.nets for node in net.nodes}
    same = _joined(doc, lookup)
    found = []
    for part in circuit_parts(doc):
        known, footprint = catalog_part_placed_as(part), lookup(part.footprint_id)
        if known is None or known.id not in _ANSWERS or footprint is None:
            continue
        on = {(pin_name_of(part, pin) or "").strip().upper(): nets.get(NetNode(part.ref, pin.number))
              for pin in footprint.pins}
        data, clock = (on.get(line) for line in lines_of(known.id))
        # With a select of its own such a board is on SPI, and these are not I2C's.
        if data is None or clock is None or (known.id in _LINES and on.get("CS") is not None):
            continue
        places: dict[str, Place] = {}
        for name in address_pins(known.id):
            net = on.get(name)
            if net is None or len(net.nodes) < 2:
                continue
            if net.net_class == "ground":
                places[name] = "down"
                continue
            if net.net_class != "power" and net.id not in (data.id, clock.id):
                break
            places[name] = "up" if net.net_class == "power" else "SDA" if net.id == data.id else "SCL"
        else:
            address = i2c_address(known.id, part.value, places)
            if address is not None:
                found.append(Answering(part.ref, address, (same.get(data.id, data.id), same.get(clock.id, clock.id))))
    return tuple(found)


@dataclass(frozen=True, slots=True)
class Wired:
    """A part on the I2C wires as it is wired: where it answers, and which of whose pins it is on."""

    ref: str
    address: int
    #: The controller on both of its wires, and its two pins there by name: "" where there is none.
    controller: str
    data_pin: str
    clock_pin: str
    #: Its SDA is on the controller's SCL and its SCL on the SDA. Only said of a controller whose
    #: program cannot choose the two pins.
    swapped: bool = False


def wired_addresses(doc: PerfDocument, lookup: FootprintLookup) -> tuple[Wired, ...]:
    """Where every part on I2C is and what its wires go to, one for each controller on them. What
    can be said before any program runs, and of a board whose program is not run here."""
    over = _joined(doc, lookup)
    pins: list[tuple[str, dict[NetId, str], tuple[str, str] | None]] = []
    for part in circuit_parts(doc):
        known, footprint = catalog_part_placed_as(part), lookup(part.footprint_id)
        if known is None or known.id not in I2C_PINS or footprint is None:
            continue
        names = {pin.number: (pin_name_of(part, pin) or pin.number).strip() for pin in footprint.pins}
        pins.append((part.ref, {
            over.get(net.id, net.id): names[node.pin] for net in doc.nets for node in net.nodes
            if node.component_ref == part.ref and node.pin in names},
            I2C_PINS[known.id] if known.id in FIXED_I2C else None))
    found = []
    for one in answering(doc, lookup):
        data, clock = one.bus
        on = [Wired(one.ref, one.address, ref, at[data], at[clock], own == (at[clock], at[data]))
              for ref, at, own in pins if data in at and clock in at]
        found += on or [Wired(one.ref, one.address, "", "", "")]
    return tuple(found)


@dataclass(frozen=True, slots=True)
class Unheld:
    """Bare chips on a controller's I2C wires, one or both of which nothing holds up."""

    refs: tuple[str, ...]
    #: Each of the wires nothing holds, by the first chip's name for it: that chip's pin, and the net.
    lines: tuple[tuple[str, NetNode, NetId], ...]


def unheld(doc: PerfDocument, lookup: FootprintLookup) -> tuple[Unheld, ...]:
    """Every pair of I2C wires a controller and nothing but bare chips are on. Those only ever pull a
    wire down. A module has resistors of its own, or may have; so has whatever is past a plug, and any
    resistor may be the one; so a wire with one of these on it is let be."""
    parts = {part.ref: catalog_part_placed_as(part) for part in circuit_parts(doc)}
    names = {(part.ref, pin.number): (pin_name_of(part, pin) or "").strip().upper()
             for part in circuit_parts(doc) if (footprint := lookup(part.footprint_id)) is not None
             for pin in footprint.pins}
    bare: set[NetId] = set()
    for net in doc.nets:
        controlled, other = False, net.net_class != "signal"
        for node in net.nodes:
            known = parts.get(node.component_ref)
            name = names.get((node.component_ref, node.pin), "")
            if known is not None and known.id in I2C_PINS:
                controlled = True
            elif known is None or known.id not in BARE_CHIPS or name not in ("SDA", "SCL"):
                other = True
        if controlled and not other:
            bare.add(net.id)
    of_part: dict[str, dict[str, NetNode]] = {}
    nets = {node: net.id for net in doc.nets for node in net.nodes}
    for (ref, number), name in names.items():
        known = parts[ref]
        if known is not None and known.id in BARE_CHIPS and name in ("SDA", "SCL"):
            of_part.setdefault(ref, {})[name] = NetNode(ref, number)
    found: dict[tuple[NetId | None, NetId | None], Unheld] = {}
    for ref, pins in of_part.items():
        pair = (nets.get(pins["SDA"]), nets.get(pins["SCL"])) if len(pins) == 2 else (None, None)
        lines = tuple((name, pins[name], net) for name, net in zip(("SDA", "SCL"), pair, strict=True)
                      if net is not None and net in bare)
        if None in pair or pair[0] == pair[1] or not lines:
            continue  # One that is not joined yet is told that first.
        had = found.get(pair)
        found[pair] = Unheld((ref,), lines) if had is None else replace(had, refs=(*had.refs, ref))
    return tuple(found.values())


def same_addresses(doc: PerfDocument, lookup: FootprintLookup) -> tuple[SameAddress, ...]:
    """The parts that cannot be told apart, for every pair of wires in the system."""
    buses: dict[tuple[NetId, NetId], dict[int, list[str]]] = {}
    for one in answering(doc, lookup):
        buses.setdefault(one.bus, {}).setdefault(one.address, []).append(one.ref)
    return tuple(
        SameAddress(address, tuple(refs), frozenset(bus))
        for bus in buses.values() for address, refs in bus.items() if len(refs) > 1)


__all__ = [
    "BARE_CHIPS", "SHIFTERS", "Answering", "Place", "SameAddress", "Unheld", "Wired", "address_pins", "answering",
    "could_answer", "holds_its_wires_up", "i2c_address", "impossible_address", "lines_of", "on_i2c", "other_side", "same_addresses", "unheld", "wired_addresses",
]
