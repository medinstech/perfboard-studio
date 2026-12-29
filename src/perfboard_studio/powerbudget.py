"""What each supply on the board has to give, and what it has.

A board that works on the bench and not off a USB port, a regulator nobody can touch, a battery
flat by morning: each is a sum nobody did. This does it (:func:`power_budget`), one rail at a
time: who draws from it and how much, what feeds it and how much that can give, and what is left.

A figure comes from one of three places, and every line says which:

- **the simulation**, for the parts whose own physics settles it: a resistor, an LED, a relay, a
  motor;
- **a data sheet** (``_DRAWS``), for a chip or a module. The simulation has those in as something
  that behaves the same at its pins, and what it lets them draw is no measurement: an NE555 runs
  there on a tenth of what it takes;
- **the document**, where the builder wrote a net's current down.

What none of them knows is listed as unknown, and every sum it is part of is marked ``at_least``.
Nothing is guessed to fill a gap: a total that is short and says so is of use, and one that is
made up is not.

A regulator hands on what its output is asked for plus what it keeps for itself, so the battery's
line is the whole circuit's. Nothing here is written to the document, and the same document gives
the same answer.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Literal

from .catalog import USB_5V, catalog_part_of
from .connectivity import FootprintLookup
from .leadwiring import kind_of
from .model import (
    ComponentInstance,
    Net,
    NetId,
    PerfDocument,
    SchematicPart,
    names_a_negative_rail,
    pin_name_of,
    supply_kind,
)
from .simparts import ControlKind, PartModel, is_supply_name, linear_regulator
from .simsolver import Resistor
from .simulation import Drive, SimSettings, Simulation, Supply
from .supplyrange import WAYS_IN
from .system import circuit_parts, every_component

type _Part = ComponentInstance | SchematicPart
type Basis = Literal["simulated", "datasheet", "declared", "unknown"]
type GiverKind = Literal["battery", "connector", "usb", "regulator", "module-pin", "unfed"]
#: Why there is nothing to show: nothing feeds the circuit, or the solver found no answer.
type NoBudget = Literal["no-supply", "unsolved"]


@dataclass(frozen=True, slots=True)
class Draw:
    """What one part takes from a rail, in amperes. None is a figure nobody has."""

    ref: str
    typical: float | None
    #: The most it takes at once. None beside a known ``typical`` counts as that.
    peak: float | None
    basis: Basis
    #: Where the figure is from and what the part was doing, or why there is none.
    source: str
    #: It draws nothing now, and ``peak`` once something turns it on.
    off: bool = False
    #: The rail this part feeds with it, for a regulator or a board's own supply pin.
    feeds: str = ""
    #: Something on that rail is unknown.
    at_least: bool = False


@dataclass(frozen=True, slots=True)
class Rail:
    #: The net's name, and "USB" for the cable of a board that puts its 5 V on no net.
    net: str
    net_id: NetId | None
    volts: float | None
    #: The part it comes out of, and "" where nothing gives it.
    giver: str
    giver_kind: GiverKind
    #: The biggest first, and the unknown ones last.
    draws: tuple[Draw, ...]
    typical: float
    #: With everything on it at its most at the same moment.
    peak: float
    at_least: bool
    #: What the giver can give, and who says so. None where nobody does.
    limit: float | None
    limit_source: str
    #: ``limit`` less ``peak``: under nought it is asked for too much.
    left: float | None
    #: What the builder says runs in it (``Net.current_a``), which is what the wires are measured by.
    declared: float | None


@dataclass(frozen=True, slots=True)
class Heat:
    """What a regulator turns into heat, standing in still air with no heatsink."""

    ref: str
    watts: float
    peak_watts: float
    #: Inside the chip, in degrees, at ``watts`` and at ``peak_watts``. None where its sheet does
    #: not say how it cools without a heatsink.
    junction: float | None
    peak_junction: float | None
    limit: float | None
    source: str
    #: Past ``limit`` at its peak.
    too_hot: bool
    at_least: bool


@dataclass(frozen=True, slots=True)
class Life:
    """How long a battery lasts."""

    ref: str
    mah: float | None
    #: The capacity is written on the part, and not its type's usual one.
    stated: bool
    hours: float | None
    #: Something it feeds is unknown, or it is asked for more than its sheet has a figure for.
    at_most: bool
    source: str


@dataclass(frozen=True, slots=True)
class PowerBudget:
    rails: tuple[Rail, ...] = ()
    heats: tuple[Heat, ...] = ()
    lives: tuple[Life, ...] = ()
    reason: NoBudget | None = None


# ---------------------------------------------------------------------------
# What the data sheets say
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Row:
    #: In milliamperes. Two or more voltages where the sheet has them: (volts, typical, most).
    at: tuple[tuple[float, float | None, float | None], ...]
    source: str
    #: Its supply pin also carries what its outputs give, which the simulation knows.
    outputs: bool = False
    #: The figure is for when it is on, and the simulation says whether it is.
    switched: bool = False


def _row(typical: float | None, most: float | None, source: str, **more: bool) -> _Row:
    return _Row(((0.0, typical, most),), source, **more)


_ESP32 = _row(80, 379, "Espressif ESP32-WROOM-32: average 80 mA with Wi-Fi in use; "
                       "ESP32-WROOM-32E v2.1: 379 mA peak sending 802.11b")
_ESP8266 = _row(80, 170, "Espressif ESP8266EX v7: average 80 mA; 170 mA sending 802.11b")
_C3 = _row(82, 350, "Espressif ESP32-C3-MINI-1 v2.3: 82 mA receiving Wi-Fi; 350 mA peak sending 802.11b")
_OLED = _row(17.3, 28.9, "Univision UG-2864HSWEG01: 17.3 mA typical, 28.9 mA at its brighter setting")
_BME = _row(0.72, 1.12, "Bosch BMP280: during a pressure measurement; microamperes between them")

#: What a part draws, by catalog id, each with the sheet it was read in and what the part was doing.
#: A part whose sheet was not at hand, or does not say, is not here and comes out as unknown.
_DRAWS: Mapping[str, _Row] = {
    # Boards. What their pins give out is counted apart.
    "esp32-devkitc": _ESP32,
    "esp32-devkit-v1": _ESP32,
    "esp32-s3-devkitc-1": _row(95, 355, "Espressif ESP32-S3-WROOM-1 v1.8: 95 mA receiving Wi-Fi; "
                                        "355 mA peak sending 802.11b"),
    "esp32-c3-devkitm-1": _C3,
    "seeed-xiao-esp32c3": _C3,
    "esp32-cam": _row(180, 310, "Ai-Thinker ESP32-CAM at 5 V: 180 mA with the flash off, 310 mA with it at its brightest"),
    "nodemcu-devkit-1.0": _ESP8266,
    "wemos-d1-mini": _ESP8266,
    "esp-01": _ESP8266,
    "arduino-nano": _row(19, 19, "Arduino's store page: 19 mA for the board; a copy differs, typical"),
    "sparkfun-pro-mini": _row(9.2, 14, "Atmel ATmega328P at 16 MHz and 5 V: the chip alone, not the board's LED"),
    "sparkfun-pro-micro": _row(10, 15, "Atmel ATmega32U4 at 8 MHz and 5 V: the chip alone, and it runs at 16"),
    "raspberry-pi-pico": _row(86.5, 91.6, "Raspberry Pi Pico data sheet at 5 V: playing video from a card, "
                                          "the board that shows it included; 9 mA waiting on USB"),
    "blue-pill": _row(36, 50, "ST STM32F103x8 at 72 MHz with everything in it on: the chip alone"),
    "atmega328p": _row(9.2, 14, "Atmel ATmega328P: active at 16 MHz and 5 V"),
    "attiny85": _row(5, 8, "Atmel ATtiny85: active at 8 MHz and 5 V"),
    # Radios.
    "nrf24l01": _row(13.5, 13.5, "Nordic nRF24L01+: receiving at 2 Mbps; 11.3 mA sending at 0 dBm"),
    "hc-12": _row(16, 100, "HC-12 manual v1.18: 16 mA idle in FU3; 100 mA sending"),
    "gy-neo6mv2": _row(39, 67, "u-blox NEO-6: tracking at 3 V, and the most it takes; the module alone"),
    # Sensors.
    "hc-sr04": _row(15, 15, "HC-SR04 data sheet: working current"),
    "hc-sr501": _row(0.05, 0.05, "HC-SR501 data sheet: under 50 uA at rest"),
    "dht11": _row(1, 1.5, "Aosong DHT11: measuring"),
    "dht22": _row(1, 1.5, "Aosong AM2302: measuring"),
    "ds18b20": _row(1, 1.5, "Maxim DS18B20: converting; nothing to speak of between"),
    "lm35": _row(0.06, 0.06, "TI LM35: under 60 uA"),
    "tmp36": _row(0.05, 0.05, "Analog Devices TMP36: 50 uA at most"),
    "a3144": _row(4.4, 9, "Allegro A3144: output off"),
    "tsop38238": _row(0.35, 0.45, "Vishay TSOP382: at 3.3 V in the dark"),
    "sparkfun-acs712": _row(10, 13, "Allegro ACS712: at 5 V"),
    "gy-521": _row(3.9, 3.9, "InvenSense MPU-6050: gyroscope, accelerometer and DMP on; not the board's LED"),
    "adafruit-scd4x": _row(15, 205, "Sensirion SCD4x at 3.3 V: average of one measurement in 5 s, and its peak"),
    "adafruit-bh1750": _row(0.12, 0.19, "Rohm BH1750FVI: measuring"),
    "adafruit-sht31": _row(0.8, 0.8, "Sensirion SHT3x: measuring"),
    "adafruit-vl53l0x": _row(19, 40, "ST VL53L0X: ranging, and its peak with the laser on"),
    "adafruit-vl53l1x": _row(16, 18, "ST VL53L1X: average while ranging"),
    "adafruit-ccs811": _row(26, 26, "ams CCS811: while its heater is on"),
    "adafruit-lsm6ds3": _row(1.25, 1.25, "ST LSM6DS3: both sensors at full rate"),
    "adafruit-bno055": _row(12.3, 12.3, "Bosch BNO055: nine axes at 100 Hz"),
    "adafruit-ina219": _row(0.7, 1, "TI INA219: the chip"),
    "adafruit-ina219-stemma-qt": _row(0.7, 1, "TI INA219: the chip"),
    "adafruit-ads1115": _row(0.15, 0.2, "TI ADS1115: converting"),
    "ky-053-ads1115": _row(0.15, 0.2, "TI ADS1115: converting"),
    "sparkfun-hx711": _row(1.5, 1.5, "Avia HX711: under 1.5 mA; the load cell it feeds is not in it"),
    "adafruit-mcp4725": _row(0.21, 0.4, "Microchip MCP4725: output not loaded"),
    "rc522-module": _row(73.5, 119, "NXP MFRC522: digital, analog and transmitter supplies with the field on"),
    "gy-bmp280": _BME,
    "adafruit-bmp280": _BME,
    "adafruit-bmp280-stemma-qt": _BME,
    # Displays.
    "ssd1306-i2c-gnd-vcc": _OLED,
    "ssd1306-i2c-vcc-gnd": _OLED,
    "lcd-1602-i2c": _row(30, 30, "Waveshare's page for the module: about 30 mA with its light on; "
                                 "modules with a stronger light take more, typical"),
    "lcd-1602": _row(1.5, 4, "Xiamen Ocular GDM1602K: the display without its light", outputs=True),
    "max7219-matrix": _row(None, 330, "Maxim MAX7219: every LED on at 40 mA a segment"),
    "max7219-matrix-4": _row(None, 1320, "Maxim MAX7219, four of them: every LED on at 40 mA a segment"),
    # A module of relays: Songle's coil, 70 ohm at 5 V, once for each.
    "relay-module-1ch": _row(None, 71.4, "Songle SRD-05VDC-SL-C: its coil at 5 V", switched=True),
    "relay-module-2ch": _row(None, 142.8, "Songle SRD-05VDC-SL-C: both coils at 5 V", switched=True),
    "relay-module-4ch": _row(None, 285.6, "Songle SRD-05VDC-SL-C: four coils at 5 V", switched=True),
    "dfplayer-mini": _row(20, None, "DFPlayer Mini data sheet: standing by; playing depends on the speaker"),
    # Chips: what they keep for themselves, and their outputs' current comes on top.
    "ne555": _Row(((5, 3, 6), (15, 10, 12)), "TI NE555: no load, output low", outputs=True),
    "ne556": _row(6, 12, "TI NE556 at 5 V: no load, outputs low", outputs=True),
    "tlc555": _row(0.18, 0.35, "TI TLC555 at 5 V", outputs=True),
    "lm358": _row(0.6, 1.6, "TI LM358B: both amplifiers", outputs=True),
    "lm324": _row(1.4, 3, "TI LM324: four amplifiers at 30 V", outputs=True),
    "lm393": _row(0.4, 1, "TI LM393-N", outputs=True),
    "lm339": _row(0.8, 2, "TI LM339-N", outputs=True),
    "lm311": _row(5.1, 7.5, "TI LM311 at +-15 V", outputs=True),
    "tl071": _row(1.4, 2.5, "TI TL071 at +-15 V", outputs=True),
    "tl072": _row(2.8, 5, "TI TL072 at +-15 V: both amplifiers", outputs=True),
    "tl074": _row(5.6, 10, "TI TL074 at +-15 V: four amplifiers", outputs=True),
    "tl081": _row(1.4, 2.5, "TI TL081 at +-15 V", outputs=True),
    "tl082": _row(2.8, 5, "TI TL082 at +-15 V: both amplifiers", outputs=True),
    "ne5532": _row(6, 16, "TI NE5532: both amplifiers", outputs=True),
    "lm741": _row(1.7, 2.8, "TI LM741 at +-15 V", outputs=True),
    "lm386": _row(4, 8, "TI LM386 at 6 V: no signal; loud, it takes what its speaker does", outputs=True),
    "mcp3008": _row(0.43, 0.55, "Microchip MCP3008: converting at 5 V"),
    "mcp23017": _row(1, 1, "Microchip MCP23017: 1 mA at most", outputs=True),
    "pcf8574": _row(0.04, 0.1, "TI PCF8574: at 100 kHz", outputs=True),
}

#: A chip under another maker's letters, or with its package's after it: what its value starts with.
_SAME_AS: tuple[tuple[str, str], ...] = (
    (r"(?:NE|LM|SE|SA|NA)555", "ne555"), (r"(?:TLC|LMC|ICM7)555", "tlc555"), (r"(?:NE|LM)556", "ne556"),
    (r"LM[23]?[59]?(?:358|2904|258)", "lm358"), (r"LM[23]24", "lm324"), (r"LM[23]93", "lm393"),
    (r"LM[23]39", "lm339"), (r"LM[23]11", "lm311"), (r"TL07([124])", "tl07"), (r"TL08([12])", "tl08"),
    (r"NE5532", "ne5532"), (r"(?:LM|UA)741", "lm741"), (r"LM386", "lm386"), (r"MCP3008", "mcp3008"),
    (r"MCP23017", "mcp23017"), (r"PCF8574", "pcf8574"), (r"ATMEGA328", "atmega328p"), (r"ATTINY85", "attiny85"),
)
#: A controller board, which a schematic calls by its name alone.
_BOARDS: tuple[tuple[str, str], ...] = (
    (r"(?:ARDUINO)?NANO(?:V?3(?:\.\d)?)?$", "arduino-nano"),
    (r"(?:ARDUINO)?PROMINI", "sparkfun-pro-mini"),
    (r"(?:ARDUINO)?PROMICRO", "sparkfun-pro-micro"),
    (r"(?:RASPBERRYPI|RPI)?PICO$", "raspberry-pi-pico"),
    (r"(?:WEMOS|LOLIN)?D1MINI", "wemos-d1-mini"),
    (r"NODEMCU", "nodemcu-devkit-1.0"),
    (r"(?:AITHINKER)?ESP32CAM", "esp32-cam"),
    (r"ESP01", "esp-01"),
    (r"BLUEPILL|STM32BLUEPILL", "blue-pill"),
    (r"ESP32(?:DEVKIT|WROOM)", "esp32-devkitc"),
)
#: CMOS logic standing still takes microamperes, and what it switches is in the run.
_CMOS = re.compile(r"(?:SN|CD|HCF|HEF|MC1|M)?(?:74(?:HC|HCT|AC|ACT|LVC|AHC)\d|4[05]\d\d(?!\d))")

#: The families whose current the run settles by itself. The rest are chips and modules.
_OF_ITSELF: frozenset[str] = frozenset({
    "resistor", "capacitor", "inductor", "potentiometer", "diode", "bridge", "zener", "led", "transistor",
    "mosfet", "jfet", "reference", "optocoupler", "switch", "relay", "solenoid", "buzzer", "fuse",
    "light-sensor", "thermistor", "motor",
})
#: And those that only hand on what goes through them: the part to name is the one behind.
_HANDS_ON: frozenset[str] = frozenset({
    "resistor", "diode", "fuse", "switch", "transistor", "mosfet", "inductor", "jfet", "zener",
})
_LOADS: frozenset[str] = frozenset({"led", "relay", "motor", "solenoid", "buzzer"})

#: The boards that take a cable from a computer only through an adapter.
_NO_USB: frozenset[str] = frozenset({"sparkfun-pro-mini"})
#: What a board's own supply pin can give, in amperes.
_PIN_GIVES: Mapping[tuple[str, str], tuple[float, str]] = {
    ("arduino-nano", "3V3"): (0.05, "Arduino Nano pinout: 50 mA from its 3.3 V pin"),
    ("raspberry-pi-pico", "3V3"): (0.3, "Raspberry Pi Pico data sheet: under 300 mA from its 3V3 pin"),
}
#: A computer's USB port, by the USB 2.0 standard.
_USB_AMPS = 0.5
_USB_SAYS = "a USB 2.0 port; a charger gives what is printed on it"

#: How a regulator cools with nothing bolted to it: what its type starts with, the package, degrees
#: a watt from its junction to still air, and the hottest it may get.
_COOLING: tuple[tuple[str, str, float, float, str], ...] = (
    (r"(?:[A-Z]{1,3})?78L", "to92", 200, 150, "onsemi MC78L00A, TO-92: 200 C/W"),
    (r"(?:[A-Z]{1,3})?78M?\d", "to220", 65, 150, "onsemi MC7800, TO-220 with no heatsink: 65 C/W"),
    (r"(?:[A-Z]{1,3})?79M?\d", "to220", 65, 150, "onsemi MC7900, TO-220 with no heatsink: 65 C/W"),
    (r"LM[123]17", "to220", 65, 150, "onsemi LM317, TO-220 with no heatsink: 65 C/W"),
    (r"LM[123]37", "to220", 65, 125, "onsemi LM337, TO-220 with no heatsink: 65 C/W"),
    (r"LD1117", "to220", 50, 125, "ST LD1117, TO-220: 50 C/W"),
    (r"MCP1700", "to92", 92, 125, "Microchip MCP1700, TO-92: 92 C/W"),
    (r"MCP1702", "to92", 131.9, 125, "Microchip MCP1702, TO-92: 131.9 C/W"),
)

#: What a battery holds, in milliampere-hours, by the current it is asked for in milliamperes.
_NINE_VOLT = ((10.0, 600.0), (25.0, 560.0), (50.0, 440.0))
_NINE_VOLT_SAYS = "Energizer 522, alkaline 9 V, down to 4.8 V"
_ROUND_AA = ((25.0, 2950.0), (100.0, 2570.0), (250.0, 2000.0), (500.0, 1560.0))
_ROUND_AA_SAYS = "Energizer E91, alkaline AA, down to 0.8 V a cell"
_COIN = ((0.19, 240.0),)
_COIN_SAYS = "Energizer CR2032, at 0.19 mA down to 2 V"

_AMPS = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(M?)A(?![A-Z0-9])", re.IGNORECASE)
_AMP_HOURS = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(M?)AH(?![A-Z])", re.IGNORECASE)


def stated_amps(value: str) -> float | None:
    """The current a supply has written on it: "12V 2A" gives 2 A."""
    match = _AMPS.search(value)
    return None if match is None else _number(match[1]) * (1e-3 if match[2] else 1.0)


def stated_mah(value: str) -> float | None:
    """The capacity a battery has written on it: "LiPo 3.7V 2000mAh" holds 2000."""
    match = _AMP_HOURS.search(value)
    return None if match is None else _number(match[1]) * (1.0 if match[2] else 1000.0)


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def _on_a_curve(points: Sequence[tuple[float, float]], x: float) -> float:
    """Between two points of a sheet a straight line, and past its ends the end."""
    if x <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in pairwise(points):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


def _amps(row: _Row, volts: float) -> tuple[float | None, float | None]:
    def one(k: int) -> float | None:
        points = [(point[0], amps) for point in row.at if (amps := point[k]) is not None]
        return _on_a_curve(points, volts) / 1000 if points else None

    return one(1), one(2)


def _text(part: _Part) -> str:
    return re.sub(r"[\s\-_]+", "", part.value.upper())


def _is_fed_at(name: str) -> bool:
    """Whether a pin of this name is where a part takes its power: "VCC", "+5V", "3V3"."""
    kind = supply_kind(name)
    return kind == "positive" or (kind is None and is_supply_name(name) and not names_a_negative_rail(name))


def _known(part: _Part) -> str:
    """A part's catalog id, for a board under its plain name too."""
    if found := kind_of(part):
        return found
    return next((known for pattern, known in _BOARDS if re.match(pattern, _text(part))), "")


