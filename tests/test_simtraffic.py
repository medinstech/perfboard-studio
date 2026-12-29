"""What a program says on its I2C and SPI wires, written down (src/perfboard_studio/simtraffic.py)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from perfboard_studio.i2caddress import Wired, could_answer, same_addresses, wired_addresses
from perfboard_studio.model import NetNode, PerfDocument
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.simbus import Backpack, Oled
from perfboard_studio.simchip import Program
from perfboard_studio.simi2c import Around, Bosch, Eeprom
from perfboard_studio.simtraffic import (
    CALLED_TEMPLATES,
    MOST_KEPT,
    SAID_TEMPLATES,
    SELECTED_TEMPLATES,
    ChipTap,
    Log,
    in_words,
)
from perfboard_studio.simulation import Simulation
from perfboard_studio.ui import i18n
from perfboard_studio.ui.engine_text import say_traffic

from . import test_simcards, test_simi2c, test_simports, test_simscreens, test_simsd
from .test_simchip import on, on_the_bus, program
from .test_simulation import LOOKUP, circuit, pins_of, stock

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def recorded(doc: PerfDocument, what: str = "bus", seconds: float = 0.3) -> Simulation:
    run = Simulation(doc, LOOKUP, window=0.1, programs={"A1": program(what)})
    run.record_traffic = True
    run.advance(seconds)
    return run


def became(run: Simulation) -> dict[int, tuple[str, str]]:
    return {one.address: (one.why, one.text) for one in run.called}


# -- the messages --------------------------------------------------------------


def test_every_message_is_kept_with_who_it_was_for() -> None:
    run = recorded(on_the_bus())
    first, *_, last = run.traffic
    # The OLED is set up in one message, whose first byte says that commands follow.
    dots = next(one for one in run.traffic if one.who == "U1")
    assert (dots.bus, dots.address, dots.reading, dots.acked, dots.data[0]) == ("i2c", 0x3C, False, True, 0x00)
    # And the program ends by reading the expander, whose byte it says on its serial port.
    assert (last.who, last.reading, last.data) == ("J1", True, b"\x99")
    nobody = next(one for one in run.traffic if not one.acked)
    assert (nobody.address, nobody.who, nobody.count) == (0x50, "", 0)
    times = [one.at for one in run.traffic]
    assert times == sorted(times) and 0 <= first.at < last.at < 0.3


def test_nothing_is_kept_until_it_is_asked_for_but_the_addresses_are() -> None:
    run = Simulation(on_the_bus(), LOOKUP, window=0.1, programs={"A1": program("bus")})
    run.advance(0.3)
    assert run.traffic == () and run.traffic_said == () and not run.record_traffic
    assert {one.address: (one.times, one.acked, one.who) for one in run.called} == {
        0x27: (11, True, "J1"), 0x3C: (2, True, "U1"), 0x50: (1, False, "")}
    run.record_traffic = True
    run.record_traffic = False
    assert run.traffic == ()


def test_a_run_is_the_same_whether_it_is_written_down_or_not() -> None:
    quiet = Simulation(on_the_bus(), LOOKUP, window=0.1, programs={"A1": program("bus")})
    quiet.advance(0.3)
    loud = recorded(on_the_bus())
    assert loud.volts == quiet.volts and loud.time == quiet.time
    assert loud.chips["A1"].chip.cycle == quiet.chips["A1"].chip.cycle


def test_i2c_done_by_hand_is_seen_too() -> None:
    p = pins_of("ds3231-rtc")
    run = recorded(circuit(
        [stock("A1", "arduino-nano"), stock("U1", "ds3231-rtc")],
        P5V=f"{on('+5V')} U1.{p['VCC']}", GND=f"{on('GND')} U1.{p['GND']}",
        SDA=f"{on('D2')} U1.{p['SDA']}", SCL=f"{on('D3')} U1.{p['SCL']}"), "soft")
    assert [(one.address, one.reading, one.data, one.who) for one in run.traffic] == [
        (0x68, False, b"\x0e\x42", "U1"), (0x68, False, b"\x0e", "U1"), (0x68, True, b"\x42", "U1"),
        (0x33, False, b"", ""),
    ]
    assert [one.text for one in run.traffic_said] == [
        "writes 0x42 to 0x0E: its settings", "reads one byte from 0x0E: its settings"]


def test_spi_is_a_message_for_each_time_a_part_is_selected() -> None:
    run = test_simsd.wired()
    run.record_traffic = True
    run.advance(0.01)
    # Ten bytes for nobody wake a card, and then it is told to start and says that it is idle.
    asleep, start = run.traffic[:2]
    assert (asleep.bus, asleep.address, asleep.who, asleep.acked, asleep.count) == ("spi", None, "", False, 10)
    assert (start.who, start.acked) == ("J1", True) and start.data[1:7] == b"\x40\0\0\0\0\x95" and 0x01 in start.back
    assert run.unseen_spi == ()


def test_a_question_asked_over_and_over_is_one_message_with_a_count() -> None:
    run = test_simcards.reading()
    run.record_traffic = True
    run.advance(0.05)
    waiting = max(run.traffic, key=lambda one: one.times)
    assert waiting.times > 100 and waiting.who == "J1"
    assert not run.traffic_dropped


def test_the_oldest_are_let_go_of_and_counted() -> None:
    log = Log()
    tap = ChipTap(log, "A1", lambda: 0.0, {})
    for k in range(MOST_KEPT + 7):
        tap.called(k & 127, False, None)
    assert len(log.transfers()) == MOST_KEPT and log.dropped == 7
    assert log.transfers()[0].address == 7


def test_spi_the_circuit_carries_is_said_to_be_missing() -> None:
    p = pins_of("74hc595")
    run = recorded(circuit(
        [stock("A1", "arduino-nano"), stock("U1", "74hc595")],
        P5V=f"{on('+5V')} U1.{p['VCC']} U1.{p['SRCLR']}", GND=f"{on('GND')} U1.{p['GND']} U1.{p['OE']}",
        CLK=f"{on('D13')} U1.{p['SRCLK']}", DATA=f"{on('D11')} U1.{p['SER']}", LATCH=f"{on('D10')} U1.{p['RCLK']}",
    ), "draw", 0.02)
    assert run.unseen_spi == ("A1",) and run.traffic == ()


# -- what became of an address -------------------------------------------------


def test_an_address_nobody_is_at_names_the_part_that_is_never_called() -> None:
    run = recorded(on_the_bus(lcd="LCD1602 I2C 0x3F"), seconds=1.0)
    assert became(run)[0x27] == ("other-address", "nobody answers, and the program never calls J1 (0x3F)")
    assert became(run)[0x3C] == ("", "U1 answers")
    # The other display answers, so nothing was said of the blank one before.
    [finding] = run.findings
    assert (finding.code, finding.ref, finding.pin) == ("chip-i2c-address", "A1", "J1")
    assert finding.numbers == {"address": 0x27, "limit": 0x3F}


def test_a_program_that_looks_for_everybody_is_told_of_nobody() -> None:
    run = test_simi2c.on_the_wires(U1="gy-bmp280", U4="24lc256")
    run.advance(3.0)
    assert not run.findings
    assert {why for why, _ in became(run).values()} == {"", "not-here"}


def test_why_nobody_answers() -> None:
    alone = recorded(circuit([stock("A1", "arduino-nano")], GND=on("GND")))
    assert {why for why, _ in became(alone).values()} == {"nobody-there"}
    elsewhere = recorded(on_the_bus("A3", "A5"))
    assert became(elsewhere)[0x27] == (
        "other-pins", "nobody answers: on other pins than the program uses there is U1 (0x3C), J1 (0x27)")
    doc = on_the_bus()
    back = pins_of("lcd-1602-i2c")
    dark = replace(doc, nets=tuple(
        replace(net, nodes=tuple(n for n in net.nodes if (n.component_ref, n.pin) != ("J1", back["VCC"])))
        for net in doc.nets))
    assert became(recorded(dark))[0x27] == ("no-power", "nobody answers: J1 (0x27) is there and has no power")


def wired(*, without: tuple[str, ...] = (), lcd: str = "", **pins: str) -> PerfDocument:
    """A display alone on a Nano: which of its wires are left out, and which of the Nano's pins they go to."""
    back = pins_of("lcd-1602-i2c")
    at = {"VCC": "+5V", "GND": "GND", "SDA": "A4", "SCL": "A5", **pins}
    return circuit([stock("A1", "arduino-nano"), stock("J1", "lcd-1602-i2c", lcd or None)], **{
        {"VCC": "P5V"}.get(name, name): f"{on(pin)} J1.{back[name]}" for name, pin in at.items() if name not in without})


