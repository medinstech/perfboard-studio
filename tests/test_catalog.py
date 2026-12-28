"""The catalog: real parts by name, each described completely enough to place.

What is pinned here is what would put a wrong board on somebody's bench without a word:
an entry whose names do not cover its package's pins, a transistor whose symbol cannot be
drawn because a leg is misnamed, a diode named backwards, a module whose rows are not the
distance apart its source measured -- and, the other way round, that placing from the
catalog leaves nothing in the document that depends on it.
"""

from __future__ import annotations

import dataclasses

import pytest

from perfboard_studio import persist
from perfboard_studio.catalog import (
    CATALOG,
    CATEGORY_ORDER,
    RANK_NAME_HOLDS,
    catalog_part,
    free_reference,
    package_search_rank,
    part_matches,
    part_rank,
    search_catalog,
    typed_value,
)
from perfboard_studio.footprints import body_extent, get_footprint
from perfboard_studio.mcp.session import BoardSession, SessionError, new_board
from perfboard_studio.model import STANDARD_PITCH_MM
from perfboard_studio.schematic import PinSpec, declared_symbol_kind


@pytest.mark.parametrize("part", CATALOG, ids=lambda part: part.id)
def test_every_entry_is_a_part_that_can_be_placed(part) -> None:
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None, f"{part.id}: {part.footprint_id} names no footprint"
    assert part.id == part.id.strip().lower() and " " not in part.id
    assert part.category in CATEGORY_ORDER
    assert part.reference_prefix.isalpha() and part.reference_prefix.isupper()
    assert part.summary and part.source, f"{part.id} says nothing about itself"
    if part.pin_names:
        # Every lead named, and nothing named that is not a lead: a name on a pin the
        # package does not have is a pinout copied from some other package.
        assert [number for number, _ in part.pin_names] == [pin.number for pin in footprint.pins]
    if part.symbol is not None:
        # The sheet's own question, asked of the entry: would it draw as what it declares?
        named = dict(part.pin_names)
        specs = tuple(PinSpec(pin.number, named.get(pin.number)) for pin in footprint.pins)
        kind, why_not = declared_symbol_kind(part.symbol, specs, footprint)
        assert kind == part.symbol, f"{part.id} would be drawn as a box: {why_not}"


def test_ids_are_unique() -> None:
    ids = [part.id for part in CATALOG]
    assert len(ids) == len(set(ids))


def test_a_diode_is_named_from_its_banded_end() -> None:
    """Pin 1 is the cathode, the banded end -- the registry's convention and KiCad's. A
    zener named the other way round is one soldered in backwards, and conducting."""
    for part in CATALOG:
        if part.category == "diode" and len(part.pin_names) == 2:
            assert dict(part.pin_names) == {"1": "K", "2": "A"}, part.id


def test_the_parts_whose_pinout_is_the_classic_trap_are_pinned_the_way_their_datasheets_say() -> None:
    """The ones people get wrong, spelled out: the same package, different legs."""
    legs = {part.id: tuple(name for _, name in part.pin_names) for part in CATALOG}
    assert legs["bc547"] == ("C", "B", "E")
    assert legs["2n2222a"] == ("E", "B", "C")  # the TO-92 one, not the metal can
    assert legs["2n7000"] == ("S", "G", "D")
    assert legs["bs170"] == ("D", "G", "S")  # the other way round from a 2N7000
    assert legs["7805"] == ("IN", "GND", "OUT")
    assert legs["db107"] == ("+", "-", "AC2", "AC1")
    assert legs["2w10"] == ("+", "AC1", "-", "AC2")  # across from each other, NOT a DB107's
    assert legs["7905"] == ("GND", "IN", "OUT")  # NOT a 7805's
    assert legs["lm317t"] == ("ADJ", "OUT", "IN")
    assert legs["78l05"] == ("OUT", "GND", "IN")
    assert legs["ld1117v33"] == ("GND", "OUT", "IN")  # NOT a 7805's either
    assert legs["mcp1700-3302"] == ("GND", "IN", "OUT")  # NOT a 78L05's
    assert legs["bc337"] == legs["bc327"] == ("C", "B", "E")
    assert legs["cd4017"][2] == "Q0"  # pin 3: the outputs are not in order
    assert (legs["74hc165"][6], legs["74hc165"][8]) == ("~QH", "QH")  # the one to read is 9
    assert legs["irf9540n"] == ("G", "D", "S")


def test_the_chips_whose_supply_is_not_at_the_corners_say_where_it_is() -> None:
    """A quad op-amp is fed on pins 4 and 11, and a split-supply one names its rails V+ and
    V- -- which is what lets ERC hold a TL072's negative rail to a net without asking it to
    be ground."""
    lm324 = dict(catalog_part("lm324").pin_names)  # type: ignore[union-attr]
    assert (lm324["4"], lm324["11"]) == ("VCC", "GND")
    tl072 = dict(catalog_part("tl072").pin_names)  # type: ignore[union-attr]
    assert (tl072["4"], tl072["8"]) == ("V-", "V+")
    max7219 = dict(catalog_part("max7219").pin_names)  # type: ignore[union-attr]
    assert (max7219["4"], max7219["9"], max7219["19"]) == ("GND", "GND", "V+")


def test_a_module_is_a_module_and_its_rows_are_where_its_source_measured_them() -> None:
    expected_rows_mm = {
        "esp32-devkitc": 25.4,
        # Four makers' footprints agree: the rows 1.0 inch apart.
        "esp32-devkit-v1": 25.4,
        "esp32-c3-devkitm-1": 22.86,
        "arduino-nano": 15.24,
        "raspberry-pi-pico": 17.78,
        # By the photograph, against its pins' own pitch.
        "blue-pill": 15.24,
        "wemos-d1-mini": 22.86,
        "pololu-a4988": 12.7,
        "pololu-drv8825": 12.7,
        # DFRobot's drawing has the pins 18.03 mm apart; the grid's nearest is seven holes.
        "dfplayer-mini": 17.78,
        "seeed-xiao-esp32c3": 15.24,
        "esp32-s3-devkitc-1": 22.86,
        "esp32-cam": 22.86,
        "seeed-xiao-rp2040": 15.24,
        # The grid nearest Handsontec's 39.50 mm, which its check says: pads, not pins.
        "lm2596-module": 40.64,
        "sparkfun-tb6612fng": 15.24,
        # SparkFun's Eagle board: its rows at x = 1.27 and 16.51 mm, 0.6 inch apart.
        "sparkfun-pro-mini": 15.24,
        # SparkFun's Pro Micro board, same 0.6 inch rows: x = 1.27 and 16.51 mm.
        "sparkfun-pro-micro": 15.24,
        # Adafruit's Eagle board: its headers at x = 1.27 and 16.51 mm, 0.6 inch apart.
        "adafruit-tca9548a": 15.24,
        # Adafruit's ADS1115 Eagle board: its headers at y = 2.54 and 15.24 mm, 0.5 inch apart.
        "adafruit-ads1115": 12.7,
        # Adafruit's PCF8574 Eagle board: its 1 x 10 and 1 x 6 headers at y = 2.54 and 15.24 mm.
        "adafruit-pcf8574-qt": 12.7,
        # SparkFun's BOB-11722 Eagle board: its 1 x 5 and 1 x 3 headers at y = 26.67 and 1.27 mm, 1 inch apart.
        "sparkfun-encoder-breakout": 25.4,
        # SparkFun's Eagle board: its rows at y = 1.27 and 11.43 mm, 0.4 inch apart.
        "sparkfun-logic-level-converter": 10.16,
        # NodeMCU's Gerbers: its rows at x = +-11.43 mm, 0.9 inch apart.
        "nodemcu-devkit-1.0": 22.86,
        "pololu-drv8833": 10.16,
        # Two headers of four, side by side, at one end of the board.
        "nrf24l01": 2.54,
        # Two ROWS of four across the end of the board: Ai-Thinker's figure 2.1.
        "esp-01": 2.54,
        # SparkFun's Eagle board: its headers at x = 1.27 and 29.21 mm, 1.1 inch apart.
        "sparkfun-hx711": 27.94,
    }
    modules = [part for part in CATALOG if part.category == "module"]
    assert {part.id for part in modules} == set(expected_rows_mm)
    for part in modules:
        footprint = get_footprint(part.footprint_id)
        assert footprint is not None and footprint.body.archetype == "module-board"
        columns = sorted({pin.d_col for pin in footprint.pins})
        rows = sorted({pin.d_row for pin in footprint.pins})
        # A devkit's two columns run down the board; a radio's two rows run across its end.
        lines = columns if len(columns) == 2 else rows
        assert len(lines) == 2, part.id
        assert (lines[1] - lines[0]) * STANDARD_PITCH_MM == pytest.approx(
            expected_rows_mm[part.id]
        ), part.id
        assert part.check, f"{part.id}: a module's estimates have to be said"


@pytest.mark.parametrize("chip", ["ssd1306", "sh1106"])
def test_the_oled_is_two_entries_because_it_is_sold_two_ways(chip: str) -> None:
    """The four-pin OLED is sold with VCC and GND either way round, and the wrong way round
    kills it: two entries named by the order printed on the board, identical but for those
    two pins, and both found by "oled"."""
    first = catalog_part(f"{chip}-i2c-gnd-vcc")
    second = catalog_part(f"{chip}-i2c-vcc-gnd")
    assert first is not None and second is not None
    assert [name for _, name in first.pin_names] == ["GND", "VCC", "SCL", "SDA"]
    assert [name for _, name in second.pin_names] == ["VCC", "GND", "SCL", "SDA"]
    for part in (first, second):
        order = " ".join(name for _, name in part.pin_names)
        assert f"({order})" in part.name and "VCC and GND" in part.check
    assert first.footprint_id == second.footprint_id
    assert {part.id for part in search_catalog(f"{chip} oled")} == {first.id, second.id}
    assert {part.id for part in search_catalog("oled")} == {
        "ssd1306-i2c-gnd-vcc", "ssd1306-i2c-vcc-gnd", "sh1106-i2c-gnd-vcc", "sh1106-i2c-vcc-gnd"}


def test_the_lcd_and_the_ir_receiver_are_pinned_as_their_sources_have_them() -> None:
    """The 16 x 2 LCD as KiCad's WC1602A symbol numbers it, backlight last; the TSOP38238 as
    Vishay's datasheet does."""
    lcd = catalog_part("lcd-1602")
    ir = catalog_part("tsop38238")
    assert lcd is not None and ir is not None
    names = [name for _, name in lcd.pin_names]
    assert names[:6] == ["VSS", "VDD", "VO", "RS", "RW", "E"]
    assert names[6:14] == [f"D{bit}" for bit in range(8)] and names[14:] == ["A", "K"]
    assert [name for _, name in ir.pin_names] == ["OUT", "GND", "VS"]


def test_the_keypad_is_numbered_as_parallax_numbers_it() -> None:
    """Right to left with the keys facing you: pins 1-4 the columns from C4, 5-8 the rows
    from R4 -- so the leftmost lead is R1, as most tutorials wire it."""
    keypad = catalog_part("keypad-4x4")
    assert keypad is not None
    names = dict(keypad.pin_names)
    assert (names["1"], names["4"], names["5"], names["8"]) == ("C4", "C1", "R4", "R1")


def test_the_trimmer_is_a_pot_whose_middle_leg_is_the_wiper() -> None:
    trimmer = catalog_part("bourns-3296w")
    assert trimmer is not None and trimmer.symbol == "potentiometer"
    assert dict(trimmer.pin_names)["2"] == "W"


def test_the_hc_sr04_is_pinned_as_elecfreaks_prints_it() -> None:
    sensor = catalog_part("hc-sr04")
    assert sensor is not None and sensor.category == "sensor"
    assert [name for _, name in sensor.pin_names] == ["VCC", "TRIG", "ECHO", "GND"]
    assert search_catalog("ultrasonic") == [sensor]


def test_the_radios_are_pinned_as_their_sources_number_them() -> None:
    """The nRF24L01+'s 2 x 4 header as KiCad's breakout symbol has it, GND at pin 1; the
    ESP-01's two rows as Ai-Thinker's figure 2.1 and table 2.2 both have them."""
    nrf = catalog_part("nrf24l01")
    esp = catalog_part("esp-01")
    assert nrf is not None and esp is not None
    assert [name for _, name in nrf.pin_names] == [
        "GND", "VCC", "CE", "CSN", "SCK", "MOSI", "MISO", "IRQ"
    ]
    assert [name for _, name in esp.pin_names] == [
        "GND", "IO2", "IO0", "RXD", "TXD", "EN", "RST", "VCC"
    ]
    assert search_catalog("nrf24")[0] is nrf and esp in search_catalog("ESP8266 wifi")[:3]