def _row_of(part: _Part) -> _Row | None:
    row = _DRAWS.get(_known(part))
    if row is not None:
        return row
    text = _text(part)
    for pattern, known in _SAME_AS:
        if match := re.match(pattern, text):
            return _DRAWS.get(known + (match[1] if match.lastindex else ""))
    return None


# ---------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------

#: How long the circuit is run, in seconds, how much of that is left for it to get going, and the
#: moment a peak is averaged over: what a regulator or a battery sees, not an edge.
_RUN, _GETS_GOING, _MOMENT = 3.0, 1.0, 0.01
#: The same with a pin held up or down, to see what it turns on.
_HELD = 0.2
_PINS_HELD = ", with the pin that turns it on held there"
#: And with what a hand or the weather does to it done: long enough for a timer to answer.
_WORKED_FOR = 0.5
_WORKED_SAYS = ", with its button pressed or its sensor at the other end"
_WORKED: frozenset[ControlKind] = frozenset({
    "button", "contact", "touch", "key", "clap", "light", "temperature", "motion", "magnet", "reflection",
    "moisture", "loudness", "throw",
})
#: The most steps a run is given. Counted and not timed, so that every machine stops at the same.
_MOST_STEPS = 60_000
#: Less than this is what the solver lets through, and no draw.
_NOTHING = 1e-6