def warned(run: Simulation) -> set[tuple[str, str, str]]:
    return {(one.code, one.ref, one.pin) for one in run.findings if "i2c" in one.code or "spi" in one.code}


def test_a_part_that_is_wired_wrongly_is_not_said_to_be_missing() -> None:
    """The list said that nothing is on the two wires, beside a warning that they are swapped."""
    turned = recorded(wired(SDA="A5", SCL="A4"), seconds=1.0)
    assert became(turned)[0x27] == (
        "wires-swapped", "nobody answers: J1 (0x27) is there, with its SDA and SCL the wrong way round")
    assert became(turned)[0x3C][0] == "not-here" and warned(turned) == {("i2c-crossed", "J1", "")}
    for gone in ("SDA", "SCL"):
        run = recorded(wired(without=(gone,)), seconds=1.0)
        assert became(run)[0x27] == (
            "wire-missing", f"nobody answers: J1 (0x27) is there, but its {gone} goes to no pin of the chip")
        assert warned(run) == {("i2c-wire-missing", "J1", gone)}
    # Beside a part that answers it is told all the same, once the program has gone on calling.
    both = on_the_bus()
    clock = pins_of("lcd-1602-i2c")["SCL"]
    half = replace(both, nets=tuple(
        replace(net, nodes=tuple(n for n in net.nodes if (n.component_ref, n.pin) != ("J1", clock))) for net in both.nets))
    run = recorded(half, seconds=1.0)
    assert became(run)[0x27][0] == "wire-missing" and became(run)[0x3C][0] == ""
    assert warned(run) == {("i2c-wire-missing", "J1", "SCL")}


