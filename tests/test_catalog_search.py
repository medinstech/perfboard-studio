"""A search ranks what it finds by where it found it (``catalog.search_rank``).

The queries are the ones a walkthrough of the window got wrong: "resistor" listed an
inductor and a photoresistor above the resistor packages and a beginner took the LDR;
"power" put a TIP31C first and the power inputs sixth; Turkish "LED" put the AA battery
holder first. What is pinned, in English and in Turkish: a thing whose name starts with the
words comes first, then one they name word by word, then one with them inside a word of its
name, then one whose summary merely says them -- for a catalog part and a bare package
alike, since the tree and the picker list both.
"""

from __future__ import annotations

import pytest

from perfboard_studio.catalog import (
    RANK_IN_NAME,
    RANK_NAME_STARTS,
    RANK_NAMED,
    RANK_SAID,
    SearchedValue,
    catalog_part,
    package_search_rank,
    part_rank,
    search_catalog,
    search_rank,
    searched_value,
    value_to_place,
    word_forms,
)
from perfboard_studio.footprints import get_footprint, standard_footprints
from perfboard_studio.phrasebook import phrasebook
from perfboard_studio.ui.i18n import TURKISH


def _package_rank(text: str, footprint_id: str, language: str = "en") -> int | None:
    footprint = get_footprint(footprint_id)
    assert footprint is not None
    name = phrasebook(language).footprint(footprint.name)
    return search_rank(text, names=(name, footprint.id), fold=_fold(language))


def _fold(language: str):  # type: ignore[no-untyped-def]
    if language == "tr":
        return lambda s: s.replace("I", "ı").replace("İ", "i").lower()
    return str.lower


def _part_rank(text: str, part_id: str, language: str = "en") -> int | None:
    part = catalog_part(part_id)
    assert part is not None
    if language == "tr":
        return part_rank(
            part,
            text,
            names=(TURKISH.get(part.name, part.name),),
            said=(TURKISH.get(part.summary, part.summary),),
            fold=_fold("tr"),
        )
    return part_rank(part, text)


@pytest.mark.parametrize(("query", "language"), [("resistor", "en"), ("direnç", "tr")])
def test_a_resistor_is_found_before_the_parts_that_only_mention_one(query: str, language: str) -> None:
    package = _package_rank(query, "r-axial-4", language)
    ldr = _part_rank(query, "gl5528", language)
    inductor = _part_rank(query, "bourns-78f101j", language)
    assert package == RANK_NAME_STARTS, package
    assert ldr is not None and package < ldr  # "photoresistor" / "fotodirenç"
    if inductor is not None:  # its summary says it lies like a resistor
        assert ldr <= inductor


@pytest.mark.parametrize(("query", "language"), [("power", "en"), ("güç", "tr")])
def test_power_finds_the_power_inputs_before_a_power_transistor(query: str, language: str) -> None:
    power_in = _part_rank(query, "power-header-2", language)
    tip31c = _part_rank(query, "tip31c", language)
    assert power_in == RANK_NAME_STARTS, power_in
    assert tip31c is None or tip31c > power_in


@pytest.mark.parametrize("language", ["en", "tr"])
def test_led_finds_an_led_before_anything_with_the_letters_in_a_word(language: str) -> None:
    led = _part_rank("LED", "led-5mm", language)
    holder = _part_rank("LED", "battery-aa-holder", language)
    assert led == RANK_NAME_STARTS, led
    assert holder is None or holder > led


def test_the_ranks_are_where_the_words_were_found() -> None:
    names = ("Power in, 2-pin header", "power-header-2", "power")
    assert search_rank("power in", names=names) == RANK_NAME_STARTS
    assert search_rank("header", names=names) == RANK_NAMED
    assert search_rank("ower", names=names) == RANK_IN_NAME
    assert search_rank("supply", names=names, said=("A supply's two leads",)) == RANK_SAID
    assert search_rank("relay", names=names) is None
    assert search_rank("", names=names) == RANK_NAME_STARTS
    # A part number finds its part whatever is on the end: "LM358N" is the LM358.
    lm358 = catalog_part("lm358")
    assert lm358 is not None and part_rank(lm358, "LM358N") is not None