def test_the_devkitc_is_pinned_like_espressifs_own_tables() -> None:
    """J2 down the left from 3V3 to 5V, J3 down the right from GND to CLK, pin 1 at the
    top left: the numbering is row by row, so the left column is the odd pins."""
    part = catalog_part("esp32-devkitc")
    assert part is not None
    names = dict(part.pin_names)
    assert len(names) == 38
    assert (names["1"], names["2"]) == ("3V3", "GND")
    assert (names["37"], names["38"]) == ("5V", "CLK")
    # Row 14: J2.14 is GND on the left (27), J3.14 the boot pin IO0 on the right (28).
    assert (names["27"], names["28"]) == ("GND", "IO0")


def test_the_nano_right_column_runs_from_vin_to_d13() -> None:
    part = catalog_part("arduino-nano")
    assert part is not None
    names = dict(part.pin_names)
    assert (names["1"], names["2"]) == ("D1/TX", "VIN")
    assert (names["29"], names["30"]) == ("D12", "D13")


def test_search_matches_the_name_the_summary_and_the_kind() -> None:
    assert [part.id for part in search_catalog("bc547")] == ["bc547"]
    assert {part.id for part in search_catalog("esp32")} == {
        "esp32-devkitc", "esp32-devkit-v1", "esp32-c3-devkitm-1", "esp32-s3-devkitc-1",
        "seeed-xiao-esp32c3", "esp32-cam",
    }
    assert all(part.symbol == "pmos" for part in search_catalog("p-channel"))
    assert {part.category for part in search_catalog(category="regulator")} == {"regulator"}
    assert catalog_part("  BC547 ") is catalog_part("bc547")
    assert catalog_part("nothing-like-it") is None


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        # What is printed on the part or the bag: the number with a package letter, a
        # maker's prefix, or both.
        ("LM358N", "lm358"),
        ("NE555P", "ne555"),
        ("74HC595N", "74hc595"),
        ("SN74HC595N", "74hc595"),
        ("L7805CV", "7805"),
        ("LM7805", "7805"),
        ("BC547B", "bc547"),
        # ...or an ordering code after a hyphen, which may start with a digit.
        ("ATtiny85-20PU", "attiny85"),
        ("ATmega328P-PU", "atmega328p"),
        # Hyphens and spaces are not what anybody remembers about a word.
        ("opamp", "lm358"),
        ("op amp", "lm358"),
        ("5v regulator", "7805"),
        ("opto isolator", "pc817"),
        # Words a part is looked for by that its summary does not say.
        ("stepper", "uln2003a"),
        ("28BYJ-48", "uln2003a"),
        ("motor driver", "l293d"),
        ("ds18b20 one wire", "ds18b20"),
        ("attiny", "attiny85"),
        ("rtc", "ds1307"),
        ("led matrix", "max7219"),
        ("3.3V regulator", "ld1117v33"),
        ("LM1117T-3.3", "ld1117v33"),
        ("opamp", "tl072"),
        ("MCP1700-3302E/TO", "mcp1700-3302"),
        ("PCF8574AP", "pcf8574"),
        ("port expander", "mcp23017"),
        ("eeprom", "24lc256"),
        ("adc", "mcp3008"),
        # A first circuit drawn from nothing needs a way to bring power in, in either
        # language.
        ("battery", "battery-9v-clip"),
        ("9V", "battery-9v-clip"),
        ("pil", "battery-aa-holder"),
        ("jack", "dc-jack-panel"),
        ("power", "power-terminal-2"),
        ("supply", "power-header-2"),
        ("servo", "servo-header"),
        ("SG90", "servo-header"),
        ("buzzer", "buzzer-active-12mm"),
        # From the findability sweep: what a beginner types, in either language.
        ("microcontroller", "atmega328p"),
        ("mikrodenetleyici", "attiny85"),
        ("terminal block", "power-terminal-2"),
        ("batarya", "battery-aa-holder"),
        ("adaptör", "dc-jack-panel"),
        ("kızılötesi", "tsop38238"),
        ("voltaj regülatörü", "ld1117v33"),
        ("anahtar", "tact-6x6"),
        ("trimmer", "bourns-3296w"),
        ("trimpot", "bourns-3296w"),
        ("ldr", "gl5528"),
        ("ışık sensörü", "gl5528"),
        ("speaker", "speaker-40mm"),
        ("inductor", "bourns-78f101j"),
        ("bobin", "bourns-78f101j"),
        ("keypad", "keypad-4x4"),
        ("tuş takımı", "keypad-4x4"),
    ],
)
def test_a_part_is_found_by_what_somebody_would_type(typed, found) -> None:
    """Every one of these found nothing before the search learned to read a word the way
    a person types it."""
    assert found in [part.id for part in search_catalog(typed)]


@pytest.mark.parametrize("typed", ["LM350", "LM3580", "BC5470"])
def test_a_different_number_is_not_the_same_part(typed) -> None:
    """A package letter after the number is the same part; another DIGIT is another part --
    an LM350 is a regulator and not an LM35. (A quantity WITH A UNIT -- "10k", "100n" -- is
    a value and finds what takes it: see ``test_a_value_with_its_unit_finds_what_takes_it``.)"""
    assert search_catalog(typed) == []
    assert typed_value(typed) is None


def test_a_part_whose_name_says_it_comes_before_one_whose_summary_does() -> None:
    """"switch" is a push button's name and only a word in the 2N2222A's "switching"."""
    found = [part.id for part in search_catalog("switch")]
    assert found[:2] == ["tact-6x6", "tact-12x12"] and "2n2222a" in found[2:]
    # With nothing typed, nothing moves.
    assert search_catalog("") == list(CATALOG)


@pytest.mark.parametrize(
    ("typed", "category"),
    [("button", "switch"), ("but", "switch"), ("düğme", "switch"), ("anahtar", "switch"),
     ("diode", "diode"), ("regulator", "regulator"), ("relay", "relay"), ("sensor", "sensor")],
)
def test_the_word_for_a_kind_finds_that_kind_first(typed: str, category: str) -> None:
    """A button cell's holder says "button" too, and so does a touch sensor: they stay in the
    list, after every push button."""
    found = [part.category for part in search_catalog(typed)]
    kind = [part for part in CATALOG if part.category == category]
    assert found[: len(kind)] == [category] * len(kind)


def test_the_beginning_of_a_kind_s_word_finds_its_package_before_a_part_that_has_the_letters() -> None:
    capacitor = package_search_rank("cap", "disc-ceramic", names=("Disc ceramic capacitor, 2-hole pitch",))
    resistor = package_search_rank("res", "axial-cylinder", names=("Resistor (axial, 3-hole span)",))
    touch, fuse = catalog_part("adafruit-mpr121"), catalog_part("ptc-radial")
    assert touch is not None and capacitor is not None and capacitor < (part_rank(touch, "cap") or 0)
    assert fuse is not None and resistor is not None and resistor < (part_rank(fuse, "res") or 0)
    # "header" is a word for every connector and the name of one: a JST is not what is meant.
    jst = catalog_part("jst-xh-2")
    pins = package_search_rank("header", "pin-header", names=("Pin header, 1x4",))
    assert jst is not None and pins is not None and pins < (part_rank(jst, "header") or 0)


@pytest.mark.parametrize(
    ("typed", "ohms"), [("100", 100), ("220", 220), ("470", 470), ("4700", 4700), ("10000", 10_000)]
)
def test_a_resistor_is_found_by_its_ohms_alone(typed: str, ohms: int) -> None:
    assert typed_value(typed) == ("resistor", f"{typed}R", ohms)
    resistor = package_search_rank(typed, "axial-cylinder", names=("Resistor (axial, 4-hole span)",))
    assert resistor == 0
    # A TO-220 is still found by its number, after it.
    if typed == "220":
        assert (package_search_rank(typed, "to220", names=("TO-220",)) or 0) > resistor


@pytest.mark.parametrize(
    "typed", ["555", "7805", "7809", "317", "741", "4017", "4051", "1602", "2003", "358", "393", "47", "0", "100000000"]
)
def test_a_number_that_is_a_part_s_is_not_a_resistor_s(typed: str) -> None:
    assert typed_value(typed) is None


def test_a_name_is_named_from_the_start_of_a_word() -> None:
    """"led" is inside "SSD1306 OLED" and names no display: the LEDs come first, a plain
    one at their head, then ten of them in one bar, the MAX7219's matrix modules, "LED matrix" in their names, and the
    chip, whose alias it is, and the OLEDs only after them. And "voltage regulator" names
    the regulators by their kind, which no 7805's own words say."""
    led = [part.id for part in search_catalog("led")]
    assert led[0] == "led-5mm"
    leds = [part.id for part in CATALOG if part.category == "led"]
    assert led[: len(leds)] == leds
    assert led[len(leds) : len(leds) + 4] == ["led-bargraph-10", "max7219-matrix", "max7219-matrix-4", "max7219"]
    assert {"ssd1306-i2c-gnd-vcc", "ssd1306-i2c-vcc-gnd"} <= set(led[len(leds) + 4 :])
    assert search_catalog("voltage regulator")[0].category == "regulator"


def test_the_window_can_hand_the_search_its_own_words_and_its_own_letters() -> None:
    """The Parts panel passes the summary and heading in its own language, and its own
    fold for the Turkish i."""
    lm358 = catalog_part("lm358")
    assert lm358 is not None
    assert not part_matches(lm358, "işlemsel")
    assert part_matches(lm358, "işlemsel yükselteç", also="Çift işlemsel yükselteç")
    # "ISI".lower() is "isi" and "ısı".lower() is "ısı": only the window's fold joins them.
    dotless = str.maketrans({"I": "i", "ı": "i", "İ": "i"})
    assert not part_matches(lm358, "ISI", also="ısı")
    assert part_matches(lm358, "ISI", also="ısı", fold=lambda text: text.translate(dotless).lower())


def test_power_comes_in_on_a_plus_and_a_minus_and_a_battery_is_off_the_board() -> None:
    """Every way in is named + and -, in that order, so the guide's polarity note and the
    net colours have something to read -- but for a pedal's jack, whose centre pin, always
    pin 1, is the minus; a battery and a panel jack are the pads their leads
    land in (``footprints.off_board_mount``), and a battery is BT, not J."""
    for part in CATALOG:
        if part.category == "power":
            first, second = ("-", "+") if part.id == "dc-jack-pedal" else ("+", "-")
            assert part.pin_names == (("1", first), ("2", second)), part.id
    for part_id in ("battery-9v-clip", "battery-aa-holder", "dc-jack-panel"):
        part = catalog_part(part_id)
        assert part is not None and part.footprint_id.startswith("wire-")
    clip = catalog_part("battery-9v-clip")
    assert clip is not None and clip.reference_prefix == "BT"
    session = BoardSession(document=new_board(cols=30, rows=20))
    assert session.add_part("", "", part="battery-9v-clip")["ok"]
    assert session.add_part("", "", part="buzzer-active-12mm")["ok"]
    assert [part.ref for part in session.document.parts] == ["BT1", "BZ1"]


def test_the_parts_of_a_guitar_pedal_are_pinned_as_their_datasheets_say() -> None:
    def legs(part_id: str) -> str:
        part = catalog_part(part_id)
        assert part is not None
        return " ".join(name for _number, name in part.pin_names)

    for jfet in ("j201", "2n5457", "mpf102", "j113"):
        assert legs(jfet) == "D S G", jfet
    assert legs("2n5089") == legs("2n5088") == "E B C"
    # The lugs of a footswitch: 2, 5 and 8 are the common ones, 2-1 5-4 8-7 one way and 2-3 5-6 8-9 the other.
    assert legs("footswitch-3pdt") == "A1 COM1 B1 A2 COM2 B2 A3 COM3 B3"
    assert legs("toggle-dpdt") == "A1 COM1 B1 A2 COM2 B2"
    # A TC1044S goes where a 7660 does, and an LT1054 does not.
    assert legs("tc1044s").split()[1:] == legs("icl7660").split()[1:]
    assert legs("lt1054") == "FB/SD CAP+ GND CAP- VOUT VREF OSC VCC"
    assert legs("pt2399").split()[:4] == ["VCC", "REF", "AGND", "DGND"]
    ota = legs("lm13700").split()
    assert (ota[5], ota[10]) == ("V-", "V+")
    # The two halves of an LM13700 mirror each other: pin n is pin 17 - n of the other one.
    assert [name.replace("1", "2") for name in ota[:5]] == ota[:10:-1]
    mux = legs("cd4053").split()
    assert (mux[13], mux[11], mux[12], mux[10]) == ("ACOM", "AX", "AY", "A")


def test_a_servo_header_has_its_plus_in_the_middle() -> None:
    """As every hobby servo's plug has it: turned round, PWM and - swap, and nothing burns."""
    servo = catalog_part("servo-header")
    assert servo is not None and dict(servo.pin_names) == {"1": "PWM", "2": "+", "3": "-"}


