"""Microcontroller pin-map and hardware smoke-test generator (pure, no Qt).

Perfboard Studio knows every pin-to-net connection on the board -- something Arduino IDE
and PlatformIO cannot see. Given a ``PerfDocument`` and its ``FootprintLookup``, this
module detects microcontrollers, traces each GPIO pin through series resistors and
transistor drivers to the real peripherals (LEDs, relays, buttons, potentiometers,
connectors), checks whether a bare chip has a programming header (UART or ICSP), and
generates:

- ``pins.h``: C/C++ header with ``#define`` constants and ``initBoardPins()``,
- ``<stem>_test.ino``: runnable Arduino hardware smoke-test sketch,
- ``pins.py``: runnable MicroPython pin module with ``smoke_test()``,
- TSV table export for clipboard / spreadsheets.

Pure and deterministic: never imports Qt or ``ui.i18n``.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from .catalog import catalog_part_of
from .connectivity import FootprintLookup
from .i2caddress import SHIFTERS, answering, other_side
from .model import (
    ComponentInstance,
    Footprint,
    Net,
    PerfDocument,
    SchematicPart,
    pin_name_of,
)
from .spiwiring import own_spi
from .system import circuit_parts
from .testcode import (
    I2C_KINDS,
    PANEL_KINDS,
    SILENT_KINDS,
    WATCH_HELPER,
    Device,
    DeviceKind,
    Wired,
    devices,
    helpers,
    loop_lines,
    pin_label,
    setup_lines,
    state_lines,
    watch_lines,
)

type McuFamily = Literal["avr-arduino", "attiny", "esp32", "esp8266", "rp2040", "stm32", "generic-mcu"]
type ProgrammingInterface = Literal["usb-builtin", "swd-pins", "uart-header", "icsp-header", "none"]
type PinRoleKind = Literal[
    "led", "relay", "button", "analog", "bus-i2c", "bus-spi", "bus-uart", "header", "gpio"
]
type PinDirection = Literal["OUTPUT", "INPUT", "INPUT_PULLUP", "ANALOG", "BUS"]

_CONNECTOR_ARCHETYPES = frozenset(
    {
        "pin-header",
        "pin-socket",
        "pin-header-ra",
        "pin-socket-ra",
        "box-header",
        "screw-terminal",
        "screw-terminal-vertical",
        "wire-to-board",
    }
)
_RESISTOR_ARCHETYPES = frozenset({"axial-cylinder", "axial-upright"})
_TRANSISTOR_ARCHETYPES = frozenset({"to92", "to220"})

_ATMEGA328_MAP: dict[str, str] = {
    "PD0": "0",
    "RXD": "0",
    "PD1": "1",
    "TXD": "1",
    "PD2": "2",
    "PD3": "3",
    "PD4": "4",
    "PD5": "5",
    "PD6": "6",
    "PD7": "7",
    "PB0": "8",
    "PB1": "9",
    "PB2": "10",
    "PB3": "11",
    "MOSI": "11",
    "PB4": "12",
    "MISO": "12",
    "PB5": "13",
    "SCK": "13",
    "PC0": "A0",
    "PC1": "A1",
    "PC2": "A2",
    "PC3": "A3",
    "PC4": "A4",
    "SDA": "A4",
    "PC5": "A5",
    "SCL": "A5",
}

_ATTINY_MAP: dict[str, str] = {
    "PB0": "0",
    "PB1": "1",
    "PB2": "2",
    "PB3": "3",
    "PB4": "4",
    "PB5": "5",
}

_ESP8266_D_MAP: dict[str, str] = {
    "D0": "16",
    "D1": "5",
    "D2": "4",
    "D3": "0",
    "D4": "2",
    "D5": "14",
    "D6": "12",
    "D7": "13",
    "D8": "15",
}

#: A XIAO prints D0-D10, which are positions on the board and not GPIO numbers: D0 is
#: GPIO26 on the RP2040 one and GPIO2 on the ESP32C3. Seeed's pin map table, and
#: arduino-esp32's variants/XIAO_ESP32C3/pins_arduino.h.
_XIAO_RP2040_D_MAP: dict[str, str] = {
    "D0": "26", "D1": "27", "D2": "28", "D3": "29", "D4": "6", "D5": "7",
    "D6": "0", "D7": "1", "D8": "2", "D9": "4", "D10": "3",
}
_XIAO_ESP32C3_D_MAP: dict[str, str] = {
    "D0": "2", "D1": "3", "D2": "4", "D3": "5", "D4": "6", "D5": "7",
    "D6": "21", "D7": "20", "D8": "8", "D9": "9", "D10": "10",
}

_SKIP_PIN_TOKENS = frozenset(
    {
        "VCC",
        "VDD",
        "+5V",
        "5V",
        "+3V3",
        "3V3",
        "3.3V",
        "VIN",
        "VBUS",
        "VSYS",
        "RAW",
        "AVCC",
        "AREF",
        "GND",
        "AGND",
        "DGND",
        "VSS",
        "RESET",
        "RST",
        "EN",
        "3V3_EN",
        "CHIP_PU",
        "XTAL1",
        "XTAL2",
        "NC",
        "RSV",
        "RESERVED",
        "RUN",
    }
)

_UART_RX_TOKENS = frozenset({"RX", "RXD", "RXI", "RX0", "U0R"})
_UART_TX_TOKENS = frozenset({"TX", "TXD", "TXO", "TX0", "U0T"})

#: What each family's in-circuit programmer talks to, by the names a pin may carry. A header
#: is an ICSP header only with all four: without the reset line no programmer gets in, and
#: two of an ATmega's port B pins on a connector are two ordinary signals.
_ICSP_SIGNALS: dict[str, dict[str, str]] = {
    "avr-arduino": {
        "MOSI": "MOSI", "PB3": "MOSI", "MISO": "MISO", "PB4": "MISO",
        "SCK": "SCK", "PB5": "SCK", "RESET": "RESET", "RST": "RESET", "PC6": "RESET",
    },
    "attiny": {
        "MOSI": "MOSI", "PB0": "MOSI", "MISO": "MISO", "PB1": "MISO",
        "SCK": "SCK", "PB2": "SCK", "RESET": "RESET", "RST": "RESET", "PB5": "RESET",
    },
}

#: Names only a microcontroller's port pins carry. ``D0`` and ``A0`` are left out on purpose:
#: an LCD has D0-D7, and an EEPROM, an I/O expander, an ADC and half of the 74HC family have
#: A0-A2, so counting those called nine catalog parts microcontrollers.
_GENERIC_GPIO_RE = re.compile(r"^(?:GP\d+|IO\d+|GPIO\d+|P[A-F]\d+)$")

#: Constants the Arduino cores already define as macros. ``const int PIN_A0`` does not
#: compile on an Uno, where the core has ``#define PIN_A0 (14)``.
_CORE_MACRO_RE = re.compile(r"^PIN_(?:A\d+|LED|NEOPIXEL|(?:SPI|WIRE\d?|SERIAL\d?)_\w+)$")


#: A net the window or an importer named for want of anything better.
_UNNAMED_NET_RE = re.compile(r"(?:N|NET)[-_ ]?\$?\d+|Net-\(.*\)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class PinMapping:
    """One wired GPIO/peripheral pin on a detected microcontroller."""

    mcu_ref: str
    pin_number: str
    pin_name: str
    code_pin: str
    py_pin: str
    macro_name: str
    net_name: str
    role: PinRoleKind
    direction: PinDirection
    active_low: bool
    connected_refs: tuple[str, ...]
    summary: str


@dataclass(frozen=True, slots=True)
class ProgrammingStatus:
    """Whether the microcontroller can be programmed on the assembled board."""

    interface: ProgrammingInterface
    header_refs: tuple[str, ...]
    is_bare_chip: bool
    has_usb: bool


@dataclass(frozen=True, slots=True)
class McuReport:
    """Complete pin-map and programming readiness report for one MCU."""

    ref: str
    name: str
    family: McuFamily
    board_hint: str
    supports_micropython: bool
    programming: ProgrammingStatus
    pins: tuple[PinMapping, ...]
    #: The sensors, displays and the rest the smoke test can ask in their own way.
    devices: tuple[Device, ...] = ()


@dataclass(frozen=True, slots=True)
class _McuSpec:
    family: McuFamily
    board_hint: str
    supports_micropython: bool
    is_bare_chip: bool
    has_usb: bool
    #: Whether it has pins of its own for a debugger, which is how its program gets in.
    has_swd: bool = False
    #: What the ``D<n>`` labels mean where they are not the GPIO number itself: a table, or an
    #: empty one where the pins they name are not free to use.
    d_labels: dict[str, str] | None = None
    #: GPIO numbers of the first UART's ``(RX, TX)``, where the board labels them by function.
    uart: tuple[str, str] | None = None


def sketch_comment(text: str) -> str:
    """``text`` as it can stand in a one-line comment: a name is the user's own, so it may
    hold a line break, or end in the backslash that would join the next line to it."""
    return " ".join(text.split()).rstrip("\\ ")


def _c_string(text: str) -> str:
    """``text`` inside a C string literal."""
    return " ".join(text.split()).replace("\\", "\\\\").replace('"', '\\"')


def _sanitize_ident(raw: str) -> str:
    cleaned = re.sub(r"[^A-Z0-9]+", "_", raw.upper()).strip("_")
    if not cleaned:
        return "PIN"
    if cleaned[0].isdigit():
        cleaned = f"P_{cleaned}"
    return cleaned


def sketch_stem(doc_name: str, mcu_ref: str) -> str:
    """Return an Arduino-valid folder/file stem (letters, digits, underscores)."""
    base = re.sub(r"[^A-Za-z0-9]+", "_", doc_name).strip("_")
    if not base or not base[0].isalpha():
        ref = re.sub(r"[^A-Za-z0-9]+", "_", mcu_ref).strip("_") or "MCU"
        base = f"board_{ref}_{base}" if base else f"board_{ref}"
    return base


def _pin_tokens(pin_name: str) -> list[str]:
    return [tok.strip().upper() for tok in pin_name.split("/") if tok.strip()]


def _pin_label(
    part: ComponentInstance | SchematicPart, fp: Footprint, pin_number: str
) -> str:
    for pin in fp.pins:
        if pin.number == pin_number:
            return (pin_name_of(part, pin) or "").strip()
    return ""


def _classify_mcu(
    part: ComponentInstance | SchematicPart, fp: Footprint
) -> _McuSpec | None:
    arch = fp.body.archetype
    if arch not in ("dip", "module-board", "smd-adapter", "generic-box"):
        return None
    names = {
        label.upper()
        for pin in fp.pins
        if (label := (pin_name_of(part, pin) or "").strip())
    }
    if len(names) < 6:
        return None
    all_tokens = {tok for name in names for tok in _pin_tokens(name)}
    hay = f"{part.value} {fp.id} {fp.name}".lower()
    # A port expander's pins are called GP0 to GP7 as a Pico's are, and it runs no program.
    if "mcp23" in hay:
        return None

    # Bare ATmega328P DIP-28.
    if ("atmega328" in hay or "328p" in hay) and (
        arch == "dip" or ("PD2" in all_tokens and "PB0" in all_tokens)
    ):
        return _McuSpec(
            family="avr-arduino",
            board_hint="Arduino Uno / ATmega328P",
            supports_micropython=False,
            is_bare_chip=True,
            has_usb=False,
        )
    if arch == "dip" and len(fp.pins) == 28 and {"PD2", "PB0", "PC0"} <= all_tokens:
        return _McuSpec(
            family="avr-arduino",
            board_hint="Arduino Uno / ATmega328P",
            supports_micropython=False,
            is_bare_chip=True,
            has_usb=False,
        )

    # The eight-pin ATtinys, which share one pinout. The larger ones number their pins
    # differently, so an ATtiny84 falls through to the generic report.
    if re.search(r"attiny(?:13|25|45|85)", hay) and arch == "dip":
        return _McuSpec(
            family="attiny",
            board_hint="ATtiny85 (ATTinyCore)",
            supports_micropython=False,
            is_bare_chip=True,
            has_usb=False,
        )

    if re.search(r"blue ?pill|stm32f103c", hay) and {"PA0", "PB12", "PC13"} <= all_tokens:
        return _McuSpec(
            family="stm32",
            board_hint="Blue Pill (STM32F103C8)",
            supports_micropython=False,
            is_bare_chip=False,
            has_usb=False,
            has_swd=True,
        )

    # RP2040 boards.
    if "rp2040" in hay or "pico" in hay or ("GP0" in all_tokens and "GP1" in all_tokens):
        xiao = "xiao" in hay
        return _McuSpec(
            family="rp2040",
            board_hint="Seeed XIAO RP2040" if xiao else "Raspberry Pi Pico (RP2040)",
            supports_micropython=True,
            is_bare_chip=False,
            has_usb=True,
            d_labels=_XIAO_RP2040_D_MAP if xiao else None,
        )

    # ESP32 family.
    if "esp32" in hay or ("esp-wroom" in hay):
        uart = ("3", "1")
        d_labels: dict[str, str] | None = None
        if "esp32-cam" in hay:
            hint = "AI-Thinker ESP32-CAM"
            has_usb = False
        elif "c3" in hay:
            hint = "ESP32-C3 DevKit"
            has_usb = True
            uart = ("20", "21")
            if "xiao" in hay:
                hint = "Seeed XIAO ESP32C3"
                d_labels = _XIAO_ESP32C3_D_MAP
        elif "s3" in hay:
            hint = "ESP32-S3 DevKit"
            has_usb = True
            uart = ("44", "43")
        else:
            hint = "ESP32 DevKit"
            has_usb = True
        if d_labels is None and any(re.fullmatch(r"(?:IO|GPIO)\d+", tok) for tok in all_tokens):
            # A board that prints IO<n> uses D0-D3 for the flash chip's data lines, which are
            # GPIO6 to 11 and not free: D2 on an ESP32-DevKitC is not GPIO2.
            d_labels = {}
        return _McuSpec(
            family="esp32",
            board_hint=hint,
            supports_micropython=True,
            is_bare_chip=False,
            has_usb=has_usb,
            d_labels=d_labels,
            uart=uart,
        )

    # ESP8266 family.
    if "esp8266" in hay or "nodemcu" in hay or "d1 mini" in hay or "esp-01" in hay or "esp-12" in hay:
        if "esp-01" in hay:
            hint = "ESP-01 (ESP8266)"
            has_usb = False
        elif "d1 mini" in hay:
            hint = "WEMOS D1 mini (ESP8266)"
            has_usb = True
        else:
            hint = "NodeMCU / ESP8266"
            has_usb = True
        return _McuSpec(
            family="esp8266",
            board_hint=hint,
            supports_micropython=True,
            is_bare_chip=False,
            has_usb=has_usb,
            uart=("3", "1"),
        )

    # Arduino Nano / Pro Mini / Pro Micro.
    if (
        "arduino" in hay
        or "nano" in hay
        or "pro mini" in hay
        or "pro micro" in hay
        or "atmega32u4" in hay
        or (arch == "module-board" and {"D2", "D3", "A0"} <= all_tokens)
    ):
        if "pro mini" in hay:
            return _McuSpec(
                family="avr-arduino",
                board_hint="Arduino Pro Mini",
                supports_micropython=False,
                is_bare_chip=False,
                has_usb=False,
            )
        if "pro micro" in hay or "atmega32u4" in hay:
            return _McuSpec(
                family="avr-arduino",
                board_hint="Arduino Pro Micro (ATmega32U4)",
                supports_micropython=False,
                is_bare_chip=False,
                has_usb=True,
            )
        return _McuSpec(
            family="avr-arduino",
            board_hint="Arduino Nano",
            supports_micropython=False,
            is_bare_chip=False,
            has_usb=True,
        )

    # Generic MCU fallback when enough pins follow GPIO naming conventions.
    if len(fp.pins) >= 8:
        gpio_hits = sum(1 for tok in all_tokens if _GENERIC_GPIO_RE.match(tok))
        if gpio_hits >= 3:
            return _McuSpec(
                family="generic-mcu",
                board_hint=part.value.strip() or fp.name,
                supports_micropython=False,
                is_bare_chip=(arch == "dip"),
                has_usb=False,
            )
    return None


def _reads_volts(spec: _McuSpec, code_pin: str) -> bool:
    """Whether ``analogRead`` works on a pin. On an ESP32 the second converter's pins are left
    out: they read nothing while Wi-Fi is on."""
    if spec.family in ("avr-arduino", "esp8266", "attiny"):
        return code_pin.startswith("A")
    if spec.family == "stm32":
        return re.fullmatch(r"PA[0-7]|PB[01]", code_pin) is not None
    if not code_pin.isdigit():
        return False
    number = int(code_pin)
    if spec.family == "rp2040":
        return 26 <= number <= 28
    if spec.family == "esp32":
        if spec.uart == ("20", "21"):
            return number <= 4
        return 1 <= number <= 10 if spec.uart == ("44", "43") else 32 <= number <= 39
    return False


def _on_two_wire(spec: _McuSpec, device: Device, pins: list[PinMapping]) -> bool:
    """Whether ``Wire`` can reach a part: an AVR has its SDA and SCL on two pins and no others."""
    if spec.family != "avr-arduino":
        return spec.family != "attiny"
    codes = {pin.macro_name: pin.code_pin for pin in pins}
    own = ("2", "3") if "32U4" in spec.board_hint else ("A4", "A5")
    return tuple(codes[constant] for constant in device.constants) == own


#: What is asked over the controller's own SPI, its pins in the order clock, out, in and select.
ON_SPI: frozenset[DeviceKind] = frozenset({"rfid", "radio", "sd", "channels"})


def _on_own_spi(
    spec: _McuSpec, chip: ComponentInstance | SchematicPart, device: Device,
    found: tuple[Device, ...], pins: list[PinMapping],
) -> bool:
    """Whether ``SPI`` can reach a part: it is on the pins ``SPI.begin()`` takes with nothing said.
    On an AVR that makes SS an output too, which nothing else may be driving."""
    names = {pin.macro_name: pin.pin_name for pin in pins}
    known = catalog_part_of(chip.footprint_id, chip.value)
    if known is None or tuple(names[constant] for constant in device.constants[:3]) != own_spi(known.id):
        return False
    driven = PANEL_KINDS | ON_SPI | {
        "max7219", "bridge", "stepper", "coils", "shift", "strip", "letters", "max6675", "max31855"}
    selects = {constant for one in found if one.kind in driven for constant in one.constants}
    return spec.family != "avr-arduino" or not any(
        name in ("D10", "PB2") and constant not in selects for constant, name in names.items())


#: LEDs in another body, a pin to each: one of several colours on a small board, and the segments of
#: a digit. True where a pin lights one by being low.
_LEDS_TOGETHER: Mapping[str, bool] = {
    "ky-009-rgb-led": False, "ky-016-rgb-led": False, "ky-011-two-colour-led": False, "sc56-11": False, "sa56-11": True,
    "led-bargraph-10": False,
}


def _lit_low(part: ComponentInstance | SchematicPart) -> bool | None:
    """How one of ``_LEDS_TOGETHER`` is lit; None for any other part."""
    known = catalog_part_of(part.footprint_id, part.value)
    return _LEDS_TOGETHER.get(known.id) if known is not None else None


def _is_skip_pin(pin_name: str) -> bool:
    tokens = _pin_tokens(pin_name)
    if not tokens:
        return True
    return all(tok in _SKIP_PIN_TOKENS for tok in tokens)


def _code_pin_for(spec: _McuSpec, pin_name: str) -> tuple[str, str] | None:
    """Return ``(arduino_code_pin, micropython_pin)`` for a GPIO pin, or None to skip."""
    if _is_skip_pin(pin_name):
        return None
    tokens = _pin_tokens(pin_name)
    numbered = _numbered_pin(spec, tokens)
    if numbered is None and spec.uart is not None:
        rx, tx = spec.uart
        if any(tok in _UART_RX_TOKENS for tok in tokens):
            return rx, rx
        if any(tok in _UART_TX_TOKENS for tok in tokens):
            return tx, tx
    return numbered


def _numbered_pin(spec: _McuSpec, tokens: list[str]) -> tuple[str, str] | None:
    """The pin a label names by its number or its port, not by what the UART calls it."""
    if spec.d_labels is not None:
        for tok in tokens:
            if tok in spec.d_labels:
                return spec.d_labels[tok], spec.d_labels[tok]
    if spec.family == "attiny":
        for tok in tokens:
            if tok in _ATTINY_MAP:
                mapped = _ATTINY_MAP[tok]
                return mapped, mapped
        return None
    if spec.family == "avr-arduino":
        if spec.is_bare_chip:
            for tok in tokens:
                if tok in _ATMEGA328_MAP:
                    mapped = _ATMEGA328_MAP[tok]
                    return mapped, mapped
            return None
        for tok in tokens:
            m = re.fullmatch(r"D(\d+)", tok)
            if m:
                return m.group(1), m.group(1)
            if re.fullmatch(r"A\d+", tok):
                return tok, tok
        if any(t in _UART_RX_TOKENS for t in tokens):
            return "0", "0"
        if any(t in _UART_TX_TOKENS for t in tokens):
            return "1", "1"
        return None
    if spec.family == "esp32":
        for tok in tokens:
            if tok == "VP":
                return "36", "36"
            if tok == "VN":
                return "39", "39"
            if tok in ("RX2", "TX2"):
                # The DevKit V1's second UART, printed by function.
                second = "16" if tok == "RX2" else "17"
                return second, second
            if spec.d_labels is not None and re.fullmatch(r"D\d+", tok):
                continue
            m = re.fullmatch(r"(?:IO|GPIO|D)(\d+)", tok)
            if m:
                return m.group(1), m.group(1)
        return None
    if spec.family == "esp8266":
        for tok in tokens:
            if tok in _ESP8266_D_MAP:
                mapped = _ESP8266_D_MAP[tok]
                return mapped, mapped
            m = re.fullmatch(r"(?:IO|GPIO)(\d+)", tok)
            if m:
                return m.group(1), m.group(1)
            if tok == "A0":
                return "A0", "0"
        return None
    if spec.family == "rp2040":
        for tok in tokens:
            m = re.fullmatch(r"(?:GP|D)(\d+)", tok)
            if m:
                return m.group(1), m.group(1)
            if tok == "A0":
                return "26", "26"
            if tok == "A1":
                return "27", "27"
            if tok == "A2":
                return "28", "28"
        return None
    # An STM32's Arduino core calls a pin what the chip does, and nobody knows of any other: the
    # first name that is no supply, as it is.
    first = tokens[0]
    return first, first


def _is_power_or_ground_net(net: Net) -> bool:
    if net.net_class in ("power", "ground"):
        return True
    upper = net.name.strip().upper()
    return upper in {"GND", "AGND", "DGND", "VCC", "VDD", "+5V", "5V", "+3V3", "3V3", "3.3V", "VIN", "+12V", "12V"}


def is_ground_net(net: Net) -> bool:
    return net.net_class == "ground" or net.name.strip().upper() in {"GND", "AGND", "DGND", "VSS"}


def _is_power_net(net: Net) -> bool:
    return net.net_class == "power" or net.name.strip().upper() in {
        "VCC", "VDD", "+5V", "5V", "+3V3", "3V3", "3.3V", "VIN", "+12V", "12V"
    }


def _build_net_index(
    doc: PerfDocument,
) -> tuple[dict[tuple[str, str], list[Net]], dict[str, list[Net]]]:
    by_pin: dict[tuple[str, str], list[Net]] = {}
    by_ref: dict[str, list[Net]] = {}
    for net in doc.nets:
        seen_refs: set[str] = set()
        for node in net.nodes:
            key = (node.component_ref, node.pin)
            by_pin.setdefault(key, []).append(net)
            if node.component_ref not in seen_refs:
                by_ref.setdefault(node.component_ref, []).append(net)
                seen_refs.add(node.component_ref)
    return by_pin, by_ref


def _other_nets_on_part(
    ref: str,
    entered_pin: str,
    by_ref: dict[str, list[Net]],
    *,
    by_pin: dict[tuple[str, str], list[Net]],
) -> list[tuple[str, Net]]:
    results: list[tuple[str, Net]] = []
    for net in by_ref.get(ref, ()):
        for node in net.nodes:
            if node.component_ref == ref and node.pin != entered_pin:
                results.append((node.pin, net))
    # Ensure determinism without duplicates.
    seen: set[tuple[str, str]] = set()
    unique: list[tuple[str, Net]] = []
    for pin, net in results:
        key = (pin, net.id)
        if key not in seen:
            seen.add(key)
            unique.append((pin, net))
    return unique


def _pin_touches_ground(
    ref: str,
    entered_pin: str,
    by_ref: dict[str, list[Net]],
    by_pin: dict[tuple[str, str], list[Net]],
) -> bool:
    return any(
        is_ground_net(net)
        for _pin, net in _other_nets_on_part(ref, entered_pin, by_ref, by_pin=by_pin)
    )


def _is_transistor(part: ComponentInstance | SchematicPart, fp: Footprint) -> bool:
    """A thermometer and a Hall switch come in a transistor's case and drive nothing."""
    known = catalog_part_of(part.footprint_id, part.value)
    return fp.body.archetype in _TRANSISTOR_ARCHETYPES and (
        known is None or known.category in ("transistor", "mosfet"))