def test_search_catalog_puts_the_best_first() -> None:
    found = [part.id for part in search_catalog("power")]
    assert found.index("power-header-2") < found.index("tip31c")
    assert search_catalog("resistor")[0].id == "gl5528"  # no catalog resistor: the LDR, then


@pytest.mark.parametrize(
    ("typed", "kind", "value", "rest"),
    [
        ("10k resistor", "resistor", "10k", "resistor"),
        ("direnç 330 ohm", "resistor", "330R", "direnç"),
        ("direnç 470", "resistor", "470R", "direnç"),
        ("100 nF kondansatör", "capacitor", "100nF", "kondansatör"),
        ("22uF electrolytic capacitor", "capacitor", "22uF", "electrolytic capacitor"),
        ("beyaz led", "colour", "Beyaz LED", "led"),
        ("5mm warm white LED", "colour", "Warm white LED", "5mm LED"),
        ("4.5V battery", "volts", "4.5V", "battery"),
        ("4,5 volt pil", "volts", "4.5V", "pil"),
        ("3 AA pil", "volts", "4.5V", "AA pil"),
        ("4xAAA holder", "volts", "6V", "AAA holder"),
        ("500 mA fuse", "amps", "500mA", "fuse"),
        ("10k", "resistor", "10k", ""),
    ],
)
def test_a_search_says_how_much_as_well_as_what(typed: str, kind: str, value: str, rest: str) -> None:
    assert searched_value(typed) == SearchedValue(kind, value, rest)


@pytest.mark.parametrize("typed", ["ne555", "bc547 transistor", "rgb led", "red green led", "red wire", "1n4148 diode"])
def test_a_name_is_not_a_value(typed: str) -> None:
    assert searched_value(typed) is None


@pytest.mark.parametrize(
    ("typed", "first", "value"),
    [
        ("500k pot", "pot-panel", "500k"),
        ("10k pot", "pot-panel", "B10K"),
        ("trimpot 100k", "bourns-3296w", "100k"),
        ("white led", "led-5mm", "White LED"),
        ("5mm red led", "led-5mm", "Red LED"),
        ("9v battery", "battery-9v-clip", "9V"),
        ("4.5v battery", "battery-aa-holder", "4.5V"),
        ("3 AA battery", "battery-aa-holder", "4.5V"),
        ("12v jack", "dc-jack-panel", "12V"),
        ("usb-c", "usb-c-panel", "USB-C 5V"),
        ("type c", "usb-c-panel", "USB-C 5V"),
        ("18650", "battery-18650-holder", "18650 3.7V"),
        ("lipo", "battery-lipo", "LiPo 3.7V"),
        ("gps", "gy-neo6mv2", "GY-NEO6MV2"),
        ("wifi", "esp32-devkitc", "ESP32-DevKitC V4"),
        ("bluetooth", "hc-05", "HC-05"),
        ("9 v battery", "battery-9v-clip", "9V"),
        ("ntc 10k", "ntc-mf52", "NTC"),
        ("5v buzzer", "buzzer-active-12mm", "Buzzer"),
        ("500mA fuse", "ptc-radial", "PTC"),
        ("2 pin screw terminal", "power-terminal-2", "DC IN"),
        ("light sensor", "gl5528", "GL5528"),
        ("toggle switch", "toggle-panel", "Toggle switch"),
        ("infrared led", "ir-led-5mm", "IR LED"),
        ("ir led", "ir-led-5mm", "IR LED"),
        ("audio amplifier", "lm386", "LM386"),
        ("speaker", "speaker-40mm", "Speaker 8R"),
        ("switch", "tact-6x6", "6x6 tactile"),
        # A pot is sold by its taper as well, and the letter is part of its value.
        ("A100K", "pot-panel", "A100K"),
        ("b25k", "pot-panel", "B25K"),
        ("C 1M", "pot-panel", "C1M"),
        ("A4k7 pot", "pot-panel", "A4K7"),
        ("100k audio pot", "pot-panel", "A100K"),
        ("log pot", "pot-panel", "A10K"),
        ("50k linear taper potentiometer", "pot-panel", "B50K"),
        ("logaritmik potansiyometre 100k", "pot-panel", "A100K"),
        ("10k pot", "pot-panel", "B10K"),
        # What a pedal is built from.
        ("stomp switch", "footswitch-3pdt", "3PDT footswitch"),
        ("ayak anahtarı", "footswitch-3pdt", "3PDT footswitch"),
        ("true bypass", "footswitch-3pdt", "3PDT footswitch"),
        ("dpdt", "toggle-dpdt", "DPDT toggle"),
        ("1/4 jack", "jack-6m35-mono", "Jack 6.35 mm mono"),
        ("stereo jack", "jack-6m35-stereo", "Jack 6.35 mm stereo"),
        ("kulaklık jakı", "jack-6m35-stereo", "Jack 6.35 mm stereo"),
        ("3.5mm jack", "jack-3m5-stereo", "Jack 3.5 mm stereo"),
        ("center negative", "dc-jack-pedal", "9V DC IN"),
        ("jack", "dc-jack-panel", "DC IN"),
        ("jfet", "j201", "J201"),
        ("delay", "pt2399", "PT2399"),
        ("MAX1044", "tc1044s", "TC1044S"),
        ("ota", "lm13700", "LM13700"),
    ],
)
def test_a_part_asked_for_with_its_value_is_found_and_takes_it(typed: str, first: str, value: str) -> None:
    """All of these found nothing, or an RGB LED for a red one: the value was one more word
    the part's name had to have."""
    found = search_catalog(typed)[0]
    assert (found.id, value_to_place(found, typed)) == (first, value)