def test_a_display_with_no_power_is_what_is_wrong_and_not_the_bus() -> None:
    for lcd in ("", "LCD1602 I2C 0x3F"):  # called or not
        run = recorded(wired(without=("VCC",), lcd=lcd), seconds=1.0)
        assert warned(run) == {("i2c-no-power", "J1", "")}
    weak = replace(wired(VCC="3V3"), parts=tuple(
        replace(part, value="LCD1602 I2C") for part in wired().parts))
    assert not warned(recorded(weak, seconds=1.0))


def test_a_part_its_own_pin_keeps_off_has_its_power() -> None:
    """An MCP23008 with nothing on its RESET was said to have none."""
    run = test_simports.eights(reset=False)
    assert became(run)[0x20] == ("held-off", "nobody answers: U1 (0x20) has power, but its RESET pin keeps it off")
    assert warned(run) == {("i2c-held-off", "U1", "RESET")}


def test_a_part_behind_a_converter_with_no_power_is_not_said_to_have_none() -> None:
    run = test_simi2c.over_a_converter(low="GND")
    assert became(run)[0x68] == ("converter-off", "nobody answers: U1 (0x68) is behind U2, which has no power")
    assert ("i2c-converter-off", "U1", "U2") in warned(run)


def test_a_part_is_only_named_for_an_address_it_can_have() -> None:
    """A call to 0x50 was answered with the display at 0x3F, which can never be there."""
    run = recorded(on_the_bus(lcd="LCD1602 I2C 0x3F"), seconds=1.0)
    assert became(run)[0x50] == ("not-here", "nobody answers: nothing on these wires has this address")
    assert became(run)[0x27][0] == "other-address"
    for id_, can, cannot in (
            ("lcd-1602-i2c", (0x20, 0x27, 0x38, 0x3F), (0x28, 0x50)), ("gy-521", (0x68, 0x69), (0x6A,)),
            ("24lc256", (0x50, 0x57), (0x58,)), ("gy-bme280", (0x76, 0x77), (0x75,)),
            ("adafruit-ads1115", (0x48, 0x4B), (0x4C,)), ("adafruit-adxl345", (0x53, 0x1D), (0x1E,)),
            ("adafruit-vl53l0x", (0x29, 0x30), ()), ("nobody-knows", (0x50,), ())):
        assert all(could_answer(id_, at) for at in can) and not any(could_answer(id_, at) for at in cannot), id_