def _is_panel_button(part: ComponentInstance | SchematicPart) -> bool:
    known = catalog_part_of(part.footprint_id, part.value)
    return known is not None and known.id in ("push-button-panel", "dip-switch-4", "dip-switch-8")


def _is_solenoid(part: ComponentInstance | SchematicPart) -> bool:
    known = catalog_part_of(part.footprint_id, part.value)
    return known is not None and known.id in ("solenoid-lock-12v", "solenoid-valve-12v")


def _is_reed(part: ComponentInstance | SchematicPart) -> bool:
    """A reed switch is a glass tube with a lead at each end, and is not on the way to anything."""
    known = catalog_part_of(part.footprint_id, part.value)
    return known is not None and known.id == "reed-switch-glass"


def _trace_pin(
    mcu_ref: str,
    start_pin: str,
    start_net: Net,
    parts_by_ref: dict[str, tuple[ComponentInstance | SchematicPart, Footprint]],
    by_pin: dict[tuple[str, str], list[Net]],
    by_ref: dict[str, list[Net]],
) -> tuple[list[tuple[str, str, str]], list[str]]:
    """BFS up to 3 hops from an MCU pin across resistors and transistors.

    Returns ``(reached_targets, via_refs)`` where each target is ``(ref, pin, archetype)``.
    """
    visited_nets: set[str] = {start_net.id}
    visited_parts: set[str] = {mcu_ref}
    queue: deque[tuple[Net, int, list[str]]] = deque([(start_net, 0, [])])
    targets: list[tuple[str, str, str]] = []
    via_refs: list[str] = []

    while queue:
        net, depth, path = queue.popleft()
        for node in net.nodes:
            ref = node.component_ref
            if ref in visited_parts:
                continue
            entry = parts_by_ref.get(ref)
            if entry is None:
                continue
            _part, fp = entry
            arch = fp.body.archetype
            if arch in _RESISTOR_ARCHETYPES and not fp.polarized and not _is_reed(_part):
                visited_parts.add(ref)
                if depth < 3:
                    for _other_pin, next_net in _other_nets_on_part(
                        ref, node.pin, by_ref, by_pin=by_pin
                    ):
                        if next_net.id not in visited_nets and not _is_power_or_ground_net(next_net):
                            visited_nets.add(next_net.id)
                            queue.append((next_net, depth + 1, [*path, ref]))
                continue
            if _is_transistor(_part, fp):
                visited_parts.add(ref)
                if depth < 3:
                    for _other_pin, next_net in _other_nets_on_part(
                        ref, node.pin, by_ref, by_pin=by_pin
                    ):
                        if next_net.id not in visited_nets and not _is_power_or_ground_net(next_net):
                            visited_nets.add(next_net.id)
                            queue.append((next_net, depth + 1, [*path, ref]))
                continue
            if (known := catalog_part_of(_part.footprint_id, _part.value)) is not None and known.id in SHIFTERS:
                # The same wire at another voltage, and four of them in one part.
                over = other_side(known.id, _pin_label(_part, fp, node.pin))
                for other_pin, next_net in _other_nets_on_part(ref, node.pin, by_ref, by_pin=by_pin):
                    if depth < 3 and _pin_label(_part, fp, other_pin).strip().upper() == over and next_net.id not in visited_nets:
                        visited_nets.add(next_net.id)
                        queue.append((next_net, depth + 1, path))
                continue
            if arch == "axial-cylinder" and fp.polarized:
                # Flyback diode across a relay coil -- don't treat it as the main load.
                continue
            visited_parts.add(ref)
            targets.append((ref, node.pin, arch))
            for v in path:
                if v not in via_refs:
                    via_refs.append(v)
    return targets, via_refs


