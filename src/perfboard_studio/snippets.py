"""Reusable circuit blocks (snippets): built-in subcircuits and user-saved templates.

Pure and deterministic: built-in snippets derive their pinouts and footprints directly from
``catalog.py`` and ``footprints.py``, so inserting one places ordinary ``SchematicPart``s
and ``Net``s — nothing in a saved ``.perf`` file ever refers back to this module.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal, cast

from .catalog import catalog_part, free_reference, plain_letters, word_forms
from .commands import (
    AddNetPayload,
    AddPartPayload,
    ConnectPinsPayload,
    InsertSnippetPayload,
)
from .model import (
    NetClass,
    NetNode,
    PartSymbol,
    PerfDocument,
    PinNames,
    PinRoles,
    Point2,
    Rotation,
)
from .system import circuit_parts, references_in_use

#: What somebody looks for a circuit under, in the order the lists show it. "piece" is what goes
#: into a bigger circuit and does nothing alone.
SnippetCategory = Literal["light", "motor", "measuring", "house", "display", "guitar", "power", "piece", "custom"]

SNIPPET_CATEGORY_ORDER: tuple[SnippetCategory, ...] = (
    "light",
    "motor",
    "measuring",
    "house",
    "display",
    "guitar",
    "power",
    "piece",
    "custom",
)

#: What a block saved before 0.34 can still be under.
_CATEGORY_BEFORE: Mapping[str, SnippetCategory] = {
    "driver": "piece", "timing": "piece", "interface": "piece", "input": "piece", "indicator": "light"}


_ORIGIN = Point2(0.0, 0.0)


@dataclass(frozen=True, slots=True)
class SnippetPart:
    """One part inside a circuit block, with a local reference such as ``U1`` or ``R1``."""

    local_ref: str
    footprint_id: str
    value: str
    pin_names: PinNames = ()
    pin_roles: PinRoles = ()
    symbol: PartSymbol | None = None
    sheet_offset: Point2 = _ORIGIN
    rotation: Rotation = 0


@dataclass(frozen=True, slots=True)
class SnippetNet:
    """One net inside a circuit block.

    When ``merge_by_name`` is True (power/ground rails and shared buses like ``SDA``/``SCL``),
    inserting the snippet merges these pins into an existing net of the same name
    (case-insensitive) if one is already present in the document.
    """

    name: str
    net_class: NetClass
    nodes: tuple[tuple[str, str], ...]
    current_a: float | None = None
    voltage_v: float | None = None
    merge_by_name: bool = False


@dataclass(frozen=True, slots=True)
class CircuitSnippet:
    id: str
    name: str
    category: str
    summary: str
    parts: tuple[SnippetPart, ...]
    nets: tuple[SnippetNet, ...]
    user: bool = False
    tags: tuple[str, ...] = ()


#: What somebody looking for one of the ready circuits types, that neither its name nor its summary
#: says: Turkish, as the English words are its tags.
_ALSO_FOUND_BY: Mapping[str, str] = {
    # A button pressed is a "buton" in the app's own Turkish, and a "düğme" to as many.
    "button-lamp": "düğme",
    "debounced-button": "düğme",
    "traffic-light": "düğme",
    "dice": "oyun şans rastgele düğme",
    "reaction-game": "eğlence hız düğme",
    "mp3-player": "müzik şarkı ses müzik çalar düğme",
    "doorbell": "ses melodi müzik düğme",
    "door-opener": "otomat elektrikli kilit apartman düğme",
    "door-alarm": "ses siren hırsız güvenlik",
    "distance-alarm": "ses uzaklık",
    "parking-sensor": "garaj araba uzaklık",
    "card-gate": "garaj bariyer turnike geçiş",
    "keypad-lock": "şifre parola kasa güvenlik",
    "remote-lamp": "uzaktan kumanda televizyon kızılötesi",
    "motion-light": "koridor merdiven hareket sensörü",
    "dark-lamp": "sokak lambası fotosel",
    "night-light": "çocuk odası",
    "tank-filler": "su seviyesi hidrofor kuyu",
    "plant-watering": "saksı çiçek bahçe toprak su",
    "warm-fan": "soğutma vantilatör sera dolap havalandırma serinletme",
    "feel-ahead": "baston görme engelli titreşim uzaklık",
    "thermostat": "kombi ısıtıcı klima oda",
    "thermometer": "hava durumu oda sensör",
    "temperature-logger": "veri kayıt sera hafıza kartı",
    "desk-clock": "takvim masa saati tarih düğme",
    "four-digits": "kronometre sayaç düğme",
    "scrolling-text": "tabela pano reklam mesaj led ekran",
    "oven-thermometer": "fırın ocak sıcaklık termokupl derece ısı",
    "power-meter": "ampermetre wattmetre voltaj",
    "pulse-meter": "sağlık spor",
    "led-dimmer": "kısma parlaklık",
    "motor-speed": "hız pervane",
    "two-motors": "robot araba tekerlek",
    "robot-car": "araba otonom",
    "robot-arm": "robot kol eklem tutucu",
    "phone-robot": "araba uzaktan kumandalı mobil uygulama",
    "phone-lamp": "akıllı ev uzaktan mobil uygulama",
    "phone-relays": "akıllı ev uzaktan mobil uygulama otomasyon",
    "stepper-a4988": "step motor cnc",
    "rainbow-strip": "şerit led gökkuşağı renkli dekor",
    "level-bar": "gösterge ibre ölçek düğme ses seviyesi",
    "clap-light-555": "alkış alkışla yanan lamba ses mikrofon programsız",
    "counting-digit": "sayıcı sayaç rakam 7 segment programsız sayan saniye",
    "transistor-flasher": "flaşör çakar yanıp sönen sırayla programsız flip flop",
    "level-meter-lm3914": "gösterge ibre ölçek düğme ses seviyesi programsız",
    "running-lights": "kara şimşek animasyon düğme",
    "li-ion-5v": "powerbank taşınabilir",
    "ac-5v": "adaptör",
    "ne555-astable": "zamanlayıcı flaşör",
    "guitar-booster": "gitar pedal efekt yükseltici ses programsız",
    "guitar-distortion": "gitar pedal efekt bozucu ses programsız",
}
#: A word this short is in the middle of too many others: "su" of "transistorsuz", "ses" of "process".
_SHORT_WORD = 3


def _says(words: str, word: str) -> bool:
    if len(word) <= _SHORT_WORD and word.isascii() and word.isalpha():
        return re.search(rf"(?<![a-z0-9]){word}", words) is not None
    return any(form in words for form in word_forms(word))


def block_found(block: CircuitSnippet, text: str, said: Sequence[str] = ()) -> bool:
    """Whether every word of ``text`` is in what the block is called, does or is tagged with, or in
    ``said``, the same in the reader's language; with or without the Turkish letters."""
    def folded(value: str) -> str:
        return plain_letters(value.replace("İ", "i").lower())

    also = "" if block.user or not block.tags else _ALSO_FOUND_BY.get(block.id, "")
    words = folded(" ".join((block.name, block.summary, block.category, *block.tags, also, *said)))
    return all(_says(words, word) for word in folded(text).split())


def called_and_made_of(name: str) -> tuple[str, str]:
    """A block's name without its brackets, and what is in them: "Thermostat" and "DHT22 + LCD"."""
    found = re.fullmatch(r"(.+?) ?[(（]([^()（）]+)[)）]", name)
    return (found[1], found[2]) if found else (name, "")


def block_rank(block: CircuitSnippet, text: str, said: str = "") -> tuple[bool, int, bool]:
    """Where a search for ``text`` shows the block: 0 with every word in what it is called, or in
    ``said``, its name in the reader's language; 1 with one in the brackets, among what it is made
    of; and 2 with one somewhere else. Of two alike, the one that says it letter for letter is
    first. Before all that, a short word is one that is there whole: "su" is water, and only then
    the beginning of a "sürücü" or a "supply"."""
    bare = replace(block, summary="", category="", tags=())
    if block_found(replace(bare, name=called_and_made_of(block.name)[0]), text, (called_and_made_of(said)[0],)):
        rank = 0
    else:
        rank = 1 if block_found(bare, text, (said,)) else 2
    words = " ".join((block.name, *block.tags, _ALSO_FOUND_BY.get(block.id, ""), said)).replace("İ", "i").lower()
    typed = text.replace("İ", "i").lower().split()
    whole = set(re.findall(r"\w+", words))
    begun = any(len(word) <= _SHORT_WORD and word.isalpha() and word not in whole for word in typed)
    return begun, rank, not all(word in words for word in typed)


_REF_PREFIX = re.compile(r"^([A-Za-z]+)")


def _ref_prefix(ref: str) -> str:
    match = _REF_PREFIX.match(ref.strip())
    return match.group(1).upper() if match else "U"


def _cat_part(
    local_ref: str,
    catalog_id: str,
    *,
    value: str | None = None,
    offset: Point2 = _ORIGIN,
) -> SnippetPart:
    part = catalog_part(catalog_id)
    if part is None:
        raise KeyError(f"Unknown catalog part for snippet: {catalog_id}")
    return SnippetPart(
        local_ref=local_ref,
        footprint_id=part.footprint_id,
        value=value if value is not None else part.placed_value,
        pin_names=part.pin_names,
        pin_roles=part.pin_roles,
        symbol=part.symbol,
        sheet_offset=offset,
    )


def _passive(
    local_ref: str,
    footprint_id: str,
    value: str,
    *,
    pin_names: PinNames = (),
    symbol: PartSymbol | None = None,
    offset: Point2 = _ORIGIN,
) -> SnippetPart:
    return SnippetPart(
        local_ref=local_ref,
        footprint_id=footprint_id,
        value=value,
        pin_names=pin_names,
        symbol=symbol,
        sheet_offset=offset,
    )