type _Pin = tuple[str, str]


@dataclass(slots=True)
class _Metered:
    """What went into each part at each of its nodes: on average, and in every moment."""

    mean: dict[_Pin, float] = field(default_factory=dict)
    #: What was done to the circuit to see it, for ``Draw.source``.
    why: str = ""
    moments: list[dict[_Pin, float]] = field(default_factory=list)
    #: Each node's voltage, averaged over what ``mean`` is.
    volts: list[float] = field(default_factory=list)


def _meter(run: Simulation, seconds: float, skip: float) -> _Metered:
    run.watch_currents = True
    steps = 0

    def keep_going() -> bool:
        nonlocal steps
        steps += 1
        return steps * (1 if run.chips else 8) < _MOST_STEPS

    found = _Metered()
    charge: dict[_Pin, float] = {}
    level = [0.0] * len(run.volts)
    covered = 0.0
    start = run.time
    count = round(seconds / _MOMENT)
    for k in range(1, count + 1):
        before = run.time
        whole = run.advance(start + k * _MOMENT, keep_going)
        length = run.time - before
        if run.lost or length <= 0:
            break
        amps = run.pin_amps()
        found.moments.append(amps)
        if before - start >= skip - _MOMENT / 2 or not whole or k == count:
            for pin, value in amps.items():
                charge[pin] = charge.get(pin, 0.0) + value * length
            level = [was + v * length for was, v in zip(level, run.volts, strict=True)]
            covered += length
        if not whole:
            break
    if covered > 0:
        found.mean = {pin: value / covered for pin, value in charge.items()}
        found.volts = [value / covered for value in level]
    return found