def test_the_songle_relay_is_on_its_own_footprint_and_named_as_kicad_numbers_it() -> None:
    """The relay nearly every hobby board uses, on ``relay-srd`` and never on ``relay-spdt``,
    whose COM is somewhere else; and found by what is printed on it."""
    relay = catalog_part("srd-05vdc-sl-c")
    assert relay is not None and relay.footprint_id == "relay-srd"
    assert dict(relay.pin_names) == {"1": "COM", "2": "COIL", "3": "NO", "4": "NC", "5": "COIL"}
    assert relay.reference_prefix == "K"
    assert [part.id for part in search_catalog("relay")] == [
        "srd-05vdc-sl-c", "srd-12vdc-sl-c", "relay-module-1ch", "relay-module-2ch", "relay-module-4ch"
    ]
    # The one-channel module is that relay on a board, so it comes after it, never first.
    assert [part.id for part in search_catalog("SRD-05VDC-SL-C")] == [
        "srd-05vdc-sl-c", "relay-module-1ch"
    ]
    # The 12 V one is the same package and the same legs.
    twelve = catalog_part("srd-12vdc-sl-c")
    assert twelve is not None
    assert (twelve.footprint_id, twelve.pin_names) == (relay.footprint_id, relay.pin_names)


#: Each RGB LED's legs as its maker draws them: red, the common leg, then green and blue in
#: that maker's order -- Young Sun's and Fedy's green first, Kingbright's blue.
RGB_LEDS = {
    "rgb-led-5mm-cc": ("RA", "K", "GA", "BA"),
    "rgb-led-5mm-ca": ("RK", "A", "GK", "BK"),
    "rgb-led-5mm-cc-kingbright": ("RA", "K", "BA", "GA"),
    "rgb-led-5mm-ca-kingbright": ("RK", "A", "BK", "GK"),
}


@pytest.mark.parametrize("part_id", sorted(RGB_LEDS))
def test_an_rgb_led_says_its_leg_order_in_its_name(part_id: str) -> None:
    """A row that only said "RGB LED, common cathode" would be right for one maker and
    swap two colours for the other, so the order is printed in the name, letter for letter,
    and the guide sends the builder to the LONGEST leg for the common one -- the opposite
    of what "K" means on a two-legged LED."""
    from perfboard_studio.guide import _polarity_note

    led = catalog_part(part_id)
    assert led is not None and led.footprint_id == "led-5mm-rgb"
    names = RGB_LEDS[part_id]
    assert tuple(name for _, name in led.pin_names) == names
    common = names[1]
    assert led.name.endswith(f"(R {common} {names[2][0]} {names[3][0]})")
    assert ("common anode" in led.name) == (common == "A")

    session = BoardSession(document=new_board(cols=12, rows=8, name="rgb"))
    assert session.place_component("", "", "C3", part=part_id)["ok"]
    footprint = get_footprint("led-5mm-rgb")
    assert footprint is not None
    anchor = session.document.components[0].anchor
    holes = tuple(
        (pin.number, dataclasses.replace(anchor, col=anchor.col + pin.d_col))
        for pin in footprint.pins
    )
    note = _polarity_note(footprint, holes, session.document.components[0], board=None)
    kind = "anode" if common == "A" else "cathode"
    assert note == f"Red leg in C3; Common {kind} (the longest leg) in D3"


def test_a_plain_led_is_still_told_by_its_short_leg() -> None:
    """The two-legged LED's names keep the meaning they always had in the guide."""
    from perfboard_studio.guide import _polarity_note

    led = catalog_part("led-5mm")
    assert led is not None and dict(led.pin_names) == {"1": "A", "2": "K"}
    footprint = get_footprint("led-5mm")
    assert footprint is not None
    session = BoardSession(document=new_board(cols=12, rows=8, name="led"))
    assert session.place_component("", "", "C3", part="led-5mm")["ok"]
    anchor = session.document.components[0].anchor
    holes = (("1", anchor), ("2", dataclasses.replace(anchor, col=anchor.col + 1)))
    note = _polarity_note(footprint, holes, session.document.components[0], board=None)
    assert note == "Anode (long lead) in C3; Cathode (short lead, flat on the rim) in D3"


def test_a_4000_series_gate_is_not_pinned_like_a_74hc_one() -> None:
    """The mistake a 74HC00 drawn on a CD4011's pins makes: two of its four outputs are on
    the inside of the 4000-series package, pins 4 and 11, where the 74HC has an input."""
    outputs = {}
    for part_id in ("74hc00", "74hc08", "74hc32", "74hc86", "cd4001", "cd4011", "cd4071", "cd4081", "cd4093", "74hc02"):
        part = catalog_part(part_id)
        assert part is not None
        outputs[part_id] = {number for number, name in part.pin_names if name.endswith("Y")}
    assert outputs["74hc00"] == outputs["74hc08"] == outputs["74hc32"] == outputs["74hc86"]
    assert outputs["74hc00"] == {"3", "6", "8", "11"}
    assert {"3", "4", "10", "11"} == outputs["cd4011"] == outputs["cd4093"] == outputs["cd4001"] == outputs["cd4071"] == outputs["cd4081"]
    assert outputs["74hc02"] == {"1", "4", "10", "13"}, "the 74HC02 begins with an output"


#: Kingbright's circuit diagrams, segment by segment: which pin lights it.
ONE_DIGIT = {"a": "7", "b": "6", "c": "4", "d": "2", "e": "1", "f": "9", "g": "10", "DP": "5"}
FOUR_DIGITS = {"a": "11", "b": "7", "c": "4", "d": "2", "e": "1", "f": "10", "g": "5", "DP": "3",
               "DIG1": "12", "DIG2": "9", "DIG3": "8", "DIG4": "6"}


@pytest.mark.parametrize(
    ("part_id", "segments", "common"),
    [
        ("sa56-11", ONE_DIGIT, ("CA", {"3", "8"})),
        ("sc56-11", ONE_DIGIT, ("CC", {"3", "8"})),
        ("ca56-12", FOUR_DIGITS, None),
        ("cc56-12", FOUR_DIGITS, None),
    ],
)
def test_a_seven_segment_display_lights_the_segment_its_datasheet_says(
    part_id: str, segments: dict[str, str], common: tuple[str, set[str]] | None
) -> None:
    """A segment on the wrong pin is a digit that shows the wrong number and looks right on
    the screen. Lower-case, as Kingbright prints them -- and so never read as an LED's "A"
    by the guide or ERC."""
    display = catalog_part(part_id)
    assert display is not None and display.footprint_id.endswith("-ccw")
    names = dict(display.pin_names)
    assert {name: number for number, name in names.items() if name in segments} == segments
    if common is not None:
        name, pins = common
        assert {number for number, said in names.items() if said == name} == pins
    assert set(names.values()) <= set(segments) | {"CA", "CC"}
    assert ("anode" in display.name) == part_id.startswith(("sa", "ca"))


def test_a_free_reference_counts_the_board_and_the_design() -> None:
    session = BoardSession(document=new_board(cols=20, rows=12))
    session.place_component("Q1", "to92", "C3")
    session.add_part("Q2", "to92")
    assert free_reference(session.document, "Q") == "Q3"
    assert free_reference(session.document, "U") == "U1"


# ----------------------------------------------------------------- through the session


def test_placing_a_catalog_part_fills_everything_in() -> None:
    session = BoardSession(document=new_board(cols=30, rows=20))
    assert session.place_component("", "", "C4", part="bc547")["ok"]
    assert session.place_component("", "", "J4", part="7805")["ok"]
    q1, u1 = session.document.components
    assert (q1.ref, q1.value, q1.footprint_id, q1.symbol) == ("Q1", "BC547", "to92", "npn")
    assert dict(q1.pin_names) == {"1": "C", "2": "B", "3": "E"}
    # A 7805 is a TO-220 and it is not a transistor.
    assert (u1.ref, u1.value, u1.symbol) == ("U1", "7805", "regulator")


def test_anything_given_explicitly_wins_over_the_catalog() -> None:
    session = BoardSession(document=new_board(cols=30, rows=20))
    assert session.place_component(
        "T7", "", "C4", value="BC547B", pin_names={"2": "BASE"}, part="bc547"
    )["ok"]
    (part,) = session.document.components
    assert (part.ref, part.value) == ("T7", "BC547B")
    assert dict(part.pin_names) == {"2": "BASE"}


def test_a_catalog_part_can_go_in_the_design_before_the_board() -> None:
    session = BoardSession(document=new_board(cols=30, rows=20))
    assert session.add_part("", "", part="irf9540n")["ok"]
    (part,) = session.document.parts
    assert (part.ref, part.footprint_id, part.symbol) == ("Q1", "to220", "pmos")


def test_an_unknown_catalog_part_is_a_clear_error() -> None:
    session = BoardSession(document=new_board(cols=30, rows=20))
    with pytest.raises(SessionError, match="list_catalog"):
        session.place_component("", "", "C4", part="bc999")


def test_list_catalog_says_what_to_check_only_when_there_is_something() -> None:
    session = BoardSession()
    rows = {row["id"]: row for row in session.list_catalog()}
    assert len(rows) == len(CATALOG)
    assert "check" in rows["esp32-devkitc"] and "check" not in rows["ne555"]
    assert rows["bc547"]["pin_names"] == {"1": "C", "2": "B", "3": "E"}
    assert {row["category"] for row in session.list_catalog(category="module")} == {"module"}
    with pytest.raises(SessionError, match="category"):
        session.list_catalog(category="valves")


def test_nothing_in_the_document_refers_back_to_the_catalog() -> None:
    """A board built from the catalog is byte for byte the board built by hand: it opens
    the same on a machine whose catalog has never heard of the part, and an entry corrected
    later never silently changes a board already drawn."""
    from_catalog = BoardSession(document=new_board(cols=30, rows=20, name="x"))
    from_catalog.place_component("", "", "C4", part="bc547")
    by_hand = BoardSession(document=new_board(cols=30, rows=20, name="x"))
    by_hand.place_component(
        "Q1", "to92", "C4", value="BC547", pin_names={"1": "C", "2": "B", "3": "E"}, symbol="npn"
    )

    built, typed = from_catalog.document.components[0], by_hand.document.components[0]
    assert dataclasses.replace(built, id="c") == dataclasses.replace(typed, id="c")
    # And the file says nothing more than the part: no catalog id, nothing to resolve.
    text = persist.serialize_document(from_catalog.document)
    assert "bc547" not in text and "catalog" not in text


def test_the_thermistor_is_drawn_at_the_most_its_datasheet_allows_and_says_it_is_not_a_seat() -> None:
    """APR's MF52, model A: a bead at most 3.8 x 2.5 on wires 2.5 +-0.5 mm apart. Its drawing
    prints no bead length and is not to scale, so the height is the L1 maximum (9.5), and
    the note says it is a ceiling the builder lowers, not a seat the part sits in."""
    part = catalog_part("ntc-mf52")
    assert part is not None
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None
    assert [(pin.d_col, pin.d_row) for pin in footprint.pins] == [(0, 0), (1, 0)]
    extent = body_extent(footprint, STANDARD_PITCH_MM)
    assert (extent.size_x, extent.size_y) == (3.8, 2.5)
    assert footprint.body_height == 9.5
    assert abs(STANDARD_PITCH_MM - 2.5) <= 0.5, "the holes must be inside the drawing's tolerance"
    assert "yours to choose" in part.check and "not a seat" in part.source


def test_the_tilt_switch_is_drawn_at_its_datasheets_maxima_and_its_lead_arithmetic_is_true() -> None:
    """Bailin's SW-520D: 5.2 +0.3 across and 11.5 +0.4 long, leads 0.6 mm and 2.4 mm apart.
    The footprint carries the maxima, and what the catalog says about the 2.4 against the
    2.54 holes is checked here by doing the sum, not by repeating the sentence."""
    part = catalog_part("sw-520d")
    assert part is not None
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None
    assert [(pin.d_col, pin.d_row) for pin in footprint.pins] == [(0, 0), (1, 0)]
    extent = body_extent(footprint, STANDARD_PITCH_MM)
    assert (extent.size_x, extent.size_y) == (5.5, 5.5)
    assert footprint.body_height == 11.9
    off_by = (STANDARD_PITCH_MM - 2.4) / 2
    spare = (1.0 - 0.6) / 2
    assert round(off_by, 2) == 0.07 and off_by < spare
    assert "0.07 mm" in part.check and "0.2 mm" in part.check