def _build_builtin_snippets() -> tuple[CircuitSnippet, ...]:
    return (
        CircuitSnippet(
            id="reg-7805",
            name="7805 5V Linear Regulator",
            category="power",
            summary="Fixed +5V regulated supply with input/output bulk and 100nF bypass capacitors.",
            tags=("5v", "regulator", "linear", "power"),
            parts=(
                _cat_part("U1", "7805"),
                _passive("C1", "c-elec-d6.3-p2", "100uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C2", "c-disc-p2", "100nF"),
                _passive("C3", "c-elec-d6.3-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                SnippetNet("VIN", "power", (("U1", "1"), ("C1", "1")), merge_by_name=True),
                SnippetNet("+5V", "power", (("U1", "3"), ("C2", "1"), ("C3", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "2"), ("C1", "2"), ("C2", "2"), ("C3", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="ac-5v",
            name="5 V Supply from a Transformer (DB107 + 7805)",
            category="power",
            summary="A 9 V AC transformer or adapter on the terminal becomes a steady 5 V, with an LED that says it "
                    "is on. Only the low voltage side comes onto the board, never mains.",
            tags=("ac", "transformer", "bridge", "rectifier", "5v", "supply", "power"),
            parts=(
                _passive("J1", "screw-terminal-2", "9V AC", pin_names=(("1", "AC1"), ("2", "AC2"))),
                _cat_part("D1", "db107"),
                _passive("C1", "c-elec-d10-p3", "1000uF 25V", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C2", "c-disc-p2", "100nF"),
                _cat_part("U1", "7805"),
                _passive("C3", "c-elec-d5-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("R1", "r-axial-4", "330"),
                _cat_part("D2", "led-5mm", value="green"),
            ),
            nets=(
                SnippetNet("AC1", "signal", (("J1", "1"), ("D1", "4"))),
                SnippetNet("AC2", "signal", (("J1", "2"), ("D1", "3"))),
                SnippetNet("VIN", "power", (("D1", "1"), ("C1", "1"), ("C2", "1"), ("U1", "1")), merge_by_name=True),
                SnippetNet("+5V", "power", (("U1", "3"), ("C3", "1"), ("R1", "1")), merge_by_name=True),
                SnippetNet("LED_A", "signal", (("R1", "2"), ("D2", "1"))),
                SnippetNet("GND", "ground", (("D1", "2"), ("C1", "2"), ("C2", "2"), ("U1", "2"), ("C3", "2"),
                                            ("D2", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="reg-lm317",
            name="LM317 Adjustable Regulator",
            category="power",
            summary="An LM317 with a 240Ω resistor and a 2kΩ trimmer that sets what comes out: 1.25 V to about 10 V from 12 V in.",
            tags=("adjustable", "regulator", "linear", "power"),
            parts=(
                _cat_part("U1", "lm317t"),
                _passive("R1", "r-axial-4", "240"),
                # 10k would ask for 27 V in the middle of its travel, with all of the use in the first sixth.
                _passive("RV1", "pot-3", "2k"),
                _passive("C1", "c-disc-p2", "100nF"),
                _passive("C2", "c-elec-d6.3-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                SnippetNet("VIN", "power", (("U1", "3"), ("C1", "1")), voltage_v=12.0, merge_by_name=True),
                SnippetNet("VOUT", "power", (("U1", "2"), ("R1", "1"), ("C2", "1")), merge_by_name=True),
                SnippetNet("ADJ", "signal", (("U1", "1"), ("R1", "2"), ("RV1", "3"), ("RV1", "2"))),
                SnippetNet("GND", "ground", (("RV1", "1"), ("C1", "2"), ("C2", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="li-ion-5v",
            name="Rechargeable 5 V Supply (18650 + TP4056 + MT3608)",
            category="power",
            summary="One lithium cell with its charger, an on/off switch and a step-up module that makes 5 V. "
                    "Charge it over the charger's own USB socket.",
            tags=("battery", "18650", "li-ion", "charger", "portable", "5v", "power"),
            parts=(
                _cat_part("BT1", "battery-18650-holder"),
                _cat_part("U1", "tp4056-module"),
                _cat_part("SW1", "ss-12d00"),
                _cat_part("U2", "mt3608-boost"),
            ),
            nets=(
                SnippetNet("CELL+", "power", (("BT1", "1"), ("U1", "5"))),
                SnippetNet("CELL-", "ground", (("BT1", "2"), ("U1", "6"))),
                SnippetNet("OUT+", "power", (("U1", "3"), ("SW1", "2")), voltage_v=3.7),
                SnippetNet("SWITCHED", "power", (("SW1", "1"), ("U2", "1")), voltage_v=3.7),
                SnippetNet("+5V", "power", (("U2", "3"),), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "4"), ("U2", "2"), ("U2", "4")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="reg-mcp1700",
            name="MCP1700 3.3 V Regulator",
            category="power",
            summary="3.3 V at up to 250 mA from 5 V or one lithium cell, with the 1uF capacitors its "
                    "datasheet asks for.",
            tags=("3v3", "3.3v", "regulator", "ldo", "power"),
            parts=(
                _cat_part("U1", "mcp1700-3302"),
                _passive("C1", "c-disc-p2", "1uF"),
                _passive("C2", "c-disc-p2", "1uF"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "2"), ("C1", "1")), merge_by_name=True),
                SnippetNet("+3V3", "power", (("U1", "3"), ("C2", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "1"), ("C1", "2"), ("C2", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="rev-polarity-pfet",
            name="P-MOSFET Reverse-Polarity Protection",
            category="power",
            summary="Low-drop high-side reverse-polarity switch using an IRF9540N (drain=VIN, source=VPROT).",
            tags=("mosfet", "protection", "reverse-polarity", "power"),
            parts=(
                _cat_part("Q1", "irf9540n"),
                _passive("R1", "r-axial-4", "100k"),
            ),
            nets=(
                SnippetNet("VIN", "power", (("Q1", "2"),), merge_by_name=True),
                SnippetNet("VPROT", "power", (("Q1", "3"),), merge_by_name=True),
                SnippetNet("GATE", "signal", (("Q1", "1"), ("R1", "1"))),
                SnippetNet("GND", "ground", (("R1", "2"),), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="npn-relay-driver",
            name="NPN Relay Driver (BC547 + 1N4148)",
            category="piece",
            summary="Low-side NPN transistor driving an SPDT relay coil with base resistor and flyback diode.",
            tags=("npn", "relay", "flyback", "driver"),
            parts=(
                _cat_part("Q1", "bc547"),
                _passive("R1", "r-axial-4", "1k"),
                _passive("R2", "r-axial-4", "10k"),
                _cat_part("D1", "1n4148"),
                _cat_part("K1", "srd-05vdc-sl-c"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("K1", "5"), ("D1", "1")), merge_by_name=True),
                SnippetNet("COIL_LOW", "signal", (("K1", "2"), ("D1", "2"), ("Q1", "1"))),
                SnippetNet("BASE", "signal", (("Q1", "2"), ("R1", "2"), ("R2", "1"))),
                SnippetNet("TRIG", "signal", (("R1", "1"),)),
                SnippetNet("GND", "ground", (("Q1", "3"), ("R2", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="mosfet-lowside",
            name="Logic N-MOSFET Low-Side Load Driver",
            category="piece",
            summary="Logic-level IRLZ44N load switch with 100Ω gate resistor, 10kΩ pulldown, and 1N4007 flyback.",
            tags=("mosfet", "low-side", "load", "driver", "motor", "fan", "pump", "solenoid", "valve", "lock"),
            parts=(
                _cat_part("Q1", "irlz44n"),
                _passive("R1", "r-axial-4", "100"),
                _passive("R2", "r-axial-4", "10k"),
                _cat_part("D1", "1n4007"),
            ),
            nets=(
                SnippetNet("+12V", "power", (("D1", "1"),), merge_by_name=True),
                SnippetNet("LOAD_LOW", "signal", (("Q1", "2"), ("D1", "2"))),
                SnippetNet("GATE", "signal", (("Q1", "1"), ("R1", "2"), ("R2", "1"))),
                SnippetNet("CTRL", "signal", (("R1", "1"),)),
                SnippetNet("GND", "ground", (("Q1", "3"), ("R2", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="stepper-a4988",
            name="Stepper Motor Driver (A4988)",
            category="motor",
            summary="A4988 board with the 100uF its motor supply needs beside it, SLEEP and RESET joined, and a "
                    "pin header for the motor's four wires. Set its current limit before the motor is connected.",
            tags=("stepper", "motor", "nema17", "a4988", "step", "dir", "driver"),
            parts=(
                _cat_part("U1", "pololu-a4988"),
                _passive("C1", "c-elec-d6.3-p2", "100uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("J1", "hdr-1x4", "MOTOR", pin_names=(("1", "2B"), ("2", "2A"), ("3", "1A"), ("4", "1B"))),
            ),
            nets=(
                SnippetNet("+12V", "power", (("U1", "2"), ("C1", "1")), merge_by_name=True),
                SnippetNet("+5V", "power", (("U1", "14"),), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "4"), ("U1", "16"), ("C1", "2")), merge_by_name=True),
                SnippetNet("AWAKE", "signal", (("U1", "9"), ("U1", "11"))),
                SnippetNet("MOTOR_2B", "signal", (("U1", "6"), ("J1", "1"))),
                SnippetNet("MOTOR_2A", "signal", (("U1", "8"), ("J1", "2"))),
                SnippetNet("MOTOR_1A", "signal", (("U1", "10"), ("J1", "3"))),
                SnippetNet("MOTOR_1B", "signal", (("U1", "12"), ("J1", "4"))),
            ),
        ),
        CircuitSnippet(
            id="two-motors",
            name="Two DC Motors (DRV8833)",
            category="motor",
            summary="DRV8833 board with two small motors, each turned either way and at its own speed, and the 100uF "
                    "their supply wants beside it. The motors run from a lithium cell, not from the controller.",
            tags=("motor", "robot", "car", "drv8833", "h-bridge", "dc", "driver"),
            parts=(
                _cat_part("U1", "pololu-drv8833"),
                _passive("C1", "c-elec-d6.3-p2", "100uF", pin_names=(("1", "+"), ("2", "-"))),
                _cat_part("M1", "dc-motor-130"),
                _cat_part("M2", "dc-motor-130"),
            ),
            nets=(
                SnippetNet("+3V7", "power", (("U1", "4"), ("C1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "1"), ("U1", "2"), ("C1", "2")), merge_by_name=True),
                SnippetNet("MOTOR_A1", "signal", (("U1", "12"), ("M1", "1"))),
                SnippetNet("MOTOR_A2", "signal", (("U1", "10"), ("M1", "2"))),
                SnippetNet("MOTOR_B1", "signal", (("U1", "6"), ("M2", "1"))),
                SnippetNet("MOTOR_B2", "signal", (("U1", "8"), ("M2", "2"))),
            ),
        ),
        CircuitSnippet(
            id="robot-car",
            name="Robot that Turns Away (HC-SR04 + DRV8833)",
            category="motor",
            summary="A two-wheeled robot that drives on until its distance sensor sees something in the way, then backs "
                    "off and turns. Its two motors run from a lithium cell, not from the controller.",
            tags=("robot", "car", "motor", "obstacle", "ultrasonic", "distance", "hc-sr04", "drv8833", "h-bridge"),
            parts=(
                _cat_part("U1", "hc-sr04"),
                _cat_part("U2", "pololu-drv8833"),
                _passive("C1", "c-elec-d6.3-p2", "100uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C2", "c-disc-p2", "100nF"),
                _cat_part("M1", "dc-motor-130"),
                _cat_part("M2", "dc-motor-130"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "1"), ("C2", "1")), merge_by_name=True),
                SnippetNet("+3V7", "power", (("U2", "4"), ("C1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "4"), ("C2", "2"), ("U2", "1"), ("U2", "2"), ("C1", "2")),
                           merge_by_name=True),
                SnippetNet("MOTOR_A1", "signal", (("U2", "12"), ("M1", "1"))),
                SnippetNet("MOTOR_A2", "signal", (("U2", "10"), ("M1", "2"))),
                SnippetNet("MOTOR_B1", "signal", (("U2", "6"), ("M2", "1"))),
                SnippetNet("MOTOR_B2", "signal", (("U2", "8"), ("M2", "2"))),
            ),
        ),
        CircuitSnippet(
            id="phone-robot",
            name="Robot Driven from a Phone (HC-05 + DRV8833)",
            category="motor",
            summary="A two-wheeled robot driven from an Android phone over an HC-05 Bluetooth module, and it stops by "
                    "itself where the phone is out of reach. An iPhone cannot connect to an HC-05. Its two motors run "
                    "from a lithium cell, not from the controller.",
            tags=("bluetooth", "phone", "android", "app", "wireless", "robot", "car", "motor", "drv8833", "h-bridge", "hc-06"),
            parts=(
                _cat_part("J1", "hc-05"),
                _cat_part("U1", "pololu-drv8833"),
                _passive("C1", "c-elec-d6.3-p2", "100uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C2", "c-disc-p2", "100nF"),
                _cat_part("M1", "dc-motor-130"),
                _cat_part("M2", "dc-motor-130"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "5"), ("C2", "1")), merge_by_name=True),
                SnippetNet("+3V7", "power", (("U1", "4"), ("C1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "4"), ("C2", "2"), ("U1", "1"), ("U1", "2"), ("C1", "2")),
                           merge_by_name=True),
                SnippetNet("MOTOR_A1", "signal", (("U1", "12"), ("M1", "1"))),
                SnippetNet("MOTOR_A2", "signal", (("U1", "10"), ("M1", "2"))),
                SnippetNet("MOTOR_B1", "signal", (("U1", "6"), ("M2", "1"))),
                SnippetNet("MOTOR_B2", "signal", (("U1", "8"), ("M2", "2"))),
            ),
        ),
        CircuitSnippet(
            id="mp3-player",
            name="MP3 Player (DFPlayer + speaker)",
            category="display",
            summary="DFPlayer Mini with a loudspeaker across its two speaker pins. It plays the MP3 files of a "
                    "micro SD card when a controller tells it to over its RX and TX.",
            tags=("mp3", "music", "sound", "speaker", "dfplayer", "audio"),
            parts=(
                _cat_part("U1", "dfplayer-mini"),
                _cat_part("LS1", "speaker-40mm"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "1"),), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "13"), ("U1", "14")), merge_by_name=True),
                SnippetNet("SPK1", "signal", (("U1", "15"), ("LS1", "1"))),
                SnippetNet("SPK2", "signal", (("U1", "11"), ("LS1", "2"))),
            ),
        ),
        CircuitSnippet(
            id="ne555-astable",
            name="NE555 Astable Oscillator",
            category="piece",
            summary="Classic 555 square-wave timer with timing resistors, 10uF timing cap, and 10nF control bypass.",
            tags=("555", "timer", "oscillator", "pwm"),
            parts=(
                _cat_part("U1", "ne555"),
                _passive("R1", "r-axial-4", "1k"),
                _passive("R2", "r-axial-4", "10k"),
                _passive("C1", "c-elec-d5-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C2", "c-disc-p2", "10nF"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "8"), ("U1", "4"), ("R1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "1"), ("C1", "2"), ("C2", "2")), merge_by_name=True),
                SnippetNet("DIS", "signal", (("U1", "7"), ("R1", "2"), ("R2", "1"))),
                SnippetNet("THR", "signal", (("U1", "6"), ("U1", "2"), ("R2", "2"), ("C1", "1"))),
                SnippetNet("CTRL", "signal", (("U1", "5"), ("C2", "1"))),
                SnippetNet("OUT", "signal", (("U1", "3"),)),
            ),
        ),
        CircuitSnippet(
            id="i2c-pullups",
            name="I2C Bus Pull-Up Resistors (4.7k)",
            category="piece",
            summary="Dual 4.7kΩ pull-up resistors for SDA and SCL to +3V3.",
            tags=("i2c", "sda", "scl", "pull-up"),
            parts=(
                _passive("R1", "r-axial-4", "4k7"),
                _passive("R2", "r-axial-4", "4k7"),
            ),
            nets=(
                SnippetNet("+3V3", "power", (("R1", "1"), ("R2", "1")), merge_by_name=True),
                SnippetNet("SDA", "signal", (("R1", "2"),), merge_by_name=True),
                SnippetNet("SCL", "signal", (("R2", "2"),), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="debounced-button",
            name="RC Debounced Push Button",
            category="piece",
            summary="6×6mm tactile button with 10kΩ pull-up, 1kΩ series resistor, and 100nF debounce capacitor.",
            tags=("button", "debounce", "rc", "input"),
            parts=(
                _cat_part("SW1", "tact-6x6"),
                _passive("R1", "r-axial-4", "10k"),
                _passive("R2", "r-axial-4", "1k"),
                _passive("C1", "c-disc-p2", "100nF"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("R1", "1"),), merge_by_name=True),
                SnippetNet("SW_RAW", "signal", (("SW1", "1"), ("R1", "2"), ("R2", "1"))),
                SnippetNet("BTN_OUT", "signal", (("R2", "2"), ("C1", "1"))),
                SnippetNet("GND", "ground", (("SW1", "2"), ("C1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="thermometer",
            name="Thermometer with a Display (DHT22 + OLED)",
            category="measuring",
            summary="DHT22 temperature and humidity sensor with its 4.7k pull-up, and a 128x64 OLED display to show "
                    "what it reads. A controller asks the sensor and writes to the display over I2C.",
            tags=("temperature", "humidity", "weather", "thermometer", "dht22", "oled", "display", "sensor"),
            parts=(
                _cat_part("U1", "dht22"),
                _cat_part("U2", "ssd1306-i2c-gnd-vcc"),
                _passive("R1", "r-axial-4", "4.7k"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "1"), ("U2", "2"), ("R1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "4"), ("U2", "1")), merge_by_name=True),
                SnippetNet("DHT_DATA", "signal", (("U1", "2"), ("R1", "2"))),
            ),
        ),
        CircuitSnippet(
            id="oven-thermometer",
            name="Oven Thermometer (MAX6675 + OLED)",
            category="measuring",
            summary="A K-type thermocouple on its MAX6675 module and a small display: the heat of an oven, a kiln or a "
                    "hot plate, up to 1023 °C.",
            tags=("temperature", "thermometer", "thermocouple", "oven", "kiln", "heat", "hot", "max6675", "k-type", "oled",
                  "display", "sensor"),
            parts=(
                _cat_part("J1", "max6675-module"),
                _cat_part("U1", "ssd1306-i2c-gnd-vcc"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "2"), ("U1", "2")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "1"), ("U1", "1")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="power-meter",
            name="Power Meter (INA219 + OLED)",
            category="measuring",
            summary="An INA219 between a battery or an adapter and what it feeds, and a small display for how many volts "
                    "there are and how many amperes go through: up to 26 V and 3.2 A.",
            tags=("power", "current", "voltage", "voltmeter", "ammeter", "battery", "meter", "measure", "ina219", "oled",
                  "display", "sensor"),
            parts=(
                _cat_part("U1", "adafruit-ina219"),
                _cat_part("U2", "ssd1306-i2c-gnd-vcc"),
                _passive("J1", "screw-terminal-2", "12V in", pin_names=(("1", "+"), ("2", "-"))),
                _passive("J2", "screw-terminal-2", "Load", pin_names=(("1", "OUT"), ("2", "GND"))),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "1"), ("U2", "2")), merge_by_name=True),
                SnippetNet("METER_IN", "signal", (("J1", "1"), ("U1", "6"))),
                SnippetNet("METER_OUT", "signal", (("U1", "5"), ("J2", "1"))),
                SnippetNet("GND", "ground", (("J1", "2"), ("J2", "2"), ("U1", "2"), ("U2", "1")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="pulse-meter",
            name="Pulse Meter (MAX30105 + OLED)",
            category="measuring",
            summary="A pulse sensor to lay a finger on and a small display: it draws each heartbeat as it comes and "
                    "says how many there are in a minute. To play and learn with, not for medical use.",
            tags=("pulse", "heart", "heartbeat", "heart rate", "bpm", "health", "max30102", "max30105", "oled", "display",
                  "sensor"),
            parts=(
                _cat_part("J1", "sparkfun-max30105"),
                _cat_part("U1", "ssd1306-i2c-gnd-vcc"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "3"), ("U1", "2")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "4"), ("U1", "1")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="distance-alarm",
            name="Distance Alarm (HC-SR04 + buzzer)",
            category="measuring",
            summary="HC-SR04 ultrasonic distance sensor and a 5 V buzzer switched by a BC547, so that a controller "
                    "can sound it when something comes near. The buzzer's own current never goes through a pin.",
            tags=("distance", "ultrasonic", "parking", "alarm", "hc-sr04", "buzzer", "robot", "sensor"),
            parts=(
                _cat_part("U1", "hc-sr04"),
                _cat_part("BZ1", "buzzer-active-12mm"),
                _cat_part("Q1", "bc547"),
                _passive("R1", "r-axial-4", "1k"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "1"), ("BZ1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "4"), ("Q1", "3")), merge_by_name=True),
                SnippetNet("BUZZER_LOW", "signal", (("BZ1", "2"), ("Q1", "1"))),
                SnippetNet("BASE", "signal", (("Q1", "2"), ("R1", "2"))),
                SnippetNet("BUZZER_ON", "signal", (("R1", "1"),)),
            ),
        ),
        CircuitSnippet(
            id="feel-ahead",
            name="Cane that Feels Ahead (HC-SR04 + vibration motor)",
            category="measuring",
            summary="An HC-SR04 that measures what is ahead and a coin motor that shakes faster the nearer it is, "
                    "switched by an IRLZ44N: a distance alarm for the hand instead of the ear.",
            tags=("distance", "ultrasonic", "cane", "blind", "vibration", "haptic", "alarm", "hc-sr04", "sensor", "wearable"),
            parts=(
                _cat_part("U1", "hc-sr04"),
                _cat_part("M1", "vibration-motor"),
                # The motor is made for 3 V.
                _passive("R1", "r-axial-4", "22"),
                _cat_part("D1", "1n4007"),
                _cat_part("Q1", "irlz44n"),
                _passive("R2", "r-axial-4", "100"),
                _passive("R3", "r-axial-4", "10k"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "1"), ("R1", "1"), ("D1", "1")), merge_by_name=True),
                SnippetNet("MOTOR_3V", "signal", (("R1", "2"), ("M1", "1"))),
                SnippetNet("MOTOR_LOW", "signal", (("M1", "2"), ("D1", "2"), ("Q1", "2"))),
                SnippetNet("GATE", "signal", (("Q1", "1"), ("R2", "2"), ("R3", "1"))),
                SnippetNet("SHAKE", "signal", (("R2", "1"),)),
                SnippetNet("GND", "ground", (("U1", "4"), ("Q1", "3"), ("R3", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="parking-sensor",
            name="Parking Sensor (HC-SR04 + buzzer + three LEDs)",
            category="measuring",
            summary="An HC-SR04 that measures how near something is, a green, a yellow and a red LED for how much room "
                    "is left, and a 5 V buzzer switched by a BC547.",
            tags=("parking", "distance", "ultrasonic", "car", "garage", "reverse", "hc-sr04", "buzzer", "led", "sensor"),
            parts=(
                _cat_part("U1", "hc-sr04"),
                _cat_part("BZ1", "buzzer-active-12mm"),
                _cat_part("Q1", "bc547"),
                _passive("R4", "r-axial-4", "1k"),
                _cat_part("D1", "led-5mm", value="Red LED"),
                _passive("R1", "r-axial-4", "330"),
                _cat_part("D2", "led-5mm", value="Yellow LED"),
                _passive("R2", "r-axial-4", "330"),
                _cat_part("D3", "led-5mm", value="Green LED"),
                _passive("R3", "r-axial-4", "330"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "1"), ("BZ1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "4"), ("Q1", "3"), ("D1", "2"), ("D2", "2"), ("D3", "2")),
                           merge_by_name=True),
                SnippetNet("BUZZER_LOW", "signal", (("BZ1", "2"), ("Q1", "1"))),
                SnippetNet("BASE", "signal", (("Q1", "2"), ("R4", "2"))),
                SnippetNet("BUZZER_ON", "signal", (("R4", "1"),)),
                SnippetNet("RED", "signal", (("R1", "1"),)),
                SnippetNet("RED_LED", "signal", (("R1", "2"), ("D1", "1"))),
                SnippetNet("YELLOW", "signal", (("R2", "1"),)),
                SnippetNet("YELLOW_LED", "signal", (("R2", "2"), ("D2", "1"))),
                SnippetNet("GREEN", "signal", (("R3", "1"),)),
                SnippetNet("GREEN_LED", "signal", (("R3", "2"), ("D3", "1"))),
            ),
        ),
        CircuitSnippet(
            id="button-lamp",
            name="Lamp on a Button (button + relay)",
            category="light",
            summary="A push button and a relay module: a controller switches the lamp on at one press and off at the "
                    "next. The lamp goes on the relay's own screw terminal, away from the board.",
            tags=("button", "lamp", "light", "relay", "switch", "toggle", "push", "beginner", "first"),
            parts=(
                _cat_part("SW1", "tact-6x6"),
                _cat_part("J1", "relay-module-1ch"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "1"),), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "2"), ("SW1", "2")), merge_by_name=True),
                SnippetNet("BUTTON", "signal", (("SW1", "1"),)),
            ),
        ),
        CircuitSnippet(
            id="led-dimmer",
            name="LED on a Knob (potentiometer + LED)",
            category="light",
            summary="A potentiometer and an LED that gets as bright as the knob is turned: a good first circuit with a "
                    "controller, and how every dimmed lamp works.",
            tags=("led", "dimmer", "dim", "brightness", "light", "lamp", "knob", "potentiometer", "pwm", "beginner", "first"),
            parts=(
                _cat_part("RV1", "rv09-pot"),
                _cat_part("D1", "led-5mm", value="Red LED"),
                _passive("R1", "r-axial-4", "330R"),
            ),
            nets=(
                SnippetNet("GND", "ground", (("D1", "2"),), merge_by_name=True),
                SnippetNet("LIGHT", "signal", (("R1", "1"),)),
                SnippetNet("LED_A", "signal", (("R1", "2"), ("D1", "1"))),
            ),
        ),
        CircuitSnippet(
            id="motor-speed",
            name="Motor on a Knob (potentiometer + IRLZ44N)",
            category="motor",
            summary="A potentiometer that sets how fast a small motor turns, switched by an IRLZ44N many times a second. "
                    "The motor runs from a lithium cell, not from the controller.",
            tags=("motor", "speed", "fan", "knob", "potentiometer", "pwm", "mosfet", "irlz44n", "beginner"),
            parts=(
                _cat_part("RV1", "rv09-pot"),
                _cat_part("M1", "dc-motor-130"),
                _cat_part("Q1", "irlz44n"),
                _passive("R1", "r-axial-4", "100"),
                _passive("R2", "r-axial-4", "10k"),
                _cat_part("D1", "1n4007"),
            ),
            nets=(
                SnippetNet("+3V7", "power", (("M1", "1"), ("D1", "1")), merge_by_name=True),
                SnippetNet("MOTOR_LOW", "signal", (("Q1", "2"), ("M1", "2"), ("D1", "2"))),
                SnippetNet("GATE", "signal", (("Q1", "1"), ("R1", "2"), ("R2", "1"))),
                SnippetNet("MOTOR_ON", "signal", (("R1", "1"),)),
                SnippetNet("GND", "ground", (("Q1", "3"), ("R2", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="knob-servo",
            name="Servo on a Knob (potentiometer + servo)",
            category="motor",
            summary="A potentiometer and a hobby servo that turns as far as the knob is turned, with a capacitor for the "
                    "moment the servo starts.",
            tags=("servo", "knob", "potentiometer", "motor", "robot", "arm", "analog", "beginner", "first"),
            parts=(
                _cat_part("RV1", "rv09-pot"),
                _cat_part("J1", "servo-header"),
                _passive("C1", "c-elec-d6.3-p2", "470uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "2"), ("C1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "3"), ("C1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="robot-arm",
            name="Robot Arm (4 servos + 4 knobs)",
            category="motor",
            summary="Four hobby servos that each turn as far as their own knob, for the joints of a small arm. The servos "
                    "take more than a USB socket gives, so everything runs from one 5 V supply of 3 A.",
            tags=("robot", "arm", "servo", "knob", "potentiometer", "joint", "gripper", "crane", "motor", "analog"),
            parts=(
                *(_cat_part(f"RV{k}", "rv09-pot") for k in range(1, 5)),
                *(_cat_part(f"J{k}", "servo-header") for k in range(1, 5)),
                _cat_part("J5", "dc-jack-panel", value="5V 3A DC IN"),
                _passive("C1", "c-elec-d10-p3", "1000uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J5", "1"), ("C1", "1"), *((f"J{k}", "2") for k in range(1, 5))),
                           voltage_v=5.0, merge_by_name=True),
                SnippetNet("GND", "ground", (("J5", "2"), ("C1", "2"), *((f"J{k}", "3") for k in range(1, 5))),
                           merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="plant-watering",
            name="Plant Watering (soil sensor + pump)",
            category="house",
            summary="A soil moisture sensor, and a small pump switched by an IRLZ44N, so that a controller can water a "
                    "plant when its soil is dry. The pump runs from a lithium cell, not from the controller.",
            tags=("plant", "soil", "moisture", "water", "watering", "irrigation", "pump", "garden", "sensor"),
            parts=(
                _cat_part("J1", "sparkfun-soil-moisture-cable"),
                _cat_part("Q1", "irlz44n"),
                _passive("R1", "r-axial-4", "100"),
                _passive("R2", "r-axial-4", "10k"),
                _cat_part("D1", "1n4007"),
                _cat_part("M1", "water-pump-3v"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "3"),), merge_by_name=True),
                SnippetNet("+3V7", "power", (("M1", "1"), ("D1", "1")), merge_by_name=True),
                SnippetNet("PUMP_LOW", "signal", (("Q1", "2"), ("M1", "2"), ("D1", "2"))),
                SnippetNet("GATE", "signal", (("Q1", "1"), ("R1", "2"), ("R2", "1"))),
                SnippetNet("PUMP_ON", "signal", (("R1", "1"),)),
                SnippetNet("GND", "ground", (("J1", "2"), ("Q1", "3"), ("R2", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="doorbell",
            name="Doorbell (push button + piezo)",
            category="house",
            summary="A push button for the door and a piezo disc that a controller's pin drives by itself: press the "
                    "one and the other plays two notes. Two parts, and a good first circuit.",
            tags=("door", "bell", "doorbell", "chime", "button", "piezo", "sound", "tone", "music", "beginner"),
            parts=(
                _cat_part("SW1", "push-button-panel"),
                _cat_part("LS1", "piezo-disc-7bb"),
            ),
            nets=(
                SnippetNet("GND", "ground", (("SW1", "2"), ("LS1", "2")), merge_by_name=True),
                SnippetNet("BUTTON", "signal", (("SW1", "1"),)),
                SnippetNet("BELL", "signal", (("LS1", "1"),)),
            ),
        ),
        CircuitSnippet(
            id="door-opener",
            name="Door Opener (push button + solenoid lock)",
            category="house",
            summary="A push button and a 12 V solenoid lock switched by an IRLZ44N, with the diode its coil needs: a "
                    "controller opens the door for three seconds at each press. Everything runs from one 12 V supply.",
            tags=("door", "lock", "solenoid", "opener", "button", "mosfet", "12v", "security"),
            parts=(
                _cat_part("J1", "dc-jack-panel", value="12V DC IN"),
                _cat_part("SW1", "push-button-panel"),
                _cat_part("SOL1", "solenoid-lock-12v"),
                _cat_part("Q1", "irlz44n"),
                _cat_part("D1", "1n4007"),
                _passive("R1", "r-axial-4", "100"),
                _passive("R2", "r-axial-4", "10k"),
            ),
            nets=(
                SnippetNet("+12V", "power", (("J1", "1"), ("SOL1", "2"), ("D1", "1")), voltage_v=12.0, merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "2"), ("SW1", "2"), ("Q1", "3"), ("R2", "2")), merge_by_name=True),
                SnippetNet("LOCK_LOW", "signal", (("SOL1", "1"), ("Q1", "2"), ("D1", "2"))),
                SnippetNet("GATE", "signal", (("Q1", "1"), ("R1", "2"), ("R2", "1"))),
                SnippetNet("LOCK", "signal", (("R1", "1"),)),
                SnippetNet("BUTTON", "signal", (("SW1", "1"),)),
            ),
        ),
        CircuitSnippet(
            id="door-alarm",
            name="Door Alarm (door contact + buzzer)",
            category="house",
            summary="A magnetic contact for a door or a window and a 5 V buzzer switched by a BC547, so that a "
                    "controller can sound it for as long as the door is open.",
            tags=("door", "window", "alarm", "security", "burglar", "magnetic", "reed", "buzzer", "beginner"),
            parts=(
                _cat_part("SW1", "door-contact"),
                _cat_part("BZ1", "buzzer-active-12mm"),
                _cat_part("Q1", "bc547"),
                _passive("R1", "r-axial-4", "1k"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("BZ1", "1"),), merge_by_name=True),
                SnippetNet("GND", "ground", (("SW1", "2"), ("Q1", "3")), merge_by_name=True),
                SnippetNet("DOOR", "signal", (("SW1", "1"),)),
                SnippetNet("BUZZER_LOW", "signal", (("BZ1", "2"), ("Q1", "1"))),
                SnippetNet("BASE", "signal", (("Q1", "2"), ("R1", "2"))),
                SnippetNet("BUZZER_ON", "signal", (("R1", "1"),)),
            ),
        ),
        CircuitSnippet(
            id="tank-filler",
            name="Tank Filler (float switch + pump)",
            category="house",
            summary="A float switch in a tank, and a small pump switched by an IRLZ44N, so that a controller can "
                    "fill the tank and stop when it is full. The pump runs from a lithium cell, not from the "
                    "controller.",
            tags=("tank", "water", "level", "float", "fill", "pump", "aquarium", "garden", "rain"),
            parts=(
                _cat_part("SW1", "float-switch"),
                _cat_part("Q1", "irlz44n"),
                _passive("R1", "r-axial-4", "100"),
                _passive("R2", "r-axial-4", "10k"),
                _cat_part("D1", "1n4007"),
                _cat_part("M1", "dc-motor-130"),
            ),
            nets=(
                SnippetNet("+3V7", "power", (("M1", "1"), ("D1", "1")), merge_by_name=True),
                SnippetNet("PUMP_LOW", "signal", (("Q1", "2"), ("M1", "2"), ("D1", "2"))),
                SnippetNet("GATE", "signal", (("Q1", "1"), ("R1", "2"), ("R2", "1"))),
                SnippetNet("PUMP_ON", "signal", (("R1", "1"),)),
                SnippetNet("FULL", "signal", (("SW1", "1"),)),
                SnippetNet("GND", "ground", (("SW1", "2"), ("Q1", "3"), ("R2", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="temperature-logger",
            name="Temperature Logger (DHT22 + clock + SD card)",
            category="measuring",
            summary="DHT22 temperature and humidity sensor, a DS3231 clock that keeps the time without power, and a "
                    "micro SD card for a controller to write each reading to, with the time it was taken.",
            tags=("temperature", "humidity", "logger", "data", "record", "log", "clock", "rtc", "sd", "card", "csv", "sensor"),
            parts=(
                _cat_part("U1", "dht22"),
                _cat_part("J1", "ds3231-rtc"),
                _cat_part("J2", "micro-sd-module"),
                _passive("R1", "r-axial-4", "4.7k"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J2", "2"),), merge_by_name=True),
                SnippetNet("+3V3", "power", (("U1", "1"), ("J1", "2"), ("R1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "4"), ("J1", "1"), ("J2", "1")), merge_by_name=True),
                SnippetNet("DHT_DATA", "signal", (("U1", "2"), ("R1", "2"))),
            ),
        ),
        CircuitSnippet(
            id="desk-clock",
            name="Clock with a Display (DS3231 + LCD)",
            category="display",
            summary="A DS3231 clock that keeps the time on its own cell while the power is off, a two-line display to "
                    "show it, and a button that sets it.",
            tags=("clock", "time", "watch", "hour", "rtc", "ds3231", "lcd", "display", "alarm", "beginner"),
            parts=(
                _cat_part("J1", "ds3231-rtc"),
                _cat_part("J2", "lcd-1602-i2c"),
                _cat_part("SW1", "tact-6x6"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "2"), ("J2", "2")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "1"), ("J2", "1"), ("SW1", "2")), merge_by_name=True),
                SnippetNet("BUTTON", "signal", (("SW1", "1"),)),
            ),
        ),
        CircuitSnippet(
            id="thermostat",
            name="Thermostat (DHT22 + knob + LCD + relay)",
            category="house",
            summary="A DHT22 that measures how warm it is, a knob for how warm it should be, a two-line display with "
                    "both, and a relay module for a heater. The heater goes on the relay's own screw terminal, away "
                    "from the board.",
            tags=("thermostat", "temperature", "heater", "heating", "knob", "relay", "lcd", "dht22", "control", "incubator"),
            parts=(
                _cat_part("U1", "dht22"),
                _passive("R1", "r-axial-4", "4.7k"),
                _cat_part("RV1", "rv09-pot"),
                _cat_part("J1", "lcd-1602-i2c"),
                _cat_part("J2", "relay-module-1ch"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "2"), ("J2", "1")), merge_by_name=True),
                # On 3.3 V what it says is no more than any controller takes.
                SnippetNet("+3V3", "power", (("U1", "1"), ("R1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "4"), ("J1", "1"), ("J2", "2")), merge_by_name=True),
                SnippetNet("DHT_DATA", "signal", (("U1", "2"), ("R1", "2"))),
            ),
        ),
        CircuitSnippet(
            id="warm-fan",
            name="Fan for when it is Warm (DHT22 + 5 V fan)",
            category="house",
            summary="A DHT22 that measures how warm it is and a small 5 V fan switched by an IRLZ44N, so that a "
                    "controller can cool a cupboard, a greenhouse or a case when it needs it.",
            tags=("fan", "cooling", "cool", "temperature", "ventilation", "greenhouse", "dht22", "mosfet", "sensor"),
            parts=(
                _cat_part("U1", "dht22"),
                _passive("R1", "r-axial-4", "4.7k"),
                _cat_part("M1", "fan-5v"),
                _cat_part("D1", "1n4007"),
                _cat_part("Q1", "irlz44n"),
                _passive("R2", "r-axial-4", "100"),
                _passive("R3", "r-axial-4", "10k"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("M1", "1"), ("D1", "1")), merge_by_name=True),
                # On 3.3 V what it says is no more than any controller takes.
                SnippetNet("+3V3", "power", (("U1", "1"), ("R1", "1")), merge_by_name=True),
                SnippetNet("DHT_DATA", "signal", (("U1", "2"), ("R1", "2"))),
                SnippetNet("FAN_LOW", "signal", (("M1", "2"), ("D1", "2"), ("Q1", "2"))),
                SnippetNet("GATE", "signal", (("Q1", "1"), ("R2", "2"), ("R3", "1"))),
                SnippetNet("FAN_ON", "signal", (("R2", "1"),)),
                SnippetNet("GND", "ground", (("U1", "4"), ("Q1", "3"), ("R3", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="dark-lamp",
            name="Lamp for the Dark (LDR + knob + relay)",
            category="light",
            summary="A photoresistor that sees when it gets dark, a knob for how dark is dark enough, and a "
                    "relay module for the lamp. Keep the lamp's own light off the photoresistor, or it "
                    "switches itself off again.",
            tags=("ldr", "light", "dark", "night", "lamp", "relay", "photoresistor", "knob", "automatic", "street"),
            parts=(
                _cat_part("R1", "gl5528"),
                _passive("R2", "r-axial-4", "10k"),
                _cat_part("RV1", "rv09-pot"),
                _cat_part("J1", "relay-module-1ch"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "1"),), merge_by_name=True),
                # On 3.3 V the light reads no higher than any controller takes.
                SnippetNet("+3V3", "power", (("R1", "1"),), merge_by_name=True),
                SnippetNet("LIGHT", "signal", (("R1", "2"), ("R2", "1"))),
                SnippetNet("GND", "ground", (("R2", "2"), ("J1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="remote-lamp",
            name="Lamp on a Remote Control (IR receiver + relay)",
            category="light",
            summary="An infrared receiver and a relay module: any key of a TV's remote control switches the "
                    "lamp on, and off again. The lamp goes on the relay's own screw terminal, away from the "
                    "board.",
            tags=("infrared", "ir", "remote", "control", "tv", "lamp", "relay", "switch", "tsop38238", "vs1838b"),
            parts=(
                _cat_part("U1", "tsop38238"),
                # Beside it, as its datasheet has it: a disturbance on its supply is a key pressed.
                _passive("C1", "c-elec-d5-p2", "4.7uF", pin_names=(("1", "+"), ("2", "-"))),
                _cat_part("J1", "relay-module-1ch"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "1"),), merge_by_name=True),
                SnippetNet("+3V3", "power", (("U1", "3"), ("C1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "2"), ("C1", "2"), ("J1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="phone-lamp",
            name="Lamp Switched from a Phone (HC-05 + relay)",
            category="light",
            summary="An HC-05 Bluetooth module and a relay module: a 1 sent from an Android phone switches the lamp on "
                    "and a 0 switches it off. An iPhone cannot connect to an HC-05. The lamp goes on the relay's own "
                    "screw terminal, away from the board.",
            tags=("bluetooth", "phone", "android", "app", "wireless", "smart", "home", "lamp", "relay", "switch", "hc-06"),
            parts=(
                _cat_part("J1", "hc-05"),
                _cat_part("J2", "relay-module-1ch"),
                _passive("C1", "c-disc-p2", "100nF"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "5"), ("J2", "1"), ("C1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "4"), ("J2", "2"), ("C1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="phone-relays",
            name="Four Relays Switched from a Phone (HC-05)",
            category="house",
            summary="An HC-05 Bluetooth module and a board of four relays: a 1, 2, 3 or 4 sent from an Android phone "
                    "switches that relay over, and a 0 switches them all off. An iPhone cannot connect to an HC-05. "
                    "What they switch goes on the relays' own screw terminals, away from the board.",
            tags=("bluetooth", "phone", "android", "app", "wireless", "smart", "home", "automation", "relay",
                  "switch", "4", "channel", "hc-06"),
            parts=(
                _cat_part("J1", "hc-05"),
                _cat_part("J2", "relay-module-4ch"),
                _passive("C1", "c-disc-p2", "100nF"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "5"), ("J2", "6"), ("C1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "4"), ("J2", "1"), ("C1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="reaction-game",
            name="Reaction Game (LED + button + LCD)",
            category="display",
            summary="An LED that lights when nobody expects it, a button to press as fast as you can, and a "
                    "two-line display that shows how many thousandths of a second it took, and the best so "
                    "far.",
            tags=("game", "reaction", "reflex", "speed", "button", "led", "lcd", "display", "fun", "beginner"),
            parts=(
                _cat_part("D1", "led-5mm", value="Red LED"),
                _passive("R1", "r-axial-4", "330R"),
                _cat_part("SW1", "tact-6x6"),
                _cat_part("J1", "lcd-1602-i2c"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "2"),), merge_by_name=True),
                SnippetNet("GND", "ground", (("D1", "2"), ("SW1", "2"), ("J1", "1")), merge_by_name=True),
                SnippetNet("LIGHT", "signal", (("R1", "1"),)),
                SnippetNet("LED_A", "signal", (("R1", "2"), ("D1", "1"))),
                SnippetNet("BUTTON", "signal", (("SW1", "1"),)),
            ),
        ),
        CircuitSnippet(
            id="dice",
            name="Electronic Dice (button + OLED)",
            category="display",
            summary="A button and a small display: press it, and a die rolls on the display and stops on one to six. "
                    "Four wires for the display and two for the button.",
            tags=("dice", "die", "game", "random", "roll", "button", "oled", "display", "fun", "beginner"),
            parts=(
                _cat_part("U1", "ssd1306-i2c-gnd-vcc"),
                _cat_part("SW1", "tact-6x6"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "2"),), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "1"), ("SW1", "2")), merge_by_name=True),
                SnippetNet("BUTTON", "signal", (("SW1", "1"),)),
            ),
        ),
        CircuitSnippet(
            id="motion-light",
            name="Motion-Switched Lamp (PIR + relay)",
            category="light",
            summary="An HC-SR501 motion sensor and a relay module, so that a controller can switch a lamp on when "
                    "somebody comes in. The lamp goes on the relay's own screw terminal, away from the board.",
            tags=("motion", "pir", "movement", "presence", "lamp", "light", "relay", "alarm", "hc-sr501", "sensor"),
            parts=(
                _cat_part("U1", "hc-sr501"),
                _cat_part("J1", "relay-module-1ch"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "1"), ("J1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "3"), ("J1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="keypad-lock",
            name="Door Lock with a Keypad (keypad + LCD + relay)",
            category="house",
            summary="A 4x4 keypad to type a code on, a two-line display that says what to do, and a relay module "
                    "that a controller opens an electric door lock with.",
            tags=("keypad", "lock", "door", "code", "password", "lcd", "display", "relay", "access"),
            parts=(
                _cat_part("J1", "keypad-4x4"),
                _cat_part("J2", "lcd-1602-i2c"),
                _cat_part("J3", "relay-module-1ch"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J2", "2"), ("J3", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J2", "1"), ("J3", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="card-gate",
            name="Gate Opened by a Card (RFID + servo)",
            category="house",
            summary="An RC522 reader for cards and key fobs, a hobby servo that lifts a gate or slides a bolt, and a "
                    "capacitor for the moment the servo starts.",
            tags=("rfid", "card", "nfc", "gate", "door", "lock", "servo", "rc522", "access", "barrier"),
            parts=(
                _cat_part("J1", "rc522-module"),
                _cat_part("J2", "servo-header"),
                _passive("C1", "c-elec-d6.3-p2", "470uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                SnippetNet("+3V3", "power", (("J1", "1"),), merge_by_name=True),
                SnippetNet("+5V", "power", (("J2", "2"), ("C1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "3"), ("J2", "3"), ("C1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="light-divider",
            name="Light Sensor Divider (LDR + 10k)",
            category="measuring",
            summary="A photoresistor and 10kΩ between +5V and GND: the voltage between them rises with the "
                    "light, for an analog pin.",
            tags=("ldr", "light", "sensor", "photoresistor", "analog"),
            parts=(
                _cat_part("R1", "gl5528"),
                _passive("R2", "r-axial-4", "10k"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("R1", "1"),), merge_by_name=True),
                SnippetNet("LIGHT", "signal", (("R1", "2"), ("R2", "1"))),
                SnippetNet("GND", "ground", (("R2", "2"),), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="traffic-light",
            name="Traffic Light (three LEDs + button)",
            category="light",
            summary="A red, a yellow and a green LED, each with its own resistor and its own pin of a controller, and a "
                    "button for whoever wants to cross.",
            tags=("led", "traffic", "light", "button", "crossing", "beginner", "first", "arduino"),
            parts=(
                _cat_part("D1", "led-5mm", value="Red LED"),
                _passive("R1", "r-axial-4", "330"),
                _cat_part("D2", "led-5mm", value="Yellow LED"),
                _passive("R2", "r-axial-4", "330"),
                _cat_part("D3", "led-5mm", value="Green LED"),
                _passive("R3", "r-axial-4", "330"),
                _cat_part("SW1", "tact-6x6"),
            ),
            nets=(
                SnippetNet("RED", "signal", (("R1", "1"),)),
                SnippetNet("RED_LED", "signal", (("R1", "2"), ("D1", "1"))),
                SnippetNet("YELLOW", "signal", (("R2", "1"),)),
                SnippetNet("YELLOW_LED", "signal", (("R2", "2"), ("D2", "1"))),
                SnippetNet("GREEN", "signal", (("R3", "1"),)),
                SnippetNet("GREEN_LED", "signal", (("R3", "2"), ("D3", "1"))),
                SnippetNet("BUTTON", "signal", (("SW1", "1"),)),
                SnippetNet("GND", "ground", (("D1", "2"), ("D2", "2"), ("D3", "2"), ("SW1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="running-lights",
            name="Running Lights (six LEDs + button)",
            category="light",
            summary="Six LEDs in a row, each with its own resistor and its own pin of a controller, that light one after "
                    "another, and a button that has them all on.",
            tags=("led", "running", "chaser", "knight", "rider", "row", "lights", "button", "beginner", "first"),
            parts=(
                _cat_part("D1", "led-5mm", value="Red LED"),
                _passive("R1", "r-axial-4", "330"),
                _cat_part("D2", "led-5mm", value="Red LED"),
                _passive("R2", "r-axial-4", "330"),
                _cat_part("D3", "led-5mm", value="Red LED"),
                _passive("R3", "r-axial-4", "330"),
                _cat_part("D4", "led-5mm", value="Red LED"),
                _passive("R4", "r-axial-4", "330"),
                _cat_part("D5", "led-5mm", value="Red LED"),
                _passive("R5", "r-axial-4", "330"),
                _cat_part("D6", "led-5mm", value="Red LED"),
                _passive("R6", "r-axial-4", "330"),
                _cat_part("SW1", "tact-6x6"),
            ),
            nets=(
                SnippetNet("LED1", "signal", (("R1", "1"),)),
                SnippetNet("LED1_LED", "signal", (("R1", "2"), ("D1", "1"))),
                SnippetNet("LED2", "signal", (("R2", "1"),)),
                SnippetNet("LED2_LED", "signal", (("R2", "2"), ("D2", "1"))),
                SnippetNet("LED3", "signal", (("R3", "1"),)),
                SnippetNet("LED3_LED", "signal", (("R3", "2"), ("D3", "1"))),
                SnippetNet("LED4", "signal", (("R4", "1"),)),
                SnippetNet("LED4_LED", "signal", (("R4", "2"), ("D4", "1"))),
                SnippetNet("LED5", "signal", (("R5", "1"),)),
                SnippetNet("LED5_LED", "signal", (("R5", "2"), ("D5", "1"))),
                SnippetNet("LED6", "signal", (("R6", "1"),)),
                SnippetNet("LED6_LED", "signal", (("R6", "2"), ("D6", "1"))),
                SnippetNet("BUTTON", "signal", (("SW1", "1"),)),
                SnippetNet("GND", "ground", (
                    ("D1", "2"), ("D2", "2"), ("D3", "2"), ("D4", "2"), ("D5", "2"), ("D6", "2"), ("SW1", "2"),
                ), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="level-bar",
            name="Level Bar (knob + ten LEDs in a bar)",
            category="light",
            summary="A bar of ten LEDs that shows how far a knob is turned: each gets its own resistor and its own pin "
                    "when a controller is put in. With a light, heat or soil sensor in the knob's place it shows that.",
            tags=("led", "bar", "bargraph", "graph", "level", "meter", "vu", "gauge", "knob", "potentiometer", "beginner"),
            parts=(
                _cat_part("RV1", "rv09-pot"),
                _cat_part("U1", "led-bargraph-10"),
            ),
            nets=(),
        ),
        CircuitSnippet(
            id="clap-light-555",
            name="Clap Light (microphone capsule + 555)",
            category="light",
            summary="A clap lights the LED for five seconds, with no program: the capsule hears it, a transistor makes it "
                    "large and a 555 holds the light on. A larger C2 or R4 keeps it on for longer.",
            tags=("clap", "sound", "microphone", "mic", "electret", "led", "lamp", "timer", "one-shot", "555", "5v"),
            parts=(
                _cat_part("MK1", "electret-mic-9mm"),
                _cat_part("Q1", "bc547"),
                _cat_part("U1", "ne555"),
                _cat_part("D1", "led-5mm", value="Red LED"),
                _passive("R1", "r-axial-4", "10k"),
                # The collector at rest has to be over the third of the supply at which TRIG starts the 555,
                # with every BC547 there is: 3.9 V with the weakest and 1.9 V with the strongest.
                _passive("R2", "r-axial-4", "3.3M"),
                _passive("R3", "r-axial-4", "10k"),
                _passive("R4", "r-axial-4", "470k"),
                _passive("R5", "r-axial-4", "330"),
                # What the 555 pulls as it switches stays out of what the capsule hears, or it would
                # start itself again.
                _passive("R6", "r-axial-4", "1k"),
                _passive("C1", "c-disc-p2", "100nF"),
                _passive("C2", "c-elec-d5-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C3", "c-disc-p2", "10nF"),
                _passive("C4", "c-elec-d6.3-p2", "100uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C5", "c-elec-d5-p2", "47uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "8"), ("U1", "4"), ("R4", "1"), ("R6", "1"), ("C4", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "1"), ("MK1", "2"), ("Q1", "3"), ("D1", "2"), ("C2", "2"), ("C3", "2"),
                                             ("C4", "2"), ("C5", "2")), merge_by_name=True),
                SnippetNet("QUIET", "signal", (("R6", "2"), ("C5", "1"), ("R1", "1"), ("R3", "1"))),
                SnippetNet("MIC", "signal", (("R1", "2"), ("MK1", "1"), ("C1", "1"))),
                SnippetNet("BASE", "signal", (("C1", "2"), ("Q1", "2"), ("R2", "2"))),
                SnippetNet("HEARD", "signal", (("Q1", "1"), ("R3", "2"), ("R2", "1"), ("U1", "2"))),
                SnippetNet("HOLD", "signal", (("U1", "6"), ("U1", "7"), ("R4", "2"), ("C2", "1"))),
                SnippetNet("CTRL", "signal", (("U1", "5"), ("C3", "1"))),
                SnippetNet("OUT", "signal", (("U1", "3"), ("R5", "1"))),
                SnippetNet("LED", "signal", (("R5", "2"), ("D1", "1"))),
            ),
        ),
        CircuitSnippet(
            id="counting-digit",
            name="Counting Digit (555 + CD4026)",
            category="display",
            summary="A digit that counts from 0 to 9 and starts again, once a second and with no program. The button "
                    "takes it back to 0. A larger C1 makes it slower, and on 9 V it is brighter.",
            tags=("counter", "count", "digit", "seven segment", "7-segment", "display", "seconds", "cd4026", "4026", "555", "5v"),
            parts=(
                _cat_part("U1", "ne555"),
                _cat_part("U2", "cd4026"),
                _cat_part("DS1", "sc56-11"),
                _cat_part("SW1", "tact-6x6"),
                _passive("R1", "r-axial-4", "10k"),
                _passive("R2", "r-axial-4", "68k"),
                _passive("R3", "r-axial-4", "10k"),
                _passive("R4", "r-axial-4", "330"),
                _passive("R5", "r-axial-4", "330"),
                _passive("R6", "r-axial-4", "330"),
                _passive("R7", "r-axial-4", "330"),
                _passive("R8", "r-axial-4", "330"),
                _passive("R9", "r-axial-4", "330"),
                _passive("R10", "r-axial-4", "330"),
                _passive("C1", "c-elec-d5-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C2", "c-disc-p2", "10nF"),
                _passive("C3", "c-disc-p2", "100nF"),
            ),
            nets=(
                # The display's enable is on the supply and the clock's hold on ground: it counts and shows all the time.
                SnippetNet("+5V", "power", (("U1", "8"), ("U1", "4"), ("R1", "1"), ("U2", "16"), ("U2", "3"), ("SW1", "1"),
                                            ("C3", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "1"), ("C1", "2"), ("C2", "2"), ("C3", "2"), ("U2", "8"), ("U2", "2"),
                                             ("R3", "2"), ("DS1", "3"), ("DS1", "8")), merge_by_name=True),
                SnippetNet("DISCHARGE", "signal", (("U1", "7"), ("R1", "2"), ("R2", "1"))),
                SnippetNet("TIMING", "signal", (("U1", "2"), ("U1", "6"), ("R2", "2"), ("C1", "1"))),
                SnippetNet("CTRL", "signal", (("U1", "5"), ("C2", "1"))),
                SnippetNet("SECONDS", "signal", (("U1", "3"), ("U2", "1"))),
                SnippetNet("TO_ZERO", "signal", (("U2", "15"), ("SW1", "2"), ("R3", "1"))),
                SnippetNet("OUT_A", "signal", (("U2", "10"), ("R4", "1"))),
                SnippetNet("SEG_A", "signal", (("R4", "2"), ("DS1", "7"))),
                SnippetNet("OUT_B", "signal", (("U2", "12"), ("R5", "1"))),
                SnippetNet("SEG_B", "signal", (("R5", "2"), ("DS1", "6"))),
                SnippetNet("OUT_C", "signal", (("U2", "13"), ("R6", "1"))),
                SnippetNet("SEG_C", "signal", (("R6", "2"), ("DS1", "4"))),
                SnippetNet("OUT_D", "signal", (("U2", "9"), ("R7", "1"))),
                SnippetNet("SEG_D", "signal", (("R7", "2"), ("DS1", "2"))),
                SnippetNet("OUT_E", "signal", (("U2", "11"), ("R8", "1"))),
                SnippetNet("SEG_E", "signal", (("R8", "2"), ("DS1", "1"))),
                SnippetNet("OUT_F", "signal", (("U2", "6"), ("R9", "1"))),
                SnippetNet("SEG_F", "signal", (("R9", "2"), ("DS1", "9"))),
                SnippetNet("OUT_G", "signal", (("U2", "7"), ("R10", "1"))),
                SnippetNet("SEG_G", "signal", (("R10", "2"), ("DS1", "10"))),
            ),
        ),
        CircuitSnippet(
            id="transistor-flasher",
            name="Two-Transistor LED Flasher (two BC547)",
            category="light",
            summary="Two LEDs that take turns, with no chip and no program: each transistor switches the other off "
                    "for as long as its capacitor takes to charge. Larger capacitors make it slower.",
            tags=("led", "flasher", "blinker", "blink", "astable", "multivibrator", "flip-flop", "transistor", "bc547", "5v"),
            parts=(
                _cat_part("Q1", "bc547"),
                _cat_part("Q2", "bc547"),
                _cat_part("D1", "led-5mm", value="Red LED"),
                _cat_part("D2", "led-5mm", value="Green LED"),
                _passive("R1", "r-axial-4", "470"),
                _passive("R2", "r-axial-4", "470"),
                _passive("R3", "r-axial-4", "47k"),
                _passive("R4", "r-axial-4", "47k"),
                _passive("C1", "c-elec-d5-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C2", "c-elec-d5-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                SnippetNet("+5V", "power", (("R1", "1"), ("R2", "1"), ("R3", "1"), ("R4", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("Q1", "3"), ("Q2", "3")), merge_by_name=True),
                SnippetNet("LED1", "signal", (("R1", "2"), ("D1", "1"))),
                SnippetNet("LED2", "signal", (("R2", "2"), ("D2", "1"))),
                SnippetNet("OUT1", "signal", (("D1", "2"), ("Q1", "1"), ("C1", "1"))),
                SnippetNet("OUT2", "signal", (("D2", "2"), ("Q2", "1"), ("C2", "1"))),
                # Each base waits for the capacitor on the other's collector.
                SnippetNet("BASE1", "signal", (("R3", "2"), ("Q1", "2"), ("C2", "2"))),
                SnippetNet("BASE2", "signal", (("R4", "2"), ("Q2", "2"), ("C1", "2"))),
            ),
        ),
        # -- guitar pedals. The footswitch as builders wire it: the input on one common lug, the output on
        # another, the bypass a wire between their two resting ends, and the LED's ground on the third pole.
        CircuitSnippet(
            id="guitar-booster",
            name="Guitar Booster with True Bypass (J201 + 3PDT footswitch)",
            category="guitar",
            summary="One JFET makes a guitar up to twenty times louder and pushes an amplifier into overdrive. Turn RV1 until "
                    "the transistor's D pin is at 4.5 V, once. The footswitch takes the whole circuit out of the way.",
            tags=("guitar", "pedal", "booster", "boost", "preamp", "jfet", "j201", "true bypass", "stompbox", "audio", "effect", "9v"),
            parts=(
                _cat_part("J1", "dc-jack-pedal"),
                _cat_part("J2", "jack-6m35-mono", value="Jack 6.35 mm IN"),
                _cat_part("J3", "jack-6m35-mono", value="Jack 6.35 mm OUT"),
                _cat_part("SW1", "footswitch-3pdt"),
                _cat_part("Q1", "j201"),
                _cat_part("RV1", "bourns-3296w", value="100k"),
                _cat_part("RV2", "pot-panel", value="A100K"),
                _cat_part("D1", "1n5819"),
                _cat_part("D2", "led-5mm", value="Red LED"),
                _passive("R1", "r-axial-4", "1M"),
                _passive("R2", "r-axial-4", "2k2"),
                _passive("R3", "r-axial-4", "4k7"),
                _passive("C1", "c-disc-p2", "22nF"),
                _passive("C2", "c-elec-d5-p2", "22uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C3", "c-elec-d5-p2", "1uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C4", "c-elec-d6.3-p2", "100uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                SnippetNet("9V_IN", "power", (("J1", "2"), ("D1", "2")), voltage_v=9.0),
                SnippetNet("+9V", "power", (("D1", "1"), ("C4", "1"), ("RV1", "3"), ("RV1", "2"), ("R3", "1")), merge_by_name=True),
                SnippetNet("IN", "signal", (("J2", "1"), ("SW1", "5"))),
                SnippetNet("BYPASS", "signal", (("SW1", "4"), ("SW1", "1"))),
                SnippetNet("FX_IN", "signal", (("SW1", "6"), ("C1", "1"))),
                SnippetNet("GATE", "signal", (("C1", "2"), ("R1", "1"), ("Q1", "3"))),
                SnippetNet("SOURCE", "signal", (("Q1", "2"), ("R2", "1"), ("C2", "1"))),
                SnippetNet("DRAIN", "signal", (("Q1", "1"), ("RV1", "1"), ("C3", "1"))),
                SnippetNet("LOUD", "signal", (("C3", "2"), ("RV2", "3"))),
                SnippetNet("FX_OUT", "signal", (("RV2", "2"), ("SW1", "3"))),
                SnippetNet("OUT", "signal", (("SW1", "2"), ("J3", "1"))),
                SnippetNet("LED_A", "signal", (("R3", "2"), ("D2", "1"))),
                SnippetNet("LED_K", "signal", (("D2", "2"), ("SW1", "8"))),
                SnippetNet("GND", "ground", (("J1", "1"), ("J2", "2"), ("J3", "2"), ("SW1", "9"), ("R1", "2"), ("R2", "2"),
                                            ("C2", "2"), ("C4", "2"), ("RV2", "1")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="guitar-distortion",
            name="Guitar Distortion with True Bypass (TL071 + two 1N4148)",
            category="guitar",
            summary="An op-amp makes the guitar up to two hundred times louder and two diodes cut the tops off: RV1 sets how "
                    "hard, RV2 how loud. Red LEDs in the diodes' place sound more open and are louder.",
            tags=("guitar", "pedal", "distortion", "overdrive", "fuzz", "op-amp", "tl071", "diode", "clipping", "true bypass",
                  "stompbox", "audio", "effect", "9v"),
            parts=(
                _cat_part("J1", "dc-jack-pedal"),
                _cat_part("J2", "jack-6m35-mono", value="Jack 6.35 mm IN"),
                _cat_part("J3", "jack-6m35-mono", value="Jack 6.35 mm OUT"),
                _cat_part("SW1", "footswitch-3pdt"),
                _cat_part("U1", "tl071"),
                _cat_part("RV1", "pot-panel", value="C500K"),
                _cat_part("RV2", "pot-panel", value="A100K"),
                _cat_part("D1", "1n5819"),
                _cat_part("D2", "1n4148"),
                _cat_part("D3", "1n4148"),
                _cat_part("D4", "led-5mm", value="Red LED"),
                _passive("R1", "r-axial-4", "22k"),
                _passive("R2", "r-axial-4", "22k"),
                _passive("R3", "r-axial-4", "1M"),
                _passive("R4", "r-axial-4", "1M"),
                _passive("R5", "r-axial-4", "4k7"),
                _passive("R6", "r-axial-4", "10k"),
                _passive("R7", "r-axial-4", "4k7"),
                # Holds the open end of C1 at 0 V while the pedal is bypassed: without it every press pops.
                _passive("R8", "r-axial-4", "1M"),
                _passive("C1", "c-disc-p2", "10nF"),
                _passive("C2", "c-disc-p2", "47nF"),
                _passive("C3", "c-elec-d5-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C4", "c-elec-d5-p2", "4.7uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C5", "c-disc-p2", "1nF"),
                _passive("C6", "c-elec-d6.3-p2", "100uF", pin_names=(("1", "+"), ("2", "-"))),
                _passive("C7", "c-disc-p2", "100nF"),
            ),
            nets=(
                SnippetNet("9V_IN", "power", (("J1", "2"), ("D1", "2")), voltage_v=9.0),
                SnippetNet("+9V", "power", (("D1", "1"), ("C6", "1"), ("C7", "1"), ("U1", "7"), ("R1", "1"), ("R7", "1")),
                           merge_by_name=True),
                SnippetNet("HALF", "signal", (("R1", "2"), ("R2", "1"), ("C3", "1"), ("R3", "1"))),
                SnippetNet("IN", "signal", (("J2", "1"), ("SW1", "5"))),
                SnippetNet("BYPASS", "signal", (("SW1", "4"), ("SW1", "1"))),
                SnippetNet("FX_IN", "signal", (("SW1", "6"), ("C1", "1"), ("R8", "1"))),
                SnippetNet("PLUS", "signal", (("C1", "2"), ("R3", "2"), ("U1", "3"))),
                SnippetNet("MINUS", "signal", (("U1", "2"), ("R4", "1"), ("R5", "1"))),
                SnippetNet("GAIN", "signal", (("R5", "2"), ("RV1", "3"))),
                SnippetNet("GAIN_C", "signal", (("RV1", "2"), ("RV1", "1"), ("C2", "1"))),
                SnippetNet("AMP", "signal", (("U1", "6"), ("R4", "2"), ("C4", "1"))),
                SnippetNet("LOUD", "signal", (("C4", "2"), ("R6", "1"))),
                SnippetNet("CLIPPED", "signal", (("R6", "2"), ("D2", "1"), ("D3", "2"), ("C5", "1"), ("RV2", "3"))),
                SnippetNet("FX_OUT", "signal", (("RV2", "2"), ("SW1", "3"))),
                SnippetNet("OUT", "signal", (("SW1", "2"), ("J3", "1"))),
                SnippetNet("LED_A", "signal", (("R7", "2"), ("D4", "1"))),
                SnippetNet("LED_K", "signal", (("D4", "2"), ("SW1", "8"))),
                SnippetNet("GND", "ground", (("J1", "1"), ("J2", "2"), ("J3", "2"), ("SW1", "9"), ("U1", "4"), ("R2", "2"),
                                            ("C2", "2"), ("C3", "2"), ("C5", "2"), ("C6", "2"), ("C7", "2"), ("D2", "2"),
                                            ("D3", "1"), ("RV2", "1"), ("R8", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="level-meter-lm3914",
            name="Level Meter without a Program (LM3914 + ten LEDs in a bar)",
            category="light",
            summary="Ten LEDs in a bar that rise with a knob, and no program: the LM3914 compares the voltage with "
                    "ten steps of its own and gives each LED its current. Put a sensor's output on SIG in the "
                    "knob's place, up to 2.7 V, to see that.",
            tags=("led", "bar", "bargraph", "graph", "level", "meter", "vu", "gauge", "knob", "lm3914", "5v"),
            parts=(
                _cat_part("U1", "lm3914"),
                _cat_part("D1", "led-bargraph-10"),
                _cat_part("RV1", "rv09-pot"),
                # 1.28 V on the first and 2.9 V on both together, which is what the knob divides. All that
                # is drawn from there, the knob's share too, comes ten times over through each LED: 8 mA.
                _passive("R1", "r-axial-4", "4.7k"),
                _passive("R2", "r-axial-4", "4.7k"),
                # The top of the scale a little under the knob's end, or the tenth would only just come on there.
                _passive("R3", "r-axial-4", "1k"),
                # The sheet asks for it where the LEDs' supply comes over a longer wire.
                _passive("C1", "c-elec-d5-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                # MODE (9) on the supply makes a bar; left open one LED at a time is lit.
                SnippetNet("+5V", "power", (("U1", "3"), ("U1", "9"), ("C1", "1"),
                                            *(("D1", str(k)) for k in range(1, 11))), merge_by_name=True),
                SnippetNet("GND", "ground", (("U1", "2"), ("U1", "4"), ("R2", "2"), ("RV1", "1"), ("C1", "2")),
                           merge_by_name=True),
                SnippetNet("REF", "signal", (("U1", "7"), ("R1", "1"), ("R3", "1"), ("RV1", "3"))),
                SnippetNet("TOP", "signal", (("R3", "2"), ("U1", "6"))),
                SnippetNet("ADJ", "signal", (("U1", "8"), ("R1", "2"), ("R2", "1"))),
                SnippetNet("SIG", "signal", (("U1", "5"), ("RV1", "2"))),
                *(SnippetNet(f"LED{k}", "signal", (("D1", str(21 - k)), ("U1", "1" if k == 1 else str(20 - k))))
                  for k in range(1, 11)),
            ),
        ),
        CircuitSnippet(
            id="rainbow-strip",
            name="Rainbow Strip (WS2812B + knob)",
            category="light",
            summary="A strip of LEDs that each take their own colour, a knob for how bright they are, and a "
                    "large capacitor for the moment they all light. The program lights sixty of them, "
                    "dim enough for a USB socket.",
            tags=("strip", "rgb", "rainbow", "colour", "color", "neopixel", "ws2812b", "led", "mood", "light", "knob"),
            parts=(
                _cat_part("J1", "ws2812b-strip"),
                # Its resistor comes with the wire to the controller (signalpin).
                _passive("C1", "c-elec-d10-p3", "1000uF", pin_names=(("1", "+"), ("2", "-"))),
                _cat_part("RV1", "rv09-pot"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "1"), ("C1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "3"), ("C1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="eight-leds",
            name="Eight LEDs on Three Pins (74HC595)",
            category="light",
            summary="A 74HC595 shift register with an LED on each of its eight outputs: a controller switches all "
                    "eight with three of its pins.",
            tags=("led", "shift", "register", "running", "chaser", "outputs", "expander", "74hc595", "shiftout"),
            parts=(
                _cat_part("U1", "74hc595"),
                _passive("C1", "c-disc-p2", "100nF"),
                _cat_part("D1", "led-5mm", value="Red LED"),
                _passive("R1", "r-axial-4", "1k"),
                _cat_part("D2", "led-5mm", value="Red LED"),
                _passive("R2", "r-axial-4", "1k"),
                _cat_part("D3", "led-5mm", value="Red LED"),
                _passive("R3", "r-axial-4", "1k"),
                _cat_part("D4", "led-5mm", value="Red LED"),
                _passive("R4", "r-axial-4", "1k"),
                _cat_part("D5", "led-5mm", value="Red LED"),
                _passive("R5", "r-axial-4", "1k"),
                _cat_part("D6", "led-5mm", value="Red LED"),
                _passive("R6", "r-axial-4", "1k"),
                _cat_part("D7", "led-5mm", value="Red LED"),
                _passive("R7", "r-axial-4", "1k"),
                _cat_part("D8", "led-5mm", value="Red LED"),
                _passive("R8", "r-axial-4", "1k"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "16"), ("U1", "10"), ("C1", "1")), merge_by_name=True),
                SnippetNet("OUT_A", "signal", (("U1", "15"), ("R1", "1"))),
                SnippetNet("LED_A", "signal", (("R1", "2"), ("D1", "1"))),
                SnippetNet("OUT_B", "signal", (("U1", "1"), ("R2", "1"))),
                SnippetNet("LED_B", "signal", (("R2", "2"), ("D2", "1"))),
                SnippetNet("OUT_C", "signal", (("U1", "2"), ("R3", "1"))),
                SnippetNet("LED_C", "signal", (("R3", "2"), ("D3", "1"))),
                SnippetNet("OUT_D", "signal", (("U1", "3"), ("R4", "1"))),
                SnippetNet("LED_D", "signal", (("R4", "2"), ("D4", "1"))),
                SnippetNet("OUT_E", "signal", (("U1", "4"), ("R5", "1"))),
                SnippetNet("LED_E", "signal", (("R5", "2"), ("D5", "1"))),
                SnippetNet("OUT_F", "signal", (("U1", "5"), ("R6", "1"))),
                SnippetNet("LED_F", "signal", (("R6", "2"), ("D6", "1"))),
                SnippetNet("OUT_G", "signal", (("U1", "6"), ("R7", "1"))),
                SnippetNet("LED_G", "signal", (("R7", "2"), ("D7", "1"))),
                SnippetNet("OUT_H", "signal", (("U1", "7"), ("R8", "1"))),
                SnippetNet("LED_H", "signal", (("R8", "2"), ("D8", "1"))),
                SnippetNet("GND", "ground", (("U1", "8"), ("U1", "13"), ("C1", "2"), ("D1", "2"), ("D2", "2"), ("D3", "2"), ("D4", "2"), ("D5", "2"), ("D6", "2"), ("D7", "2"), ("D8", "2")),
                           merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="four-digits",
            name="Four-Digit Display on Three Pins (MAX7219)",
            category="display",
            summary="A MAX7219 lights a four-digit 7-segment display by itself: a controller tells it the digits "
                    "over three of its pins, and one resistor sets how bright they are.",
            tags=("display", "digits", "7-segment", "seven", "segment", "clock", "counter", "max7219", "cc56-12", "number"),
            parts=(
                _cat_part("U1", "max7219"),
                _cat_part("U2", "cc56-12"),
                # 38 mA to a segment for a quarter of the time: MAX7219 datasheet, table 11.
                _passive("R1", "r-axial-4", "10k"),
                _passive("C1", "c-disc-p2", "100nF"),
                _passive("C2", "c-elec-d5-p2", "10uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                SnippetNet("+5V", "power", (("U1", "19"), ("R1", "1"), ("C1", "1"), ("C2", "1")), merge_by_name=True),
                SnippetNet("ISET", "signal", (("R1", "2"), ("U1", "18"))),
                SnippetNet("SEG_A", "signal", (("U1", "14"), ("U2", "11"))),
                SnippetNet("SEG_B", "signal", (("U1", "16"), ("U2", "7"))),
                SnippetNet("SEG_C", "signal", (("U1", "20"), ("U2", "4"))),
                SnippetNet("SEG_D", "signal", (("U1", "23"), ("U2", "2"))),
                SnippetNet("SEG_E", "signal", (("U1", "21"), ("U2", "1"))),
                SnippetNet("SEG_F", "signal", (("U1", "15"), ("U2", "10"))),
                SnippetNet("SEG_G", "signal", (("U1", "17"), ("U2", "5"))),
                SnippetNet("SEG_DP", "signal", (("U1", "22"), ("U2", "3"))),
                SnippetNet("DIGIT_1", "signal", (("U1", "2"), ("U2", "12"))),
                SnippetNet("DIGIT_2", "signal", (("U1", "11"), ("U2", "9"))),
                SnippetNet("DIGIT_3", "signal", (("U1", "6"), ("U2", "8"))),
                SnippetNet("DIGIT_4", "signal", (("U1", "7"), ("U2", "6"))),
                SnippetNet("GND", "ground", (("U1", "4"), ("U1", "9"), ("C1", "2"), ("C2", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="scrolling-text",
            name="Scrolling Text (four LED matrices)",
            category="display",
            summary="A row of four 8x8 LED matrices for a controller to run words across, and a large capacitor "
                    "for the moment many of its 256 LEDs come on together.",
            tags=("display", "matrix", "led", "text", "scroll", "scrolling", "words", "letters", "sign", "max7219"),
            parts=(
                _cat_part("J1", "max7219-matrix-4"),
                _passive("C1", "c-elec-d8-p3", "470uF", pin_names=(("1", "+"), ("2", "-"))),
            ),
            nets=(
                SnippetNet("+5V", "power", (("J1", "1"), ("C1", "1")), merge_by_name=True),
                SnippetNet("GND", "ground", (("J1", "2"), ("C1", "2")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="night-light",
            name="Night Light (LDR + BC547)",
            category="light",
            summary="An LED that comes on by itself in the dark: a light sensor holds the transistor off while "
                    "there is light. No program needed.",
            tags=("ldr", "light", "dark", "led", "transistor", "5v"),
            parts=(
                _cat_part("Q1", "bc547"),
                _passive("R1", "r-axial-4", "100k"),
                _cat_part("R2", "gl5528"),
                _passive("R3", "r-axial-4", "330"),
                _cat_part("D1", "led-5mm", value="White LED"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("R1", "1"), ("R3", "1")), merge_by_name=True),
                SnippetNet("LIGHT", "signal", (("R1", "2"), ("R2", "1"), ("Q1", "2"))),
                SnippetNet("LED_A", "signal", (("R3", "2"), ("D1", "1"))),
                SnippetNet("LED_K", "signal", (("D1", "2"), ("Q1", "1"))),
                SnippetNet("GND", "ground", (("R2", "2"), ("Q1", "3")), merge_by_name=True),
            ),
        ),
        CircuitSnippet(
            id="led-indicator",
            name="LED Power Indicator (5mm + 330Ω)",
            category="light",
            summary="5mm LED with 330Ω current-limiting resistor between +5V and GND.",
            tags=("led", "indicator", "5v"),
            parts=(
                _passive("R1", "r-axial-4", "330"),
                _cat_part("D1", "led-5mm", value="Red LED"),
            ),
            nets=(
                SnippetNet("+5V", "power", (("R1", "1"),), merge_by_name=True),
                SnippetNet("LED_A", "signal", (("R1", "2"), ("D1", "1"))),
                SnippetNet("GND", "ground", (("D1", "2"),), merge_by_name=True),
            ),
        ),
    )


BUILTIN_SNIPPETS: tuple[CircuitSnippet, ...] = _build_builtin_snippets()


# ---------------------------------------------------------------------------
# Serialization (for user-saved snippets in QSettings)
# ---------------------------------------------------------------------------


def snippet_to_json(snippet: CircuitSnippet) -> str:
    payload = {
        "id": snippet.id,
        "name": snippet.name,
        "category": snippet.category,
        "summary": snippet.summary,
        "user": snippet.user,
        "tags": list(snippet.tags),
        "parts": [
            {
                "local_ref": p.local_ref,
                "footprint_id": p.footprint_id,
                "value": p.value,
                "pin_names": [[k, v] for k, v in p.pin_names],
                "pin_roles": [[k, v] for k, v in p.pin_roles],
                "symbol": p.symbol,
                "sheet_offset": [p.sheet_offset.x, p.sheet_offset.y],
                "rotation": p.rotation,
            }
            for p in snippet.parts
        ],
        "nets": [
            {
                "name": n.name,
                "net_class": n.net_class,
                "nodes": [[r, p] for r, p in n.nodes],
                "current_a": n.current_a,
                "voltage_v": n.voltage_v,
                "merge_by_name": n.merge_by_name,
            }
            for n in snippet.nets
        ],
    }
    return json.dumps(payload, ensure_ascii=False)


def snippet_from_json(text: str) -> CircuitSnippet:
    raw = json.loads(text)
    if not isinstance(raw, dict):
        raise ValueError("Snippet JSON must be an object")
    parts: list[SnippetPart] = []
    for p in raw.get("parts", []):
        off = p.get("sheet_offset", [0.0, 0.0])
        rot = int(p.get("rotation", 0))
        rotation: Rotation = cast(Rotation, rot if rot in (0, 90, 180, 270) else 0)
        pin_names = tuple((str(pair[0]), str(pair[1])) for pair in p.get("pin_names", []))
        pin_roles = tuple((str(pair[0]), pair[1]) for pair in p.get("pin_roles", []))
        parts.append(
            SnippetPart(
                local_ref=str(p["local_ref"]),
                footprint_id=str(p["footprint_id"]),
                value=str(p.get("value", "")),
                pin_names=pin_names,
                pin_roles=pin_roles,
                symbol=p.get("symbol"),
                sheet_offset=Point2(float(off[0]), float(off[1])),
                rotation=rotation,
            )
        )
    nets: list[SnippetNet] = []
    for n in raw.get("nets", []):
        nodes = tuple((str(pair[0]), str(pair[1])) for pair in n.get("nodes", []))
        net_class = n.get("net_class", "signal")
        if net_class not in ("signal", "ground", "power"):
            net_class = "signal"
        nets.append(
            SnippetNet(
                name=str(n["name"]),
                net_class=cast(NetClass, net_class),
                nodes=nodes,
                current_a=float(n["current_a"]) if n.get("current_a") is not None else None,
                voltage_v=float(n["voltage_v"]) if n.get("voltage_v") is not None else None,
                merge_by_name=bool(n.get("merge_by_name", False)),
            )
        )
    category = str(raw.get("category", "custom"))
    return CircuitSnippet(
        id=str(raw["id"]),
        name=str(raw["name"]),
        category=_CATEGORY_BEFORE.get(category, category),
        summary=str(raw.get("summary", "")),
        parts=tuple(parts),
        nets=tuple(nets),
        user=bool(raw.get("user", True)),
        tags=tuple(str(tag).strip() for tag in raw.get("tags", ()) if str(tag).strip()),
    )


# ---------------------------------------------------------------------------
# Extraction & Insertion Planning
# ---------------------------------------------------------------------------


def extract_snippet(
    doc: PerfDocument,
    refs: Sequence[str],
    *,
    name: str,
    summary: str = "",
    category: str = "custom",
    tags: Sequence[str] = (),
    snippet_id: str = "",
) -> CircuitSnippet:
    """Create a reusable :class:`CircuitSnippet` from selected references in ``doc``."""
    wanted = set(refs)
    chosen_parts: list[SnippetPart] = []
    for item in circuit_parts(doc):
        if item.ref not in wanted:
            continue
        chosen_parts.append(
            SnippetPart(
                local_ref=item.ref,
                footprint_id=item.footprint_id,
                value=item.value,
                pin_names=item.pin_names,
                pin_roles=item.pin_roles,
                symbol=item.symbol,
            )
        )
    chosen_parts.sort(key=lambda p: p.local_ref)
    kept_refs = {p.local_ref for p in chosen_parts}

    chosen_nets: list[SnippetNet] = []
    for net in doc.nets:
        inside = tuple((n.component_ref, n.pin) for n in net.nodes if n.component_ref in kept_refs)
        if not inside:
            continue
        is_rail = net.net_class in ("ground", "power")
        if len(inside) >= 2 or is_rail:
            chosen_nets.append(
                SnippetNet(
                    name=net.name,
                    net_class=net.net_class,
                    nodes=inside,
                    current_a=net.current_a,
                    voltage_v=net.voltage_v,
                    merge_by_name=is_rail,
                )
            )

    slug = snippet_id or re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-") or "block"
    cleaned_tags = tuple(dict.fromkeys(tag.strip().lower() for tag in tags if tag.strip()))
    return CircuitSnippet(
        id=f"user-{slug}",
        name=name.strip() or "Custom Block",
        category=category,
        summary=summary.strip(),
        parts=tuple(chosen_parts),
        nets=tuple(chosen_nets),
        user=True,
        tags=cleaned_tags,
    )


def _next_free_ref(used: set[str], prefix: str) -> str:
    idx = 1
    while f"{prefix}{idx}" in used:
        idx += 1
    chosen = f"{prefix}{idx}"
    used.add(chosen)
    return chosen


def plan_insert_snippet(doc: PerfDocument, snippet: CircuitSnippet) -> InsertSnippetPayload:
    """Assign collision-free references and net names and build one atomic command payload."""
    used_refs = references_in_use(doc) | {node.component_ref for net in doc.nets for node in net.nodes}
    # Ensure deterministic reference allocation starting from free_reference for each prefix.
    ref_map: dict[str, str] = {}
    parts_payload: list[AddPartPayload] = []
    for part in snippet.parts:
        prefix = _ref_prefix(part.local_ref)
        candidate = free_reference(doc, prefix, unwired=True)
        if candidate in used_refs:
            new_ref = _next_free_ref(used_refs, prefix)
        else:
            new_ref = candidate
            used_refs.add(new_ref)
        ref_map[part.local_ref] = new_ref
        parts_payload.append(
            AddPartPayload(
                ref=new_ref,
                footprint_id=part.footprint_id,
                value=part.value,
                pin_names=part.pin_names,
                pin_roles=part.pin_roles,
                symbol=part.symbol,
            )
        )

    existing_by_name = {net.name.strip().casefold(): net for net in doc.nets}
    used_net_names = set(existing_by_name.keys())
    new_nets: list[AddNetPayload] = []
    connect_existing: list[ConnectPinsPayload] = []

    for snet in snippet.nets:
        mapped_nodes = tuple(
            NetNode(component_ref=ref_map[lref], pin=pin)
            for lref, pin in snet.nodes
            if lref in ref_map
        )
        if not mapped_nodes:
            continue
        key = snet.name.strip().casefold()
        if snet.merge_by_name and key in existing_by_name:
            target = existing_by_name[key]
            connect_existing.append(ConnectPinsPayload(id=target.id, nodes=mapped_nodes))
            continue

        net_name = snet.name
        if net_name.strip().casefold() in used_net_names:
            suffix = 2
            while f"{snet.name}_{suffix}".casefold() in used_net_names:
                suffix += 1
            net_name = f"{snet.name}_{suffix}"
        used_net_names.add(net_name.casefold())
        new_nets.append(
            AddNetPayload(
                name=net_name,
                net_class=snet.net_class,
                nodes=mapped_nodes,
                current_a=snet.current_a,
                voltage_v=snet.voltage_v,
            )
        )

    return InsertSnippetPayload(
        name=snippet.name,
        parts=tuple(parts_payload),
        new_nets=tuple(new_nets),
        connect_existing=tuple(connect_existing),
    )