# -- and on SPI ----------------------------------------------------------------


def heard(run: Simulation) -> list[tuple[str, str, str]]:
    return [(one.why, one.pin, one.at) for one in run.selected]


def test_a_part_on_spi_that_answers_says_how_often_it_was_selected() -> None:
    run = test_simcards.reading()
    assert run.selected == ()
    run.advance(1.0)
    [one] = run.selected
    assert (one.chip, one.who, one.why, one.text) == ("A1", "J1", "", "hears what the program sends")
    assert one.times > 100 and one.count == run.chips["A1"].chip.sent_spi and not warned(run)


@pytest.mark.parametrize(("wiring", "why", "text", "finding"), [
    ({"supply": "D2"}, ("no-power", "", ""), "hears nothing: it has no power", ("spi-no-power", "J1", "")),
    ({"SDA": "D8"}, ("never-selected", "SDA", "D8"),
     "is never selected: the program does not pull its SDA low, which is on D8",
     ("spi-never-selected", "J1", "SDA (D8)")),
    ({"MISO": "D11", "MOSI": "D12"}, ("wrong-pins", "", "MOSI: D12 → D11, MISO: D11 → D12"),
     "hears nothing: the chip's SPI is on other pins (MOSI: D12 → D11, MISO: D11 → D12)", ("spi-not-on-port", "J1", "")),
    ({"RST": "GND"}, ("held-off", "RST", ""), "hears nothing: its RST pin keeps it off", ("spi-held-off", "J1", "RST")),
])
def test_why_a_part_on_spi_hears_nothing(
    wiring: dict[str, str], why: tuple[str, str, str], text: str, finding: tuple[str, str, str],
) -> None:
    """The tab showed bytes going by and the warnings were empty."""
    run = test_simcards.reading(**wiring)
    run.record_traffic = True
    run.advance(1.5)
    assert heard(run) == [why] and run.selected[0].text == text and run.selected[0].count == 0
    assert warned(run) == {finding}
    assert {one.who for one in run.traffic} == {""}


def test_a_part_on_spi_with_a_wire_that_goes_nowhere_or_a_neighbour_that_is_loud() -> None:
    whole = test_simcards.reading()._doc
    legs = pins_of("rc522-module")
    cut = replace(whole, nets=tuple(net for net in whole.nets if ("J1", legs["MISO"]) not in {
        (node.component_ref, node.pin) for node in net.nodes}))
    run = Simulation(cut, LOOKUP, window=0.5, programs={"A1": program("cards")})
    run.advance(0.1)
    assert heard(run) == [("wire-missing", "MISO", "")]
    loud = test_simcards.beside_a_card_module("+5V")
    loud.advance(0.12)
    assert {one.who: (one.why, one.at) for one in loud.selected}["J1"] == ("talked-over", "J2")


def test_a_display_on_spi_is_in_the_list_with_the_rest() -> None:
    run = test_simscreens.drawn("st7735-tft-18")
    [one] = run.selected
    assert (one.who, one.why) == ("J1", "") and one.count > 100 and one.times