def test_the_rv09_courtyard_covers_its_lugs_and_its_pin_arithmetic_is_true() -> None:
    """The Alps RK09K drawing the RV09 is drawn from: lugs 10.6 mm outer to outer, 2.1 mm
    deep, 7 mm from the pin row; the frame 5.5 mm past the shaft's axis; pins 2.5 mm apart.
    The footprint has to hold the whole of the part, lugs included, and the lug and pin
    lengths the check quotes have to be the ones that make its sentence true."""
    part = catalog_part("rv09-pot")
    assert part is not None
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None
    assert [(pin.d_col, pin.d_row) for pin in footprint.pins] == [(0, 0), (1, 0), (2, 0)]
    extent = body_extent(footprint, STANDARD_PITCH_MM)
    assert (extent.size_x, extent.size_y) == (10.6, 12.5)
    assert footprint.body_height == 20
    left = extent.centre_x - extent.size_x / 2
    right = extent.centre_x + extent.size_x / 2
    top = extent.centre_y - extent.size_y / 2
    bottom = extent.centre_y + extent.size_y / 2
    centre_x = STANDARD_PITCH_MM  # the middle pin, which is the pin row's centre
    for side in (-1, 1):
        edge = centre_x + side * 10.6 / 2
        assert left <= edge <= right
    assert top <= -7 - 2.1 / 2 and bottom >= -7 + 2.1 / 2
    assert top <= -(7 + 5.5) <= bottom
    # The lugs are longer than the pins, so left on they stand the frame off the board.
    assert pytest.approx(0.6) == 3.8 - 3.2
    assert abs(2 * 2.5 - 2 * STANDARD_PITCH_MM) == pytest.approx(0.08)
    assert "0.6 mm" in part.check and "0.04 mm" in part.check
    assert "ASSUMPTION" in part.source and "RK09K" in part.source


def test_the_ec11_courtyard_covers_its_switch_pins_and_pegs_that_fit_no_hole() -> None:
    """Alps EC11: only A, C, B are on the grid. D and E (5 mm apart, 14.5 mm out) and the
    two pegs (12.5 mm outer to outer, 7.5 mm out) fit no hole, so the courtyard has to hold
    them for DRC, and the arithmetic the check quotes has to come out as it says."""
    part = catalog_part("ec11-encoder")
    assert part is not None
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None
    assert [(pin.d_col, pin.d_row) for pin in footprint.pins] == [(0, 0), (1, 0), (2, 0)]
    assert [name for _, name in part.pin_names] == ["A", "C", "B"]
    extent = body_extent(footprint, STANDARD_PITCH_MM)
    assert (extent.size_x, extent.size_y) == (12.5, 14.5)
    assert footprint.body_height == 24.5
    left = extent.centre_x - extent.size_x / 2
    right = extent.centre_x + extent.size_x / 2
    top = extent.centre_y - extent.size_y / 2
    bottom = extent.centre_y + extent.size_y / 2
    centre_x = STANDARD_PITCH_MM
    assert left <= centre_x - 12.5 / 2 and centre_x + 12.5 / 2 <= right
    assert left <= centre_x - 5 / 2 and centre_x + 5 / 2 <= right
    assert top <= -14.5 and bottom >= -7.5
    # Neither D and E's row nor the pegs' land on a row of holes: that is why they are cut.
    assert min(abs(14.5 - n * STANDARD_PITCH_MM) for n in range(7)) > 0.2
    assert round(6 * STANDARD_PITCH_MM - 14.5, 2) == 0.74
    assert "0.74 mm" in part.check and "0.04 mm" in part.check
    assert "KY-040" in part.check


def _guide_notes(part_id: str, language: str) -> list[str]:
    """The notes of the one part step in a guide for a board with only this part on it."""
    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.guide import DEFAULT_GUIDE_OPTIONS, PartStep, build_guide
    from perfboard_studio.model import ComponentInstance, DocumentMeta, HoleCoord, PerfDocument

    part = catalog_part(part_id)
    assert part is not None
    component = ComponentInstance(
        id="c1", ref="U1", value=part.placed_value, footprint_id=part.footprint_id,
        pin_names=part.pin_names, anchor=HoleCoord(8, 14),
    )
    doc = PerfDocument(
        meta=DocumentMeta(name="fitting", created="", modified=""),
        board=new_board(cols=30, rows=20).board, components=(component,),
    )
    options = dataclasses.replace(DEFAULT_GUIDE_OPTIONS, language=language)
    guide = build_guide(doc, footprint_lookup(), options)
    (step,) = [s for phase in guide.phases for s in phase.steps if isinstance(s, PartStep)]
    return list(step.notes)


@pytest.mark.parametrize(
    ("part_id", "english", "turkish"),
    [
        ("rv09-pot", "lugs on the sides of its frame are 3.8 mm long against the pins' 3.2 mm",
         "tırnak pinlerin 3.2 mm'sine karşılık 3.8 mm uzundur"),
        ("ec11-encoder", "D and E are 14.5 mm from the other pins, 0.74 mm off a row",
         "D ve E diğer pinlerden 14.5 mm uzaktadır, bir delik sırasından 0.74 mm"),
        ("sw-520d", "Its leads are 2.4 mm apart and the holes 2.54: each ends 0.07 mm off",
         "Bacakları 2.4 mm arayla durur, delikler 2.54 mm: her biri deliğinden 0.07 mm"),
    ],
)
def test_the_guide_says_what_to_do_to_these_parts_before_they_fit(
    part_id: str, english: str, turkish: str
) -> None:
    """One sentence each, with the footprint's own figures, in both languages -- and the
    other language's sentence does not leak into either."""
    in_english = _guide_notes(part_id, "en")
    in_turkish = _guide_notes(part_id, "tr")
    assert len([n for n in in_english if english in n]) == 1, in_english
    assert len([n for n in in_turkish if turkish in n]) == 1, in_turkish
    assert not [n for n in in_turkish if english in n]


def test_only_the_three_parts_that_need_it_have_a_fitting_note_and_each_is_a_catalog_part() -> None:
    from perfboard_studio.footprints import FITTING_NOTES, fitting_note

    ids = {"rv09-pot", "ec11-encoder", "sw-520d"}
    carried = {part.id for part in CATALOG if (fp := get_footprint(part.footprint_id)) and fitting_note(fp)}
    assert carried == ids
    assert set(FITTING_NOTES) == {catalog_part(i).footprint_id for i in ids}  # type: ignore[union-attr]


def test_the_fitting_note_figures_are_the_sums_the_catalog_check_does() -> None:
    from perfboard_studio.footprints import FITTING_NOTES

    def facts(part_id: str) -> dict[str, float]:
        part = catalog_part(part_id)
        assert part is not None
        return dict(FITTING_NOTES[part.footprint_id].facts)

    rv09 = facts("rv09-pot")
    assert round(rv09["lug"] - rv09["pin"], 2) == rv09["gap"]
    ec11 = facts("ec11-encoder")
    assert round(6 * STANDARD_PITCH_MM - ec11["out"], 2) == ec11["off"]
    sw = facts("sw-520d")
    assert round((sw["pitch"] - sw["lead"]) / 2, 2) == sw["off"]
    assert sw["pitch"] == STANDARD_PITCH_MM


def test_the_4n35_is_named_as_vishays_top_view_names_it() -> None:
    """Vishay 81181 page 1, top view: A, C, NC down the left (pins 1 to 3), E, C, B up the
    right (4 to 6), so the base sits across from the anode and NC across from the emitter."""
    part = catalog_part("4n35")
    assert part is not None
    assert dict(part.pin_names) == {
        "1": "A", "2": "K", "3": "NC", "4": "E", "5": "C", "6": "B"
    }
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None
    where = {pin.number: (pin.d_col, pin.d_row) for pin in footprint.pins}
    assert where["1"][1] == where["6"][1] and where["3"][1] == where["4"][1]
    assert where["1"][0] == where["2"][0] == where["3"][0] != where["4"][0]
    assert "81181" in part.source


def test_the_tmp36_is_pinned_like_the_lm35_and_its_offset_sum_is_true() -> None:
    """Analog Devices draws the TMP36's TO-92 from below -- +VS, VOUT, GND -- exactly as TI
    draws the LM35's, so the two read alike from the flat face; and 750 mV at 25 degrees on
    10 mV a degree is 500 mV at zero, the number the check tells the builder to subtract."""
    tmp36, lm35 = catalog_part("tmp36"), catalog_part("lm35")
    assert tmp36 is not None and lm35 is not None
    assert tmp36.footprint_id == lm35.footprint_id == "to92"
    assert tmp36.pin_names == lm35.pin_names
    assert [name for _, name in tmp36.pin_names] == ["+VS", "VOUT", "GND"]
    assert 750 - 25 * 10 == 500
    assert "500 mV" in tmp36.check and "from below" in tmp36.check


def test_the_hc49us_crystal_is_drawn_at_abracons_maxima_and_its_lead_arithmetic_is_true() -> None:
    """Abracon ABL: 11.5 x 5.0 x 3.5 mm, legs 0.457 mm and 4.88 +-0.20 mm apart. The two
    holes two columns over are 5.08 apart; the sums in the check are done here."""
    part = catalog_part("crystal-hc49us")
    assert part is not None
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None
    assert [(pin.d_col, pin.d_row) for pin in footprint.pins] == [(0, 0), (2, 0)]
    extent = body_extent(footprint, STANDARD_PITCH_MM)
    assert (extent.size_x, extent.size_y) == (11.5, 5.0)
    assert footprint.body_height == 3.5
    nominal = (2 * STANDARD_PITCH_MM - 4.88) / 2
    worst = (2 * STANDARD_PITCH_MM - (4.88 - 0.20)) / 2
    spare = (1.0 - 0.457) / 2
    assert round(nominal, 2) == 0.10 and round(worst, 2) == 0.20 and round(spare, 2) == 0.27
    assert worst < spare
    assert "0.10 mm" in part.check and "0.27 mm" in part.check
    # Not the tall can: that is the other footprint, and each entry says which is which.
    assert part.footprint_id != "xtal-hc49"
    assert "LOW can" in part.check and "HC-49/U" in part.check


def test_the_dc_motor_is_two_wires_off_the_board_and_its_figures_are_pololus() -> None:
    """Off the board, so only the pads its wires land in: the motor has no body to measure
    and no drawing was found for the kit ones. The stall figure the check warns with is the
    source's, in the unit the check uses."""
    part = catalog_part("dc-motor-130")
    assert part is not None
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and footprint.body.archetype == "flying-leads"
    assert len(footprint.pins) == 2
    assert [name for _, name in part.pin_names] == ["A", "B"]
    assert "2100 mA" in part.source and 2100 / 1000 == 2.1 and "2.1 A" in part.check
    assert "dc-motor-130" in [found.id for found in search_catalog("motor")][:8]
    assert next(found.id for found in search_catalog("dc motor")) == "dc-motor-130"


def test_the_l298n_board_is_a_header_in_the_order_a_sellers_photo_labels_it() -> None:
    """No drawing of the board exists: only the signal header, from ENA at one end to ENB at
    the other as the seller's photograph labels it, and no body. The motor and supply
    terminals are the board's own and the check says so."""
    part = catalog_part("l298n-board")
    assert part is not None
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and footprint.body.archetype == "pin-header"
    assert [name for _, name in part.pin_names] == ["ENA", "IN1", "IN2", "IN3", "IN4", "ENB"]
    assert "shillehtek.com" in part.source and "no drawing" in part.source
    assert "screw terminals" in part.check and "5V jumper" in part.check


def test_the_rc522_header_is_numbered_from_the_vcc_end_as_the_photo_prints_it() -> None:
    """Two pinout images, one row: 1 to 8 from the VCC end (the seller's photo prints the
    numbers over the header). The same row from the other end is the order a tutorial
    writes, and the check says so rather than leaving a builder to guess which end."""
    part = catalog_part("rc522-module")
    assert part is not None
    names = [name for _, name in part.pin_names]
    assert names == ["3.3V", "RST", "GND", "IRQ", "MISO", "MOSI", "SCK", "SDA"]
    assert names[::-1][0] == "SDA"  # the other end's first, which the check mentions
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and len(footprint.pins) == 8
    assert "components101" in part.source and "shillehtek" in part.source
    assert "3.3 V, not 5 V" in part.check and "SDA first" in part.check


def test_the_tall_crystal_is_the_registrys_can_and_says_it_is_not_the_kit_one() -> None:
    """The HC-49/U is the footprint the registry already draws, 13.46 mm tall, and its entry
    says so in words, and sends the owner of the low kit crystal to the other one."""
    tall, low = catalog_part("crystal-hc49u"), catalog_part("crystal-hc49us")
    assert tall is not None and low is not None
    assert tall.footprint_id == "xtal-hc49"
    footprint = get_footprint(tall.footprint_id)
    assert footprint is not None and footprint.body_height == 13.46
    assert "TALL" in tall.check and "HC-49/US" in tall.check
    assert "No maker drawing" in tall.source
    assert footprint.body_height > (get_footprint(low.footprint_id) or footprint).body_height