def _driver_inverts(
    via_refs: list[str],
    parts_by_ref: dict[str, tuple[ComponentInstance | SchematicPart, Footprint]],
    by_pin: dict[tuple[str, str], list[Net]],
) -> bool:
    """Whether a transistor on the way turns the load on with a LOW: one whose emitter or
    source sits on a supply, which is a PNP or a P-channel MOSFET switching the high side."""
    for ref in via_refs:
        part, fp = parts_by_ref[ref]
        if not _is_transistor(part, fp):
            continue
        for pin in fp.pins:
            if _pin_label(part, fp, pin.number).upper() in ("E", "S") and any(
                _is_power_net(net) for net in by_pin.get((ref, pin.number), ())
            ):
                return True
    return False


def _sort_pin_key(code_pin: str, pin_number: str) -> tuple[int, int, str]:
    m = re.fullmatch(r"(\d+)", code_pin)
    if m:
        return (0, int(m.group(1)), pin_number)
    m_a = re.fullmatch(r"A(\d+)", code_pin)
    if m_a:
        return (1, int(m_a.group(1)), pin_number)
    return (2, 0, code_pin)


def _check_programming(
    mcu_ref: str,
    spec: _McuSpec,
    mcu_fp: Footprint,
    mcu_part: ComponentInstance | SchematicPart,
    parts_by_ref: dict[str, tuple[ComponentInstance | SchematicPart, Footprint]],
    by_pin: dict[tuple[str, str], list[Net]],
    by_ref: dict[str, list[Net]],
) -> ProgrammingStatus:
    if spec.has_usb:
        return ProgrammingStatus(
            interface="usb-builtin",
            header_refs=(),
            is_bare_chip=spec.is_bare_chip,
            has_usb=True,
        )

    if spec.has_swd:
        return ProgrammingStatus(
            interface="swd-pins",
            header_refs=(),
            is_bare_chip=False,
            has_usb=False,
        )

    uart_rx_headers: set[str] = set()
    uart_tx_headers: set[str] = set()
    isp_headers: dict[str, set[str]] = {}
    isp_signals = _ICSP_SIGNALS.get(spec.family, {})

    for pin in mcu_fp.pins:
        pname = _pin_label(mcu_part, mcu_fp, pin.number)
        tokens = set(_pin_tokens(pname))
        nets = by_pin.get((mcu_ref, pin.number), [])
        for net in nets:
            if _is_power_or_ground_net(net):
                continue
            targets, _via = _trace_pin(mcu_ref, pin.number, net, parts_by_ref, by_pin, by_ref)
            for t_ref, _t_pin, t_arch in targets:
                if t_arch not in _CONNECTOR_ARCHETYPES:
                    continue
                if tokens & _UART_RX_TOKENS:
                    uart_rx_headers.add(t_ref)
                if tokens & _UART_TX_TOKENS:
                    uart_tx_headers.add(t_ref)
                isp_headers.setdefault(t_ref, set()).update(
                    isp_signals[tok] for tok in tokens if tok in isp_signals
                )

    uart_shared = sorted(uart_rx_headers & uart_tx_headers)
    if uart_shared:
        return ProgrammingStatus(
            interface="uart-header",
            header_refs=tuple(uart_shared),
            is_bare_chip=spec.is_bare_chip,
            has_usb=False,
        )

    isp_shared = sorted(ref for ref, sigs in isp_headers.items() if len(sigs) == 4)
    if isp_shared:
        return ProgrammingStatus(
            interface="icsp-header",
            header_refs=tuple(isp_shared),
            is_bare_chip=spec.is_bare_chip,
            has_usb=False,
        )

    return ProgrammingStatus(
        interface="none",
        header_refs=(),
        is_bare_chip=spec.is_bare_chip,
        has_usb=False,
    )