def test_what_the_wiring_says_before_any_program() -> None:
    assert [one.swapped for one in wired_addresses(wired(SDA="A5", SCL="A4"), LOOKUP)] == [True]
    assert [one.swapped for one in wired_addresses(wired(SDA="A5", SCL="D4"), LOOKUP)] == [False]
    assert wired_addresses(on_the_bus(lcd="LCD1602 I2C 0x3F"), LOOKUP) == (
        Wired("U1", 0x3C, "A1", "A4", "A5"), Wired("J1", 0x3F, "A1", "A4", "A5"))
    lcd, esp = pins_of("lcd-1602-i2c"), pins_of("esp32-devkitc")
    nets = {"P5V": f"J1.{lcd['VCC']}", "GND": f"J1.{lcd['GND']}"}
    parts = [stock("A1", "esp32-devkitc"), stock("J1", "lcd-1602-i2c")]
    joined = circuit(parts, SDA=f"A1.{esp['IO21']} J1.{lcd['SDA']}", SCL=f"A1.{esp['IO22']} J1.{lcd['SCL']}", **nets)
    assert wired_addresses(joined, LOOKUP) == (Wired("J1", 0x27, "A1", "IO21", "IO22"),)
    # With no controller on them it is still at its address.
    loose = circuit(parts[1:], SDA=f"J1.{lcd['SDA']}", SCL=f"J1.{lcd['SCL']}", **nets)
    assert wired_addresses(loose, LOOKUP) == (Wired("J1", 0x27, "", "", ""),)


def test_an_address_written_in_a_value_is_where_the_part_is() -> None:
    """The simulator read it and the check did not, so two displays at one address went unsaid."""
    for value, at in (("LCD1602 I2C", 0x27), ("LCD1602 I2C 0x3F", 0x3F), ("LCD1602 I2C 0x3c", 0x3C),
                      ("LCD1602 I2C 0x20", 0x20), ("LCD1602 I2C 0x45", 0x27), ("LCD1602 I2C PCF8574A", 0x3F),
                      ("LCD1602 I2C PCF8574A 0x39", 0x39)):
        doc = on_the_bus(lcd=value)
        assert {one.address for one in wired_addresses(doc, LOOKUP) if one.ref == "J1"} == {at}
        run = Simulation(doc, LOOKUP)
        model = run.models["J1"].bus
        assert model is not None and model.device.address == at
        assert (("J1", "address-not-possible") in run.notes) == ("0x45" in value)
    doc = on_the_bus()
    doc = replace(doc, parts=(*doc.parts, replace(stock("U2", "ssd1306-i2c-gnd-vcc"), value="SSD1306 OLED 0x3D")))
    oled = pins_of("ssd1306-i2c-gnd-vcc")
    lines = {"DATA": "SDA", "CLK": "SCL"}
    doc = replace(doc, nets=tuple(
        replace(net, nodes=(*net.nodes, NetNode("U2", oled[lines[net.name]]))) if net.name in lines else net
        for net in doc.nets))
    assert not same_addresses(doc, LOOKUP)


# -- in words ------------------------------------------------------------------


def told(device: object, *messages: tuple[int, ...] | int) -> list[str]:
    """What ``device`` was told in words: a message is its bytes, or how many are read."""
    log = Log()
    tap = ChipTap(log, "A1", lambda: 0.0, {id(device): "U1"})
    for message in messages:
        tap.called(device.address, isinstance(message, int), device)  # type: ignore[attr-defined]
        device.begin()  # type: ignore[attr-defined]
        for value in range(message) if isinstance(message, int) else message:
            if isinstance(message, int):
                tap.passed(device.read())  # type: ignore[attr-defined]
            else:
                device.write(value)  # type: ignore[attr-defined]
                tap.passed(value)
    return [one.text for one in in_words(log.transfers(), log.before(), {"U1": device}, {"U1": (20, 4)})]


def nibbles(value: int, letter: bool, light: int = 8) -> list[tuple[int, ...]]:
    """A byte as the usual library sends it: each half with E up, and then with E down."""
    return [(half << 4 | light | e | letter,) for half in (value >> 4, value & 15) for e in (4, 0)]