def test_sensor_board_3pin_has_the_names_the_joy_it_manual_gives() -> None:
    """Pin names and order are the manual's (names only, no text copied); the source says so."""
    part = catalog_part("sensor-board-3pin")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["S", "+", "-"]
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and len(footprint.pins) == 3
    assert "Joy-IT SensorKit X40 manual" in part.source
    assert "+ - and others - + S" in part.check
    assert "silkscreen" in part.check
    assert part in search_catalog("KY-018")
    assert part in search_catalog("photoresistor module")
    assert part in search_catalog("KY-003")


def test_sensor_board_4pin_has_the_names_the_joy_it_manual_gives() -> None:
    """Pin names and order are the manual's (names only, no text copied); the source says so."""
    part = catalog_part("sensor-board-4pin")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["D0", "+", "-", "A0"]
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and len(footprint.pins) == 4
    assert "Joy-IT SensorKit X40 manual" in part.source
    assert "trimmer" in part.check
    assert "inverted" in part.check
    assert part in search_catalog("KY-026")
    assert part in search_catalog("KY-038")
    assert part in search_catalog("flame sensor module")


def test_ky_009_rgb_led_has_the_names_the_joy_it_manual_gives() -> None:
    """Pin names and order are the manual's (names only, no text copied); the source says so."""
    part = catalog_part("ky-009-rgb-led")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["GND", "G", "R", "B"]
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and len(footprint.pins) == 4
    assert "Joy-IT SensorKit X40 manual" in part.source
    assert "KY-016 puts red first" in part.check
    assert "180 ohm" in part.check
    assert part in search_catalog("KY-009")


def test_ky_016_rgb_led_has_the_names_the_joy_it_manual_gives() -> None:
    """Pin names and order are the manual's (names only, no text copied); the source says so."""
    part = catalog_part("ky-016-rgb-led")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["GND", "R", "G", "B"]
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and len(footprint.pins) == 4
    assert "Joy-IT SensorKit X40 manual" in part.source
    assert "KY-009 puts green first" in part.check
    assert "180 ohm" in part.check
    assert part in search_catalog("KY-016")


def test_ky_011_two_colour_led_has_the_names_the_joy_it_manual_gives() -> None:
    """Pin names and order are the manual's (names only, no text copied); the source says so."""
    part = catalog_part("ky-011-two-colour-led")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["G", "R", "GND"]
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and len(footprint.pins) == 3
    assert "Joy-IT SensorKit X40 manual" in part.source
    assert "KY-029" in part.check
    assert "220 ohm" in part.check
    assert part in search_catalog("KY-011")
    assert part in search_catalog("KY-029")


def test_ky_053_ads1115_has_the_names_the_joy_it_manual_gives() -> None:
    """Pin names and order are the manual's (names only, no text copied); the source says so."""
    part = catalog_part("ky-053-ads1115")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["VDD", "GND", "SCL", "SDA", "ADDR", "ALRT", "A0", "A1", "A2", "A3"]
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and len(footprint.pins) == 10
    assert "Joy-IT SensorKit X40 manual" in part.source
    assert "VDD at the top" in part.check
    assert "ADDR and ALRT" in part.check
    assert part in search_catalog("KY-053")
    assert part in search_catalog("ADS1115")


def test_ky_051_level_shifter_has_the_names_the_joy_it_manual_gives() -> None:
    """Pin names and order are the manual's (names only, no text copied); the source says so."""
    part = catalog_part("ky-051-level-shifter")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["VCCb", "VCCa", "B1", "A1", "B2", "A2", "B3", "A3", "B4", "A4", "OE", "GND"]
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and len(footprint.pins) == 12
    assert "Joy-IT SensorKit X40 manual" in part.source
    assert "in pairs" in part.check
    assert "higher than or equal to VCCa" in part.check
    assert part in search_catalog("KY-051")
    assert part in search_catalog("level shifter")


def test_a_bare_ky_alias_is_never_next_to_another_ky_alias() -> None:
    """``part_rank`` squeezes a part's names into one run of letters and digits, so "KY-010"
    followed by "KY-012" spells "10k" and the part answers a search for a 10k resistor. A
    part with several KY numbers writes each with a word after it, "KY-018 photoresistor"."""
    import re

    for part in CATALOG:
        for before, after in zip(part.aliases, part.aliases[1:], strict=False):
            assert not (re.fullmatch(r"KY-\d{3}", before) and after.startswith("KY")), (
                part.id,
                before,
                after,
            )


def test_the_ky_051_is_wired_by_label_and_is_not_the_boards_shape() -> None:
    """The real board has two rows of six on opposite edges; the 2 x 6 header only lists its
    twelve wires in pairs, and the check says so rather than drawing a plug-in footprint."""
    part = catalog_part("ky-051-level-shifter")
    assert part is not None
    assert "opposite edges" in part.check and "not its shape" in part.check


def test_the_piezo_disc_is_two_wires_with_no_polarity_claimed() -> None:
    """Off the board, so only its wires. The lead colours are what the catalog shows, and the
    note and check say exactly that: no polarity is marked, none is claimed."""
    part = catalog_part("piezo-disc-7bb")
    assert part is not None
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and footprint.body.archetype == "flying-leads"
    assert [name for _, name in part.pin_names] == ["Red", "Black"]
    assert "marks no polarity" in part.check and "marks no polarity" in part.source
    assert "ASSUMPTION" in part.source and "27 mm" in part.source
    assert "p37e.ashx" in part.source
    # "piezo disc" and "7BB" find it; the bare word still leads to the buzzers' aliases too.
    assert next(found.id for found in search_catalog("piezo disc")) == "piezo-disc-7bb"
    assert next(found.id for found in search_catalog("7BB")) == "piezo-disc-7bb"
    assert "piezo" not in part.aliases


def test_the_slide_switch_is_drawn_at_its_frame_and_says_the_lever_is_not() -> None:
    """The Vimex drawing gives no lever height, so the body stops at the frame (3.5 mm) and the
    note says DRC cannot see the lever. Three pins, the common in the middle."""
    part = catalog_part("ss-12d00")
    assert part is not None
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and footprint.body_height == 3.5
    assert [name for _, name in part.pin_names] == ["A", "COM", "B"]
    assert "NOT counted" in part.source and "component-too-tall" in part.source
    assert "Vimex" in part.source
    assert next(found.id for found in search_catalog("slide switch")) == "ss-12d00"


def test_the_reed_switch_leaves_its_leads_room_to_bend() -> None:
    """The glass is 14 mm and the leads need 2 mm clear at each end, so the holes are the next
    whole pitch count past 18 mm: eight, 20.32 mm. Five holes (12.7 mm) was shorter than the
    glass itself."""
    part = catalog_part("reed-switch-glass")
    assert part is not None
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None and footprint.body.archetype == "axial-cylinder"
    assert footprint.body.dims["length"] == 14.0 and footprint.body.dims["diameter"] == 2.2
    first, second = footprint.pins
    span_mm = (second.d_col - first.d_col) * STANDARD_PITCH_MM
    assert span_mm == pytest.approx(20.32)
    assert (span_mm - 14.0) / 2 >= 2.0
    assert 7 * STANDARD_PITCH_MM < 18.0 <= span_mm
    assert "at least 2 mm from the glass" in part.check
    assert "KSK-1A66" in part.source
    assert next(found.id for found in search_catalog("reed switch")) == "reed-switch-glass"


def test_the_words_people_type_for_a_sensor_board_find_the_board_that_has_its_pins() -> None:
    """Soil moisture, rain, MQ-2 and sound boards share the 4-pin header's pin set, and a water
    level board the 3-pin one, so they are found by their names, not given entries of their own
    (the order differs between sellers and the check says so)."""
    four = "sensor-board-4pin"
    for words in (
        "FC-28",
        "YL-69",
        "MQ-2",
        "gas sensor",
        "rain sensor",
        "KY-037",
        "toprak nem",
        "yağmur sensörü",
        "gaz sensörü",
    ):
        assert next(found.id for found in search_catalog(words)) == four, words
    for words in ("water level", "water level sensor", "su seviye"):
        assert next(found.id for found in search_catalog(words)) == "sensor-board-3pin", words
    part = catalog_part(four)
    assert part is not None
    assert "DOUT AOUT GND VCC" in part.check and "VCC GND D0 A0" in part.check


def test_a_part_named_for_what_was_typed_comes_before_the_generic_board_that_lists_it() -> None:
    """"soil moisture" is in the generic 4-pin board's aliases and in SparkFun's soil sensor's
    own name: the part that is called that comes first, the generic board stays found."""
    for words in ("soil moisture", "soil moisture sensor", "soil"):
        found = [part.id for part in search_catalog(words)]
        # On its cable first: its fingers stand in the soil, not over the board.
        assert found[:2] == ["sparkfun-soil-moisture-cable", "sparkfun-soil-moisture"], words
        assert "sensor-board-4pin" in found, words
    # A word the exact part's name does not hold still finds the generic board first.
    assert next(found.id for found in search_catalog("YL-69")) == "sensor-board-4pin"


def test_the_tiny_rtc_says_what_ds_is_instead_of_calling_it_a_signal() -> None:
    part = catalog_part("ds1307-tiny-rtc")
    assert part is not None
    assert [name for _, name in part.pin_names] == [
        "SQ", "DS", "SCL", "SDA", "VCC", "GND", "BAT",
    ]
    assert "main supply's plus through 3.3 kOhm" in part.check
    assert "iarduino" in part.source
    assert next(found.id for found in search_catalog("tiny rtc")) == "ds1307-tiny-rtc"


def test_the_power_modules_are_wires_named_as_printed() -> None:
    """Off the board on their pads' wires: no body, and each pad as its source prints it."""
    expected = {
        "tp4056-module": ["IN+", "IN-", "OUT+", "OUT-", "B+", "B-"],
        "mt3608-boost": ["VIN+", "VIN-", "VOUT+", "VOUT-"],
        "xl6009-boost": ["IN+", "IN-", "OUT+", "OUT-"],
        "ams1117-33-module": ["VIN", "GND", "OUT"],
    }
    for part_id, names in expected.items():
        part = catalog_part(part_id)
        assert part is not None, part_id
        footprint = get_footprint(part.footprint_id)
        assert footprint is not None and footprint.body.archetype == "flying-leads", part_id
        assert [name for _, name in part.pin_names] == names, part_id
    tp4056 = catalog_part("tp4056-module")
    assert tp4056 is not None
    assert "not the same wire as B-" in tp4056.check
    assert next(found.id for found in search_catalog("TP4056")) == "tp4056-module"
    assert next(found.id for found in search_catalog("MT3608")) == "mt3608-boost"
    assert next(found.id for found in search_catalog("XL6009")) == "xl6009-boost"
    assert next(found.id for found in search_catalog("AMS1117")) == "ams1117-33-module"


def test_adafruits_sensor_breakouts_are_headers_in_the_silkscreens_order() -> None:
    """Read off each board's own Eagle file: pad 1 first, every name as the silkscreen prints it
    (the regulators' outputs, 3Vo and 2v8, included, because they are pads on the header)."""
    expected = {
        "adafruit-bh1750": (["VIN", "3Vo", "GND", "SCL", "SDA", "ADDR"], "Adafruit-BH1750-PCB"),
        "adafruit-aht20": (["VIN", "GND", "SCL", "SDA"], "Adafruit-AHT20-PCB"),
        "adafruit-vl53l0x": (
            ["VIN", "2v8", "GND", "GPIO", "SHDN", "SCL", "SDA"],
            "Adafruit-VL53L0X-ToF-Distance-Sensor-PCB",
        ),
        "adafruit-mpr121": (
            ["VIN", "3Vo", "GND", "ADDR", "SDA", "SCL", "IRQ"],
            "Adafruit-MPR121-PCB",
        ),
    }
    for part_id, (names, repo) in expected.items():
        part = catalog_part(part_id)
        assert part is not None, part_id
        assert [name for _, name in part.pin_names] == names, part_id
        assert repo in part.source, part_id
        assert part.value is not None and part_id in {
            found.id for found in search_catalog(part.value)
        }, part_id


def test_adafruits_gesture_and_second_distance_breakouts_are_headers_in_the_silkscreens_order() -> None:
    expected = {
        "adafruit-apds9960": (
            ["VIN", "3Vo", "GND", "SCL", "SDA", "INT"],
            "Adafruit-APDS9960-Breakout-PCB",
        ),
        "adafruit-vl53l1x": (
            ["VIN", "GND", "SCL", "SDA", "GPIO", "XSHUT"],
            "Adafruit-VL53L1X-PCB",
        ),
    }
    for part_id, (names, repo) in expected.items():
        part = catalog_part(part_id)
        assert part is not None, part_id
        assert [name for _, name in part.pin_names] == names, part_id
        assert repo in part.source, part_id
        assert part.value is not None and part_id in {
            found.id for found in search_catalog(part.value)
        }, part_id