def _classify_pin(
    mcu_ref: str,
    pin_name: str,
    code_pin: str,
    net: Net,
    targets: list[tuple[str, str, str]],
    via_refs: list[str],
    parts_by_ref: dict[str, tuple[ComponentInstance | SchematicPart, Footprint]],
    by_pin: dict[tuple[str, str], list[Net]],
    by_ref: dict[str, list[Net]],
) -> tuple[PinRoleKind, PinDirection, bool, str, tuple[str, ...], str]:
    tokens = set(_pin_tokens(pin_name))
    target_refs = tuple(dict.fromkeys(r for r, _p, _a in targets))
    all_connected = tuple(dict.fromkeys([*via_refs, *target_refs]))

    # Priority: physical loads first (relay, LED, button, potentiometer).
    transistor_driven = any(_is_transistor(*parts_by_ref[ref]) for ref in via_refs)
    inverted = _driver_inverts(via_refs, parts_by_ref, by_pin)
    for t_ref, _t_pin, t_arch in targets:
        if t_arch == "relay-box":
            desc = f"relay {t_ref}" + (f" via {' -> '.join(via_refs)}" if via_refs else "")
            return ("relay", "OUTPUT", inverted, f"PIN_RELAY_{_sanitize_ident(t_ref)}", all_connected, desc)
        # Switched as a relay's coil is, and it clicks as one.
        if _is_solenoid(parts_by_ref[t_ref][0]):
            desc = f"solenoid {t_ref}" + (f" via {' -> '.join(via_refs)}" if via_refs else "")
            return ("relay", "OUTPUT", inverted, f"PIN_{_sanitize_ident(t_ref)}", all_connected, desc)

    for t_ref, t_pin, t_arch in targets:
        _part, fp = parts_by_ref[t_ref]
        if t_arch == "led-round" or (lit_low := _lit_low(_part)) is not None:
            led_pin_name = _pin_label(_part, fp, t_pin).upper()
            # An unnamed LED is anode-first, as the catalog's is; RK, GK and BK are the
            # three cathodes of a common-anode RGB one.
            at_cathode = led_pin_name in ("C", "CATHODE") or led_pin_name.endswith("K")
            if not led_pin_name:
                at_cathode = t_pin == "2"
            which = ""
            if t_arch != "led-round":
                at_cathode = bool(lit_low)
                which = f"_{_sanitize_ident(led_pin_name)}"  # Of several in one body, which one.
            # A pin on the cathode lights the LED by sinking its current, wherever the
            # resistor stands. Behind a transistor it is the transistor that sinks it.
            active_low = inverted if transistor_driven else at_cathode
            desc = f"LED {t_ref}" + (f" via {' -> '.join(via_refs)}" if via_refs else "")
            return ("led", "OUTPUT", active_low, f"PIN_LED_{_sanitize_ident(t_ref)}{which}", all_connected, desc)

    for t_ref, t_pin, t_arch in targets:
        if t_arch == "tactile-switch" or _is_panel_button(parts_by_ref[t_ref][0]):
            macro = f"PIN_BTN_{_sanitize_ident(t_ref)}"
            if t_arch != "tactile-switch" and len(parts_by_ref[t_ref][1].pins) > 2:
                macro += f"_{_sanitize_ident(_pin_label(*parts_by_ref[t_ref], t_pin))}"
            to_gnd = _pin_touches_ground(t_ref, t_pin, by_ref, by_pin=by_pin)
            if to_gnd:
                return ("button", "INPUT_PULLUP", True, macro, all_connected, f"button {t_ref} to GND")
            return ("button", "INPUT", False, macro, all_connected, f"button {t_ref}")

    for t_ref, _t_pin, t_arch in targets:
        if t_arch == "potentiometer":
            return ("analog", "ANALOG", False, f"PIN_POT_{_sanitize_ident(t_ref)}", all_connected, f"potentiometer {t_ref}")

    # Bus pins by name.
    if tokens & {"SDA", "SCL"}:
        label = "I2C"
        return ("bus-i2c", "BUS", False, f"PIN_{_sanitize_ident(net.name)}", all_connected, f"{label} ({pin_name})")

    if tokens & (_UART_RX_TOKENS | _UART_TX_TOKENS):
        return ("bus-uart", "BUS", False, f"PIN_{_sanitize_ident(net.name)}", all_connected, f"UART ({net.name})")

    if any(t_arch in _CONNECTOR_ARCHETYPES for _r, _p, t_arch in targets):
        macro = f"PIN_{_sanitize_ident(net.name or pin_name)}"
        # Nothing on the board says which way this line goes. It is left an input: a pin
        # driven LOW against a sensor's output is a short circuit through both.
        return ("header", "INPUT", False, macro, all_connected, f"header {', '.join(target_refs)}")

    macro = f"PIN_{_sanitize_ident(net.name or pin_name or code_pin)}"
    return ("gpio", "INPUT", False, macro, all_connected, net.name or pin_name)