def test_the_letters_a_program_writes_are_read_off_its_messages() -> None:
    lcd = Backpack(0x27, lambda _on: None)
    start = [(0x2C,), (0x28,)]  # half a byte, that it goes by halves from here on
    words = told(lcd, *start, *nibbles(0x28, False), *nibbles(0x0C, False), *nibbles(0x01, False),
                 *nibbles(0x80 | 0x14, False), *(m for c in b"22.5\xdfC" for m in nibbles(c, True)),
                 *nibbles(0x80 | 0x40, False), *nibbles(ord("!"), True), (0x00,))
    assert words == [
        "sets the display up", "switches the display on", "clears the screen", "goes to row 3, column 1",
        'writes "22.5°C"', "goes to row 2, column 1", 'writes "!"', "switches the light off"]


def test_a_letter_whose_first_half_is_no_longer_kept_is_still_read() -> None:
    lcd = Backpack(0x27, lambda _on: None)
    for (value,) in [(0x2C,), (0x28,), *nibbles(0x28, False)]:
        lcd.write(value)
    first, second = nibbles(ord("A"), True)[:2], nibbles(ord("A"), True)[2:]
    for (value,) in first:
        lcd.write(value)
    assert told(lcd, *second, *(m for c in b"BC" for m in nibbles(c, True))) == ['writes "ABC"']


def test_a_dark_picture_is_told_from_one_with_something_on_it() -> None:
    page = (0x40, *bytes(16))
    oled = Oled(0x3C)
    assert told(oled, (0x00, 0xAE, 0x20), (0x00, 0x00), (0x00, 0x8D, 0x14, 0xAF), (0x00, 0x21, 0, 127),
                *[page] * 64) == [
        "switches the display off", "sets the display up", "switches the display on",
        "sends 1024 bytes of picture, all of it dark"]
    assert told(oled, *[page] * 63, (0x40, *bytes(15), 1)) == ["sends 1024 bytes of picture"]
    assert told(oled, (0x40, 1)) == ["sends one byte of picture"]


def test_registers_are_called_by_what_they_are_for() -> None:
    sensor = Bosch(0x76, Around(), damp=False)
    assert told(sensor, (0xD0,), 1, (0xF4, 0x27), (0xF7,), 6, (0x10,)) == [
        "reads one byte from 0xD0: which chip it is", "writes 0x27 to 0xF4: how it measures",
        "reads 6 bytes from 0xF7: what it measures", "asks for 0x10"]
    memory = Eeprom(0x50, False)
    assert told(memory, (0x01, 0x20, 1, 2, 3), (0x01, 0x20), 2, 3) == [
        "writes 3 bytes to 0x0120", "reads 2 bytes from 0x0120", "reads 3 bytes, going on where it was"]


def test_the_example_with_a_display_says_what_it_shows() -> None:
    doc = parse_document_or_throw((EXAMPLES / "room-thermometer.perf").read_text(encoding="utf-8"))
    code = Program.from_hex("room-thermometer", (EXAMPLES / "room-thermometer.hex").read_text(encoding="utf-8"))
    run = Simulation(doc, LOOKUP, programs={"A1": code})
    run.record_traffic = True
    run.advance(1.5)
    said = [one.text for one in run.traffic_said]
    assert 'writes "Room thermometer"' in said and any("22.0°C" in one for one in said)


@pytest.mark.parametrize("language", ["tr", "zh"])
def test_every_sentence_is_said_in_the_windows_language(language: str) -> None:
    before = i18n.language()
    try:
        i18n.set_language(language)
        fields = {"who": "J1", "others": "J1 (0x3F), U2 (0x76)", "text": 'a "b": c', "row": 2, "column": 11,
                  "count": 128, "register": "0xF7", "value": "0x27", "purpose": "what it measures",
                  "lead": "RESET", "at": "D8"}
        for template in (*CALLED_TEMPLATES.values(), *SELECTED_TEMPLATES.values(), *SAID_TEMPLATES):
            english = template.format(**fields)
            said = say_traffic(english)
            assert said == i18n.t(template).format(**{**fields, "purpose": i18n.t("what it measures")}), english
            assert said != english
    finally:
        i18n.set_language(before)