def test_adafruits_motion_and_humidity_breakouts_are_headers_in_the_silkscreens_order() -> None:
    expected = {
        "adafruit-adxl345": (
            ["VIN", "3V3", "GND", "CS", "INT1", "INT2", "SDO", "SDA", "SCL"],
            "Adafruit_ADXL345_PCB",
        ),
        "adafruit-sht31": (
            ["VIN", "GND", "SCL", "SDA", "ADR", "RST", "ALR"],
            "Adafruit-SHT31-Sensor-Breakout-PCB",
        ),
    }
    for part_id, (names, repo) in expected.items():
        part = catalog_part(part_id)
        assert part is not None, part_id
        assert [name for _, name in part.pin_names] == names, part_id
        assert repo in part.source, part_id
        assert part.value is not None and part_id in {
            found.id for found in search_catalog(part.value)
        }, part_id


def test_the_pulse_sensor_and_the_dac_are_headers_in_the_silkscreens_order() -> None:
    expected = {
        "sparkfun-max30105": (["SCL", "SDA", "5V", "GND", "!INT"], "MAX30105_Particle_Sensor_Breakout"),
        "adafruit-mcp4725": (["VDD", "GND", "SCL", "SDA", "A0", "VOUT"], "Adafruit-MCP4725-PCB"),
    }
    for part_id, (names, repo) in expected.items():
        part = catalog_part(part_id)
        assert part is not None, part_id
        assert [name for _, name in part.pin_names] == names, part_id
        assert repo in part.source, part_id
        assert part.value is not None and part_id in {
            found.id for found in search_catalog(part.value)
        }, part_id
    assert "sparkfun-max30105" in {found.id for found in search_catalog("MAX30102")}


def test_the_colour_thermocouple_and_compass_boards_are_headers_in_the_silkscreens_order() -> None:
    expected = {
        "adafruit-tcs34725": (
            ["VIN", "GND", "3V3", "SCL", "SDA", "INT", "LED"],
            "Adafruit-TCS34725-Color-Sensor-Breakout-PCB",
        ),
        "adafruit-max31855": (
            ["Vin", "3Vo", "GND", "DO", "CS", "CLK"],
            "Adafruit-MAX31855-breakout-board",
        ),
        "adafruit-hmc5883l": (
            ["VIN", "GND", "3Vo", "SDA", "SCL", "RDY"],
            "Adafruit-HMC5883-Mag-Compass-Sensor-PCB",
        ),
    }
    for part_id, (names, repo) in expected.items():
        part = catalog_part(part_id)
        assert part is not None, part_id
        assert [name for _, name in part.pin_names] == names, part_id
        assert repo in part.source, part_id
        assert part.value is not None and part_id in {
            found.id for found in search_catalog(part.value)
        }, part_id


def test_the_pro_micro_is_one_board_on_two_rows_of_twelve_usb_end_first() -> None:
    """Read off SparkFun's Eagle boards: v1.3 and v2.0 put the same net on each header pad, and
    their pin table gives the same order from the USB end."""
    part = catalog_part("sparkfun-pro-micro")
    assert part is not None
    names = dict(part.pin_names)
    assert len(names) == 24
    assert [names[str(n)] for n in (1, 2, 3, 4, 5, 6)] == ["TXO", "RAW", "RXI", "GND", "GND", "RST"]
    # The right row, top to bottom, is the pin table's: RAW GND RST VCC A3 A2 A1 A0 15 14 16 10.
    assert [names[str(n)] for n in range(2, 25, 2)] == [
        "RAW", "GND", "RST", "VCC", "A3", "A2", "A1", "A0", "D15/SCK", "D14/MISO", "D16/MOSI",
        "D10",
    ]
    # The left row: TXO RXI GND GND 2 3 4 5 6 7 8 9.
    assert [names[str(n)] for n in range(1, 24, 2)] == [
        "TXO", "RXI", "GND", "GND", "D2/SDA", "D3/SCL", "D4", "D5", "D6", "D7", "D8", "D9",
    ]
    assert "sparkfun/Pro_Micro" in part.source
    assert "VCC" in part.check and "5V" in part.check
    assert "pro-micro" in {found.id.replace("sparkfun-", "") for found in search_catalog("ATmega32U4")}


def test_the_esp32_s3_devkitc_1_is_the_header_both_revisions_print() -> None:
    """Espressif's v1.0 and v1.1 guides print the same J1 and J3 tables (only the RGB LED's
    GPIO differs) and the v1.1 dimensions drawing labels the pads the same way: J1 down the
    left from 3V3, J3 down the right from GND, 22 pads each, 22.86 mm apart."""
    part = catalog_part("esp32-s3-devkitc-1")
    assert part is not None
    names = dict(part.pin_names)
    assert len(names) == 44
    left = [names[str(n)] for n in range(1, 45, 2)]
    right = [names[str(n)] for n in range(2, 45, 2)]
    assert left[:4] == ["3V3", "3V3", "RST", "IO4"] and left[-2:] == ["5V", "GND"]
    assert right[:4] == ["GND", "TX", "RX", "IO1"]
    assert right[-5:] == ["IO21", "IO20", "IO19", "GND", "GND"]
    # GPIO numbers on the two headers: each of the chip's pads that the board brings out, once.
    gpios = [n for n in left + right if n.startswith("IO")]
    assert len(gpios) == len(set(gpios)) == 34
    assert {"IO19", "IO20"} <= set(gpios) and "IO43" not in gpios and "IO44" not in gpios
    assert "IO48" in part.check and "IO38" in part.check
    assert "esp32-s3-devkitc-1" in {found.id for found in search_catalog("s3 devkitc")}


def test_the_xiao_rp2040_has_the_xiao_c3s_header_and_its_own_name() -> None:
    """Seeed's v1.3 board puts the same nets on the same fourteen pads as the C3's, and its
    pin map names them D0..D10 with GPIO26-29 on A0-A3, GPIO6/7 as I2C and GPIO0 as TX."""
    part = catalog_part("seeed-xiao-rp2040")
    other = catalog_part("seeed-xiao-esp32c3")
    assert part is not None and other is not None
    assert part.footprint_id == other.footprint_id and part.pin_names == other.pin_names
    names = dict(part.pin_names)
    assert [names[str(n)] for n in (1, 2, 5, 8, 9, 12, 13, 14)] == [
        "D0", "5V", "D2", "D10/MOSI", "D4/SDA", "D8/SCK", "D6/TX", "D7/RX",
    ]
    assert "RP2040" in part.summary and "xiao rp2040" in (part.value or "").lower()
    assert [found.id for found in search_catalog("rp2040") if found.id == part.id] == [part.id]


def test_the_tca9548a_is_one_board_on_two_rows_of_twelve() -> None:
    """Both headers on the Eagle board sit on the one 0.1 inch grid, 6 pitches apart, so the
    multiplexer is one module with one reference rather than two headers."""
    part = catalog_part("adafruit-tca9548a")
    assert part is not None
    names = dict(part.pin_names)
    assert len(names) == 24
    # Rows read top to bottom, left then right: VIN and SC7 at the top, SC1 and SD2 at the bottom.
    assert (names["1"], names["2"], names["23"], names["24"]) == ("VIN", "SC7", "SC1", "SD2")
    assert [names[str(n)] for n in (5, 9, 13, 17)] == ["SDA", "RST", "A1", "SD0"]
    assert "Adafruit-TCA9548A-I2C-Multiplexer-PCB" in part.source
    assert "tca9548a" in {found.id.replace("adafruit-", "") for found in search_catalog("PCA9548")}


def test_the_ads1115_is_one_board_on_two_rows_of_six_i2c_first() -> None:
    """Adafruit's STEMMA QT board has its I2C header (VIN first) and its analog one (the
    board prints A+ and A- at the ends, which its nets call AVDD and AGND) 0.5 inch apart on
    one grid: one module, the I2C row down the left and A3 to A0 down the right."""
    part = catalog_part("adafruit-ads1115")
    assert part is not None
    names = dict(part.pin_names)
    assert len(names) == 12
    assert [names[str(n)] for n in range(1, 13, 2)] == ["VIN", "GND", "SCL", "SDA", "ADDR", "ALRT"]
    assert [names[str(n)] for n in range(2, 13, 2)] == ["AVDD", "A3", "A2", "A1", "A0", "AGND"]
    assert "ADS1X15-Breakout-Board-PCBs" in part.source
    assert "0x48" in part.check and "0x49" in part.check
    assert "adafruit-ads1115" in {found.id for found in search_catalog("ADS1015")}


def test_the_scd4x_is_one_row_of_five_in_the_silkscreens_order() -> None:
    """Adafruit's board prints VIN 3Vo GND SCL SDA along its 1 x 5 header, and its pinout page
    gives the SCD-40, SCD-41 and SCD-43 the same pins: one entry for the board."""
    part = catalog_part("adafruit-scd4x")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["VIN", "3Vo", "GND", "SCL", "SDA"]
    assert "Adafruit-SCD-4x-PCB" in part.source and "0x62" in part.check
    assert {"adafruit-scd4x"} <= {found.id for found in search_catalog("SCD-41")}


def test_the_drv8871_header_reads_in2_in1_vm_gnd_as_the_silkscreen_has_it() -> None:
    """Adafruit's photograph and Eagle board print IN2 IN1 VM GND left to right with the header
    at the bottom; the Eagle board's own pad numbers run the other way (pad 1 is GND)."""
    part = catalog_part("adafruit-drv8871")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["IN2", "IN1", "VM", "GND"]
    assert "Adafruit-DRV8871-Breakout-PCB" in part.source and "Rlim" in part.check
    assert "adafruit-drv8871" in {found.id for found in search_catalog("drv8871")}


def test_the_esp32_cam_is_two_rows_of_eight_and_says_where_its_rows_come_from() -> None:
    """No maker drawing of the headers exists, so the 22.86 mm between the rows rests on
    community footprints, and the entry says so rather than passing it off as the maker's."""
    part = catalog_part("esp32-cam")
    assert part is not None
    assert [name for _, name in part.pin_names][:4] == ["5V", "3V3", "GND", "IO16"]
    assert len(part.pin_names) == 16
    assert "AI-Thinker publishes no drawing" in part.source
    assert "kicad-footprints" in part.source and "sstv-backpack" in part.source
    assert "esp32-cam" in {found.id for found in search_catalog("camera")}


def test_the_microphone_boards_read_as_the_front_silkscreen_does() -> None:
    """Both of Adafruit's photographs of the front -- microphone up, header at the bottom --
    read OUT GND VCC and AR Out Gain Vdd GND left to right; the back prints them the other way
    round. The boards' nets confirm every pad, and the amplifier is on the back."""
    mic = catalog_part("adafruit-max4466")
    agc = catalog_part("adafruit-max9814")
    assert mic is not None and agc is not None
    assert [name for _, name in mic.pin_names] == ["OUT", "GND", "VCC"]
    assert [name for _, name in agc.pin_names] == ["AR", "OUT", "GAIN", "VDD", "GND"]
    assert "Adafruit-MAX4466-Electret-Mic-Amplifier-PCBs" in mic.source
    assert "Adafruit-MAX9814-AGC-Microphone-PCB" in agc.source
    assert {"adafruit-max4466", "adafruit-max9814"} <= {found.id for found in search_catalog("microphone")}


def test_the_acs712_is_sparkfuns_board_by_name_and_says_clones_differ() -> None:
    part = catalog_part("sparkfun-acs712")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["GND", "FILT", "VOUT", "VCC"]
    assert "Hall-Effect_Current_Sensor_Breakout-ACS712" in part.source
    assert "clones" in part.check and "not this part" in part.check
    assert "sparkfun-acs712" in {found.id for found in search_catalog("current sensor")}


def test_the_soil_sensor_is_the_header_pads_in_both_readings_of_its_order() -> None:
    part = catalog_part("sparkfun-soil-moisture")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["SIG", "GND", "VCC"]
    assert "github.com/sparkfun/Soil_Moisture_Sensor" in part.source
    assert "screw" in part.check and "not on the 2.54 mm grid" in part.check
    assert "sparkfun-soil-moisture" in {found.id for found in search_catalog("soil")}


def test_the_1_14_inch_tft_reads_as_its_front_does() -> None:
    """The board's nets, its silkscreen and Adafruit's photograph of the front agree on the
    eleven names from the left with the display up; the back prints them the other way."""
    part = catalog_part("adafruit-tft-1-14")
    assert part is not None
    assert [name for _, name in part.pin_names] == [
        "VIN", "3V", "GND", "SCK", "MISO", "MOSI", "TFTCS", "RST", "DC", "SDCS", "LIT"
    ]
    assert "Adafruit-1.14-inch-240x135-TFT-PCB" in part.source
    assert "adafruit-tft-1-14" in {found.id for found in search_catalog("st7789")}