# ---------------------------------------------------------------------------
# The sum
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _Rail:
    node: int
    net: Net | None
    name: str
    giver: str
    kind: GiverKind
    volts: float
    limit: float | None = None
    limit_source: str = ""
    draws: list[Draw] = field(default_factory=list)
    #: The rails fed from this one: that rail, by whom, what it keeps for itself in amperes, and what
    #: it takes in for each ampere it gives: 1 for a linear regulator, None where the run says.
    feeds: list[tuple[_Rail, str, float, bool]] = field(default_factory=list)
    alternating: Supply | None = None


class _Sum:
    def __init__(
        self, doc: PerfDocument, lookup: FootprintLookup, run: Simulation, metered: _Metered,
        held: Sequence[_Metered], ambient: float,
    ) -> None:
        self.doc, self.run, self.metered, self.held, self.ambient = doc, run, metered, held, ambient
        self.parts = {part.ref: part for part in circuit_parts(doc)}
        self.names: dict[str, dict[str, str]] = {}
        for part in self.parts.values():
            footprint = lookup(part.footprint_id)
            if footprint is not None:
                self.names[part.ref] = {
                    pin.number: (pin_name_of(part, pin) or "").strip().upper() for pin in footprint.pins}
        self.packages = {
            part.ref: footprint.body.archetype for part in self.parts.values()
            if (footprint := lookup(part.footprint_id)) is not None}
        self.nets: dict[int, Net] = {}
        for net in doc.nets:
            for pin in net.nodes:
                node = run.node_of(pin.component_ref, pin.pin)
                if node and (node not in self.nets or net.net_class == "power" != self.nets[node].net_class):
                    self.nets[node] = net
        #: The parts on each node, with the pin the run has the current of.
        self.at: dict[int, list[_Pin]] = {}
        for ref, names in self.names.items():
            for number in names:
                node = run.node_of(ref, number)
                if node is not None:
                    self.at.setdefault(node, []).append((ref, number))
        self.minus = {0, *(supply.minus for supply in run.supplies)}
        self.root: dict[int, int] = {}
        self.rails: dict[int, _Rail] = {}
        self.heats: list[Heat] = []
        self.counted: set[str] = set()
        #: What each board with a regulator of its own runs on, beside what its pins give.
        self.boards: dict[str, Draw] = {}
        self.board_on: dict[str, _Rail] = {}

    # -- what is one rail --------------------------------------------------

    def find(self, node: int) -> int:
        while node in self.root:
            node = self.root[node]
        return node

    def volts(self, node: int) -> float:
        return self.metered.volts[node] if node < len(self.metered.volts) else 0.0

    def join_through(self) -> None:
        """A rail goes on behind a fuse, a closed switch, a choke, a meter's shunt, and the diode
        there for whoever connects the supply the wrong way round."""
        fed = {node for ref, model in self.run.models.items() if model.kind == "regulator" for node in model.power[:1]}
        for ref, names in self.names.items():
            for number, name in names.items():
                node = self.run.node_of(ref, number)
                if node and _is_fed_at(name):
                    fed.add(node)
        models = self.run.models.values()
        # And what is behind a fuse from there is fed from in front of it.
        for _ in range(4):
            for model in models:
                for a, b in self._ways_on(model, fed):
                    if fed & {a, b}:
                        fed |= {a, b} - self.minus
        for _ in range(4):
            for model in models:
                for a, b in self._ways_on(model, fed):
                    one, two = self.find(a), self.find(b)
                    if one == two or {one, two} & self.minus or (one in self.rails) == (two in self.rails):
                        continue
                    if two in self.rails:
                        one, two = two, one
                    self.root[two] = one

    def _ways_on(self, model: PartModel, fed: set[int]) -> Iterator[tuple[int, int]]:
        if model.shunt is not None:
            yield model.shunt
        if model.kind in ("fuse", "switch"):
            for element in model.elements:
                if (len(element.nodes) == 2 and (not isinstance(element, Resistor) or 1 / element.g < 100)
                        and abs(self.volts(element.nodes[0]) - self.volts(element.nodes[1])) < 0.3):
                    yield element.nodes[0], element.nodes[1]
        elif model.kind == "inductor" and len(model.elements[0].nodes) == 2:
            yield model.elements[0].nodes[0], model.elements[0].nodes[1]
        elif model.kind == "diode" and model.elements and len(model.elements[0].nodes) == 2:
            anode, cathode = model.elements[0].nodes
            if cathode in fed and self.volts(anode) - self.volts(cathode) > 0.05:
                yield anode, cathode

    def rail(self, node: int, giver: str, kind: GiverKind, volts: float | None = None) -> _Rail:
        net = self.nets.get(node)
        name = net.name if net is not None else "USB" if kind == "usb" else f"{giver}"
        made = _Rail(node, net, name, giver, kind, self.volts(node) if volts is None else volts)
        self.rails[node] = made
        return made

    # -- who gives ---------------------------------------------------------

    def name_of(self, ref: str, node: int) -> str:
        return next((name for number, name in self.names.get(ref, {}).items()
                     if self.run.node_of(ref, number) == node), "")

    def board_at(self, supply: Supply) -> str:
        """The board whose own supply pin a net is fed from, where the run took it to be."""
        if supply.id.startswith("usb:"):
            return supply.id.removeprefix("usb:")
        if not supply.id.startswith("net:"):
            return ""
        for ref, number in self.at.get(supply.plus, ()):
            part = self.parts[ref]
            if _known(part) in WAYS_IN or dict(part.pin_roles).get(number) == "power-out":
                return ref
        return ""

    def find_givers(self) -> None:
        on_a_board: list[tuple[str, _Rail]] = []
        for supply in self.run.supplies:
            board = self.board_at(supply)
            across = supply.volts
            if board:
                part = self.parts[board]
                name = self.name_of(board, supply.plus)
                from_usb = abs(supply.volts) > 4.5 and (
                    supply.id.startswith("usb:") or name in ("+5V", "5V", "VBUS", USB_5V.get(_known(part))))
                made = self.rail(supply.plus, board, "usb" if from_usb else "module-pin", across)
                if from_usb:
                    made.limit, made.limit_source = _USB_AMPS, _USB_SAYS
                else:
                    pin = "3V3" if name in ("3V3", "3.3V", "+3V3", "3V3(OUT)") else name
                    made.limit, made.limit_source = _PIN_GIVES.get((_known(part), pin), (None, ""))
                on_a_board.append((board, made))
                continue
            source = self.parts.get(supply.label)
            if source is None:
                made = self.rail(supply.plus, "", "unfed", across)
            else:
                said = _text(source)
                kind: GiverKind = (
                    "usb" if "USB" in said else "battery" if source.symbol == "battery"
                    or re.search(r"BAT|CELL|HOLDER|CR20\d\d|18650|LIPO|LIION", said) else "connector")
                made = self.rail(supply.plus, source.ref, kind, across)
                written = stated_amps(source.value)
                if written is not None:
                    made.limit, made.limit_source = written, f"written on {source.ref}: {source.value}"
                elif kind == "usb":
                    made.limit, made.limit_source = _USB_AMPS, _USB_SAYS
            made.alternating = supply if supply.hz else None
        made_by: list[tuple[str, PartModel, _Rail]] = []
        for ref, model in self.run.models.items():
            if model.kind not in ("regulator", "microcontroller") or not model.drives:
                continue
            out = model.drives[0]
            if out in self.rails:
                continue
            made = self.rail(out, ref, "regulator" if model.kind == "regulator" else "module-pin")
            made_by.append((ref, model, made))
        self.join_through()
        for ref, model, made in made_by:
            if model.kind == "microcontroller":
                on_a_board.append((ref, made))
                continue
            linear = linear_regulator(self.parts[ref].value, self.packages.get(ref, ""))
            if linear is not None:
                made.limit, made.limit_source = linear[0], f"{self.parts[ref].value}: what it is made for"
            self.taken_at(model.power[0]).feeds.append(
                (made, ref, linear[1] if linear is not None else 0.0, linear is not None))
            self.counted.add(ref)
        for board in dict.fromkeys(ref for ref, _ in on_a_board):
            self._feed_board(board, [made for ref, made in on_a_board if ref == board])
        for ref, part in self.parts.items():
            if ref in self.boards or _known(part) not in WAYS_IN or _known(part) in _NO_USB:
                continue
            fed = any(_is_fed_at(name) and (node := self.run.node_of(ref, number)) is not None
                      and self.find(node) in self.rails for number, name in self.names.get(ref, {}).items())
            if not fed:
                # Nothing on the sheet feeds it, so it is plugged into a computer.
                self._feed_board(ref, [])

    def taken_at(self, node: int) -> _Rail:
        """The rail a part takes its power from at ``node``, made where there is none yet: what comes
        out of a rectifier, or a net nothing feeds."""
        found = self.rails.get(self.find(node))
        if found is not None:
            return found
        gives = min(
            ((self.metered.mean.get(pin, 0.0), pin[0]) for pin in self.at.get(node, ())), default=(0.0, ""))
        fed = abs(self.volts(node)) > 0.5 and gives[0] < -_NOTHING
        return self.rail(node, gives[1] if fed else "", "connector" if fed else "unfed")

    def _feed_board(self, ref: str, own: list[_Rail]) -> None:
        """Where a board with its own regulator takes what it runs on: a supply on one of its ways
        in, or its USB."""
        part = self.parts[ref]
        ways = {name for name, _, _ in WAYS_IN.get(_known(part), ())} | {"VIN", "RAW", "VSYS"}
        into = next(
            (rail for number, name in self.names[ref].items() if name in ways
             and (node := self.run.node_of(ref, number)) is not None
             and (rail := self.rails.get(self.find(node))) is not None and rail not in own), None)
        if into is None:
            into = next((rail for rail in own if rail.kind == "usb"), None)
        if into is None:
            into = _Rail(-1, None, "USB", ref, "usb", 5.0, _USB_AMPS, _USB_SAYS)
            self.rails[-1 - len(self.rails)] = into
        for rail in own:
            if rail is not into:
                rail.kind = "module-pin"
                if rail.limit_source == _USB_SAYS:
                    rail.limit, rail.limit_source = None, ""
                # Its regulator is a linear one, or near enough: a Pico's gives more than it takes.
                into.feeds.append((rail, ref, 0.0, True))
        own_draw = self._from_sheet(part, _row_of(part), into.volts, 0.0, 0.0)
        into.draws.append(own_draw)
        self.boards[ref] = own_draw
        self.board_on[ref] = into
        self.counted.add(ref)

    # -- who takes ---------------------------------------------------------

    def _from_sheet(self, part: _Part, row: _Row | None, volts: float, typical: float, peak: float) -> Draw:
        if row is None:
            return Draw(part.ref, None, None, "unknown", "no figure for it at hand")
        usual, most = _amps(row, abs(volts))
        if row.switched:
            assert most is not None
            on = typical > most * 0.2
            return Draw(part.ref, typical if on else 0.0, max(peak, most), "datasheet", row.source, off=not on)
        if row.outputs:
            usual = None if usual is None else usual + typical
            most = None if most is None else most + peak
        return Draw(part.ref, usual, most, "datasheet", row.source)

    def drawn(self, ref: str, rail: _Rail, metered: _Metered | None = None) -> tuple[float, float]:
        """What the run has a part take from a rail, on average and in its worst moment."""
        read = metered or self.metered
        sign = -1.0 if rail.volts < 0 else 1.0
        pins = [number for number in self.names.get(ref, ())
                if (node := self.run.node_of(ref, number)) is not None and self.find(node) == rail.node]

        def of(amps: Mapping[_Pin, float]) -> float:
            return sign * sum(amps.get((ref, pin), 0.0) for pin in pins)

        return max(of(read.mean), 0.0), max((of(moment) for moment in read.moments), default=0.0)

    def behind(self, ref: str, node: int, read: _Metered) -> str:
        """The LED, the relay or the motor that what ``ref`` takes at ``node`` goes to."""
        amps = max(read.moments, key=lambda moment: sum(
            abs(moment.get(pin, 0.0)) for pin in self.at.get(node, ()) if pin[0] == ref), default={})
        first, seen = ref, {ref}
        for _ in range(6):
            model = self.run.models.get(ref)
            if model is None or model.kind in _LOADS:
                return ref if model is not None else first
            if model.kind not in _HANDS_ON:
                return first
            out = min(((amps.get((ref, number), 0.0), number) for number in self.names[ref]), default=(0.0, ""))
            on = self.run.node_of(ref, out[1])
            if on is None or on in self.minus or out[0] >= 0:
                return first
            takers = [pin for pin in self.at.get(on, ()) if pin[0] not in seen and amps.get(pin, 0.0) > -out[0] * 0.9]
            if len(takers) != 1:
                return first
            ref = takers[0][0]
            seen.add(ref)
        return first

    def take(self) -> None:
        for ref, part in self.parts.items():
            if ref in self.counted or any(rail.giver == ref for rail in self.rails.values()):
                continue
            names = self.names.get(ref, {})
            row = _row_of(part)
            model = self.run.models.get(ref)
            known = catalog_part_of(part.footprint_id, part.value)
            feeds = [node for number, name in names.items()
                     if _is_fed_at(name) and (node := self.run.node_of(ref, number))]
            feeds = [node for node in feeds if self.find(node) in self.rails] or feeds
            if row is not None and feeds:
                rail = self.taken_at(feeds[0])
                rail.draws.append(self._from_sheet(part, row, rail.volts, *self.drawn(ref, rail)))
                # What an amplifier on two supplies takes from the one it gives back to the other.
                below = next((other for number in names if (node := self.run.node_of(ref, number)) is not None
                              and (other := self.rails.get(self.find(node))) is not None and other.volts < 0), None)
                if row.outputs and below is not None and below is not rail:
                    below.draws.append(self._from_sheet(part, row, rail.volts, *self.drawn(ref, below)))
                continue
            if row is None and model is not None and (
                    model.kind in _OF_ITSELF or (_CMOS.match(_text(part)) and model.kind != "display")):
                self._take_measured(ref)
                continue
            if model is None and known is None and not feeds and not self._is_a_plug(ref):
                continue
            touched = [node for number in names if (node := self.run.node_of(ref, number))
                       and self.find(node) in self.rails]
            if not feeds and not touched:
                continue
            if self._is_a_plug(ref):
                self._take_plug(part, touched)
            elif model is None or model.kind != "connector":
                rail = self.taken_at((feeds or touched)[0])
                rail.draws.append(Draw(ref, None, None, "unknown", "no figure for it at hand"))
        self._take_from_pins()

    def _is_a_plug(self, ref: str) -> bool:
        part = self.parts[ref]
        known = catalog_part_of(part.footprint_id, part.value)
        archetype = self.packages.get(ref, "")
        plain = archetype in ("pin-header", "box-header", "wire-to-board", "screw-terminal", "screw-terminal-vertical")
        return plain and (known is None or known.category in ("connector", "power")) and _row_of(part) is None

    def _take_plug(self, part: _Part, touched: Sequence[int]) -> None:
        """A plug power goes out by: whatever is on its other end is nobody's to know here, unless a
        cable joins it to another board of the same document."""
        ours = {component.ref for component in every_component(self.doc)
                for cable in self.doc.cables if component.id in (cable.a.connector, cable.b.connector)}
        grounded = any(self.run.node_of(part.ref, number) in self.minus for number in self.names[part.ref])
        if part.ref in ours or not grounded or not touched:
            return
        rail = self.rails[self.find(touched[0])]
        net = self.nets.get(touched[0])
        said = net.current_a if net is not None else None
        if said is not None:
            rail.draws.append(Draw(part.ref, said, said, "declared", f"written on {net.name if net else ''}"))
        else:
            rail.draws.append(Draw(part.ref, None, None, "unknown", "what is plugged in there is not on the sheet"))

    def _take_measured(self, ref: str) -> None:
        for rail in list(self.rails.values()):
            if rail.alternating is not None or self._inside(ref, rail):
                continue
            typical, peak = self.drawn(ref, rail)
            read = self.metered
            for held in self.held:
                more = self.drawn(ref, rail, held)[1]
                if more > max(peak * 1.05, 1e-4):
                    peak, read = more, held
            if max(typical, peak) < _NOTHING or self.run.models[ref].kind == "capacitor":
                continue
            node = next(node for number in self.names[ref]
                        if (node := self.run.node_of(ref, number)) is not None and self.find(node) == rail.node)
            self._add_measured(rail, self.behind(ref, node, read), typical, peak, read.why)

    def _inside(self, ref: str, rail: _Rail) -> bool:
        """Whether a part has the rail on both its sides, or brings it in: a fuse, a feeding diode."""
        nodes = {self.find(node) for number in self.names[ref] if (node := self.run.node_of(ref, number)) is not None}
        return nodes == {rail.node}

    def _add_measured(self, rail: _Rail, ref: str, typical: float, peak: float, why: str) -> None:
        typical = typical if typical >= _NOTHING else 0.0
        off = typical < 1e-5 and peak >= 1e-4
        if not off and peak < _NOTHING:
            return
        source = "in the simulation" + why
        same = next((k for k, draw in enumerate(rail.draws) if draw.ref == ref and draw.basis == "simulated"), None)
        if same is not None:
            was = rail.draws[same]
            assert was.typical is not None and was.peak is not None
            typical, peak, off = typical + was.typical, peak + was.peak, off and was.off
            source = was.source if len(was.source) > len(source) else source
            rail.draws[same] = Draw(ref, typical, peak, "simulated", source, off)
        else:
            rail.draws.append(Draw(ref, 0.0 if off else typical, peak, "simulated", source, off))

    def _take_from_pins(self) -> None:
        """What a chip's pins give comes in by its supply: a line for each thing they turn on, beside
        the chip's own."""
        for chip in self.run.programmable + self.run.stand_ins:
            supply = self.run.node_of(chip.ref, chip.pins.supply or "")
            rail = self.rails.get(self.find(supply)) if supply is not None else None
            rail = rail or self.board_on.get(chip.ref)
            if rail is None:
                continue
            for number in self.names[chip.ref]:
                node = self.run.node_of(chip.ref, number)
                if node is None or node in self.minus or self.find(node) in self.rails:
                    continue
                pin = (chip.ref, number)
                if chip.ref in self.run.chips:
                    reads: Sequence[_Metered] = (self.metered,)
                else:
                    reads = [held for held in self.held if held.why == _PINS_HELD] or [self.metered]
                typical = max(-self.metered.mean.get(pin, 0.0), 0.0)
                worst, read = max(
                    ((max((-moment.get(pin, 0.0) for moment in read.moments), default=0.0), k)
                     for k, read in enumerate(reads)), default=(0.0, 0))
                if max(typical, worst) < 1e-4:
                    continue
                takers = [at for at in self.at.get(node, ()) if at[0] != chip.ref and at[0] in self.run.models]
                amps = max(reads[read].moments, key=lambda moment: -moment.get(pin, 0.0))
                taker = max(takers, key=lambda at: amps.get(at, 0.0), default=None)
                if taker is not None:
                    self._add_measured(rail, self.behind(taker[0], node, reads[read]), typical, worst,
                                       reads[read].why)

    # -- adding up ---------------------------------------------------------

    def total(self, rail: _Rail) -> tuple[float, float, bool]:
        typical = sum(draw.typical or 0.0 for draw in rail.draws)
        peak = sum(draw.peak if draw.peak is not None else draw.typical or 0.0 for draw in rail.draws)
        return typical, peak, any(draw.typical is None or draw.peak is None or draw.at_least for draw in rail.draws)

    def close(self, rail: _Rail, done: dict[int, Rail]) -> Rail:
        if id(rail) in done:
            return done[id(rail)]
        for fed, ref, keeps, linear in rail.feeds:
            behind = self.close(fed, done)
            if linear:
                typical, peak = self._given_by(ref, fed, behind)
                typical, peak = typical + keeps, peak + keeps
                own = f"what it gives {behind.net}" + (f" and {keeps * 1000:.3g} mA of its own" if keeps >= 1e-5 else "")
                rail.draws.append(Draw(ref, typical, peak, "simulated" if all(
                    draw.basis == "simulated" for draw in behind.draws) else "datasheet", own, feeds=behind.net,
                    at_least=behind.at_least))
            else:
                # What the run knows of its load, and no more than that.
                typical, peak = self.drawn(ref, rail)
                rail.draws.append(Draw(
                    ref, typical, peak, "simulated", "in the simulation", feeds=behind.net,
                    at_least=behind.at_least or any(draw.basis != "simulated" for draw in behind.draws)))
            if linear:
                self._heat(ref, rail, fed, behind, keeps)
        if rail.alternating is not None:
            amps = self.run.supply_amps(rail.alternating.id)
            loose = any(draw.typical is None for other in self.rails.values() for draw in other.draws)
            taker = next((at[0] for at in self.at.get(rail.node, ()) if at[0] != rail.giver), rail.giver)
            rail.draws = [Draw(taker, amps, amps, "simulated", "in the simulation, averaged", at_least=loose)]
        typical, peak, at_least = self.total(rail)
        nets = [net for node, net in self.nets.items() if self.find(node) == rail.node]
        done[id(rail)] = made = Rail(
            net=rail.name, net_id=rail.net.id if rail.net is not None else None,
            volts=None if rail.kind == "unfed" and abs(rail.volts) < 0.5 else rail.volts,
            giver=rail.giver, giver_kind=rail.kind,
            draws=tuple(sorted(rail.draws, key=lambda draw: (
                draw.typical is None and draw.peak is None, -(draw.peak or draw.typical or 0.0), draw.ref))),
            typical=typical, peak=peak, at_least=at_least, limit=rail.limit, limit_source=rail.limit_source,
            left=None if rail.limit is None else rail.limit - peak,
            declared=max((net.current_a for net in nets if net.current_a is not None), default=None),
        )
        return made

    def _given_by(self, ref: str, fed: _Rail, behind: Rail) -> tuple[float, float]:
        """What a rail's own giver gives it, less what comes in by another way: a second supply over
        a diode, or a diode across the regulator."""
        sign = -1.0 if fed.volts < 0 else 1.0
        other = sum(
            max(-sign * self.metered.mean.get((name, number), 0.0), 0.0)
            for node, pins in self.at.items() if self.find(node) == fed.node for name, number in pins
            if name != ref and name in self.run.models and self.run.models[name].kind in _HANDS_ON
            and not self._inside(name, fed))
        return max(behind.typical - other, 0.0), max(behind.peak - other, 0.0)

    def _heat(self, ref: str, into: _Rail, out: _Rail, gives: Rail, keeps: float) -> None:
        part = self.parts[ref]
        if ref in self.boards:
            self._heat_of_a_board(ref, into, out, gives)
            return
        vin, vout = abs(into.volts), abs(out.volts)
        if vin <= vout:
            return
        if self.run.models.get(ref) is not None and self.run.models[ref].kind == "regulator":
            # What it stands on: behind its feeding diode, and as far as a weak supply holds up.
            vin = abs(self.volts(self.run.models[ref].power[0])) or vin
        typical, peak = self._given_by(ref, out, gives)
        watts = max(vin - vout, 0.0) * typical + vin * keeps
        most = max(vin - vout, 0.0) * peak + vin * keeps
        text, package = _text(part), self.packages.get(ref, "")
        cooled = next((row for row in _COOLING if re.match(row[0], text) and row[1] == package), None)
        if cooled is None:
            self.heats.append(Heat(ref, watts, most, None, None, None,
                                   "no figure for how it cools without a heatsink", False, gives.at_least))
            return
        _, _, per_watt, limit, source = cooled
        junction, worst = self.ambient + watts * per_watt, self.ambient + most * per_watt
        self.heats.append(Heat(ref, watts, most, junction, worst, limit, source, worst > limit, gives.at_least))

    def _heat_of_a_board(self, ref: str, into: _Rail, out: _Rail, gives: Rail) -> None:
        """A board's regulator carries the board as well. How it cools is the board's copper, which no
        sheet gives a figure for; a Pico's switches, and what that loses is not worth a line."""
        if _known(self.parts[ref]) == "raspberry-pi-pico":
            return
        own = self.boards[ref]
        same = next((heat for heat in self.heats if heat.ref == ref), None)
        typical, peak = gives.typical, gives.peak
        if same is None:
            typical, peak = typical + (own.typical or 0.0), peak + (own.peak or own.typical or 0.0)
        else:
            self.heats.remove(same)
        drop = abs(into.volts) - abs(out.volts)
        self.heats.append(Heat(
            ref, drop * typical + (same.watts if same else 0.0), drop * peak + (same.peak_watts if same else 0.0),
            None, None, None, "no figure for how it cools", False,
            gives.at_least or own.typical is None or (same is not None and same.at_least)))

    def life(self, rail: Rail) -> Life:
        value = self.parts[rail.giver].value
        text = _text(self.parts[rail.giver])
        amps = rail.typical * 1000
        written = stated_mah(value)
        curve: Sequence[tuple[float, float]] = ()
        source = "its capacity is not written on it, and differs from one to the next"
        if written is not None:
            source = f"written on {rail.giver}: {value}"
        elif re.search(r"NI-?MH|NI-?CD|RECHARG|LI-?PO|LI-?ION|18650|14500|21700", text):
            pass
        elif "CR2032" in text:
            curve, source = _COIN, _COIN_SAYS
        elif re.search(r"(?<!A)AA(?!A)", text):
            curve, source = _ROUND_AA, _ROUND_AA_SAYS
        elif re.fullmatch(r"(?:PP3|6LR61|6F22|BATTERY|BAT|ALKALINE)?9V(?:OLT)?S?(?:BATTERY|BAT|PP3|BLOCK|CLIP|ALKALINE)?", text):
            curve, source = _NINE_VOLT, _NINE_VOLT_SAYS
        mah = written if written is not None else _on_a_curve(curve, amps) if curve else None
        beyond = bool(curve) and amps > curve[-1][0] * 1.05
        return Life(rail.giver, mah, written is not None, mah / amps if mah and amps > 1e-3 else None,
                    rail.at_least or beyond, source)