def test_a_value_finds_only_what_is_sold_in_it() -> None:
    assert search_catalog("ne555 10k") == []
    assert all(part.id != "battery-9v-clip" for part in search_catalog("4.5v battery"))


@pytest.mark.parametrize(
    ("typed", "first"),
    [("10k resistor", "r-axial-3"), ("direnç 10k", "r-axial-3"), ("100nF capacitor", "c-disc-p2"),
     ("kondansatör 10uF", "c-elec-d5-p2"), ("electrolytic 100uF", "c-elec-d5-p2")],
)
def test_a_package_is_found_by_kind_and_value_together(typed: str, first: str) -> None:
    ranked = {
        footprint.id: rank for footprint in standard_footprints().values()
        if (rank := package_search_rank(
            typed, footprint.body.archetype, names=(footprint.name, footprint.id),
            said=("Axial resistors and diodes",) if "axial" in footprint.body.archetype else (),
        )) is not None
    }
    assert ranked[first] == RANK_NAME_STARTS == min(ranked.values())
    assert "d-do35" not in ranked, "a diode is not a resistor, though the group says both"


def _best_packages(typed: str) -> set[str]:
    """The names of those found best."""
    ranked = [
        (rank, footprint.name) for footprint in standard_footprints().values()
        if (rank := package_search_rank(
            typed, footprint.body.archetype, names=(footprint.name, footprint.id))) is not None
    ]
    return {name for rank, name in ranked if rank == min(ranked)[0]}


def test_the_word_male_is_not_found_in_female() -> None:
    assert all("emale" not in name for name in _best_packages("male header"))
    assert all("emale" in name for name in _best_packages("female header"))


def test_a_quarter_watt_is_what_every_resistor_is() -> None:
    assert "Resistor (axial, 3-hole span)" in _best_packages("1/4W resistor")
    assert all("Resistor" in name for name in _best_packages("10k 0.25 W resistor"))
    assert all("DIP" in name for name in _best_packages("ic socket"))