def _who_is_there(
    targets: list[tuple[str, str, str]],
    parts_by_ref: dict[str, tuple[ComponentInstance | SchematicPart, Footprint]],
) -> str:
    """The parts a line goes to by the names on their pins: "U1 SDA (SSD1306 OLED)", or "U1 SDA, U3 SDA"
    where several share it. A part with no names on its pins is its reference, and a plain header
    is left to be called one: nothing, where there is only that."""
    told: dict[str, str] = {}
    for other, number, arch in targets:
        name = _pin_label(*parts_by_ref[other], number)
        if name and not name.isdigit():
            told.setdefault(f"{other} {name}", other)
        elif arch not in _CONNECTOR_ARCHETYPES:
            told.setdefault(other, other)
    if len(told) != 1:
        return ", ".join(told)
    ((said, other),) = told.items()
    value = parts_by_ref[other][0].value.strip()
    return f"{said} ({value})" if value else said


def detect_mcus(doc: PerfDocument, lookup: FootprintLookup) -> tuple[McuReport, ...]:
    """Detect all microcontrollers in ``doc`` and build their pin-map reports."""
    parts_by_ref: dict[str, tuple[ComponentInstance | SchematicPart, Footprint]] = {}
    for part in circuit_parts(doc):
        fp = lookup(part.footprint_id)
        if fp is not None:
            parts_by_ref[part.ref] = (part, fp)

    by_pin, by_ref = _build_net_index(doc)
    reports: list[McuReport] = []
    on_wires = answering(doc, lookup)

    for ref, (part, fp) in sorted(parts_by_ref.items()):
        spec = _classify_mcu(part, fp)
        if spec is None:
            continue

        programming = _check_programming(ref, spec, fp, part, parts_by_ref, by_pin, by_ref)
        used_macros: set[str] = set()
        mappings: list[PinMapping] = []
        wired: list[Wired] = []

        for pin in fp.pins:
            pname = _pin_label(part, fp, pin.number)
            mapped = _code_pin_for(spec, pname)
            if mapped is None:
                continue
            code_pin, py_pin = mapped
            nets = by_pin.get((ref, pin.number), [])
            signal_nets = [n for n in nets if not _is_power_or_ground_net(n)]
            if not signal_nets:
                continue
            net = signal_nets[0]
            targets, via_refs = _trace_pin(ref, pin.number, net, parts_by_ref, by_pin, by_ref)
            role, direction, active_low, base_macro, connected_refs, summary = _classify_pin(
                ref, pname, code_pin, net, targets, via_refs, parts_by_ref, by_pin, by_ref
            )
            if (
                spec.family == "esp32"
                and direction == "INPUT_PULLUP"
                and spec.uart == ("3", "1")
                and code_pin in ("34", "35", "36", "39")
            ):
                direction = "INPUT"
                summary += ", needs its own pull-up resistor (none inside this pin)"
            if role in ("gpio", "header") and targets and _UNNAMED_NET_RE.fullmatch(net.name.strip()):
                # Nobody named the net: the part's own pin says more than "N4" does.
                other, number, _arch = targets[0]
                summary = f"{other} {pin_label(other, number, parts_by_ref)}"
                base_macro = f"PIN_{_sanitize_ident(summary)}"
            if role in ("gpio", "header") and (said := _who_is_there(targets, parts_by_ref)):
                summary = said
            if _CORE_MACRO_RE.match(base_macro):
                base_macro = base_macro.replace("PIN_", "PIN_NET_", 1)
            macro, count = base_macro, 1
            while macro in used_macros:
                count += 1
                macro = f"{base_macro}_{count}"
            used_macros.add(macro)
            driven = any(_is_transistor(*parts_by_ref[v]) for v in via_refs)
            wired.append(Wired(
                macro, _reads_volts(spec, code_pin), tuple((other, number) for other, number, _arch in targets),
                _driver_inverts(via_refs, parts_by_ref, by_pin) if driven else None,
            ))
            mappings.append(
                PinMapping(
                    mcu_ref=ref,
                    pin_number=pin.number,
                    pin_name=pname,
                    code_pin=code_pin,
                    py_pin=py_pin,
                    macro_name=macro,
                    net_name=net.name,
                    role=role,
                    direction=direction,
                    active_low=active_low,
                    connected_refs=connected_refs,
                    summary=summary,
                )
            )

        tried = devices(wired, parts_by_ref, on_wires)
        mappings.sort(key=lambda m: _sort_pin_key(m.code_pin, m.pin_number))
        reports.append(
            McuReport(
                ref=ref,
                name=part.value.strip() or fp.name,
                family=spec.family,
                board_hint=spec.board_hint,
                supports_micropython=spec.supports_micropython,
                programming=programming,
                pins=tuple(mappings),
                devices=tuple(
                    device for device in tried
                    if (device.kind not in I2C_KINDS or _on_two_wire(spec, device, mappings))
                    # A strip is timed by the clock's cycles, and the rest have a library for it.
                    and (device.kind != "strip" or spec.family in ("avr-arduino", "attiny", "esp32"))
                    and (device.kind not in ON_SPI or _on_own_spi(spec, part, device, tried, mappings))
                ),
            )
        )

    return tuple(reports)


