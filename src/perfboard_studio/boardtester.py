"""A ready program that tries every part on a board, for the simulator.

The smoke test (``firmware``) is a sketch: it wants a compiler, which a phone has not and a
beginner may not have yet. This is the same test built once, with the board in a table at the
start of it instead of in its code. :func:`board_test` writes that table over the empty one, so
every board gets its own program and nothing is compiled.

A second one, built from the same source, does what a circuit is for (``jobs``), which its table begins
with: :func:`job_program`.

The program itself is built from ``testcode``'s and ``jobs``'s functions by ``tools/build_board_tester.py``.
Pure, like the rest of the engine.
"""

from __future__ import annotations

import base64
import hashlib
import re
import zlib
from collections.abc import Iterator

from .avr import FLASH_BYTES
from .data_board_tester import FLASH, JOBS_FLASH
from .firmware import McuReport, PinMapping
from .jobs import WAYS, Job, all_functions
from .simchip import Program
from .testcode import Device, DeviceKind, all_helpers

#: What an entry of the table is, by its number from 1 up. From BUTTON on they are watched
#: between two rounds instead of tried in one.
KINDS: tuple[str, ...] = (
    "LED", "RELAY", "MOTOR", "RELAY_MODULE", "BUZZER", "SERVO", "DHT11", "DHT22", "DS18B20",
    "DISTANCE", "ANALOG", "I2C", "LCD", "OLED", "TM1637", "MAX7219", "TFT", "NOKIA", "PLAYER", "RADIO",
    "BRIDGE", "STEPPER", "COILS", "GPS", "AIR", "SCALE", "MAX6675", "MAX31855", "MEMORY", "SHIFT", "CHANNELS", "STRIP", "LETTERS", "JOB",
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
    "gps": "GPS", "air": "AIR", "scale": "SCALE", "max6675": "MAX6675", "max31855": "MAX31855", "sd": "MEMORY", "shift": "SHIFT", "channels": "CHANNELS",
    "strip": "STRIP", "letters": "LETTERS", "contact": "CONTACT",
    "digital": "DIGITAL", "encoder": "ENCODER", "keypad": "KEYPAD", "remote": "REMOTE",
}
_KIND_OF_ROLE: dict[str, str] = {"led": "LED", "relay": "RELAY", "analog": "ANALOG", "button": "BUTTON"}


def source(tester: str) -> str:
    """The whole of what is compiled: the kinds, the smoke test's functions and the tester."""
    kinds = ", ".join(f"{kind} = {number}" for number, kind in enumerate(KINDS, 1))
    ways = ", ".join(f"{way.upper().replace('-', '_')} = {number}" for number, way in enumerate(WAYS, 1))
    return "\n".join([f"enum {{ {kinds}, FIRST_WATCHED = BUTTON }};", f"enum {{ {ways} }};", *all_helpers(),
                      *all_functions(), tester])


def digest(text: str, header: str) -> str:
    return hashlib.sha256(f"{text}\0{header}".encode()).hexdigest()[:16]


def board_test(report: McuReport, name: str = "test") -> Program | None:
    """The tester for this board, or None where the chip is not one it was built for, or nothing
    on the board is anything it can try."""
    return _with_table(report, _entries(report), name, FLASH)


def job_program(job: Job, report: McuReport) -> Program | None:
    """The program that does what the circuit is for, called after it: ``job-traffic-light``. None
    where the chip is not one it was built for."""
    pins = {pin.macro_name: _pin(pin.code_pin) for pin in report.pins} if _built_for(report) else {}
    if not pins:
        return None
    # Its parts after it, so that their pins are made ready as they are for the test.
    parts = [entry for device in job.devices for entry in _device(device, pins, rests_high=job.rests_high)]
    own = {constant for device in job.devices for constant in device.constants}
    for pin in report.pins:
        if pin.macro_name in job.pins and pin.macro_name not in own and pin.role in _KIND_OF_ROLE:
            parts.append(_entry(_KIND_OF_ROLE[pin.role], [pins[pin.macro_name]], _who(pin), low=pin.active_low))
    given = [*(pins[name] for name in job.pins), *job.levels]
    if job.way == "running-light":
        lit = [pins[pin.macro_name] for pin in report.pins if pin.role == "led"]
        row = [pin for pin in given[:-1] if pin in lit]
        given = [job.levels[0], next((pin for pin in given[:-1] if pin not in lit), 255), *row]
    way = [list(WAYS).index(job.way) + 1, *given]
    return _with_table(report, iter([_entry("JOB", way, ""), *parts]), f"job-{job.id}", JOBS_FLASH)