def test_an_led_is_the_five_millimetre_one_and_a_red_one_is_not_infrared() -> None:
    assert [part.id for part in search_catalog("led")[:2]] == ["led-5mm", "led-3mm"]
    assert search_catalog("3 mm led")[0].id == "led-3mm"
    assert search_catalog("red led")[0].id == "led-5mm"
    assert "ir-led-5mm" not in [part.id for part in search_catalog("red led")]
    assert search_catalog("infrared led")[0].id == "ir-led-5mm"


@pytest.mark.parametrize(("typed", "first"), [
    ("mic", "adafruit-max4466"), ("ldr", "gl5528"), ("su pompası", "water-pump-3v"),
    ("fotosel", "gl5528"), ("pervane", "dc-motor-130"), ("şarj devresi", "tp4056-module"),
    ("ağırlık sensörü", "sparkfun-hx711"), ("voltaj sensörü", "sensor-board-3pin"), ("water pump", "water-pump-3v"),
    ("alev", "sensor-board-4pin"), ("7 segman", "sa56-11"), ("çizgi izleyen", "tcrt5000")])
def test_a_beginner_s_word_finds_what_it_means_first(typed: str, first: str) -> None:
    """"mic" was a micro SD card and a Pro Micro before any microphone, and "su pompası" nothing."""
    assert search_catalog(typed)[0].id == first


def test_a_turkish_word_is_found_with_its_ending_softened() -> None:
    assert word_forms("kilit") == ("kilit", "kilid") and word_forms("ışık")[1] == "ışıg"
    assert word_forms("led") == ("led",) and word_forms("pot") == ("pot",)
    assert search_rank("kilit", names=("Tuş Takımlı Kapı Kilidi",)) is not None
    assert search_rank("kilit", names=("Trafik Işığı",)) is None


def test_a_robot_is_a_motor_what_drives_it_and_what_sees_the_line() -> None:
    assert {"dc-motor-130", "l293d", "l298n-board", "sparkfun-tb6612fng", "pololu-drv8833", "adafruit-drv8871", "tcrt5000"} <= {
        part.id for part in search_catalog("robot")}


@pytest.mark.parametrize(("typed", "first"), [
    ("ra", "raspberry-pi-pico"), ("se", "seeed-xiao-esp32c3"), ("led", "led-5mm"), ("ard", "arduino-nano"), ("dio", "1n4148"),
    ("pot", "pot-panel"), ("usb", "usb-c-panel")])
def test_the_first_letters_of_a_name_still_find_it_while_it_is_typed(typed: str, first: str) -> None:
    assert search_catalog(typed)[0].id == first


@pytest.mark.parametrize(("typed", "first"), [
    ("adım motoru", "pololu-a4988"), ("zil", "buzzer-active-12mm"), ("kapı sensörü", "door-contact"),
    ("şamandıra", "float-switch"), ("su seviyesi", "sensor-board-3pin"), ("duman", "sensor-board-4pin"),
    ("kalp atışı", "sparkfun-max30105"), ("mg996", "servo-header"), ("microswitch", "limit-switch"), ("panel button", "push-button-panel")])
def test_a_word_for_a_part_on_wires_finds_it(typed: str, first: str) -> None:
    assert search_catalog(typed)[0].id == first


@pytest.mark.parametrize(("typed", "first"), [
    ("sigorta", "ptc-radial"), ("fuse", "ptc-radial"), ("dip switch", "dip-switch-4"), ("dip anahtar", "dip-switch-4"),
    ("bargraph", "led-bargraph-10"), ("seviye göstergesi", "led-bargraph-10"), ("ve kapısı", "74hc08"),
    ("veya kapısı", "74hc32"), ("seviye dönüştürücü", "sparkfun-logic-level-converter"), ("optik izolatör", "6n137"),
    ("pil tutucu", "battery-aa-holder"), ("gerilim ölçer", "sensor-board-3pin"), ("voltmetre", "adafruit-ina219"), ("engel sensörü", "tcrt5000"),
])
def test_what_a_part_is_called_on_the_bench_finds_it_first(typed: str, first: str) -> None:
    assert search_catalog(typed)[0].id == first