def programming_comment(report: McuReport) -> str:
    prog = report.programming
    if prog.interface == "usb-builtin":
        return "USB built-in"
    if prog.interface == "swd-pins":
        return "ST-Link on the board's own four SWD pins"
    if prog.interface == "uart-header":
        return f"UART/FTDI header ({', '.join(prog.header_refs)})"
    if prog.interface == "icsp-header":
        return f"ICSP/SPI header ({', '.join(prog.header_refs)})"
    return "No programming header detected (use socket or add ICSP/FTDI header)"


def generate_pins_header(report: McuReport, doc_name: str = "") -> str:
    """Generate a C/C++ ``pins.h`` header describing every wired GPIO pin."""
    title = sketch_comment(doc_name) or sketch_comment(report.name)
    lines = [
        "#pragma once",
        "// Generated by Perfboard Studio",
        f"// Board: {title}",
        f"// MCU: {report.ref} ({sketch_comment(report.name)}) — {sketch_comment(report.board_hint)}",
        f"// Programming: {programming_comment(report)}",
        "",
    ]
    if not report.pins:
        lines.append("// No wired GPIO pins detected.")
        lines.append("")
        return "\n".join(lines)

    for pin in report.pins:
        polarity = " [active LOW]" if pin.active_low else ""
        lines.append(
            f"#define {pin.macro_name:<20} {pin.code_pin:<4} "
            f"// {sketch_comment(f'{pin.pin_name} -> {pin.summary}{polarity}')}"
        )

    lines.extend(["", "inline void initBoardPins() {"])
    if any(pin.role in ("header", "gpio") for pin in report.pins):
        lines.append("  // The board does not say which way a header or module line goes, so those")
        lines.append("  // stay inputs. Make one an OUTPUT only once you know nothing else drives it.")
    for pin in report.pins:
        if pin.direction == "OUTPUT":
            off_state = "HIGH" if pin.active_low else "LOW"
            lines.append(f"  pinMode({pin.macro_name}, OUTPUT);")
            lines.append(f"  digitalWrite({pin.macro_name}, {off_state});")
        elif pin.direction == "INPUT_PULLUP":
            lines.append(f"  pinMode({pin.macro_name}, INPUT_PULLUP);")
        elif pin.direction == "INPUT":
            lines.append(f"  pinMode({pin.macro_name}, INPUT);")
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def generate_arduino_smoke_test(report: McuReport, doc_name: str = "") -> str:
    """Generate a runnable Arduino ``.ino`` hardware smoke-test sketch."""
    title = sketch_comment(doc_name) or sketch_comment(report.name)
    use_serial = report.family != "attiny"
    leds = [p for p in report.pins if p.role == "led"]
    relays = [p for p in report.pins if p.role == "relay"]
    buttons = [p for p in report.pins if p.role == "button"] if use_serial else []
    found = [d for d in report.devices if use_serial or d.kind in SILENT_KINDS]
    asked = {constant for device in found for constant in device.constants}
    analogs = [p for p in report.pins if p.role == "analog" and p.macro_name not in asked] if use_serial else []
    on_wires = any(device.kind in I2C_KINDS for device in found)

    lines = [
        "// Hardware Smoke Test — generated by Perfboard Studio",
        f"// Board: {title}",
        f"// MCU: {report.ref} ({sketch_comment(report.name)}) — {sketch_comment(report.board_hint)}",
        f"// Programming: {programming_comment(report)}",
    ]
    if use_serial:
        lines.append("// Every part is tried in turn. What it answers is in the Serial Monitor, at 115200 baud.")
    untried = [p for p in report.pins
               if p.macro_name not in asked and p.role in ("gpio", "header", "bus-spi", "bus-uart")]
    if untried:
        lines.append("// Not tried, as it takes a library or is off this board:")
        lines += [f"//   {p.macro_name} ({sketch_comment(p.summary)})" for p in untried]
    lines.append("")
    if on_wires:
        lines += ["#include <Wire.h>", ""]
    if any(device.kind in ON_SPI for device in found):
        lines += ["#include <SPI.h>", ""]
    for pin in report.pins:
        lines.append(
            f"const int {pin.macro_name:<20} = {pin.code_pin:<4}; // {sketch_comment(pin.summary)}"
        )
    remembered = [f"int was_{pin.macro_name} = -1;" for pin in buttons] + state_lines(found)
    if remembered:
        lines += ["", *remembered]
    for helper in dict.fromkeys(([WATCH_HELPER] if buttons else []) + helpers(found)):
        lines += ["", helper.rstrip("\n")]

    lines.extend(["", "void setup() {"])
    if use_serial:
        lines.append("  Serial.begin(115200);")
        lines.append(f'  Serial.println(F("Perfboard Studio smoke test: {_c_string(title)}"));')
    if on_wires:
        lines += [f"  {line}" for line in wire_lines(report, found)]
    for pin in report.pins:
        if pin.direction == "OUTPUT" and pin.role in ("led", "relay"):
            off_state = "HIGH" if pin.active_low else "LOW"
            lines.append(f"  pinMode({pin.macro_name}, OUTPUT);")
            lines.append(f"  digitalWrite({pin.macro_name}, {off_state});")
        elif pin.role == "button":
            lines.append(f"  pinMode({pin.macro_name}, {pin.direction});")
    lines += [f"  {line}" for line in setup_lines(found)]
    lines.append("}")
    lines.extend(["", "void loop() {"])

    for word, pins, on_ms, off_ms in (("LED", leds, 350, 150), ("RELAY", relays, 800, 400)):
        for pin in pins:
            on_s, off_s = ("LOW", "HIGH") if pin.active_low else ("HIGH", "LOW")
            if use_serial:
                lines.append(f'  Serial.println(F("{word} ON: {pin.macro_name}"));')
            lines.append(f"  digitalWrite({pin.macro_name}, {on_s});")
            lines.append(f"  delay({on_ms});")
            lines.append(f"  digitalWrite({pin.macro_name}, {off_s});")
            lines.append(f"  delay({off_ms});")
    for pin in analogs:
        lines.append(f'  Serial.print(F("{pin.macro_name}: "));')
        lines.append(f"  Serial.println(analogRead({pin.macro_name}));")
    lines += [f"  {line}".rstrip() for line in loop_lines(found, serial=use_serial)]

    watched = [
        f'watch({pin.macro_name}, was_{pin.macro_name}, F("BUTTON {pin.macro_name}"));' for pin in buttons
    ] + watch_lines(found)
    if watched:
        lines += [
            "",
            "  // Three seconds to press, turn and wave at things.",
            "  for (unsigned long began = millis(); millis() - began < 3000;) {",
            *(f"    {line}" for line in watched),
            "    delay(1);",
            "  }",
        ]
    elif not (leds or relays) or analogs or found:
        # A DHT is not ready to be asked again before two seconds.
        lines.append(f"  delay({2000 if any(one.kind == 'dht' for one in found) else 1000});")
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def wire_lines(report: McuReport, found: list[Device]) -> list[str]:
    """How the I2C wires are begun: an AVR has them on two pins and no others, and the rest are
    told which two."""
    sda, scl = next(one.constants for one in found if one.kind in I2C_KINDS)
    if report.family in ("esp32", "esp8266"):
        return [f"Wire.begin({sda}, {scl});"]
    if report.family == "rp2040":
        return ["#ifdef ARDUINO_ARCH_RP2040", f"Wire.setSDA({sda});", f"Wire.setSCL({scl});", "#endif", "Wire.begin();"]
    if report.family == "stm32":
        return [f"Wire.setSDA({sda});", f"Wire.setSCL({scl});", "Wire.begin();"]
    return ["Wire.begin();"]