def _as_found(doc: PerfDocument, lookup: FootprintLookup, run: Simulation | None) -> Simulation:
    """The circuit from the moment it is switched on, set as ``run`` is: a budget is not taken from
    the middle of a run somebody is watching, and leaves that one where it was. With none, a switch
    in the supply is closed."""
    if run is not None:
        made = Simulation(doc, lookup, wiring=run.wiring, window=1.0, programs=run.programs)
        made.restore(run.settings())
        return made
    made = Simulation(doc, lookup, window=1.0)
    plus = {supply.plus for supply in made.supplies}
    for control in made.controls:
        model = made.models.get(control.ref)
        if control.kind == "contact" and not control.by and not control.which and model is not None:
            nodes = {node for element in model.elements for node in element.nodes}
            if nodes & plus and 0 not in nodes:
                made.set_control(control.key, 1.0)
    return made


def _held(doc: PerfDocument, lookup: FootprintLookup, found: Simulation) -> list[_Metered]:
    """What there is to turn on, turned on: every pin of a chip with no program in it held high at
    once, and then low, and every button pressed and every sensor at the one end of what it senses,
    and at the other. A knob is left where it is: turned to its end, many a circuit burns an LED."""
    bare = {chip.ref for chip in (*found.programmable, *found.stand_ins)} - set(found.chips)
    pins = [pin.id for pin in found.drive_pins if pin.ref in bare]
    set_by_hand = found.settings()
    settings = SimSettings(set_by_hand.supplies, set_by_hand.controls,
                           {key: drive for key, drive in set_by_hand.drives.items() if key not in pins})
    made = []
    for level in ("high", "low") if pins else ():
        run = Simulation(doc, lookup, wiring=found.wiring, window=1.0, programs=found.programs)
        run.restore(settings)
        for pin in pins:
            volts = found.drive(pin).volts
            run.set_drive(pin, Drive("high" if level == "high" else "low", volts))
        metered = _meter(run, _HELD, 0.0)
        metered.why = _PINS_HELD
        if not run.lost and metered.moments:
            made.append(metered)
    turned = [control for control in found.controls if control.kind in _WORKED]
    for end in (1.0, 0.0):
        moved = [control for control in turned if control.value != end]
        if not moved:
            continue
        run = Simulation(doc, lookup, wiring=found.wiring, window=1.0, programs=found.programs)
        run.restore(set_by_hand)
        for control in moved:
            run.set_control(control.key, end)
        metered = _meter(run, _WORKED_FOR, 0.0)
        metered.why = _WORKED_SAYS
        if not run.lost and metered.moments:
            made.append(metered)
    return made


