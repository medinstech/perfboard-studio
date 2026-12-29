"""Real parts by the name on the bag: a package, what its leads are called, what it is.

THE GAP THIS CLOSES. The library is sixty-one PACKAGES, and a package is not a part: a TO-92
is a BC547 or a 2N7000 or a 78L05, and which leg is the base -- the one fact that decides
whether the board works -- is a fact about the part, not the package. Since parts learned
to carry their own pin names and symbol, every one of them could be described properly,
but only by somebody who already knew the pinout and typed it in, part by part. The first
real board laid out with this tool had its BC547s, its P-FET and its CAN breakout described
that way in a script; the next person to want a BC547 would have had to look it all up
again.

So this is a list of the parts a perfboard is actually built from, each one already
described: the package it comes in, what its datasheet calls each lead, the symbol it is
drawn as, the value it goes on the bill as, and the letter its reference takes.

WHAT IT IS NOT: a library the document depends on. Choosing ``bc547`` places an ordinary
component -- footprint ``to92``, value ``BC547``, pin names ``C B E``, symbol ``npn`` --
exactly as if all of that had been typed in. Nothing in the document refers back to this
file, so a board opens the same on a machine whose catalog has never heard of the part, and
an entry corrected here never silently changes a board already drawn. That is the same
argument that made a custom footprint an id carrying its own parameters rather than an
entry in a user library (``footprints.GENERATED_ID_GRAMMAR``).

HOW MUCH TO TRUST AN ENTRY. Every pinout is a datasheet's, and ``source`` says whose.
Pins 1-2-3 of a TO-92 are left to right with the flat face towards you and the legs down;
of a TO-220, left to right looking at the printed face with the tab behind -- the order the
footprints number them in, and KiCad's. A module's dimensions are measured from a drawing
(``source``), and anything that varies between suppliers or could not be measured -- a
clone's board, the height of what is on it -- is said in ``check``, which the interface
shows beside the part. A part whose pinout differs between makers is not in here at all,
or is in once per pinout with the order in its name: the two OLEDs, the RGB LEDs.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from .insteadof import instead_of
from .ledcolour import LED_COLOUR_WORDS, led_colour
from .model import (
    ComponentInstance,
    Footprint,
    PartSymbol,
    PerfDocument,
    PinNames,
    PinRole,
    PinRoles,
)
from .system import references_in_use

#: What a part is, for grouping a list of them. Engine text; the interface translates the
#: group headings itself.
CatalogCategory = Literal[
    "transistor",
    "mosfet",
    "regulator",
    "power",
    "diode",
    "led",
    "protection",
    "passive",
    "sensor",
    "display",
    "ic",
    "switch",
    "relay",
    "connector",
    "sound",
    "module",
]

#: The order the groups are shown in: the things a board is mostly made of first.
CATEGORY_ORDER: tuple[CatalogCategory, ...] = (
    "transistor",
    "mosfet",
    "regulator",
    # Beside the regulators: how the supply gets onto the board in the first place, which a
    # first circuit drawn from nothing has no other way to find.
    "power",
    "diode",
    "led",
    "protection",
    "passive",
    "sensor",
    "display",
    "ic",
    "switch",
    "relay",
    "connector",
    "sound",
    "module",
)


@dataclass(frozen=True, slots=True)
class CatalogPart:
    """One real part, described completely enough to place."""

    #: Lower-case, stable: what an agent and a test ask for (``bc547``).
    id: str
    #: What is printed on it, and what a person searches for.
    name: str
    category: CatalogCategory
    #: A registry id or a generated one (``mod-...``, ``c-disc-...``); either way the
    #: document stores it and nothing else from here.
    footprint_id: str
    #: One line: what it is and the numbers that choose it.
    summary: str
    pin_names: PinNames = ()
    symbol: PartSymbol | None = None
    #: What each lead DOES, for the functional symbol an IC or module is drawn as on the
    #: sheet: supplies on top, grounds at the bottom, inputs left, outputs right. Pin
    #: number -> role, in pin order. A part has a role for every pin or none at all --
    #: empty is "not verified", and the sheet draws the numbered box it always did.
    #: Filled from ``PIN_ROLES`` below, one table so a batch reads in one place.
    pin_roles: PinRoles = ()
    #: What goes on the bill. Empty means the name.
    value: str = ""
    #: The reference letter, when the package's own would be wrong -- a 7805 is a TO-220
    #: and it is not a transistor. Empty means the package's.
    ref_prefix: str = ""
    #: Where the pinout and any measurement come from.
    source: str = ""
    #: What to check on the part in hand, when something about it varies. Shown to the user.
    check: str = ""
    #: Words somebody looks for it by that its name and summary do not say: "stepper" for
    #: the chip a 28BYJ-48 hangs off. Searched, never shown.
    aliases: tuple[str, ...] = ()

    @property
    def placed_value(self) -> str:
        return self.value or self.name

    @property
    def reference_prefix(self) -> str:
        """The letter its reference takes: its own, or its kind's."""
        return self.ref_prefix or _PREFIX_BY_CATEGORY.get(self.category, "U")


#: A category's reference letter, where the package's would be wrong or there is none.
_PREFIX_BY_CATEGORY: dict[str, str] = {
    "transistor": "Q",
    "mosfet": "Q",
    "diode": "D",
    "led": "D",
    "protection": "F",
    "power": "J",
    "relay": "K",
    "connector": "J",
    "sound": "BZ",
}


def free_reference(document: PerfDocument, prefix: str, *, unwired: bool = False) -> str:
    """The first unused reference with this prefix, across every board, the design and
    the cables -- a reference is unique across all of them (``commands.assert_ref_free``).

    ``unwired`` passes over the ones a net still names as well. A part deleted from the board
    leaves its wires to whatever takes its place, which is right for a part somebody puts there
    and wrong for one that brings wires of its own."""
    used = references_in_use(document)
    if unwired:
        used |= {node.component_ref for net in document.nets for node in net.nodes}
    index = 1
    while f"{prefix}{index}" in used:
        index += 1
    return f"{prefix}{index}"


#: What every module on a cable says last (``guide.plugs_in_on_a_cable``): its header's
#: order is the one documented, and the names are what count.
_CABLED_CHECK = (
    "Match each lead to the name printed beside the module's pins, not to its place: "
    "sellers' boards are not all wired in the same order."
)

_RELAYS_CHECK = (
    "A relay switches on when its IN is pulled LOW. Leave the jumper between VCC and JD-VCC (or RY-VCC) in, "
    "or its relays get no power. Each relay that is on takes about 70 mA: more than two are too much for "
    "the small regulator on a controller that runs from a battery or an adapter, so give them 5 V of their "
    "own there. What the relays switch goes to the module's own screw terminals. " + _CABLED_CHECK
)

#: The wire-to-board headers (``footprints.WIRE_TO_BOARD_FAMILIES``): JST XH, whose 2.50 mm
#: goes into a 0.1 in board's holes up to ``pins_on_the_grid`` pins, and the Molex KK 254 a
#: KF2510 is a copy of, on the grid's own pitch.
_XH_SUMMARY_TOP = "A 2.50 mm wire-to-board header for a crimped JST XH plug, from above. On a 2.54 mm board it goes in up to 4 pins"
_XH_SUMMARY_SIDE = "A 2.50 mm wire-to-board header for a crimped JST XH plug, from the side. On a 2.54 mm board it goes in up to 4 pins"
_XH_CHECK = "Its pins are 2.50 mm apart and the holes 2.54: press it in square and solder the two end pins first. The plug goes in one way round, so turned half round its first wire lands on the last pin."
_KK_SUMMARY = "A 2.54 mm wire-to-board header for a crimped Molex KK 254 or KF2510 plug, from above"
_KK_CHECK = "KF2510 headers are KK 254 clones and take the same plugs. The plug goes in one way round, so turned half round its first wire lands on the last pin."
_ON_THE_GRID = (
    "its 0.64 mm posts go into 1.0 mm holes 2.54 mm apart up to 4 pins "
    "(footprints.pins_on_the_grid)"
)
_SOCKET_SUMMARY = (
    "A 2.54 mm female header strip, 8.5 mm tall, that a module's pins or a jumper's plug go into"
)
_RA_HEADER_SUMMARY = (
    "A 2.54 mm right-angle pin header: its pins lie flat and point off the board, so a "
    "cable's plug goes on from the side. It belongs on an edge"
)
_RA_SOCKET_SUMMARY = (
    "A 2.54 mm right-angle female header: its openings face off the board, so a module or a "
    "plug goes in from the side. It belongs on an edge"
)
_STRIP_WORDS = ("female header", "pin socket", "dişi header", "dişi pin", "soket", "connector",
                "konnektör")
_RA_WORDS = ("right angle", "90 degree", "90°", "angled", "yatay", "açılı", "connector",
             "konnektör")


def _kicad_strip(kind: str, pins: int, way: str) -> str:
    """Where a strip's numbers come from: KiCad 10's own footprint for it."""
    return (
        f"KiCad 10 Connector_Pin{kind}_2.54mm:Pin{kind}_1x{pins:02d}_P2.54mm_{way} and its model"
    )


_XH_WORDS = ("JST", "XH", "JST-XH", "XH2.54", "XH2.5", "wire-to-board", "connector",
             "konnektör", "JST konnektör")
_KK_WORDS = ("Molex", "KK", "KK254", "KK 254", "KF2510", "2510", "wire-to-board",
             "connector", "konnektör")


# SparkFun's Arduino Pro Mini 328, its silkscreen read off its Eagle board, the FTDI end
# up: TXO down to 9 on one row, RAW down to 10 on the other (printed as bare numbers,
# named here D2 ... D13 as the Nano's are).
_PRO_MINI_LEFT = ("TXO", "RXI", "RST", "GND", "D2", "D3", "D4", "D5", "D6", "D7", "D8", "D9")
_PRO_MINI_RIGHT = ("RAW", "GND", "RST", "VCC", "A3", "A2", "A1", "A0", "D13", "D12", "D11", "D10")
# SparkFun's Pro Micro, read off its Eagle board the same way, the USB end up. SparkFun prints
# the bare numbers; the I2C and SPI functions are added as the Nano's names carry them, and
# the numbers are the Arduino Leonardo core's: D14, D15 and D16 are MISO, SCK and MOSI, which
# is not the order of the pins.
_PRO_MICRO_LEFT = ("TXO", "RXI", "GND", "GND", "D2/SDA", "D3/SCL", "D4", "D5", "D6", "D7",
                   "D8", "D9")
_PRO_MICRO_RIGHT = ("RAW", "GND", "RST", "VCC", "A3", "A2", "A1", "A0", "D15/SCK", "D14/MISO",
                    "D16/MOSI", "D10")

# Adafruit's TCA9548A I2C multiplexer, its silkscreen read off its Eagle board, the VIN end
# up: the controller's side (VIN, bus, reset, address) and channels 0 and 1 down one row,
# channels 7 down to 2 down the other.
_TCA9548A_LEFT = ("VIN", "GND", "SDA", "SCL", "RST", "A0", "A1", "A2",
                  "SD0", "SC0", "SD1", "SC1")
_TCA9548A_RIGHT = ("SC7", "SD7", "SC6", "SD6", "SC5", "SD5", "SC4", "SD4",
                   "SC3", "SD3", "SC2", "SD2")

# Adafruit's ADS1115 (and ADS1015) breakout in its STEMMA QT revision, its silkscreen read off
# its Eagle board, the VIN end up: the I2C header down one row (VIN, GND, SCL, SDA, ADDR,
# ALRT), the analog one down the other. The board prints A+ and A- for the chip's supply pins
# behind their ferrite beads, which are named here as the nets are, AVDD and AGND.
_ADS1115_LEFT = ("VIN", "GND", "SCL", "SDA", "ADDR", "ALRT")
_ADS1115_RIGHT = ("AVDD", "A3", "A2", "A1", "A0", "AGND")


def _legs(*names: str) -> PinNames:
    """Pin names in pin order: ``_legs("C", "B", "E")`` is 1=C, 2=B, 3=E."""
    return tuple((str(index + 1), name) for index, name in enumerate(names))


def _two_columns(left: tuple[str, ...], right: tuple[str, ...]) -> PinNames:
    """A module's names, from its two columns read top to bottom, in the numbering
    ``footprints.module_footprint`` gives a 2 x N module: row by row, left then right."""
    if len(left) != len(right):
        raise ValueError("both columns of a module have the same number of pins")
    pairs: list[tuple[str, str]] = []
    for row, (lhs, rhs) in enumerate(zip(left, right, strict=True)):
        pairs.append((str(2 * row + 1), lhs))
        pairs.append((str(2 * row + 2), rhs))
    return tuple(pairs)


_TO92_ORDER = "TO-92 legs 1-2-3 left to right, flat face towards you, legs down"
_TO220_ORDER = "TO-220 legs 1-2-3 left to right, printed face towards you, tab behind"
_PMOS_CHECK = ("The tab is the drain. As a high-side switch: source to the supply. As "
               "reverse-polarity protection: drain to the input, source to the load.")
_CHECK_LEGS = "Check the legs against the datasheet of the part you have before soldering."
_BRIDGE_WORDS = ("bridge rectifier", "diode bridge", "rectifier bridge", "AC to DC",
                 "köprü diyot", "köprü doğrultucu", "diyot köprüsü", "整流桥", "桥堆", "桥式整流器")
#: KiCad's TO-126, its three legs in three holes, and a 3 A rectifier's DO-201AD.
_TO126 = "box-3x1-p1-r1-8x3.25x14-o0x-0.38"
_DO201 = "axial-5h-9.5x5.3-pol"
_THICK_LEADS = (
    "Its leads are 1.3 mm thick and do not go through a 1 mm hole: drill two holes out."
)
_DIODE = _legs("K", "A")  # pin 1 is the banded end: the registry's and KiCad's convention
#: Four two-input gates and six inverters, as TI names a 74HC's pins.
_QUAD_GATE = _legs("1A", "1B", "1Y", "2A", "2B", "2Y", "GND",
                   "3Y", "3A", "3B", "4Y", "4A", "4B", "VCC")
_HEX_INVERTER = _legs("1A", "1Y", "2A", "2Y", "3A", "3Y", "GND",
                      "4Y", "4A", "5Y", "5A", "6Y", "6A", "VCC")
#: The 4000 series' quad gate is pinned differently from the 74HC's: its second and fourth
#: outputs are on the inside, pins 4 and 11.
_QUAD_GATE_4000 = _legs("1A", "1B", "1Y", "2Y", "2A", "2B", "VSS",
                        "3A", "3B", "3Y", "4Y", "4A", "4B", "VDD")
_CD4000_NAMES = (
    "TI's letters A to M renamed gate by gate: 1 and 2 drive 3, 5 and 6 drive 4, 8 and 9 "
    "drive 10, 12 and 13 drive 11"
)
_UNUSED_INPUTS = (
    "Tie every unused input to the supply or to ground: a CMOS input left open picks up "
    "noise, draws current and switches at random."
)
_LED_CHECK = (
    "The longer leg is the anode; the flat on the rim is on the cathode's side. It needs a "
    "resistor in series: about 330 ohm from 5 V."
)
_RGB_CHECK = (
    "Makers do not agree where green and blue go, so before soldering touch a 3 V coin cell "
    "across the longest leg and each of the others (+ to the longest on a common anode, - "
    "on a common cathode) and see which colour lights. Each colour needs its own resistor. "
    "The legs leave the lens 1.27 mm apart: fan them out to the four holes."
)

# -- modules --------------------------------------------------------------------------
#
# Each is laid out as it is usually drawn: its two pin columns running DOWN the board, the
# USB end or the antenna at the top, pin 1 at the top left. Positions and board outlines
# are KiCad's own footprint for the module (Module.pretty, RF_Module.pretty) except where a
# source says otherwise; names are KiCad's symbol for it, with its overbar markup dropped.
# The seat is a female header (8.5 mm): a devkit is fitted so it can come out again.

_DEVKITC_LEFT = (
    "3V3", "EN", "VP", "VN", "IO34", "IO35", "IO32", "IO33", "IO25", "IO26",
    "IO27", "IO14", "IO12", "GND", "IO13", "D2", "D3", "CMD", "5V",
)  # fmt: skip
_DEVKITC_RIGHT = (
    "GND", "IO23", "IO22", "TX", "RX", "IO21", "GND", "IO19", "IO18", "IO5",
    "IO17", "IO16", "IO4", "IO0", "IO2", "IO15", "D1", "D0", "CLK",
)  # fmt: skip
# The 30-pin ESP32 DevKit V1 as its silkscreen names the pins, the antenna end up: EN down
# to VIN on one row, D23 down to 3V3 on the other -- the order every clone keeps.
_DEVKIT_V1_LEFT = ("EN", "VP", "VN", "D34", "D35", "D32", "D33", "D25", "D26", "D27", "D14", "D12", "D13", "GND", "VIN")
_DEVKIT_V1_RIGHT = ("D23", "D22", "TX0", "RX0", "D21", "D19", "D18", "D5", "TX2", "RX2", "D4", "D2", "D15", "GND", "3V3")
_NANO_LEFT = (
    "D1/TX", "D0/RX", "RESET", "GND", "D2", "D3", "D4", "D5", "D6", "D7",
    "D8", "D9", "D10", "D11", "D12",
)  # fmt: skip
_NANO_RIGHT = (
    "VIN", "GND", "RESET", "+5V", "A7", "A6", "A5", "A4", "A3", "A2",
    "A1", "A0", "AREF", "3V3", "D13",
)  # fmt: skip
_PICO_LEFT = (
    "GP0", "GP1", "GND", "GP2", "GP3", "GP4", "GP5", "GND", "GP6", "GP7",
    "GP8", "GP9", "GND", "GP10", "GP11", "GP12", "GP13", "GND", "GP14", "GP15",
)  # fmt: skip
_PICO_RIGHT = (
    "VBUS", "VSYS", "GND", "3V3_EN", "3V3", "ADC_VREF", "GP28", "AGND", "GP27", "GP26",
    "RUN", "GP22", "GND", "GP21", "GP20", "GP19", "GP18", "GND", "GP17", "GP16",
)  # fmt: skip
# The Blue Pill with its USB socket at the top, by STM32-base's two header tables and photograph. The
# board leaves the port's P out of a pin's name and prints G, 3.3, R and VB for the last four here.
_BLUE_PILL_LEFT = (
    "PB12", "PB13", "PB14", "PB15", "PA8", "PA9", "PA10", "PA11", "PA12", "PA15",
    "PB3", "PB4", "PB5", "PB6", "PB7", "PB8", "PB9", "5V", "GND", "3V3",
)
_BLUE_PILL_RIGHT = (
    "GND", "GND", "3V3", "RST", "PB11", "PB10", "PB1", "PB0", "PA7", "PA6",
    "PA5", "PA4", "PA3", "PA2", "PA1", "PA0", "PC15", "PC14", "PC13", "VB",
)
_D1_MINI_LEFT = ("RST", "A0", "D0", "SCK/D5", "MISO/D6", "MOSI/D7", "CS/D8", "3V3")
_D1_MINI_RIGHT = ("TX", "RX", "SCL/D1", "SDA/D2", "D3", "D4", "GND", "5V")
# The NodeMCU DevKit 1.0, as its silkscreen and its schematic's IO CONN sheet name the
# pins, the antenna end up: A0 down to VIN on one row, D0 down to 3V3 on the other.
_NODEMCU_LEFT = ("A0", "RSV", "RSV", "SD3", "SD2", "SD1", "CMD", "SD0", "CLK", "GND", "3V3", "EN", "RST", "GND", "VIN")
_NODEMCU_RIGHT = ("D0", "D1", "D2", "D3", "D4", "3V3", "GND", "D5", "D6", "D7", "D8", "RX", "TX", "GND", "3V3")
_C3_DEVKITM_LEFT = (
    "GND", "3V3", "3V3", "IO2", "IO3", "GND", "RST", "GND", "IO0", "IO1",
    "IO10", "GND", "5V", "5V", "GND",
)  # fmt: skip
_C3_DEVKITM_RIGHT = (
    "GND", "TX", "RX", "GND", "IO9", "IO8", "GND", "IO7", "IO6", "IO5",
    "IO4", "GND", "IO18", "IO19", "GND",
)  # fmt: skip
# AI-Thinker's ESP32-CAM, camera side up and the camera end at the top: the left row down from
# 5V to IO4, the right row down from 3V3 to GND.
_ESP32_CAM_LEFT = ("5V", "GND", "IO12", "IO13", "IO15", "IO14", "IO2", "IO4")
_ESP32_CAM_RIGHT = ("3V3", "IO16", "IO0", "GND", "VCC", "U0R", "U0T", "GND")

# Espressif's ESP32-S3-DevKitC-1, the antenna end up: J1 down the left (3V3 to GND) and J3 down
# the right (GND to GND). Revisions 1.0 and 1.1 print the same names on both headers; only the
# RGB LED moved, from IO48 to IO38.
_S3_DEVKITC_LEFT = (
    "3V3", "3V3", "RST", "IO4", "IO5", "IO6", "IO7", "IO15", "IO16", "IO17", "IO18",
    "IO8", "IO3", "IO46", "IO9", "IO10", "IO11", "IO12", "IO13", "IO14", "5V", "GND",
)  # fmt: skip
_S3_DEVKITC_RIGHT = (
    "GND", "TX", "RX", "IO1", "IO2", "IO42", "IO41", "IO40", "IO39", "IO38", "IO37",
    "IO36", "IO35", "IO0", "IO45", "IO48", "IO47", "IO21", "IO20", "IO19", "GND", "GND",
)  # fmt: skip

# Pololu's own top view: the logic pins down the left, the motor and supply pins down the
# right with VMOT at the top -- KiCad's Pololu_Breakout footprint is the same board turned
# half round. Names are KiCad's Driver_Motor:Pololu_Breakout_A4988, overbars dropped.
_POLOLU_A4988_LEFT = ("ENABLE", "MS1", "MS2", "MS3", "RESET", "SLEEP", "STEP", "DIR")
_POLOLU_A4988_RIGHT = ("VMOT", "GND", "2B", "2A", "1A", "1B", "VDD", "GND")
# The same board with the DRV8825 on it, named from Driver_Motor:Pololu_Breakout_DRV8825.
_POLOLU_DRV8825_LEFT = ("EN", "M0", "M1", "M2", "RST", "SLP", "STEP", "DIR")
_POLOLU_DRV8825_RIGHT = ("VMOT", "GND", "B2", "B1", "A1", "A2", "FLT", "GND")
# The DFPlayer Mini from above with the micro SD socket up: its pins 1 to 8 down the left,
# 9 to 16 UP the right, so the right column read top to bottom is 16 down to 9.
_DFPLAYER_LEFT = ("VCC", "RX", "TX", "DAC_R", "DAC_L", "SPK2", "GND", "SPK1")
_DFPLAYER_RIGHT = ("BUSY", "USB-", "USB+", "ADKEY2", "ADKEY1", "IO2", "GND", "IO1")
# The USB-C end at the top, as Seeed's own pinout draws it; read off the nets of the two
# header rows on Seeed's KiCad board, functions from its pin map.
_XIAO_LEFT = ("D0", "D1", "D2", "D3", "D4/SDA", "D5/SCL", "D6/TX")
_XIAO_RIGHT = ("5V", "GND", "3V3", "D10/MOSI", "D9/MISO", "D8/SCK", "D7/RX")
# SparkFun's dual TB6612FNG board, its silkscreen upright: the motor side down the left,
# the logic down the right, read off the nets of the two header rows on its Eagle board.
_TB6612_LEFT = ("VM", "VCC", "GND", "A01", "A02", "B02", "B01", "GND")
_TB6612_RIGHT = ("PWMA", "AIN2", "AIN1", "STBY", "BIN1", "BIN2", "PWMB", "GND")
# Pololu's DRV8833 carrier from the top, as its pinout picture has it; the board prints the
# names on its back, with SLP and FLT for nSLEEP and nFAULT.
_DRV8833_LEFT = ("GND", "VMM", "BIN1", "BIN2", "AIN2", "AIN1", "SLP", "FLT")
_DRV8833_RIGHT = ("GND", "VIN", "BOUT1", "BOUT2", "AOUT2", "AOUT1", "AISEN", "BISEN")

_SWITCH_LEGS = (
    "The two legs on one side are the switched pair; the two straight across are one "
    "strip. A meter on continuity says which: across reads shut before the button is "
    "pressed."
)

#: The Songle SRD relays: one package for every coil voltage, numbered as KiCad's SANYOU SRD
#: footprint (``footprints.srd_relay_footprint``).
_SRD_LEGS = _legs("COM", "COIL", "NO", "NC", "COIL")
_SRD_SOURCE = (
    "Songle SRD datasheet: coil data, contact rating, the 19.1 x 15.5 x 15.3 mm body, its "
    "drilling and wiring diagram; numbered as KiCad Relay_SPDT_SANYOU_SRD_Series_Form_C"
)
_SRD_CHECK = (
    "Its legs are off the 2.54 mm grid and bend to the holes drawn: about 0.5 mm for COM, "
    "0.9 mm for a coil leg, 1.1 mm for a contact leg. With the coil off, NC reads shut to "
    "COM: check that with a meter before soldering."
)

_MODULE_TOP = (
    "The height of what is on the board is an estimate, and so is its colour; the pins, "
    "the rows and the board outline are measured."
)

#: The 0.96 inch 128 x 64 OLED on its four-pin I2C board, which is sold with its supply pins
#: in either order -- and swapped supply pins kill it. Two entries named by the order printed
#: on the board, so the one chosen is the one in hand. A module on its header, seated in a
#: female one 8.5 mm up, the four pins along one edge 2 mm in from it, as tall in all as the
#: box it replaced (``footprints.SUPERSEDED_FOOTPRINTS``); what is on it is measured on a
#: photograph of one (``ui/moduleart.py``).
_OLED_FOOTPRINT = "mod-4x1-p1-r1-27.3x27.8x2.1-s8.5-o0x12.45"
_OLED_SOURCE = (
    "The four names as the board prints them; the 27.3 x 27.8 mm board as sellers list it; "
    "the controller, Solomon Systech's SSD1306; on its header as a module, the 12.2 mm it "
    "stands an estimate"
)
_OLED_CHECK = (
    "Read the four names printed on yours: this board is sold with VCC and GND either way "
    "round, and the wrong way round kills it. Choose the entry with your order. The header "
    "is 1.45 mm in from the board's edge, measured on a photograph of one; how tall it "
    "stands in its socket is an estimate."
)

#: The same display a size larger, 1.3 inches over an SH1106: ETT's guide to theirs draws the board,
#: its holes and its pins, 1.3 mm in from the edge and in the middle of it.
_OLED13_FOOTPRINT = "mod-4x1-p1-r1-35.5x33.7x2.1-s8.5-o0x15.55"
_OLED13_SOURCE = (
    "ETT's drawing of the OLED 1.3 I2C: a 35.5 x 33.7 mm board, its pins 1.3 mm in and centred; "
    "Allvision's 1.3 inch panel over an SH1106; on its header as a module, the "
    "12.2 mm it stands an estimate"
)
_OLED13_CHECK = (
    "Read the four names printed on yours: this board is sold with VCC and GND either way "
    "round, and the wrong way round kills it. Choose the entry with your order. The chip is an "
    "SH1106 and no SSD1306: a program or a library for the other one shows a scrambled picture. "
    "How tall it stands in its socket is an estimate."
)

#: Kingbright's 0.56 inch 7-segment displays: a block over two rows of pins 0.6 inch apart,
#: numbered as a DIP is (``-ccw``) and centred on the block, as KiCad's
#: Display_7Segment:CA56-12EWA has the four-digit one.
_DIGIT_FOOTPRINT = "box-2x5-p6-r1-19.05x12.7x8-ccw"
_FOUR_DIGITS_FOOTPRINT = "box-2x6-p6-r1-19x50.3x8.1-ccw"
_FOUR_DIGITS_PINS = (
    "segments a 11, b 7, c 4, d 2, e 1, f 10, g 5, DP 3; digits 12, 9, 8, 6 from the left; "
    "50.3 x 19 x 8.1 mm, the rows 15.24 mm apart"
)
_DIGIT_ALIASES = ("7-segment", "seven segment", "yedi segment", "7 segman", "digit", "gösterge", "rakam")
_DIGIT_CHECK = (
    "Pin 1 is at the bottom left with the digit upright and its decimal point at the bottom "
    "right. Each segment needs its own resistor. Unbranded 0.56 inch digits are usually "
    "pinned the same, but not always: light one segment with a 3 V coin cell before soldering."
)
_FOUR_DIGITS_CHECK = (
    "The digits share their segment pins, so they are lit one at a time, faster than the eye "
    "can follow: a resistor on each segment pin, and each digit's DIG pin switched in turn, "
    "through a transistor, since one digit carries all its segments' current. Unbranded "
    "four-digit displays are usually pinned the same, but not always: light one segment with "
    "a 3 V coin cell before soldering."
)

#: Off the board: what the leads of a battery or a panel jack are soldered into, one pad
#: each (``footprints.off_board_mount``). Every word a beginner looks for power by.
_POWER_WORDS = ("power", "supply", "battery", "pil", "besleme")


#: What an op-amp is asked for as; its summary only ever says "op-amp".
_OP_AMP = ("op amp", "opamp", "operational amplifier")

_JFET = ("JFET", "preamp", "ön yükselteç")
_JFET_CHECK = (
    "The gate is the third leg. The first two are D and S from one maker and S and D from "
    "another, and work either way round. Two of the same name are not alike: put a trimmer "
    "in the drain resistor's place and set the drain to half the supply."
)

CATALOG: tuple[CatalogPart, ...] = (
    # -- bipolar transistors ----------------------------------------------------------
    CatalogPart("bc547", "BC547", "transistor", "to92", "NPN, 45 V, 100 mA, general purpose",
                _legs("C", "B", "E"), "npn", source=f"onsemi BC546/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("bc548", "BC548", "transistor", "to92", "NPN, 30 V, 100 mA, general purpose",
                _legs("C", "B", "E"), "npn", source=f"onsemi BC546/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("bc557", "BC557", "transistor", "to92", "PNP, 45 V, 100 mA, general purpose",
                _legs("C", "B", "E"), "pnp", source=f"onsemi BC556/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("bc558", "BC558", "transistor", "to92", "PNP, 30 V, 100 mA, general purpose",
                _legs("C", "B", "E"), "pnp", source=f"onsemi BC556/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("bc337", "BC337", "transistor", "to92", "NPN, 45 V, 800 mA, switching",
                _legs("C", "B", "E"), "npn", source=f"onsemi BC337/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("bc327", "BC327", "transistor", "to92", "PNP, 45 V, 800 mA, switching",
                _legs("C", "B", "E"), "pnp", source=f"onsemi BC327/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("2n2222a", "2N2222A", "transistor", "to92",
                "NPN, 40 V, 600 mA, switching (plastic TO-92, sold as PN2222A)",
                _legs("E", "B", "C"), "npn", source=f"onsemi P2N2222A/D; {_TO92_ORDER}",
                check="The metal-can (TO-18) 2N2222 is pinned differently. " + _CHECK_LEGS),
    CatalogPart("2n5088", "2N5088", "transistor", "to92", "NPN, 30 V, 50 mA, low noise, high gain",
                _legs("E", "B", "C"), "npn",
                source=f"onsemi 2N5088/D, Central Semiconductor 2N5088 (1 Emitter, 2 Base, "
                       f"3 Collector); {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("2n5089", "2N5089", "transistor", "to92",
                "NPN, 25 V, 50 mA, low noise, gain of 400 or more",
                _legs("E", "B", "C"), "npn",
                source=f"Fairchild 2N5088/2N5089 datasheet (E, B, C); {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("2n3904", "2N3904", "transistor", "to92", "NPN, 40 V, 200 mA, general purpose",
                _legs("E", "B", "C"), "npn", source=f"onsemi 2N3903/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("2n3906", "2N3906", "transistor", "to92", "PNP, 40 V, 200 mA, general purpose",
                _legs("E", "B", "C"), "pnp", source=f"onsemi 2N3906/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("bc549", "BC549", "transistor", "to92",
                "NPN, 30 V, 100 mA, low noise",
                _legs("C", "B", "E"), "npn",
                source=f"onsemi BC546/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("2n2907a", "2N2907A", "transistor", "to92",
                "PNP, 60 V, 600 mA, switching (plastic TO-92, sold as PN2907A or MPS2907A)",
                _legs("E", "B", "C"), "pnp",
                source=f"onsemi MPS2907A/D, PN2907/D; {_TO92_ORDER}",
                check="The P2N2907A and the metal-can (TO-18) 2N2907 are pinned differently. "
                      + _CHECK_LEGS,
                aliases=("2N2907", "PN2907", "MPS2907")),
    CatalogPart("s8050", "S8050", "transistor", "to92",
                "NPN, 25 V, 1.5 A, switching",
                _legs("E", "B", "C"), "npn",
                source=f"onsemi SS8050/D; {_TO92_ORDER}",
                check="Sold by many makers, and some give only 500 mA. " + _CHECK_LEGS,
                aliases=("SS8050", "8050")),
    CatalogPart("s8550", "S8550", "transistor", "to92",
                "PNP, 25 V, 1.5 A, switching",
                _legs("E", "B", "C"), "pnp",
                source=f"onsemi SS8550/D; {_TO92_ORDER}",
                check="Sold by many makers, and some give only 500 mA. " + _CHECK_LEGS,
                aliases=("SS8550", "8550")),
    CatalogPart("c945", "C945", "transistor", "to92",
                "NPN, 50 V, 150 mA, general purpose",
                _legs("E", "C", "B"), "npn",
                source=f"onsemi KSC945/D, the center collector KSC945C; {_TO92_ORDER}",
                check="The middle leg is the collector, and some makers' have the base there. " + _CHECK_LEGS,
                aliases=("2SC945", "KSC945")),
    CatalogPart("c1815", "C1815", "transistor", "to92",
                "NPN, 50 V, 150 mA, general purpose",
                _legs("E", "C", "B"), "npn",
                source=f"onsemi KSC1815/D; {_TO92_ORDER}",
                check="The middle leg is the collector, and some makers' have the base there. " + _CHECK_LEGS,
                aliases=("2SC1815", "KSC1815")),
    CatalogPart("a1015", "A1015", "transistor", "to92",
                "PNP, 50 V, 150 mA, general purpose",
                _legs("E", "C", "B"), "pnp",
                source=f"onsemi KSA1015/D; {_TO92_ORDER}",
                check="The middle leg is the collector, and some makers' have the base there. " + _CHECK_LEGS,
                aliases=("2SA1015", "KSA1015")),
    CatalogPart("2n5551", "2N5551", "transistor", "to92",
                "NPN, 160 V, 600 mA, high voltage",
                _legs("E", "B", "C"), "npn",
                source=f"onsemi 2N5550/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("2n5401", "2N5401", "transistor", "to92",
                "PNP, 150 V, 600 mA, high voltage",
                _legs("E", "B", "C"), "pnp",
                source=f"onsemi 2N5400/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("tip120", "TIP120", "transistor", "to220", "NPN Darlington, 60 V, 5 A",
                _legs("B", "C", "E"), "npn", source=f"onsemi TIP120/D; {_TO220_ORDER}",
                check="The tab is the collector. " + _CHECK_LEGS),
    CatalogPart("tip122", "TIP122", "transistor", "to220", "NPN Darlington, 100 V, 5 A",
                _legs("B", "C", "E"), "npn", source=f"onsemi TIP120/D; {_TO220_ORDER}",
                check="The tab is the collector. " + _CHECK_LEGS),
    CatalogPart("tip127", "TIP127", "transistor", "to220", "PNP Darlington, 100 V, 5 A",
                _legs("B", "C", "E"), "pnp", source=f"onsemi TIP125/D; {_TO220_ORDER}",
                check="The tab is the collector. " + _CHECK_LEGS),
    CatalogPart("tip31c", "TIP31C", "transistor", "to220", "NPN power, 100 V, 3 A",
                _legs("B", "C", "E"), "npn", source=f"onsemi TIP31A/D; {_TO220_ORDER}",
                check="The tab is the collector. " + _CHECK_LEGS),
    CatalogPart("tip41c", "TIP41C", "transistor", "to220", "NPN power, 100 V, 6 A",
                _legs("B", "C", "E"), "npn", source=f"onsemi TIP41A/D; {_TO220_ORDER}",
                check="The tab is the collector. " + _CHECK_LEGS),
    CatalogPart("tip32c", "TIP32C", "transistor", "to220",
                "PNP power, 100 V, 3 A",
                _legs("B", "C", "E"), "pnp",
                source=f"onsemi TIP31A/D; {_TO220_ORDER}",
                check="The tab is the collector. " + _CHECK_LEGS),
    CatalogPart("tip42c", "TIP42C", "transistor", "to220",
                "PNP power, 100 V, 6 A",
                _legs("B", "C", "E"), "pnp",
                source=f"onsemi TIP41A/D; {_TO220_ORDER}",
                check="The tab is the collector. " + _CHECK_LEGS),
    CatalogPart("bd139", "BD139", "transistor", _TO126,
                "NPN, 80 V, 1.5 A, medium power",
                _legs("E", "C", "B"), "npn",
                source="onsemi BD139/D and BD135/D, pin 1 the emitter; printed face towards you, legs down",
                check="A metal back is the collector: whatever it is screwed to is joined to it. "
                      + _CHECK_LEGS,
                aliases=("BD135", "BD137", "TO-126")),
    CatalogPart("bd140", "BD140", "transistor", _TO126,
                "PNP, 80 V, 1.5 A, medium power",
                _legs("E", "C", "B"), "pnp",
                source="onsemi BD140/D, pin 1 the emitter; printed face towards you, legs down",
                check="A metal back is the collector: whatever it is screwed to is joined to it. "
                      + _CHECK_LEGS,
                aliases=("BD136", "BD138", "TO-126")),
    # -- MOSFETs ----------------------------------------------------------------------
    CatalogPart("2n7000", "2N7000", "mosfet", "to92", "N-channel, 60 V, 200 mA, small signal",
                _legs("S", "G", "D"), "nmos", source=f"onsemi 2N7000/D; {_TO92_ORDER}",
                check=_CHECK_LEGS),
    CatalogPart("bs170", "BS170", "mosfet", "to92", "N-channel, 60 V, 500 mA, small signal",
                _legs("D", "G", "S"), "nmos", source=f"onsemi BS170/D; {_TO92_ORDER}",
                check="Pinned the other way round from the 2N7000. " + _CHECK_LEGS),
    CatalogPart("irf540n", "IRF540N", "mosfet", "to220", "N-channel, 100 V, 33 A, 10 V gate",
                _legs("G", "D", "S"), "nmos", source=f"Infineon IRF540N; {_TO220_ORDER}",
                check="The tab is the drain."),
    CatalogPart("irfz44n", "IRFZ44N", "mosfet", "to220", "N-channel, 55 V, 49 A, 10 V gate",
                _legs("G", "D", "S"), "nmos", source=f"Infineon IRFZ44N; {_TO220_ORDER}",
                check="The tab is the drain. Not fully on from a 3.3 V or 5 V pin."),
    CatalogPart("irlz44n", "IRLZ44N", "mosfet", "to220",
                "N-channel, 55 V, 47 A, logic-level gate (on from 5 V)",
                _legs("G", "D", "S"), "nmos", source=f"Infineon IRLZ44N; {_TO220_ORDER}",
                check="The tab is the drain."),
    CatalogPart("irf520n", "IRF520N", "mosfet", "to220", "N-channel, 100 V, 9.7 A, 10 V gate",
                _legs("G", "D", "S"), "nmos", source=f"Infineon IRF520N; {_TO220_ORDER}",
                check="The tab is the drain."),
    CatalogPart("irf3205", "IRF3205", "mosfet", "to220", "N-channel, 55 V, 110 A, 10 V gate",
                _legs("G", "D", "S"), "nmos", source=f"Infineon IRF3205; {_TO220_ORDER}",
                check="The tab is the drain."),
    CatalogPart("irf9540n", "IRF9540N", "mosfet", "to220", "P-channel, -100 V, -23 A",
                _legs("G", "D", "S"), "pmos", source=f"Infineon IRF9540N; {_TO220_ORDER}",
                check=_PMOS_CHECK),
    CatalogPart("irf4905", "IRF4905", "mosfet", "to220", "P-channel, -55 V, -74 A",
                _legs("G", "D", "S"), "pmos", source=f"Infineon IRF4905; {_TO220_ORDER}",
                check=_PMOS_CHECK),
    CatalogPart("irf9z34n", "IRF9Z34N", "mosfet", "to220", "P-channel, -55 V, -19 A",
                _legs("G", "D", "S"), "pmos", source=f"Infineon IRF9Z34N; {_TO220_ORDER}",
                check=_PMOS_CHECK),
    # -- junction FETs: what a guitar's first stage is built round ---------------------
    CatalogPart("j201", "J201", "transistor", "to92",
                "N-channel JFET, 40 V, off at -0.3 to -1.5 V, 0.2 to 1 mA with its gate at its source",
                _legs("D", "S", "G"), "njf",
                source=f"Fairchild J201/J202 datasheet, TO-92 drawing (D, S, G); {_TO92_ORDER}",
                check=_JFET_CHECK, aliases=_JFET),
    CatalogPart("2n5457", "2N5457", "transistor", "to92",
                "N-channel JFET, 25 V, off at -0.5 to -6 V, 1 to 5 mA with its gate at its source",
                _legs("D", "S", "G"), "njf",
                source=f"onsemi 2N5457/D (1 Drain, 2 Source, 3 Gate); {_TO92_ORDER}",
                check=_JFET_CHECK, aliases=_JFET),
    CatalogPart("mpf102", "MPF102", "transistor", "to92",
                "N-channel JFET, 25 V, off at -8 V at most, 2 to 20 mA with its gate at its source",
                _legs("D", "S", "G"), "njf",
                source=f"onsemi MPF102/D (1 Drain, 2 Source, 3 Gate); {_TO92_ORDER}",
                check=_JFET_CHECK, aliases=_JFET),
    CatalogPart("j113", "J113", "transistor", "to92",
                "N-channel JFET switch, 35 V, off at -0.5 to -3 V, 100 ohms at most when on",
                _legs("D", "S", "G"), "njf",
                source=f"onsemi MMBFJ113/D, TO-92 drawing (D, S, G); {_TO92_ORDER}",
                check=_JFET_CHECK, aliases=("JFET", "analog switch")),
    # -- regulators and references ----------------------------------------------------
    CatalogPart("7805", "7805", "regulator", "to220", "Linear regulator, +5 V, 1.5 A",
                _legs("IN", "GND", "OUT"), ref_prefix="U", symbol="regulator",
                source=f"ST L78 datasheet; {_TO220_ORDER}",
                check="The tab is ground. Needs 0.33 uF on the input and 0.1 uF on the output."),
    CatalogPart("7808", "7808", "regulator", "to220", "Linear regulator, +8 V, 1.5 A",
                _legs("IN", "GND", "OUT"), ref_prefix="U", symbol="regulator",
                source=f"ST L78 datasheet; {_TO220_ORDER}", check="The tab is ground."),
    CatalogPart("7809", "7809", "regulator", "to220", "Linear regulator, +9 V, 1.5 A",
                _legs("IN", "GND", "OUT"), ref_prefix="U", symbol="regulator",
                source=f"ST L78 datasheet; {_TO220_ORDER}", check="The tab is ground."),
    CatalogPart("7812", "7812", "regulator", "to220", "Linear regulator, +12 V, 1.5 A",
                _legs("IN", "GND", "OUT"), ref_prefix="U", symbol="regulator",
                source=f"ST L78 datasheet; {_TO220_ORDER}", check="The tab is ground."),
    CatalogPart("7905", "7905", "regulator", "to220", "Linear regulator, -5 V, 1.5 A",
                _legs("GND", "IN", "OUT"), ref_prefix="U", symbol="regulator",
                source=f"ST L79 datasheet; {_TO220_ORDER}",
                check="NOT pinned like a 7805: the tab is the INPUT."),
    CatalogPart("7912", "7912", "regulator", "to220", "Linear regulator, -12 V, 1.5 A",
                _legs("GND", "IN", "OUT"), ref_prefix="U", symbol="regulator",
                source=f"ST L79 datasheet; {_TO220_ORDER}",
                check="NOT pinned like a 7805: the tab is the INPUT."),
    CatalogPart("lm2940-5", "LM2940T-5.0", "regulator", "to220",
                "Low-dropout regulator, +5 V, 1 A, from 6 V up",
                _legs("IN", "GND", "OUT"), ref_prefix="U", symbol="regulator",
                source=f"TI LM2940 datasheet, NDE package; {_TO220_ORDER}",
                check=(
                    "The tab is ground. It needs 22 uF or more on its output to stay stable, "
                    "close to the legs."
                ),
                aliases=("LM2940", "LDO", "5 V regulator")),
    CatalogPart("lm317t", "LM317T", "regulator", "to220",
                "Adjustable regulator, +1.25 to +37 V, 1.5 A",
                _legs("ADJ", "OUT", "IN"), ref_prefix="U", symbol="regulator",
                source=f"TI LM317 datasheet; {_TO220_ORDER}", check="The tab is the output."),
    CatalogPart("lm337t", "LM337T", "regulator", "to220",
                "Adjustable regulator, -1.25 to -37 V, 1.5 A",
                _legs("ADJ", "IN", "OUT"), ref_prefix="U", symbol="regulator",
                source=f"TI LM337 datasheet; {_TO220_ORDER}",
                check="NOT pinned like an LM317: the tab is the INPUT."),
    CatalogPart("78l05", "78L05", "regulator", "to92", "Linear regulator, +5 V, 100 mA",
                _legs("OUT", "GND", "IN"), ref_prefix="U", symbol="regulator",
                source=f"TI LM78L datasheet; {_TO92_ORDER}", check=_CHECK_LEGS),
    CatalogPart("mcp1700-3302", "MCP1700-3302E/TO", "regulator", "to92",
                "Low-dropout regulator, +3.3 V, 250 mA, 1.6 uA quiescent",
                _legs("GND", "IN", "OUT"), value="MCP1700-3.3", ref_prefix="U",
                symbol="regulator",
                source=f"Microchip MCP1700 datasheet, TO-92; {_TO92_ORDER}",
                check=(
                    "NOT pinned like a 78L05: GND, IN, OUT. Its input is 6 V at most, and it "
                    "needs 1 uF on both sides."
                ),
                aliases=("3.3 V regulator",)),
    CatalogPart("ld1117v33", "LD1117V33", "regulator", "to220",
                "Low-dropout regulator, +3.3 V, 800 mA",
                _legs("GND", "OUT", "IN"), ref_prefix="U", symbol="regulator",
                source=f"ST LD1117 datasheet, TO-220; {_TO220_ORDER}",
                check=(
                    "NOT pinned like a 7805: GND, OUT, IN, and the tab is the output. It needs "
                    "10 uF on the output to stay stable. The LM1117T-3.3 is pinned the same."
                ),
                aliases=("3.3 V regulator", "LM1117T-3.3")),
    # -- power in ---------------------------------------------------------------------
    CatalogPart("battery-9v-clip", "9 V battery clip", "power", "wire-2",
                "PP3 snap on two leads, for a 9 V battery",
                _legs("+", "-"), value="9V", ref_prefix="BT", symbol="battery",
                source="Keystone 233 9 V battery snap: red and black 26 AWG leads, 6 in",
                check=(
                    "Red is +. If both leads of yours are one colour, find + with a meter on "
                    "the battery before soldering."
                ),
                aliases=(*_POWER_WORDS, "batarya", "PP3", "9V")),
    CatalogPart("battery-aa-holder", "AA battery holder", "power", "wire-2",
                "Two to four AA or AAA cells in series, on two leads",
                _legs("+", "-"), value="AA holder", ref_prefix="BT", symbol="battery",
                source="Keystone 2463 2 x AA holder: red and black 26 AWG leads, 150 mm",
                check=(
                    "Red is + and black is -. With no colours, measure across it with the "
                    "cells in."
                ),
                aliases=(*_POWER_WORDS, "batarya", "AAA", "pil yatağı",
                         "pil tutucu")),
    CatalogPart("battery-18650-holder", "18650 battery holder", "power", "wire-2",
                "One lithium-ion cell, 3.7 V, on two leads",
                _legs("+", "-"), value="18650 3.7V", ref_prefix="BT", symbol="battery",
                source=(
                    "IEC 61960 names the cell by its size: 18 mm across and 65.0 mm long; 3.6 or "
                    "3.7 V nominal, 4.2 V full, by any maker's sheet of one"
                ),
                check=(
                    "It gives 4.2 V when it is full and is empty at about 3 V. Use a cell with a "
                    "protection circuit, or put one in its way: shorted, it gives enough to burn "
                    "the wires. Charge it only with a charger for lithium cells."
                ),
                aliases=(*_POWER_WORDS, "batarya", "18650", "Li-ion", "lithium", "lityum",
                         "pil tutucu")),
    CatalogPart("battery-lipo", "LiPo battery, one cell", "power", "wire-2",
                "A flat lithium-polymer cell, 3.7 V, on two leads",
                _legs("+", "-"), value="LiPo 3.7V", ref_prefix="BT", symbol="battery",
                source=(
                    "Adafruit's Lithium Ion Polymer Battery pages (product 1578 and its sizes): "
                    "3.7 V nominal, 4.2 V full, cut off at 3.0 V, a JST-PH plug on red and black leads"
                ),
                check=(
                    "Check which lead is + with a meter: the plugs of different sellers are wired "
                    "both ways round. Never bend, pierce or short it, and charge it only with a "
                    "charger for lithium cells."
                ),
                aliases=(*_POWER_WORDS, "batarya", "LiPo", "Li-Po", "lithium", "lityum")),
    CatalogPart("usb-c-panel", "USB-C power socket, on two wires", "power", "wire-2",
                "5 V from a USB-C charger or a computer, on the case or on a small board of its own",
                _legs("+", "-"), value="USB-C 5V", symbol="jack",
                source=(
                    "USB Type-C specification: a device that takes power has 5.1k from CC1 and "
                    "another from CC2 to ground, and VBUS is 5 V until something asks for more"
                ),
                check=(
                    "Buy one with two 5.1k resistors on it, one for each CC pin. Without them a "
                    "USB-C charger gives nothing, though an old USB-A cable does."
                ),
                aliases=(*_POWER_WORDS, "USB", "USB-C", "USB C", "Type-C", "type c", "charger",
                         "5V", "adaptör",
                         "Tip C", "USB girişi")),
    CatalogPart("dc-jack-panel", "DC barrel jack 5.5 x 2.1 mm, panel mount", "power", "wire-2",
                "On the case, wired to the board from its centre pin and its sleeve",
                _legs("+", "-"), value="DC IN", symbol="jack",
                source=(
                    "IEC 60130-10 type A plug, 5.5 mm outside and 2.1 mm pin; the jack's "
                    "centre pin is pin 1 here and its sleeve pin 2"
                ),
                check=(
                    "Centre-positive is the usual way and not a rule: the symbol on the "
                    "adapter says which. A third lug, if yours has one, is a switch and stays "
                    "unconnected here."
                ),
                aliases=(*_POWER_WORDS, "jack", "adapter", "adaptör")),
    CatalogPart("dc-jack-pedal", "DC barrel jack for a guitar pedal, centre negative", "power", "wire-2",
                "A pedal's 9 V: its centre pin is the minus and its sleeve the plus",
                _legs("-", "+"), value="9V DC IN", symbol="jack",
                source=(
                    "IEC 60130-10 type A plug, 5.5 mm outside and 2.1 mm pin, wired as the makers' "
                    "pedal supplies are (Boss PSA: 9 V DC, centre negative); the centre pin is pin 1 here"
                ),
                check=(
                    "Look at the drawing on the adapter first: most that are not made for pedals have "
                    "the plus in the centre. On a metal case take a jack with an insulated thread, "
                    "or its sleeve puts 9 V on the case."
                ),
                aliases=(*_POWER_WORDS, "jack", "adapter", "adaptör", "guitar pedal", "stompbox", "effect",
                         "centre negative", "center negative", "pedal adaptörü")),
    # Keystone's 20mm thru-hole holders sheet (datasheet.octopart.com/1026-Keystone-datasheet-
    # 10927550.pdf), the VERTICAL COMPACT drawing, Cat. No. 1067.
    CatalogPart("coin-holder-keystone-1067", "CR2032 coin cell holder, Keystone 1067 (vertical)",
                "power", "box-1x2-p1-r3-22.2x13.5x19.9",
                "Stands one 20 mm coin cell on edge: CR2032, CR2016, CL2025, DL2020",
                _legs("+", "-"), value="CR2032", ref_prefix="BT", symbol="battery",
                source=(
                    "Keystone Electronics' 20mm Thru-Hole Mount Coin Cell Holders sheet, the "
                    "VERTICAL COMPACT drawing, Cat. No. 1067: the body 22.2 mm wide and 19.9 mm "
                    "high, the two contact pins .300 in (7.6 mm) apart, 3 pitches here, in a "
                    "column through the middle of the body's width, one marked + and one - in "
                    "the Mounting Detail. The drawing's side view calls the body .531 in "
                    "and then 3.6 mm: the inches are used (13.5 mm), because the 7.6 mm "
                    "between the pins measures a little over half of that width on the same "
                    "drawing and 3.6 mm would be narrower than the pins' own spacing. The "
                    "holder's third leg, 1.57 mm round and 7.1 mm from the pin column, has no "
                    "hole on the 2.54 mm grid and is not drawn; this footprint is its two "
                    "contact pins"
                ),
                check=(
                    "The mounting leg sits 7.1 mm to one side of the pins and wants a hole of "
                    "its own, which the 2.54 mm grid does not have (the drawing gives 2.4 mm for "
                    "the pad and 1.57 mm for the leg): drill it. Match + and - to the marks "
                    "on the holder before soldering, not to the order here."
                ),
                aliases=(*_POWER_WORDS, "CR2032", "coin cell", "button cell", "düğme pil",
                         "pil yuvası", "pil yatağı",
                         "pil tutucu")),
    CatalogPart("power-terminal-2", "Power in, 2-way screw terminal", "power",
                "screw-terminal-2", "Two wires in under screws, named + and -",
                _legs("+", "-"), value="DC IN",
                source=(
                    "Phoenix Contact MKDS 1,5/ 2-5,08, the terminal screw-terminal-2 is drawn "
                    "from; which way is + is the board's choice, not the terminal's"
                ),
                check="Print + and - beside it: the terminal itself does not say.",
                aliases=(*_POWER_WORDS, "terminal block", "car battery", "lead acid battery", "akü", "蓄电池",
                         "solar panel", "güneş paneli", "太阳能板")),
    CatalogPart("power-header-2", "Power in, 2-pin header", "power", "hdr-1x2",
                "A power lead. Its cable plugs into this 2-pin header: + - from pin 1",
                _legs("+", "-"), value="DC IN",
                source="2.54 mm pin header; which way is + is the board's choice",
                check="Print + and - beside it: the header itself does not say.",
                aliases=_POWER_WORDS),
    CatalogPart("tl431", "TL431", "regulator", "to92",
                "Adjustable shunt reference, 2.5 to 36 V",
                _legs("REF", "A", "K"), ref_prefix="U",
                source=f"TI TL431 datasheet, LP package; {_TO92_ORDER}", check=_CHECK_LEGS),
    # -- diodes -----------------------------------------------------------------------
    CatalogPart("1n4148", "1N4148", "diode", "d-do35", "Small-signal diode, 100 V, 200 mA",
                _DIODE, source="Vishay 1N4148; cathode is the banded end"),
    CatalogPart("1n4001", "1N4001", "diode", "d-do41", "Rectifier, 50 V, 1 A",
                _DIODE, source="Vishay 1N4001; cathode is the banded end"),
    CatalogPart("1n4004", "1N4004", "diode", "d-do41", "Rectifier, 400 V, 1 A",
                _DIODE, source="Vishay 1N4001; cathode is the banded end"),
    CatalogPart("1n4007", "1N4007", "diode", "d-do41", "Rectifier, 1000 V, 1 A",
                _DIODE, source="Vishay 1N4001; cathode is the banded end"),
    CatalogPart("1n5819", "1N5819", "diode", "d-do41", "Schottky, 40 V, 1 A",
                _DIODE, source="Vishay 1N5817; cathode is the banded end"),
    CatalogPart("uf4007", "UF4007", "diode", "d-do41", "Fast rectifier, 1000 V, 1 A",
                _DIODE, source="Vishay UF4001; cathode is the banded end"),
    CatalogPart("1n5408", "1N5408", "diode", _DO201, "Rectifier, 1000 V, 3 A",
                _DIODE, source="Vishay 1N5400, DO-201AD; cathode is the banded end",
                check=_THICK_LEADS),
    CatalogPart("1n5822", "1N5822", "diode", _DO201, "Schottky, 40 V, 3 A",
                _DIODE, source="Vishay 1N5820, DO-201AD; cathode is the banded end",
                check=_THICK_LEADS),
    CatalogPart("bat85", "BAT85", "diode", "d-do35", "Small-signal Schottky, 30 V, 200 mA",
                _DIODE, source="Vishay BAT85S; cathode is the banded end"),
    CatalogPart("bzx55c3v3", "BZX55C3V3", "diode", "d-do35", "Zener, 3.3 V, 0.5 W",
                _DIODE, "zener", value="3V3", source="Vishay BZX55; cathode is the banded end"),
    CatalogPart("bzx55c5v1", "BZX55C5V1", "diode", "d-do35", "Zener, 5.1 V, 0.5 W",
                _DIODE, "zener", value="5V1", source="Vishay BZX55; cathode is the banded end"),
    CatalogPart("bzx55c12", "BZX55C12", "diode", "d-do35",
                "Zener, 12 V, 0.5 W (a MOSFET gate clamp)",
                _DIODE, "zener", value="12V", source="Vishay BZX55; cathode is the banded end"),
    CatalogPart("bzx55c15", "BZX55C15", "diode", "d-do35",
                "Zener, 15 V, 0.5 W (a MOSFET gate clamp)",
                _DIODE, "zener", value="15V", source="Vishay BZX55; cathode is the banded end"),
    CatalogPart("1n4733a", "1N4733A", "diode", "d-do41", "Zener, 5.1 V, 1 W",
                _DIODE, "zener", value="5V1", source="Vishay 1N4728A; cathode is the banded end"),
    CatalogPart("1n4742a", "1N4742A", "diode", "d-do41", "Zener, 12 V, 1 W",
                _DIODE, "zener", value="12V", source="Vishay 1N4728A; cathode is the banded end"),
    # A bridge of four diodes, in the two packages whose legs stand on the 0.1 in grid. The
    # flat one is numbered as a DIP and the round one round its circle, both as KiCad 10 has
    # them (Diode_Bridge_DIP-4_W7.62mm_P5.08mm, Diode_Bridge_Round_D9.8mm).
    CatalogPart("db107", "DB107 bridge rectifier", "diode", "box-2x2-p3-r2-6.6x9.4x3.5-ccw",
                "Four diodes in one part: AC in, DC out, 1000 V, 1 A",
                _legs("+", "-", "AC2", "AC1"), value="DB107",
                source=(
                    "Rectron DB101 thru DB107 (2021-07) and Diodes DS21211: top view, + and - on "
                    "one side and the two AC legs on the other, 5.15 mm apart; body 6.6 x 9.4 mm "
                    "at most; KiCad 10 Diode_Bridge_DIP-4_W7.62mm_P5.08mm for the holes and the "
                    "height; 1.0 V a diode at 1 A, and two of them are in the way"
                ),
                check=(
                    "+, - and two ~ are moulded on its top: + and - are on the same side. For the "
                    "low voltage side of a transformer or adapter only, never mains on a perfboard."
                ),
                aliases=("DB101", "DB102", "DB103", "DB104", "DB105", "DB106", "DF10M", *_BRIDGE_WORDS)),
    CatalogPart("2w10", "2W10 round bridge rectifier", "diode", "box-2x2-p2-r2-9.8x9.8x7.4-ccw",
                "Four diodes in one round part: AC in, DC out, 1000 V, 2 A",
                _legs("+", "AC1", "-", "AC2"), value="2W10",
                source=(
                    "Won-Top 2W005 - 2W10 (RB-20): seen from its legs, + and - across from each "
                    "other and the two AC legs between them, 4.6 to 5.6 mm apart; body 9.4 mm "
                    "across and 7.4 tall at most; KiCad 10 Diode_Bridge_Round_D9.8mm for the holes and its 9.8 mm; "
                    "1.0 V a diode at 2 A, and two of them are in the way"
                ),
                check=(
                    "Its longer leg is +, and - is straight across from it. For the low voltage "
                    "side of a transformer or adapter only, never mains on a perfboard."
                ),
                aliases=("2W005", "2W01", "2W02", "2W04", "2W06", "2W08", "W10", "W04", "WOB",
                         *_BRIDGE_WORDS)),
    # -- LEDs -------------------------------------------------------------------------
    # The plain ones first, smallest first as the library lists them, and on the library's
    # own footprints: "LED" and Enter in Add a Part takes the first row the word names,
    # and that has to be an LED everybody means rather than a four-legged one.
    CatalogPart("led-5mm", "LED 5 mm", "led", "led-5mm",
                "The standard indicator LED, any colour; legs 2.54 mm apart",
                _legs("A", "K"), "led", value="LED",
                source=(
                    "Kingbright WP7113ID datasheet: the cathode is the shorter lead, on the "
                    "flat of the rim; leads 2.54 mm apart"
                ),
                check=_LED_CHECK, aliases=("indicator", "light", "lamp", "ışık", "lamba", "ampul")),
    CatalogPart("led-3mm", "LED 3 mm", "led", "led-3mm",
                "The small indicator LED, any colour; legs 2.54 mm apart",
                _legs("A", "K"), "led", value="LED",
                source=(
                    "Kingbright WP710A10ID datasheet: the cathode is the shorter lead, on the "
                    "flat of the rim; leads 2.54 mm apart"
                ),
                check=_LED_CHECK, aliases=("indicator", "light", "lamp", "ışık", "lamba", "ampul")),
    CatalogPart("ir-led-5mm", "LED 5 mm, infrared (940 nm)", "led", "led-5mm",
                "The LED of a remote control: its light is not seen; legs 2.54 mm apart",
                _legs("A", "K"), "led", value="IR LED",
                source=(
                    "Vishay TSAL6200 datasheet (vishay.com/docs/81010/tsal6200.pdf): T-1 3/4, "
                    "5 mm, leads 2.54 mm apart, 1.35 V at 100 mA, 100 mA and 5 V in reverse at "
                    "most. ASSUMPTION: the longer leg is the anode, as on the visible ones"
                ),
                check=(
                    "The longer leg is the anode. It drops about 1.3 V, so from 5 V a 220 ohm "
                    "resistor gives it 17 mA. A phone's camera shows it lit; an eye does not."
                ),
                aliases=("IR LED", "infrared LED", "infrared", "IR transmitter", "TSAL6200",
                         "kızılötesi LED", "kızılötesi verici")),
    # Two makers, two orders for green and blue, so the order is in the name, as the two
    # OLEDs' supply pins are. The common leg's names are KiCad's (LED_RKGB and its kin).
    CatalogPart("rgb-led-5mm-cc", "RGB LED 5 mm, common cathode (R K G B)", "led",
                "led-5mm-rgb",
                "Red, green and blue in one lens, the three cathodes on the longest leg",
                _legs("RA", "K", "GA", "BA"), value="RGB LED",
                source=(
                    "Young Sun YSL-R596CR3G4B5W-F12 datasheet (the one SparkFun sells as "
                    "COM-09264): 1 red, 2 common cathode (the longest leg), 3 green, 4 blue"
                ),
                check=_RGB_CHECK, aliases=("RGB", "tri-colour")),
    CatalogPart("rgb-led-5mm-ca", "RGB LED 5 mm, common anode (R A G B)", "led",
                "led-5mm-rgb",
                "Red, green and blue in one lens, the three anodes on the longest leg",
                _legs("RK", "A", "GK", "BK"), value="RGB LED",
                source=(
                    "Fedy FD-5WSRGB-A datasheet (the one Adafruit sells as #159): red, the "
                    "common anode (the longest leg), green, blue in a row. Its note misprints "
                    "the fourth leg's colour as '2:Y'; blue by elimination, and where Young "
                    "Sun puts blue on its common-cathode twin"
                ),
                check=_RGB_CHECK, aliases=("RGB", "tri-colour")),
    CatalogPart("rgb-led-5mm-cc-kingbright", "RGB LED 5 mm, common cathode, Kingbright (R K B G)",
                "led", "led-5mm-rgb",
                "Red, blue and green in one lens, the three cathodes on the longest leg",
                _legs("RA", "K", "BA", "GA"), value="RGB LED",
                source=(
                    "Kingbright L-154A4SUREQBFZGEW and L-154A4SUREQBFZGC datasheets: 1 red, "
                    "2 common cathode (the longest leg), 3 blue, 4 green, 1.27 mm apart"
                ),
                check=_RGB_CHECK,
                aliases=("RGB", "L-154A4SUREQBFZGEW", "L-154A4SUREQBFZGC")),
    CatalogPart("rgb-led-5mm-ca-kingbright", "RGB LED 5 mm, common anode, Kingbright (R A B G)",
                "led", "led-5mm-rgb",
                "Red, blue and green in one lens, the three anodes on the longest leg",
                _legs("RK", "A", "BK", "GK"), value="RGB LED",
                source=(
                    "Kingbright WP154A4SEJ3VBDZGW/CA datasheet: 1 red, 2 common anode (the "
                    "longest leg), 3 blue, 4 green, 1.27 mm apart"
                ),
                check=_RGB_CHECK, aliases=("RGB", "WP154A4SEJ3VBDZGW/CA")),
    CatalogPart("ky-009-rgb-led", "KY-009 RGB LED module, SMD (on a header)", "led", "hdr-1x4",
                "RGB LED on a small board, one pin per colour and a common ground. Its "
                "cable plugs into this 4-pin header: GND G R B from pin 1",
                _legs("GND", "G", "R", "B"), value="KY-009", ref_prefix="J",
                source=(
                    "Joy-IT SensorKit X40 manual (16.06.2017, CC BY-NC-SA 3.0), the "
                    "KY-009 Pinout page, pin names and order only: GND, LED Green, LED "
                    "Red, LED Blue"
                ),
                check=(
                    "Green comes before red here: the KY-016 puts red first, so the two "
                    "boards are not interchangeable on one header. The manual lists a "
                    "series resistor for each colour, 100 ohm for green and blue and 180 "
                    "ohm for red, at 3.3 V and at 5 V: look at your board for resistors "
                    "before driving it. "
                    + _CABLED_CHECK
                ),
                aliases=("KY-009 RGB LED", "RGB LED module", "SMD RGB module",
                         "RGB LED modülü",)),
    CatalogPart("ky-016-rgb-led", "KY-016 RGB LED module, 5 mm (on a header)", "led", "hdr-1x4",
                "RGB 5 mm LED on a small board, one pin per colour and a common ground. "
                "Its cable plugs into this 4-pin header: GND R G B from pin 1",
                _legs("GND", "R", "G", "B"), value="KY-016", ref_prefix="J",
                source=(
                    "Joy-IT SensorKit X40 manual (16.06.2017, CC BY-NC-SA 3.0), the "
                    "KY-016 Pinout page, pin names and order only: GND, LED Red, LED "
                    "Green, LED Blue"
                ),
                check=(
                    "Red comes before green here: the KY-009 puts green first, so the two "
                    "boards are not interchangeable on one header. The manual lists a "
                    "series resistor for each colour, 100 ohm for green and blue and 180 "
                    "ohm for red, at 3.3 V and at 5 V: look at your board for resistors "
                    "before driving it. "
                    + _CABLED_CHECK
                ),
                aliases=("KY-016 RGB LED", "RGB LED module", "5mm RGB module",
                         "RGB LED modülü",)),
    CatalogPart("ky-011-two-colour-led", "KY-011 / KY-029 two-colour LED module (on a header)", "led", "hdr-1x3",
                "Red and green LED on a small board, one pin per colour and a common "
                "ground. Its cable plugs into this 3-pin header: G R GND from pin 1",
                _legs("G", "R", "GND"), value="KY-011", ref_prefix="J",
                source=(
                    "Joy-IT SensorKit X40 manual (16.06.2017, CC BY-NC-SA 3.0), the "
                    "KY-011 and KY-029 Pinout pages, pin names and order only: LED Green, "
                    "LED Red, GND, the same on both"
                ),
                check=(
                    "KY-011 carries a 5 mm LED and KY-029 a 3 mm one; both are numbered "
                    "the same. For the KY-011 the manual gives a series resistor of 120 "
                    "ohm per colour at 3.3 V and 220 ohm per colour at 5 V: look at your "
                    "board for resistors before driving it. "
                    + _CABLED_CHECK
                ),
                aliases=("KY-011 two-colour LED", "KY-029 two-colour 3 mm LED",
                         "two-colour LED module", "red green LED module",
                         "iki renkli LED modülü",)),
    CatalogPart("ws2812b-strip", "WS2812B LED strip (on a header)", "led", "hdr-1x3",
                "Addressable RGB LED strip or ring. Its cable plugs into this 3-pin header: "
                "+5V DIN GND from pin 1",
                _legs("+5V", "DIN", "GND"), value="WS2812B", ref_prefix="J",
                source=(
                    "Worldsemi WS2812B datasheet (VDD, DIN, VSS; DOUT on to the next LED); the "
                    "strip's input pads 5V, DIN, GND, as Adafruit's NeoPixel Uberguide wires "
                    "them"
                ),
                check=(
                    "Its cable goes on the end its arrows point away from, DIN in. Adafruit puts "
                    "a 300 to 500 ohm resistor in DIN and 1000 uF across +5V and GND at the "
                    "strip. On 5 V its sheet asks for 3.5 V at DIN. Most strips hear a 3.3 V "
                    "controller all the same; one that flickers needs a 74AHCT125 in DIN. "
                    + _CABLED_CHECK
                ),
                aliases=("NeoPixel", "WS2812", "addressable LED", "LED strip", "LED şerit",
                         "adreslenebilir LED")),
    # -- protection -------------------------------------------------------------------
    CatalogPart("ptc-radial", "PTC resettable fuse", "protection", "c-disc-d8-p2-t3",
                "Polymer PTC (polyfuse), radial, leads 5 mm apart",
                symbol="fuse", value="PTC", ref_prefix="F",
                source="Bourns MF-R series: radial, 5.1 mm lead spacing",
                check=(
                    "Its size grows with its hold current: if yours is larger than 8 mm, "
                    "describe it as a disc capacitor of its real size and mark it a fuse."
                ),
                aliases=("sigorta", "fuse", "polyfuse", "resetlenebilir sigorta")),
    # -- passives ---------------------------------------------------------------------
    CatalogPart("bourns-3296w", "Bourns 3296W trimmer", "passive",
                "box-3x1-p1-r1-9.53x4.83x11.05",
                "Multi-turn trimmer potentiometer, 25 turns, adjusted from the top",
                _legs("1", "W", "3"), "potentiometer", value="3296W", ref_prefix="RV",
                source=(
                    "Bourns 3296 datasheet: terminals 1, 2 (the wiper) and 3, 2.54 mm apart, the "
                    "W body 9.53 x 4.83 mm; its height with the screw from KiCad's "
                    "Potentiometer_Bourns_3296W_Vertical model"
                ),
                check=(
                    "Its resistance is printed on it in three digits: 103 is 10 kohm, 502 is "
                    "5 kohm. Put that in the value."
                ),
                aliases=("trimmer", "trimpot", "potentiometer", "potansiyometre", "preset",
                         "ayarlı direnç")),
    # The pot every kit has, on the panel or the box's lid and wired to the board: the pads
    # its three wires land in (``wire-3``), declared a potentiometer so the sheet draws one.
    CatalogPart("pot-panel", "Potentiometer 16 mm, panel mount", "passive", "wire-3",
                "A panel pot off the board on its three wires: CCW end, wiper, CW end",
                _legs("CCW", "W", "CW"), "potentiometer", value="B10K", ref_prefix="RV",
                source=(
                    "Taiwan Alpha 16 mm metal shaft series (RV16): drawn in its full "
                    "counter-clockwise position, its travel runs from terminal 1 to terminal 3, "
                    "and terminal 2 is the wiper"
                ),
                check=(
                    "Seen from the shaft with its tags at the bottom, they are CCW, W and CW "
                    "from the left. If it turns the wrong way, swap the CCW and CW wires, not "
                    "the wiper. Put its value, printed as B10K or A10K, in the value: B is "
                    "linear, A is the log taper a volume control wants."
                ),
                aliases=("potentiometer", "pot", "volume", "knob", "WH148", "RV16",
                         "potansiyometre",
                         "ayarlı direnç")),
    # The 9 mm pot of the kits, on the board with its shaft pointing up. Drawn at its LUGS,
    # not its frame: 10.6 mm across, so DRC measures what the board has to make room for.
    CatalogPart("rv09-pot", "RV09 potentiometer, 9 mm", "passive",
                "box-3x1-p1-r1-10.6x12.5x20-o0x-6.25",
                "Potentiometer with a 6 mm shaft standing 20 mm above the board: end, wiper, "
                "end, in a row of three pins",
                _legs("1", "W", "3"), "potentiometer", value="B10K", ref_prefix="RV",
                source=(
                    "Alps RK09K series drawing (Alps catalogue p.370, "
                    "mikrocontroller.net/attachment/74244/B400_ALPS-RK09K.pdf), read at high "
                    "zoom: pins 1, 2, 3 2.5 mm apart, the two lugs 10.6 mm outer to outer and "
                    "7 mm from the pin row, the frame 5.5 mm past the shaft's axis, the shaft "
                    "LM1 = 20 mm above the mounting surface, pins 3.2 mm and lugs 3.8 mm below "
                    "it. ASSUMPTION: the kit clones sold as RV09 follow the Alps RK09K pattern; "
                    "none of them publishes a drawing of its own, so measure yours against "
                    "this one. The 2.5 mm pin pitch against the board's 2.54 leaves the end "
                    "pins 0.04 mm off their holes, as the JST XH's does"
                ),
                check=(
                    "Snip the two lugs off flush with the frame before you solder it. They are "
                    "3.8 mm long against the pins' 3.2, so left on they hold the frame 0.6 mm "
                    "clear of the board and the pins stop short of the holes. The pins' 2.5 mm "
                    "pitch against the board's 2.54 puts the end pins 0.04 mm off their holes, "
                    "inside what a 1 mm hole has to spare. Its value is printed on it as B10K "
                    "or A10K: B is linear, A the log taper of a volume control."
                ),
                aliases=("potentiometer", "pot", "RV09", "RK09K", "9 mm pot", "volume",
                         "potansiyometre",
                         "ayarlı direnç")),
    CatalogPart("bourns-78f101j", "Bourns 78F101J axial inductor", "passive",
                "axial-4h-7.11x2.79",
                "100 uH RF choke, 165 mA, laid flat like a resistor",
                value="100uH", ref_prefix="L",
                source=(
                    "Bourns 78F series: the 78F101J's body 2.79 mm across and 7.11 mm long, "
                    "100 uH, 165 mA, 4.1 ohm"
                ),
                check="A larger inductance in this series is a larger body: measure yours.",
                aliases=("inductor", "choke", "bobin", "endüktans")),
    # The low-profile crystal that goes next to an ATmega or ATtiny on a perfboard, drawn at
    # Abracon's MAXIMA (11.5 x 5.0 x 3.5 mm) so DRC measures no smaller a part than the one in
    # the bag. NOT the tall HC-49/U of the ``xtal-hc49`` footprint: that can is 13.46 mm high.
    CatalogPart("crystal-hc49us", "Crystal, low can HC-49/S (HC-49/US)", "passive",
                "box-2x1-p2-r1-11.5x5x3.5",
                "Quartz crystal for a microcontroller's clock, the low can that comes in kits, "
                "3.5 mm tall, legs 4.88 mm apart",
                value="16MHz", ref_prefix="Y",
                source=(
                    "Abracon ABL series (HC49/US) datasheet, mechanical dimensions, read from "
                    "abracon.com/Resonators/ABL.pdf: can 11.5 mm long (10.3 mm without its "
                    "flange), 5.0 mm across, 3.5 mm high, legs 0.457 mm across and 4.88 +-0.20 "
                    "mm apart, 5.5 mm long at the least in bulk"
                ),
                check=(
                    "This is the LOW can, 3.5 mm tall, the one in most kits (HC-49/S, "
                    "HC-49/US); the tall HC-49/U, 13.46 mm, is the other entry. "
                    "Its legs are 4.88 mm apart against the board's 5.08 two holes over, so each "
                    "ends 0.10 mm off its hole, 0.20 mm at the drawing's worst, inside the "
                    "0.27 mm a 0.457 mm leg has to spare in a 1 mm hole. Its frequency is "
                    "printed on the can: put it in the value. Abracon sells an insulator tab "
                    "as an option, so a bare can is metal: keep it off bare copper."
                ),
                aliases=("crystal", "xtal", "quartz", "HC-49S", "HC49S", "16 MHz", "kristal")),

    # The TALL can, on the registry's ``xtal-hc49`` footprint: 13.46 mm high, standing on its
    # legs like a small tin. No maker drawing of it has been found: the can is the usual
    # published HC-49/U envelope and the footprint takes KiCad's HC-49/U model, so this is
    # the entry whose geometry a measurement of yours would settle.
    CatalogPart("crystal-hc49u", "Crystal, tall can HC-49/U", "passive", "xtal-hc49",
                "Quartz crystal for a microcontroller's clock, the tall can, 13.46 mm tall, "
                "legs 4.88 mm apart",
                value="16MHz", ref_prefix="Y",
                source=(
                    "The HC-49/U envelope as distributors print it (4.65 mm across, 13.46 mm "
                    "high) and KiCad's HC-49/U model for the 11.05 mm along its legs: some "
                    "makers print the length as 11.35 mm. No maker drawing was found, so "
                    "measure yours; the kit crystal is usually the low one, "
                    "``crystal-hc49us``"
                ),
                check=(
                    "This is the TALL can, 13.46 mm high. Most crystals in kits are the low one "
                    "(HC-49/S, HC-49/US), 3.5 mm: if yours is that, take the other entry. Its "
                    "legs are 4.88 mm apart against the board's 5.08 two holes over, so each "
                    "ends 0.10 mm off its hole. Its frequency is printed on the can: put it in "
                    "the value."
                ),
                aliases=("crystal", "xtal", "quartz", "HC-49", "HC49U", "tall crystal",
                         "16 MHz", "kristal")),
    # -- sensors ----------------------------------------------------------------------
    CatalogPart("lm35", "LM35", "sensor", "to92", "Temperature sensor, 10 mV per degree C",
                _legs("+VS", "VOUT", "GND"), ref_prefix="U",
                source=f"TI LM35 datasheet, LP package; {_TO92_ORDER}", check=_CHECK_LEGS),
    # The analog sensor of the official Arduino kit. Its datasheet draws the TO-92 from
    # BELOW, as the LM35's does, so the order is the same one read from the flat face.
    CatalogPart("tmp36", "TMP36", "sensor", "to92",
                "Temperature sensor, 750 mV at 25 degrees C and 10 mV for each degree, from "
                "2.7 V",
                _legs("+VS", "VOUT", "GND"), ref_prefix="U",
                source=(
                    "Analog Devices TMP35/36/37 datasheet (rev. F), figure 4: TO-92 seen from "
                    "below, pin 1 +VS, pin 2 VOUT, pin 3 GND; read from the copy at "
                    "dept.aem.umn.edu/~./faculty/flaten/ArduinoIntroSlides/Data Sheets/"
                    "TMP35_36_37.pdf, the maker's page being analog.com/TMP36; "
                    f"{_TO92_ORDER}"
                ),
                check=(
                    "It reads 500 mV at 0 degrees C and rises 10 mV a degree, so subtract the "
                    "500 mV before dividing by 10. Its datasheet draws the legs from below, so "
                    "from the left with the flat face towards you they are +VS, VOUT, GND. "
                    + _CHECK_LEGS
                ),
                aliases=("temperature sensor", "sıcaklık sensörü")),
    # The bare Vishay TCRT5000, an IR LED and a phototransistor in one housing. Its pins
    # are numbered here row by row, as a generated box's are: Vishay's footprint top view
    # has Coll. and A on one row and E and Cath. on the other, 5.5 mm across.
    CatalogPart("tcrt5000", "TCRT5000", "sensor", "box-2x2-p2-r1-10.3x5.9x7.2",
                "Reflective IR sensor: an IR LED and a phototransistor side by side, seeing 0.2 "
                "to 15 mm, best at 2.5",
                _legs("C", "A", "E", "K"), ref_prefix="U",
                source=(
                    "Vishay TCRT5000 datasheet (83760, rev 1.7): footprint top view, Coll. and A "
                    "on one row and E and Cath. on the other, 5.5 mm across and 2.54 along; "
                    "body 10.2 x 5.8 x 7 mm, +0.1/+0.1/+0.2; KiCad 10 "
                    "OptoDevice:Vishay_TCRT5000 for the model"
                ),
                check=(
                    "Its legs are 5.5 mm apart across and the holes 5.08: bend them in a little. "
                    "Its two snap-in clips are for 2.5 mm holes, so cut them off or let it stand "
                    "on them. The blue dome is the LED (A, K), which needs its series resistor; "
                    "the black one is the phototransistor (C, E)."
                ),
                aliases=("TCRT5000L", "reflective sensor", "IR sensor", "line sensor",
                         "line follower", "optical sensor", "kızılötesi sensör",
                         "çizgi sensörü", "çizgi izleyen robot", "line following robot",
                         "obstacle sensor", "engel sensörü")),
    CatalogPart("ds18b20", "DS18B20", "sensor", "to92",
                "Temperature sensor, 1-Wire, needs a 4.7k pull-up on DQ",
                _legs("GND", "DQ", "VDD"), ref_prefix="U",
                source=f"Analog Devices DS18B20 datasheet; {_TO92_ORDER}", check=_CHECK_LEGS,
                aliases=("thermometer", "termometre", "one-wire",)),
    # The hall sensors come in Allegro's UA case, a flat 4.2 x 3.1 mm SIP with its legs
    # 1.27 mm apart: bent out to the grid and drawn as the TO-92 they are sold beside, a
    # little larger than they are, which is the side DRC can afford to be wrong on.
    CatalogPart("a3144", "A3144", "sensor", "to92",
                "Hall-effect switch: its open-collector output pulls low when a magnet comes "
                "close",
                _legs("VCC", "GND", "OUT"), ref_prefix="U",
                source=(
                    "Allegro A3141-A3144 datasheet (27621.6A), UA package: 1 supply, 2 ground, "
                    "3 output, seen from the branded face; Diodes AH1806-P in KiCad "
                    f"Sensor_Magnetic, the same three in the same order; {_TO92_ORDER}"
                ),
                check=(
                    "Its output only pulls low: give OUT a pull-up resistor to VCC. Only one "
                    "pole of a magnet switches it: if nothing happens, turn the magnet round. "
                    + _CHECK_LEGS
                ),
                aliases=("hall sensor", "magnet sensor", "3144", "KY-003", "hall sensörü")),
    CatalogPart("ss49e", "SS49E", "sensor", "to92",
                "Linear Hall-effect sensor: about 2.5 V with no field, about 1.8 mV per gauss "
                "at 5 V",
                _legs("VCC", "GND", "VOUT"), ref_prefix="U",
                source=(
                    "SS49E datasheet V2.00 (2008), 3-pin SIP (UA): 1 Vcc, 2 GND, 3 Vout, and "
                    "2.25 to 2.75 V out at no field; Allegro A1301xUA in KiCad "
                    f"Sensor_Magnetic, the same three in the same order; {_TO92_ORDER}"
                ),
                check=_CHECK_LEGS,
                aliases=("linear hall", "hall sensor", "magnetic field sensor", "49E", "KY-035",
                         "hall sensörü", "KY-024")),
    # The bare sensors, four legs in a row on 2.54 mm and the body standing on them: a box
    # with the legs along its width, as wide and as thick as the sensor and as tall.
    CatalogPart("dht11", "DHT11", "sensor", "box-4x1-p1-r1-12x5.5x15.5",
                "Humidity and temperature sensor, 20-90 %RH, 0-50 degrees C, single wire",
                _legs("VDD", "DATA", "NC", "GND"), ref_prefix="U",
                source=(
                    "Aosong DHT11 datasheet (pins 1-4 left to right, grille towards you; a 5k "
                    "pull-up on DATA); body 15.5 x 12 x 5.5 mm, Adafruit 386; the legs "
                    "centred in its thickness, KiCad Sensor:Aosong_DHT11_5.5x12.0_P2.54mm"
                ),
                check=(
                    "Also sold on a small board with three pins, in more than one order: on "
                    "one of those, go by what the board itself has printed beside each pin."
                ),
                aliases=("thermometer", "termometre")),
    CatalogPart("dht22", "DHT22 (AM2302)", "sensor", "box-4x1-p1-r1-15.1x7.7x25.1-o0x1.4",
                "Humidity and temperature sensor, 0-100 %RH, -40 to 80 degrees C, single wire",
                _legs("VDD", "DATA", "NC", "GND"), value="DHT22", ref_prefix="U",
                source=(
                    "Aosong DHT22 datasheet: body 15.1 x 25.1 x 7.7 mm, pins 1-4 left to "
                    "right; how far the legs stand from its front, KiCad "
                    "Sensor:ASAIR_AM2302_P2.54mm_Vertical"
                ),
                check=(
                    "KiCad's AM2302 symbol calls pin 3 GND; Aosong's datasheet says it is not "
                    "connected, and so does this. Also sold on a small board with three pins: "
                    "on one of those, go by what the board itself has printed."
                ),
                aliases=("thermometer", "termometre")),
    # Its board stands up on its four pins, the transducers facing down the rows: a box as
    # wide as the board, as deep as it reaches -- the right-angle header's plastic 1.2 mm
    # behind the pins, the cans 12 mm out in front of the board (``moduleart.HC_SR04_BOARD``)
    # -- and 22.5 mm tall: the 20 mm board and 2.5 mm for its header's standoff, which is
    # not measured and errs on the tall side.
    CatalogPart("hc-sr04", "HC-SR04", "sensor", "box-4x1-p1-r1-45x16x22.5-o0x6.8",
                "Ultrasonic distance sensor, 2 cm to 4 m, 5 V; stands on its edge",
                _legs("VCC", "TRIG", "ECHO", "GND"), ref_prefix="U",
                source=(
                    "ElecFreaks HC-SR04 user guide: Vcc, Trig, Echo, GND left to right with "
                    "the transducers towards you; 45 x 20 x 15 mm; 5 V"
                ),
                check=(
                    "ECHO is a 5 V output: put a divider between it and a 3.3 V pin. The "
                    "transducers stand 12 mm out in front of the board and its header behind "
                    "it, as photographs of one show; how high the board stands on its pins is "
                    "an estimate."
                ),
                aliases=("ultrasonic", "sonar", "distance", "mesafe")),
    # The MPU-6050 board everybody sells: its eight names are printed on it and the same on
    # every one; nobody publishes a drawing of the board, so its size is the sellers'. VCC is
    # pin 1 at the anchor and the board stands ABOVE the row (``o0x-6.7``): seen from above,
    # a GY-521 with its header along the bottom edge reads VCC to INT left to right. Below
    # the row was its mirror image, and ``footprints.SUPERSEDED_FOOTPRINTS`` says so.
    # The PIR every kit has, on its three pins in a female header: its lens 16.3 mm over its
    # board, and its parts underneath clear of the board it plugs into.
    CatalogPart("hc-sr501", "HC-SR501 PIR motion sensor", "sensor",
                "mod-3x1-p1-r1-32x24x16.3-s8.5-o-0.7x9.2",
                "Passive infrared motion sensor: OUT goes to 3.3 V when something warm moves, "
                "for 5 s to 5 minutes",
                _legs("VCC", "OUT", "GND"), value="HC-SR501", ref_prefix="U",
                source=(
                    "TruSens HC-SR501 PIR Motion Detector sheet (Rapid 74-1108): +Power, "
                    "High/Low Output, GND on its underside, 5 to 20 V in and 3.3 V out, the "
                    "time 5 to 300 s; the board as moduleart's HC_SR501_MODULE measures it"
                ),
                check=(
                    "Feed it 5 to 20 V: below 5 V it does not work. Its two trimmers set how "
                    "long OUT stays high and how far it sees, 3 to 7 m, and its jumper whether "
                    "a new movement starts that time again (H) or not (L)."
                ),
                aliases=("PIR", "motion sensor", "SR501", "pyroelectric", "hareket sensörü")),
    # Adafruit's INA219 breakout, both revisions, read off Adafruit's own Eagle boards: the
    # same six pins in the same order, on boards of two sizes. The names are the nets the
    # header pads are on; the STEMMA QT board prints pin 1 as VIN.
    CatalogPart("adafruit-ina219", "Adafruit INA219 (original, 4 holes)", "sensor",
                "mod-6x1-p1-r1-25.4x22.24x8.5-s8.5-o-0.38x-8.33",
                "Current, voltage and power on I2C, through a 0.1 ohm shunt: up to 26 V and ±3.2 A",
                _legs("VCC", "GND", "SCL", "SDA", "VIN-", "VIN+"),
                value="Adafruit INA219", ref_prefix="U",
                source=(
                    "Adafruit INA219 Eagle board, Adafruit_INA219_CurPowerMonitor.brd (github "
                    "adafruit/Adafruit-INA219-Current-Sensor-PCB): the 25.4 x 22.24 mm board, the "
                    "header and the nets on it; TI INA219 datasheet SBOS448G (0x40 with A0 and A1 "
                    "low)"
                ),
                check=(
                    "VCC is the logic supply, 3 to 5 V. The current to measure goes in at VIN+ and "
                    "out at VIN-, on these pins or on the terminal block, which carries the same "
                    "two. Its address is 0x40 until A0 or A1 is bridged. Clones such as the purple "
                    "CJMCU-219 usually keep this header order; measure your board's size and header "
                    "position before placing. " + _MODULE_TOP
                ),
                aliases=("INA219", "INA219 module", "CJMCU-219", "current sensor", "power monitor",
                         "akım sensörü",
                         "voltmeter", "voltmetre")),
    CatalogPart("adafruit-ina219-stemma-qt", "Adafruit INA219 (STEMMA QT)", "sensor",
                "mod-6x1-p1-r1-25.4x20.32x8.5-s8.5-o0x-7.62",
                "Current, voltage and power on I2C, through a 0.1 ohm shunt: up to 26 V and ±3.2 A",
                _legs("VCC", "GND", "SCL", "SDA", "VIN-", "VIN+"),
                value="Adafruit INA219 STEMMA QT", ref_prefix="U",
                source=(
                    "Adafruit INA219 STEMMA QT Eagle board (github "
                    "adafruit/Adafruit-INA219-Current-Sensor-PCB): the 25.4 x 20.32 mm board, the "
                    "header and the nets on it; TI INA219 datasheet SBOS448G (0x40 with A0 and A1 "
                    "low)"
                ),
                check=(
                    "The board prints pin 1 as VIN: it is VCC, the logic supply, 3 to 5 V. The "
                    "current to measure goes in at VIN+ and out at VIN-, on these pins or on the "
                    "terminal block, which carries the same two. Its address is 0x40 until A0 or A1 "
                    "is bridged on the back, and the two STEMMA QT sockets carry the same I2C. " + _MODULE_TOP
                ),
                aliases=("INA219", "current sensor", "power monitor", "STEMMA QT", "Qwiic",
                         "akım sensörü", "voltmeter", "voltmetre", "ammeter", "ampermetre")),
    CatalogPart("adafruit-scd4x", "Adafruit SCD-40 / SCD-41 CO2 sensor (STEMMA QT)", "sensor",
                "mod-5x1-p1-r1-25.4x22.86x6.5-s8.5-o0x-8.89",
                "True CO2, temperature and humidity on I2C, address 0x62: five pins",
                _legs("VIN", "3Vo", "GND", "SCL", "SDA"), ref_prefix="U",
                value="Adafruit SCD-4x",
                source=(
                    "Adafruit's own Eagle board for its SCD-4x breakouts "
                    "(github.com/adafruit/Adafruit-SCD-4x-PCB, 'Adafruit SCD-41'): the 25.4 x "
                    "22.86 mm board, its 1 x 5 header and the names on its silkscreen (VIN 3Vo "
                    "GND SCL SDA), each pad's net checked against the board's nets, and "
                    "Adafruit's pinout page, which gives the SCD-40, SCD-41 and SCD-43 the same "
                    "pins; the sensor's 10.1 x 10.1 x 6.5 mm is Sensirion's"
                ),
                check=(
                    "VIN takes 3 to 5 V by the board's silkscreen. 3Vo is the output of the "
                    "board's 3.3 V regulator, good for at least 100 mA by Adafruit's guide. "
                    "The board's I2C logic is at 3.3 V by default, which works with 5 V "
                    "controllers; a solder jumper on the back moves it to VIN. SCL and SDA each "
                    "have a 10k pull-up, and the address is 0x62. The sensor takes its power "
                    "from VIN unless a second jumper is cut and bridged the other way. The "
                    "SCD-40 and the SCD-41 are the same board; the SCD-41 adds a wider range "
                    "and single-shot measurements. The two STEMMA QT sockets carry the same I2C "
                    "as the header, and the sensor stands 6.5 mm up. " + _MODULE_TOP
                ),
                aliases=("SCD-40", "SCD-41", "SCD40", "SCD41", "SCD4x", "CO2 sensor", "CO2",
                         "STEMMA QT", "Qwiic")),
    CatalogPart("gy-521", "GY-521 MPU-6050", "sensor", "mod-8x1-p1-r1-21.2x16.4x1.5-s8.5-o0x-6.7",
                "Accelerometer and gyroscope, three axes each, on I2C",
                _legs("VCC", "GND", "SCL", "SDA", "XDA", "XCL", "AD0", "INT"), ref_prefix="U",
                source=(
                    "The eight names as the board prints them; the 21.2 x 16.4 mm board as "
                    "sellers list it; the chip, InvenSense's MPU-6050 (I2C address 0x68 with AD0 "
                    "low, 0x69 high)"
                ),
                check=(
                    "VCC takes 3.3 to 5 V: the board has its own 3.3 V regulator. XDA and XCL are "
                    "for a second sensor and can stay open. Sellers give the board as 20 to 21.2 "
                    "by 15.5 to 16.4 mm: where the header sits on it and how tall its parts "
                    "stand are estimates."
                ),
                aliases=("MPU6050", "accelerometer", "gyroscope", "IMU", "ivmeölçer", "jiroskop")),
    # The receiver's body stands on its three legs with its dome facing down the rows, as
    # KiCad's model of Vishay's MINICAST package has it.
    CatalogPart("tsop38238", "TSOP38238", "sensor", "box-3x1-p1-r1-5.92x4.8x10.35-o0x1",
                "IR receiver for 38 kHz remote controls, 2.5 to 5.5 V",
                _legs("OUT", "GND", "VS"), ref_prefix="U",
                source=(
                    "Vishay TSOP382 datasheet: 1 OUT, 2 GND, 3 VS; the MINICAST body as KiCad "
                    "OptoDevice:Vishay_MINICAST-3Pin and its model measure it"
                ),
                check=(
                    "The VS1838B in kits is usually pinned the same, OUT, GND, VCC from the "
                    "left with the dome towards you, but not always: check yours."
                ),
                aliases=("infrared", "IR receiver", "remote", "VS1838B", "kızılötesi", "kumanda")),
    # A light-dependent resistor standing on its legs, as KiCad's model of the 5 x 4.1 mm
    # cell has it; its legs are 3 mm apart and bend in to holes one apart.
    CatalogPart("gl5528", "GL5528 photoresistor (LDR)", "sensor", "box-2x1-p1-r1-5x4.1x4",
                "Light-dependent resistor: 10 to 20 kohm at 10 lux, 1 Mohm in the dark",
                value="GL5528", ref_prefix="R",
                source=(
                    "Senba GL55 series datasheet (the GL5528's resistances); the 5 x 4.1 mm "
                    "cell and its height from KiCad's R_LDR_5.0x4.1mm_P3mm_Vertical model"
                ),
                check=(
                    "Its legs are 3 mm apart: bend each a quarter of a millimetre in to the "
                    "holes drawn. Either way round works."
                ),
                aliases=("ldr", "photoresistor", "light sensor", "ışık sensörü", "fotodirenç", "fotosel",
                         "photocell")),
    # The epoxy-bead thermistor of the kits (MF52, as APR draws it), on its two wires. Its
    # drawing gives the bead's width D and thickness T as maxima and the bead-to-bump length
    # L1 as a maximum, and never says how high a builder leaves it: drawn at those maxima, so
    # DRC measures the largest part the datasheet allows.
    CatalogPart("ntc-mf52", "NTC thermistor (MF52 bead)", "sensor",
                "box-2x1-p1-r1-3.8x2.5x9.5",
                "Epoxy-bead thermistor, 10,000 ohm at 25 degrees C, its resistance falling as it "
                "warms",
                value="NTC", ref_prefix="RT",
                source=(
                    "APR MF52 datasheet, p.2 'Outlook and Dimension', model A (tinned steel "
                    "wire): bead at most 3.8 wide (D) and 2.5 thick (T), wires 0.5 +-0.1 mm "
                    "thick, 2.5 +-0.5 mm apart (F) and 12 mm long at least; the drawing is not to "
                    "scale and prints no bead length, so the 9.5 mm height is its L1 maximum "
                    "(bead end to the bump on the wires), an upper bound and not a seat. Model "
                    "E (2.8 mm, 2.0 +-0.5 mm apart) prints no thickness and is not drawn."
                ),
                check=(
                    "Its wires are 2.5 mm apart and the holes 2.54, inside the drawing's "
                    "+-0.5. The resistance and the B value are in its part number, not on the "
                    "bead: measure it, about 10 kohm at 25 degrees C. How high the bead stands "
                    "is yours to choose and it is drawn at the longest the datasheet allows, "
                    "9.5 mm; leave less wire above the board and it stands lower."
                ),
                aliases=("thermistor", "NTC", "MF52", "temperature sensor",
                         "termistör", "sıcaklık sensörü")),
    # -- displays ---------------------------------------------------------------------
    CatalogPart("ssd1306-i2c-gnd-vcc", "SSD1306 OLED 0.96in I2C (GND VCC SCL SDA)", "display",
                _OLED_FOOTPRINT, "128 x 64 OLED on I2C, pins printed GND, VCC, SCL, SDA",
                _legs("GND", "VCC", "SCL", "SDA"), value="SSD1306 OLED", ref_prefix="U",
                source=_OLED_SOURCE, check=_OLED_CHECK, aliases=("oled", "display", "screen")),
    CatalogPart("ssd1306-i2c-vcc-gnd", "SSD1306 OLED 0.96in I2C (VCC GND SCL SDA)", "display",
                _OLED_FOOTPRINT, "128 x 64 OLED on I2C, pins printed VCC, GND, SCL, SDA",
                _legs("VCC", "GND", "SCL", "SDA"), value="SSD1306 OLED", ref_prefix="U",
                source=_OLED_SOURCE, check=_OLED_CHECK, aliases=("oled", "display", "screen")),
    CatalogPart("sh1106-i2c-vcc-gnd", "SH1106 OLED 1.3in I2C (VCC GND SCL SDA)", "display",
                _OLED13_FOOTPRINT, "128 x 64 OLED on I2C, the larger one, pins printed VCC, GND, SCL, SDA",
                _legs("VCC", "GND", "SCL", "SDA"), value="SH1106 OLED", ref_prefix="U",
                source=_OLED13_SOURCE, check=_OLED13_CHECK, aliases=("oled", "display", "screen", "1.3 inch")),
    CatalogPart("sh1106-i2c-gnd-vcc", "SH1106 OLED 1.3in I2C (GND VCC SCL SDA)", "display",
                _OLED13_FOOTPRINT, "128 x 64 OLED on I2C, the larger one, pins printed GND, VCC, SCL, SDA",
                _legs("GND", "VCC", "SCL", "SDA"), value="SH1106 OLED", ref_prefix="U",
                source=_OLED13_SOURCE, check=_OLED13_CHECK, aliases=("oled", "display", "screen", "1.3 inch")),
    # The classic 16 x 2 on its 1 x 16 header, pin 1 at the left of the top edge, standing
    # on its own pins as KiCad's model of Winstar's WC1602A stands.
    CatalogPart("lcd-1602", "16x2 character LCD (HD44780)", "display",
                "box-16x1-p1-r1-80x36x15-o12.95x15.5",
                "Two lines of 16 characters, 5 V, on a 16-pin header",
                _legs("VSS", "VDD", "VO", "RS", "RW", "E", "D0", "D1", "D2", "D3", "D4", "D5",
                      "D6", "D7", "A", "K"),
                value="LCD 16x2", ref_prefix="U",
                source=(
                    "KiCad Display:WC1602A footprint and Display_Character:WC1602A symbol "
                    "(Winstar WC1602A: the 80 x 36 mm module, the header, the names), and the "
                    "15 mm it stands from KiCad's WC1602A model"
                ),
                check=(
                    "VO sets the contrast: a 10k pot across VDD and VSS with its wiper on VO. A "
                    "and K are the backlight. A few modules put those two before pin 1: count "
                    "from the pin marked 1. On an I2C backpack it is a different part."
                ),
                aliases=("1602", "HD44780", "character display")),
    # Kingbright's 0.56 inch digits are pinned like a DIP under a block, which is what
    # ``-ccw`` says: on the board the pins run down one column and back up the other, and
    # the part reads upright turned so that pin 1 is at its bottom left.
    CatalogPart("sa56-11", "SA56-11 7-segment digit (common anode)", "display",
                _DIGIT_FOOTPRINT, "One 0.56 inch digit, common anode, decimal point at the right",
                _legs("e", "d", "CA", "c", "DP", "b", "a", "CA", "f", "g"),
                value="SA56-11", ref_prefix="U",
                source=(
                    "Kingbright SA56-11EWA and SA56-11GWA datasheets: 1 e, 2 d, 3 and 8 the "
                    "common anode, 4 c, 5 DP, 6 b, 7 a, 9 f, 10 g; 12.7 x 19.05 x 8 mm, the "
                    "rows 15.24 mm apart. Drawn from KiCad's model of Lite-On's LTS-6760, the "
                    "same package pad for pad"
                ),
                check=_DIGIT_CHECK,
                aliases=(*_DIGIT_ALIASES, "SA56-11EWA", "SA56-11GWA")),
    CatalogPart("sc56-11", "SC56-11 7-segment digit (common cathode)", "display",
                _DIGIT_FOOTPRINT,
                "One 0.56 inch digit, common cathode, decimal point at the right",
                _legs("e", "d", "CC", "c", "DP", "b", "a", "CC", "f", "g"),
                value="SC56-11", ref_prefix="U",
                source=(
                    "Kingbright SC56-11EWA and SC56-11GWA datasheets: 1 e, 2 d, 3 and 8 the "
                    "common cathode, 4 c, 5 DP, 6 b, 7 a, 9 f, 10 g; 12.7 x 19.05 x 8 mm, the "
                    "rows 15.24 mm apart. Drawn from KiCad's model of Lite-On's LTS-6760, the "
                    "same package pad for pad"
                ),
                check=_DIGIT_CHECK,
                aliases=(*_DIGIT_ALIASES, "SC56-11EWA", "SC56-11GWA")),
    CatalogPart("led-bargraph-10", "LED bar graph, 10 segments", "display",
                "box-2x10-p3-r1-10.5x26.2x6.1-ccw",
                "Ten separate LEDs in one block, for a level or a scale: anodes down one side, "
                "cathodes down the other",
                _legs(*(f"A{n}" for n in range(1, 11)), *(f"K{n}" for n in range(10, 0, -1))),
                value="HDSP-4830", ref_prefix="U",
                source=(
                    "Hewlett-Packard HLCP-J100/HDSP-48xx technical data: pins 1 to 10 the anodes "
                    "of segments a to j, 11 to 20 their cathodes from j back to a; 25.4 x 10.16 "
                    "x 6.1 mm, the rows 7.62 mm apart; 2.1 V at 20 mA, 30 mA at most. Drawn from "
                    "KiCad's HDSP-4830, and as large as that is with the tongues at its ends"
                ),
                check=(
                    "Each segment needs its own resistor. Unbranded ten-segment bars are usually "
                    "pinned the same, but which side is the anodes differs: light one segment "
                    "with a 3 V coin cell before soldering."
                ),
                aliases=("bargraph", "bar graph", "LED bar", "level meter", "VU meter", "HDSP-4830",
                         "LED çubuk", "LED çubuğu", "seviye göstergesi", "bar gösterge")),
    CatalogPart("ca56-12", "CA56-12 4-digit 7-segment (common anode)", "display",
                _FOUR_DIGITS_FOOTPRINT,
                "Four 0.56 inch digits, lit in turn: one common anode per digit",
                _legs("e", "d", "DP", "c", "g", "DIG4", "b", "DIG3", "DIG2", "f", "a", "DIG1"),
                value="CA56-12", ref_prefix="U",
                source=f"Kingbright CA56-12EWA datasheet: {_FOUR_DIGITS_PINS}",
                check=_FOUR_DIGITS_CHECK,
                aliases=(*_DIGIT_ALIASES, "CA56-12EWA")),
    CatalogPart("cc56-12", "CC56-12 4-digit 7-segment (common cathode)", "display",
                _FOUR_DIGITS_FOOTPRINT,
                "Four 0.56 inch digits, lit in turn: one common cathode per digit",
                _legs("e", "d", "DP", "c", "g", "DIG4", "b", "DIG3", "DIG2", "f", "a", "DIG1"),
                value="CC56-12", ref_prefix="U",
                source=f"Kingbright CC56-12EWA datasheet: {_FOUR_DIGITS_PINS}",
                check=_FOUR_DIGITS_CHECK,
                aliases=(*_DIGIT_ALIASES, "CC56-12EWA")),
    CatalogPart("lcd-1602-i2c", "LCD1602 with I2C backpack (on a header)", "display",
                "hdr-1x4",
                "16x2 character LCD driven over I2C by a PCF8574. Its cable plugs into this "
                "4-pin header: GND VCC SDA SCL from pin 1",
                _legs("GND", "VCC", "SDA", "SCL"), value="LCD1602 I2C", ref_prefix="J",
                source=(
                    "ShillehTek PCF8574 I2C adapter for 1602/2004 LCD manual (the header: GND, "
                    "VCC, SDA, SCL); NXP PCF8574 datasheet (addresses 0x20 to 0x27, 0x38 to "
                    "0x3F on the PCF8574A)"
                ),
                check=(
                    "It answers at 0x27 with a PCF8574 or 0x3F with a PCF8574A: try both if it "
                    "stays blank, and turn its contrast trimmer before deciding it is dead. "
                    + _CABLED_CHECK
                ),
                aliases=("I2C LCD", "LCD I2C", "PCF8574 backpack", "1602 I2C", "LCD backpack")),
    CatalogPart("max7219-matrix", "MAX7219 8x8 LED matrix module (on a header)", "display",
                "hdr-1x5",
                "8x8 LED matrix driven by a MAX7219. Its cable plugs into this 5-pin header: "
                "VCC GND DIN CS CLK from pin 1",
                _legs("VCC", "GND", "DIN", "CS", "CLK"), value="MAX7219 8x8", ref_prefix="J",
                source=(
                    "SunFounder Raphael kit, MAX7219 module (VCC, GND, DIN, CS, CLK; the left "
                    "header the input, the right one the output to the next module); Maxim "
                    "MAX7219 datasheet"
                ),
                check=(
                    "It has a header at each end: the cable goes on the one marked DIN, the "
                    "other is its output to the next matrix. Its inputs ask for 3.5 V: most hear a 3.3 V "
                    "controller, and one that does not needs a level shifter. " + _CABLED_CHECK
                ),
                aliases=("LED matrix", "dot matrix", "8x8 matrix", "FC-16", "LED matris")),
    CatalogPart("max7219-matrix-4", "MAX7219 8x32 LED matrix, four in one (on a header)", "display",
                "hdr-1x5",
                "Four 8x8 LED matrices in a row for words that scroll, each driven by a MAX7219. Its "
                "cable plugs into this 5-pin header: VCC GND DIN CS CLK from pin 1",
                _legs("VCC", "GND", "DIN", "CS", "CLK"), value="MAX7219 8x32", ref_prefix="J",
                source=(
                    "MD_MAX72XX library, FC-16 modules (DIN at the right end seen upright, the "
                    "first chip there); sellers' listings, 128 x 32 mm; Maxim MAX7219 datasheet"
                ),
                check=(
                    "The cable goes on the end marked DIN. With every dot lit at full brightness it "
                    "asks for more than a USB port gives, so keep it dim. Its inputs ask for 3.5 V: most "
                    "hear a 3.3 V controller, and one that does not needs a level shifter. " + _CABLED_CHECK
                ),
                aliases=("LED matrix", "dot matrix", "8x32 matrix", "FC-16", "scrolling text", "LED matris", "kayan yazı")),
    CatalogPart("tm1637-display", "TM1637 4-digit display module (on a header)", "display",
                "hdr-1x4",
                "Four-digit 7-segment display driven by a TM1637. Its cable plugs into this "
                "4-pin header: CLK DIO VCC GND from pin 1",
                _legs("CLK", "DIO", "VCC", "GND"), value="TM1637", ref_prefix="J",
                source=(
                    "ProtoSupplies TM1637 4-Digit 7-Segment Display Module (DSP-6), module "
                    "connections: CLK, DIO, VCC, GND; Titan Micro TM1637 datasheet"
                ),
                check="CLK and DIO are not interchangeable. " + _CABLED_CHECK,
                aliases=("TM1637", "4 digit display", "clock display", "7-segment module")),
    # -- integrated circuits ------------------------------------------------------------
    CatalogPart("ne555", "NE555", "ic", "dip-8", "Timer",
                _legs("GND", "TRIG", "OUT", "RESET", "CTRL", "THR", "DIS", "VCC"),
                ref_prefix="U", source="TI NE555 datasheet, P package",
                aliases=("555", "zamanlayıcı")),
    CatalogPart("lm358", "LM358", "ic", "dip-8", "Dual op-amp, single supply",
                _legs("OUT1", "IN1-", "IN1+", "GND", "IN2+", "IN2-", "OUT2", "VCC"),
                ref_prefix="U", source="TI LM358 datasheet, P package",
                aliases=_OP_AMP),
    CatalogPart("lm393", "LM393", "ic", "dip-8", "Dual comparator, open-collector outputs",
                _legs("OUT1", "IN1-", "IN1+", "GND", "IN2+", "IN2-", "OUT2", "VCC"),
                ref_prefix="U", source="TI LM393 datasheet, P package"),
    CatalogPart("6n137", "6N137", "ic", "dip-8", "High-speed optocoupler, 10 Mbit/s",
                _legs("NC", "A", "K", "NC", "GND", "VO", "VE", "VCC"),
                ref_prefix="U", source="Broadcom 6N137 datasheet",
                aliases=("opto-isolator",
                         "optokuplör", "optik izolatör")),
    CatalogPart("pc817", "PC817", "ic", "dip-4", "Optocoupler, transistor output",
                _legs("A", "K", "E", "C"), ref_prefix="U", source="Sharp PC817 datasheet",
                aliases=("opto-isolator",
                         "optokuplör", "optik izolatör")),
    # The optocoupler of the official Arduino kit: a PC817 with its base brought out.
    CatalogPart("4n35", "4N35", "ic", "dip-6",
                "Optocoupler with the transistor's base brought out, CTR over 100 %, 5000 V "
                "isolation",
                _legs("A", "K", "NC", "E", "C", "B"), ref_prefix="U",
                source=(
                    "Vishay 4N35 / 4N36 / 4N37 datasheet (81181, rev 1.2), page 1: top view, "
                    "pins 1 to 3 down the left (anode, cathode, no connection), 4 to 6 up the "
                    "right (emitter, collector, base)"
                ),
                check=(
                    "Pin 3 is not connected. Pin 6, the base, is brought out for those who "
                    "want it: leave it open if you do not."
                ),
                aliases=("opto-isolator", "optocoupler", "optokuplör",
                         "optik izolatör")),
    CatalogPart("4n25", "4N25", "ic", "dip-6",
                "Optocoupler with the transistor's base brought out, CTR over 20 %, 5000 V "
                "isolation",
                _legs("A", "K", "NC", "E", "C", "B"), ref_prefix="U",
                source="Vishay 4N25 to 4N28 datasheet (83725): pinned as the 4N35",
                check=(
                    "Pin 3 is not connected. Pin 6, the base, is brought out for those who "
                    "want it: leave it open if you do not."
                ),
                aliases=("4N26", "4N27", "4N28", "opto-isolator",
                         "optokuplör", "optik izolatör")),
    CatalogPart("mcp2551", "MCP2551", "ic", "dip-8", "CAN transceiver, 5 V, 1 Mbit/s",
                _legs("TXD", "VSS", "VDD", "RXD", "VREF", "CANL", "CANH", "RS"),
                ref_prefix="U", source="Microchip MCP2551 datasheet, PDIP"),
    CatalogPart("max485", "MAX485", "ic", "dip-8", "RS-485 transceiver, half duplex, 5 V",
                _legs("RO", "RE", "DE", "DI", "GND", "A", "B", "VCC"),
                ref_prefix="U", source="Analog Devices MAX485 datasheet, PDIP"),
    CatalogPart("tl072", "TL072", "ic", "dip-8",
                "Dual JFET-input op-amp, low noise, for a split supply",
                _legs("OUT1", "IN1-", "IN1+", "V-", "IN2+", "IN2-", "OUT2", "V+"),
                ref_prefix="U", source="TI TL07x datasheet, P package",
                aliases=_OP_AMP,
                check=(
                    "Not a rail-to-rail part: on one low supply its inputs and its output cannot "
                    "come near either rail. The LM358 is the single-supply one."
                )),
    CatalogPart("lm386", "LM386", "ic", "dip-8",
                "Audio power amplifier, 0.3 to 1 W, gain 20 to 200",
                _legs("GAIN", "IN-", "IN+", "GND", "VOUT", "VS", "BYPASS", "GAIN"),
                ref_prefix="U", source="TI LM386 datasheet, P package",
                check=(
                    "Pins 1 and 8 are both GAIN: left open the gain is 20, and 10 uF between "
                    "them makes it 200."
                ),
                aliases=("audio amplifier", "power amplifier", "speaker amplifier",
                         "ses amplifikatörü", "ses yükselteci", "amfi", "ses amfisi", "kulaklık", "headphone")),
    CatalogPart("attiny85", "ATtiny85", "ic", "dip-8", "8-bit AVR, 8 kB flash, five I/O pins",
                _legs("RESET", "PB3", "PB4", "GND", "PB0", "PB1", "PB2", "VCC"),
                ref_prefix="U", source="Microchip ATtiny25/45/85 datasheet, PDIP",
                aliases=("microcontroller", "mikrodenetleyici")),
    CatalogPart("ds1307", "DS1307", "ic", "dip-8",
                "Real-time clock, I2C, with battery backup, 5 V",
                _legs("X1", "X2", "VBAT", "GND", "SDA", "SCL", "SQW/OUT", "VCC"),
                ref_prefix="U", source="Analog Devices DS1307 datasheet, PDIP",
                check=(
                    "X1 and X2 take a 32.768 kHz crystal made for 12.5 pF. With no coin cell, "
                    "VBAT goes to GND."
                ),
                aliases=("RTC",)),
    CatalogPart("24lc256", "24LC256", "ic", "dip-8", "EEPROM, 256 kbit (32 kB), I2C",
                _legs("A0", "A1", "A2", "VSS", "SDA", "SCL", "WP", "VCC"),
                ref_prefix="U", source="Microchip 24AA256/24LC256 datasheet, PDIP",
                check="WP to VSS lets it be written; A0-A2 set its address.",
                aliases=("24C256", "AT24C256")),
    CatalogPart("lm324", "LM324", "ic", "dip-14", "Quad op-amp, single supply",
                _legs("OUT1", "IN1-", "IN1+", "VCC", "IN2+", "IN2-", "OUT2",
                      "OUT3", "IN3-", "IN3+", "GND", "IN4+", "IN4-", "OUT4"),
                ref_prefix="U", source="TI LM324 datasheet, N package",
                aliases=_OP_AMP,
                check="VCC is pin 4 and GND pin 11, not the corners."),
    CatalogPart("74hc165", "74HC165", "ic", "dip-16", "8-bit shift register, parallel in, serial out",
                _legs("SH/LD", "CLK", "E", "F", "G", "H", "~QH", "GND",
                      "QH", "SER", "A", "B", "C", "D", "CLKINH", "VCC"),
                ref_prefix="U", source="TI SN74HC165 datasheet, N package",
                check=(
                    "Pin 7 is QH inverted. The output to read, and to chain the next one from, "
                    "is pin 9."
                )),
    CatalogPart("cd4017", "CD4017", "ic", "dip-16", "Decade counter with ten decoded outputs",
                _legs("Q5", "Q1", "Q0", "Q2", "Q6", "Q7", "Q3", "VSS",
                      "Q8", "Q4", "Q9", "COUT", "INH", "CLK", "RESET", "VDD"),
                ref_prefix="U", source="TI CD4017B datasheet, E package",
                check="The outputs are not in order round the package: Q0 is pin 3."),
    CatalogPart("pcf8574", "PCF8574", "ic", "dip-16",
                "8-bit I/O expander, I2C (the chip on an LCD's I2C backpack)",
                _legs("A0", "A1", "A2", "P0", "P1", "P2", "P3", "VSS",
                      "P4", "P5", "P6", "P7", "INT", "SCL", "SDA", "VDD"),
                ref_prefix="U", source="NXP PCF8574/PCF8574A datasheet, DIP16",
                check=(
                    "The PCF8574A is pinned the same and answers at another address "
                    "(0x38-0x3F, not 0x20-0x27)."
                ),
                aliases=("port expander",)),
    CatalogPart("mcp3008", "MCP3008", "ic", "dip-16", "8-channel 10-bit ADC, SPI",
                _legs("CH0", "CH1", "CH2", "CH3", "CH4", "CH5", "CH6", "CH7",
                      "DGND", "CS/SHDN", "DIN", "DOUT", "CLK", "AGND", "VREF", "VDD"),
                ref_prefix="U", source="Microchip MCP3004/3008 datasheet, PDIP",
                aliases=("analog to digital",)),
    CatalogPart("74hc595", "74HC595", "ic", "dip-16", "8-bit shift register, latched outputs",
                _legs("QB", "QC", "QD", "QE", "QF", "QG", "QH", "GND",
                      "QH'", "SRCLR", "SRCLK", "RCLK", "OE", "SER", "QA", "VCC"),
                ref_prefix="U", source="TI SN74HC595 datasheet, N package"),
    CatalogPart("uln2003a", "ULN2003A", "ic", "dip-16",
                "Seven Darlington sinks, 50 V, 500 mA, with flyback diodes",
                _legs("IN1", "IN2", "IN3", "IN4", "IN5", "IN6", "IN7", "GND",
                      "COM", "OUT7", "OUT6", "OUT5", "OUT4", "OUT3", "OUT2", "OUT1"),
                ref_prefix="U", source="TI ULN2003A datasheet, N package",
                aliases=("stepper", "28BYJ-48")),
    CatalogPart("l293d", "L293D", "ic", "dip-16", "Dual H-bridge, 600 mA, with clamp diodes",
                _legs("EN12", "1A", "1Y", "GND", "GND", "2Y", "2A", "VCC2",
                      "EN34", "3A", "3Y", "GND", "GND", "4Y", "4A", "VCC1"),
                ref_prefix="U", source="TI L293D datasheet, NE package",
                aliases=("motor driver", "robot"),
                check="The four GND pins are also its heatsink: solder them to a copper area."),
    CatalogPart("mcp2515", "MCP2515", "ic", "dip-18", "CAN controller, SPI",
                _legs("TXCAN", "RXCAN", "CLKOUT", "TX0RTS", "TX1RTS", "TX2RTS", "OSC2",
                      "OSC1", "VSS", "RX1BF", "RX0BF", "INT", "SCK", "SI", "SO", "CS",
                      "RESET", "VDD"),
                ref_prefix="U", source="Microchip MCP2515 datasheet, PDIP"),
    CatalogPart("uln2803a", "ULN2803A", "ic", "dip-18",
                "Eight Darlington sinks, 50 V, 500 mA, with flyback diodes",
                _legs("IN1", "IN2", "IN3", "IN4", "IN5", "IN6", "IN7", "IN8", "GND",
                      "COM", "OUT8", "OUT7", "OUT6", "OUT5", "OUT4", "OUT3", "OUT2", "OUT1"),
                ref_prefix="U", source="TI ULN2803A datasheet, N package"),
    CatalogPart("74hc245", "74HC245", "ic", "dip-20",
                "Octal bus transceiver (74HCT245 for 3.3 V in, 5 V out)",
                _legs("DIR", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "GND",
                      "B8", "B7", "B6", "B5", "B4", "B3", "B2", "B1", "OE", "VCC"),
                ref_prefix="U", source="TI SN74HC245 datasheet, N package"),
    CatalogPart("max7219", "MAX7219", "ic", "dip-24",
                "LED display driver: eight 7-segment digits or an 8 x 8 matrix, serial in",
                _legs("DIN", "DIG0", "DIG4", "GND", "DIG6", "DIG2", "DIG3", "DIG7", "GND",
                      "DIG5", "DIG1", "LOAD", "CLK", "SEGA", "SEGF", "SEGB", "SEGG", "ISET",
                      "V+", "SEGC", "SEGE", "SEGDP", "SEGD", "DOUT"),
                ref_prefix="U",
                source="Analog Devices MAX7219/MAX7221 datasheet, 24-pin narrow PDIP (0.3 inch)",
                check=(
                    "Both GND pins have to be wired. A resistor from ISET to V+, 9.53k or more, "
                    "sets the segment current. Its inputs ask for 3.5 V: most hear a 3.3 V "
                    "controller, and one that does not needs a level shifter."
                ),
                aliases=("LED matrix", "seven segment")),
    CatalogPart("atmega328p", "ATmega328P", "ic", "dip-28", "8-bit AVR, the Arduino Uno's",
                _legs("RESET", "RXD", "TXD", "PD2", "PD3", "PD4", "VCC", "GND", "XTAL1",
                      "XTAL2", "PD5", "PD6", "PD7", "PB0", "PB1", "PB2", "MOSI", "MISO",
                      "SCK", "AVCC", "AREF", "GND", "PC0", "PC1", "PC2", "PC3", "PC4", "PC5"),
                ref_prefix="U", source="Microchip ATmega328P datasheet, PDIP",
                aliases=("microcontroller", "mikrodenetleyici")),
    CatalogPart("mcp23017", "MCP23017", "ic", "dip-28", "16-bit I/O expander, I2C",
                _legs("GPB0", "GPB1", "GPB2", "GPB3", "GPB4", "GPB5", "GPB6", "GPB7",
                      "VDD", "VSS", "NC", "SCL", "SDA", "NC", "A0", "A1", "A2", "RESET",
                      "INTB", "INTA", "GPA0", "GPA1", "GPA2", "GPA3", "GPA4", "GPA5", "GPA6",
                      "GPA7"),
                ref_prefix="U", source="Microchip MCP23017 datasheet DS20001952, SP package",
                check=(
                    "RESET has no pull-up of its own: tie it to VDD or the chip stays in reset. "
                    "GPA7 and GPB7 are outputs only."
                ),
                aliases=("port expander",)),
    # The 74HC gates and the 4000 series: pinned by TI, and named gate by gate, 1A and 1B
    # into 1Y, as TI names the 74HC ones (KiCad's units group the same pins the same way).
    CatalogPart("74hc00", "74HC00", "ic", "dip-14", "Quad 2-input NAND gate",
                _QUAD_GATE, ref_prefix="U", source="TI SN74HC00 datasheet, N package",
                check=_UNUSED_INPUTS, aliases=("nand", "logic gate", "mantık kapısı")),
    CatalogPart("74hc04", "74HC04", "ic", "dip-14", "Hex inverter",
                _HEX_INVERTER, ref_prefix="U", source="TI SN74HC04 datasheet, N package",
                check=_UNUSED_INPUTS, aliases=("not", "inverter", "logic gate", "mantık kapısı")),
    CatalogPart("74hc08", "74HC08", "ic", "dip-14", "Quad 2-input AND gate",
                _QUAD_GATE, ref_prefix="U", source="TI SN74HC08 datasheet, N package",
                check=_UNUSED_INPUTS, aliases=("and", "logic gate", "mantık kapısı",
                         "AND gate", "ve kapısı")),
    CatalogPart("74hc14", "74HC14", "ic", "dip-14",
                "Hex inverter with Schmitt-trigger inputs: debouncing, slow edges, oscillators",
                _HEX_INVERTER, ref_prefix="U", source="TI SN74HC14 datasheet, N package",
                check=_UNUSED_INPUTS, aliases=("schmitt", "inverter", "debounce")),
    CatalogPart("74hc32", "74HC32", "ic", "dip-14", "Quad 2-input OR gate",
                _QUAD_GATE, ref_prefix="U", source="TI SN74HC32 datasheet, N package",
                check=_UNUSED_INPUTS, aliases=("or", "logic gate", "mantık kapısı",
                         "OR gate", "veya kapısı")),
    CatalogPart("74hc86", "74HC86", "ic", "dip-14", "Quad 2-input XOR gate",
                _QUAD_GATE, ref_prefix="U", source="TI SN74HC86 datasheet, N package",
                check=_UNUSED_INPUTS, aliases=("xor", "logic gate", "mantık kapısı")),
    CatalogPart("74hc138", "74HC138", "ic", "dip-16",
                "3-to-8 line decoder, the chosen output goes low",
                _legs("A", "B", "C", "~G2A", "~G2B", "G1", "Y7", "GND",
                      "Y6", "Y5", "Y4", "Y3", "Y2", "Y1", "Y0", "VCC"),
                ref_prefix="U", source="TI SN74HC138 datasheet, N package",
                check=(
                    "An output is chosen only while G1 is high and G2A and G2B are both low: "
                    "tie them so, or every output stays high. The outputs are not in order "
                    "round the package: Y0 is pin 15 and Y7 pin 7."
                ),
                aliases=("decoder", "demultiplexer")),
    CatalogPart("74hc4051", "74HC4051", "ic", "dip-16",
                "8-channel analogue multiplexer: one common pin to any of eight",
                _legs("A4", "A6", "COM", "A7", "A5", "~E", "VEE", "GND",
                      "S2", "S1", "S0", "A3", "A0", "A1", "A2", "VCC"),
                ref_prefix="U", source="TI CD74HC4051 datasheet, E package",
                check=(
                    "VEE (pin 7) goes to GND unless the signals swing below ground, and E (pin "
                    "6) low turns the switch on. The channels are not in order round the "
                    "package: A0 is pin 13."
                ),
                aliases=("multiplexer", "mux", "analog")),
    CatalogPart("cd4051", "CD4051B", "ic", "dip-16",
                "8-channel analogue multiplexer, 3 to 18 V: one common pin to any of eight",
                _legs("A4", "A6", "COM", "A7", "A5", "INH", "VEE", "VSS",
                      "C", "B", "A", "A3", "A0", "A1", "A2", "VDD"),
                ref_prefix="U",
                source="TI CD4051B datasheet, N package; its CH0 to CH7 are A0 to A7 here, as on the 74HC4051",
                check=(
                    "VEE (pin 7) goes to GND unless the signals swing below ground, and INH (pin "
                    "6) low turns the switch on. The channels are not in order round the "
                    "package: A0 is pin 13."
                ),
                aliases=("4051", "HEF4051", "multiplexer", "mux", "analog")),
    CatalogPart("cd4053", "CD4053B", "ic", "dip-16",
                "Three analogue changeover switches, 3 to 18 V, each with a select pin of its own",
                _legs("BY", "BX", "CY", "CCOM", "CX", "INH", "VEE", "VSS",
                      "C", "B", "A", "AX", "AY", "ACOM", "BCOM", "VDD"),
                ref_prefix="U",
                source="TI CD4053B datasheet, table 4-3; its common OUT/IN pins are ACOM, BCOM and CCOM here",
                check=(
                    "A low joins ACOM to AX and a high joins it to AY; B and C do the same with theirs. "
                    "INH (pin 6) goes to GND, and VEE (pin 7) too unless the signals swing below ground."
                ),
                aliases=("4053", "HEF4053", "multiplexer", "mux", "analog switch", "SPDT",
                         "bypass", "analog anahtar")),
    CatalogPart("cd4011", "CD4011B", "ic", "dip-14", "Quad 2-input NAND gate, 3 to 18 V",
                _QUAD_GATE_4000, ref_prefix="U",
                source=f"TI CD4011B datasheet, E package; {_CD4000_NAMES}",
                check=_UNUSED_INPUTS, aliases=("4011", "nand", "logic gate", "mantık kapısı")),
    CatalogPart("cd4093", "CD4093B", "ic", "dip-14",
                "Quad 2-input NAND with Schmitt-trigger inputs, 3 to 18 V",
                _QUAD_GATE_4000, ref_prefix="U",
                source=f"TI CD4093B datasheet, E package; {_CD4000_NAMES}",
                check=_UNUSED_INPUTS, aliases=("4093", "nand", "schmitt")),
    CatalogPart("cd4013", "CD4013B", "ic", "dip-14",
                "Dual D flip-flop with set and reset, 3 to 18 V",
                _legs("Q1", "~Q1", "CLK1", "RESET1", "D1", "SET1", "VSS",
                      "SET2", "D2", "RESET2", "CLK2", "~Q2", "Q2", "VDD"),
                ref_prefix="U", source="TI CD4013B datasheet, E package",
                check=(
                    "SET and RESET are active high: tie both low on a flip-flop that should "
                    "clock. Wire Q-bar back to D and it divides its clock by two."
                ),
                aliases=("4013", "flip-flop", "divider")),
    CatalogPart("cd4060", "CD4060B", "ic", "dip-16",
                "14-stage binary counter with its own oscillator, 3 to 18 V",
                _legs("Q12", "Q13", "Q14", "Q6", "Q5", "Q7", "Q4", "VSS",
                      "PHO", "~PHO", "PHI", "RESET", "Q9", "Q8", "Q10", "VDD"),
                ref_prefix="U",
                source=(
                    "TI CD4060B datasheet, E package: 9 phi-O, 10 phi-O bar, 11 phi-I. KiCad's "
                    "4060, drawn from ST's M74HC4060, puts the bar on pin 9 instead; the pins "
                    "are the same pins"
                ),
                check=(
                    "An RC or a crystal on pins 9, 10 and 11 makes the clock (TI's figures 12 "
                    "and 13). Q1 to Q3 and Q11 are not brought out: Q4 is the first output. "
                    "RESET is active high: tie it low to count."
                ),
                aliases=("4060", "counter", "oscillator", "divider")),
    CatalogPart("cd4066", "CD4066B", "ic", "dip-14", "Quad analogue switch, 3 to 18 V",
                _legs("A1", "A2", "B2", "B1", "CTLB", "CTLC", "VSS",
                      "C1", "C2", "D2", "D1", "CTLD", "CTLA", "VDD"),
                ref_prefix="U",
                source=(
                    "TI CD4066B datasheet, N package; each switch's two ends named 1 (TI's "
                    "IN/OUT) and 2 (OUT/IN), and CTL its control"
                ),
                check=(
                    "A switch is on while its CTL pin is high. The signal has to stay between "
                    "VSS and VDD."
                ),
                aliases=("4066", "analog", "bilateral")),
    # The logic and the special chips of the breadboard classics. Each pinout was read off the maker's
    # sheet, and compared with KiCad 10's symbol where it has one (none of the 4026, 4094, 74HC125,
    # 74HC393 and 74HC573).
    CatalogPart("cd4001", "CD4001B", "ic", "dip-14",
                "Quad 2-input NOR gate, 3 to 18 V",
                _QUAD_GATE_4000, ref_prefix="U",
                source=f"TI CD4001B datasheet, E package; {_CD4000_NAMES}",
                check=_UNUSED_INPUTS,
                aliases=("4001", "nor", "logic gate", "mantık kapısı", "NOR gate")),
    CatalogPart("cd4071", "CD4071B", "ic", "dip-14",
                "Quad 2-input OR gate, 3 to 18 V",
                _QUAD_GATE_4000, ref_prefix="U",
                source=f"TI CD4071B datasheet, E package; {_CD4000_NAMES}",
                check=_UNUSED_INPUTS,
                aliases=("4071", "or", "logic gate", "mantık kapısı", "OR gate", "veya kapısı")),
    CatalogPart("cd4081", "CD4081B", "ic", "dip-14",
                "Quad 2-input AND gate, 3 to 18 V",
                _QUAD_GATE_4000, ref_prefix="U",
                source=f"TI CD4081B datasheet, E package; {_CD4000_NAMES}",
                check=_UNUSED_INPUTS,
                aliases=("4081", "and", "logic gate", "mantık kapısı", "AND gate", "ve kapısı")),
    CatalogPart("cd4069", "CD4069UB", "ic", "dip-14",
                "Hex inverter, unbuffered: oscillators, small amplifiers, 3 to 18 V",
                _legs("1A", "1Y", "2A", "2Y", "3A", "3Y", "VSS",
                      "4Y", "4A", "5Y", "5A", "6Y", "6A", "VDD"), ref_prefix="U",
                source=(
                    "TI CD4069UB datasheet, N package: A to F in and G to L out, renamed gate by "
                    "gate"
                ),
                check=_UNUSED_INPUTS,
                aliases=("4069", "inverter", "NOT gate", "logic gate", "mantık kapısı")),
    CatalogPart("cd4026", "CD4026B", "ic", "dip-16",
                "Decade counter that drives a 7-segment display itself, 3 to 18 V",
                _legs("CLK", "INH", "DEI", "DEO", "COUT", "f", "g", "VSS",
                      "d", "a", "e", "b", "c", "UCS", "RESET", "VDD"), ref_prefix="U",
                source=(
                    "TI CD4026B datasheet, E package: CLOCK, CLOCK INHIBIT, DISPLAY ENABLE IN and "
                    "OUT, CARRY OUT, UNGATED C SEGMENT OUT, RESET"
                ),
                check=(
                    "DEI high lights the display, and INH and RESET low let it count. It lights a "
                    "common-cathode digit, one resistor to each segment. COUT is the clock of the "
                    "next digit."
                ),
                aliases=("4026", "7-segment counter", "display counter", "sayıcı", "sayaç")),
    CatalogPart("cd4040", "CD4040B", "ic", "dip-16",
                "12-stage binary counter: divides a clock by up to 4096, 3 to 18 V",
                _legs("Q12", "Q6", "Q5", "Q7", "Q4", "Q3", "Q2", "VSS",
                      "Q1", "CLK", "RESET", "Q9", "Q8", "Q10", "Q11", "VDD"), ref_prefix="U",
                source="TI CD4040B datasheet, E package",
                check=(
                    "It counts as CLK falls. RESET is active high: tie it low to count. The outputs"
                    " are not in order round the package: Q1 is pin 9."
                ),
                aliases=("4040", "counter", "divider", "sayıcı", "bölücü")),
    CatalogPart("cd4094", "CD4094B", "ic", "dip-16",
                "8-bit shift register, latched outputs, 3 to 18 V",
                _legs("STROBE", "DATA", "CLK", "Q1", "Q2", "Q3", "Q4", "VSS",
                      "QS", "Q'S", "Q8", "Q7", "Q6", "Q5", "OE", "VDD"), ref_prefix="U",
                source="TI CD4094B datasheet, E package: STROBE, DATA, CLOCK, OUTPUT ENABLE",
                check=(
                    "OE and STROBE are active high: with OE low every output lets go. QS is the "
                    "DATA of the next chip."
                ),
                aliases=("4094", "shift register", "kaydırmalı kaydedici")),
    CatalogPart("cd4511", "CD4511B", "ic", "dip-16",
                "BCD to 7-segment decoder and driver with a latch, for common cathode, 3 to 18 V",
                _legs("B", "C", "~LT", "~BL", "LE", "D", "A", "VSS",
                      "e", "d", "c", "b", "a", "g", "f", "VDD"), ref_prefix="U",
                source="TI CD4511B datasheet, E package",
                check=(
                    "LT and BL are active low: tie both high, and LE low, and the display follows A"
                    " to D. A is the ones, D the eights. One resistor to each segment."
                ),
                aliases=("4511", "7-segment driver", "display decoder", "BCD", "gösterge sürücü")),
    CatalogPart("74hc02", "74HC02", "ic", "dip-14",
                "Quad 2-input NOR gate",
                _legs("1Y", "1A", "1B", "2Y", "2A", "2B", "GND",
                      "3A", "3B", "3Y", "4A", "4B", "4Y", "VCC"), ref_prefix="U",
                source="TI SN74HC02 datasheet, N package",
                check=(
                    "Pin 1 is an output: the 74HC02 is not pinned like the 74HC00. Tie every unused"
                    " input to the supply or to ground."
                ),
                aliases=("nor", "logic gate", "mantık kapısı", "NOR gate")),
    CatalogPart("74hc74", "74HC74", "ic", "dip-14",
                "Dual D flip-flop with set and clear",
                _legs("~1CLR", "1D", "1CLK", "~1PRE", "1Q", "~1Q", "GND",
                      "~2Q", "2Q", "~2PRE", "2CLK", "2D", "~2CLR", "VCC"), ref_prefix="U",
                source="TI SN74HC74 datasheet, N package",
                check=(
                    "PRE and CLR are active low: tie both high on a flip-flop that should clock. "
                    "Wire Q-bar back to D and it divides its clock by two."
                ),
                aliases=("flip-flop", "divider", "toggle", "flip flop", "bölücü")),
    CatalogPart("74hc125", "74HC125", "ic", "dip-14",
                "Quad buffer, each with its own output enable (74HCT125 for 3.3 V in, 5 V out)",
                _legs("~1OE", "1A", "1Y", "~2OE", "2A", "2Y", "GND",
                      "3Y", "3A", "~3OE", "4Y", "4A", "~4OE", "VCC"), ref_prefix="U",
                source="TI SN74HC125 datasheet, N package",
                check=(
                    "An output works while its OE is low: tie OE to ground for a buffer that is "
                    "always on, and the OE and the input of one that is not used to the supply."
                ),
                aliases=("buffer", "line driver", "level shifter", "tampon")),
    CatalogPart("74hc164", "74HC164", "ic", "dip-14",
                "8-bit shift register, serial in, parallel out",
                _legs("A", "B", "QA", "QB", "QC", "QD", "GND",
                      "CLK", "~CLR", "QE", "QF", "QG", "QH", "VCC"), ref_prefix="U",
                source="TI SN74HC164 datasheet, N package",
                check=(
                    "A and B are two inputs of one gate: tie them together, or one of them high. "
                    "CLR is active low: tie it high. It has no latch, so the outputs move while it "
                    "shifts."
                ),
                aliases=("shift register", "kaydırmalı kaydedici")),
    CatalogPart("74hc244", "74HC244", "ic", "dip-20",
                "Octal buffer in two groups of four (74HCT244 for 3.3 V in, 5 V out)",
                _legs("~1OE", "1A1", "2Y4", "1A2", "2Y3", "1A3", "2Y2", "1A4", "2Y1", "GND",
                      "2A1", "1Y4", "2A2", "1Y3", "2A3", "1Y2", "2A4", "1Y1", "~2OE", "VCC"), ref_prefix="U",
                source="TI SN74HC244 datasheet, N package",
                check=(
                    "Each OE turns on its four outputs while it is low: tie both to ground for "
                    "buffers that are always on. The two groups run in opposite directions round "
                    "the package."
                ),
                aliases=("buffer", "line driver", "level shifter", "tampon")),
    CatalogPart("74hc541", "74HC541", "ic", "dip-20",
                "Octal buffer, inputs down one side and outputs down the other",
                _legs("~OE1", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "GND",
                      "Y8", "Y7", "Y6", "Y5", "Y4", "Y3", "Y2", "Y1", "~OE2", "VCC"), ref_prefix="U",
                source="TI SN74HC541 datasheet, N package",
                check=(
                    "It is on while both OE pins are low: tie them to ground for buffers that are "
                    "always on. The 74HCT541 takes 3.3 V in and gives 5 V out."
                ),
                aliases=("buffer", "line driver", "level shifter", "tampon")),
    CatalogPart("74hc393", "74HC393", "ic", "dip-14",
                "Dual 4-bit binary counter",
                _legs("1CLK", "1CLR", "1QA", "1QB", "1QC", "1QD", "GND",
                      "2QD", "2QC", "2QB", "2QA", "2CLR", "2CLK", "VCC"), ref_prefix="U",
                source="TI SN74HC393 datasheet, N package",
                check=(
                    "It counts as CLK falls. CLR is active high: tie it low to count. 1QD into 2CLK"
                    " makes one counter of eight bits."
                ),
                aliases=("counter", "divider", "sayıcı", "bölücü")),
    CatalogPart("74hc573", "74HC573", "ic", "dip-20",
                "Octal latch, inputs on one side and outputs on the other",
                _legs("~OE", "1D", "2D", "3D", "4D", "5D", "6D", "7D", "8D", "GND",
                      "LE", "8Q", "7Q", "6Q", "5Q", "4Q", "3Q", "2Q", "1Q", "VCC"), ref_prefix="U",
                source="TI SN74HC573A datasheet, N package",
                check=(
                    "OE low turns the outputs on. While LE is high they follow the inputs, and they"
                    " keep what was there when it falls."
                ),
                aliases=("latch", "tutucu")),
    CatalogPart("74ls47", "74LS47", "ic", "dip-16",
                "BCD to 7-segment decoder and driver, for common anode, 5 V",
                _legs("B", "C", "~LT", "~BI/RBO", "~RBI", "D", "A", "GND",
                      "e", "d", "c", "b", "a", "g", "f", "VCC"), ref_prefix="U",
                source="TI SN74LS47 datasheet, N package",
                check=(
                    "Its outputs pull a segment low, so the display is a common-anode one, with a "
                    "resistor to each segment. LT, BI/RBO and RBI are active low: leave them open "
                    "or tie them high."
                ),
                aliases=("7447", "7-segment driver", "display decoder", "BCD", "gösterge sürücü")),
    CatalogPart("ne556", "NE556", "ic", "dip-14",
                "Two 555 timers in one package",
                _legs("1DIS", "1THR", "1CTRL", "1RESET", "1OUT", "1TRIG", "GND",
                      "2TRIG", "2OUT", "2RESET", "2CTRL", "2THR", "2DIS", "VCC"), ref_prefix="U",
                source=(
                    "TI NE556 datasheet, N package: DISCH, THRES, CONT, RESET, OUT and TRIG of "
                    "timers 1 and 2"
                ),
                check=(
                    "Its pins are not a 555's twice over: timer 1 runs down the left side and timer"
                    " 2 up the right one. Tie a RESET that is not used to VCC, and put 10 nF from "
                    "CTRL to GND."
                ),
                aliases=("556", "dual timer", "zamanlayıcı", "çift 555")),
    CatalogPart("tlc555", "TLC555", "ic", "dip-8",
                "CMOS timer: a 555 that runs from 2 V and hardly drains a battery",
                _legs("GND", "TRIG", "OUT", "RESET", "CTRL", "THR", "DIS", "VDD"), ref_prefix="U",
                source="TI TLC555 datasheet, P package",
                check=(
                    "It is pinned like the NE555 and takes 15 V at most. Its output sinks 100 mA "
                    "and gives only 10 mA."
                ),
                aliases=("555", "timer", "low power 555", "LMC555", "ICM7555", "zamanlayıcı")),
    CatalogPart("tl071", "TL071", "ic", "dip-8",
                "JFET-input op-amp, low noise, for a split supply",
                _legs("NC", "IN-", "IN+", "V-", "NC", "OUT", "V+", "NC"), ref_prefix="U",
                source=(
                    "TI TL07x datasheet, P package: pins 1, 5 and 8 are not to be connected on "
                    "today's; pins 1 and 5 trim the offset of older ones, as on KiCad's symbol"
                ),
                check=(
                    "Not a rail-to-rail part: on one low supply its input and its output cannot "
                    "come near either rail. Leave pins 1, 5 and 8 open."
                ),
                aliases=_OP_AMP),
    CatalogPart("tl074", "TL074", "ic", "dip-14",
                "Quad JFET-input op-amp, low noise, for a split supply",
                _legs("OUT1", "IN1-", "IN1+", "V+", "IN2+", "IN2-", "OUT2",
                      "OUT3", "IN3-", "IN3+", "V-", "IN4+", "IN4-", "OUT4"), ref_prefix="U",
                source="TI TL07x datasheet, N package",
                check=(
                    "V+ is pin 4 and V- pin 11, not the corners. On one low supply its inputs and "
                    "its outputs cannot come near either rail. The LM324 is the single-supply one."
                ),
                aliases=(*_OP_AMP, "TL084")),
    CatalogPart("tl081", "TL081", "ic", "dip-8",
                "JFET-input op-amp for a split supply",
                _legs("NC", "IN-", "IN+", "V-", "NC", "OUT", "V+", "NC"), ref_prefix="U",
                source="TI TL08x datasheet, P package: pins 1, 5 and 8 are not to be connected",
                check=(
                    "Not a rail-to-rail part: on one low supply its input and its output cannot "
                    "come near either rail. Leave pins 1, 5 and 8 open."
                ),
                aliases=_OP_AMP),
    CatalogPart("tl082", "TL082", "ic", "dip-8",
                "Dual JFET-input op-amp for a split supply",
                _legs("OUT1", "IN1-", "IN1+", "V-", "IN2+", "IN2-", "OUT2", "V+"),
                ref_prefix="U", source="TI TL08x datasheet, P package",
                aliases=_OP_AMP,
                check=(
                    "Not a rail-to-rail part: on one low supply its inputs and its output cannot "
                    "come near either rail. The LM358 is the single-supply one."
                )),
    CatalogPart("lm3914", "LM3914", "ic", "dip-18",
                "Dot or bar display driver: ten LEDs show how high a voltage is",
                _legs("LED1", "V-", "V+", "RLO", "SIG", "RHI", "REFOUT", "REFADJ", "MODE",
                      "LED10", "LED9", "LED8", "LED7", "LED6", "LED5", "LED4", "LED3", "LED2"), ref_prefix="U",
                source="TI LM3914 datasheet, NFK package",
                check=(
                    "The LEDs need no resistors: one from REFOUT to REFADJ sets their current, "
                    "about 12.5 divided by it. MODE on V+ gives a bar, left open a dot. The LM3915 "
                    "(decibels) and the LM3916 (VU) are pinned the same."
                ),
                aliases=("LM3915", "LM3916", "VU meter", "bar graph driver", "level meter", "voltage indicator", "seviye göstergesi", "VU metre")),
    CatalogPart("icl7660", "ICL7660", "ic", "dip-8",
                "Makes a negative voltage from a positive one with two capacitors, 20 mA or so",
                _legs("NC", "CAP+", "GND", "CAP-", "VOUT", "LV", "OSC", "V+"), ref_prefix="U",
                source="TI LMC7660 datasheet, P package, a pin-for-pin replacement of the 7660",
                check=(
                    "VOUT is as far below ground as V+ is above it. 10 uF from CAP+ to CAP-, and 10"
                    " uF from VOUT to GND with its plus on GND. LV goes to GND below 3.5 V and is "
                    "left open above."
                ),
                aliases=("LMC7660", "7660", "charge pump", "negative voltage", "voltage inverter", "negatif gerilim", "simetrik besleme")),
    CatalogPart("tc1044s", "TC1044S", "ic", "dip-8",
                "Makes -9 V or 18 V from a pedal's 9 V with two capacitors, 20 mA, 12 V at most",
                _legs("BOOST", "CAP+", "GND", "CAP-", "VOUT", "LV", "OSC", "V+"), ref_prefix="U",
                source="Microchip TC1044S datasheet DS21348, 8-pin plastic DIP; the MAX1044 has the same pins",
                check=(
                    "13 V ends it, and an unloaded 9 V adapter may give more. BOOST on V+ moves its "
                    "whistle above what you hear. 10 uF from CAP+ to CAP-, and 10 uF from VOUT to GND "
                    "with its plus on GND. A MAX1044 takes 10 V at most."
                ),
                aliases=("MAX1044", "LTC1044", "TC1044", "1044", "charge pump", "voltage doubler",
                         "negative voltage", "voltage inverter", "negatif gerilim", "gerilim katlayıcı")),
    CatalogPart("lt1054", "LT1054", "ic", "dip-8",
                "Makes a negative voltage or twice the supply with two capacitors, 100 mA, 3.5 to 15 V",
                _legs("FB/SD", "CAP+", "GND", "CAP-", "VOUT", "VREF", "OSC", "VCC"), ref_prefix="U",
                source="TI LT1054 datasheet, P package",
                check=(
                    "Its first and sixth pins are not the 7660's: one wired for a TC1044S needs pin 1 "
                    "and pin 6 left open for this. VOUT must never go above ground at the start: its "
                    "datasheet puts a transistor there where the load is on the plus supply as well."
                ),
                aliases=("LT1054CP", "charge pump", "voltage doubler", "negative voltage",
                         "voltage inverter", "negatif gerilim", "gerilim katlayıcı")),
    CatalogPart("pt2399", "PT2399", "ic", "dip-16",
                "Echo and delay for audio, 30 to 340 ms, set by one resistor; 5 V only",
                _legs("VCC", "REF", "AGND", "DGND", "CLK_O", "VCO", "CC1", "CC0",
                      "OP1-OUT", "OP1-IN", "OP2-IN", "OP2-OUT", "LPF2-IN", "LPF2-OUT", "LPF1-OUT", "LPF1-IN"),
                ref_prefix="U", source="Princeton Technology PT2399 datasheet, 16 pins, DIP",
                check=(
                    "It takes 4.5 to 5.5 V, so a pedal's 9 V goes through a 78L05 first. The resistor "
                    "from VCO to ground sets the delay. AGND and DGND meet at one point."
                ),
                aliases=("delay", "echo", "reverb", "delay chip", "guitar pedal", "yankı", "eko", "gecikme")),
    CatalogPart("lm13700", "LM13700", "ic", "dip-16",
                "Two transconductance amplifiers whose gain a current sets, each with a buffer",
                _legs("BIAS1", "DIODE1", "IN1+", "IN1-", "OUT1", "V-", "BUF1IN", "BUF1OUT",
                      "BUF2OUT", "BUF2IN", "V+", "OUT2", "IN2-", "IN2+", "DIODE2", "BIAS2"),
                ref_prefix="U", source="TI LM13700 datasheet SNOSBW2F, 16-pin PDIP",
                check=(
                    "V+ is pin 11 and V- is pin 6, not the corners. No more than 2 mA into BIAS1 or "
                    "BIAS2: each has a resistor in series, always."
                ),
                aliases=("OTA", "LM13600", "NE5517", "CA3080", "transconductance", "compressor", "phaser",
                         "VCA", "VCF", "synth", "kompresör")),
    CatalogPart("max232", "MAX232", "ic", "dip-16",
                "RS-232 to 5 V logic, two channels each way",
                _legs("C1+", "VS+OUT", "C1-", "C2+", "C2-", "VS-OUT", "T2OUT", "R2IN",
                      "R2OUT", "T2IN", "T1IN", "R1OUT", "R1IN", "T1OUT", "GND", "VCC"), ref_prefix="U",
                source="TI MAX232 datasheet, N package; its VS+ and VS- are what its two charge pumps give",
                check=(
                    "It needs four 1 uF capacitors: C1+ to C1-, C2+ to C2-, VS+ to VCC and VS- to "
                    "GND, whose plus is on GND. The RS-232 side swings well past 5 V: only the T-IN"
                    " and R-OUT pins go to a controller."
                ),
                aliases=("RS-232", "RS232", "serial port", "seri port", "COM port", "DB9")),
    CatalogPart("mc34063a", "MC34063A", "ic", "dip-8",
                "Switching regulator: boost, buck or inverting, 3 to 40 V",
                _legs("SWC", "SWE", "TC", "GND", "FB", "VCC", "IPK", "DRC"), ref_prefix="U",
                source=(
                    "TI MC34063A datasheet, P package: switch collector, switch emitter, timing "
                    "capacitor, comparator inverting input, Ipk and driver collector"
                ),
                check=(
                    "It is one chip of a converter: the coil, a fast diode such as a 1N5819, the "
                    "divider to FB (1.25 V) and the current resistor at IPK come from the "
                    "datasheet's sums. Keep them close to it."
                ),
                aliases=("34063", "buck", "boost", "dc-dc", "switching regulator", "anahtarlamalı regülatör")),
    CatalogPart("attiny84", "ATtiny84", "ic", "dip-14",
                "8-bit AVR, 8 kB flash, eleven I/O pins",
                _legs("VCC", "PB0", "PB1", "RESET", "PB2", "PA7", "PA6",
                      "PA5", "PA4", "PA3", "PA2", "PA1", "PA0", "GND"), ref_prefix="U",
                source="Microchip ATtiny24/44/84 datasheet, PDIP",
                check=(
                    "VCC is pin 1 and GND pin 14: turned round it is powered backwards. It is "
                    "programmed through PA4 (SCK), PA5 (MISO), PA6 (MOSI) and RESET."
                ),
                aliases=("microcontroller", "mikrodenetleyici", "ATtiny44", "ATtiny24")),
    CatalogPart("mcp3208", "MCP3208", "ic", "dip-16",
                "8-channel 12-bit ADC, SPI",
                _legs("CH0", "CH1", "CH2", "CH3", "CH4", "CH5", "CH6", "CH7",
                      "DGND", "CS/SHDN", "DIN", "DOUT", "CLK", "AGND", "VREF", "VDD"), ref_prefix="U",
                source="Microchip MCP3204/3208 datasheet, PDIP",
                check=(
                    "It is pinned like the MCP3008 and reads four times as fine, but its program is"
                    " another: a library for the one does not read the other."
                ),
                aliases=("analog to digital", "ADC")),
    CatalogPart("mcp41010", "MCP41010", "ic", "dip-8",
                "Digital potentiometer, 10 kohm, 256 steps, SPI",
                _legs("CS", "SCK", "SI", "VSS", "PA0", "PW0", "PB0", "VDD"), ref_prefix="U",
                source="Microchip MCP41XXX datasheet DS11195C, PDIP",
                check=(
                    "PW0 is the wiper. The voltage on PA0, PW0 and PB0 has to stay between VSS and "
                    "VDD, and 1 mA is the most through the wiper. It starts in the middle every "
                    "time."
                ),
                aliases=("digipot", "digital pot", "MCP41050", "MCP41100", "dijital potansiyometre", "dijital pot")),
    CatalogPart("mcp23008", "MCP23008", "ic", "dip-18",
                "8-bit I/O expander, I2C",
                _legs("SCL", "SDA", "A2", "A1", "A0", "RESET", "NC", "INT", "VSS",
                      "GP0", "GP1", "GP2", "GP3", "GP4", "GP5", "GP6", "GP7", "VDD"), ref_prefix="U",
                source="Microchip MCP23008 datasheet DS21919, PDIP",
                check=(
                    "RESET has no pull-up of its own: tie it to VDD or the chip stays in reset. "
                    "A0-A2 set its address, from 0x20."
                ),
                aliases=("port expander",)),
    CatalogPart("ne5532", "NE5532", "ic", "dip-8",
                "Dual low-noise op-amp for audio, for a split supply",
                _legs("OUT1", "IN1-", "IN1+", "V-", "IN2+", "IN2-", "OUT2", "V+"),
                ref_prefix="U", source="TI NE5532 datasheet, P package",
                aliases=_OP_AMP,
                check=(
                    "Not a rail-to-rail part, and it wants about 10 V across it at least: on "
                    "one 5 V supply the LM358 is the one to use."
                )),
    CatalogPart("lm741", "LM741", "ic", "dip-8",
                "The classic single op-amp, for a split supply",
                _legs("NULL1", "IN-", "IN+", "V-", "NULL2", "OUT", "V+", "NC"),
                ref_prefix="U", source="TI LM741 datasheet, P package",
                aliases=(*_OP_AMP, "UA741", "μA741", "µA741"),
                check=(
                    "Pins 1 and 5 are for a 10k offset-trim pot and can stay open; pin 8 is "
                    "not connected. It needs a split supply of about +-5 V or more."
                )),
    CatalogPart("lm339", "LM339", "ic", "dip-14",
                "Quad comparator, open-collector outputs, single supply",
                _legs("OUT2", "OUT1", "VCC", "IN1-", "IN1+", "IN2-", "IN2+",
                      "IN3-", "IN3+", "IN4-", "IN4+", "GND", "OUT4", "OUT3"),
                ref_prefix="U", source="TI LM339 datasheet, N package",
                check=(
                    "VCC is pin 3 and GND pin 12, and OUT1 is pin 2, not 1. The outputs only "
                    "pull down: each one needs a pull-up resistor."
                )),
    CatalogPart("lm311", "LM311", "ic", "dip-8",
                "Comparator with an open-collector output and its emitter on a pin",
                _legs("EMIT", "IN+", "IN-", "V-", "BAL", "BAL/STRB", "COL", "V+"),
                ref_prefix="U", source="TI LM311 datasheet, P package",
                check=(
                    "For a logic output put pin 1 (the emitter) on ground and a pull-up on pin 7 "
                    "(the collector). V- is pin 4: on one supply, ground it too."
                )),
    # -- modules ----------------------------------------------------------------------
    # -- switches ----------------------------------------------------------
    # A push button's four legs are two strips of metal, and which two legs are one strip is
    # the whole of how it is wired: A and A are joined inside, B and B are joined inside,
    # and pressing it joins A to B. Numbered as KiCad's SW_PUSH footprints (pins 1 and 2 the
    # switched pair), so a netlist's switch lands on them as drawn.
    CatalogPart("tact-6x6", "Tactile switch 6x6 mm", "switch", "sw-tactile-6x6",
                "Momentary push button, legs 6.5 x 4.5 mm",
                (("1", "A"), ("2", "B"), ("3", "A"), ("4", "B")), ref_prefix="SW",
                value="6x6 tactile",
                source="Omron B3F datasheet terminal arrangement; KiCad Button_Switch_THT:SW_PUSH_6mm",
                check=_SWITCH_LEGS),
    CatalogPart("tact-12x12", "Tactile switch 12x12 mm", "switch", "sw-tactile-12x12",
                "Momentary push button, legs 12.5 x 5.0 mm",
                (("1", "A"), ("2", "B"), ("3", "A"), ("4", "B")), ref_prefix="SW",
                value="12x12 tactile",
                source="KiCad Button_Switch_THT:SW_PUSH-12mm and the Wuerth 430476085716 model",
                check=_SWITCH_LEGS),
    # The two-ball tilt switch of every starter kit, standing cap-end down on its two leads.
    # Drawn at the datasheet's MAXIMA (5.2 +0.3 across, 11.5 +0.4 long), so DRC measures no
    # smaller a part than the one in the bag; its leads are 2.4 mm apart and the holes 2.54.
    CatalogPart("sw-520d", "SW-520D tilt switch", "switch", "box-2x1-p1-r1-5.5x5.5x11.9",
                "Ball tilt switch, 12 V contacts: closed while within about 45 degrees of "
                "upright with its leads down, open past that",
                value="SW-520D", ref_prefix="SW",
                source=(
                    "Bailin (Beelee) SW-520 datasheet, p.2: body 5.2 +0.3/-0.1 mm across and "
                    "11.5 +0.4/-0.1 long, leads 0.6 +-0.05 mm and 8 +-1 mm long, 2.4 mm apart "
                    "(no tolerance printed), the 12 V contact rating, and its ON and OFF angles "
                    "drawn at 10 and 45 degrees; the body is drawn square at those maxima"
                ),
                check=(
                    "Its leads are 2.4 mm apart and the holes 2.54, so each ends up 0.07 mm off "
                    "its hole, well inside the 0.2 mm a 0.6 mm lead has to spare in a 1 mm hole: "
                    "it goes in as it is. Sellers disagree on which way up it conducts, so tilt "
                    "yours over a multimeter before you solder it."
                ),
                aliases=("tilt", "ball switch", "tilt sensor", "SW520D", "SW-520",
                         "eğim sensörü", "eğim anahtarı", "top anahtar")),
    # -- relays
    # The 4 x 4 membrane keypad's ribbon ends in a 0.1 inch socket, so on the board it is the
    # header that socket goes on. Numbered as Parallax numbers it, right to left with the keys
    # facing you; its figure 1 says which lead is which row and column.
    CatalogPart("keypad-4x4", "4x4 membrane keypad (on a header)", "switch", "hdr-1x8",
                "Sixteen keys in four rows and four columns. Its cable plugs into this 8-pin "
                "header: C4 C3 C2 C1 R4 R3 R2 R1 from pin 1",
                _legs("C4", "C3", "C2", "C1", "R4", "R3", "R2", "R1"),
                value="4x4 keypad", ref_prefix="J",
                source=(
                    "Parallax 4x4 Matrix Membrane Keypad (#27899) datasheet v1.2, figure 1: "
                    "pins 1 to 4 the columns from the A-B-C-D column, 5 to 8 the rows from the "
                    "bottom row"
                ),
                check=(
                    "Seen from the front its leftmost lead is R1 and its rightmost C4. Other "
                    "makers' keypads are usually wired the same: test one key with a meter "
                    "before trusting a clone."
                ),
                aliases=("keypad", "tuş takımı", "klavye", "membrane", "matrix keypad")),
    # A module on a cable plugs into a header on the board, named as the module names its
    # leads (``guide.plugs_in_on_a_cable``); each is held to one sentence by
    # tests/test_cabled_modules.py. Its value is what it is sold as, a number and not a word,
    # because the guide says the value as written in either language: "KY-040 is not on this
    # board" reads in Turkish too, "KY-040 encoder" does not.
    CatalogPart("ky-023-joystick", "KY-023 joystick module (on a header)", "switch", "hdr-1x5",
                "Two-axis joystick that is also a switch when pressed. Its cable plugs into "
                "this 5-pin header: GND +5V VRx VRy SW from pin 1",
                _legs("GND", "+5V", "VRx", "VRy", "SW"), value="KY-023", ref_prefix="J",
                source=(
                    "components101 Joystick Module, pin configuration (pins 1 to 5); Joy-IT "
                    "SensorKit KY-023 (the signals: two pots and a button to ground)"
                ),
                check=(
                    "Feed +5V from the board's own logic supply: on a 3.3 V board, 3.3 V, or the "
                    "two pots read past the top of its ADC. " + _CABLED_CHECK
                ),
                aliases=("joystick", "thumbstick", "KY-023", "kumanda kolu")),
    CatalogPart("ky-040-encoder", "KY-040 rotary encoder module (on a header)", "switch",
                "hdr-1x5",
                "Rotary encoder that is also a switch when pressed. Its cable plugs into this "
                "5-pin header: CLK DT SW + GND from pin 1",
                _legs("CLK", "DT", "SW", "+", "GND"), value="KY-040", ref_prefix="J",
                source=(
                    "components101 KY-040 Rotary Encoder, pin configuration; Joy-IT SensorKit "
                    "KY-040 (CLK and DT the two phases, SW the button)"
                ),
                check=(
                    "+ only feeds its pull-ups: give it the board's logic voltage. "
                    + _CABLED_CHECK
                ),
                aliases=("rotary encoder", "encoder", "KY-040", "enkoder", "döner kodlayıcı")),
    # The bare encoder under the KY-040's board, with only its three encoder pins on the
    # grid: the push switch's D and E and the two pegs are 14.5 and 7.5 mm from them and fit
    # no hole. The courtyard is still the whole part, so DRC knows what they would touch.
    CatalogPart("ec11-encoder", "EC11 rotary encoder", "switch",
                "box-3x1-p1-r1-12.5x14.5x24.5-o0x-7.25",
                "Two-phase rotary encoder, shaft 20 mm above its frame: A and B pulse against "
                "the common C as it turns",
                _legs("A", "C", "B"), value="EC11", ref_prefix="SW",
                source=(
                    "Alps EC11 series drawing (Alps catalogue p.186, "
                    "f5kav.fr/wp-content/uploads/simple-file-list/F5RCT/Realisations/Squirrely/"
                    "Module-PLL/ALPS_EC11.pdf), read at high zoom: A, C, B 2.5 mm apart, the "
                    "switch's D and E 5 mm apart and 14.5 mm from them, the two pegs 12.5 mm "
                    "outer to outer and 7.5 mm from them, the frame 4.5 mm and the shaft a "
                    "further 20 mm above the mounting surface, every terminal 3.5 mm below it. "
                    "Only A, C and B are on the grid: the 2.5 mm pitch against the board's "
                    "2.54 leaves A and B 0.04 mm off their holes, as the JST XH's does; the "
                    "courtyard covers D, E and the pegs too"
                ),
                check=(
                    "Snip off the two pegs and the switch's D and E flush with the frame. D and "
                    "E sit 14.5 mm from the three pins, 0.74 mm off a row of holes, and the "
                    "pegs are as long as the pins (3.5 mm), so left on they would stand the "
                    "frame on the board and keep the pins out of the holes. If you want the "
                    "push switch, solder wires to the stubs of D and E by hand; the KY-040 is "
                    "the encoder with a switch ready to plug in. A and B are 0.04 mm off their "
                    "holes for the 2.5 mm against 2.54 pitch, inside what a 1 mm hole has to "
                    "spare."
                ),
                aliases=("rotary encoder", "encoder", "EC11", "enkoder", "döner kodlayıcı")),
    # The little slide switch of every kit and power board. Drawn at its FRAME (3.5 mm): the
    # lever's height above it is not on the Vimex drawing, so the 3D body stops at the frame.
    CatalogPart("toggle-panel", "Toggle switch, panel mount", "switch", "wire-3",
                "A miniature toggle in the panel, one pole two positions, on its three wires: "
                "the lever joins the middle one to one end or the other",
                _legs("A", "COM", "B"), "switch", value="Toggle switch", ref_prefix="SW",
                source=(
                    "NKK series M miniature toggles, M2012 (mouser.com/datasheet/2/295/"
                    "MtogglesAnglePC-1663562.pdf, p. A72): one pole, on-none-on, terminal 2 joins "
                    "3 with the lever one way and 1 with it the other"
                ),
                check=(
                    "To switch a supply on and off, wire the middle terminal and one end, and "
                    "leave the third. Which way is on depends on how it stands in the panel: measure it."
                ),
                aliases=("toggle", "SPDT", "SPST", "on off switch", "power switch",
                         "aç kapa anahtarı", "mini anahtar", "toggle anahtar", "şalter")),
    CatalogPart("footswitch-3pdt", "Footswitch 3PDT, latching", "switch", "wire-9",
                "A guitar pedal's stomp switch: each press moves its three middle lugs over, all together",
                _legs("A1", "COM1", "B1", "A2", "COM2", "B2", "A3", "COM3", "B3"), "switch",
                value="3PDT footswitch", ref_prefix="SW",
                source=(
                    "Aion FX 3PDT stomp switch datasheet: latching, 1 A at 9 V DC, M12 thread in a "
                    "12.5 mm hole; lugs 2, 5 and 8 join 1, 4 and 7 one way and 3, 6 and 9 the other"
                ),
                check=(
                    "The lugs lie flat like lines on a page: with the flat sides level, 1 to 3 run up the "
                    "left column. Turned a quarter, it joins the wrong ones, so measure it first. "
                    "Solder quickly: the heat loosens the lugs inside."
                ),
                aliases=("stomp switch", "foot switch", "true bypass", "bypass switch", "guitar pedal", "3PDT",
                         "stompbox", "ayak anahtarı", "ayak pedalı", "pedal anahtarı", "bas geç")),
    CatalogPart("toggle-dpdt", "Toggle switch DPDT, panel mount", "switch", "wire-6",
                "A miniature toggle with two poles: the lever moves both middle lugs over together",
                _legs("A1", "COM1", "B1", "A2", "COM2", "B2"), "switch", value="DPDT toggle", ref_prefix="SW",
                source=(
                    "NKK series M miniature toggles, M2022 (mouser.com/datasheet/2/295/"
                    "MtogglesAnglePC-1663562.pdf): two poles, on-none-on, terminals 2 and 5 common"
                ),
                check=(
                    "Which end is joined with the lever up depends on how it stands in the panel: measure "
                    "it. One with a middle position joins nothing there."
                ),
                aliases=("toggle", "DPDT", "2 pole switch", "polarity switch", "reversing switch",
                         "çift kutuplu anahtar", "çift devreli anahtar", "yön anahtarı", "toggle anahtar")),
    CatalogPart("push-button-panel", "Push button, panel mount", "switch", "wire-2",
                "A round push button in the panel on its two wires: they are joined while it is held down",
                _legs("A", "B"), "button", value="Push button", ref_prefix="SW",
                source=(
                    "E-Switch PS1024A (mouser.com/ds/2/140/E_Switch_PS1024-194606.pdf): off-(on), "
                    "1.5 A at 250 V AC, a 10 mm cap over an M7 thread in a 7.2 mm hole"
                ),
                check=(
                    "Some of these are closed until they are pressed, and look the same: measure "
                    "yours before you wire it. Either wire goes to either side."
                ),
                aliases=("push button", "momentary button", "panel button", "arcade button", "start button",
                         "bas bırak", "pano butonu", "PBS-11", "PBS-33", "PS1024")),
    CatalogPart("limit-switch", "Limit switch, lever type, on three wires", "switch", "wire-3",
                "A microswitch a moving thing runs into: its lever moves COM from NC to NO",
                _legs("COM", "NC", "NO"), "switch", value="Limit switch", ref_prefix="SW",
                source=(
                    "Omron V series miniature basic switch (omronfs.omron.com/en_US/ecb/products/pdf/"
                    "en-v.pdf): one pole, two throws, the case 27.8 x 15.9 x 10.3 mm, 15 A for the "
                    "V-15 models. ASSUMPTION: the ones sold in kits are copies of it"
                ),
                check=(
                    "Its three terminals are marked on the case. COM and NC are joined until something "
                    "pushes the lever, COM and NO while it does; leave the one you do not need."
                ),
                aliases=("limit switch", "microswitch", "micro switch", "end stop", "endstop", "V-156", "KW11",
                         "KW12", "lever switch", "limit anahtarı", "mikro anahtar", "mikro switch",
                         "sınır anahtarı", "bumper")),
    CatalogPart("door-contact", "Magnetic door contact, on two wires", "switch", "wire-2",
                "A reed switch on the frame and a magnet on the door: its two wires are joined while "
                "the door is shut",
                _legs("1", "2"), "switch", value="Door contact", ref_prefix="SW",
                source=(
                    "MC-38 / MC-38A manual (manuals.plus/yhenss/mc-38mc-38a-magnetic-door-sensor-manual): "
                    "27 x 14 x 8 mm, 150 mA and 60 V DC at most for the one whose contact closes when "
                    "the magnet comes near, which is what this part is"
                ),
                check=(
                    "It is sold in two kinds that look the same, one closed and one open while the magnet "
                    "is near, and sellers mix their names up: hold the magnet to yours and measure it. "
                    "It carries a signal, not a lamp or a lock."
                ),
                aliases=("MC-38", "MC-38A", "door sensor", "window sensor", "door switch", "magnetic contact",
                         "kapı sensörü", "pencere sensörü", "kapı kontağı", "manyetik kontak", "alarm")),
    CatalogPart("float-switch", "Float switch for a tank, on two wires", "switch", "wire-2",
                "A float on a stem in the tank: its two wires are joined once the water lifts it",
                _legs("1", "2"), "switch", value="Float switch", ref_prefix="SW",
                source=(
                    "uxcell's listing of the small vertical float switch (amazon.com/dp/B00TGQ1D5K): a "
                    "magnet in the float works a reed contact in the stem, 10 W and 0.5 A at most. No "
                    "maker's drawing was found, so its size is drawn from pictures"
                ),
                check=(
                    "Turn the float over on its stem and it opens where it closed before, so lift it by "
                    "hand and measure it first. It carries a signal: a pump needs a transistor or a relay."
                ),
                aliases=("float switch", "level switch", "tank level", "şamandıra", "su deposu")),
    *(CatalogPart(f"dip-switch-{ways}", f"DIP switch, {ways} ways", "switch",
                  f"box-2x{ways}-p3-r1-9.9x{length}x6.8-ccw",
                  f"{said} small switches in one block, for a setting that stays: each joins the two "
                  "pins across from each other",
                  _legs(*(f"A{n}" for n in range(1, ways + 1)), *(f"B{n}" for n in range(ways, 0, -1))),
                  value=f"DS-0{ways}", ref_prefix="SW",
                  source=(
                      f"KiCad Button_Switch_THT:SW_DIP_SPSTx0{ways}_Slide, which is drawn from CTS's "
                      f"206/208 series: body 9.78 x {length} mm, 9.9 in its model, rows 7.62 mm apart, numbered as a DIP "
                      "is, each switch between a pin and the one across from it. The 25 mA is a "
                      "Multicomp switch's of the same size, 24 V DC"
                  ),
                  check=(
                      "Slid towards ON, a switch is closed. It is for signals, not for a supply: "
                      "makers give the contacts some 25 mA. Find pin 1 by the number 1 beside its "
                      "first switch."
                  ),
                  aliases=("DIP switch", "DIP anahtar", "DIP svic", "switch block", "ayar anahtarı",
                           "address switch", "adres anahtarı"))
      for ways, said, length in ((4, "Four", "12.34"), (8, "Eight", "22.5"))),
    CatalogPart("ss-12d00", "SS-12D00 slide switch", "switch", "box-3x1-p1-r1-8.5x3.5x3.5",
                "Small slide switch, one pole two positions: the lever joins the middle pin "
                "to one end or the other",
                _legs("A", "COM", "B"), value="SS-12D00", ref_prefix="SW",
                source=(
                    "Vimex International drawing of the SS-12D00, 1P2T, dated 8 March 1999 "
                    "(vimex.com/switches/techdocs/SS12D00-tech.pdf): three pins 2.5 mm apart "
                    "with the common in the middle, the body 8.5 x 3.5 mm and its frame 3.5 "
                    "mm high, the pin tips 7.2 mm below the top of the frame, pins 0.5 x 0.3 "
                    "mm in holes of 0.9 mm, 30 V DC at 0.3 A. The lever stands above the "
                    "frame by a length the drawing leaves as a letter (it differs between "
                    "lever codes) so it is NOT counted in the height drawn here, and "
                    "component-too-tall cannot see it. The 2.5 mm pin pitch against the "
                    "board's 2.54 leaves the end pins 0.04 mm off their holes, as the "
                    "RV09's does. ASSUMPTION: the pin row is centred on the 8.5 x 3.5 mm "
                    "body. Another maker's listing (Sofng, on LCSC) gives 8.8 x 3.9 mm for "
                    "the same name"
                ),
                check=(
                    "Measure the lever's height and the body on yours: the lever is not in "
                    "the height DRC checks, so a lid or a panel above the switch is yours "
                    "to check, and other makers' SS-12D00s are a little larger than the "
                    "Vimex drawing. The 2.5 mm pin pitch against 2.54 puts the end pins "
                    "0.04 mm off their holes, inside what a 1 mm hole has to spare. Which "
                    "end the lever's first position joins is not something this part can "
                    "say: try the switch with a meter before you wire the two ends."
                ),
                aliases=("slide switch", "SS12D00", "SS-12D00", "SS12D00G3", "SPDT switch",
                         "1P2T switch", "kaydırmalı anahtar", "sürgülü anahtar")),
    # -- relays -----------------------------------------------------------------------
    CatalogPart("srd-05vdc-sl-c", "Songle SRD-05VDC-SL-C relay", "relay", "relay-srd",
                "SPDT relay, 5 V coil of 70 ohm, contacts 10 A at 125 V AC",
                _SRD_LEGS, value="SRD-05VDC-SL-C", source=_SRD_SOURCE, check=_SRD_CHECK),
    CatalogPart("srd-12vdc-sl-c", "Songle SRD-12VDC-SL-C relay", "relay", "relay-srd",
                "SPDT relay, 12 V coil of 400 ohm, contacts 10 A at 125 V AC",
                _SRD_LEGS, value="SRD-12VDC-SL-C", source=_SRD_SOURCE, check=_SRD_CHECK),
    # The one-channel relay board every kit has: a Songle cube, a transistor or an
    # optocoupler to drive it, and a screw terminal for what it switches. Its three control
    # pins are the header; the contacts stay on the module.
    CatalogPart("relay-module-1ch", "1-channel 5 V relay module (on a header)", "relay",
                "hdr-1x3",
                "A Songle SRD-05VDC relay and its driver on a small module. Its cable plugs into this "
                "3-pin header: VCC GND IN from pin 1",
                _legs("VCC", "GND", "IN"), value="SRD-05VDC", ref_prefix="J",
                source=(
                    "ShillehTek 1-channel 5 V relay module manual (control pins VCC, GND, IN; "
                    "outputs NO, COM, NC; active LOW; SONGLE SRD-05VDC-SL-C, 10 A 250 V AC)"
                ),
                check=(
                    "Most of these boards switch on when IN is pulled LOW. What the relay "
                    "switches goes to the module's own screw terminals, not to the perfboard. "
                    "Mains there needs proper insulation and spacing and is not a perfboard "
                    "job. " + _CABLED_CHECK
                ),
                aliases=("relay module", "relay board", "5V relay", "röle modülü", "röle kartı")),
    CatalogPart("irf520-module", "IRF520 MOSFET module (on a header)", "mosfet", "hdr-1x3",
                "An N-channel MOSFET that switches what runs on DC, up to 24 V. Its cable plugs into this "
                "3-pin header: SIG VCC GND from pin 1",
                _legs("SIG", "VCC", "GND"), value="MOSFET Module", ref_prefix="J",
                source=(
                    "ShillehTek IRF520 MOSFET Driver Module datasheet DS-NA078 (preliminary; header SIG "
                    "VCC GND, SIG straight to the gate with 1 kohm to ground, VCC joined to nothing, "
                    "33.5 x 25.5 mm); envistia user guide (up to 24 V, the screw terminals)"
                ),
                check=(
                    "What it switches goes on its own screw terminals, away from the board: the supply "
                    "on VIN and GND, the load on V+ and V-. SIG goes straight to the gate of an "
                    "IRF520N, which its maker rates at 10 V there: from a 5 V pin it is good for a "
                    "small motor or a strip of LEDs, and from a 3.3 V pin it may hardly switch on at "
                    "all. On many of these boards VCC is joined to nothing. A motor, a pump or a solenoid on it needs a diode "
                    "across it. " + _CABLED_CHECK
                ),
                aliases=("MOSFET driver module", "HW-042", "140C07", "IRF520 module", "mosfet modülü",
                         "mosfet sürücü modülü", "mosfet kartı")),
    CatalogPart("relay-module-2ch", "2-channel 5 V relay module (on a header)", "relay", "hdr-1x4",
                "Two Songle SRD-05VDC relays with their drivers on one module. Its cable plugs into this "
                "4-pin header: GND IN1 IN2 VCC from pin 1",
                _legs("GND", "IN1", "IN2", "VCC"), value="2 Relay Module", ref_prefix="J",
                source=(
                    "Handson Technology 2 Channel 5V Optical Isolated Relay Module user guide (header, "
                    "inputs active LOW, RY-VCC jumper); envistia user guide (GND, IN1, IN2, VCC)"
                ),
                check=_RELAYS_CHECK,
                aliases=("2 channel relay", "dual relay board", "2 kanal röle", "2 kanallı röle", "ikili röle")),
    CatalogPart("relay-module-4ch", "4-channel 5 V relay module (on a header)", "relay", "hdr-1x6",
                "Four Songle SRD-05VDC relays with their drivers on one module. Its cable plugs into this "
                "6-pin header: GND IN1 IN2 IN3 IN4 VCC from pin 1",
                _legs("GND", "IN1", "IN2", "IN3", "IN4", "VCC"), value="4 Relay Module", ref_prefix="J",
                source=(
                    "Handson Technology 4 Channel 5V Optical Isolated Relay Module user guide (header, "
                    "inputs active LOW, JD-VCC jumper)"
                ),
                check=_RELAYS_CHECK,
                aliases=("4 channel relay", "quad relay board", "4 kanal röle", "4 kanallı röle")),
    # -- connectors -------------------------------------------------------------------
    CatalogPart("jst-xh-2", "JST XH connector, 2-pin, top entry", "connector", "jst-xh-2",
                _XH_SUMMARY_TOP, value="B2B-XH-A", ref_prefix="J",
                source="KiCad 10 Connector_JST:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical and its model, after JST's eXH "
                       "drawing; " + _ON_THE_GRID,
                check=_XH_CHECK, aliases=_XH_WORDS),
    CatalogPart("jst-xh-2-side", "JST XH connector, 2-pin, side entry", "connector", "jst-xh-2-side",
                _XH_SUMMARY_SIDE, value="S2B-XH-A", ref_prefix="J",
                source="KiCad 10 Connector_JST:JST_XH_S2B-XH-A_1x02_P2.50mm_Horizontal and its model, after JST's eXH "
                       "drawing; " + _ON_THE_GRID,
                check=_XH_CHECK, aliases=_XH_WORDS),
    CatalogPart("jst-xh-3", "JST XH connector, 3-pin, top entry", "connector", "jst-xh-3",
                _XH_SUMMARY_TOP, value="B3B-XH-A", ref_prefix="J",
                source="KiCad 10 Connector_JST:JST_XH_B3B-XH-A_1x03_P2.50mm_Vertical and its model, after JST's eXH "
                       "drawing; " + _ON_THE_GRID,
                check=_XH_CHECK, aliases=_XH_WORDS),
    CatalogPart("jst-xh-3-side", "JST XH connector, 3-pin, side entry", "connector", "jst-xh-3-side",
                _XH_SUMMARY_SIDE, value="S3B-XH-A", ref_prefix="J",
                source="KiCad 10 Connector_JST:JST_XH_S3B-XH-A_1x03_P2.50mm_Horizontal and its model, after JST's eXH "
                       "drawing; " + _ON_THE_GRID,
                check=_XH_CHECK, aliases=_XH_WORDS),
    CatalogPart("jst-xh-4", "JST XH connector, 4-pin, top entry", "connector", "jst-xh-4",
                _XH_SUMMARY_TOP, value="B4B-XH-A", ref_prefix="J",
                source="KiCad 10 Connector_JST:JST_XH_B4B-XH-A_1x04_P2.50mm_Vertical and its model, after JST's eXH "
                       "drawing; " + _ON_THE_GRID,
                check=_XH_CHECK, aliases=_XH_WORDS),
    CatalogPart("jst-xh-4-side", "JST XH connector, 4-pin, side entry", "connector", "jst-xh-4-side",
                _XH_SUMMARY_SIDE, value="S4B-XH-A", ref_prefix="J",
                source="KiCad 10 Connector_JST:JST_XH_S4B-XH-A_1x04_P2.50mm_Horizontal and its model, after JST's eXH "
                       "drawing; " + _ON_THE_GRID,
                check=_XH_CHECK, aliases=_XH_WORDS),
    CatalogPart("kk254-2", "Molex KK 254 connector, 2-pin", "connector", "kk254-2",
                _KK_SUMMARY, value="22-27-2021", ref_prefix="J",
                source="KiCad 10 Connector_Molex:Molex_KK-254_AE-6410-02A_1x02_P2.54mm_Vertical "
                       "(Molex 22-27-2021); drawn from the 3-pin model cut into three",
                check=_KK_CHECK, aliases=(*_KK_WORDS, "KF2510-2A", "AE-6410-02A")),
    CatalogPart("kk254-3", "Molex KK 254 connector, 3-pin", "connector", "kk254-3",
                _KK_SUMMARY, value="22-27-2031", ref_prefix="J",
                source="KiCad 10 Connector_Molex:Molex_KK-254_AE-6410-03A_1x03_P2.54mm_Vertical "
                       "(Molex 22-27-2031); drawn from the 3-pin model cut into three",
                check=_KK_CHECK, aliases=(*_KK_WORDS, "KF2510-3A", "AE-6410-03A")),
    CatalogPart("kk254-4", "Molex KK 254 connector, 4-pin", "connector", "kk254-4",
                _KK_SUMMARY, value="22-27-2041", ref_prefix="J",
                source="KiCad 10 Connector_Molex:Molex_KK-254_AE-6410-04A_1x04_P2.54mm_Vertical "
                       "(Molex 22-27-2041); drawn from the 3-pin model cut into three",
                check=_KK_CHECK, aliases=(*_KK_WORDS, "KF2510-4A", "AE-6410-04A")),
    CatalogPart("kk254-5", "Molex KK 254 connector, 5-pin", "connector", "kk254-5",
                _KK_SUMMARY, value="22-27-2051", ref_prefix="J",
                source="KiCad 10 Connector_Molex:Molex_KK-254_AE-6410-05A_1x05_P2.54mm_Vertical "
                       "(Molex 22-27-2051); drawn from the 3-pin model cut into three",
                check=_KK_CHECK, aliases=(*_KK_WORDS, "KF2510-5A", "AE-6410-05A")),
    CatalogPart("kk254-6", "Molex KK 254 connector, 6-pin", "connector", "kk254-6",
                _KK_SUMMARY, value="22-27-2061", ref_prefix="J",
                source="KiCad 10 Connector_Molex:Molex_KK-254_AE-6410-06A_1x06_P2.54mm_Vertical "
                       "(Molex 22-27-2061); drawn from the 3-pin model cut into three",
                check=_KK_CHECK, aliases=(*_KK_WORDS, "KF2510-6A", "AE-6410-06A")),
    CatalogPart("kk254-8", "Molex KK 254 connector, 8-pin", "connector", "kk254-8",
                _KK_SUMMARY, value="22-27-2081", ref_prefix="J",
                source="KiCad 10 Connector_Molex:Molex_KK-254_AE-6410-08A_1x08_P2.54mm_Vertical "
                       "(Molex 22-27-2081); drawn from the 3-pin model cut into three",
                check=_KK_CHECK, aliases=(*_KK_WORDS, "KF2510-8A", "AE-6410-08A")),
    *(
        CatalogPart(f"female-header-1x{n}", f"Female header, 1x{n}", "connector", f"skt-1x{n}",
                    _SOCKET_SUMMARY, ref_prefix="J",
                    source=_kicad_strip("Socket", n, "Vertical"), aliases=_STRIP_WORDS)
        for n in (3, 4, 6, 8)
    ),
    *(
        CatalogPart(f"ra-header-1x{n}", f"Right-angle pin header, 1x{n}", "connector",
                    f"hdr-1x{n}-ra", _RA_HEADER_SUMMARY, ref_prefix="J",
                    source=_kicad_strip("Header", n, "Horizontal"), aliases=_RA_WORDS)
        for n in (3, 4, 6)
    ),
    *(
        CatalogPart(f"ra-female-header-1x{n}", f"Right-angle female header, 1x{n}", "connector",
                    f"skt-1x{n}-ra", _RA_SOCKET_SUMMARY, ref_prefix="J",
                    source=_kicad_strip("Socket", n, "Horizontal"),
                    aliases=(*_STRIP_WORDS, *_RA_WORDS))
        for n in (4, 6)
    ),
    CatalogPart("servo-header", "Hobby servo (on a header)", "connector", "hdr-1x3",
                "A hobby servo such as the SG90. Its cable plugs into this 3-pin header: "
                "PWM + - from pin 1",
                _legs("PWM", "+", "-"), value="SERVO",
                source=(
                    "TowerPro SG90 datasheet: orange PWM, red +, brown -, the + in the middle "
                    "as on Futaba, Hitec and JR plugs"
                ),
                check=(
                    "Turned round, PWM and - swap and the servo does nothing. Feed it from its "
                    "own 5 V, not from a board's regulator pin."
                ),
                aliases=("servo", "SG90", "MG90S", "MG995", "MG996R", "motor")),
    # The motor in the Arduino starter kit and every toy: two wires to a part off the board.
    # -- audio jacks on the case. A maker letters a jack's lugs T, R and S: tip, ring, sleeve.
    CatalogPart("jack-6m35-mono", "Audio jack 6.35 mm, mono, panel mount", "connector", "wire-2",
                "A guitar's or a pedal's jack on the case: T is the signal and S the ground",
                _legs("T", "S"), value="Jack 6.35 mm mono",
                source=(
                    "Lumberg series 15 jack KLB 3 without its ring contact, for size; the usual open "
                    "frame Switchcraft 11 has the same two lugs in a 3/8 in (9.5 mm) hole"
                ),
                check=(
                    "S is the lug that touches the thread, so it joins a metal case to ground: measure "
                    "which one is which with a cable in it."
                ),
                aliases=("1/4 jack", "1/4 inch", "quarter inch", "6.3 mm", "6.35mm", "guitar jack", "phone jack",
                         "input jack", "output jack", "TS", "guitar pedal", "jak", "gitar jakı", "ses jakı")),
    CatalogPart("jack-6m35-stereo", "Audio jack 6.35 mm, stereo, panel mount", "connector", "wire-3",
                "Tip, ring and sleeve: for headphones, or to switch a pedal's battery on as it is plugged in",
                _legs("T", "R", "S"), value="Jack 6.35 mm stereo",
                source="Lumberg series 15 jack KLB 3 datasheet: M9 thread in a 9.2 mm hole, lugs T, R and S",
                check=(
                    "A pedal's input takes this one: the battery's minus goes to R, and the mono plug joins "
                    "it to S, which is ground. Take the plug out and the battery rests."
                ),
                aliases=("1/4 jack", "1/4 inch", "quarter inch", "6.3 mm", "6.35mm", "TRS", "headphone jack",
                         "guitar jack", "input jack", "phone jack", "guitar pedal", "jak", "kulaklık jakı", "ses jakı")),
    CatalogPart("jack-3m5-stereo", "Audio jack 3.5 mm, stereo, panel mount", "connector", "wire-3",
                "A phone's or a player's size: tip left, ring right, sleeve ground",
                _legs("T", "R", "S"), value="Jack 3.5 mm stereo",
                source="Lumberg series 15 jack KLB 4 datasheet: 8 mm body, contacts 1 tip, 2 ring, 3 sleeve",
                check=(
                    "Measure which lug is which with a cable in it: makers order them differently, and one "
                    "more lug or two are switches that open as the plug goes in."
                ),
                aliases=("3.5mm", "headphone jack", "aux", "TRS", "mini jack", "minijack", "earphone", "audio in",
                         "line in", "PJ-392", "PJ-320", "jak", "kulaklık jakı", "ses jakı", "ses girişi")),
    CatalogPart("dc-motor-130", "DC motor, 130 size, on two wires", "connector", "wire-2",
                "Small brushed motor off the board on two wires: swap them and it turns the "
                "other way",
                _legs("A", "B"), "motor", value="DC motor", ref_prefix="M",
                source=(
                    "Pololu's page for the Tamiya FA-130 (pololu.com/product/77/specs): at 3 V "
                    "it draws 150 mA unloaded and 2100 mA stalled. A brushed motor has no "
                    "polarity, so its two wires are A and B and either goes to either; the "
                    "130-size motors in kits are not all this motor and no drawing of them "
                    "was found, so only the wires are drawn"
                ),
                check=(
                    "Do not drive it from a pin: the FA-130 stalls at 2.1 A at 3 V, so put a "
                    "transistor or a motor driver between them, and a diode across the motor "
                    "with its banded end on the supply side. Measure yours stalled before you "
                    "choose the transistor: kit motors differ."
                ),
                aliases=("motor", "dc motor", "130 motor", "toy motor", "FA-130", "RF-130",
                         "elektrik motoru", "fırçalı motor", "pervane", "propeller", "robot motor", "robot motoru")),
    CatalogPart("water-pump-3v", "Submersible water pump, 3 V, on two wires", "connector", "wire-2",
                "Small brushed pump that lies in the water and pushes it up a 6 mm hose, about a "
                "litre a minute; for watering plants, not for drinking water",
                _legs("A", "B"), "motor", value="Water pump 3V", ref_prefix="M",
                source=(
                    "The maker's sheet on Adafruit's page for its horizontal pump "
                    "(adafruit.com/product/4546), models JT-DC3W-3 and JT-DC3W-4.5: 120 mA at 3 V, "
                    "180 mA at 4.5 V, starts at 1 V, 80 litres an hour, 42.6 mm long and 23.9 mm "
                    "across. It pumps either way round, so its two wires are A and B"
                ),
                check=(
                    "Do not drive it from a pin: it takes 120 mA and more as it starts, so put a "
                    "transistor between them, and a diode across it with its banded end on the "
                    "supply side. Keep it under water while it runs: dry, it wears out."
                ),
                aliases=("pump", "water pump", "submersible pump", "aquarium pump", "fountain", "irrigation",
                         "pompa", "su pompası", "dalgıç pompa", "akvaryum pompası", "sulama")),
    CatalogPart("vibration-motor", "Vibration motor, 10 mm coin, on two wires", "connector", "wire-2",
                "The motor that shakes a phone: a weight turns inside a sealed disc",
                _legs("A", "B"), "motor", value="Vibration motor", ref_prefix="M",
                source=(
                    "The data sheet on Adafruit's page for its 1201 (adafruit.com/product/1201), "
                    "model 10B27.3018: 3 V, 2.5 to 3.8 V, 75 mA at most, starts by 2.3 V and with "
                    "120 mA at most, 28 ohm, 11000 rpm, 10 mm across and 2.7 mm thick; the page has "
                    "it running at up to 5 V with 100 mA. It shakes either way round, so its two "
                    "wires are A and B"
                ),
                check=(
                    "Do not drive it from a pin: it takes up to 120 mA as it starts, so put a "
                    "transistor between them, and a diode across it with its banded end on the "
                    "supply side. It is made for 3 V: on 5 V, 22 ohm in series gives it that. "
                    "Glue it down before you pull on its thin wires."
                ),
                aliases=("vibrating motor", "vibrator", "haptic", "coin motor", "pager motor", "buzz",
                         "titreşim motoru", "titreşim", "titreşimli motor")),
    *(CatalogPart(f"fan-{volts}v", f"Cooling fan, {volts} V, 40 mm, on two wires", "connector", "wire-2",
                  "Brushless fan with its electronics inside: red to the supply, black to ground, or "
                  "it stands still",
                  _legs("Red", "Black"), "motor", value=f"Fan {volts}V", ref_prefix="M",
                  source=(
                      f"Orion Fans OD4010 series data sheet, model {model}: {range_} V, {amps}, 8000 "
                      "rpm, 40 x 40 x 10.5 mm, red is + and black is -, protected against reversed "
                      "polarity"
                  ),
                  check=(
                      "Do not drive it from a pin: put a transistor between them, in its black wire. "
                      "A fan of two wires is for on and off; one whose speed is set has four."
                  ),
                  aliases=("fan", "cooling fan", "brushless fan", "ventilator", "4010", "soğutma fanı",
                           "vantilatör", "havalandırma", "soğutucu"))
      for volts, model, range_, amps in (
          (5, "OD4010-05HB", "4.5 to 5.5", "100 mA and 300 mA at most"),
          (12, "OD4010-12HB", "10.8 to 13.2", "70 mA and 90 mA at most"))),
    CatalogPart("solenoid-lock-12v", "Solenoid door lock, 12 V, on two wires", "connector", "wire-2",
                "Its bolt goes in while it has 12 V, and is out the rest of the time; made for "
                "1 to 10 seconds at a time",
                _legs("A", "B"), "inductor", value="Solenoid lock 12V", ref_prefix="SOL",
                source=(
                    "Adafruit's page for its lock-style solenoid (adafruit.com/product/1512) and "
                    "the drawing on it: 9 to 12 V, 650 mA at 12 V and 500 mA at 9 V, 1 to 10 "
                    "seconds at a time, 42 mm wide and 67.5 mm long with its bolt. A coil has no "
                    "polarity, so its two wires are A and B and either goes to either"
                ),
                check=(
                    "It takes 650 mA at 12 V, so not from a pin and not from a 9 V battery: put a "
                    "MOSFET between them, and a diode across it with its banded end on the 12 V "
                    "side. Do not leave it on: it is made for 10 seconds at most."
                ),
                aliases=("solenoid", "electric lock", "door lock", "lock", "bolt", "latch",
                         "kilit", "kapı kilidi", "elektrikli kilit", "selenoid", "elektromıknatıs")),
    CatalogPart("solenoid-valve-12v", "Solenoid water valve, 12 V, on two wires", "connector", "wire-2",
                "Shut until it has 12 V; for water only, which goes through it one way and has to "
                "push at 0.02 MPa",
                _legs("A", "B"), "inductor", value="Solenoid valve 12V", ref_prefix="SOL",
                source=(
                    "Adafruit's page for its plastic water valve (adafruit.com/product/997) and "
                    "the drawing on it: 320 mA at 12 V, 160 mA at 6 V, open within 0.15 s, 85 mm "
                    "long and 33.5 mm wide. A coil has no polarity, so its two wires are A and B "
                    "and either goes to either"
                ),
                check=(
                    "It takes 320 mA at 12 V, so not from a pin: put a MOSFET between them, and a "
                    "diode across it with its banded end on the 12 V side. It needs some pressure "
                    "to open: water from a tank a metre up does not have it."
                ),
                aliases=("solenoid", "water valve", "valve", "irrigation", "vana", "su vanası",
                         "elektrikli vana", "sulama", "selenoid", "musluk")),
    CatalogPart("ds3231-rtc", "DS3231 RTC module, ZS-042 (on a header)", "connector",
                "hdr-1x6",
                "Real-time clock with a coin cell, on I2C. Its cable plugs into this 6-pin "
                "header: GND VCC SDA SCL SQW 32K from pin 1",
                _legs("GND", "VCC", "SDA", "SCL", "SQW", "32K"), value="DS3231 RTC",
                ref_prefix="J",
                source=(
                    "Cirkit Designer ZS-042 RTC module, pin table (1 GND, 2 VCC, 3 SDA, 4 SCL, "
                    "5 SQW, 6 32K); Maxim DS3231 datasheet (SQW the alarm and square-wave "
                    "output, 32K the 32 kHz one)"
                ),
                check=(
                    "Many ZS-042 boards charge their coin cell: fit an LIR2032, or take off the "
                    "charging diode before fitting a CR2032. " + _CABLED_CHECK
                ),
                aliases=("RTC", "real time clock", "DS3231", "ZS-042", "clock", "saat",
                         "gerçek zamanlı saat")),
    CatalogPart("micro-sd-module", "Micro SD card module (on a header)", "connector", "hdr-1x6",
                "Micro SD card socket on SPI, with a 3.3 V regulator. Its cable plugs into "
                "this 6-pin header: GND VCC MISO MOSI SCK CS from pin 1",
                _legs("GND", "VCC", "MISO", "MOSI", "SCK", "CS"), value="Micro SD",
                ref_prefix="J",
                source=(
                    "components101 Micro SD Card Module, pin configuration (GND, VCC, MISO, "
                    "MOSI, SCK, CS); CircuitState, interfacing the Catalex module (its "
                    "regulator and level shifter)"
                ),
                check=(
                    "Its MISO is driven even when CS is high, so it shares the SPI bus badly "
                    "with other parts. " + _CABLED_CHECK
                ),
                aliases=("SD card", "micro SD", "TF card", "Catalex", "SD kart", "memory card", "card reader", "data logger", "hafıza kartı", "kart okuyucu", "veri kaydedici")),
    # Bluetooth serial modules on their carrier boards. The HC-05 is the one on the ZS-040
    # board with an EN pin where older boards had KEY; the HC-06 is the four-pin slave-only
    # one. Both run at 3.3 V inside, and their RXD is not 5 V tolerant.
    CatalogPart("ftdi-basic", "FTDI / USB-serial basic board (on a header)", "connector", "hdr-1x6",
                "USB to serial adapter for programming and logging. Its cable plugs into this "
                "6-pin header: GND CTS VCC TXO RXI DTR from pin 1",
                _legs("GND", "CTS", "VCC", "TXO", "RXI", "DTR"), value="FTDI BASIC",
                ref_prefix="J",
                source=(
                    "SparkFun FTDI Basic Breakout and Serial Basic Breakout, 1 x 6 header read "
                    "off their Eagle boards: GND, CTS, VCC, TXO, RXI, DTR, the order the Arduino "
                    "Pro Mini's programming header expects. The FTDI cable has RTS on the sixth "
                    "lead where these have DTR"
                ),
                check=(
                    "TXO goes to the controller's RX and RXI to its TX. Pick 3.3 V or 5 V on the "
                    "board's jumper before it is plugged into the target, and DTR goes to the "
                    "target's reset through a 100 nF capacitor. " + _CABLED_CHECK
                ),
                aliases=("FTDI", "FT232", "FT232RL", "CH340", "USB serial", "USB-serial", "UART",
                         "programmer", "seri adaptör", "USB seri")),
    CatalogPart("pca9685-servo-driver", "PCA9685 16-channel PWM driver (on a header)", "connector",
                "hdr-1x6",
                "16-channel 12-bit PWM driver on I2C, for servos and LEDs. Its cable plugs into "
                "this 6-pin header: V+ VCC SDA SCL OE GND from pin 1",
                _legs("V+", "VCC", "SDA", "SCL", "OE", "GND"), value="PCA9685",
                ref_prefix="J",
                source=(
                    "Adafruit 16-channel PWM/Servo board (rev C) Eagle board, the 1 x 6 header "
                    "along its short edge, numbered from the V+ end; its silkscreen reads the "
                    "other way, GND first. V+ is the servo supply, joined to the channels' middle "
                    "pins and to the screw terminal through a reverse-polarity MOSFET, and VCC "
                    "is the chip's 3.3 to 5 V"
                ),
                check=(
                    "V+ is the servo supply and is not the chip's VCC: bring each from its own "
                    "source, with the grounds joined. OE enables the outputs when low and "
                    "a 10k on the board holds it low, so it can be left unwired. The servo plugs are on the board's 16 channel headers, not on "
                    "this one. " + _CABLED_CHECK
                ),
                aliases=("PCA9685", "servo driver", "servo shield", "16 channel PWM", "PWM driver",
                         "servo sürücü")),
    CatalogPart("adafruit-bh1750", "Adafruit BH1750 light sensor (on a header)", "sensor",
                "hdr-1x6",
                "Light sensor, 1 to 65535 lux, on I2C. Its cable plugs into this 6-pin header: "
                "VIN 3Vo GND SCL SDA ADDR from pin 1",
                _legs("VIN", "3Vo", "GND", "SCL", "SDA", "ADDR"), value="BH1750",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its BH1750 breakout "
                    "(github.com/adafruit/Adafruit-BH1750-PCB), the 6-pin header JP1 along the "
                    "board's edge: pad 1 at VIN and every name read off its silkscreen, each "
                    "pad's net checked against the board's nets"
                ),
                check=(
                    "VIN takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the "
                    "sensor's supply, and 3Vo is that regulator's output, not a second input. "
                    "SCL and SDA go through level-shifting transistors, so the bus may run at "
                    "VIN's level. The silkscreen gives the default I2C address as 0x23: a "
                    "resistor on the board holds ADDR low, and the solder jumper beside it "
                    "ties ADDR to 3.3 V for the other address, so leave ADDR unwired for the "
                    "default. Other BH1750 boards carry a different header, so "
                    "compare the names printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("BH1750", "light sensor", "lux sensor", "GY-302", "ışık sensörü",
                         "lux")),
    CatalogPart("adafruit-aht20", "Adafruit AHT20 temperature and humidity sensor (on a header)",
                "sensor", "hdr-1x4",
                "Temperature and humidity sensor, on I2C. Its cable plugs into this 4-pin "
                "header: VIN GND SCL SDA from pin 1",
                _legs("VIN", "GND", "SCL", "SDA"), value="AHT20", ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its AHT20 breakout "
                    "(github.com/adafruit/Adafruit-AHT20-PCB), the 4-pin header JP2: pad 1 at "
                    "VIN and every name read off its silkscreen, each pad's net checked against "
                    "the board's nets"
                ),
                check=(
                    "VIN takes 3 to 5 V by the board's silkscreen, and the board has no "
                    "regulator: the sensor's supply is VIN through a resistor and a capacitor, "
                    "and the pull-ups on SCL and SDA go to VIN, so the bus idles at VIN's "
                    "level. Other AHT20 boards carry a different header, so compare the names "
                    "printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("AHT20", "AHT10", "temperature sensor", "humidity sensor",
                         "sıcaklık nem sensörü", "nem sensörü")),
    CatalogPart("adafruit-vl53l0x", "Adafruit VL53L0X time-of-flight distance sensor (on a header)",
                "sensor", "hdr-1x7",
                "Laser distance sensor, about 30 to 1000 mm, on I2C. Its cable plugs into "
                "this 7-pin header: VIN 2v8 GND GPIO SHDN SCL SDA from pin 1",
                _legs("VIN", "2v8", "GND", "GPIO", "SHDN", "SCL", "SDA"), value="VL53L0X",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its VL53L0X breakout "
                    "(github.com/adafruit/Adafruit-VL53L0X-ToF-Distance-Sensor-PCB, 'Adafruit "
                    "VL53L0X'), the 7-pin header JP1: pad 1 at VIN and every name read off its "
                    "silkscreen, each pad's net checked against the board's nets. The silkscreen "
                    "gives the range as about 30 to 1000 mm"
                ),
                check=(
                    "VIN takes 3 to 5 V by the board's silkscreen: a 2.8 V regulator makes the "
                    "sensor's supply, and 2v8 is its output, not a second input. SCL and SDA "
                    "go through level-shifting transistors, so the bus may run at VIN's "
                    "level. SHDN is the sensor's XSHUT line, held high by a resistor on the "
                    "board: pull it low to switch the sensor off, or leave it unwired. GPIO is "
                    "the sensor's interrupt output and can stay unwired. Other VL53L0X boards "
                    "carry a different header, so compare the names printed on yours with "
                    "these. " + _CABLED_CHECK
                ),
                aliases=("VL53L0X", "ToF", "time of flight", "laser distance", "distance sensor",
                         "mesafe sensörü")),
    CatalogPart("adafruit-apds9960", "Adafruit APDS9960 gesture and colour sensor (on a header)",
                "sensor", "hdr-1x6",
                "Proximity, gesture, colour and ambient light sensor, on I2C. Its cable plugs "
                "into this 6-pin header: VIN 3Vo GND SCL SDA INT from pin 1",
                _legs("VIN", "3Vo", "GND", "SCL", "SDA", "INT"), value="APDS9960",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its APDS9960 breakout "
                    "(github.com/adafruit/Adafruit-APDS9960-Breakout-PCB, 'Adafruit APDS9960 "
                    "Proximity Sensor'), the 6-pin header JP1: pad 1 at VIN and every name read "
                    "off its silkscreen, each pad's net checked against the board's nets; the "
                    "address from Broadcom's APDS-9960 datasheet"
                ),
                check=(
                    "VIN takes 3 to 5 V: a 3.3 V regulator makes the sensor's supply, and 3Vo "
                    "is its output, not a second input. SCL and SDA go through level-shifting "
                    "transistors with 10k pull-ups on both sides, so the bus idles at VIN's "
                    "level. INT is the sensor's open-drain interrupt, pulled up to VIN by a "
                    "10k: it goes low on a gesture or a threshold, and can stay unwired when the "
                    "sensor is polled. The address is 0x39 and cannot be changed. Other "
                    "APDS9960 boards carry a different header, so compare the names printed on "
                    "yours with these. " + _CABLED_CHECK
                ),
                aliases=("APDS9960", "APDS-9960", "gesture sensor", "gesture", "colour sensor",
                         "proximity sensor", "jest sensörü", "renk sensörü")),
    CatalogPart("adafruit-vl53l1x", "Adafruit VL53L1X time-of-flight distance sensor (on a header)",
                "sensor", "hdr-1x6",
                "Laser distance sensor, up to about 4 m, on I2C. Its cable plugs into this "
                "6-pin header: VIN GND SCL SDA GPIO XSHUT from pin 1",
                _legs("VIN", "GND", "SCL", "SDA", "GPIO", "XSHUT"), value="VL53L1X",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its VL53L1X breakout "
                    "(github.com/adafruit/Adafruit-VL53L1X-PCB, 'Adafruit VL53L1X'), the 6-pin "
                    "header JP2: pad 1 at VIN and every name read off its silkscreen, each pad's "
                    "net checked against the board's nets; the range and the address from ST's "
                    "VL53L1X datasheet"
                ),
                check=(
                    "VIN takes 3 to 5 V: a 2.8 V regulator makes the sensor's supply and stays "
                    "on the board. SCL and SDA go through level-shifting transistors, so the "
                    "bus may run at VIN's level. XSHUT is held high by a 10k on the sensor's "
                    "side of a diode: pull it low to switch the sensor off. The diode keeps a "
                    "high from the controller off the sensor, so it can stay unwired. GPIO is "
                    "the sensor's interrupt output, pulled up to 2.8 V and not to VIN, so a "
                    "5 V controller may not read it as high: it can stay unwired. The address "
                    "is 0x29 until the software changes it, and the range is about 4 m in the "
                    "dark and less in daylight. Other VL53L1X boards carry a different header, "
                    "so compare the names printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("VL53L1X", "VL53L1", "ToF", "time of flight", "laser distance",
                         "distance sensor", "mesafe sensörü", "lazer mesafe")),
    CatalogPart("adafruit-adxl345", "Adafruit ADXL345 accelerometer (on a header)", "sensor",
                "hdr-1x9",
                "3-axis accelerometer, on I2C or SPI. Its cable plugs into this 9-pin header: "
                "VIN 3V3 GND CS INT1 INT2 SDO SDA SCL from pin 1",
                _legs("VIN", "3V3", "GND", "CS", "INT1", "INT2", "SDO", "SDA", "SCL"),
                value="ADXL345", ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its ADXL345 breakout "
                    "(github.com/adafruit/Adafruit_ADXL345_PCB), the 9-pin header JP1: pad 1 at "
                    "VIN and every name read off its silkscreen, each pad's net checked against "
                    "the board's nets"
                ),
                check=(
                    "VIN feeds a regulator on the board and 3V3 is that regulator's output, "
                    "not a second input. SCL and SDA go through level-shifting transistors, so "
                    "the bus may run at VIN's level. CS is pulled high on the board, which "
                    "leaves the chip on I2C: pull it low only to use SPI. SDO is pulled low on "
                    "the board, which makes the I2C address 0x53; tie it to 3V3 for 0x1D. "
                    "INT1 and INT2 are the chip's interrupt outputs and can stay unwired. "
                    "Other ADXL345 boards carry a different header, so compare the names "
                    "printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("ADXL345", "GY-291", "accelerometer", "ivmeölçer", "ivme sensörü")),
    CatalogPart("adafruit-sht31", "Adafruit SHT31-D temperature and humidity sensor (on a header)",
                "sensor", "hdr-1x7",
                "Temperature and humidity sensor, on I2C. Its cable plugs into this 7-pin "
                "header: VIN GND SCL SDA ADR RST ALR from pin 1",
                _legs("VIN", "GND", "SCL", "SDA", "ADR", "RST", "ALR"), value="SHT31",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its SHT31-D breakout "
                    "(github.com/adafruit/Adafruit-SHT31-Sensor-Breakout-PCB), the 7-pin header JP2: "
                    "pad 1 at VIN and every name read off its silkscreen, each pad's net "
                    "checked against the board's nets. The silkscreen reads Vin and Logic "
                    "3.3-5V"
                ),
                check=(
                    "VIN and the logic take 3.3 to 5 V by the board's silkscreen, and the board "
                    "has no regulator. Resistors on the board pull SCL, SDA and RST up to the "
                    "sensor's supply, and ADR is pulled low, which makes the I2C address 0x44; "
                    "tie ADR to VIN for 0x45. RST is the sensor's reset line (pull it low to "
                    "reset) and ALR its alert output: both can stay unwired. Other SHT31 "
                    "boards carry a different header, so compare the names printed on yours "
                    "with these. " + _CABLED_CHECK
                ),
                aliases=("SHT31", "SHT31-D", "SHT3x", "temperature sensor", "humidity sensor",
                         "sıcaklık nem sensörü", "nem sensörü")),
    CatalogPart("sparkfun-max30105", "SparkFun MAX30105 particle and pulse sensor (on a header)",
                "sensor", "hdr-1x5",
                "Particle, pulse and pulse-oximeter sensor, on I2C. Its cable plugs into this "
                "5-pin header: SCL SDA 5V GND !INT from pin 1",
                _legs("SCL", "SDA", "5V", "GND", "!INT"), value="MAX30105", ref_prefix="J",
                source=(
                    "SparkFun's own Eagle board for its MAX30105 breakout "
                    "(github.com/sparkfun/MAX30105_Particle_Sensor_Breakout, "
                    "Hardware/MAX30105_Breakout.brd), the 5-pin header J2: pad 1 at SCL and "
                    "every name read off its silkscreen, each pad's net checked against the "
                    "board's nets. The supply note is the repository's readme"
                ),
                check=(
                    "The 5V pad feeds the sensor's LEDs directly and a 1.8 V regulator for its "
                    "logic. SCL and SDA go through level-shifting MOSFETs, so the bus may run "
                    "at the 5V pad's level. The readme says the board needs 3.3 V to run the "
                    "red and infrared LEDs and recommends 3.5 V for the green one, so the pad "
                    "is not only a 5 V input. The bus pull-ups and the !INT pull-up go to the "
                    "5V pad through the PU and INT solder jumpers, which the board file draws "
                    "closed by a trace. !INT is the sensor's interrupt output, active low, and "
                    "can stay unwired. Other MAX30102 and MAX30105 boards carry a different "
                    "header, so compare the names printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("MAX30105", "MAX30102", "MAX30100", "pulse oximeter", "heart rate sensor",
                         "pulse sensor", "nabız sensörü", "kalp atışı sensörü", "nabız oksimetre")),
    CatalogPart("adafruit-mcp4725", "Adafruit MCP4725 12-bit DAC (on a header)", "sensor",
                "hdr-1x6",
                "12-bit digital-to-analog converter, on I2C. Its cable plugs into this 6-pin "
                "header: VDD GND SCL SDA A0 VOUT from pin 1",
                _legs("VDD", "GND", "SCL", "SDA", "A0", "VOUT"), value="MCP4725",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its MCP4725 breakout "
                    "(github.com/adafruit/Adafruit-MCP4725-PCB, 'Adafruit MCP4725 Original'), "
                    "the 6-pin header JP1: pad 1 at VDD and every name read off its silkscreen, "
                    "each pad's net checked against the board's nets. The silkscreen gives the "
                    "supply as 2.7 to 5.5 V and the address as 110001 followed by A0"
                ),
                check=(
                    "VDD takes 2.7 to 5.5 V by the board's silkscreen, and VOUT swings between "
                    "0 V and VDD. Resistors on the board pull SCL and SDA up to VDD, and A0 is "
                    "pulled low, which makes the I2C address 0x62; tie A0 to VDD for 0x63. "
                    "Other MCP4725 boards carry a different header, so compare the names "
                    "printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("MCP4725", "DAC", "digital to analog", "12 bit DAC", "analog output",
                         "dijital analog çevirici")),
    CatalogPart("adafruit-tcs34725", "Adafruit TCS34725 RGB colour sensor (on a header)",
                "sensor", "hdr-1x7",
                "RGB colour and light sensor with an infrared filter, on I2C. Its cable plugs "
                "into this 7-pin header: VIN GND 3V3 SCL SDA INT LED from pin 1",
                _legs("VIN", "GND", "3V3", "SCL", "SDA", "INT", "LED"), value="TCS34725",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its TCS34725 breakout "
                    "(github.com/adafruit/Adafruit-TCS34725-Color-Sensor-Breakout-PCB, "
                    "'Adafruit TCS34725'), the 7-pin header JP1: pad 1 at VIN and every name "
                    "read off its silkscreen, each pad's net checked against the board's nets. "
                    "The silkscreen reads Vin 3.3-5V and Logic 5V safe"
                ),
                check=(
                    "VIN takes 3.3 to 5 V by the board's silkscreen: a 3.3 V regulator makes "
                    "the sensor's supply, and 3V3 is its output, not a second input. SCL and "
                    "SDA go through level-shifting transistors, so the bus is safe at 5 V. "
                    "LED is the gate of the transistor that switches the board's white LED, "
                    "and a resistor holds it high, so the LED is on until LED is pulled low. "
                    "INT comes straight from the sensor with no pull-up on the board, so "
                    "leave it unwired unless the program uses it. Other TCS34725 boards carry "
                    "a different header, so compare the names printed on yours with these. "
                    + _CABLED_CHECK
                ),
                aliases=("TCS34725", "TCS3472", "colour sensor", "color sensor", "RGB sensor",
                         "renk sensörü")),
    CatalogPart("max6675-module", "MAX6675 thermocouple module (on a header)", "sensor", "hdr-1x5",
                "K-type thermocouple amplifier, 0 to 1023 C, on SPI: an oven, a kiln or a hot plate. Its cable "
                "plugs into this 5-pin header: GND VCC SCK CS SO from pin 1",
                _legs("GND", "VCC", "SCK", "CS", "SO"), value="MAX6675",
                ref_prefix="J",
                source=(
                    "The common MAX6675 module as its sellers and guides give it: GND, VCC, SCK, CS, SO, "
                    "15 x 25 mm (Orwin Tech, BlueGrays, ShillehTek); the chip is Analog Devices' MAX6675"
                ),
                check=(
                    "The thermocouple goes to the module's own screw terminal, its + and - as they are "
                    "marked there: the wrong way round it reads colder as it gets hotter. It measures five "
                    "times a second at most and nothing below 0 C. " + _CABLED_CHECK
                ),
                aliases=("MAX6675", "thermocouple", "K-type", "termokupl", "ısıl çift", "oven thermometer", "kiln",
                         "fırın", "yüksek sıcaklık", "heat", "热电偶")),
    CatalogPart("adafruit-max31855", "Adafruit MAX31855 thermocouple amplifier (on a header)",
                "sensor", "hdr-1x6",
                "K-type thermocouple amplifier, -200 to 1350 C, on SPI. Its cable plugs into "
                "this 6-pin header: Vin 3Vo GND DO CS CLK from pin 1",
                _legs("Vin", "3Vo", "GND", "DO", "CS", "CLK"), value="MAX31855",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its MAX31855 breakout, version 2 "
                    "(github.com/adafruit/Adafruit-MAX31855-breakout-board, "
                    "'Adafruit_MAX31855 v2'), the 6-pin header JP1: pad 1 at Vin and every "
                    "name read off its silkscreen, each pad's net checked against the board's "
                    "nets. The silkscreen gives Vin 3-5 VDC, 3Vo 3.3 V out at 100 mA, logic "
                    "3-5 V compatible, K-type wire only, range -200 to 1350 C"
                ),
                check=(
                    "Vin takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes "
                    "the chip's supply, and 3Vo is its output, up to 100 mA, not a second "
                    "input. CS and CLK reach the chip through a diode and a pull-up to 3.3 V, "
                    "which is what makes them 5 V compatible; DO is the chip's own output. "
                    "The thermocouple itself goes to the screw terminal on the board, not to "
                    "this header: the silkscreen marks yellow as + and red as -, and says "
                    "K-type wire only. Other MAX31855 boards carry a different header, so "
                    "compare the names printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("MAX31855", "thermocouple", "K-type", "K type thermocouple",
                         "termokupl", "sıcaklık sensörü")),
    CatalogPart("adafruit-hmc5883l", "Adafruit HMC5883L compass (on a header)", "sensor",
                "hdr-1x6",
                "3-axis magnetometer (compass), on I2C. Its cable plugs into this 6-pin "
                "header: VIN GND 3Vo SDA SCL RDY from pin 1",
                _legs("VIN", "GND", "3Vo", "SDA", "SCL", "RDY"), value="HMC5883L",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its HMC5883L breakout "
                    "(github.com/adafruit/Adafruit-HMC5883-Mag-Compass-Sensor-PCB), the 6-pin "
                    "header JP1: pad 1 at VIN and every name read off its silkscreen, each "
                    "pad's net checked against the board's nets. The silkscreen reads VIN "
                    "3.3-5V and Logic 5V safe"
                ),
                check=(
                    "VIN takes 3.3 to 5 V by the board's silkscreen: a 3.3 V regulator makes "
                    "the sensor's supply, and 3Vo is its output, not a second input. SDA and "
                    "SCL go through level-shifting transistors, so the bus is safe at 5 V. "
                    "RDY is the sensor's data-ready output, straight from the chip, and can "
                    "stay unwired. Other HMC5883L boards carry a different header, so compare "
                    "the names printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("HMC5883L", "HMC5883", "compass", "magnetometer", "pusula",
                         "manyetometre")),
    CatalogPart("adafruit-ccs811", "Adafruit CCS811 air quality sensor (on a header)", "sensor",
                "hdr-1x8",
                "Air quality (eCO2 and TVOC) sensor, on I2C. Its cable plugs into this 8-pin "
                "header: VIN 3V3 GND SDA SCL !WAKE !RST !INT from pin 1",
                _legs("VIN", "3V3", "GND", "SDA", "SCL", "!WAKE", "!RST", "!INT"),
                value="CCS811", ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its CCS811 breakout "
                    "(github.com/adafruit/Adafruit-CCS811-Breakout-PCB, 'CCS811 Rev B'), the "
                    "8-pin header JP3: pad 1 at VIN and every name read off its silkscreen, each "
                    "pad's net checked against the board's nets. The silkscreen reads Vin 3-5VDC "
                    "and Vlogic 3-5VDC"
                ),
                check=(
                    "VIN takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the "
                    "chip's supply, and 3V3 is its output, not a second input. SDA and SCL go "
                    "through level-shifting transistors, so the bus may run at VIN's level. "
                    "!WAKE and !RST are held high by resistors on the board, each through a "
                    "diode, so a pin pulling them low from outside works at either logic "
                    "level. By the chip's datasheet !WAKE must be low while the chip talks on "
                    "I2C, so wire it to GND or to a pin; pulling !RST low resets the chip. "
                    "!INT comes straight from the chip and can stay unwired. Other CCS811 "
                    "boards carry a different header, so compare the names printed on yours "
                    "with these. " + _CABLED_CHECK
                ),
                aliases=("CCS811", "air quality sensor", "eCO2", "TVOC",
                         "hava kalitesi sensörü")),
    CatalogPart("adafruit-lsm6ds3", "Adafruit LSM6DS3 accelerometer and gyro (on a header)",
                "sensor", "hdr-1x9",
                "6-axis accelerometer and gyroscope, on I2C or SPI. Its cable plugs into this "
                "9-pin header: VIN 3Vo GND SCL SDA DO CS I1 I2 from pin 1",
                _legs("VIN", "3Vo", "GND", "SCL", "SDA", "DO", "CS", "I1", "I2"),
                value="LSM6DS3", ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its LSM6DS3 breakout "
                    "(github.com/adafruit/Adafruit-LSM6DS3TR-C-PCB, 'Adafruit_LSM6DS3'), the "
                    "9-pin primary header JP1: pad 1 at VIN and every name read off its "
                    "silkscreen, each pad's net checked against the board's nets. The silkscreen "
                    "reads I2C VLogic/Vcc 3-5VDC and I2C Addr 0x6A. Its 5-pin auxiliary I2C "
                    "header JP2 is not on this part"
                ),
                check=(
                    "VIN takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the "
                    "chip's supply, and 3Vo is its output, not a second input. SCL and SDA go "
                    "through level-shifting transistors, so the bus may run at VIN's level. "
                    "CS is held high on the board through a diode, which leaves the chip on "
                    "I2C: pull it low only to use SPI. DO is the chip's SDO and, on I2C, its "
                    "address bit: the board holds it low for the 0x6A the silkscreen gives, and "
                    "the AD0 solder jumper ties it to 3.3 V for the other address. I1 and I2 "
                    "are the interrupt outputs and can stay unwired. The board's second "
                    "header, the chip's auxiliary I2C for a sensor hub, is not drawn here. "
                    "Other LSM6DS3 boards carry a different header, so compare the names "
                    "printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("LSM6DS3", "LSM6DS3TR-C", "IMU", "6 axis", "accelerometer gyro",
                         "ivme jiroskop")),
    CatalogPart("adafruit-bno055", "Adafruit BNO055 orientation sensor (on a header)", "sensor",
                "hdr-1x6",
                "9-axis orientation sensor with sensor fusion, on I2C. Its cable plugs into this "
                "6-pin header: Vin 3Vo GND SDA SCL RST from pin 1",
                _legs("Vin", "3Vo", "GND", "SDA", "SCL", "RST"), value="BNO055",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its BNO055 breakout "
                    "(github.com/adafruit/Adafruit-BNO055-Breakout-PCB, 'Adafruit BNO055'), the "
                    "6-pin header JP1: pad 1 at Vin and every name read off its silkscreen, each "
                    "pad's net checked against the board's nets. The silkscreen reads Vin 3-5V "
                    "DC, 3V logic, SDA/SCL/RST 5V ok. Its 4-pin header JP2 (PS0 PS1 INT ADR) is "
                    "not on this part"
                ),
                check=(
                    "Vin takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the "
                    "chip's supply, and 3Vo is its output, not a second input. SDA and SCL go "
                    "through level-shifting transistors and RST through a diode, which is what "
                    "the silkscreen means by 5 V OK. The board's second header, PS0, PS1, INT "
                    "and ADR, is not drawn here: the board holds all three inputs low, which "
                    "is I2C at 0x28, and ADR tied to 3.3 V gives 0x29. Other BNO055 boards "
                    "carry a different header, so compare the names printed on yours with "
                    "these. " + _CABLED_CHECK
                ),
                aliases=("BNO055", "BNO", "orientation sensor", "9 axis", "IMU",
                         "yönelim sensörü")),
    CatalogPart("adafruit-as5600", "Adafruit AS5600 magnetic angle sensor (on a header)",
                "sensor", "hdr-1x6",
                "12-bit magnetic rotary position sensor, on I2C. Its cable plugs into this "
                "6-pin header: VIN 3Vo GND SCL SDA OUT from pin 1",
                _legs("VIN", "3Vo", "GND", "SCL", "SDA", "OUT"), value="AS5600",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its AS5600 breakout "
                    "(github.com/adafruit/Adafruit-AS5600-Magnetic-Angle-Sensor-PCB), the 6-pin "
                    "header JP1: pad 1 at VIN and every name read off its silkscreen, each "
                    "pad's net checked against the board's nets. The silkscreen reads Vcc/logic "
                    "3-5VDC and I2C Addr 0x36"
                ),
                check=(
                    "VIN takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the "
                    "chip's supply, and 3Vo is its output, not a second input. SCL and SDA go "
                    "through level-shifting transistors, so the bus may run at VIN's level. "
                    "OUT comes straight from the chip and is its analog or PWM output, as the "
                    "chip is set up. The board ties the chip's DIR pin low with a closed "
                    "solder jumper. Other AS5600 boards carry a different header, so compare "
                    "the names printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("AS5600", "magnetic encoder", "angle sensor", "rotary position",
                         "manyetik enkoder", "açı sensörü")),
    CatalogPart("adafruit-qmc5883p", "Adafruit QMC5883P magnetometer (on a header)", "sensor",
                "hdr-1x5",
                "3-axis magnetometer (compass), on I2C. Its cable plugs into this 5-pin "
                "header: VIN 3Vo GND SCL SDA from pin 1",
                _legs("VIN", "3Vo", "GND", "SCL", "SDA"), value="QMC5883P", ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its QMC5883P breakout "
                    "(github.com/adafruit/Adafruit-QMC5883P-Triple-Axis-Magnetometer-PCB), the "
                    "5-pin header JP2: pad 1 at VIN and every name read off its silkscreen, "
                    "each pad's net checked against the board's nets. The silkscreen reads "
                    "VLogic/Vcc 3-5VDC and I2C address 0x2C"
                ),
                check=(
                    "VIN takes 3 to 5 V by the board's silkscreen: a 3.3 V regulator makes the "
                    "chip's supply, and 3Vo is its output, not a second input. SCL and SDA go "
                    "through level-shifting transistors, so the bus may run at VIN's level. "
                    "The QMC5883P is not the QMC5883L or the HMC5883L: its I2C address is "
                    "0x2C by the silkscreen, so code written for those two will not find it. "
                    "Other QMC5883P boards carry a different header, so compare the names "
                    "printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("QMC5883P", "QMC5883", "compass", "magnetometer", "pusula",
                         "manyetometre")),
    CatalogPart("sparkfun-temt6000", "SparkFun TEMT6000 ambient light sensor (on a header)",
                "sensor", "hdr-1x3",
                "Analog ambient light sensor, a phototransistor with its resistor. Its cable "
                "plugs into this 3-pin header: VCC GND SIG from pin 1",
                _legs("VCC", "GND", "SIG"), value="TEMT6000", ref_prefix="J",
                source=(
                    "SparkFun's own Eagle board for its TEMT6000 breakout "
                    "(github.com/sparkfun/Ambient_Light_Sensor_Breakout-TEMT6000), the 3-pin "
                    "header JP4: pad 1 at VCC and every name read off its silkscreen, each "
                    "pad's net checked against the board's nets"
                ),
                check=(
                    "The phototransistor's collector is on VCC and its emitter is SIG, with a "
                    "10k resistor from SIG to GND on the board, so SIG is a voltage that rises "
                    "with the light, for an analog input. The board prints no supply range: "
                    "read the one on the maker's page for the revision you hold. Other TEMT6000 "
                    "boards carry a different header, so compare the names printed on yours "
                    "with these. " + _CABLED_CHECK
                ),
                aliases=("TEMT6000", "analog light sensor", "ışık sensörü")),
    CatalogPart("adafruit-max98357", "Adafruit MAX98357 I2S amplifier (on a header)",
                "connector", "hdr-1x7",
                "I2S class D mono amplifier, 3 W into 4 to 8 ohm. Its cable plugs into this "
                "7-pin header: Vin GND SD GAIN DIN BCLK LRC from pin 1",
                _legs("Vin", "GND", "SD", "GAIN", "DIN", "BCLK", "LRC"), value="MAX98357",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its MAX98357A breakout "
                    "(github.com/adafruit/Adafruit-MAX98357-I2S-Amp-Breakout), the 7-pin "
                    "header JP1: pad 1 at Vin and every name read off its silkscreen, each "
                    "pad's net checked against the board's nets. The silkscreen reads Vin "
                    "2.5-5.5V, Default 9db Gain & (L+R)/2 out and 4-8 ohm 3W"
                ),
                check=(
                    "Vin takes 2.5 to 5.5 V by the board's silkscreen and is the chip's supply "
                    "itself, with no regulator between. SD is the chip's SD_MODE, held high "
                    "through a 1 megohm resistor on the board, so left unwired the amplifier "
                    "plays, as (L+R)/2 by the silkscreen; GAIN left open is the 9 dB the "
                    "silkscreen gives as default. DIN, BCLK and LRC are the I2S data, bit clock "
                    "and word select. The speaker goes to the board's 2-pin screw terminal, not "
                    "drawn here: both of its terminals are driven by the chip, so neither goes "
                    "to GND. Other MAX98357 boards carry a different header, so compare the "
                    "names printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("MAX98357", "MAX98357A", "I2S amp", "I2S amplifier", "I2S ses yükseltici", "ses amfisi")),
    CatalogPart("adafruit-tmc2209", "Adafruit TMC2209 stepper driver (on a header)", "connector",
                "hdr-1x10",
                "Stepper motor driver with step and direction pins and a serial UART. Its cable "
                "plugs into this 10-pin header: VDD GND DIR STEP MS1 MS2 DIAG INDEX UART EN "
                "from pin 1",
                _legs("VDD", "GND", "DIR", "STEP", "MS1", "MS2", "DIAG", "INDEX", "UART", "EN"),
                value="TMC2209", ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its TMC2209 breakout "
                    "(github.com/adafruit/Adafruit-TMC2209-Breakout-PCB), the 10-pin header "
                    "JP4: pad 1 at VDD and every name read off its silkscreen, each pad's net "
                    "checked against the board's nets. The silkscreen reads Vdd/Vlogic 3~5VDC "
                    "and VMotor 5-29VDC. Its 6-pin motor terminal JP1 is not on this part"
                ),
                check=(
                    "VDD is the logic supply, 3 to 5 V by the silkscreen. The motor's supply, "
                    "5 to 29 V by the silkscreen, and the four coil outputs are on the board's "
                    "6-pin terminal, not drawn here: its ground and this header's GND must be "
                    "joined. STEP and DIR move the motor; EN is the chip's enable, which the "
                    "datasheet makes active low; MS1 and MS2 pick the microstep, 8, 16, 32 or "
                    "64 by the silkscreen. UART is the chip's single-wire serial, for the "
                    "advanced settings. DIAG and INDEX are outputs from the chip and can stay "
                    "unwired. The board's trimmer sets the current limit, 0 to 2 A by its "
                    "silkscreen. Other TMC2209 boards carry a different header, so compare the "
                    "names printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("TMC2209", "silent stepper driver", "stepper driver")),
    CatalogPart("sparkfun-ad8232", "SparkFun AD8232 heart rate monitor (on a header)", "sensor",
                "hdr-1x6",
                "Single-lead ECG front end with an analog output. Its cable plugs into this "
                "6-pin header: GND 3.3V OUTPUT LO- LO+ !SDN from pin 1",
                _legs("GND", "3.3V", "OUTPUT", "LO-", "LO+", "!SDN"), value="AD8232",
                ref_prefix="J",
                source=(
                    "SparkFun's own Eagle board for its AD8232 heart rate monitor "
                    "(github.com/sparkfun/AD8232_Heart_Rate_Monitor), the 6-pin header JP3: "
                    "pad 1 at GND and every name read off its silkscreen, each pad's net "
                    "checked against the board's nets. Its 3-pin electrode header JP1 (RL LA "
                    "RA) and 3.5 mm jack are not on this part"
                ),
                check=(
                    "3.3V feeds the chip directly, with no regulator on the board, and the "
                    "AD8232 is a 2.0 to 3.5 V part by its datasheet: never feed it 5 V. OUTPUT "
                    "is the analog signal. LO- and LO+ are the leads-off detection outputs. "
                    "!SDN is the shutdown pin, held high by a 10k resistor on the board, so "
                    "left unwired the chip runs and pulling it low shuts it down. The "
                    "electrodes, RL, LA and RA, go to the board's separate 3-pin header or its "
                    "3.5 mm jack, not drawn here. Other AD8232 boards carry a different "
                    "header, so compare the names printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("AD8232", "ECG", "EKG", "heart rate monitor", "kalp ritmi", "EKG sensörü")),
    CatalogPart("adafruit-mpr121", "Adafruit MPR121 capacitive touch sensor (on a header)",
                "sensor", "hdr-1x7",
                "12-key capacitive touch sensor, on I2C. Its cable plugs into this 7-pin "
                "header: VIN 3Vo GND ADDR SDA SCL IRQ from pin 1",
                _legs("VIN", "3Vo", "GND", "ADDR", "SDA", "SCL", "IRQ"), value="MPR121",
                ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its MPR121 breakout "
                    "(github.com/adafruit/Adafruit-MPR121-PCB, 'Adafruit MPR121 Breakout'), the "
                    "7-pin header JP2 along one long edge: pad 1 at VIN and every name read off "
                    "its silkscreen, each pad's net checked against the board's nets; the "
                    "address options and the regulator's current from Adafruit's pinout page "
                    "for the board. The board's other header, 13 pins for the twelve electrodes "
                    "and a ground, is not drawn"
                ),
                check=(
                    "VIN takes 3 to 5 V: a 3.3 V regulator makes the chip's supply, and 3Vo is "
                    "its output (100 mA by Adafruit's page), not a second input. SDA and SCL go "
                    "through level-shifting transistors with 10k pull-ups to VIN, so the bus "
                    "idles at VIN's level. A 100k resistor holds ADDR low for the address "
                    "0x5A; tying ADDR to 3Vo gives 0x5B, to SDA 0x5C and to SCL 0x5D, so leave "
                    "it unwired for the default. IRQ is the chip's own 3.3 V line, pulled up "
                    "by the board's LED and a 1k resistor: it goes low when a touch changes "
                    "and stays low until the chip is read over I2C, so it can stay unwired. "
                    "The electrodes are on the 13-pin header along the other edge, which this "
                    "part does not have: wire them to your touch pads from the board's own "
                    "header. Other MPR121 boards carry a different header, so compare the "
                    "names printed on yours with these. " + _CABLED_CHECK
                ),
                aliases=("MPR121", "capacitive touch", "touch sensor", "12 key touch",
                         "dokunmatik sensör", "kapasitif dokunmatik")),
    CatalogPart("hc-12", "HC-12 433 MHz serial radio module (on a header)", "connector",
                "hdr-1x5",
                "433 MHz wireless serial module, about 1 km in the open. Its cable plugs into "
                "this 5-pin header: VCC GND RXD TXD SET from pin 1",
                _legs("VCC", "GND", "RXD", "TXD", "SET"), value="HC-12", ref_prefix="J",
                source=(
                    "HC-12 user manual V2.6 (hc01.com), pin definition: pins 1 to 5 are VCC, "
                    "GND, RXD, TXD and SET on a 2.54 mm row, the pads the manual says plug "
                    "straight into a board's row seat; checked against the V2.3A and V2.4 "
                    "manuals, which list the same five pins in the same order. The module's "
                    "other four pads (the antenna pin, two grounds, one not connected) are not "
                    "drawn"
                ),
                check=(
                    "VCC takes 3.2 to 5.5 V and the supply has to give at least 200 mA while "
                    "the module transmits: the manual says that above 4.5 V a 1N4007 diode in "
                    "series with VCC keeps the module's own regulator cool. TXD goes to the "
                    "controller's RX and RXD to its TX. The manuals disagree on RXD's level: "
                    "V2.4 says 3.3 V TTL and V2.6 says 3.3 to 5 V, so from a 5 V board's TX "
                    "bring it down through a divider of 1k and 2k unless the manual for your "
                    "revision says otherwise. SET has a 10k pull-up inside: leave it unwired to "
                    "send and receive, and pull it low to give the module AT commands. Other "
                    "HC-12 boards carry a different header, so compare the names printed on "
                    "yours with these. " + _CABLED_CHECK
                ),
                aliases=("HC12", "433 MHz", "433MHz radio", "433 radio", "serial radio",
                         "SI4463", "kablosuz seri", "433 MHz radyo")),
    CatalogPart("hc-05","HC-05 Bluetooth module, ZS-040 (on a header)", "connector", "hdr-1x6",
                "Bluetooth serial module, master or slave, 3.3 V logic. Its cable plugs into "
                "this 6-pin header: STATE RXD TXD GND VCC EN from pin 1",
                _legs("STATE", "RXD", "TXD", "GND", "VCC", "EN"), value="HC-05", ref_prefix="J",
                source=(
                    "ProtoSupplies HC-05 ZS-040 Bluetooth module, 1 x 6 header (STATE, RXD, TXD, "
                    "GND, VCC, EN; VCC 3.6 to 6 V, the module 3.3 V inside, EN its AT mode)"
                ),
                check=(
                    "TXD goes to the controller's RX and RXD to its TX. RXD is 3.3 V logic: from "
                    "a 5 V board's TX, bring it down through a divider of 1k and 2k. EN and STATE "
                    "can be left unwired. " + _CABLED_CHECK
                ),
                aliases=("Bluetooth", "HC05", "ZS-040", "serial Bluetooth", "Bluetooth modülü")),
    CatalogPart("hc-06", "HC-06 Bluetooth module (on a header)", "connector", "hdr-1x4",
                "Bluetooth serial module, slave only, 3.3 V logic. Its cable plugs into this "
                "4-pin header: VCC GND TXD RXD from pin 1",
                _legs("VCC", "GND", "TXD", "RXD"), value="HC-06", ref_prefix="J",
                source=(
                    "eTechnophiles HC-06 pinout, 4-pin table (VCC, GND, TXD, RXD; RXD 3.3 V "
                    "tolerant, not 5 V)"
                ),
                check=(
                    "TXD goes to the controller's RX and RXD to its TX. RXD is 3.3 V logic: from "
                    "a 5 V board's TX, bring it down through a divider of 1k and 2k. "
                    + _CABLED_CHECK
                ),
                aliases=("Bluetooth", "HC06", "serial Bluetooth", "Bluetooth modülü")),
    CatalogPart("gy-neo6mv2", "NEO-6M GPS module, GY-NEO6MV2 (on a header)", "connector", "hdr-1x4",
                "GPS receiver on a serial port, 3.3 V logic, with its aerial beside it. Its cable "
                "plugs into this 4-pin header: VCC RX TX GND from pin 1",
                _legs("VCC", "RX", "TX", "GND"), value="GY-NEO6MV2", ref_prefix="J",
                source=(
                    "AITRIP GY-NEO6MV2 manual (power pins VCC, RX, TX, GND); u-blox NEO-6 data "
                    "sheet GPS.G6-HW-09005 (3.6 V at most, which the board's own regulator makes); "
                    "raw.org's NEO-6M page, on that regulator and on RX, which takes no 5 V"
                ),
                check=(
                    "TX goes to the controller's RX and RX to its TX. RX is 3.3 V logic: from a 5 V "
                    "board's TX, bring it down through a divider of 1k and 2k, or leave it unwired, "
                    "as most programs only listen. It needs open sky and some minutes for its first "
                    "position. " + _CABLED_CHECK
                ),
                aliases=("GPS", "NEO-6M", "NEO6MV2", "GNSS", "location", "konum")),
    # The common blue MAX485 board: the chip's two sides on two 4-pin headers at its two
    # ends, RO RE DE DI on one and VCC B A GND on the other, as the chip numbers them, with
    # A and B on a screw terminal as well. Here both are one header, in that order.
    CatalogPart("max485-module", "MAX485 RS-485 module (on a header)", "connector", "hdr-1x8",
                "TTL to RS-485 transceiver module, 5 V. Its cable plugs into this 8-pin header: "
                "RO RE DE DI VCC B A GND from pin 1",
                _legs("RO", "RE", "DE", "DI", "VCC", "B", "A", "GND"), value="MAX485",
                ref_prefix="J",
                source=(
                    "Maxim MAX485 datasheet, pin description (1 RO, 2 RE, 3 DE, 4 DI, 5 GND, 6 A, "
                    "7 B, 8 VCC, supply 4.75 to 5.25 V); Kunkune MAX485 TTL to RS-485 module (its "
                    "0.1 in pins VCC A B GND RO RE DE DI, A and B also on a 5.08 mm terminal)"
                ),
                check=(
                    "RE is on when low and DE when high: join them and drive both from one pin to "
                    "switch between listening and sending. A and B are the bus, on the module's "
                    "screw terminal too: A goes to A and B to B along it. " + _CABLED_CHECK
                ),
                aliases=("RS485", "RS-485", "MAX485", "Modbus", "TTL to RS485")),
    # The green ULN2003 board sold with the 28BYJ-48, as a wired header: no maker draws it and
    # sellers' boards come in four sizes (32 to 40.5 mm), so no body is drawn until somebody
    # measures one. The motor plugs into the board's own socket, not into this header.
    CatalogPart("uln2003-board", "ULN2003 stepper driver board (on a header)", "connector",
                "hdr-1x6",
                "Driver board for a 28BYJ-48 stepper. Its cable plugs into this 6-pin header: "
                "IN1 IN2 IN3 IN4 - + from pin 1",
                _legs("IN1", "IN2", "IN3", "IN4", "-", "+"), value="ULN2003 board",
                ref_prefix="J",
                source=(
                    "Makerguides / ProtoSupplies '4 Phase ULN2003 Stepper Motor Driver PCB' "
                    "sheet (inputs A to D, supply 5 to 12 V, 500 mA per output); the board has "
                    "no drawing, so no body is drawn and the header is the wires you run to it"
                ),
                check=(
                    "The four inputs are lettered A to D on the board and IN1 to IN4 under its "
                    "header; the supply is a separate pair of pins, 5 to 12 V, so give a 5 V "
                    "28BYJ-48 5 V and join the supply's - to your logic ground. The motor plugs "
                    "into the board's own white socket, not into this header. " + _CABLED_CHECK
                ),
                aliases=("stepper driver", "28BYJ-48", "ULN2003", "stepper motor board",
                         "step motoru sürücü", "step motor sürücüsü",
                         "adım motoru", "adım motoru sürücüsü")),
    # The red dual H-bridge board of every robot kit. Its signal header is read off a seller's
    # labelled photograph (the arrows from ENA to ENB along the board's edge); no drawing of
    # the board exists, so nothing but the header is drawn.
    CatalogPart("l298n-board", "L298N dual motor driver board (on a header)", "connector",
                "hdr-1x6",
                "Dual H-bridge board for two DC motors. Its cable plugs into this 6-pin "
                "header: ENA IN1 IN2 IN3 IN4 ENB from pin 1",
                _legs("ENA", "IN1", "IN2", "IN3", "IN4", "ENB"), value="L298N board",
                ref_prefix="J",
                source=(
                    "ShillehTek's L298N page, its pinout photograph "
                    "(shillehtek.com/blogs/shillehtek-product-manuals/l298n-motor-driver-"
                    "controller-board-module-for-stepper-motor-dc-dual-h-bridge): the signal "
                    "header ENA, IN1, IN2, IN3, IN4, ENB from one end to the other, and "
                    "separate screw terminals for OUT1 to OUT4 and 12V, GND, 5V; and "
                    "docs.circuit.rocks/motors/l298n for the 12 V terminal's 5 to 35 V and the "
                    "5 V jumper. The board has no drawing, so no body is drawn and the header "
                    "is the wires you run to it"
                ),
                check=(
                    "ENA and ENB enable the two channels and IN1 and IN2, IN3 and IN4 set each "
                    "one's direction. The motors, the motor supply (the 12V terminal) and the "
                    "5V terminal are on the board's own screw terminals, not on this header: "
                    "join the supply's GND to your logic ground. With the motor supply above "
                    "12 V take off the board's 5V jumper and feed your logic separately. "
                    + _CABLED_CHECK
                ),
                aliases=("motor driver", "H-bridge", "L298N", "dc motor driver", "L298", "robot",
                         "motor sürücü", "motor sürücüsü")),
    # The blue RFID-RC522 board of the kits. Numbered from the VCC end, as the seller's photo
    # prints 1 to 8 over its header; the same row read from the other end is SDA first.
    CatalogPart("rc522-module", "RC522 RFID reader module (on a header)", "sensor", "hdr-1x8",
                "13.56 MHz RFID reader on SPI. Its cable plugs into this 8-pin header: 3.3V "
                "RST GND IRQ MISO MOSI SCK SDA from pin 1",
                _legs("3.3V", "RST", "GND", "IRQ", "MISO", "MOSI", "SCK", "SDA"),
                value="RC522", ref_prefix="J",
                source=(
                    "ShillehTek's RC522 manual (shillehtek.com/blogs/shillehtek-product-manuals/"
                    "rc522-rfid-reader-writer-module-13-56mhz-spi-kit-for-arduino-manual), its "
                    "pinout photograph with 1 to 8 printed over the header, and the components101 "
                    "RC522 pinout drawing, both numbering it VCC, RST, GND, IRQ, MISO, MOSI, SCK, "
                    "SDA; the board has no drawing, so no body is drawn and the header is the "
                    "wires you run to it"
                ),
                check=(
                    "Feed it 3.3 V, not 5 V: its supply pin is the one marked 3.3V. SDA is the "
                    "SPI chip select here, not an I2C data line; MISO is also marked SCL and "
                    "TX for the chip's other modes. IRQ may stay unconnected. Sellers print "
                    "the same row from the other end, SDA first: read the names, not the "
                    "place. " + _CABLED_CHECK
                ),
                aliases=("RFID", "RC522", "MFRC522", "RFID-RC522", "NFC", "card reader",
                         "kart okuyucu", "RFID okuyucu")),
    # An alias that is a KY number is written "KY-NNN <word>", never a bare "KY-NNN":
    # part_rank squeezes a part's names into one run of letters and digits, so two bare ones
    # side by side ("KY-010" "KY-012") spell "10k" and the part would answer a search for a
    # 10k resistor. A digit run followed by a word keeps that out; test_a_bare_ky_alias_is_never_next_to_another_ky_alias
    # reads them all.
    CatalogPart("sensor-board-3pin", "3-pin sensor board (S + -), on a header", "sensor", "hdr-1x3",
                "The small three-pin KY boards of a sensor kit: one signal pin, supply "
                "and ground. Its cable plugs into this 3-pin header: S + - from pin 1",
                _legs("S", "+", "-"), value="KY 3-pin", ref_prefix="J",
                source=(
                    "Joy-IT SensorKit X40 manual (16.06.2017, CC BY-NC-SA 3.0), the "
                    "Pinout page of each board, pin names and their order only: KY-001, "
                    "002, 003, 010, 017, 022, 033 and 035 number them Signal, +V, GND; "
                    "KY-004, 006, 012, 015, 018, 020, 021, 031 and 039 number them GND, "
                    "+V, Signal, the same three pins from the other end; the water level "
                    "sensor's S, - and + are Conrad's SE045 datasheet"
                ),
                check=(
                    "The manual numbers some of these boards S + - and others - + S, the "
                    "same three pins from the other end, so a board plugged straight into "
                    "a header must match its silkscreen. S is the signal: an output on a "
                    "sensor, an input on a buzzer. "
                    "A water level sensor prints its three pins - + S, as Conrad's SE045 "
                    "datasheet lists them, S being the signal pin. "
                    + _CABLED_CHECK
                ),
                aliases=("KY-001 temperature sensor", "KY-002 vibration switch",
                         "KY-003 hall sensor", "KY-004 button", "KY-006 passive buzzer",
                         "KY-010 light barrier", "KY-012 active buzzer",
                         "KY-015 temperature humidity sensor", "KY-017 tilt switch",
                         "KY-018 photoresistor", "KY-020 tilt switch", "KY-021 mini reed",
                         "KY-022 IR receiver", "KY-031 sensor (knock)", "KY-033 line tracking",
                         "KY-035 magnetic sensor", "KY-039 heartbeat sensor", "sensor module",
                         "photoresistor module", "hall module", "button module", "tilt module",
                         "reed module", "buzzer module", "IR receiver module",
                         "knock sensor module", "heartbeat sensor module",
                         "line tracking module", "light barrier module",
                         "vibration switch module", "sensör modülü", "vibration sensor",
                         "titreşim sensörü",
                         "water level sensor", "water sensor module", "su seviye sensörü", "su seviyesi sensörü", "su sensörü",
                         "voltage sensor", "gerilim sensörü", "voltaj sensörü", "gerilim ölçer", "voltaj ölçer", "电压传感器")),
    CatalogPart("sensor-board-4pin", "4-pin sensor board (D0 + - A0), on a header", "sensor", "hdr-1x4",
                "The four-pin KY boards with a comparator and a sensitivity trimmer: a "
                "digital and an analog output. Its cable plugs into this 4-pin header: D0 "
                "+ - A0 from pin 1",
                _legs("D0", "+", "-", "A0"), value="KY 4-pin", ref_prefix="J",
                source=(
                    "Joy-IT SensorKit X40 manual (16.06.2017, CC BY-NC-SA 3.0), the "
                    "Pinout pages of KY-024, 025, 026, 028, 036, 037 and 038, pin names "
                    "and order only: digital signal, +V, GND, analog signal. The soil moisture, "
                    "rain and MQ-2 boards (components101.com/sensors/rain-drop-sensor-module, "
                    "components101.com/node/797, the Waveshare MQ-2 datasheet) carry the same "
                    "four outputs and supplies, in the orders the check gives"
                ),
                check=(
                    "The manual calls pin 1 the digital signal and pin 4 the analog "
                    "signal; your board may print other names for them. The digital "
                    "output comes from the on-board comparator, set with the trimmer; the "
                    "analog one is the sensor's own, and the manual says it reads "
                    "inverted: a stronger input is a lower voltage. "
                    "The soil moisture (FC-28, YL-69), rain (YL-83, FC-37) and MQ-2 gas "
                    "boards have the same four pins in other orders, and write the outputs "
                    "DO and AO or DOUT and AOUT: Components101 lists VCC GND D0 A0 for the "
                    "rain board and VCC GND DO AO for the soil one, and Waveshare's MQ-2 "
                    "datasheet lists DOUT AOUT GND VCC. "
                    + _CABLED_CHECK
                ),
                aliases=("KY-024 linear hall sensor", "KY-025 reed", "KY-026 flame sensor", "alev sensörü",
                         "KY-028 thermistor", "KY-036 metal touch", "KY-037 microphone",
                         "KY-038 sound sensor", "flame sensor module", "sound sensor module",
                         "microphone module", "linear hall module", "thermistor module",
                         "metal touch module", "ses sensörü modülü",
                         "FC-28 soil moisture", "YL-69 soil moisture", "soil moisture sensor",
                         "MQ-2 gas sensor", "gas sensor module", "MQ-3", "MQ-4", "MQ-5", "MQ-6", "MQ-7", "MQ-8", "MQ-9", "MQ-135",
                         "YL-83 rain sensor",
                         "FC-37 rain sensor", "rain sensor module", "toprak nem sensörü",
                         "yağmur sensörü", "gaz sensörü", "duman sensörü", "smoke sensor",)),
    CatalogPart("ky-053-ads1115", "KY-053 ADS1115 ADC module (on a header)", "sensor", "hdr-1x10",
                "Four-input analog-to-digital converter board (ADS1115, 16 bit, I2C). Its "
                "cable plugs into this 10-pin header: VDD GND SCL SDA ADDR ALRT A0 A1 A2 "
                "A3 from pin 1",
                _legs("VDD", "GND", "SCL", "SDA", "ADDR", "ALRT", "A0", "A1", "A2", "A3"), value="KY-053", ref_prefix="J",
                source=(
                    "Joy-IT SensorKit X40 manual (16.06.2017, CC BY-NC-SA 3.0), the "
                    "KY-053 page, whose photograph of the board shows the labels printed "
                    "on it, read down its edge: VDD, GND, SCL, SDA, ADDR, ALRT, A0, A1, "
                    "A2, A3; the chip name and '16Bit I2C ADC' are as printed on the "
                    "board in that photograph"
                ),
                check=(
                    "The pins are in the order the manual's photograph shows them down "
                    "the board's edge, VDD at the top. ADDR and ALRT are not part of the "
                    "I2C wiring: connect the supply, SCL and SDA first. "
                    + _CABLED_CHECK
                ),
                aliases=("KY-053 ADS1115", "ADS1115 module", "16 bit ADC", "ADC module",)),
    CatalogPart("ky-051-level-shifter", "KY-051 level shifter module (on a header)", "ic", "hdr-2x6-std",
                "Four-channel voltage translator board with two supply sides, A and B. "
                "Its cable plugs into this 12-pin header: VCCb VCCa B1 A1 B2 A2 B3 A3 B4 "
                "A4 OE GND from pin 1",
                _legs("VCCb", "VCCa", "B1", "A1", "B2", "A2", "B3", "A3", "B4", "A4", "OE", "GND"), value="KY-051", ref_prefix="J",
                source=(
                    "Joy-IT SensorKit X40 manual (16.06.2017, CC BY-NC-SA 3.0), the "
                    "KY-051 page, whose photograph shows the labels printed on the board: "
                    "VCCb, B1, B2, B3, B4, OE down one side and VCCa, A1, A2, A3, A4, GND "
                    "down the other, with VCCa 1.2 to 3.6 V and VCCb 1.7 to 5.5 V, and "
                    "the text that VCCb must be higher than or equal to VCCa. The header "
                    "interleaves the two sides in pairs, the order is ours"
                ),
                check=(
                    "The real board has its two rows of six on opposite edges, so this "
                    "header is not its shape: it is only the twelve wires listed in "
                    "pairs, VCCb with VCCa, B1 with A1 and so on. Wire each by its label. "
                    "The board prints VCCa 1.2 to 3.6 V and VCCb 1.7 to 5.5 V, and the "
                    "manual says VCCb must be higher than or equal to VCCa. GND is on the "
                    "A side: join it to yours. "
                    + _CABLED_CHECK
                ),
                aliases=("KY-051 level shifter", "level converter", "voltage translator",
                         "seviye çevirici",
                         "seviye dönüştürücü")),
    # The cheap Bosch sensor boards most people buy, by the name printed on them. The purple
    # six-pin ones have no regulator and run on 3.3 V; the four-pin GY-BME280 has one.
    CatalogPart("gy-bmp280", "GY-BMP280 pressure sensor module (on a header)", "sensor",
                "hdr-1x6",
                "BMP280 pressure and temperature sensor, I2C or SPI, 3.3 V only. Its cable plugs "
                "into this 6-pin header: VCC GND SCL SDA CSB SDO from pin 1",
                _legs("VCC", "GND", "SCL", "SDA", "CSB", "SDO"), value="GY-BMP280",
                ref_prefix="J",
                source=(
                    "components101 GY-BMP280 module, pin configuration (1 VCC 3.3 V, 2 GND, 3 SCL, "
                    "4 SDA, 5 CSB, 6 SDO; CSB pulled up on the board for I2C, SDO open 0x76)"
                ),
                check=(
                    "It has no regulator: 3.3 V only. For I2C leave CSB unwired; its address is "
                    "0x76 with SDO unwired, 0x77 with SDO to VCC. " + _CABLED_CHECK
                ),
                aliases=("BMP280", "GY-BMP280-3.3", "barometer", "pressure sensor",
                         "basınç sensörü", "barometre")),
    CatalogPart("gy-bme280", "GY-BME280 sensor module, 4-pin (on a header)", "sensor",
                "hdr-1x4",
                "BME280 pressure, humidity and temperature sensor on I2C, with a 3.3 V regulator "
                "for 3.3 or 5 V. Its cable plugs into this 4-pin header: VIN GND SCL SDA from "
                "pin 1",
                _legs("VIN", "GND", "SCL", "SDA"), value="GY-BME280", ref_prefix="J",
                source=(
                    "AZ-Delivery BME280 module datasheet (pins VIN, GND, SCL, SDA; an LM6206 3.3 V "
                    "regulator and a level translator, for 3.3 or 5 V)"
                ),
                check=(
                    "The six-pin GY-BME280-3.3 is another board, with no regulator: check which "
                    "one you have before giving it 5 V. " + _CABLED_CHECK
                ),
                aliases=("BME280", "humidity sensor", "pressure sensor", "nem sensörü",
                         "basınç sensörü", "barometre")),
    CatalogPart("gy-bme280-3v3", "GY-BME280-3.3 sensor module, 6-pin (on a header)", "sensor",
                "hdr-1x6",
                "BME280 pressure, humidity and temperature sensor, I2C or SPI, 3.3 V only. Its "
                "cable plugs into this 6-pin header: VCC GND SCL SDA CSB SDO from pin 1",
                _legs("VCC", "GND", "SCL", "SDA", "CSB", "SDO"), value="GY-BME280-3.3",
                ref_prefix="J",
                source=(
                    "Robu GY-BME280-3.3 module (pins VCC, GND, SCL, SDA, CSB, SDO; CSB to VCC for "
                    "I2C, SDO to GND 0x76 or VCC 0x77; supply 1.71 to 3.6 V)"
                ),
                check=(
                    "It has no regulator: 3.3 V only. For I2C tie CSB to VCC; its address is 0x76 "
                    "with SDO to GND, 0x77 with SDO to VCC. " + _CABLED_CHECK
                ),
                aliases=("BME280", "humidity sensor", "pressure sensor", "nem sensörü",
                         "basınç sensörü", "barometre")),
    # Adafruit's Bosch breakouts, read off Adafruit's own Eagle boards: the same seven pins
    # in the same order on all three, the names as the silkscreen prints them.
    CatalogPart("adafruit-bme280", "Adafruit BME280 (original)", "sensor",
                "mod-7x1-p1-r1-17.78x19.05x1.6-s8.5-o0x-6.99",
                "Temperature, humidity and pressure on I2C or SPI, 3 to 5 V",
                _legs("VIN", "3Vo", "GND", "SCK", "SDO", "SDI", "CS"),
                value="Adafruit BME280", ref_prefix="U",
                source=(
                    "Adafruit BME280 Eagle board (github adafruit/Adafruit-BME280-Breakout-PCB): "
                    "the 17.78 x 19.05 mm board, the header and the nets on it; Bosch BME280 "
                    "datasheet (0x76 or 0x77 by SDO)"
                ),
                check=(
                    "VIN takes 3 to 5 V and 3Vo gives out the board's 3.3 V. For I2C, SCK is SCL "
                    "and SDI is SDA, with CS left alone: the address is 0x77, or 0x76 with SDO to "
                    "GND. For SPI, SDO is the data out. " + _MODULE_TOP
                ),
                aliases=("BME280", "humidity sensor", "pressure sensor", "barometer", "weather", "barometre")),
    CatalogPart("adafruit-bmp280", "Adafruit BMP280 (original)", "sensor",
                "mod-7x1-p1-r1-17.78x19.05x1.6-s8.5-o0x-6.99",
                "Temperature and pressure on I2C or SPI, 3 to 5 V",
                _legs("VIN", "3Vo", "GND", "SCK", "SDO", "SDI", "CS"),
                value="Adafruit BMP280", ref_prefix="U",
                source=(
                    "Adafruit BMP280 Eagle board (github adafruit/Adafruit-BMP280-Breakout-PCB): "
                    "the same board as the BME280's, the header and the nets on it; Bosch BMP280 "
                    "datasheet (0x76 or 0x77 by SDO)"
                ),
                check=(
                    "VIN takes 3 to 5 V and 3Vo gives out the board's 3.3 V. For I2C, SCK is SCL "
                    "and SDI is SDA, with CS left alone: the address is 0x77, or 0x76 with SDO to "
                    "GND. For SPI, SDO is the data out. " + _MODULE_TOP
                ),
                aliases=("BMP280", "pressure sensor", "barometer", "barometre")),
    CatalogPart("adafruit-bmp280-stemma-qt", "Adafruit BMP280 (STEMMA QT)", "sensor",
                "mod-7x1-p1-r1-25.4x17.78x2.9-s8.5-o0x-6.35",
                "Temperature and pressure on I2C or SPI, 3 to 5 V",
                _legs("VIN", "3Vo", "GND", "SCK", "SDO", "SDI", "CS"),
                value="Adafruit BMP280 STEMMA QT", ref_prefix="U",
                source=(
                    "Adafruit BMP280 STEMMA QT Eagle board (github "
                    "adafruit/Adafruit-BMP280-Breakout-PCB): the 25.4 x 17.78 mm board, the header "
                    "and the nets on it; Bosch BMP280 datasheet"
                ),
                check=(
                    "VIN takes 3 to 5 V and 3Vo gives out the board's 3.3 V. For I2C, SCK is SCL "
                    "and SDI is SDA, with CS left alone: the address is 0x77, or 0x76 with SDO to "
                    "GND. For SPI, SDO is the data out. The two STEMMA QT sockets carry the same "
                    "I2C. " + _MODULE_TOP
                ),
                aliases=("BMP280", "pressure sensor", "barometer", "STEMMA QT", "Qwiic", "barometre")),
    # -- sound ------------------------------------------------------------------------
    CatalogPart("buzzer-active-12mm", "Active buzzer 12 mm", "sound",
                "box-2x1-p3-r1-12x12x9.5",
                "Beeps on DC, 12 mm across and 9.5 mm tall, legs 7.6 mm apart",
                _legs("+", "-"), value="Buzzer",
                source=(
                    "KiCad Buzzer_Beeper:Buzzer_12x9.5RM7.6 (pad 1 is +, as Device:Buzzer "
                    "pin 1), and drawn from its model: the 12 mm square its round body sits in"
                ),
                check=(
                    "An ACTIVE buzzer is sealed underneath; a PASSIVE one shows its board "
                    "there and needs a tone, not DC. The longer leg, under the + on top, is +."
                ),
                aliases=("zil", "bell", "beeper", "piezo", "alarm")),
    CatalogPart("buzzer-passive-12mm", "Passive buzzer 12 mm", "sound",
                "box-2x1-p3-r1-12x12x8.5",
                "Sounds only when driven with a tone, 12 mm across, legs 7.6 mm apart",
                _legs("+", "-"), value="Passive buzzer", ref_prefix="BZ",
                source=(
                    "CUI CEM-1203(42) magnetic transducer: 12 mm across and 8.5 mm tall, "
                    "externally driven at 2048 Hz from 3 to 5 V; the legs as KiCad's "
                    "Buzzer_Beeper:Buzzer_12x9.5RM7.6, and drawn as its model's can at 8.5 mm"
                ),
                check=(
                    "A PASSIVE buzzer is silent on DC: drive it with a square wave from a pin "
                    "(tone() on an Arduino). Its board shows underneath, which is how to tell "
                    "it from an active one."
                ),
                aliases=("beeper", "piezo")),
    CatalogPart("electret-mic-9mm", "Electret microphone 9.7 mm", "sound",
                "box-2x1-p1-r1-9.7x9.7x4.5-o0x-2",
                "A bare microphone capsule: it needs a resistor to the supply, and an amplifier behind it",
                _legs("+", "-"), value="Electret microphone", ref_prefix="MK",
                source=(
                    "Same Sky (CUI) CMA-4544PF-W: a can 9.7 mm across and 4.5 mm tall on two legs 2.54 mm "
                    "apart and 2 mm off its middle, 3 V as a rule and 10 V at most, 0.5 mA at most, measured with 2.2k to its supply"
                ),
                check=(
                    "The leg joined to the metal can is the - and goes to ground: look at the back, or measure it. "
                    "Give the + 2.2k to 10k to the supply and take the sound from there through a capacitor."
                ),
                aliases=("microphone", "electret", "capsule", "CMA-4544PF", "condenser microphone", "sound sensor")),
    # A bare piezo disc lives glued in a case or to a panel, never on the board: two wires.
    # Murata's number stands for the sized example; the lead colours are all the catalog says.
    CatalogPart("speaker-40mm", "Loudspeaker, 40 mm, on two wires", "sound", "wire-2",
                "A small loudspeaker off the board, for an amplifier or an MP3 player: a pin alone cannot drive it",
                _legs("A", "B"), value="Speaker 8R", ref_prefix="LS",
                source=(
                    "Adafruit product 3968, a round speaker 40 mm across; the 8 ohms of the value is "
                    "what the DFPlayer Mini's manual asks for beside 4. One speaker alone has no "
                    "polarity, so its wires are A and B"
                ),
                check=(
                    "Read the ohms and the watts on its back and write the ohms in the value. Never "
                    "wire it between a pin and ground: 8 ohms take far more than a pin gives. An "
                    "amplifier with two speaker outputs drives both, so neither wire goes to ground."
                ),
                aliases=("speaker", "loudspeaker", "hoparlör", "4 ohm speaker", "8 ohm speaker")),
    CatalogPart("piezo-disc-7bb", "Piezo disc, 7BB-27-4, on two wires", "sound", "wire-2",
                "Bare piezo diaphragm off the board on two wires: it sounds from a tone on a "
                "pin and stays silent on DC",
                _legs("Red", "Black"), value="Piezo disc", ref_prefix="BZ",
                source=(
                    "Murata Piezoelectric Sound Components catalog P37E-24, the diaphragms "
                    "table (murata.com/-/media/webrenewal/support/faqs/products/sound/sounder/"
                    "char/sc0002/p37e.ashx?la=en): the 7BB-27-4 is 27.0 mm across on a brass "
                    "plate, 0.54 mm thick, resonant at 4.6 kHz, 200 ohm at most, 20 nF; the "
                    "L0 version has AWG32 lead wires 50 mm long, red and black in its "
                    "drawing, and the catalog marks no polarity. ASSUMPTION: the 27 mm disc "
                    "is the common one in kits; discs of 20 mm (7BB-20-6) and 35 mm "
                    "(7BB-35-3) exist, and nothing here says which yours is, so only its two "
                    "wires are drawn"
                ),
                check=(
                    "The leads are red and black and Murata's catalog marks no polarity: "
                    "either goes to either. A disc has no driver in it, so give it a tone "
                    "(tone() on an Arduino), not DC: Murata says to avoid DC across it for "
                    "long periods, and to put a 1 to 2 kohm resistor in series with the "
                    "driving pin. Never press on the middle of the disc, which cracks the "
                    "ceramic, and do not pull on its wires."
                ),
                aliases=("piezo disc", "7BB", "7BB-27-4", "piezo element", "piezo diaphragm")),
    # The reed switch inside the Joy-IT KY-021 and every door sensor, as a bare part. Two
    # legs on the axial generator at eight pitches: the glass is 14 mm and the legs leave it
    # 2 mm to bend, so the span is the next whole number of pitches past 18 mm.
    CatalogPart("reed-switch-glass", "Reed switch, glass, 14 mm", "sensor", "axial-8h-14x2.2",
                "Glass capsule that closes when a magnet comes near, 14 mm long, legs 20.32 mm "
                "apart: no polarity",
                _legs("1", "2"), value="Reed switch", ref_prefix="SW",
                source=(
                    "Standex-Meder KSK-1A66 series datasheet (standexdetect.com/wp-content/"
                    "uploads/sites/2/2025/09/datasheet-reed-switch-series-ksk-1a66.pdf): glass "
                    "14.0 mm long and 2.2 mm across at most, leads 0.5 mm across at most, 44.3 "
                    "mm overall at most, one normally open contact of 10 W, 150 V and 0.5 A. "
                    "ASSUMPTION: the bare reeds sold in kits are about this size; the family "
                    "runs from 7 to 21 mm of glass (MK23, KSK-1A52), so measure yours. Its two "
                    "legs have no polarity, and the 8-pitch span is a choice: the legs are "
                    "long enough to span less or more"
                ),
                check=(
                    "Bend the leads at least 2 mm from the glass, and clamp the lead with "
                    "pliers between the glass and the bend, and again when you solder: "
                    "Standex-Meder says mechanical and heat stress on the leads must be "
                    "kept off the glass, and that bending them changes the switch's "
                    "sensitivity, so test it with the magnet after it is soldered. A drop "
                    "from more than 30 cm can change it or destroy it. The holes are 8 "
                    "pitches (20.32 mm) apart for a 14 mm capsule, which leaves 3.16 mm of "
                    "lead at each end."
                ),
                aliases=("reed", "reed switch", "magnetic switch", "door sensor",
                         "manyetik anahtar", "kapı sensörü", "reed röle", "KSK-1A66")),
    CatalogPart("ds1307-tiny-rtc", "DS1307 Tiny RTC module (on a header)", "connector",
                "hdr-1x7",
                "Real-time clock on I2C. Its cable plugs into this 7-pin header: SQ DS SCL "
                "SDA VCC GND BAT from pin 1",
                _legs("SQ", "DS", "SCL", "SDA", "VCC", "GND", "BAT"), value="Tiny RTC", ref_prefix="J",
                source=(
                    "iarduino.ru's datasheet for the module "
                    "(iarduino.ru/lib/758e34773ce55f85dcf04367a89b30d0.pdf): its photograph "
                    "of the board prints SQ, DS, SCL, SDA, VCC, GND, BAT beside the header, "
                    "and its table names them SQ the programmable square-wave output, DS "
                    "the main supply's plus through 3.3 kOhm, SCL the clock and SDA the "
                    "data line of I2C, VCC the main supply's plus, GND ground, BAT the "
                    "backup supply's plus, with the module powered at 5 V, the chip's VCC "
                    "at 4.5 to 5.5 V and its VBAT at 2.0 to 3.5 V. The datasheet draws no "
                    "header, so no body is drawn and the header is the wires you run to it"
                ),
                check=(
                    "Feed VCC 5 V: the datasheet gives the module 5 V and the chip 4.5 to "
                    "5.5 V on VCC, so this is not a 3.3 V board. BAT is the plus of the "
                    "backup cell, 2.0 to 3.5 V. The datasheet lists DS as the main supply's "
                    "plus through 3.3 kOhm, so it is not a signal: it is wired to the "
                    "supply, not to a pin. SQ is the programmable square-wave output. "
                    + _CABLED_CHECK
                ),
                aliases=(
                         "DS1307", "Tiny RTC", "real time clock", "RTC module",
                         "clock", "saat", "saat modülü", "gerçek zamanlı saat",
                         )),
    CatalogPart("tp4056-module", "TP4056 charger module with protection, on six wires", "connector",
                "wire-6",
                "Charges one lithium cell from a 5 V input and cuts the load off when the "
                "cell is flat or the load shorted: the cell on B, the load on OUT",
                _legs("IN+", "IN-", "OUT+", "OUT-", "B+", "B-"), value="TP4056", ref_prefix="U",
                source=(
                    "mischianti.org's TP4056 module page "
                    "(mischianti.org/tp4056-lipo-battery-charger-high-resolution-pinout-datasheet-and-specs/): "
                    "six pads in three pairs, IN+ and IN- for the 5 V input, B+ and B- for "
                    "the cell, OUT+ and OUT- for the load, the OUT pair switched by the "
                    "protection circuit and B- joined to the protection chip rather than "
                    "straight through to OUT-. The page does not say where the pads sit on "
                    "the board, and the module is a part off the board on wires, so only "
                    "its six wires are drawn. A plain TP4056 board without the protection "
                    "chips is not this part; that page does not describe its pads"
                ),
                check=(
                    "Put the load on OUT+ and OUT-, not on B+ and B-: the protection "
                    "switches OUT, so a load on B goes round it. OUT- is not the same wire "
                    "as B-: it is the protection's switch, and it opens on overdischarge "
                    "(2.4 V) or overcurrent (3 A); the page says a tripped module is often "
                    "reset by briefly applying the input. The input is recommended at 4.5 "
                    "to 5.5 V, 8 V at the very most."
                ),
                aliases=(
                         "TP4056", "lithium charger", "LiPo charger", "Li-ion charger",
                         "18650 charger", "battery charger module", "pil şarj modülü",
                         "lityum şarj", "şarj devresi",
                         )),
    CatalogPart("mt3608-boost", "MT3608 boost module, on four wires", "regulator",
                "wire-4",
                "Steps a voltage up: 2 to 24 V in, 5 to 28 V out, set with its trimmer",
                _legs("VIN+", "VIN-", "VOUT+", "VOUT-"), value="MT3608", ref_prefix="U",
                source=(
                    "Components101's MT3608 module page "
                    "(components101.com/modules/mt3608-2a-dc-dc-step-up-power-module), its "
                    "pin table: VIN+ the voltage input, VIN- ground, VOUT+ the voltage "
                    "output, VOUT- ground; input 2 to 24 V DC, output 5 to 28 V DC. The "
                    "page does not say where the pads sit, and the module is a part off the "
                    "board on wires, so only its four wires are drawn"
                ),
                check=(
                    "A boost converter's output must stay above its input: if turning the "
                    "trimmer changes nothing, the output equals the input, and a 12 V input "
                    "cannot give 9 V. Set the trimmer with the output unloaded and a meter "
                    "on VOUT+ and VOUT- before you connect what it feeds. Components101 "
                    "says the output must always be higher than the input, and its page "
                    "mentions no protection against a reversed input, so check VIN+ against "
                    "the supply's plus."
                ),
                aliases=(
                         "MT3608", "boost converter", "step up converter",
                         "voltage booster", "yükseltici", "gerilim yükseltici", "converter", "dönüştürücü")),
    CatalogPart("xl6009-boost", "XL6009 boost module, on four wires", "regulator",
                "wire-4",
                "Steps a voltage up, with a 4 A limit: 3 to 32 V in, 5 to 35 V out, set with "
                "its trimmer",
                _legs("IN+", "IN-", "OUT+", "OUT-"), value="XL6009", ref_prefix="U",
                source=(
                    "Components101's XL6009 module page "
                    "(components101.com/modules/xl6009-dc-dc-step-down-voltage-regulator-module), "
                    "its pin table: IN+ the positive input, IN- ground, OUT+ the regulated "
                    "positive output, OUT- ground; input 3 to 32 V, output 5 to 35 V "
                    "(adjustable), 4 A at most. The page calls the module a step-down "
                    "converter in its address and in places and a step-up one elsewhere; the "
                    "table is the same either way, and the XL6009 modules sold as adjustable "
                    "4 A converters are boost ones. It does not say where the pads sit, and "
                    "the module is a part off the board on wires, so only its four wires "
                    "are drawn"
                ),
                check=(
                    "A boost converter's output must stay above its input: if turning the "
                    "trimmer changes nothing, the output equals the input, and a 12 V input "
                    "cannot give 9 V. Set the trimmer with the output unloaded and a meter on "
                    "OUT+ and OUT- before you connect what it feeds. Components101 recommends "
                    "a heat sink above 15 W of output, and its page mentions no protection "
                    "against a reversed input, so check IN+ against the supply's plus."
                ),
                aliases=(
                         "XL6009", "XL6009 boost", "4A boost", "boost 4A", "yükseltici 4A",
                         "XL6009 yükseltici", "converter", "dönüştürücü")),
    CatalogPart("ams1117-33-module","AMS1117-3.3 regulator module, on three wires", "regulator",
                "wire-3",
                "Fixed 3.3 V linear regulator on a small board: 4.75 to 12 V in, 800 mA at "
                "most",
                _legs("VIN", "GND", "OUT"), value="AMS1117-3.3", ref_prefix="U",
                symbol="regulator",
                source=(
                    "ANMBEST's AMS1117-3.3 module manual "
                    "(manuals.plus/asin/B07CP4P5XJ.pdf): the pins VIN, GND and OUT, input "
                    "4.75 to 12 V, output 3.3 V fixed, 800 mA at most with a current limit "
                    "of 900 to 1500 mA, the board 8.6 x 12.33 mm with a row of two pins on "
                    "each side. The manual gives no pin pitch, so no body is drawn: the "
                    "three wires are the part's pads, the one GND serving input and output"
                ),
                check=(
                    "Its manual says a reversed input shorts the module: check VIN against "
                    "the supply's plus. It is a linear regulator, so what it drops from the "
                    "input is heat: 5 V in and 500 mA out is 0.85 W in the chip. Input and "
                    "output share the one GND."
                ),
                aliases=(
                         "AMS1117", "3.3V regulator", "3.3V module", "LDO module",
                         "regülatör modülü", "3.3 V regülatör",
                         )),
    CatalogPart("st7735-tft-18", "TFT 1.8 in ST7735 128x160 module (on a header)", "display",
                "hdr-1x8",
                "1.8 inch colour TFT, 128 x 160, on SPI. Its cable plugs into this 8-pin "
                "header: VCC GND CS RESET A0 SDA SCK LED from pin 1",
                _legs("VCC", "GND", "CS", "RESET", "A0", "SDA", "SCK", "LED"), value="ST7735 TFT", ref_prefix="J",
                source=(
                    "LCDWiki's page for the 1.8 inch SPI module ST7735S, SKU MSP1803 "
                    "(lcdwiki.com/1.8inch_SPI_Module_ST7735S_SKU:MSP1803), its pin table 1 "
                    "to 8: VCC, GND, CS, RESET, A0, SDA, SCK, LED, with VCC 3.3 to 5 V and "
                    "the logic IO 3.3 V (TTL). The page draws no header and does not say "
                    "the table is the order on the board, so no body is drawn and the "
                    "header is the wires you run to it"
                ),
                check=(
                    "The page gives the logic IO as 3.3 V (TTL), so a 5 V board wants level "
                    "shifting on CS, RESET, A0, SDA and SCK. CS and RESET are low-level "
                    "enable and low-level reset; A0 selects register (high) or data (low); "
                    "SDA is the SPI write-data line here, not I2C, and SCK its clock. LED "
                    "is the backlight: high lights it, and it says to tie 3.3 V to it for "
                    "always on. "
                    + _CABLED_CHECK
                ),
                aliases=(
                         "ST7735", "ST7735S", "TFT display", "1.8 TFT", "128x160 TFT",
                         "renkli ekran", "TFT ekran",
                         )),
    CatalogPart("adafruit-ili9341-tft", "Adafruit 2.8 in TFT touch breakout, ILI9341 (on a header)",
                "display", "hdr-1x20",
                "2.8 inch colour TFT, 240 x 320, with a resistive touchscreen and a microSD "
                "socket, on SPI. Its cable plugs into this 20-pin header: GND Vin 3Vo CLK MISO "
                "MOSI CS D/C RST Lite Y+ X+ Y- X- IM3 IM2 IM1 IM0 CCS CD from pin 1",
                _legs("GND", "Vin", "3Vo", "CLK", "MISO", "MOSI", "CS", "D/C", "RST", "Lite",
                      "Y+", "X+", "Y-", "X-", "IM3", "IM2", "IM1", "IM0", "CCS", "CD"),
                value="ILI9341 TFT", ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for the 2.8 inch TFT breakout "
                    "(github.com/adafruit/2.8-TFT-Breakout-PCB, 'Adafruit 2.8 TFT Breakout v2'), "
                    "the 20-pin SPI header JP2 along one short edge: pad 1 at the GND end and "
                    "every name read off that header's silkscreen, each pad's net checked "
                    "against the board's nets. The nets are named for the parallel interface, so "
                    "the pad marked CLK is on the net LCD_RS and D/C on LCD_WR: the ILI9341's "
                    "D/CX (SCL) and WRX (D/CX) pins, which change their job in SPI mode. The "
                    "board's second 20-pin header, JP1, is the 8-bit parallel one and is not "
                    "this part"
                ),
                check=(
                    "Vin takes 3 to 5 V and a 3.3 V regulator on the board makes 3Vo, which is "
                    "an output and not a second supply. CS, D/C, CLK, RST, MOSI and CCS go "
                    "through 74LVC245 level shifters on the board, so 3.3 V and 5 V logic both "
                    "do; MISO is a 3.3 V output. Lite is the base of the backlight's transistor: "
                    "high lights it, and tying it to Vin keeps it lit. X+, Y+, X- and Y- are the "
                    "resistive touchscreen's four wires, and CCS and CD the microSD socket's chip "
                    "select and card detect, which share CLK, MISO and MOSI. IM0 to IM3 are the "
                    "controller's interface-mode inputs, set by the solder jumpers beside them; "
                    "the board's silkscreen says to close IM1, IM2 and IM3 for SPI. Other "
                    "ILI9341 modules sold as 2.8 inch SPI carry a shorter header with other "
                    "names, so compare the names printed on the board with these before using "
                    "it. " + _CABLED_CHECK
                ),
                aliases=("ILI9341", "TFT touch", "TFT touchscreen", "2.8 TFT", "touchscreen",
                         "Adafruit 1770", "dokunmatik ekran", "dokunmatik TFT")),
    CatalogPart("nokia-5110","Nokia 5110 LCD module (on a header)", "display",
                "hdr-1x8",
                "84 x 48 monochrome LCD (PCD8544) on SPI. Its cable plugs into this 8-pin "
                "header: RST CE DC DIN CLK VCC LIGHT GND from pin 1",
                _legs("RST", "CE", "DC", "DIN", "CLK", "VCC", "LIGHT", "GND"), value="Nokia 5110", ref_prefix="J",
                source=(
                    "microcontrollerslab.com's Nokia 5110 pin table "
                    "(microcontrollerslab.com/nokia5110-lcd-pinout-arduino-interfacing-datasheet/), "
                    "numbered 1 to 8: RST, CE, DC, DIN, CLK, VCC, BL (backlight), GND, with "
                    "VCC 2.7 to 3.3 V; Espruino's PCD8544 page (espruino.com/PCD8544) names "
                    "the same eight pins, with LIGHT for the backlight, in the opposite "
                    "order in its wiring table. Neither draws the board, so no body is "
                    "drawn and the header is the wires you run to it"
                ),
                check=(
                    "Feed VCC 3.3 V: the first page gives 2.7 to 3.3 V, and neither page "
                    "says the signal pins tolerate 5 V, so a 5 V Arduino wants a divider or "
                    "level shifter on RST, CE, DC, DIN and CLK. The boards print the "
                    "backlight pin as LIGHT or BL, and the pages differ on it: Espruino "
                    "wires it to GND for backlight on, the other says it lights when "
                    "powered. Read your seller's note before you tie it. The second page "
                    "numbers the pins from the other end, GND first. "
                    + _CABLED_CHECK
                ),
                aliases=(
                         "Nokia 5110", "PCD8544", "Nokia LCD", "84x48 LCD", "Nokia ekran",
                         )),
    CatalogPart("ttp223-touch", "TTP223 touch module (on a header)", "sensor",
                "hdr-1x3",
                "Capacitive touch button on a 24 mm board: its output goes high while "
                "touched. Its cable plugs into this 3-pin header: GND VCC SIG from pin 1",
                _legs("GND", "VCC", "SIG"), value="TTP223", ref_prefix="J",
                source=(
                    "AZ-Delivery's TTP223B datasheet "
                    "(cdn.shopify.com/s/files/1/1509/1638/files/TTP223B_Touch_Sensor_Modul_Datenblatt_AZ-Delivery_Vertriebs_GmbH.pdf), "
                    "its pinout page printing GND, VCC, SIG down the edge of the 24 x 24 mm "
                    "board, 2.0 to 5.5 V, the output low until touched, a response of 60 ms "
                    "in fast mode and 220 ms in low power. The page draws no header, so no "
                    "body is drawn and the header is the wires you run to it"
                ),
                check=(
                    "In AZ-Delivery's datasheet the output is low until the body touches "
                    "the sensor and high while it does; with no touch for more than 12 s "
                    "the sensor falls into its low-power mode, where it answers in 220 ms "
                    "against 60 ms in fast mode. Other boards of the part may print its "
                    "three pins in another order. "
                    + _CABLED_CHECK
                ),
                aliases=(
                         "TTP223", "touch sensor", "capacitive touch", "touch button",
                         "dokunmatik sensör", "dokunmatik buton",
                         )),
    CatalogPart("esp32-devkitc", "ESP32-DevKitC V4", "module",
                "mod-2x19-p10-r1-27.94x54.3x3.5-s8.5-o0x-3",
                "ESP32-WROOM-32 dev board, 38 pins, rows 25.4 mm apart",
                _two_columns(_DEVKITC_LEFT, _DEVKITC_RIGHT), ref_prefix="U",
                source=(
                    "Espressif ESP32-DevKitC V4 user guide (J2/J3 pin tables) and "
                    "esp32_devkitc_v4_dimensions.dxf: board 27.94 x 48.26 mm, module "
                    "antenna 6.04 mm past it, pin rows 25.4 mm apart"
                ),
                check=(
                    "Clones called 'ESP32 DevKit' come with 30 or 38 pins and more than one "
                    "row spacing: count your pins and measure across the rows. "
                    + _MODULE_TOP
                ),
                aliases=("WiFi", "Bluetooth")),
    CatalogPart("esp32-devkit-v1", "ESP32 DevKit V1 (30-pin)", "module",
                "mod-2x15-p10-r1-28x51.1x3.2-s8.5-o-0.3x1.81",
                "ESP32-WROOM-32 dev board, 30 pins, rows 25.4 mm apart",
                _two_columns(_DEVKIT_V1_LEFT, _DEVKIT_V1_RIGHT), ref_prefix="U",
                value="ESP32 DevKit V1",
                source=(
                    "Four makers' KiCad footprints of it, which agree pin for pin (15 a row, the "
                    "rows 25.4 mm apart); the names as its silkscreen prints them; the 51.1 x 28.0 "
                    "mm board measured on Edwiyanto's photograph (Wikimedia Commons, CC BY-SA 4.0), "
                    "rectified on its pads"
                ),
                check=(
                    "Sold by many makers: the 30 pins and their order are fixed, the parts' places "
                    "vary from one to the next, and this drawing is one of them to about half a "
                    "millimetre. The 38-pin ESP32-DevKitC is a different board with its own entry: "
                    "count your pins. Its pins are 3.3 V; VIN takes 5 V. VP, VN, D34 and D35 are "
                    "inputs only, and nothing may hold D12 high as it starts (it sets the flash "
                    "voltage). " + _MODULE_TOP
                ),
                aliases=("ESP32 DOIT", "DOIT", "ESP-WROOM-32", "ESP32", "WiFi", "Bluetooth")),
    CatalogPart("esp32-c3-devkitm-1", "ESP32-C3-DevKitM-1", "module",
                "mod-2x15-p9-r1-25.4x44.31x3.5-s8.5-o0x-2.7",
                "ESP32-C3 dev board, 30 pins, rows 22.86 mm apart",
                _two_columns(_C3_DEVKITM_LEFT, _C3_DEVKITM_RIGHT), ref_prefix="U",
                source="KiCad RF_Module:ESP32-C3-DevKitM-1 footprint and symbol",
                check=_MODULE_TOP,
                aliases=("WiFi", "Bluetooth")),
    CatalogPart("esp32-s3-devkitc-1", "ESP32-S3-DevKitC-1", "module",
                "mod-2x22-p9-r1-25.4x69.4x3.5-s8.5-o0x0.18",
                "ESP32-S3 dev board, 44 pins, rows 22.86 mm apart",
                _two_columns(_S3_DEVKITC_LEFT, _S3_DEVKITC_RIGHT), ref_prefix="U",
                source=(
                    "Espressif ESP32-S3-DevKitC-1 user guides v1.0 and v1.1 (J1/J3 pin tables, "
                    "which agree) and the v1.1 dimensions drawing (DXF_ESP32-S3-DevKitC-1_V1.1): "
                    "board 25.4 x 62.87 mm, module antenna 6.3 mm past it, pin rows 22.86 mm apart"
                ),
                check=(
                    "The pins are the same on revision 1.0 and 1.1; the RGB LED is on IO48 on 1.0 "
                    "and IO38 on 1.1. Clones with a USB-C socket or fewer pins are other boards. "
                    + _MODULE_TOP
                ),
                aliases=("WiFi", "Bluetooth")),
    CatalogPart("esp32-cam", "ESP32-CAM (AI-Thinker)", "module",
                "mod-2x8-p9-r1-27x40.5x4.5-s8.5-o0x6.86",
                "ESP32 with a camera and a card slot, 16 pins, rows 22.86 mm apart",
                _two_columns(_ESP32_CAM_LEFT, _ESP32_CAM_RIGHT), ref_prefix="U",
                value="ESP32-CAM",
                source=(
                    "The pin names from Random Nerd Tutorials' ESP32-CAM pinout and espboards.dev's "
                    "board drawing, which agree pin for pin, read camera side up with the camera "
                    "end at the top; the board 27 x 40.5 mm from AI-Thinker's product "
                    "specification; the rows 22.86 mm (nine pitches) apart from two footprints "
                    "that were not drawn from one another, KiCad's Ai-Thinker_ESP32-CAM (merge "
                    "request !2289 in kicad-footprints) and the sstv-backpack project's "
                    "ESP32-CAM, with Electronic Cats' at 23.0 mm, and the first pin 4.5 mm from "
                    "the camera end from those and the two drawings. AI-Thinker publishes no "
                    "drawing of the headers, so the rows and the pin ends are the community's "
                    "and not the maker's"
                ),
                check=(
                    "Pin 1 is 5V, top of the left row with the camera side up and the camera end "
                    "at the top; pin 2 is 3V3, top of the right row, and the rows run down to "
                    "IO4 and GND. There is no USB socket: flash it through U0R and U0T from a "
                    "USB-serial adapter with IO0 held to GND, or put it on an ESP32-CAM-MB base. "
                    "VCC on the right row is the 3.3 V or 5 V rail the board's own jumper picks, "
                    "and 5V on the left is the 5 V input. IO4 is also the flash LED, IO16 is the PSRAM's chip select, "
                    "and the card slot on the back takes IO2, IO4, IO12, IO13, IO14 and IO15. "
                    "The SD card slot and the ESP32 module are on the back, under the board, "
                    "and are not drawn. " + _MODULE_TOP
                ),
                aliases=("camera", "OV2640", "AI-Thinker", "ESP32 CAM", "wifi camera")),
    CatalogPart("arduino-nano", "Arduino Nano", "module",
                "mod-2x15-p6-r1-17.78x45.72x4-s8.5-o0x1.27",
                "ATmega328P board, 30 pins, rows 15.24 mm apart",
                _two_columns(_NANO_LEFT, _NANO_RIGHT), ref_prefix="U",
                source="KiCad Module:Arduino_Nano footprint and MCU_Module:Arduino_Nano_v3.x",
                check="The 6-pin ICSP header, if fitted, stands taller. " + _MODULE_TOP),
    CatalogPart("sparkfun-pro-mini", "SparkFun Arduino Pro Mini 328", "module",
                "mod-2x12-p6-r1-17.78x33.02x2.5-s8.5-o0x-1.27",
                "ATmega328P board, 24 pins, rows 15.24 mm apart: 5 V at 16 MHz or 3.3 V at 8 MHz",
                _two_columns(_PRO_MINI_LEFT, _PRO_MINI_RIGHT), ref_prefix="U",
                value="Pro Mini 328",
                source=(
                    "SparkFun Arduino Pro Mini 328 Eagle board (github "
                    "sparkfun/Arduino_Pro_Mini_328, Hardware/Arduino-Pro-Mini.brd): the 0.7 x "
                    "1.3 inch board, both 12-pin rows 0.6 inch apart, the names printed beside "
                    "them and the nets they are on"
                ),
                check=(
                    "A4 and A5 (I2C) and A6 and A7 are on two pairs of pads inside the RAW "
                    "row, off the 0.1 inch grid: wire them on their own. The six pads at the "
                    "end are its FTDI programming header. RAW is the regulator's input and VCC "
                    "its output, 5 V or 3.3 V by the version. Clones share the 24 header "
                    "pins; A4–A7 and the FTDI pads may sit elsewhere, so wire those from the "
                    "board in your hand. " + _MODULE_TOP
                ),
                aliases=("Pro Mini", "Arduino Pro Mini", "DEV-11113", "DEV-11114",
                         "ATmega328P", "Arduino")),
    CatalogPart("sparkfun-pro-micro", "SparkFun Pro Micro (ATmega32U4)", "module",
                "mod-2x12-p6-r1-17.78x33.9x2.6-s8.5-o0x-1.71",
                "ATmega32U4 board with USB, 24 pins, rows 15.24 mm apart: 5 V at 16 MHz or "
                "3.3 V at 8 MHz",
                _two_columns(_PRO_MICRO_LEFT, _PRO_MICRO_RIGHT), ref_prefix="U",
                value="Pro Micro",
                source=(
                    "SparkFun Pro Micro Eagle boards (github sparkfun/Pro_Micro, "
                    "Hardware/v13 and Hardware/v20, SparkFun_Pro_Micro.brd) and its pin table "
                    "(Documentation/ProMicro.csv): the 0.7 x 1.3 inch board, both 12-pin rows "
                    "0.6 inch apart, and the net on every header pad, the same on both "
                    "revisions"
                ),
                check=(
                    "VCC is the regulator's output and RAW its input. VCC is 5 V on the 16 MHz "
                    "board and 3.3 V on the 8 MHz one, and clones print it as VCC or as 5V: "
                    "read which yours is before a 3.3 V part is wired to it. RST, between GND "
                    "and VCC on the right row, resets when tied to GND. D14, D15 and D16 are "
                    "MISO, SCK and MOSI, in that order down the right row. The USB socket "
                    "stands a little past the end of the board. Clones are sold with the same "
                    "24 header pins, but check the names printed on yours against these. "
                    + _MODULE_TOP
                ),
                aliases=("Pro Micro", "DEV-12640", "ATmega32U4", "32U4", "Arduino")),
    CatalogPart("adafruit-tca9548a", "Adafruit TCA9548A I2C multiplexer", "module",
                "mod-2x12-p6-r1-17.78x30.48x1.6-s8.5",
                "One I2C bus to eight, one at a time: 24 pins, rows 15.24 mm apart",
                _two_columns(_TCA9548A_LEFT, _TCA9548A_RIGHT), ref_prefix="U",
                value="TCA9548A",
                source=(
                    "Adafruit's own Eagle board for its TCA9548A breakout "
                    "(github.com/adafruit/Adafruit-TCA9548A-I2C-Multiplexer-PCB, 'Adafruit "
                    "TCA9548A'): its two 12-pin headers at x = 1.27 and 16.51 mm, 0.6 inch "
                    "apart, and every name read off its silkscreen, each pad's net checked "
                    "against the board's nets. The silkscreen reads VIN 1.8-5V; the tallest "
                    "thing is the header pins' tips, 1.6 mm up, over the 1.2 mm TSSOP-24"
                ),
                check=(
                    "VIN takes 1.8 to 5 V by the board's silkscreen. SDA and SCL are the "
                    "controller's side, and each has a 10k pull-up to VIN through a solder "
                    "jumper the board ships closed: cut it if another board already pulls the "
                    "bus up. None of the eight channels has a pull-up, so each bus needs its "
                    "own. A0, A1 and A2 are held low by 10k resistors, which makes the I2C "
                    "address 0x70; a solder jumper beside each ties it to VIN instead. RST is "
                    "held high by a 10k resistor: pull it low to reset the chip. Both rows "
                    "are 12-pin headers the board ships without, so the pins and the rows "
                    "are what to check against the board in your hand. " + _MODULE_TOP
                ),
                aliases=("TCA9548A", "TCA9548", "PCA9548", "I2C multiplexer", "I2C mux",
                         "I2C çoklayıcı")),
    CatalogPart("adafruit-ads1115", "Adafruit ADS1115 16-bit ADC (STEMMA QT)", "module",
                "mod-2x6-p5-r1-17.78x25.4x2.9-s8.5",
                "16-bit ADC with four inputs on I2C: 12 pins, rows 12.7 mm apart",
                _two_columns(_ADS1115_LEFT, _ADS1115_RIGHT), ref_prefix="U",
                value="Adafruit ADS1115",
                source=(
                    "Adafruit's own Eagle board for its ADS1X15 breakouts "
                    "(github.com/adafruit/ADS1X15-Breakout-Board-PCBs, 'Adafruit ADS1115 ADC "
                    "STEMMA QT'): its two 1 x 6 headers 12.7 mm apart on the 25.4 x 17.78 mm "
                    "board, every name read off its silkscreen (VIN GND SCL SDA ADDR ALRT, "
                    "A+ A3 A2 A1 A0 A-) and each pad's net checked against the board's nets. "
                    "The silkscreen reads 'Max Analog In: VIN' and 'I2C Addr 0x48'; the "
                    "tallest thing is the STEMMA QT sockets, 2.9 mm up"
                ),
                check=(
                    "The board prints VIN on pin 1, 2 to 5 V, and A+ and A- on the analog "
                    "header: those are AVDD and AGND, the chip's own supply through a ferrite "
                    "bead from VIN and GND, so they carry the same voltage and the same ground. "
                    "The four inputs read from 0 V up to VIN, no higher. The I2C address is "
                    "0x48, because the board holds ADDR low with a 10k resistor; the solder "
                    "jumper on the board ties ADDR to VIN instead, which makes it 0x49. SCL, "
                    "SDA and ALRT each have a 10k pull-up to VIN on the board, and the two "
                    "STEMMA QT sockets carry the same I2C as the header. An older revision of "
                    "this board has one 10-pin header instead of these two rows: this is the "
                    "STEMMA QT one. " + _MODULE_TOP
                ),
                aliases=("ADS1115", "ADS1015", "16 bit ADC", "ADC", "STEMMA QT", "Qwiic")),
    CatalogPart("adafruit-pcf8574-qt", "Adafruit PCF8574 GPIO Expander (STEMMA QT)", "module",
                "mod2-10x6-r5-25.4x17.78x2.9-s8.5",
                "Eight I/O pins on I2C, address 0x20 to 0x27: ten pins along one edge, six along "
                "the other",
                _legs("VIN", "P7", "P6", "P5", "P4", "P3", "P2", "P1", "P0", "GND",
                      "VIN", "GND", "SCL", "SDA", "INT", "A0"),
                ref_prefix="U", value="Adafruit PCF8574",
                source=(
                    "Adafruit's own Eagle board for its PCF8574 breakout "
                    "(github.com/adafruit/Adafruit-PCF8574-PCB, 'Adafruit PCF8574 QT'): the "
                    "25.4 x 17.78 mm board, its 1 x 10 and 1 x 6 headers 12.7 mm apart (the six "
                    "centred on the ten) and each pad's net read off the board's nets, and "
                    "Adafruit's pinouts page for it (learn.adafruit.com/adafruit-pcf8574/pinouts, "
                    "edited 2024-03-08): the I/O row is '+' P7 to P0 '-' left to right, the "
                    "other VIN GND SCL SDA INT A0; the tallest thing is the STEMMA QT sockets, "
                    "2.9 mm up as on Adafruit's ADS1115 board"
                ),
                check=(
                    "The long row is the expander's eight I/O pins, P7 first and P0 last, with the "
                    "board's supply on one end and its ground on the other: the '+' is the same "
                    "net as VIN and the '-' the same as GND, so the I/O pins can be fed from "
                    "there. VIN takes the logic level of your controller, 3 to 5 V. SCL and SDA "
                    "are level shifted, each with a 10k pull-up. INT is the IRQ output: it "
                    "alerts you when an input pin changes. The address is 0x20; A0, A1 and A2 add "
                    "1, 2 and 4, A0 as a pin that goes to VIN and the three as solder jumpers on "
                    "the back. The two STEMMA QT sockets carry the same I2C as the header. "
                    + _MODULE_TOP
                ),
                aliases=("PCF8574", "I2C GPIO expander", "GPIO expander", "I/O expander",
                         "STEMMA QT", "Qwiic")),
    CatalogPart("sparkfun-encoder-breakout", "SparkFun Rotary Encoder Breakout - Illuminated (RGB)",
                "module", "mod2-5x3-r10-15.24x27.94x25.3-s8.5",
                "Rotary encoder with a push switch and an RGB LED, on 0.1 inch pins: five along "
                "one edge, three along the other",
                _legs("RED", "GREEN", "SWITCH", "BLUE", "COMMON", "B", "C", "A"),
                ref_prefix="SW", value="SparkFun BOB-11722",
                source=(
                    "SparkFun's own Eagle board for the breakout (github.com/sparkfun/"
                    "Rotary_Encoder_Breakout-Illuminated, SparkFun_Rotary_Encoder-Illuminated.brd, "
                    "BOB-11722): the 15.24 x 27.94 mm board, its 1 x 5 and 1 x 3 headers 25.4 mm "
                    "apart (the three centred on the five), every name read off the board's nets, "
                    "RED GREEN SWITCH BLUE COMMON left to right along the five and B C A along "
                    "the three; the encoder is the Top-Up Industry EC12PLRGBSDVBF-D-25K-24-24C-8RU(R) "
                    "of SparkFun COM-15141 (drawing EC12PSD-062 rev B, 2021-05-24, hosted by "
                    "SparkFun): 25.3 mm from its frame to the tip of its shaft, the LEDs on "
                    "pins 1, 2 and 4 and the push switch on pin 3, all against the common pin 5"
                ),
                check=(
                    "A, B and C are the encoder's contacts: C is the common one, and A and B each "
                    "close to it in turn as the shaft turns, 24 pulses a turn, so give A and B "
                    "pull-ups on your controller. SWITCH closes to COMMON when the shaft is "
                    "pushed. RED, GREEN and BLUE are the three LEDs' cathodes, each against "
                    "COMMON, the common anode of COM-15141 (its drawing marks pin 5 + and the "
                    "colours' pins -), so COMMON goes to the supply: each colour needs its own "
                    "resistor and lights when its pin is pulled to ground, and SWITCH reads high "
                    "when pushed, so give it a pull-down. The encoder stands 25.3 mm above this "
                    "board; "
                    "the board is drawn on a female header 8.5 mm up, so set the seat if it is "
                    "soldered in on its own pins. The red and green encoder (COM-15140) goes on "
                    "the other side of this board, with other pins. " + _MODULE_TOP
                ),
                aliases=("rotary encoder", "illuminated encoder", "RGB encoder", "BOB-11722",
                         "COM-15141", "enkoder", "döner kodlayıcı")),
    CatalogPart("sparkfun-logic-level-converter",
                "SparkFun Logic Level Converter - Bi-Directional", "module",
                "mod-6x2-p1-r4-15.24x12.7x1.6-s8.5",
                "Four channels between two logic levels, both ways: 12 pins, rows 10.16 mm apart",
                _legs("HV1", "HV2", "HV", "GND", "HV3", "HV4",
                      "LV1", "LV2", "LV", "GND", "LV3", "LV4"),
                value="Logic Level Converter", ref_prefix="U",
                source=(
                    "SparkFun Logic Level Converter - Bi-Directional Eagle board (github "
                    "sparkfun/Logic_Level_Bidirectional, Hardware/Logic_Level_Bidirectional"
                    ".brd): the 0.6 x 0.5 inch board, both 6-pin rows 0.4 inch apart, the "
                    "names printed beside them and the nets they are on"
                ),
                check=(
                    "HV takes the higher supply and LV the lower (5 V and 3.3 V, say), with "
                    "GND; then HV1 is LV1 at the other level, and so on for all four. Each "
                    "channel is a BSS138 with a 10k pull-up to each side, so a rising edge is "
                    "only as quick as that 10k makes it. " + _MODULE_TOP
                ),
                aliases=("level shifter", "level converter", "BOB-12009", "BSS138",
                         "3.3 V to 5 V", "I2C",
                         "seviye çevirici", "seviye dönüştürücü", "lojik seviye")),
    CatalogPart("raspberry-pi-pico", "Raspberry Pi Pico", "module",
                "mod-2x20-p7-r1-21x52.3x3.5-s8.5-o0x-0.65",
                "RP2040 board, 40 pins, rows 17.78 mm apart",
                _two_columns(_PICO_LEFT, _PICO_RIGHT), ref_prefix="U",
                source=(
                    "KiCad Module:RaspberryPi_Pico_Common_THT footprint; pin names from the "
                    "Raspberry Pi Pico datasheet pinout"
                ),
                check=_MODULE_TOP),
    CatalogPart("blue-pill", "Blue Pill (STM32F103C8T6)", "module",
                "mod-2x20-p6-r1-23x53x10-s8.5",
                "STM32 board, 40 pins, rows 15.24 mm apart",
                _two_columns(_BLUE_PILL_LEFT, _BLUE_PILL_RIGHT), ref_prefix="U", value="Blue Pill",
                source=(
                    "STM32-base's page of the board (stm32-base.org/boards/STM32F103C8T6-Blue-Pill): both "
                    "header tables, the 23 x 53 mm size, the regulator and the photograph the parts were "
                    "measured on; the variant of ST's Arduino core for its I2C and SPI pins"
                ),
                check=(
                    "The board prints A0 for PA0, B12 for PB12 and C13 for PC13, and G, 3.3, R and VB for "
                    "GND, 3V3, RST and the clock's battery. Its pins give 3.3 V. PA0 to PA7, PB0, PB1, PB5 "
                    "and PC13 to PC15 take no more than that; the others take 5 V as inputs. PC13 is the "
                    "board's own LED, lit while the pin is low. The 5V pin is wired straight to the USB: "
                    "never feed both. A new one takes its program from an ST-Link on its four end pins. "
                    + _MODULE_TOP
                ),
                aliases=("STM32", "STM32F103C8T6", "STM32F103", "BluePill", "ARM", "Cortex-M3")),
    CatalogPart("sparkfun-hx711", "SparkFun HX711 load cell amplifier", "module",
                "mod-2x5-p11-r1-30.48x22.86x2-s8.5",
                "24-bit ADC for a load cell, two 1 x 5 headers 27.94 mm apart",
                _two_columns(("AVDD", "GND", "A-", "A+", "GND"), ("VDD", "VCC", "DAT", "SCK", "GND")),
                ref_prefix="U", value="HX711",
                source=(
                    "SparkFun HX711 Load Cell Amplifier breakout, its Eagle board: 30.48 x 22.86 mm, "
                    "a 1 x 5 header down each side (left AVDD, GND, A-, A+, GND; right VDD, VCC, "
                    "DAT, SCK, GND) and a separate 2-pin B+ and B- header on the board's middle"
                ),
                check=(
                    "The load cell goes to A+ and A-, a second one to the 2-pin B+ and B- header, "
                    "which is off the pin grid. AVDD is made on the board from VCC and brought out "
                    "for the bridge; VCC and VDD are both inputs, so feed them from one supply. "
                    "The green HX711 boards sold under the same name carry a different header, so "
                    "compare the names printed on the board with these before using it. "
                    + _MODULE_TOP
                ),
                aliases=("HX711", "load cell", "loadcell", "scale", "weight", "ağırlık", "tartı", "yük hücresi",
                         "ağırlık sensörü", "terazi")),
    CatalogPart("adafruit-rfm9x-lora", "Adafruit RFM9x LoRa radio breakout (on a header)",
                "connector", "hdr-1x9",
                "LoRa packet radio (RFM95W, 868 or 915 MHz) on SPI. Its cable plugs into this "
                "9-pin header: VIN GND EN G0 SCK MISO MOSI CS RST from pin 1",
                _legs("VIN", "GND", "EN", "G0", "SCK", "MISO", "MOSI", "CS", "RST"),
                value="RFM9x", ref_prefix="J",
                source=(
                    "Adafruit's own Eagle board for its RFM69 and LoRa radio breakouts "
                    "(github.com/adafruit/Adafruit-RFM-LoRa-Radio-Breakout-PCB, products "
                    "3070 to 3073, one board for the RFM69HCW and RFM95W radios), the 9-pin "
                    "header JP3 along the long edge: pad 1 at VIN and every name read off "
                    "the silkscreen, each pad's net checked against the board's nets. The "
                    "board's second header, a 5-pin one for the radio's G1 to G5, is not "
                    "this part, and neither is the antenna's u.FL or SMA pad"
                ),
                check=(
                    "VIN takes 3.3 to 5.5 V by the board's silkscreen: a 3.3 V regulator "
                    "makes the radio's supply, and EN is its enable, pulled up to VIN by a "
                    "resistor on the board, so leave it unwired to keep the radio on. SCK, "
                    "MOSI, CS and RST go through a level shifter on the board, so the "
                    "silkscreen calls the SPI logic 3 to 5 V safe, and CS and RST are held "
                    "high by resistors to VIN. MISO and G0 come straight from the radio at 3 V; "
                    "G0 is its DIO0 line. The radio needs an antenna for its band: at "
                    "868 or 915 MHz a quarter-wave wire is about 8 cm. The same board is "
                    "sold with an RFM69HCW radio, with this header, so check what is "
                    "printed on yours. " + _CABLED_CHECK
                ),
                aliases=("RFM95", "RFM9x", "RFM95W", "LoRa", "LoRa radio", "packet radio",
                         "uzun menzilli radyo")),
    CatalogPart("pololu-a4988", "Pololu A4988 carrier", "module",
                "mod-2x8-p5-r1-15.24x20.32x2-s8.5",
                "Stepper motor driver, 8-35 V, 1 A per coil (2 A with cooling), rows 12.7 mm apart",
                _two_columns(_POLOLU_A4988_LEFT, _POLOLU_A4988_RIGHT), ref_prefix="U",
                value="Pololu A4988",
                source=(
                    "Pololu item 1182: 0.6 x 0.8 inch board and its pinout from the dimension "
                    "diagram, voltages and currents from its specifications; pin positions "
                    "KiCad Module:Pololu_Breakout-16_15.2x20.3mm"
                ),
                check=(
                    "Set the current limit with the trimmer before a motor is connected. The "
                    "red and green StepStick boards sold as A4988 have these pins and not "
                    "this layout. " + _MODULE_TOP
                ),
                aliases=("stepper driver", "stepper motor driver", "step motor sürücüsü",
                         "adım motoru", "adım motoru sürücüsü")),
    CatalogPart("pololu-drv8825", "Pololu DRV8825 carrier", "module",
                "mod-2x8-p5-r1-15.24x20.32x2-s8.5",
                "Stepper motor driver, 8.2-45 V, 1.5 A per coil (2.2 A with cooling), rows "
                "12.7 mm apart",
                _two_columns(_POLOLU_DRV8825_LEFT, _POLOLU_DRV8825_RIGHT), ref_prefix="U",
                value="Pololu DRV8825",
                source=(
                    "Pololu item 2133: 0.6 x 0.8 inch board and its pinout from the dimension "
                    "diagram, voltages and currents from its specifications; pin positions "
                    "KiCad Module:Pololu_Breakout-16_15.2x20.3mm"
                ),
                check="Set the current limit with the trimmer before a motor is connected. "
                + _MODULE_TOP,
                aliases=("stepper driver", "stepper motor driver", "step motor sürücüsü",
                         "adım motoru", "adım motoru sürücüsü")),
    CatalogPart("dfplayer-mini", "DFPlayer Mini MP3 player", "module",
                "mod-2x8-p7-r1-20.32x20.32x2-s8.5",
                "MP3 and WAV player from a micro SD card, 16 pins, rows 17.78 mm apart: serial "
                "control, a 3 W speaker output and a line output",
                _two_columns(_DFPLAYER_LEFT, _DFPLAYER_RIGHT), ref_prefix="U",
                value="DFPlayer Mini",
                source=(
                    "FN-M16P datasheet (Flyron; DFRobot ships it as the DFPlayer Mini manual), "
                    "section 2: the 16 pins, 1 to 8 down one side and 9 to 16 up the other, "
                    "from its table; pin positions and the 20.32 mm square board from DFRobot's "
                    "dimension drawing for the DFR0299 (wiki.dfrobot.com/DFR0299), whose rows are "
                    "drawn 18.03 mm apart and are seated here on the 17.78 mm grid"
                ),
                check=(
                    "VCC takes 3.2 to 5 V. RX and TX are 3.3 V logic at 9600 baud: from a 5 V "
                    "board's TX, put a 1k resistor in series with RX. SPK1 and SPK2 are the two "
                    "ends of a bridge-tied amplifier for a 4 or 8 ohm speaker under 3 W: join "
                    "neither to ground, and the speaker has no polarity. DAC_R and DAC_L are the "
                    "line output for an external amplifier or headphones, not for a speaker. BUSY "
                    "is low while a track plays and high when idle. IO1 and IO2 play the previous "
                    "and next track when pulled to ground through a button, and ADKEY1 and ADKEY2 "
                    "do the same through a resistor ladder; the module has two GND pins and uses "
                    "either. DFRobot's board drawing v1.1 prints pin 12 as IO3 and pin 16 as GPIOA1 "
                    "where the datasheet has ADKEY1 and BUSY, and the datasheet's own picture "
                    "swaps SPK1 with SPK2 and the ADKEYs and the USB pair against its table: the "
                    "names here follow the table. A serial player needs only VCC, GND, RX, TX and "
                    "the speaker. The micro SD socket is the tallest part and the maker gives no "
                    "height: it is taken as 2 mm. " + _MODULE_TOP
                ),
                aliases=("DFPlayer", "DF Player", "MP3 player", "MP3 module", "YX5200", "DFR0299",
                         "MP3 çalar", "ses çalar", "mp3 modülü")),
    CatalogPart("seeed-xiao-esp32c3", "Seeed XIAO ESP32C3", "module",
                "mod-2x7-p6-r1-17.78x21x3.2-s8.5",
                "ESP32-C3 board, 14 pins, rows 15.24 mm apart",
                _two_columns(_XIAO_LEFT, _XIAO_RIGHT), ref_prefix="U", value="XIAO ESP32C3",
                source=(
                    "Seeed XIAO ESP32C3 v1.3 KiCad board: the 21 x 17.78 mm outline, the "
                    "header rows and their nets; pin functions from Seeed's pin map"
                ),
                check="The USB-C socket stands about 1.8 mm past the end of the board. "
                + _MODULE_TOP,
                aliases=("WiFi", "Bluetooth")),
    CatalogPart("seeed-xiao-rp2040", "Seeed XIAO RP2040", "module",
                "mod-2x7-p6-r1-17.78x21x3.2-s8.5",
                "RP2040 board, 14 pins, rows 15.24 mm apart",
                _two_columns(_XIAO_LEFT, _XIAO_RIGHT), ref_prefix="U", value="XIAO RP2040",
                source=(
                    "Seeed XIAO RP2040 v1.3 KiCad board: the 21.1 x 17.78 mm outline, the "
                    "header rows and their nets; pin functions from Seeed's pin map"
                ),
                check="The USB-C socket stands about 1.4 mm past the end of the board. "
                + _MODULE_TOP),
    CatalogPart("nodemcu-devkit-1.0", "NodeMCU DevKit 1.0 (ESP-12E)", "module",
                "mod-2x15-p9-r1-25.4x48.26x3.2-s8.5",
                "ESP8266 board, 30 pins, rows 22.86 mm apart",
                _two_columns(_NODEMCU_LEFT, _NODEMCU_RIGHT), ref_prefix="U",
                value="NodeMCU",
                source=(
                    "NodeMCU DevKit 1.0 Gerbers, PCB print and schematic (github "
                    "nodemcu/nodemcu-devkit-v1.0): the 25.4 x 48.26 mm board, both 15-pin rows 0.9 "
                    "inch apart, the names printed beside them and the schematic IO CONN sheet "
                    "behind them"
                ),
                check=(
                    "Its pins are 3.3 V logic. VIN is the 5 V rail: USB feeds it through a Schottky "
                    "diode, or feed it yourself. D3, D4 and D8 are GPIO0, GPIO2 and GPIO15, which "
                    "choose how it boots: nothing may hold D3 or D4 low, or D8 high, as it starts. "
                    "SD0 to SD3, CMD and CLK are the module's flash: leave them free. LoLin's wider "
                    "\"V3\", rows 27.94 mm apart, is another board. " + _MODULE_TOP
                ),
                aliases=("NodeMCU", "ESP8266", "ESP-12E", "Amica", "CP2102", "WiFi")),
    CatalogPart("wemos-d1-mini", "WEMOS D1 mini", "module",
                "mod-2x8-p9-r1-25.6x34.2x3.5-s8.5",
                "ESP8266 board, 16 pins, rows 22.86 mm apart",
                _two_columns(_D1_MINI_LEFT, _D1_MINI_RIGHT), ref_prefix="U",
                source="KiCad RF_Module:WEMOS_D1_mini_light footprint and WEMOS_D1_mini symbol",
                check=_MODULE_TOP,
                aliases=("WiFi", "ESP8266")),
    # Two radios nobody publishes a drawing of the parts on, so they are drawn as the plain
    # block (tests/test_module_art.py names them): the pins and the board are measured, what
    # stands on the board is not claimed.
    CatalogPart("nrf24l01", "nRF24L01+ module", "module",
                "mod-2x4-p1-r1-29x15.25x3.8-s8.5-o11.73x1.82",
                "2.4 GHz radio on SPI, 1.9 to 3.6 V, the board with its antenna printed on it",
                _two_columns(("GND", "CE", "SCK", "MISO"), ("VCC", "CSN", "MOSI", "IRQ")),
                value="nRF24L01+", ref_prefix="U",
                source=(
                    "KiCad RF_Module:nRF24L01_Breakout footprint (the 2 x 4 header and the 29 x "
                    "15.25 mm board) and RF:NRF24L01_Breakout symbol (the names)"
                ),
                check=(
                    "VCC is 3.3 V at most -- 5 V kills it -- though its inputs take 5 V logic. The "
                    "version with an amplifier and an antenna socket has these pins on a longer "
                    "board. Its crystal stands 3.6 mm, the tallest thing on it."
                ),
                aliases=("radio", "wireless", "2.4 GHz")),
    CatalogPart("esp-01", "ESP-01 (ESP8266 module)", "module",
                "mod-4x2-p1-r1-14.4x24.7x2-s8.5-o-0.11x-9.58",
                "Wi-Fi on an ESP8266, 3.3 V: serial, two GPIOs, enable and reset on 8 pins",
                _legs("GND", "IO2", "IO0", "RXD", "TXD", "EN", "RST", "VCC"),
                value="ESP-01", ref_prefix="U",
                source=(
                    "Ai-Thinker ESP-01/07/12 Series Modules User's Manual V1.3: figure 2.1 (the "
                    "pins and the 14.4 x 24.7 mm board) and table 2.2 (the names), which agree "
                    "pin for pin, as does the numbering of KiCad RF_Module:ESP-01"
                ),
                check=(
                    "3.3 V only. EN (CH_PD) must be high for it to run, and IO0 low as it starts "
                    "puts it in download mode (Ai-Thinker's table 2.3). The ESP-01S is pinned "
                    "the same, on another board: it is drawn as the block."
                ),
                aliases=("ESP-01S", "ESP8266", "wifi")),
    # Pads, not header pins, at the four corners: IN on one end and OUT on the other, + on
    # the trimmer's side. Its layout in ``ui/moduleart.py`` is Handsontec's drawing.
    CatalogPart("lm2596-module", "LM2596 buck module", "module",
                "mod-2x2-p16-r7-43.18x21.08x12-s5",
                "Step-down converter on the LM2596: up to 40 V in, from 1.25 V out, set by "
                "its trimmer",
                (("1", "IN+"), ("2", "OUT+"), ("3", "IN-"), ("4", "OUT-")),
                value="LM2596 module", ref_prefix="U",
                source=(
                    "Handsontec LM2596S module drawing: board 43.18 x 21.08 mm, pads 39.50 x "
                    "17.15 mm apart; TI LM2596 datasheet: 40 V in, 1.23 to 37 V out, 3 A"
                ),
                check=(
                    "Its pads are 39.5 x 17.15 mm apart, not on the 2.54 mm grid: stand it on "
                    "pins bent about 0.6 mm to the holes drawn, or wire it. Set the output "
                    "with the trimmer before anything is connected to it; its input "
                    "capacitor's rating, often 35 V, is its real limit."
                ),
                aliases=("buck", "step-down", "DC-DC", "voltage regulator", "converter", "dönüştürücü",
                         "gerilim düşürücü")),
    CatalogPart("sparkfun-tb6612fng", "SparkFun TB6612FNG motor driver", "module",
                "mod-2x8-p6-r1-20.32x20.32x2-s8.5",
                "Two DC motors, 2.5 to 13.5 V, 1 A each (3.2 A peak), rows 15.24 mm apart",
                _two_columns(_TB6612_LEFT, _TB6612_RIGHT), ref_prefix="U",
                value="SparkFun TB6612FNG",
                source=(
                    "SparkFun Motor Driver - Dual TB6612FNG v1.1c Eagle board: the 0.8 x 0.8 "
                    "inch board, the header rows and their nets; Toshiba TB6612FNG datasheet: "
                    "VM 2.5 to 13.5 V, VCC 2.7 to 5.5 V, 1 A per channel, 3.2 A peak"
                ),
                check=(
                    "STBY is pulled low inside the chip: drive it high or neither motor turns. "
                    "VCC is the logic's supply, 2.7 to 5.5 V; VM is the motors'. " + _MODULE_TOP
                ),
                aliases=("motor driver", "H-bridge", "DC motor", "robot")),
    CatalogPart("pololu-drv8833", "Pololu DRV8833 carrier", "module",
                "mod-2x8-p4-r1-12.7x20.32x2-s8.5",
                "Two DC motors or one stepper, 2.7 to 10.8 V, 1.2 A per channel (2 A peak), "
                "rows 10.16 mm apart",
                _two_columns(_DRV8833_LEFT, _DRV8833_RIGHT), ref_prefix="U",
                value="Pololu DRV8833",
                source=(
                    "Pololu item 2130: the 0.5 x 0.8 inch board from the dimension diagram, "
                    "the pins from the pinout picture, voltages and currents from its "
                    "specifications"
                ),
                check=(
                    "VMM is the motor supply after the board's reverse-protection MOSFET: an "
                    "output, not a second input. AISEN and BISEN are joined to GND on the board "
                    "until the traces are cut for sense resistors. " + _MODULE_TOP
                ),
                aliases=("motor driver", "H-bridge", "DC motor", "stepper", "robot")),
    CatalogPart("adafruit-drv8871", "Adafruit DRV8871 DC motor driver", "connector",
                "mod-4x1-p1-r1-20.32x24.13x8.5-s8.5-o0x-9.53",
                "One brushed DC motor, 6.5 to 45 V, 3.6 A peak: four header pins",
                _legs("IN2", "IN1", "VM", "GND"), ref_prefix="U",
                value="Adafruit DRV8871",
                source=(
                    "Adafruit's own Eagle board (github.com/adafruit/Adafruit-DRV8871-Breakout-"
                    "PCB, 'Adafruit DRV8871'): its 1 x 4 header read left to right as the "
                    "silkscreen prints it with the header at the bottom (IN2 IN1 VM GND), each "
                    "pad's net checked against the board's nets and Adafruit's product "
                    "photograph; the specifications from Adafruit's page and TI's DRV8871"
                ),
                check=(
                    "Pin 1 is IN2, the way the silkscreen reads with the header at the bottom; "
                    "the board's own pad numbering runs the other way, from GND. The motor "
                    "goes on the MOTOR terminal block, not on the header: OUT1 and OUT2 are "
                    "not brought to it. VM and GND on the header are the same nets as the "
                    "POWER terminal block, 6.5 to 45 V, so power the board from either, and "
                    "do not join VM to a controller's supply pin while an external supply is "
                    "connected. IN1 drives OUT1 and IN2 drives OUT2, logic up to 5.5 V. The "
                    "current limit is set by the Rlim resistor, 30k as shipped, about 2 A: "
                    "the silkscreen gives 64k divided by the limit in amps. "
                    + _MODULE_TOP
                ),
                aliases=("DRV8871", "motor driver", "H-bridge", "DC motor", "3.6A", "robot")),
    CatalogPart("adafruit-max4466", "Adafruit MAX4466 microphone amplifier", "sensor",
                "mod-3x1-p1-r1-13.97x21.59x4.5-s8.5-o0.13x-9.27",
                "An electret microphone with an adjustable-gain amplifier, 25x to 125x, "
                "analog out: three header pins",
                _legs("OUT", "GND", "VCC"), ref_prefix="U",
                value="Adafruit MAX4466",
                source=(
                    "Adafruit's own Eagle board (github.com/adafruit/Adafruit-MAX4466-Electret-"
                    "Mic-Amplifier-PCBs, 'Adafruit MAX4466 Mic Amp'): its 1 x 3 header, each "
                    "pad's net checked against the board's nets, and Adafruit's product "
                    "photograph of the front (1063-07); the specifications from Adafruit's page"
                ),
                check=(
                    "Pin 1 is OUT, the way the front's silkscreen reads with the header at the "
                    "bottom, microphone side up; the back prints the same three names the other "
                    "way round, VCC first. VCC takes 2.4 to 5.5 V, and the quietest supply the "
                    "project has gives the best sound. The output sits at half of VCC when it "
                    "is quiet and is not AC coupled: put 100 uF between OUT and an input that "
                    "wants line level, or wire OUT straight to a controller's ADC pin. The gain "
                    "is the trimmer on the back, 25x to 125x. The amplifier and its "
                    "passives are on the back and are not drawn. " + _MODULE_TOP
                ),
                aliases=("microphone", "mic", "electret", "audio", "MAX4466")),
    CatalogPart("adafruit-max9814", "Adafruit MAX9814 microphone amplifier", "sensor",
                "mod-5x1-p1-r1-14.1x25.4x4.5-s8.5-o0.19x-11.3",
                "An electret microphone with an automatic-gain amplifier, 40, 50 or 60 dB: "
                "five header pins",
                _legs("AR", "OUT", "GAIN", "VDD", "GND"), ref_prefix="U",
                value="Adafruit MAX9814",
                source=(
                    "Adafruit's own Eagle board (github.com/adafruit/Adafruit-MAX9814-AGC-"
                    "Microphone-PCB): its 1 x 5 header, each pad's net checked against the "
                    "board's nets, and Adafruit's product photographs of the front and the "
                    "back (1713-04, 1713-05); the specifications from Adafruit's page and "
                    "Analog Devices' MAX9814 datasheet"
                ),
                check=(
                    "Pin 1 is AR, the way the front's silkscreen reads with the header at the "
                    "bottom, microphone side up; the back prints the same five names from GND. "
                    "VDD takes 2.7 to 5.5 V. GAIN left floating is 60 dB, tied to GND 50 dB, "
                    "tied to VDD 40 dB. AR sets the attack to release ratio of the "
                    "automatic gain: left floating it is 1:4000, to VDD 1:2000, to GND 1:500. The output is up to 2 V "
                    "peak to peak on a 1.25 V DC offset, so an audio input that is AC coupled "
                    "needs a capacitor in series. "
                    "The amplifier and its passives are on the back and are not drawn. "
                    + _MODULE_TOP
                ),
                aliases=("microphone", "mic", "electret", "audio", "AGC", "MAX9814")),
    CatalogPart("sparkfun-acs712", "SparkFun Hall-effect current sensor breakout (ACS712)", "sensor",
                "mod-4x1-p1-r1-15.24x21.59x1.75-s8.5-o0x-9.53",
                "A Hall-effect current sensor for AC and DC, four header pins: the load goes "
                "through two holes by the chip, not through the header",
                _legs("GND", "FILT", "VOUT", "VCC"), ref_prefix="U",
                value="SparkFun ACS712",
                source=(
                    "SparkFun's own Eagle board for BOB-08882 (github.com/sparkfun/Hall-Effect_"
                    "Current_Sensor_Breakout-ACS712, v1.1): its 1 x 4 header JP3 along the "
                    "right edge, each pad's net and the silkscreen beside it read off the "
                    "board, and the board's 21.59 x 15.24 mm outline; the sensor's "
                    "sensitivities from Allegro's ACS712 datasheet"
                ),
                check=(
                    "SparkFun's board is printed VCC, Vout, FILT, GND down its edge; pin 1 is "
                    "GND, the end of that list that is on the left once the board is turned "
                    "with its header at the bottom and its text upright. VCC is 5 V. At no "
                    "current the output rests at half of VCC and moves by 185 mV per ampere on "
                    "the 5 A part (100 mV per ampere on the 20 A, 66 mV on the 30 A): the range "
                    "is the suffix on the chip, SparkFun's drawing names none. The load goes "
                    "through the two large holes beside the chip, which are not on the pin grid, "
                    "so no wire of the load ever touches the header. FILT is the chip's "
                    "filter pin: a capacitor from it to GND lowers the bandwidth, and the board "
                    "fits none. SparkFun has retired this board; the ACS712 boards sold today "
                    "are other makers' clones, whose header, supply and load terminals are laid "
                    "out differently and are not this part. "
                    + _MODULE_TOP
                ),
                aliases=("ACS712", "current sensor", "hall effect", "akım sensörü", "amper")),
    CatalogPart("sparkfun-soil-moisture-cable", "SparkFun soil moisture sensor (on a header)",
                "sensor", "hdr-1x3",
                "A soil moisture probe with an analog output, whose gold fingers go in the soil. "
                "Its cable plugs into this 3-pin header: SIG GND VCC from pin 1",
                _legs("SIG", "GND", "VCC"), value="SparkFun Soil Moisture", ref_prefix="J",
                source=(
                    "SparkFun's own Eagle board (github.com/sparkfun/Soil_Moisture_Sensor): its "
                    "1 x 3 header footprint JP1 and its net names; SparkFun's hookup guide for "
                    "powering it only while it is read"
                ),
                check=(
                    "The two gold fingers are a variable resistor: the wetter the soil, the lower "
                    "its resistance and the higher the analog level on SIG. Keep its pads and its "
                    "electronics out of the soil, and power it only while you read it, or its "
                    "fingers corrode. " + _CABLED_CHECK
                ),
                aliases=("soil", "moisture", "SEN-13637", "SEN-13322", "toprak", "nem", "yağmur")),
    CatalogPart("sparkfun-soil-moisture", "SparkFun soil moisture sensor (SEN-13322)", "sensor",
                "mod-3x1-p1-r1-22.86x60.96x1.5-s8.5-o-2.54x-24.13",
                "A soil moisture probe with an analog output: three header pads at the top "
                "of a 61 mm board whose gold fingers go in the soil",
                _legs("SIG", "GND", "VCC"), ref_prefix="U",
                value="SparkFun Soil Moisture",
                source=(
                    "SparkFun's own Eagle board (github.com/sparkfun/Soil_Moisture_Sensor): "
                    "its 1 x 3 header footprint JP1 and its net names, the screw terminal "
                    "JP2's silkscreen and nets as a second reading of the same order, the "
                    "22.86 x 60.96 mm outline and the probe's mask openings; SparkFun's "
                    "product page for the SEN-13637 version with the terminal fitted"
                ),
                check=(
                    "Pin 1 is SIG. The board's silkscreen reads VCC, GND, SIG from the left "
                    "with the probe pointing down; turned the other way up, with the header "
                    "pads at the bottom, that puts SIG on the left. SEN-13322 is the board "
                    "with these three pads left for a header of your own; the 3.5 mm screw "
                    "terminal beside them (SEN-13637 has one fitted) carries the same three "
                    "signals but is not on the 2.54 mm grid, so it is not a pin. The two gold "
                    "fingers are a variable resistor: the wetter the soil, the lower its "
                    "resistance and the higher the analog level on SIG. Keep the pads and the "
                    "electronics out of the soil. The two stand-off holes take a #4 screw. "
                    "The board names no supply range, so use the supply the maker's guide "
                    "gives. "
                    + _MODULE_TOP
                ),
                aliases=("soil", "moisture", "SEN-13322", "toprak", "nem", "yağmur")),
    CatalogPart("adafruit-tft-1-14", "Adafruit 1.14\" 240x135 color TFT (ST7789)", "display",
                "mod-11x1-p1-r1-31.75x27.81x1.5-s8.5-o0x-11.49",
                "A 1.14 inch 240 x 135 IPS color display on SPI with a microSD socket and a "
                "3.3 V regulator and level shifter, eleven header pins",
                _legs("VIN", "3V", "GND", "SCK", "MISO", "MOSI", "TFTCS", "RST", "DC", "SDCS",
                      "LIT"),
                ref_prefix="U", value="Adafruit 1.14 TFT",
                source=(
                    "Adafruit's own Eagle board (github.com/adafruit/Adafruit-1.14-inch-"
                    "240x135-TFT-PCB, product 4383): its 1 x 11 header, each pad's net checked "
                    "against the board's nets and the silkscreen beside it, the 31.75 x 27.81 "
                    "mm outline and the display's outline; Adafruit's product photograph of "
                    "the front, which prints the same eleven names in the same order"
                ),
                check=(
                    "Pin 1 is VIN, the way the front's silkscreen reads with the display up "
                    "and the header at the bottom; the back prints the same names from LIT. "
                    "VIN takes 3 to 5 V, and the logic pins take 3 to 5 V too, through the "
                    "board's level shifter. 3V is the output of its 3.3 V regulator, not an "
                    "input. MISO is a 3.3 V output. DC is the display's data or command "
                    "line, TFTCS its chip select, RST its reset (active low) and SDCS the "
                    "microSD socket's chip select; both share SCK, MOSI and MISO. LIT is the "
                    "backlight control. The microSD socket, the regulator, the level shifter "
                    "and the passives are on the back and are not drawn; the board is drawn "
                    "as its bounding rectangle, without the notch between its two mounting "
                    "ears, and the screen as a plain dark glass. "
                    + _MODULE_TOP
                ),
                aliases=("TFT", "ST7789", "240x135", "1.14", "display", "ekran", "LCD",
                         "microSD")),
    CatalogPart("sparkfun-thumb-joystick", "SparkFun thumb joystick breakout (BOB-09110)", "sensor",
                "mod-5x1-p1-r1-25.4x31.75x15-s8.5-o0x-14.61",
                "An analog thumb joystick with a press-down select switch on a 1 inch by 1.25 inch board: "
                "five header pins, two analog axes and a select line",
                _legs("VCC", "VERT", "HORZ", "SEL", "GND"), ref_prefix="U",
                value="SparkFun Thumb Joystick",
                source=(
                    "SparkFun's own Eagle board (github.com/sparkfun/Thumb_Joystick_Breakout, "
                    "Joystick-Breakout-v12.brd, a binary file read by hand): the nets of its "
                    "1 x 5 header JP1 and the way the joystick's two potentiometers are wired "
                    "(each wiper, the middle pad, on VERT or HORZ, the ends on VCC and GND) "
                    "as a cross-check of the pads' numbers, the header's turn from where "
                    "it sits in the 25.4 x 31.75 mm outline, and the joystick's silkscreen outline; "
                    "SparkFun's product photographs of the bare board and of the joystick "
                    "fitted, whose silkscreen prints VCC, VERT, HORZ, SEL, GND along the header"
                ),
                check=(
                    "Pin 1 is VCC, the left end of the header with the joystick up and the "
                    "header at the bottom, which is pad 5 of SparkFun's header: pad 1 is GND, "
                    "then SEL, HORZ, VERT, VCC; SparkFun's photographs of the front print "
                    "the names in the order given here. HORZ and "
                    "VERT are the two potentiometers' wipers, read with an analog input "
                    "and resting near half of VCC; SEL is the push button, pulled to GND "
                    "when the stick is pressed and open otherwise, so it needs a pull-up. "
                    "Other boards sold as thumb joysticks, the KY-023 among them, order "
                    "their pins differently and are not this part: compare the names printed "
                    "on yours with these. The joystick's height and the stick's size are "
                    "estimates, and the two mounting holes under the joystick are not drawn. "
                    + _MODULE_TOP
                ),
                aliases=("joystick", "thumb", "analog stick", "kumanda")),
)

#: What each lead of a part DOES, one string per part, one word per pin in pin order. Read
#: from the maker's pin-function table and cross-checked against KiCad 10's symbol of the
#: same part; a part whose roles are not verified is simply absent, and keeps its numbered
#: box on the sheet. ``pwr`` is a supply the part takes, ``neg`` a negative one of a split
#: supply, ``pwr-out`` one it gives, ``pas``
#: a lead that is analogue, a reference or a divider tap rather than a signal in or out.
#: Where this table and KiCad differ, the maker's datasheet is followed and the difference
#: is said in the part's own ``source``.
_ROLE_WORDS: dict[str, PinRole] = {
    "pwr": "power", "neg": "power-neg", "pwr-out": "power-out", "gnd": "ground", "in": "in", "out": "out",
    "io": "io", "pas": "passive", "nc": "nc",
}
PIN_ROLES: dict[str, str] = {
    # TI NE555 pin functions. KiCad 10 Timer:NE555D agrees on every pin but one: CONT is
    # passive there too (a bypass capacitor sits on it, and it is no signal input). DISCH
    # differs ON PURPOSE: KiCad types it "input", TI's table says O -- it is an open
    # collector that pulls the timing node low, and the sheet should draw it with the outputs.
    "ne555": "gnd in out in pas in out pwr",
    # A bridge of diodes: what goes in on the left of the sheet and what comes out on the right.
    "db107": "pwr-out gnd in in",
    "2w10": "pwr-out in gnd in",
    # Microchip ATmega328P. KiCad 10 (ATmega48PV-10P, which ATmega328P-P extends) types every
    # port pin bidirectional, and so do these. Differs ON PURPOSE on three pins: RESET is "in"
    # and XTAL1/XTAL2 are "in"/"out" (KiCad makes all three bidirectional, as the PC6/PB6/PB7
    # ports they can be configured as): this catalogue names them for the functions a board
    # uses them for, a reset line and an oscillator. KiCad also types the second GND "passive"
    # where it is a ground; AREF is "passive" in both.
    "atmega328p": ("in io io io io io pwr gnd in out io io io io io io io io io pwr pas gnd "
                   "io io io io io io"),
    # Arduino Nano v3 schematic, KiCad 10 MCU_Module:Arduino_Nano_v3.x. Agrees on VIN (in),
    # GND, both RESET pins (in), 3V3 and +5V (power_out) and every D pin. +5V is the regulated
    # rail an on-board regulator gives and the examples feed their relay and sensors from; it
    # can also be fed from outside, but that is the unusual way round, so it is a supply the
    # part gives. Differs ON PURPOSE on A6/A7 (KiCad: bidirectional; the 328P gives them no
    # digital function, so "in") and AREF (KiCad: input; the reference pin of the chip is
    # "passive" in the ATmega's own symbol too, and it can be driven or left to the chip).
    "arduino-nano": ("io pwr io gnd in in gnd pwr-out io in io in io io io io io io io io io "
                     "io io io io pas io pwr-out io io"),
    # -- dev boards, a header pin at a time. Two judgements run through all of them. A GPIO is
    # "io" (the makers type them I/O or I/O/T), except the ones a maker types plain I: the
    # ESP32's VP, VN, IO34 and IO35 are input-only. A reset or enable pin is "in". The 5 V and
    # 3V3 pins are typed only "P" or "power input/output" by the makers (Espressif lists feeding
    # the board from either as one of three power options; Seeed says its 5V is USB's 5 V out and
    # "can also be used as a voltage input"), so they follow the Nano's decision above: the
    # regulated rail the board gives is a supply it gives ("pwr-out"), and a pin named VIN, RAW,
    # VSYS or VBUS, which feeds the board, a supply it takes. Feeding a board through its 5V pin
    # is a common way to power one, so the schematic's ERC must NOT read a dev board fed that
    # way as two outputs fighting: a "power-out" pin met by a source is not a conflict.
    # Espressif's ESP32-DevKitC V4 user guide, J2 and J3 header tables (type P, I, I/O, G):
    "esp32-devkitc": ("pwr-out gnd in io in io in io in io in io io gnd io io io io io io io io io io io io "
                      "gnd io io io io io io io io io pwr-out io"),
    # DOIT's own one-sheet schematic of the 30-pin board (title block "ESP12E", V0, 2014-04-13, company
    # DOIT; the copy at embedded-systems-design.github.io/overview-of-the-esp32-devkit-doit-v1), headers
    # J1 and J2 read pin by pin: 3V3 is the NCP1117's output, VIN its input, which USB feeds through an
    # SS14, and EN the module's enable. GPIO34 to 39 are input only by Espressif's ESP32 datasheet.
    "esp32-devkit-v1": ("in io in io in io in io in io io io io io io io io io io io io io io io io io gnd "
                        "gnd pwr pwr-out"),
    # Espressif's ESP32-C3-DevKitM-1 and ESP32-S3-DevKitC-1 v1.1 user guides: RST is typed I.
    "esp32-c3-devkitm-1": ("gnd gnd pwr-out io pwr-out io io gnd io io gnd io in gnd gnd io io io io io io io "
                           "gnd gnd pwr-out io pwr-out io gnd gnd"),
    "esp32-s3-devkitc-1": ("pwr-out gnd pwr-out io in io io io io io io io io io io io io io io io io io io io "
                           "io io io io io io io io io io io io io io io io pwr-out gnd gnd gnd"),
    # Seeed's XIAO wiki pin maps: 5V "Power Input/Output", 3V3 "Power Output", D0-D10 GPIO. Neither
    # XIAO brings its reset out to a header pin.
    "seeed-xiao-esp32c3": ("io pwr-out io gnd io pwr-out io io io io io io io io"),
    "seeed-xiao-rp2040": ("io pwr-out io gnd io pwr-out io io io io io io io io"),
    # Raspberry Pi Pico datasheet, section 2.1: VBUS is "the micro-USB input voltage" and VSYS "the
    # main system input voltage" (both supplies the board takes: a Pico is also fed by 5 V on
    # VBUS), 3V3 the SMPS output that "can be used to power external circuitry", 3V3_EN and RUN
    # the enable pins, ADC_VREF the ADC reference ("passive": filtered 3.3 V that an external
    # reference may replace), AGND a ground.
    "raspberry-pi-pico": ("io pwr io pwr gnd gnd io in io pwr-out io pas io io gnd gnd io io io io io in io io "
                          "gnd gnd io io io io io io io io gnd gnd io io io io"),
    # STM32-base's page: "Any +3.3V pin" and "any +5V pin" are among its sources, and both rails come out
    # of the board, so they follow the Nano's. VB is the clock's battery input, which most leave open.
    "blue-pill": ("io gnd io gnd io pwr-out io in io io io io io io io io io io io io io io io io io io io io "
                  "io io io io io io pwr-out io gnd io pwr-out pas"),
    # SparkFun's Pro Mini hookup guide (learn.sparkfun.com/tutorials/using-the-arduino-pro-mini-33v):
    # "RAW is the input voltage that runs into the regulator", the voltage at VCC "is supplied directly
    # to the Pro Mini" -- the regulator's output, which the guide also lets a regulated supply replace, so
    # a supply the board gives like the Nano's 5V. RST is the ATmega328P's RESET (an input, above).
    "sparkfun-pro-mini": ("io pwr io gnd in in gnd pwr-out io io io io io io io io io io io io io io io io"),
    # SparkFun's Pro Micro hookup guide (learn.sparkfun.com/tutorials/pro-micro--fio-v3-hookup-guide):
    # RAW "the unregulated voltage input", VCC the regulated ATmega32U4 supply that "can be used as an
    # output to supply other devices", RST "active-low" and pulled high on the board.
    "sparkfun-pro-micro": ("io pwr io gnd gnd in gnd pwr-out io io io io io io io io io io io io io io io io"),
    # LOLIN's D1 mini v4.0.0 schematic (wemos.cc/en/latest/_static/files/sch_d1_mini_v4.0.0.pdf), headers
    # J2 and J3 read pin by pin: RST (the ESP8266's EXT_RSTB, pulled up), A0 (its TOUT/ADC through a
    # divider), IO16 to IO15 the GPIOs, +3V3 the ME6211 regulator's output, and VBUS -- the USB 5 V -- on
    # the pin printed 5V, a supply the board gives like the Nano's.
    "wemos-d1-mini": ("in io in io io io io io io io io io io gnd pwr-out pwr-out"),
    # NodeMCU's own pin definition map (github nodemcu/nodemcu-devkit-v1.0, Documents/NODEMCU_DEVKIT_V1.0_
    # PINMAP.png): A0 is ADC0, EN and RST are "SYSTEM", SD0-SD3, CMD and CLK are GPIO / SDIO (the flash's
    # pins), Vin is "VIN 5V" and the 3V3 pins "3.3V". The two RSV pins are printed "RESERVED": not pins
    # to use, so "nc" -- the map does not say they are unconnected inside.
    "nodemcu-devkit-1.0": ("in io nc io nc io io io io io io pwr-out io gnd io io io io gnd io pwr-out io in io "
                           "in io gnd gnd pwr pwr-out"),
    # Ai-Thinker ESP-01/07/12 Series Modules User's Manual V1.3, table 2.2, its "01" column: RST "Reset
    # Pin, Active Low", EN "Chip Enabled Pin, Active High", VCC "Module power supply pin", IO0 and IO2
    # GPIOs, RXD and TXD GPIO3 and GPIO1.
    "esp-01": ("gnd io io io io in in pwr"),
    # -- breakouts and drivers, from the chip's maker sheet where the board's pins are the chip's.
    # TI ADS1115 pin functions (KY-053 carries its pins under the chip's names): AIN0-3 analog
    # inputs, ADDR a digital input, ALERT/RDY an open-drain output, SCL an input, SDA I/O.
    "ky-053-ads1115": "pwr gnd in io in out in in in in",
    # Microchip MCP4725 sheet: A0 the address input, VOUT the DAC's analog output.
    "adafruit-mcp4725": "pwr gnd in io in out",
    # Sensirion SHT3x-DIS sheet: SDA "input / output", ADDR "input", ALERT "output", nRESET input.
    "adafruit-sht31": "pwr gnd in io in in out",
    # NXP MPR121 pin table: IRQ "Open Collector Interrupt Output", ADDR "I2C Address Select Input",
    # SDA an input and open-drain output. 3Vo is the 3.3 V the board's regulator gives.
    "adafruit-mpr121": "pwr pwr-out gnd in io in out",
    # Toshiba TB6612FNG sheet (its table is in a font the PDF text layer scrambles; read decoded):
    # IN1/IN2/PWM/STBY are inputs with pull-downs, O1/O2 the bridges' outputs, VM the motor supply,
    # VCC the logic supply, PGND and GND grounds.
    "sparkfun-tb6612fng": "pwr in pwr in gnd in out in out in out in out in gnd gnd",
    # TI DRV8871 pin functions: IN1 and IN2 are the logic inputs; ILIM and the outputs are not on
    # Adafruit's four-pin header.
    "adafruit-drv8871": "in in pwr gnd",
    # TI DRV8833 pin functions: AIN/BIN inputs, nSLEEP input, nFAULT open-drain output, AISEN and
    # BISEN the bridges' current-sense connections ("passive"), A/BOUT outputs. Pololu's item 2130 page:
    # VIN "motor power supply connection"; VMM "the motor power supply after the reverse-voltage
    # protection MOSFET ... generally intended as an output, but it can also be used to supply board
    # power" (so VIN takes a supply and VMM gives one); AISEN and BISEN "connected to ground and does
    # not function by default".
    "pololu-drv8833": "gnd gnd pwr-out pwr in out in out in out in out in pas out pas",
    # No KiCad symbol: ShillehTek's 1-channel relay module page: "control pins VCC, GND, IN", the input
    # opto-coupled and active LOW ("pull the IN pin LOW to energize the relay coil").
    "relay-module-1ch": "pwr gnd in",
    # Its VCC is joined to nothing on the board the datasheet draws and feeds the LED by another seller.
    "irf520-module": "in pwr gnd",
    # Handson Technology's user guides: each input lights an optocoupler, and is active LOW.
    "relay-module-2ch": "gnd in in pwr",
    "relay-module-4ch": "gnd in in in in pwr",
    # -- the logic and analogue ICs. Each row was compared pin for pin with KiCad 10's symbol of
    # the same part (every pin number agrees); a difference is said beside its row. A negative
    # supply of a split-supply part (V-, VEE) is "neg": the sheet draws it beside the ground.
    # Op-amps and comparators: an open-collector output (LM393) is still "out".
    "lm358": "out in in gnd in in out pwr",
    "lm393": "out in in gnd in in out pwr",
    "tl072": "out in in neg in in out pwr",
    "ne5532": "out in in neg in in out pwr",
    "lm324": "out in in pwr in in out out in in gnd in in out",
    # Gates and inverters, as TI's SN74HC pin functions name them.
    "74hc00": "in in out in in out gnd out in in out in in pwr",
    "74hc08": "in in out in in out gnd out in in out in in pwr",
    "74hc32": "in in out in in out gnd out in in out in in pwr",
    "74hc86": "in in out in in out gnd out in in out in in pwr",
    "74hc04": "in out in out in out gnd out in out in out in pwr",
    "74hc14": "in out in out in out gnd out in out in out in pwr",
    # Shift registers and counters: QA-QH are three-state outputs (KiCad: tri_state), "out".
    # Direction read from the pin-function tables: TI SN74HC595 (OE, SRCLR, SRCLK, RCLK, SER are
    # I; QA-QH and QH' are O), TI SN74HC165 (SH/LD, CLK, CLK INH, SER, A-H are I; QH and ~QH are
    # O) and TI CD4017B (CLOCK, CLOCK INHIBIT, RESET in; CARRY OUT and the decoded outputs out).
    "74hc595": "out out out out out out out gnd out in in in in in out pwr",
    "74hc165": "in in in in in in out gnd out in in in in in in pwr",
    "cd4017": "out out out out out out out gnd out out out out in in in pwr",
    # Serial parts. SDA is bidirectional, SCL a master's clock so an input to the part.
    # Microchip 24XX256 pin table: A0-A2 "User Configurable Chip Select" and WP "Write-Protect
    # Input" (it may be left floating, an internal pull-down keeps it at VSS), so all four "in".
    "24lc256": "in in in gnd io in in pwr",
    # INT is open drain (KiCad: open_collector): "out".
    "pcf8574": "in in in io io io io gnd io io io io out in io pwr",
    # KiCad types GPA7 and GPB7 "output"; the datasheet's pin table calls every GPAn/GPBn
    # bidirectional, and so do these. The two NC pins are "nc" in both.
    "mcp23017": ("io io io io io io io io pwr gnd nc in io nc in in in in out out "
                 "io io io io io io io io"),
    # KiCad types RESET, PB3, PB4 and PB0 bidirectional (they are ports as well); RESET is
    # "in" here for the reason the ATmega328P's is.
    "attiny85": "in io io gnd io io io pwr",
    # TI ULN2003A pin table: 1B-7B I (Darlington bases), 1C-7C O (collectors), COM "--" (the
    # flyback diodes' common cathode, wired to the load's supply): "passive", as KiCad.
    "uln2003a": "in in in in in in in gnd pas out out out out out out out",
    # Microchip MCP3008 pin table: CS/SHDN, DIN and CLK are inputs, DOUT an output, CH0-CH7 analog
    # inputs. VREF is the reference the conversion is measured against: "passive" (KiCad:
    # power_in; the table says "Reference Voltage Input");
    # the analogue and digital grounds are both "ground".
    "mcp3008": "in in in in in in in in gnd in in out in gnd pas pwr",
    # TI L293D pin table: nEN and nA are I, nY is O; VCC1 is the 5 V logic supply and VCC2 the
    # drive supply (4.5-36 V): both are supplies the part takes.
    "l293d": "in in out gnd gnd out in pwr in in out gnd gnd out in pwr",
    # ISET takes a resistor to V+, so "passive" (KiCad: input); KiCad types the second GND
    # "passive" and it is a ground.
    "max7219": ("in out out gnd out out out out gnd out out in in out out out out pas pwr "
                "out out out out out"),
    # -- batch 3. Analogue pins that only take a resistor, a capacitor or a trimmer (gain,
    # bypass, offset null, balance) are "passive", where KiCad types them input.
    # TI LM386 pin table: GAIN "gain setting pin" (twice), BYPASS "bypass decoupling path".
    "lm386": "pas in in gnd out pwr pas pas",
    # NULL1/NULL2 take the offset trimmer; pin 8 is not connected inside.
    "lm741": "pas in in neg pas out pwr nc",
    "lm339": "out out pwr in in in in in in in in gnd out out",
    # TI LM311 pin table types BALANCE, BAL/STRB as I (strobe), COL OUT and EMIT OUT as O. The
    # emitter is the output transistor's, normally on ground, so it is "passive" (as KiCad does:
    # an "out" on a ground net would read as two outputs); BALANCE takes a trimmer.
    "lm311": "pas in in neg pas in out pwr",
    # Microchip MCP2551 pin table: TXD input, RXD output, VREF "Reference Output Voltage"
    # (VDD/2: an output, not a supply, where KiCad types it power_out), CANH/CANL "I/O", and RS
    # the "Slope Resistor Input".
    "mcp2551": "in gnd pwr out out io io in",
    # Bus buffer, decoder and multiplexer. Directions follow from the names (DIR, OE, the
    # address and enable inputs); the 245's A and B are bus terminals that each side drives in turn,
    # "io" (KiCad types them tri_state, which is half of that); the 4051's channels and common are analogue "passive",
    # as KiCad types them, and its VEE is a negative supply.
    "74hc245": "in io io io io io io io io gnd io io io io io io io io in pwr",
    "74hc138": "in in in in in in out gnd out out out out out out out pwr",
    "74hc4051": "pas pas pas pas pas in neg gnd in in in pas pas pas pas pwr",
    # CD40xx. VSS is the ground of a single-supply part. TI CD4060B: the oscillator's phi-I
    # (pin 11) is the input and phi-O, not-phi-O (9, 10) its outputs -- KiCad types all three
    # "input", which does not match the datasheet's logic diagram. The 4066's switch terminals
    # are analogue "passive", its control pins inputs.
    "cd4011": "in in out out in in gnd in in out out in in pwr",
    "cd4093": "in in out out in in gnd in in out out in in pwr",
    "cd4013": "out out in in in in gnd in in in in out out pwr",
    "cd4060": "out out out out out out out gnd out out in in out out out pwr",
    "cd4066": "pas pas pas pas in in gnd pas pas pas pas in in pwr",
    # -- the breadboard classics, from each maker's pin table. The LM3914's V- is the end of its one
    # supply and REFOUT a reference it gives; the MC34063A's switch is both ends of a transistor.
    "cd4001": "in in out out in in gnd in in out out in in pwr",
    "cd4071": "in in out out in in gnd in in out out in in pwr",
    "cd4081": "in in out out in in gnd in in out out in in pwr",
    "cd4069": "in out in out in out gnd out in out in out in pwr",
    "cd4026": "in in in out out out out gnd out out out out out out in pwr",
    "cd4040": "out out out out out out out gnd out in in out out out out pwr",
    "cd4094": "in in in out out out out gnd out out out out out out in pwr",
    "cd4511": "in in in in in in in gnd out out out out out out out pwr",
    "74hc02": "out in in out in in gnd in in out in in out pwr",
    "74hc74": "in in in in out out gnd out out in in in in pwr",
    "74hc125": "in in out in in out gnd out in in out in in pwr",
    "74hc164": "in in out out out out gnd in in out out out out pwr",
    "74hc244": "in in out in out in out in out gnd in out in out in out in out in pwr",
    "74hc393": "in in out out out out gnd out out out out in in pwr",
    "74hc573": "in in in in in in in in in gnd in out out out out out out out out pwr",
    "74ls47": "in in in in in in in gnd out out out out out out out pwr",
    "ne556": "out in pas in out in gnd in out in pas in out pwr",
    "tlc555": "gnd in out in pas in out pwr",
    "tl071": "nc in in neg nc out pwr nc",
    "tl081": "nc in in neg nc out pwr nc",
    "tl082": "out in in neg in in out pwr",
    "74hc541": "in in in in in in in in in gnd out out out out out out out out in pwr",
    "cd4051": "pas pas pas pas pas in neg gnd in in in pas pas pas pas pwr",
    "tl074": "out in in pwr in in out out in in neg in in out",
    "lm3914": "out gnd pwr pas in pas out pas in out out out out out out out out out",
    "icl7660": "nc pas gnd pas pwr-out pas pas pwr",
    # The same with a pin 1 that quickens it (TC1044S), and one with a reference of its own (LT1054).
    "tc1044s": "pas pas gnd pas pwr-out pas pas pwr",
    "lt1054": "pas pas gnd pas pwr-out out pas pwr",
    # Princeton's PT2399 pin table: its two op-amps and two low pass filters each have an input and an
    # output; REF is half the supply on a capacitor, VCO takes a resistor, CC0 and CC1 capacitors.
    "pt2399": "pwr pas gnd gnd out pas pas pas out in in out in out out in",
    # TI LM13700 pin functions: the bias inputs take a current through a resistor.
    "lm13700": "pas pas in in out neg in out out in pwr out in in pas pas",
    "cd4053": "pas pas pas pas pas in neg gnd in in in pas pas pas pas pwr",
    "max232": "pas pas pas pas pas pas out in out in in out in out gnd pwr",
    "mc34063a": "pas pas pas gnd in pwr in pas",
    "attiny84": "pwr io io in io io io io io io io io io gnd",
    "mcp3208": "in in in in in in in in gnd in in out in gnd pas pwr",
    "mcp41010": "in in in gnd pas pas pas pwr",
    "mcp23008": "in io in in in in nc out gnd io io io io io io io io pwr",
    # -- batch 4: sensors and modules. The pin NAMES are the maker's (checked when the part was
    # added); the directions are those of the chip on the board, read from its datasheet:
    # a module's SCL is an input and its SDA bidirectional (it is an I2C slave), SPI is seen
    # from the module (SCK, MOSI and CS in, MISO out), an interrupt or alert line is an output.
    # A pin that is a clock in one mode and a data line in another (SDO/SDI, a reader's SDA)
    # is "io".
    # TI LM35 pin functions: +VS "POWER", VOUT "O, Temperature Sensor Analog Output", GND "GROUND".
    "lm35": "pwr out gnd",
    # Allegro A3141-A3144 sheet (27621.6A), pinning from the branded side: 1 SUPPLY (VCC), 2 GROUND,
    # 3 OUTPUT, which "switches low when the magnetic field" passes the operate point.
    "a3144": "pwr gnd out",
    # Aosong DHT11 sheet (the Chinese edition, section 9): 1 VDD, 2 DATA "serial data, single bus", 3 NC
    # "empty pin, leave floating", 4 GND. The DHT22 sheet says the same of its pins 2 and 3.
    "dht11": "pwr io nc gnd",
    "dht22": "pwr io nc gnd",
    # HC-SR04 sheet (SparkFun copy of the maker's): Trig is the trigger pulse input, Echo the
    # echo pulse output.
    "hc-sr04": "pwr in out gnd",
    # HC-SR501 sheet (TruSens' text of the module): "Power Pin, 5 to 20 VDC Supply input", "Output Pin,
    # low when no motion is detected, high when motion is detected", "Ground pin".
    "hc-sr501": "pwr out gnd",
    # Vishay TSOP382.. sheet: "Pinning 1 = OUT, 2 = GND, 3 = VS", OUT the demodulated output.
    "tsop38238": "out gnd pwr",
    # SparkFun's SEN-13322 product page: the board's pins are VCC, GND and SIG, "a simple analog signal
    # (SIG) out based on moisture levels".
    "sparkfun-soil-moisture": "out gnd pwr",
    "sparkfun-soil-moisture-cable": "out gnd pwr",
    # SparkFun's TEMT6000 product page: "SIG: output voltage from the divider circuit", "GND", "VCC:
    # collector voltage". The pins are the module's; Vishay's TEMT6000 sheet gives only the bare chip.
    "sparkfun-temt6000": "pwr gnd out",
    # AZ-Delivery's TTP223B module sheet: "the SIG pin is a digital signal output pin", high while touched.
    "ttp223-touch": "gnd pwr out",
    # Solomon Systech SSD1306 sheet (rev 1.1): in I2C mode D0 is SCL, "D2, D1 should be tied together and
    # serve as SDAout, SDAin", so a clock in and a data line both ways. The four names are the module's own
    # silkscreen, in the two orders sellers print.
    "ssd1306-i2c-gnd-vcc": "gnd pwr in io",
    "ssd1306-i2c-vcc-gnd": "pwr gnd in io",
    "sh1106-i2c-gnd-vcc": "gnd pwr in io",
    "sh1106-i2c-vcc-gnd": "pwr gnd in io",
    # 16x2 character LCD, Hitachi HD44780U sheet: RS, R/W and E are inputs, DB0-DB7 bidirectional
    # tri-state. Winstar's WC1602A sheet (Wincom, the module the footprint is) lists "3 V0 contrast
    # adjust" -- a trimmer's wiper, "passive" -- "15 A power supply for LED BL (+)" and "16 K power
    # supply for LED BL (-)": the backlight's supply and return.
    "lcd-1602": "gnd pwr pas in in in io io io io io io io io pwr gnd",
    # The backpack's header is its PCF8574's bus: TI's PCF8574 pin table says SCL "I, serial clock line"
    # and SDA "I/O, serial data line". The header's names (GND, VCC, SDA, SCL) are from ShillehTek's
    # manual, as the part's source says.
    "lcd-1602-i2c": "gnd pwr io in",
    # Titan Micro TM1637 sheet (V2.4): DIO "data input/output ... used for serial
    # data input and output", CLK "clock input", VDD the logic supply. The four module pins as the part's
    # source says (ProtoSupplies' DSP-6).
    "tm1637-display": "in io pwr gnd",
    # InvenSense PS-MPU-6000A-00 rev 3.2 pin table (University of Pennsylvania's host of the
    # maker's PDF; invensense.tdk.com no longer serves it): AUX_DA "I2C master serial data" and
    # AUX_CL "I2C master serial clock, for connecting to external sensors" (the board calls them
    # XDA and XCL), AD0 "I2C slave address LSB", INT "interrupt digital output".
    "gy-521": "pwr gnd in io io out in out",
    # Bosch BME280 and BMP280 sheets, "Interface selection": SCK is the I2C clock, SDI the SDA data line
    # ("bi-directional with open drain"), SDO the slave address LSB in I2C and the data output in SPI,
    # CSB the chip select (tied to VDDIO to select I2C) -- so SDI and SDO are "io". The GY boards' names
    # are the sellers' silkscreen, as each part's source says; on Adafruit's boards 3Vo is the 3.3 V
    # their regulator gives.
    "gy-bme280": "pwr gnd in io",
    "gy-bmp280": "pwr gnd in io in io",
    "gy-bme280-3v3": "pwr gnd in io in io",
    "adafruit-bme280": "pwr pwr-out gnd in io io in",
    "adafruit-bmp280": "pwr pwr-out gnd in io io in",
    "adafruit-bmp280-stemma-qt": "pwr pwr-out gnd in io io in",
    # Aosong AHT20 sheet, section 3: VDD and GND the supply, "SCL is used to synchronize the communication
    # between microprocessor and AHT20", SDA the serial data.
    "adafruit-aht20": "pwr gnd in io",
    # TI INA219 pin table: IN+ and IN- are "Analog Input", the two ends of the shunt the load
    # current passes through: "passive" here, as the shunt is a conductor between them.
    "adafruit-ina219": "pwr gnd in io pas pas",
    "adafruit-ina219-stemma-qt": "pwr gnd in io pas pas",
    # Adafruit PCF8574 QT pinouts page and its Eagle board: VIN powers the board and the '+' at
    # the end of the I/O row is the same net, GND likewise; SCL and SDA the I2C pair (the board is
    # the slave: the clock is an input), INT "the IRQ output", A0 the address pin you tie to VIN;
    # TI/NXP PCF8574 pin table: P0 to P7 quasi-bidirectional I/O.
    "adafruit-pcf8574-qt": "pwr io io io io io io io io gnd pwr gnd in io out in",
    # SparkFun's BOB-11722 Eagle board and the Top-Up Industry EC12PLRGBSDVBF encoder drawing
    # (EC12PSD-062 rev B, hosted by SparkFun as COM-15141's sheet): the encoder's A, B and C are
    # switch contacts, the three LEDs and the push switch each run to the one common pin 5, so
    # every lead is a contact or a diode, and none of them supplies or takes a supply.
    "sparkfun-encoder-breakout": "pas pas pas pas pas pas pas pas",
    # Nordic nRF24L01+ product spec pin table: CE, CSN, SCK and MOSI are digital inputs, MISO and
    # IRQ digital outputs.
    "nrf24l01": "gnd pwr in in in in out out",
    # NXP MFRC522 sheet, read from nxp.com: pin 24 SDA/NSS/RX is NSS, "SPI signal input", in SPI
    # mode -- which is how these boards are wired, so "in" (it is I/O only as I2C SDA). In SPI
    # mode SCK and MOSI are inputs and MISO the output ("SPI master in, slave out"); the sheet
    # types MOSI and MISO "I/O" because they are other things in other modes. IRQ is an output,
    # NRSTPD (the board's RST) an input.
    "rc522-module": "pwr in gnd out out in in in",
    # Stepper drivers: the motor coils are outputs, VMOT the motor supply and VDD the logic's.
    # Allegro A4988 terminal list: STEP, DIR, MS1-3, RESET, SLEEP and ENABLE are "Logic input",
    # OUT1A/1B/2A/2B outputs, VDD "Logic supply", VBB "Load supply" (the board's VMOT). TI DRV8825
    # pin functions: STEP, DIR, MODE0-2, nENBL, nRESET, nSLEEP are I, nFAULT OD (open drain), the
    # A/B outputs O, VMx the motor supply.
    "pololu-a4988": "in pwr in gnd in out in out in out in out in pwr in gnd",
    "pololu-drv8825": "in pwr in gnd in out in out in out in out in out in gnd",
    # Vishay 6N137 pin configuration: 1 NC, 2 anode, 3 cathode, 4 NC, 5 GND, 6 VO, 7 VE (enable
    # input), 8 VCC. Both ends of the input LED are "in": on the sheet that means "on the input
    # side", and the two ends of one LED belong together there.
    "6n137": "nc in in nc gnd out in pwr",
    # Analog Devices (Maxim) DS1307 datasheet (PDIP-8): 1 X1, 2 X2 (32.768 kHz crystal, passive),
    # 3 VBAT (+3V backup battery supply), 4 GND, 5 SDA (I2C bidirectional data), 6 SCL (I2C clock
    # input), 7 SQW/OUT (open-drain square-wave output), 8 VCC (+5V primary supply).
    "ds1307": "pas pas pwr gnd io in out pwr",
    # Analog Devices (Maxim) MAX1487-MAX491 datasheet (MAX485 PDIP-8): 1 RO (receiver output),
    # 2 ~RE (receiver output enable input), 3 DE (driver output enable input), 4 DI (driver input),
    # 5 GND, 6 A and 7 B (half-duplex driver output / receiver input, so "io"), 8 VCC.
    "max485": "out in in in gnd io io pwr",
    # Analog Devices (Maxim) DS18B20 datasheet (TO-92): 1 GND, 2 DQ (bidirectional 1-Wire data),
    # 3 VDD (power supply; tied to GND in parasite-power mode).
    "ds18b20": "gnd io pwr",
}

#: Rows drafted and NOT applied: no maker document has been read for them yet, so each part
#: keeps its numbered box. A row moves up into ``PIN_ROLES`` only with the document it was read
#: from named beside it. ``tests/test_catalog.py`` holds the drafts to their packages' pin counts, so
#: one does not go stale while it waits.
_ROLES_WAITING: dict[str, str] = {
    # SS49E: the one sheet read ("SS49E V2.00, 28 Mar 2008": 1 Vdd P, 2 Gnd P, 3 Output O) names no
    # maker, so it is not a maker's document; Honeywell's own sheet did not load from here.
    "ss49e": "pwr gnd out",
    # Analog Devices TMP35/36/37: analog.com is out of reach from here, and the copy at umn.edu
    # that gave the pins is a university's, not the maker's.
    "tmp36": "pwr out gnd",
    # The module's header is the MAX7219's DIN, LOAD (CS) and CLK, all inputs in Maxim's table;
    # that table is on analog.com, which did not load from here.
    "max7219-matrix": "pwr gnd in in in",
    "max7219-matrix-4": "pwr gnd in in in",
}


def _with_roles(part: CatalogPart) -> CatalogPart:
    words = PIN_ROLES.get(part.id)
    if words is None:
        return part
    return replace(
        part,
        pin_roles=tuple(
            (number, _ROLE_WORDS[word])
            for (number, _), word in zip(part.pin_names, words.split(), strict=True)
        ),
    )


CATALOG = tuple(_with_roles(part) for part in CATALOG)
_BY_ID: dict[str, CatalogPart] = {part.id: part for part in CATALOG}


@dataclass(frozen=True, slots=True)
class NotOffered:
    """A part somebody looks for and the library deliberately does not have: why, in one line
    the Library shows, and the catalog ids it offers instead."""

    reason: str
    instead: tuple[str, ...]


_XH_INSTEAD = ("jst-xh-2", "jst-xh-3", "jst-xh-4", "jst-xh-2-side", "jst-xh-3-side", "jst-xh-4-side")

#: The connector families that do not go into a 0.1 in board: (the series' word, its pitch
#: as sellers write it, what to say). A series is matched with "JST" beside it or with its
#: pitch -- "JST PH", "jst-ph", "PH2.0" -- never on its two letters alone, which "phone" and
#: "photo" begin with too.
NOT_OFFERED: tuple[tuple[str, str, NotOffered], ...] = (
    ("ph", "2.0", NotOffered(
        "JST PH is 2.0 mm a pin and does not go into a 0.1 in board's holes. A JST XH "
        "(2.5 mm) does, up to 4 pins.",
        _XH_INSTEAD,
    )),
    ("zh", "1.5", NotOffered(
        "JST ZH is 1.5 mm a pin and does not go into a 0.1 in board's holes. A JST XH "
        "(2.5 mm) does, up to 4 pins.",
        _XH_INSTEAD,
    )),
    ("sh", "1.0", NotOffered(
        "JST SH is 1.0 mm a pin, a surface-mount part that does not go into a 0.1 in board's "
        "holes. A JST XH (2.5 mm) does, up to 4 pins.",
        _XH_INSTEAD,
    )),
    ("vh", "3.96", NotOffered(
        "JST VH is 3.96 mm a pin, which no row of 0.1 in holes matches. For power, a 5.08 mm "
        "screw terminal or a JST XH does the job.",
        ("power-terminal-2", *_XH_INSTEAD),
    )),
)


#: What somebody looks for in the Library and is not a part there: (every way it is typed,
#: whole, what to say). "wire" listed a boost module on four wires first, and Enter put it on
#: the sheet of somebody who wanted to join two pins.
NOT_PARTS: tuple[tuple[frozenset[str], NotOffered], ...] = (
    (frozenset({"wire", "wires", "cable", "jumper", "jumper wire", "jumper wires", "hookup wire",
                "kablo", "tel", "jumper kablo", "atlama teli", "bağlantı kablosu", "导线", "电线"}),
     NotOffered("A wire is drawn, not added: press C, then click the two pins it joins.", ())),
    (frozenset({"socket", "ic socket", "chip socket", "dip socket", "soket", "entegre soket",
                "entegre soketi", "entegre yuvası", "ic soketi", "dip soket", "插座", "芯片插座"}),
     NotOffered(
         "A chip's socket is not a part of its own: add the chip, and the build guide says "
         "when to fit its socket.", ())),
)


def not_offered(query: str) -> NotOffered | None:
    """Why the library has nothing called ``query``, where it deliberately has not: a JST
    series on another pitch than a perfboard's, what is not a part (``NOT_PARTS``), or a part that
    one of the library's own does the job of (``insteadof``). ``None``
    for anything else -- "PH" alone, "phone", "photo", or a JST the library does have."""
    typed = " ".join(query.lower().split())
    for called, answer in NOT_PARTS:
        if typed in called:
            return answer
    words = re.findall(r"[a-z]+|\d+(?:\.\d+)?", query.lower())
    for series, pitch, answer in NOT_OFFERED:
        if series not in words:
            continue
        if "jst" in words or pitch in words or pitch.rstrip("0").rstrip(".") in words:
            return answer
    other = instead_of(query)
    return NotOffered(*other) if other is not None else None


def catalog_part(part_id: str) -> CatalogPart | None:
    """One part by its id, or ``None``."""
    return _BY_ID.get(part_id.strip().lower())


#: What a placed part keeps of the catalog part it was: its package and its value. The
#: first catalog part with a pair wins, as it is the one a search lists first.
_BY_PACKAGE_AND_VALUE: dict[tuple[str, str], CatalogPart] = {}
for _part in CATALOG:
    _BY_PACKAGE_AND_VALUE.setdefault((_part.footprint_id, _part.placed_value), _part)


class Placed(Protocol):
    """What tells which catalog part something is: a part of the design or of the board, or one that
    is about to be added."""

    @property
    def footprint_id(self) -> str: ...
    @property
    def value(self) -> str: ...
    @property
    def pin_names(self) -> PinNames: ...


_ITS_ADDRESS = re.compile(r"\s+0x[0-9A-F]{2}$", re.IGNORECASE)


def catalog_part_placed_as(component: Placed) -> CatalogPart | None:
    """The catalog part ``component`` was placed from, as far as the board can tell: the one
    with its package and its value. A value edited by hand is a part the catalog does not
    know, and None -- but one with its I2C address behind it, "SSD1306 OLED 0x3D", or a module
    on a cable that has only been told more about, "WS2812B x8", is the module still."""
    known = catalog_part_of(component.footprint_id, component.value)
    if known is not None or not component.pin_names:
        return known
    if (address := _ITS_ADDRESS.search(component.value)) is not None:
        known = catalog_part_of(component.footprint_id, component.value[:address.start()])
        if known is not None:
            return known
    said = component.value.upper()
    for part in _CABLED_PARTS.get(component.footprint_id, ()):
        name = part.placed_value.upper()
        if (part.pin_names == component.pin_names and said.startswith(name)
                and not said[len(name)].isalnum()):
            return part
    return None


def catalog_part_of(footprint_id: str, value: str) -> CatalogPart | None:
    """The catalog part with this package and this value, placed or still only in the
    design; None for one the catalog does not know."""
    return _BY_PACKAGE_AND_VALUE.get((footprint_id, value))


#: The pin a board's 5 V comes out of while its USB is in, where the pin is also a way in and so is
#: not marked as one that gives.
USB_5V: dict[str, str] = {
    "raspberry-pi-pico": "VBUS", "esp32-devkit-v1": "VIN", "nodemcu-devkit-1.0": "VIN",
}
#: What the catalog says of a module that reaches the board down a cable into a header.
CABLED = "cable plugs into this"
#: Cabled, and with nothing on the other end worth drawing: a power lead goes to a bench
#: supply or an adapter, whatever the builder has.
NOT_A_THING: frozenset[str] = frozenset({"power-header-2"})
#: The modules on a cable, by the header it plugs into.
_CABLED_PARTS: dict[str, list[CatalogPart]] = {}
for _part in CATALOG:
    if CABLED in _part.summary and _part.placed_value:
        _CABLED_PARTS.setdefault(_part.footprint_id, []).append(_part)


def stands_off_board(component: ComponentInstance, footprint: Footprint | None) -> bool:
    """Whether ``component`` is a thing beside the board rather than on it: a part on wires
    (``flying-leads``), or a module the catalog says a cable plugs into.

    One answer with two askers -- the window draws exactly these beside the board, and
    ``component.placeOffBoard`` places exactly these -- so a thing on the screen is never one
    the command refuses to move, and the file never keeps a place for a thing nobody draws.
    A plain header is on the board: anything could be on its other end, or nothing.
    """
    if footprint is not None and footprint.body.archetype == "flying-leads":
        return True
    part = catalog_part_placed_as(component)
    return part is not None and CABLED in part.summary and part.id not in NOT_A_THING


#: A maker's letters in front of a part number, as a bag or a value prints them: SN74HC595N
#: is TI's 74HC595 and L7805CV is ST's 7805. The importer's list (``parsers.kicad_parts``)
#: and TI's SN, which a search box meets more often than a netlist does.
_MAKER_PREFIX = re.compile(r"^(?:sn|lm|mc|ua|ka|l)(?=\d)")


def _squeezed(text: str) -> str:
    """Letters and digits only: "HC-SR04", "hc sr04" and "HCSR04" are one word, and
    "+3.3 V" is "33v"."""
    return re.sub(r"[\W_]+", "", text)


def part_matches(
    part: CatalogPart,
    text: str,
    *,
    also: str = "",
    fold: Callable[[str], str] = str.lower,
) -> bool:
    """Whether every word of ``text`` finds this part -- the one answer for the MCP
    server's ``list_catalog`` and the window's Parts panel, which passes the summary and
    the heading in its own language as ``also`` and its own ``fold`` for the Turkish i.

    A word finds a part three ways, because a search box is typed by somebody holding the
    part or reading a parts list:

    * it is IN what the part says about itself -- id, name, kind, aliases, summary;
    * it is in there once punctuation and spaces are taken out of both, so "opamp" finds
      "op-amp" and "5v" finds "+5 V";
    * it is the part's NUMBER with a package or a maker's letters on: "LM358N", "NE555P",
      "SN74HC595N". What follows the number may not be another digit, so an LM350 is not
      an LM35 -- the importer's rule (``parsers.kicad_parts.catalog_part_for``).
    """
    return _finds(part, text, (part.summary, also), fold)


def names_part(part: CatalogPart, text: str, *, fold: Callable[[str], str] = str.lower) -> bool:
    """Whether every word of ``text`` finds this part in what it is CALLED -- id, name, kind
    and aliases -- and not only in what its summary says about it. "switch" names a push
    button and is merely a word in a 2N2222A's "switching", and the button is what somebody
    typing it wants first.

    A word names a part only from the START of one of those words: "led" is inside "SSD1306
    OLED" and names no display, the rule the Add a Part dialog's Enter keeps
    (``ui.main.typed_names``)."""
    return _finds(part, text, (), fold, starts=True)

#: What a beginner types that a package's own name does not say, per archetype, in both
#: languages: "kapasitör" and "kondansatör" for a capacitor, "direnç", "buton", "röle". A
#: package is called by what it is in English ("Disc ceramic capacitor, 2-hole pitch"), and a
#: Turkish window showed it under the Turkish heading only -- so the word a Turkish beginner
#: types found nothing. The Parts panel adds these to a package's names (``package_search_rank``).
_PACKAGE_WORDS: dict[str, tuple[str, ...]] = {
    # Resistors and diodes share these two archetypes: ``package_words`` tells them apart.
    "axial-cylinder": ("resistor", "direnç"),
    "axial-upright": ("resistor", "direnç"),
    "disc-ceramic": ("capacitor", "ceramic", "kapasitör", "kondansatör", "seramik"),
    "box-film": ("capacitor", "film", "kapasitör", "kondansatör", "polyester", "mylar"),
    "radial-electrolytic": (
        "capacitor", "electrolytic", "kapasitör", "kondansatör", "elektrolitik", "tantalum", "tantal",
    ),
    "led-round": ("led", "diode", "diyot"),
    "crystal-hc49": ("crystal", "kristal", "xtal", "quartz"),
    "to92": ("transistor", "transistör"),
    "to220": ("transistor", "transistör", "regulator", "regülatör"),
    "dip": ("ic", "chip", "entegre", "ic socket", "dip socket", "entegre soketi"),
    "pin-header": ("header", "male", "konnektör", "connector", "erkek"),
    "pin-socket": ("header", "socket", "female", "konnektör", "connector", "dişi"),
    "pin-header-ra": ("header", "male", "right angle", "konnektör", "connector", "erkek"),
    "pin-socket-ra": ("header", "socket", "female", "right angle", "konnektör", "connector", "dişi"),
    "box-header": ("header", "connector", "konnektör"),
    "wire-to-board": ("connector", "konnektör"),
    "screw-terminal": ("terminal", "klemens"),
    "screw-terminal-vertical": ("terminal", "klemens"),
    "potentiometer": ("potentiometer", "potansiyometre", "pot", "trimmer", "resistor", "direnç"),
    "tactile-switch": ("button", "push button", "switch", "buton", "düğme", "anahtar"),
    "relay-box": ("relay", "röle"),
    "module-board": ("module", "modül"),
}


def package_words(archetype: str, name: str = "") -> tuple[str, ...]:
    """The extra names a package of this archetype answers to, in both languages. An axial
    package called a diode is a diode and not a resistor, though they share an archetype."""
    if archetype in ("axial-cylinder", "axial-upright") and "diode" in name.lower():
        return ("diode", "diyot")
    return _PACKAGE_WORDS.get(archetype, ())


#: A value as it is typed: 10uF, 100 nF, 4.7k, 4k7, 220R, 330 ohm, 100uH, 1M, "10µF". The digits
#: after a prefix or an R are the decimals ("4k7"), at most two, so "2N2222" and "1N4148" --
#: part numbers -- are not values.
_VALUE = re.compile(
    r"^(?P<num>\d+(?:[.,]\d+)?)\s*(?P<prefix>[pnuµμmkKMG]?)\s*"
    r"(?P<unit>[fFhHΩω]|[oO][hH][mM][sS]?|[rR])?(?P<tail>\d{1,2})?$"
)

#: The two figures a resistor is sold in (the E24 series), with the zeros after them: 100, 470,
#: 2200, 10000. A number alone is read as ohms only when it is one of these, from 100 up, which
#: leaves the part numbers -- 555, 7805, 4017, 317, 1602 -- to be part numbers.
_BARE_OHMS = re.compile(
    r"^(?:1[0-3568]|2[0247]|3[0369]|4[37]|5[16]|6[28]|75|82|91)0{1,5}$"
)

#: What a value's unit says it is the value OF, as the word the parts are found by.
_KIND_WORDS: dict[str, tuple[str, ...]] = {
    "capacitor": ("capacitor", "kapasitor", "kondansator"),
    "resistor": ("resistor", "direnc"),
    "inductor": ("inductor", "bobin", "enduktans"),
}

#: The archetypes that take a value of each kind, and the part of the range each is made for
#: (farads, ohms): a 10 uF capacitor is an electrolytic, a 100 nF one a ceramic disc.
_FAMILY_RANGE: dict[str, tuple[float, float]] = {
    "disc-ceramic": (1e-12, 1e-6),
    "box-film": (1e-9, 4.7e-6),
    "radial-electrolytic": (1e-6, 1.0),
}


def typed_value(text: str) -> tuple[str, str, float] | None:
    """What a search box holds when it is a VALUE with a unit, as ``(kind, value, number)``:
    ``("capacitor", "10uF", 1e-05)`` for "10uF", "10 µF" or "10u"; ``("resistor", "4k7",
    4700.0)`` for "4k7" and "4.7k"; ``("inductor", "100uH", 0.0001)`` for "100µH". ``None``
    for anything else, a part number included: "555" has no unit and "LM358" is not one.
    A resistor is the one part asked for by a number alone, so "470" is one of 470 ohms
    (``_BARE_OHMS`` says which numbers).

    A unit that is spelled (F, H, Ω, R, ohm) says the kind; a letter alone says it where it
    can only be one -- k and M a resistor, n, p and u a capacitor -- and "m" alone, which is
    milli of anything, says nothing."""
    if _BARE_OHMS.match(text.strip()):
        return "resistor", f"{text.strip()}R", float(text.strip())
    match = _VALUE.match(text.strip())
    if match is None:
        return None
    prefix = match["prefix"].replace("µ", "u").replace("μ", "u")
    unit = (match["unit"] or "").lower()
    tail = match["tail"]
    if tail is not None and not (
        (prefix and not unit) or (not prefix and unit == "r")
    ):
        return None
    if unit in ("f",):
        kind = "capacitor"
    elif unit == "h":
        kind = "inductor"
    elif unit in ("ω", "r") or unit.startswith("ohm") or (not unit and prefix in ("k", "K", "M")):
        kind = "resistor"
    elif not unit and prefix in ("n", "p", "u"):
        kind = "capacitor"
    else:
        return None
    digits = match["num"].replace(",", ".") + ("." + tail if tail else "")
    factors = {"": 1.0, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3,
               "M": 1e6, "G": 1e9}
    number = float(digits) * factors[prefix]
    whole = match["num"].replace(",", ".")
    if kind == "capacitor":
        shown = f"{whole}{prefix}F"
    elif kind == "inductor":
        shown = f"{whole}{prefix}H"
    elif tail:
        shown = f"{whole}{prefix or 'R'}{tail}"
    else:
        shown = f"{whole}{prefix}" if prefix else f"{whole}R"
    return kind, shown, number


@dataclass(frozen=True, slots=True)
class SearchedValue:
    """How much of what a search asks for: "10k resistor" is a resistor, of 10k."""

    #: "resistor", "capacitor" or "inductor" (``typed_value``), "colour", "taper", "volts" or "amps".
    kind: str
    #: As it goes on the part.
    value: str
    #: The search without it, or "" when it was all of it.
    rest: str


#: "3 AA", "4xAAA": cells of 1.5 V in a row.
_CELLS = re.compile(r"(?<!\S)(?P<count>[1-9])\s*[x×]?\s*(?P<size>AAA?)(?!\w)", re.IGNORECASE)
_AMPS = re.compile(r"(?<!\S)\d+(?:[.,]\d+)?\s*(?:mA|A)(?!\w)", re.IGNORECASE)
#: "2 pin", "3-way", "2'li": how many, which a name says with the number alone.
_COUNTED = re.compile(
    r"(?<!\S)(\d+)\s*[-'’]?\s*(?:pins?|ways?|poles?|pinli|yollu|l[iıuü])(?!\w)", re.IGNORECASE
)


#: "1/4W", "0.25 W": what every resistor on a perfboard is, and in the name of none.
_WATTS = re.compile(r"(?<!\S)(?:\d/\d|0?[.,]\d+|\d+)\s*W(?:att)?(?!\w)", re.IGNORECASE)


def _said_simply(text: str) -> str:
    """A search without what a name has another way or not at all: "2 pin" is a 2, and a quarter
    of a watt is not said."""
    return _COUNTED.sub(r"\1", _WATTS.sub(" ", text)).strip()


#: "A100K", "b10k pot", "C1M": how a pot's turn goes, then its ohms, as they are printed on it.
_TAPERED = re.compile(r"(?<!\S)(?P<taper>[ABCW])\s?(?P<ohms>\d+(?:[.,]\d+)?\s?[kKM]\d?)(?!\w)", re.IGNORECASE)
#: The same in words, beside "pot": an audio taper is an A.
_TAPER_WORDS = {"audio": "A", "log": "A", "logarithmic": "A", "logaritmik": "A", "linear": "B", "lineer": "B"}
_POT_WORDS = frozenset({"pot", "pots", "potentiometer", "potansiyometre"})


def _tapered(text: str) -> SearchedValue | None:
    """A pot asked for with its taper: "A100K", "100k audio pot", "log pot" (10k, as pots are)."""
    printed = _TAPERED.search(text)
    if printed is not None:
        ohms = typed_value(printed["ohms"])
        if ohms is not None:
            rest = " ".join((text[: printed.start()] + " " + text[printed.end() :]).split())
            return SearchedValue("taper", printed["taper"].upper() + ohms[1].upper(), rest)
    words = text.split()
    plain = [plain_letters(word).lower() for word in words]
    said = next((_TAPER_WORDS[word] for word in plain if word in _TAPER_WORDS), None)
    if said is None or not _POT_WORDS.intersection(plain):
        return None
    rest = " ".join(word for word, bare in zip(words, plain, strict=True) if bare not in _TAPER_WORDS and bare != "taper")
    left = searched_value(rest)
    if left is not None and left.kind == "resistor":
        return SearchedValue("taper", said + left.value.upper(), left.rest)
    return SearchedValue("taper", said + "10K", rest)


def searched_value(text: str) -> SearchedValue | None:
    """The value in a search, wherever in it it stands: "10k resistor", "kondansatör 100 nF",
    "white LED", "4.5V battery", "3 AA battery", "A100K". None where there is none."""
    whole = typed_value(text)
    if whole is not None:
        return SearchedValue(whole[0], whole[1], "")
    pot = _tapered(text)
    if pot is not None:
        return pot
    words = text.split()
    colour = led_colour(text)
    # An infrared one is a part of its own and not a colour the others are sold in.
    if colour not in (None, "infrared") and any(plain_letters(word).lower() == "led" for word in words):
        told = {part for phrase in LED_COLOUR_WORDS[colour] for part in phrase.split()}
        named = [word for word in words if plain_letters(word).lower() in told]
        rest = " ".join(word for word in words if word not in named)
        return SearchedValue("colour", " ".join((named[0].capitalize(), *named[1:], "LED")), rest)
    for length in (2, 1):
        for at in range(len(words) - length + 1):
            found = typed_value(" ".join(words[at : at + length]))
            if found is not None:
                rest = " ".join(words[:at] + words[at + length :])
                return SearchedValue(found[0], found[1], rest)
    cells = _CELLS.search(text)
    if cells is not None:
        rest = f"{text[: cells.start()]} {cells['size']} {text[cells.end() :]}"
        return SearchedValue("volts", f"{1.5 * int(cells['count']):g}V", " ".join(rest.split()))
    for kind, pattern in (("volts", _VOLTS), ("amps", _AMPS)):
        match = pattern.search(text)
        if match is not None:
            rest = " ".join((text[: match.start()] + " " + text[match.end() :]).split())
            digits = re.sub(r"\s|volt|v|\+", "", match[0], flags=re.IGNORECASE).replace(",", ".")
            value = f"{digits}V" if kind == "volts" else re.sub(r"\s", "", match[0])
            return SearchedValue(kind, value, rest)
    return None


def _one_colour(part: CatalogPart) -> bool:
    return part.category == "led" and part.placed_value == "LED"


def _sold_in(part: CatalogPart, kind: str) -> bool:
    """Whether a part is one of those a value of this kind is asked for with."""
    if kind == "volts":
        return part.category in ("power", "sound")
    if kind == "amps":
        return part.symbol == "fuse"
    if kind == "colour":
        return _one_colour(part)
    if kind == "taper":
        # A trimmer is linear and says so nowhere: a pot with a letter ahead of its ohms is sold with others.
        return part.symbol == "potentiometer" and re.match(r"[ABCW]\d", part.placed_value) is not None
    if kind == "resistor" and part.symbol == "potentiometer":
        return True
    called = plain_letters(" ".join((part.name, *part.aliases))).lower()
    words = (*_KIND_WORDS[kind], "thermistor") if kind == "resistor" else _KIND_WORDS[kind]
    return any(word in called for word in words)


def value_to_place(part: CatalogPart, text: str) -> str:
    """The value a catalog part found by ``text`` is placed with: its own, or the one asked for
    where the part is sold in many -- a pot, a coil, an LED's colour -- or says nothing of what
    it gives, as a battery holder does."""
    asked = searched_value(text)
    own = part.placed_value
    if asked is None or not _sold_in(part, asked.kind) or _takes_value(own, asked.value):
        return own
    if asked.kind == "volts":
        silent = part.category == "power" and _VOLTS.search(own) is None and own != "CR2032"
        return asked.value if silent else own
    if asked.kind == "colour" or asked.kind == "inductor" or part.symbol == "potentiometer":
        return asked.value
    return own


def _takes_value(placed: str, text: str) -> bool:
    """Whether a part's own value IS the value typed, whatever its spelling: a pot placed as
    "B10K" is a 10k, "10k", "10K" and "10 kΩ" all say so, a taper letter ahead of it aside."""
    wanted = typed_value(text)
    if wanted is None:
        return False
    have = typed_value(re.sub(r"^[ABCW](?=\d)", "", placed.strip()))
    return have is not None and have[0] == wanted[0] and abs(have[2] - wanted[2]) <= 1e-9 * max(
        have[2], wanted[2]
    )


def package_fits_value(archetype: str, text: str) -> bool:
    """Whether a package of this archetype is the one that takes the value typed: a 10 uF
    capacitor is a can with a stripe, not a ceramic disc. True for a package of the right
    family when the value is in the range that family is made for."""
    found = typed_value(text)
    if found is None:
        return False
    if found[0] != "capacitor":
        # Not every package a value finds: "220" is in the name of a TO-220.
        return archetype in ("axial-cylinder", "axial-upright")
    bounds = _FAMILY_RANGE.get(archetype)
    return bounds is not None and bounds[0] <= found[2] <= bounds[1]


_ASCII = str.maketrans("öüçşğıÖÜÇŞĞİ", "oucsgiOUCSGI")


def plain_letters(text: str) -> str:
    """Turkish letters as the ASCII a keyboard without them types, and µ as u: "kapasitor"
    finds "kapasitör", "10µF" finds "10uF"."""
    return text.translate(_ASCII).replace("µ", "u").replace("μ", "u")


#: Words for a kind of part that its parts' names and summaries do not say: nothing in a
#: 7805's "Linear regulator, +5 V" says VOLTAGE regulator, which is what is typed.
_CATEGORY_WORDS: dict[str, tuple[str, ...]] = {
    "regulator": ("voltage regulator", "voltaj regülatörü", "gerilim regülatörü"),
    # A push button is a "Tact buton" in Turkish and an "anahtar" to somebody looking for
    # one, which is also the word in a switching transistor's Turkish summary.
    "switch": ("anahtar", "buton", "düğme", "button", "siviç"),
    # What a Turkish beginner types for each kind: "sensör", "röle", "transistör".
    "sensor": ("sensör",),
    "relay": ("röle",),
    "transistor": ("transistör",),
    "mosfet": ("mosfet", "transistör"),
    "diode": ("diyot",),
    "display": ("ekran",),
    "module": ("modül",),
    "connector": ("konnektör", "header"),
    "ic": ("entegre", "chip"),
    "passive": ("pasif",),
    "sound": ("ses", "buzzer"),
    "led": ("led", "diyot"),
    "power": ("güç", "besleme", "güç kaynağı"),
}

#: "5V", "12 V": how much, beside a word for a supply. What a supply gives is not in the name
#: of the jack or the terminal it comes in by, so "12V adapter" is a search for "adapter".
_VOLTS = re.compile(r"(?<!\S)\+?\d+(?:[.,]\d+)?\s*v(?:olt)?(?!\S)", re.IGNORECASE)


def _unspaced(text: str) -> str:
    """The words of a name without what is written between them: "Screw terminal, 2-way" is
    what somebody typing "screw terminal 2" means, and the comma is not theirs to know."""
    return " ".join(re.findall(r"\w+", text))


#: Of those, the ones that say one kind of a category and not all of it: a connector is found
#: by "header", but what is wanted is a pin header before a JST one.
_NOT_THE_KIND = frozenset({"header"})


def _finds(
    part: CatalogPart,
    text: str,
    said: tuple[str, ...],
    fold: Callable[[str], str],
    *,
    starts: bool = False,
) -> bool:
    words = fold(text).split()
    if not words:
        return True
    kind = (part.category, *_CATEGORY_WORDS.get(part.category, ()))
    haystack = fold(" ".join((part.id, part.name, *kind, *part.aliases, *said)))
    squeezed = _squeezed(haystack)
    # Where each word of the haystack begins once it is squeezed, for ``starts``.
    begins: set[int] = set()
    at = 0
    for token in haystack.split():
        begins.add(at)
        at += len(_squeezed(token))
    numbers = {_squeezed(fold(number)) for number in (part.id, part.placed_value)}
    numbers = {number for number in numbers if len(number) >= 4}
    return all(
        _word_finds(word, haystack, squeezed, numbers, begins if starts else None)
        for word in words
    )


def _word_finds(
    word: str, haystack: str, squeezed: str, numbers: set[str], begins: set[int] | None
) -> bool:
    if begins is None:
        if word in haystack:
            return True
    elif re.search(rf"(?<!\w){re.escape(word)}", haystack):
        return True
    plain = _squeezed(word)
    # A word that is all punctuation -- a lone "-" -- says nothing to look for.
    if not plain:
        return True
    if begins is None:
        if plain in squeezed:
            return True
    elif any(squeezed.startswith(plain, index) for index in begins):
        return True
    # An ordering code after a hyphen is the same part: ATtiny85-20PU is an ATtiny85, whose
    # "20" would otherwise read as more of its number.
    ordered = re.split(r"[\W_]+", word.strip("-"), maxsplit=1)[0]
    for form in dict.fromkeys((plain, _MAKER_PREFIX.sub("", plain), ordered)):
        for number in numbers:
            if form.startswith(number) and not form[len(number) : len(number) + 1].isdigit():
                return True
    return False


# ---------------------------------------------------------------------------
# How well a search finds something
# ---------------------------------------------------------------------------

#: Best first. A search ranks what it finds by WHERE it found it, because what somebody
#: typing "resistor" wants is the resistor, not the inductor whose summary says it lies
#: "flat like a resistor" nor the photoresistor whose name has the word inside another:
#:
#: * the name STARTS with what was typed -- "Resistor (axial, 4-hole span)", "LED, 5 mm" --
#:   or what was typed is, or begins, the word for the KIND of thing it is: "button" the push
#:   buttons and not the holder of a button cell, "cap" the capacitors and not a capacitive
#:   touch sensor;
#: * its own name holds what was typed, whole and in a row;
#: * every word starts a word of its name, its kind or one of its aliases ("power" names
#:   "Power in, 2-pin header" and the power category, "switch" the tact switch);
#: * every word is somewhere in those, inside a word ("resistor" in "photoresistor");
#: * every word is only in what it SAYS about itself, its summary ("power" in a
#:   TIP31C's "NPN power, 100 V, 3 A", "led" inside a word of a Turkish summary).
RANK_NAME_STARTS = 0
RANK_NAME_HOLDS = 1
RANK_NAMED = 2
RANK_IN_NAME = 3
RANK_SAID = 4

#: Fewer letters than this do not yet say a kind: "di" is a diode, a display and a disc.
_KIND_LETTERS = 3


def search_rank(
    text: str,
    *,
    names: Sequence[str],
    said: Sequence[str] = (),
    numbers: Iterable[str] = (),
    kinds: Sequence[str] = (),
    fold: Callable[[str], str] = str.lower,
) -> int | None:
    """How well ``text`` finds a thing called ``names`` (its name first, then any other
    name, kind or alias it answers to, in either language; those that say what KIND of thing
    it is in ``kinds`` as well) that says ``said`` about itself
    and carries ``numbers`` (a part number "LM358N" finds), as one of the ``RANK_*``, best
    lowest -- or None when some word of it finds nothing.

    THE ONE RANKING, for a catalog part (``part_rank``) and for a bare package alike, so the
    Parts tree, the package picker and the MCP server's ``list_catalog`` put the same thing
    first for the same words. An empty search finds everything, equally.
    """
    def folded(value: str) -> str:
        return plain_letters(fold(value))

    words = folded(text).split()
    if not words:
        return RANK_NAME_STARTS
    numbered = {_squeezed(folded(number)) for number in numbers}
    numbered = {number for number in numbered if len(number) >= 4}
    typed = " ".join(words)
    if names and folded(names[0]).startswith(typed):
        # "mic" begins "Micro SD" too, and is a word of its own for a microphone.
        cut = len(typed) == _KIND_LETTERS and folded(names[0])[len(typed) :][:1].isalpha()
        return RANK_NAME_HOLDS if cut and not any(folded(kind).startswith(typed) for kind in kinds) else RANK_NAME_STARTS
    bare = _unspaced(typed)
    if names and bare and _unspaced(folded(names[0])).startswith(bare):
        return RANK_NAME_STARTS
    if len(typed) >= _KIND_LETTERS and any(folded(kind).startswith(typed) for kind in kinds):
        return RANK_NAME_STARTS
    called = folded(" ".join(names))
    # A value typed with its unit finds what takes that value: "10uF" a capacitor, "4k7" a
    # resistor, by the word for the kind in what the part is CALLED, never in what it says.
    found = typed_value(text)
    if found is not None:
        kind_words = _KIND_WORDS[found[0]]
        if any(re.search(rf"(?<!\w){word}", called) for word in kind_words):
            return RANK_NAMED
    if _all_found(words, called, numbered, starts=True):
        return RANK_NAMED
    if _all_found(words, called, numbered, starts=False):
        return RANK_IN_NAME
    if _all_found(words, folded(" ".join((*names, *said))), numbered, starts=False):
        return RANK_SAID
    return None


def package_search_rank(
    text: str,
    archetype: str,
    *,
    names: Sequence[str],
    said: Sequence[str] = (),
    fold: Callable[[str], str] = str.lower,
) -> int | None:
    """``search_rank`` for a bare package: its names and the words for its archetype
    (``package_words``), and when the search is a value ("10uF"), the package made for
    that value first -- an electrolytic for 10 uF, a ceramic disc for 100 nF -- so Enter
    on it places the one a builder wants."""
    # Every name, not the first: that is the window's own ("Diyot, DO-35"), and a diode asked
    # about in Turkish was called a resistor.
    kinds = package_words(archetype, " ".join(names))
    # A row of pins is asked for by how many: "pin header 4" is the 1x4.
    counted = tuple(
        plain for name in names if (plain := re.sub(r"\b1\s*[x×]\s*(?=\d)", "", name)) != name
    )
    rank = search_rank(
        text, names=(*names, *counted, *kinds), said=said, kinds=kinds, fold=fold
    )
    if rank is not None and rank > RANK_NAME_STARTS:
        # The same rule as a catalog part's (``part_rank``), ahead of a part that has the
        # words apart: "klemens 2" is the 2-way terminal before a power input on one.
        phrase = _unspaced(plain_letters(fold(text)))
        called = [_unspaced(plain_letters(fold(name))) for name in (*names, *counted)]
        if phrase and any(name.startswith(phrase) for name in called[len(names) :]):
            return RANK_NAME_STARTS
        whole = re.compile(rf"(?<!\w){re.escape(phrase)}(?!\d)")
        if phrase and typed_value(text) is None and any(whole.search(name) for name in called):
            return RANK_NAME_HOLDS
    if rank is None or searched_value(text) is not None:
        asked = searched_value(text)
        if asked is not None and asked.rest:
            made_for = (
                archetype in _FAMILY_RANGE if asked.kind == "capacitor"
                else archetype == "led-round" and "rgb" not in " ".join(names).lower()
                if asked.kind == "colour"
                else archetype in ("axial-cylinder", "axial-upright", "potentiometer")
                and asked.kind in ("resistor", "inductor")
            )
            left = (
                package_search_rank(asked.rest, archetype, names=names, said=said, fold=fold)
                if made_for else None
            )
            # Only what it is CALLED: a diode is in the group headed "resistors and diodes".
            if left is not None and left < RANK_SAID:
                if asked.kind == "colour":
                    return min(left, RANK_NAME_HOLDS)
                fits = package_fits_value(archetype, asked.value)
                return RANK_NAME_STARTS if fits else max(left, RANK_NAMED)
        if rank is None:
            plain = _said_simply(text)
            return None if plain in ("", text.strip()) else package_search_rank(
                plain, archetype, names=names, said=said, fold=fold
            )
    if typed_value(text) is None:
        return rank
    return RANK_NAME_STARTS if package_fits_value(archetype, text) else max(rank, RANK_NAMED)


def word_forms(word: str) -> tuple[str, ...]:
    """A typed word, and how a Turkish one ends before a suffix: "kilit" is "kapı kilidi" in a name,
    "dolap" a "dolabı", "ışık" an "ışığı"."""
    softer = {"k": "g", "t": "d", "p": "b"}.get(word[-1:])
    return (word, word[:-1] + softer) if softer and len(word) > _KIND_LETTERS else (word,)


def _all_found(words: Sequence[str], haystack: str, numbers: set[str], *, starts: bool) -> bool:
    squeezed = _squeezed(haystack)
    begins: set[int] = set()
    at = 0
    for token in haystack.split():
        begins.add(at)
        at += len(_squeezed(token))
    return all(
        any(_word_finds(form, haystack, squeezed, numbers, begins if starts else None) for form in word_forms(word))
        for word in words
    )


def part_rank(
    part: CatalogPart,
    text: str,
    *,
    names: Sequence[str] = (),
    said: Sequence[str] = (),
    fold: Callable[[str], str] = str.lower,
) -> int | None:
    """``search_rank`` for a catalog part: its name first, then its id, its kind and the
    words for it (``_CATEGORY_WORDS``), its aliases and any ``names`` the caller adds -- the
    window adds the name in its own language FIRST, so "direnç" starts "Direnç ..." -- and
    as what it says, its summary and any ``said`` (the summary in the window's language)."""
    kind = (part.category, *_CATEGORY_WORDS.get(part.category, ()))
    if part.footprint_id.startswith("sw-tactile-"):
        # Of the switches, the ones a push button is: as the bare package is found by it.
        kind += package_words("tactile-switch")
    rank = search_rank(
        text,
        names=(*names, part.name, part.id, *kind, *part.aliases),
        said=(part.summary, *said),
        numbers=(part.id, part.placed_value),
        kinds=tuple(word for word in kind if word not in _NOT_THE_KIND),
        fold=fold,
    )
    if rank is None and part.category == "power":
        # What is left once the voltage is out of it, behind whatever has the voltage in its
        # name: "9v battery" is the 9 V clip, and never the answer to "5v power".
        asked = _VOLTS.sub(" ", text)
        if asked.strip() and asked != text and not _VOLTS.search(part.placed_value):
            left = part_rank(part, asked, names=names, said=said, fold=fold)
            return None if left is None else RANK_SAID
    wanted = searched_value(text)
    if wanted is not None and wanted.kind == "taper" and not wanted.rest and _sold_in(part, "taper"):
        return RANK_NAMED
    if wanted is not None and wanted.kind == "colour":
        own = led_colour(part.placed_value)
        if own is not None and own != led_colour(wanted.value):
            # "red led" is written in "infrared LED", which gives no light anybody sees.
            return None
    if wanted is not None and wanted.rest and _sold_in(part, wanted.kind) and (
        rank is None or wanted.kind == "colour"
    ) and not (wanted.kind == "volts" and _VOLTS.search(part.placed_value)):
        left = part_rank(part, wanted.rest, names=names, said=said, fold=fold)
        if left is not None:
            sharp = wanted.kind == "colour" or _takes_value(part.placed_value, wanted.value)
            return min(left, RANK_NAME_HOLDS) if sharp else left
    if rank is None and (plain := _said_simply(text)) not in ("", text.strip()):
        return part_rank(part, plain, names=names, said=said, fold=fold)
    if rank in (RANK_NAME_HOLDS, RANK_NAMED) and not part.footprint_id.startswith("hdr-") and plain_letters(
        fold(text)
    ).strip() in {plain_letters(fold(alias)) for alias in part.aliases}:
        # "light sensor" is another name of the photoresistor: as good as having it in its own. A
        # whole word this short -- "mic", "ldr" -- is that and not the beginning of another.
        return RANK_NAME_STARTS if len(text.strip()) == _KIND_LETTERS else RANK_NAME_HOLDS
    if (rank is None or rank > RANK_NAMED) and _takes_value(part.placed_value, text):
        return RANK_NAMED
    # A part whose own name holds what was typed, whole and in a row ("soil moisture" in
    # "SparkFun soil moisture sensor"), is found before a generic board that merely lists the
    # words among its aliases: the exact name is the part a builder means.
    if rank == RANK_NAMED:
        phrase = plain_letters(fold(text)).split()
        called = plain_letters(fold(" ".join((*names[:1], part.name))))
        if phrase and re.search(rf"(?<!\w){r'\s+'.join(map(re.escape, phrase))}", called):
            return RANK_NAME_HOLDS
    return rank


def search_catalog(text: str = "", category: CatalogCategory | None = None) -> list[CatalogPart]:
    """Parts every word of ``text`` finds, best first by ``part_rank``, each rank in catalog
    order."""
    ranked = [
        (rank, index, part)
        for index, part in enumerate(CATALOG)
        if (category is None or part.category == category)
        and (rank := part_rank(part, text)) is not None
    ]
    return [part for _rank, _index, part in sorted(ranked, key=lambda found: found[:2])]