def generate_micropython_pins(report: McuReport, doc_name: str = "") -> str:
    """Generate a runnable MicroPython ``pins.py`` module."""
    title = sketch_comment(doc_name) or sketch_comment(report.name)
    lines = [
        '"""Pin map and smoke test generated by Perfboard Studio."""',
        f"# Board: {title}",
        f"# MCU: {report.ref} ({sketch_comment(report.name)}) — {sketch_comment(report.board_hint)}",
        f"# Programming: {programming_comment(report)}",
        "",
        "import time",
        "from machine import ADC, Pin",
        "",
    ]
    for pin in report.pins:
        if pin.direction == "ANALOG":
            # The ESP8266 has one ADC, addressed by channel and not by pin.
            channel = pin.py_pin if report.family == "esp8266" else f"Pin({pin.py_pin})"
            lines.append(f"{pin.macro_name} = ADC({channel})  # {sketch_comment(pin.summary)}")
        elif pin.direction == "INPUT_PULLUP":
            lines.append(
                f"{pin.macro_name} = Pin({pin.py_pin}, Pin.IN, Pin.PULL_UP)  # {sketch_comment(pin.summary)}"
            )
        elif pin.direction == "INPUT":
            lines.append(f"{pin.macro_name} = Pin({pin.py_pin}, Pin.IN)  # {sketch_comment(pin.summary)}")
        elif pin.direction == "OUTPUT":
            init_val = 1 if pin.active_low else 0
            lines.append(
                f"{pin.macro_name} = Pin({pin.py_pin}, Pin.OUT, value={init_val})  # {sketch_comment(pin.summary)}"
            )
        else:
            lines.append(f"# {pin.macro_name}: GPIO {pin.py_pin} ({sketch_comment(pin.summary)})")

    leds = [p for p in report.pins if p.role == "led"]
    relays = [p for p in report.pins if p.role == "relay"]
    buttons = [p for p in report.pins if p.role == "button"]
    analogs = [p for p in report.pins if p.role == "analog"]

    lines.extend(["", "", "def smoke_test() -> None:", "    while True:"])
    for pin in leds:
        on_v, off_v = (0, 1) if pin.active_low else (1, 0)
        lines.append(f'        print("LED ON: {pin.macro_name}")')
        lines.append(f"        {pin.macro_name}.value({on_v})")
        lines.append("        time.sleep_ms(350)")
        lines.append(f"        {pin.macro_name}.value({off_v})")
        lines.append("        time.sleep_ms(150)")
    for pin in relays:
        on_v, off_v = (0, 1) if pin.active_low else (1, 0)
        lines.append(f'        print("RELAY ON: {pin.macro_name}")')
        lines.append(f"        {pin.macro_name}.value({on_v})")
        lines.append("        time.sleep_ms(800)")
        lines.append(f"        {pin.macro_name}.value({off_v})")
        lines.append("        time.sleep_ms(400)")
    for pin in buttons:
        pressed_v = 0 if pin.active_low else 1
        lines.append(f"        if {pin.macro_name}.value() == {pressed_v}:")
        lines.append(f'            print("BUTTON pressed: {pin.macro_name}")')
    for pin in analogs:
        lines.append(f'        print("{pin.macro_name}:", {pin.macro_name}.read_u16())')
    if not (leds or relays):
        lines.append("        time.sleep_ms(250)")
    lines.append("")
    return "\n".join(lines)


def pin_map_to_tsv(report: McuReport) -> str:
    """Return a tab-separated pin map table for clipboard copy or spreadsheets."""
    lines = ["Pin\tMCU Pin\tCode\tConstant\tNet\tDirection\tConnected"]
    for p in report.pins:
        lines.append(
            f"{p.pin_number}\t{p.pin_name}\t{p.code_pin}\t{p.macro_name}\t"
            f"{p.net_name}\t{p.direction}\t{p.summary}"
        )
    return "\n".join(lines) + "\n"


__all__ = [
    "McuFamily",
    "McuReport",
    "PinDirection",
    "PinMapping",
    "PinRoleKind",
    "ProgrammingInterface",
    "ProgrammingStatus",
    "detect_mcus",
    "generate_arduino_smoke_test",
    "generate_micropython_pins",
    "generate_pins_header",
    "pin_map_to_tsv",
    "sketch_stem",
]
