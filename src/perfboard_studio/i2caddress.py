"""Which address a part answers at on the two I2C wires, as it is wired.

A part's address is fixed in the chip but for a pin or three of it, and two parts at one address
are a trap of the first shared bus: an accelerometer and a clock module are both at 0x68, and
nothing about the wiring looks wrong. ``erc`` reads this to say so, and ``quickfix`` to say which
pin moves one of them. The simulator works its addresses out in its own models; a test holds the
two to one answer.

A table and a lookup, like ``pinfunctions``: nothing here reads a document.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

#: Where an address pin is: on the supply; on ground, or on nothing, which a board holds down
#: itself; or on one of the two wires, which a few chips tell apart.
type Place = Literal["up", "down", "SDA", "SCL"]

_ONE: Mapping[Place, int] = {"up": 1}
_THREE: Mapping[str, Mapping[Place, int]] = {f"A{k}": {"up": 1 << k} for k in range(3)}
_FOUR_WAYS: Mapping[Place, int] = {"up": 1, "SDA": 2, "SCL": 3}

#: By catalogue id: the address with every address pin down, and what each pin adds to it. A part
#: whose address is set by a solder jumper is here as it is sold.
_ANSWERS: Mapping[str, tuple[int, Mapping[str, Mapping[Place, int]]]] = {
    "gy-521": (0x68, {"AD0": _ONE}),
    "gy-bmp280": (0x76, {"SDO": _ONE}),
    "gy-bme280": (0x76, {}),
    "gy-bme280-3v3": (0x76, {"SDO": _ONE}),
    "adafruit-sht31": (0x44, {"ADR": _ONE}),
    "adafruit-bh1750": (0x23, {"ADDR": {"up": 0x5C - 0x23}}),
    "adafruit-aht20": (0x38, {}),
    "adafruit-ads1115": (0x48, {"ADDR": _FOUR_WAYS}),
    "ky-053-ads1115": (0x48, {"ADDR": _FOUR_WAYS}),
    "adafruit-ina219": (0x40, {}),
    "adafruit-ina219-stemma-qt": (0x40, {}),
    "adafruit-mcp4725": (0x62, {"A0": _ONE}),
    "adafruit-vl53l0x": (0x29, {}),
    "adafruit-tcs34725": (0x29, {}),
    "adafruit-adxl345": (0x53, {"SDO": {"up": 0x1D - 0x53}}),
    "adafruit-hmc5883l": (0x1E, {}),
    "adafruit-qmc5883p": (0x2C, {}),
    "adafruit-as5600": (0x36, {}),
    "ds1307": (0x68, {}),
    "ds1307-tiny-rtc": (0x68, {}),
    "ds3231-rtc": (0x68, {}),
    "24lc256": (0x50, _THREE),
    "mcp23017": (0x20, _THREE),
    "pcf8574": (0x20, _THREE),
    "adafruit-pcf8574-qt": (0x20, {"A0": _ONE}),
    "lcd-1602-i2c": (0x27, {}),
    "ssd1306-i2c-gnd-vcc": (0x3C, {}),
    "ssd1306-i2c-vcc-gnd": (0x3C, {}),
}


def address_pins(part_id: str) -> tuple[str, ...]:
    """The pins of a part that move its address, by name."""
    return tuple(_ANSWERS[part_id][1]) if part_id in _ANSWERS else ()


def i2c_address(part_id: str, value: str, places: Mapping[str, Place]) -> int | None:
    """Where the part answers, its address pins being where ``places`` says; one it does not
    name is down. None for a part this has no address for."""
    if part_id not in _ANSWERS:
        return None
    base, pins = _ANSWERS[part_id]
    if "8574A" in value.upper():
        base = 0x3F if part_id == "lcd-1602-i2c" else 0x38
    return base + sum(adds.get(places.get(name, "down"), 0) for name, adds in pins.items())


__all__ = ["Place", "address_pins", "i2c_address"]
