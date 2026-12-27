"""A ready program that tries every part on a board, for the simulator.

The smoke test (``firmware``) is a sketch: it wants a compiler, which a phone has not and a
beginner may not have yet. This is the same test built once, with the board in a table at the
start of it instead of in its code. :func:`board_test` writes that table over the empty one, so
every board gets its own program and nothing is compiled.

The program itself is built from ``testcode``'s functions by ``tools/build_board_tester.py``.
Pure, like the rest of the engine.
"""

from __future__ import annotations

import base64
import hashlib
import zlib
from collections.abc import Iterator

from .avr import FLASH_BYTES
from .data_board_tester import FLASH
from .firmware import McuReport
from .simchip import Program
from .testcode import Device, DeviceKind, all_helpers

#: What an entry of the table is, by its number from 1 up. From BUTTON on they are watched
#: between two rounds instead of tried in one.
KINDS: tuple[str, ...] = (
    "LED", "RELAY", "MOTOR", "RELAY_MODULE", "BUZZER", "SERVO", "DHT11", "DHT22", "DS18B20",
    "DISTANCE", "ANALOG", "I2C", "LCD", "OLED", "TM1637", "MAX7219", "TFT", "NOKIA", "PLAYER", "RADIO",
    "BRIDGE", "STEPPER", "COILS", "GPS", "AIR", "SCALE", "SD", "SHIFT", "CHANNELS", "STRIP", "LETTERS",
    "BUTTON", "CONTACT", "DIGITAL", "ENCODER", "KEYPAD", "REMOTE", "RFID",
)
#: The clock it was built for: a chip at another one would hear and time everything wrong.
HZ = 16_000_000
_MARK = b"PSTESTER"
_TABLE_BYTES = 1024
_KIND_OF: dict[DeviceKind, str] = {
    "motor": "MOTOR", "relay-module": "RELAY_MODULE", "buzzer": "BUZZER", "servo": "SERVO",
    "ds18b20": "DS18B20", "distance": "DISTANCE", "analog": "ANALOG", "i2c": "I2C", "lcd": "LCD",
    "oled": "OLED", "tm1637": "TM1637", "max7219": "MAX7219", "tft": "TFT", "nokia": "NOKIA", "rfid": "RFID",
    "player": "PLAYER", "radio": "RADIO", "bridge": "BRIDGE", "stepper": "STEPPER", "coils": "COILS",
    "gps": "GPS", "air": "AIR", "scale": "SCALE", "sd": "SD", "shift": "SHIFT", "channels": "CHANNELS",
    "strip": "STRIP", "letters": "LETTERS", "contact": "CONTACT",
    "digital": "DIGITAL", "encoder": "ENCODER", "keypad": "KEYPAD", "remote": "REMOTE",
}


def source(tester: str) -> str:
    """The whole of what is compiled: the kinds, the smoke test's functions and the tester."""
    kinds = ", ".join(f"{kind} = {number}" for number, kind in enumerate(KINDS, 1))
    return "\n".join([f"enum {{ {kinds}, FIRST_WATCHED = BUTTON }};", *all_helpers(), tester])


def digest(text: str, header: str) -> str:
    return hashlib.sha256(f"{text}\0{header}".encode()).hexdigest()[:16]


def board_test(report: McuReport, name: str = "test") -> Program | None:
    """The tester for this board, or None where the chip is not one it was built for, or nothing
    on the board is anything it can try."""
    if report.family != "avr-arduino" or "32U4" in report.board_hint:
        return None
    table = b""
    for entry in _entries(report):
        if len(_MARK) + len(table) + len(entry) >= _TABLE_BYTES:
            break
        table += entry
    if not table:
        return None
    flash = bytearray(zlib.decompress(base64.b85decode(FLASH)))
    at = flash.index(_MARK) + len(_MARK)
    flash[at:at + len(table)] = table
    return Program(name, bytes(flash).ljust(FLASH_BYTES, b"\xff"))


def _entries(report: McuReport) -> Iterator[bytes]:
    pins = {pin.macro_name: _pin(pin.code_pin) for pin in report.pins}
    asked = {constant for device in report.devices for constant in device.constants}
    for role, kind in (("led", "LED"), ("relay", "RELAY"), ("analog", "ANALOG"), ("button", "BUTTON")):
        for pin in report.pins:
            if pin.role == role and pin.macro_name not in asked and pin.connected_refs:
                yield _entry(kind, [pins[pin.macro_name]], pin.connected_refs[-1], low=pin.active_low)
    for device in report.devices:
        yield from _device(device, pins)


def _device(device: Device, pins: dict[str, int]) -> Iterator[bytes]:
    own = [pins[constant] for constant in device.constants]
    name = f"{device.ref} {device.name}"
    if device.kind == "dht":
        yield _entry("DHT11" if "11" in device.name else "DHT22", own, name)
    elif device.kind == "i2c":
        if device.addresses:
            yield _entry("I2C", [end for run in device.addresses for end in run], name)
    elif device.kind in ("analog", "contact"):
        for (lead, _constant), pin in zip(device.pins, own, strict=True):
            yield _entry(_KIND_OF[device.kind], [pin], name if len(own) == 1 else f"{name} {lead}")
    elif device.kind in ("buzzer", "motor"):
        yield _entry(_KIND_OF[device.kind], own[:1], name, low=device.active_low)
    else:
        yield _entry(_KIND_OF[device.kind], own, name)


def _entry(kind: str, pins: list[int], name: str, *, low: bool = False) -> bytes:
    # The simulator's serial monitor and an Arduino's both read UTF-8.
    words = " ".join(name.split()).encode()[:40].decode(errors="ignore").encode()
    return bytes([KINDS.index(kind) + 1, len(pins), *pins, low]) + words + b"\0"


def _pin(code: str) -> int:
    """An Arduino's own number for a pin: A0 is 14."""
    return 14 + int(code[1:]) if code.startswith("A") else int(code)


__all__ = ["HZ", "KINDS", "board_test", "digest", "source"]