def power_budget(
    doc: PerfDocument, lookup: FootprintLookup, *, run: Simulation | None = None, ambient: float = 25.0,
) -> PowerBudget:
    """What each rail of the circuit has to give. ``run`` is the one on the screen: its programs, its
    switches and its supplies are taken over, and it is neither advanced nor changed."""
    found = _as_found(doc, lookup, run)
    if not found.supplies and not found.nodes:
        return PowerBudget(reason="no-supply")
    metered = _meter(found, _RUN, _GETS_GOING)
    if found.lost or not metered.volts:
        return PowerBudget(reason="unsolved")
    adding = _Sum(doc, lookup, found, metered, _held(doc, lookup, found), ambient)
    adding.find_givers()
    if not adding.rails or (found.supplies and not any(supply.on for supply in found.supplies)):
        return PowerBudget(reason="no-supply")
    adding.take()
    done: dict[int, Rail] = {}
    rails = [adding.close(rail, done) for rail in list(adding.rails.values())]
    order: Mapping[GiverKind, int] = {
        "battery": 0, "connector": 1, "usb": 2, "regulator": 3, "module-pin": 4, "unfed": 5}
    shown = sorted((rail for rail in rails if rail.draws or rail.giver_kind != "unfed"),
                   key=lambda rail: (order[rail.giver_kind], -abs(rail.volts or 0.0), rail.net))
    return PowerBudget(
        tuple(shown), tuple(sorted(adding.heats, key=lambda heat: (-heat.peak_watts, heat.ref))),
        tuple(adding.life(rail) for rail in shown if rail.giver_kind == "battery"),
    )


#: Every sheet a figure is quoted from, as ``source`` says it: for whoever shows them in another
#: language.
SOURCES: tuple[str, ...] = tuple(dict.fromkeys((
    *(row.source for row in _DRAWS.values()), *(row[4] for row in _COOLING),
    _NINE_VOLT_SAYS, _ROUND_AA_SAYS, _COIN_SAYS, _USB_SAYS, *(says for _, says in _PIN_GIVES.values()),
)))


__all__ = [
    "SOURCES", "Basis", "Draw", "GiverKind", "Heat", "Life", "NoBudget", "PowerBudget", "Rail", "power_budget",
    "stated_amps", "stated_mah",
]