def _built_for(report: McuReport) -> bool:
    return report.family == "avr-arduino" and "32U4" not in report.board_hint


def _with_table(report: McuReport, entries: Iterator[bytes], name: str, built: str) -> Program | None:
    if not _built_for(report):
        return None
    table = b""
    for entry in entries:
        if len(_MARK) + len(table) + len(entry) >= _TABLE_BYTES:
            break
        table += entry
    if not table:
        return None
    flash = bytearray(zlib.decompress(base64.b85decode(built)))
    at = flash.index(_MARK) + len(_MARK)
    flash[at:at + len(table)] = table
    return Program(name, bytes(flash).ljust(FLASH_BYTES, b"\xff"))


def _who(pin: PinMapping) -> str:
    """What a pin is on, and of several in one body which: "U1 A3" of a bar."""
    ref = pin.connected_refs[-1]
    lead = re.fullmatch(rf"PIN_(?:LED|BTN)_{re.escape(ref)}_([A-Z]\w*)", pin.macro_name)
    return ref if lead is None else f"{ref} {lead[1]}"


def _entries(report: McuReport) -> Iterator[bytes]:
    pins = {pin.macro_name: _pin(pin.code_pin) for pin in report.pins}
    asked = {constant for device in report.devices for constant in device.constants}
    for role, kind in _KIND_OF_ROLE.items():
        for pin in report.pins:
            if pin.role == role and pin.macro_name not in asked and pin.connected_refs:
                yield _entry(kind, [pins[pin.macro_name]], _who(pin), low=pin.active_low)
    for device in report.devices:
        yield from _device(device, pins)


def _device(device: Device, pins: dict[str, int], *, rests_high: tuple[str, ...] = ()) -> Iterator[bytes]:
    own = [pins[constant] for constant in device.constants]
    name = f"{device.ref} {device.name}"
    if device.kind == "dht":
        yield _entry("DHT11" if "11" in device.name else "DHT22", own, name)
    elif device.kind == "i2c":
        if device.addresses:
            yield _entry("I2C", [end for run in device.addresses for end in run], name)
    elif device.kind in ("lcd", "oled"):
        yield _entry(_KIND_OF[device.kind], [*own, *(at for at, _last in device.addresses[:1])], name)
    elif device.kind in ("analog", "contact"):
        for (lead, _constant), pin in zip(device.pins, own, strict=True):
            yield _entry(_KIND_OF[device.kind], [pin], name if len(own) == 1 else f"{name} {lead}")
    elif device.kind in ("buzzer", "motor"):
        yield _entry(_KIND_OF[device.kind], own[:1], name, low=device.active_low)
    else:
        yield _entry(_KIND_OF[device.kind], own, name, low=device.active_low or device.constants[0] in rests_high)


def _entry(kind: str, pins: list[int], name: str, *, low: bool = False) -> bytes:
    # The simulator's serial monitor and an Arduino's both read UTF-8.
    words = " ".join(name.split()).encode()[:40].decode(errors="ignore").encode()
    return bytes([KINDS.index(kind) + 1, len(pins), *pins, low]) + words + b"\0"


def _pin(code: str) -> int:
    """An Arduino's own number for a pin: A0 is 14."""
    return 14 + int(code[1:]) if code.startswith("A") else int(code)


__all__ = ["HZ", "KINDS", "board_test", "digest", "job_program", "source"]