def test_the_thumb_joystick_is_sparkfuns_board_and_its_photographs_agree() -> None:
    part = catalog_part("sparkfun-thumb-joystick")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["VCC", "VERT", "HORZ", "SEL", "GND"]
    assert "Thumb_Joystick_Breakout" in part.source
    assert "photographs of the front" in part.check and "photographs" in part.source
    assert "KY-023" in part.check and "not this part" in part.check
    assert "KY-023" not in " ".join(part.aliases)
    assert "sparkfun-thumb-joystick" in {found.id for found in search_catalog("joystick")}


def test_the_imu_air_and_angle_boards_are_headers_in_the_silkscreens_order() -> None:
    expected = {
        "adafruit-ccs811": (
            ["VIN", "3V3", "GND", "SDA", "SCL", "!WAKE", "!RST", "!INT"],
            "Adafruit-CCS811-Breakout-PCB",
        ),
        "adafruit-lsm6ds3": (
            ["VIN", "3Vo", "GND", "SCL", "SDA", "DO", "CS", "I1", "I2"],
            "Adafruit-LSM6DS3TR-C-PCB",
        ),
        "adafruit-bno055": (
            ["Vin", "3Vo", "GND", "SDA", "SCL", "RST"],
            "Adafruit-BNO055-Breakout-PCB",
        ),
        "adafruit-as5600": (
            ["VIN", "3Vo", "GND", "SCL", "SDA", "OUT"],
            "Adafruit-AS5600-Magnetic-Angle-Sensor-PCB",
        ),
        "adafruit-qmc5883p": (
            ["VIN", "3Vo", "GND", "SCL", "SDA"],
            "Adafruit-QMC5883P-Triple-Axis-Magnetometer-PCB",
        ),
    }
    for part_id, (names, repo) in expected.items():
        part = catalog_part(part_id)
        assert part is not None, part_id
        assert [name for _, name in part.pin_names] == names, part_id
        assert repo in part.source, part_id
        assert part.value is not None and part_id in {
            found.id for found in search_catalog(part.value)
        }, part_id


def test_the_light_audio_motor_and_ecg_boards_are_headers_in_the_silkscreens_order() -> None:
    expected = {
        "sparkfun-temt6000": (
            ["VCC", "GND", "SIG"],
            "Ambient_Light_Sensor_Breakout-TEMT6000",
        ),
        "adafruit-max98357": (
            ["Vin", "GND", "SD", "GAIN", "DIN", "BCLK", "LRC"],
            "Adafruit-MAX98357-I2S-Amp-Breakout",
        ),
        "adafruit-tmc2209": (
            ["VDD", "GND", "DIR", "STEP", "MS1", "MS2", "DIAG", "INDEX", "UART", "EN"],
            "Adafruit-TMC2209-Breakout-PCB",
        ),
        "sparkfun-ad8232": (
            ["GND", "3.3V", "OUTPUT", "LO-", "LO+", "!SDN"],
            "AD8232_Heart_Rate_Monitor",
        ),
    }
    for part_id, (names, repo) in expected.items():
        part = catalog_part(part_id)
        assert part is not None, part_id
        assert [name for _, name in part.pin_names] == names, part_id
        assert repo in part.source, part_id
        assert part.value is not None and part_id in {
            found.id for found in search_catalog(part.value)
        }, part_id


def test_the_display_and_touch_boards_are_headers_in_their_sources_order() -> None:
    expected = {
        "st7735-tft-18": (
            ["VCC", "GND", "CS", "RESET", "A0", "SDA", "SCK", "LED"],
            "lcdwiki.com",
            "ST7735",
        ),
        "nokia-5110": (
            ["RST", "CE", "DC", "DIN", "CLK", "VCC", "LIGHT", "GND"],
            "microcontrollerslab.com",
            "Nokia 5110",
        ),
        "ttp223-touch": (["GND", "VCC", "SIG"], "AZ-Delivery", "TTP223"),
        "adafruit-ili9341-tft": (
            ["GND", "Vin", "3Vo", "CLK", "MISO", "MOSI", "CS", "D/C", "RST", "Lite", "Y+", "X+",
             "Y-", "X-", "IM3", "IM2", "IM1", "IM0", "CCS", "CD"],
            "adafruit/2.8-TFT-Breakout-PCB",
            "ILI9341",
        ),
    }
    for part_id, (names, named_source, query) in expected.items():
        part = catalog_part(part_id)
        assert part is not None, part_id
        assert [name for _, name in part.pin_names] == names, part_id
        assert named_source in part.source, part_id
        assert part_id in {found.id for found in search_catalog(query)}, part_id
    nokia = catalog_part("nokia-5110")
    assert nokia is not None and "Espruino wires it to GND" in nokia.check


def test_the_rfm9x_radio_is_its_nine_pin_header_in_the_silkscreens_order() -> None:
    """Read off Adafruit's own Eagle board: the 9-pin SPI edge, pad 1 at VIN. The second,
    5-pin header (G1 to G5) is left out, and the part says so."""
    part = catalog_part("adafruit-rfm9x-lora")
    assert part is not None
    assert [name for _, name in part.pin_names] == [
        "VIN", "GND", "EN", "G0", "SCK", "MISO", "MOSI", "CS", "RST",
    ]
    assert "Adafruit-RFM-LoRa-Radio-Breakout-PCB" in part.source
    assert "G1 to G5" in part.source
    for words in ("RFM95", "LoRa", "RFM9x"):
        assert "adafruit-rfm9x-lora" in {found.id for found in search_catalog(words)}, words


def test_the_keystone_coin_holder_is_two_pins_three_pitches_apart_and_says_what_it_left_out() -> None:
    part = catalog_part("coin-holder-keystone-1067")
    assert part is not None and part.symbol == "battery" and part.reference_prefix == "BT"
    assert part.pin_names == (("1", "+"), ("2", "-"))
    footprint = get_footprint(part.footprint_id)
    assert footprint is not None
    first, second = footprint.pins
    assert (second.d_row - first.d_row) * STANDARD_PITCH_MM == pytest.approx(7.62)
    assert footprint.body_height == 19.9
    assert ".531" in part.source and "3.6 mm" in part.source and "1067" in part.source
    assert "mounting leg" in part.check
    for words in ("CR2032", "coin cell", "düğme pil"):
        assert next(found.id for found in search_catalog(words)) == part.id, words



def test_the_hc12_radio_is_its_five_pin_row_from_the_makers_manual() -> None:
    part = catalog_part("hc-12")
    assert part is not None
    assert [name for _, name in part.pin_names] == ["VCC", "GND", "RXD", "TXD", "SET"]
    assert part.footprint_id == "hdr-1x5"
    assert "hc01.com" in part.source
    assert "hc-12" in {found.id for found in search_catalog("HC12")}


def test_the_dfplayers_pins_are_the_datasheets_table_in_the_footprints_numbering() -> None:
    """The maker numbers 1 to 8 down the left and 9 to 16 UP the right; the module's footprint
    numbers row by row, left then right. Both are checked against the datasheet's table."""
    makers = {
        1: "VCC", 2: "RX", 3: "TX", 4: "DAC_R", 5: "DAC_L", 6: "SPK2", 7: "GND", 8: "SPK1",
        9: "IO1", 10: "GND", 11: "IO2", 12: "ADKEY1", 13: "ADKEY2", 14: "USB+", 15: "USB-",
        16: "BUSY",
    }  # fmt: skip
    part = catalog_part("dfplayer-mini")
    assert part is not None
    names = dict(part.pin_names)
    for number, name in makers.items():
        row = number if number <= 8 else 17 - number
        footprint_pin = 2 * row - 1 if number <= 8 else 2 * row
        assert names[str(footprint_pin)] == name, number
    assert "dfplayer-mini" in {found.id for found in search_catalog("DFPlayer")}


def _packages_found(text: str) -> list[str]:
    """The bare packages the Parts panel lists for ``text``, best first, as it ranks them."""
    from perfboard_studio.footprints import standard_footprints

    ranked = []
    for index, footprint in enumerate(standard_footprints().values()):
        rank = package_search_rank(
            text,
            footprint.body.archetype,
            names=(footprint.name, footprint.id),
            said=(footprint.body.archetype,),
        )
        if rank is not None:
            ranked.append((rank, index, footprint.id))
    return [found for _rank, _index, found in sorted(ranked)]


def _families(ids: list[str]) -> set[str]:
    from perfboard_studio.footprints import standard_footprints

    lookup = standard_footprints()
    return {lookup[found].body.archetype for found in ids}


def test_a_generic_word_surfaces_each_family_of_capacitor() -> None:
    """"capacitor" listed one ceramic disc after another and a newcomer never saw that the
    electrolytic and the film capacitor exist."""
    for word in ("capacitor", "kapasitör", "kapasitor", "kondansatör"):
        assert _families(_packages_found(word)) == {
            "disc-ceramic", "box-film", "radial-electrolytic"
        }, word


@pytest.mark.parametrize(
    ("typed", "kind", "value"),
    [
        ("10uF", "capacitor", "10uF"), ("10µF", "capacitor", "10uF"), ("10 µF", "capacitor", "10uF"),
        ("100nF", "capacitor", "100nF"), ("100n", "capacitor", "100nF"), ("4.7u", "capacitor", "4.7uF"),
        ("47pF", "capacitor", "47pF"), ("10k", "resistor", "10k"), ("4k7", "resistor", "4k7"),
        ("4.7k", "resistor", "4.7k"), ("220R", "resistor", "220R"), ("330 ohm", "resistor", "330R"),
        ("1M", "resistor", "1M"), ("470Ω", "resistor", "470R"), ("100uH", "inductor", "100uH"),
        ("100µH", "inductor", "100uH"),
    ],
)
def test_a_value_with_its_unit_is_read_as_what_it_is_a_value_of(typed, kind, value) -> None:
    found = typed_value(typed)
    assert found is not None and found[:2] == (kind, value)


@pytest.mark.parametrize("typed", ["555", "LM358", "2N2222", "1N4148", "3v3", "10", "5m", "74HC595"])
def test_a_part_number_or_a_bare_number_is_no_value(typed) -> None:
    assert typed_value(typed) is None


def test_a_value_with_its_unit_finds_what_takes_it() -> None:
    from perfboard_studio.footprints import standard_footprints

    lookup = standard_footprints()
    # Farads: the capacitors, and the one made for the value first.
    for typed in ("10uF", "10µF", "10u"):
        found = _packages_found(typed)
        assert _families(found) <= {"disc-ceramic", "box-film", "radial-electrolytic"}, typed
        assert lookup[found[0]].body.archetype == "radial-electrolytic", typed
    for typed in ("100nF", "100n"):
        assert lookup[_packages_found(typed)[0]].body.archetype in ("disc-ceramic", "box-film")
    # Ohms: the resistors (and a pot), no diode with the same archetype.
    for typed in ("10k", "4k7", "330 ohm", "220R"):
        found = _packages_found(typed)
        assert "r-axial-4" in found and "d-do41" not in found, typed
    # Henries: the inductor in the catalog.
    for typed in ("100uH", "100µH"):
        assert "bourns-78f101j" in {part.id for part in search_catalog(typed)}
    # A catalog part whose own value is the one typed: a pot placed as B10K is a 10k.
    assert {"pot-panel", "rv09-pot"} <= {part.id for part in search_catalog("10k")}


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        ("kapasitör", "c-elec-d5-p2"), ("kondansatör", "c-disc-p2"), ("elektrolitik", "c-elec-d5-p2"),
        ("direnç", "r-axial-4"), ("direnc", "r-axial-4"), ("potansiyometre", "pot-3"),
        ("buton", "sw-tactile"), ("röle", "relay-spdt"), ("kristal", "xtal-hc49"),
        ("transistör", "to92"), ("diyot", "d-do41"),
    ],
)
def test_a_turkish_beginners_word_finds_the_package(typed, found) -> None:
    assert found in _packages_found(typed)


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        ("sensör", "lm35"), ("sensor", "lm35"), ("röle", "srd-05vdc-sl-c"), ("role", "srd-05vdc-sl-c"),
        ("transistör", "bc547"), ("buton", "tact-6x6"), ("LED", "led-5mm"), ("diyot", "1n4148"),
        ("potansiyometre", "pot-panel"), ("ekran", "lcd-1602"), ("entegre", "ne555"),
    ],
)
def test_a_turkish_beginners_word_finds_the_catalog_part(typed, found) -> None:
    assert found in {part.id for part in search_catalog(typed)}


@pytest.mark.parametrize(
    ("typed", "first"),
    [("op amp", "lm358"), ("opamp", "lm358"), ("pil yatağı", "battery-aa-holder"),
     ("akü", "power-terminal-2"), ("su sensörü", "sensor-board-3pin"),
     ("güneş paneli", "power-terminal-2"),
     ("gerilim sensörü", "sensor-board-3pin"), ("köprü diyot", "db107"), ("bridge rectifier", "db107"), ("2W10", "2w10"), ("diyot", "1n4148")],
)
def test_a_beginners_words_put_the_part_meant_first(typed, first) -> None:
    """"op amp" listed two microphone amplifiers before any op-amp: "amp" is in their name."""
    assert search_catalog(typed)[0].id == first


def test_a_part_has_a_role_for_every_pin_or_none() -> None:
    """The sheet never guesses: a part's roles are all there or not there at all, on the
    pin numbers its names are on."""
    from perfboard_studio.catalog import PIN_ROLES

    assert set(PIN_ROLES) <= {part.id for part in CATALOG}, "a roles row names no part"
    for part in CATALOG:
        if not part.pin_roles:
            continue
        assert part.pin_names, f"{part.id} has roles and no pin names"
        assert [n for n, _ in part.pin_roles] == [n for n, _ in part.pin_names], part.id


def test_the_roles_of_the_first_batch_read_as_the_datasheet_does() -> None:
    def roles(part_id: str) -> dict[str, str]:
        part = catalog_part(part_id)
        assert part is not None
        return {name: role for (_, name), (_, role) in zip(part.pin_names, part.pin_roles, strict=True)}

    ne555 = roles("ne555")
    assert ne555["VCC"] == "power" and ne555["GND"] == "ground"
    assert (ne555["TRIG"], ne555["THR"], ne555["RESET"]) == ("in", "in", "in")
    assert (ne555["OUT"], ne555["DIS"], ne555["CTRL"]) == ("out", "out", "passive")
    mega = roles("atmega328p")
    assert (mega["VCC"], mega["AVCC"], mega["GND"]) == ("power", "power", "ground")
    assert (mega["RESET"], mega["XTAL1"], mega["XTAL2"], mega["AREF"]) == ("in", "in", "out", "passive")
    assert all(mega[f"PC{n}"] == "io" for n in range(6))
    nano = roles("arduino-nano")
    assert (nano["VIN"], nano["+5V"], nano["3V3"]) == ("power", "power-out", "power-out")
    assert (nano["A6"], nano["A7"], nano["A0"]) == ("in", "in", "io")


def test_a_part_whose_roles_are_not_verified_has_none() -> None:
    for part_id in ("bc547", "tact-6x6", "jst-xh-2", "ds3231-rtc"):
        part = catalog_part(part_id)
        assert part is not None and part.pin_roles == (), part_id


def test_a_pin_named_for_a_supply_or_a_ground_has_that_role() -> None:
    """The one cross-check the table can make against itself: a roles row is typed by hand
    against a pin list, and a word out of step shows up as a ground that is an input."""
    grounds = {"GND", "VSS", "DGND", "AGND"}
    supplies = {"VCC", "VDD", "V+", "VCC1", "VCC2", "AVCC", "VBAT", "VIN"}
    seen = 0
    for part in CATALOG:
        for (_, name), (_, role) in zip(part.pin_names, part.pin_roles, strict=False):
            if name in grounds:
                assert role == "ground", f"{part.id} {name} is {role}"
                seen += 1
            elif name in supplies:
                # A dev board's VCC is the rail its regulator gives: a supply it gives.
                allowed = {"power", "power-out"} if part.category == "module" else {"power"}
                assert role in allowed, f"{part.id} {name} is {role}"
                seen += 1
    assert seen > 40


def test_a_logic_gates_outputs_are_the_pins_named_y() -> None:
    for part_id in ("74hc00", "74hc02", "74hc04", "74hc08", "74hc14", "74hc32", "74hc86", "74hc125"):
        part = catalog_part(part_id)
        assert part is not None
        for (_, name), (_, role) in zip(part.pin_names, part.pin_roles, strict=True):
            if name in {"GND", "VCC"}:
                continue
            assert role == ("out" if name.endswith("Y") else "in"), (part_id, name, role)


def test_a_dev_boards_inputs_and_supplies_read_from_its_makers_tables() -> None:
    """Pinned from Espressif's header tables, Seeed's wiki and the Pico datasheet: the ESP32's
    VP, VN, IO34 and IO35 are the only input-only GPIOs, a reset is an input, and the 3V3 a
    board's regulator gives is a supply it gives."""
    def roles(part_id: str) -> dict[str, set[str]]:
        part = catalog_part(part_id)
        assert part is not None
        out: dict[str, set[str]] = {}
        for (_, name), (_, role) in zip(part.pin_names, part.pin_roles, strict=True):
            out.setdefault(name, set()).add(role)
        return out

    esp = roles("esp32-devkitc")
    assert {esp[n].pop() for n in ("VP", "VN", "IO34", "IO35", "EN")} == {"in"}
    assert esp["IO32"] == {"io"} and esp["3V3"] == {"power-out"} and esp["GND"] == {"ground"}
    pico = roles("raspberry-pi-pico")
    assert pico["VSYS"] == {"power"} and pico["3V3"] == {"power-out"}
    assert pico["RUN"] == {"in"} and pico["3V3_EN"] == {"in"} and pico["AGND"] == {"ground"}
    assert roles("esp32-c3-devkitm-1")["RST"] == {"in"}
    assert roles("seeed-xiao-esp32c3")["5V"] == {"power-out"}


def test_a_drafted_roles_row_waits_without_roles_and_keeps_its_pin_count() -> None:
    """A row nobody read a maker's document for is not applied -- the part keeps its numbered
    box -- but it must not rot while it waits: same part, same pin count, only role words."""
    from perfboard_studio.catalog import _ROLE_WORDS, _ROLES_WAITING, PIN_ROLES

    assert _ROLES_WAITING, "nothing waiting: delete the table and this test"
    for part_id, words in _ROLES_WAITING.items():
        part = catalog_part(part_id)
        assert part is not None, part_id
        assert part_id not in PIN_ROLES, f"{part_id} is both applied and waiting"
        assert part.pin_roles == (), part_id
        assert len(words.split()) == len(part.pin_names), part_id
        assert set(words.split()) <= set(_ROLE_WORDS), part_id


def test_a_supply_is_found_with_its_voltage_beside_it() -> None:
    """"5V power" and "12V adapter" found nothing at all: what a supply gives is not in the
    name of the jack or the terminal it comes in by."""
    assert [part.id for part in search_catalog("12v adapter")] == ["dc-jack-panel"]
    for text in ("5v power", "5 V supply", "+5V power supply"):
        found = [part.id for part in search_catalog(text)]
        assert "power-terminal-2" in found and "dc-jack-panel" in found, text
        assert "battery-9v-clip" not in found, text
    assert search_catalog("9v battery")[0].placed_value == "9V"
    # Only for a supply: a relay asked for by its coil is still found by it.
    assert all("relay" in part.category for part in search_catalog("5v relay"))
    assert search_catalog("5v nonsense") == []


def test_a_terminal_or_a_header_is_found_by_how_many_pins_it_has() -> None:
    """"screw terminal 2" put a power input first, whose value is DC IN: used as an output, it
    was simulated as a second supply. "pin header 4" put two sensor boards first."""
    power = next(part for part in search_catalog("terminal") if part.id == "power-terminal-2")
    for text, name, archetype in (
        ("screw terminal 2", "Screw terminal, 2-way", "screw-terminal"),
        ("terminal 2", "Screw terminal, 2-way", "screw-terminal"),
        ("pin header 4", "Pin header, 1x4", "pin-header"),
    ):
        rank = package_search_rank(text, archetype, names=(name,))
        ahead = part_rank(power, text)
        assert rank is not None and rank <= RANK_NAME_HOLDS, text
        assert ahead is None or rank < ahead, text
    assert package_search_rank("terminal 2", "screw-terminal", names=("Screw terminal, 20-way",)) != (
        RANK_NAME_HOLDS
    )


@pytest.mark.parametrize(("typed", "found"), [
    ("tartı", "sparkfun-hx711"), ("ağırlık", "sparkfun-hx711"), ("mesafe", "hc-sr04"), ("kumanda", "tsop38238"),
    ("clock", "ds3231-rtc"), ("saat", "ds3231-rtc"), ("stepper driver", "pololu-a4988"), ("step", "pololu-drv8825"),
    ("hafıza kartı", "micro-sd-module"), ("kart okuyucu", "micro-sd-module"), ("data logger", "micro-sd-module"),
    ("barometre", "gy-bmp280"), ("pompa", "water-pump-3v"), ("fan", "fan-5v"), ("titreşim motoru", "vibration-motor"), ("dönüştürücü", "lm2596-module"),
    ("yedi segment", "sa56-11"), ("ses amfisi", "lm386"), ("termometre", "dht22")])
def test_a_part_is_found_by_what_it_is_for(typed: str, found: str) -> None:
    assert found in [part.id for part in search_catalog(typed)[:6]]


@pytest.mark.parametrize(("part_id", "pins"), [
    ("cd4026", {"CLK": 1, "INH": 2, "DEI": 3, "COUT": 5, "a": 10, "b": 12, "c": 13, "d": 9, "e": 11, "f": 6, "g": 7, "RESET": 15}),
    ("cd4511", {"A": 7, "B": 1, "C": 2, "D": 6, "a": 13, "b": 12, "c": 11, "d": 10, "e": 9, "f": 15, "g": 14}),
    ("74ls47", {"A": 7, "B": 1, "C": 2, "D": 6, "a": 13, "b": 12, "c": 11, "d": 10, "e": 9, "f": 15, "g": 14}),
    ("cd4040", {"Q1": 9, "Q2": 7, "Q3": 6, "Q4": 5, "Q5": 3, "Q6": 2, "Q7": 4, "Q8": 13, "Q9": 12, "Q10": 14, "Q11": 15, "Q12": 1}),
    ("lm3914", {"LED1": 1, "LED2": 18, "LED10": 10, "SIG": 5, "MODE": 9, "V+": 3, "V-": 2}),
    ("ne556", {"1OUT": 5, "2OUT": 9, "1TRIG": 6, "2TRIG": 8, "1DIS": 1, "2DIS": 13, "GND": 7, "VCC": 14}),
    ("attiny84", {"VCC": 1, "RESET": 4, "PA0": 13, "PA6": 7, "PA7": 6, "GND": 14}),
    ("max232", {"T1IN": 11, "T1OUT": 14, "R1IN": 13, "R1OUT": 12, "GND": 15, "VCC": 16}),
    ("mcp23008", {"SCL": 1, "SDA": 2, "RESET": 6, "GP0": 10, "GP7": 17, "VSS": 9, "VDD": 18}),
])
def test_the_classic_chips_are_pinned_as_their_datasheets_draw_them(part_id: str, pins: dict[str, int]) -> None:
    part = catalog_part(part_id)
    assert part is not None
    names = {name: number for number, name in part.pin_names}
    assert {name: names[name] for name in pins} == {name: str(number) for name, number in pins.items()}


@pytest.mark.parametrize(("typed", "found"), [
    ("mq-135", "sensor-board-4pin"), ("mq7", "sensor-board-4pin"), ("4026", "cd4026"), ("lm3915", "lm3914"), ("556", "ne556"),
    ("7447", "74ls47"), ("negatif gerilim", "icl7660"), ("seri port", "max232"), ("dijital potansiyometre", "mcp41010"),
    ("vu metre", "lm3914"), ("sayıcı", "cd4026"), ("34063", "mc34063a"), ("nor", "cd4001"), ("tl084", "tl074"),
])
def test_the_classic_chips_are_found_by_what_is_printed_on_them(typed: str, found: str) -> None:
    assert found in [part.id for part in search_catalog(typed)][:5]


@pytest.mark.parametrize(("typed", "found"), [
    ("1N4001", "1n4001"), ("s8050", "s8050"), ("2SC945", "c945"), ("BD135", "bd139"), ("2n2907", "2n2907a"),
    ("TIP42", "tip42c"), ("UA741", "lm741"), ("TL082", "tl082"), ("4N26", "4n25"), ("7912", "7912"), ("AT24C256", "24lc256"),
])
def test_what_lies_in_a_drawer_is_found_by_what_is_printed_on_it(typed: str, found: str) -> None:
    assert search_catalog(typed)[0].id == found


def test_a_555_comes_before_a_transistor_with_the_digits_in_its_name() -> None:
    order = [part.id for part in search_catalog("555")]
    assert order.index("ne555") < order.index("2n5551")


def test_the_legs_a_japanese_transistor_has_are_not_a_bc547s() -> None:
    legs = {part.id: tuple(name for _pin, name in part.pin_names) for part in CATALOG}
    assert legs["c945"] == legs["c1815"] == legs["a1015"] == legs["bd139"] == legs["bd140"] == ("E", "C", "B")
    assert legs["s8050"] == legs["s8550"] == legs["2n2907a"] == legs["2n5551"] == legs["2n5401"] == ("E", "B", "C")
    assert legs["7912"] == legs["7905"] and legs["7808"] == legs["7805"] == legs["lm2940-5"]
    assert legs["4n25"] == legs["4n35"] and legs["tl082"] == legs["tl072"]
