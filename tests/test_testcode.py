"""The smoke test asks each part in its own way, with the pins it is really on."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from perfboard_studio import jobs, testcode
from perfboard_studio.catalog import catalog_part
from perfboard_studio.command import CommandBus
from perfboard_studio.commands import AddNetPayload
from perfboard_studio.firmware import McuReport, detect_mcus, generate_arduino_smoke_test
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import NetNode

from .test_powerup import bench

LOOKUP = footprint_lookup()


def pin(id_: str, name: str) -> str:
    part = catalog_part(id_)
    assert part is not None
    names = {named.upper(): number for number, named in part.pin_names}
    return names.get(name.upper(), name)


def wired(parts: dict[str, str], *nets: tuple[str, ...]) -> CommandBus:
    """A design with these parts and nets, a net as "U1.D2 U2.DATA"; one called GND is a ground."""
    bus = bench(*parts.items())
    for index, net in enumerate(nets):
        name = "GND" if ".GND" in net[0] else "+5V" if ".+5V" in net[0] else f"N{index}"
        nodes = tuple(NetNode(ref, pin(parts[ref], lead)) for ref, lead in (end.split(".") for end in net))
        assert bus.dispatch("net.add", AddNetPayload(
            name=name, nodes=nodes,
            net_class={"GND": "ground", "+5V": "power"}.get(name, "signal"))).ok
    return bus


def report(bus: CommandBus) -> McuReport:
    (one,) = detect_mcus(bus.document, LOOKUP)
    return one


def sketch(bus: CommandBus) -> str:
    text = generate_arduino_smoke_test(report(bus), "Bench")
    assert text.count("{") == text.count("}") and text.count("(") == text.count(")")
    # Every constant it uses is one it has.
    assert set(re.findall(r"\bPIN_\w+", text)) == set(re.findall(r"^const int (PIN_\w+)", text, re.M))
    return text


def test_every_part_it_knows_is_in_the_catalogue_with_those_pins() -> None:
    for id_, (_kind, names) in testcode.DEVICE_PINS.items():
        part = catalog_part(id_)
        assert part is not None, id_
        if part.pin_names:
            assert set(names) <= {name for _number, name in part.pin_names}, id_
    for id_, (_kind, name) in testcode.SECOND_DEVICE.items():
        part = catalog_part(id_)
        assert part is not None and name in {named for _number, named in part.pin_names}, id_
    assert all(catalog_part(id_) is not None for id_ in testcode._ADDRESSES)


@pytest.mark.parametrize(("id_", "wires", "kind", "said"), [
    ("dht22", ("DATA",), "dht", "readDht(PIN_X1_DATA, data)"),
    ("ds18b20", ("DQ",), "ds18b20", "readDs18b20(PIN_X1_DQ, celsius)"),
    ("hc-sr04", ("TRIG", "ECHO"), "distance", "distanceCm(PIN_X1_TRIG, PIN_X1_ECHO)"),
    ("servo-header", ("PWM",), "servo", "turnServo(PIN_X1_PWM, 1000)"),
    ("tm1637-display", ("CLK", "DIO"), "tm1637", "showNumber(PIN_X1_CLK, PIN_X1_DIO, "),
    ("max7219-matrix", ("DIN", "CS", "CLK"), "max7219", "tryMatrix(PIN_X1_DIN, PIN_X1_CS, PIN_X1_CLK)"),
    ("max7219-matrix-4", ("DIN", "CS", "CLK"), "max7219", "tryMatrix(PIN_X1_DIN, PIN_X1_CS, PIN_X1_CLK)"),
    ("74hc595", ("SER", "SRCLK", "RCLK"), "shift", "tryOutputs(PIN_X1_SER, PIN_X1_SRCLK, PIN_X1_RCLK)"),
    ("ws2812b-strip", ("DIN",), "strip", "tryStrip(PIN_X1_DIN)"),
    ("lcd-1602", ("RS", "E", "D4", "D5", "D6", "D7"), "letters",
     "{PIN_X1_RS, PIN_X1_E, PIN_X1_D4, PIN_X1_D5, PIN_X1_D6, PIN_X1_D7}"),
    ("ky-040-encoder", ("CLK", "DT"), "encoder", "watchTurns(PIN_X1_CLK, PIN_X1_DT, "),
    ("hc-sr501", ("OUT",), "digital", "watch(PIN_X1_OUT, "),
    ("reed-switch-glass", ("1",), "contact", "watch(PIN_X1_1, "),
    ("tsop38238", ("OUT",), "remote", "hears a remote"),
    ("irf520-module", ("SIG",), "motor", "digitalWrite(PIN_X1_SIG, HIGH)"),
    ("relay-module-1ch", ("IN",), "relay-module", "digitalWrite(PIN_X1_IN, HIGH)"),
    ("relay-module-2ch", ("IN1", "IN2"), "relay-module", "digitalWrite(PIN_X1_IN2, LOW);\n  delay(800);"),
    ("relay-module-4ch", ("IN1", "IN3"), "relay-module", "digitalWrite(PIN_X1_IN3, LOW);\n  delay(800);"),
])
def test_a_part_is_asked_in_its_own_way(id_: str, wires: tuple[str, ...], kind: str, said: str) -> None:
    bus = wired({"A1": "arduino-nano", "X1": id_},
                *((f"A1.D{n}", f"X1.{lead}") for n, lead in enumerate(wires, 2)))
    assert [one.kind for one in report(bus).devices] == [kind]
    text = sketch(bus)
    assert said in text and "Not tried" not in text and "Wire." not in text


def test_a_thermometer_in_a_transistor_s_case_is_read_and_drives_nothing() -> None:
    bus = wired({"A1": "arduino-nano", "U2": "lm35"}, ("A1.A0", "U2.VOUT"), ("A1.+5V", "U2.+VS"))
    assert "analogRead(PIN_U2_VOUT)" in sketch(bus)
    # On a pin that reads no voltage it is named, and not asked.
    bus = wired({"A1": "arduino-nano", "U2": "lm35"}, ("A1.D5", "U2.VOUT"))
    assert report(bus).devices == () and "//   PIN_U2_VOUT (U2 VOUT " in sketch(bus)


def test_a_buzzer_is_left_quiet_whichever_side_of_it_the_pin_is_on() -> None:
    high = wired({"A1": "arduino-nano", "BZ1": "buzzer-active-12mm"}, ("A1.D6", "BZ1.+"), ("A1.GND", "BZ1.-"))
    assert "beep(PIN_BZ1, HIGH)" in sketch(high).replace("PIN_BZ1_P", "PIN_BZ1")
    low = wired({"A1": "arduino-nano", "BZ1": "buzzer-active-12mm"}, ("A1.D6", "BZ1.-"), ("A1.+5V", "BZ1.+"))
    assert ", LOW);" in next(line for line in sketch(low).splitlines() if "beep(PIN" in line)


def test_a_motor_runs_only_behind_a_transistor() -> None:
    parts = {"A1": "arduino-nano", "M1": "dc-motor-130", "Q1": "irlz44n"}
    behind = wired(parts, ("A1.D9", "Q1.G"), ("Q1.D", "M1.B"), ("A1.GND", "Q1.S"), ("A1.+5V", "M1.A"))
    assert "M1 DC motor: runs" in sketch(behind)
    assert "Not tried" in sketch(wired(parts, ("A1.D9", "M1.B"), ("A1.+5V", "M1.A")))
    fan = {"A1": "arduino-nano", "M1": "fan-5v", "Q1": "irlz44n"}
    ends = ("A1.D9", "Q1.G"), ("A1.GND", "Q1.S")
    assert "M1 Fan 5V: runs" in sketch(wired(fan, *ends, ("Q1.D", "M1.Black"), ("A1.+5V", "M1.Red")))


def test_what_is_on_the_i2c_wires_is_looked_for_where_it_answers() -> None:
    parts = {"A1": "arduino-nano", "J1": "lcd-1602-i2c", "U2": "gy-bme280", "U3": "ssd1306-i2c-gnd-vcc"}
    text = sketch(wired(parts, ("A1.A4", "J1.SDA", "U2.SDA", "U3.SDA"), ("A1.A5", "J1.SCL", "U2.SCL", "U3.SCL")))
    assert text.count("#include <Wire.h>") == text.count("byte findI2c(") == text.count("  Wire.begin();") == 1
    assert 'sayI2c(F("U2 GY-BME280"), findI2c(0x76, 0x77));' in text
    assert "tryLcd(" in text and "tryOled(" in text
    # An AVR has its two wires on two pins: the other way round nothing is there.
    crossed = wired(parts, ("A1.A5", "J1.SDA"), ("A1.A4", "J1.SCL"))
    assert report(crossed).devices == () and "Wire" not in sketch(crossed)


def test_an_esp32_is_told_which_two_pins_its_wires_are_on() -> None:
    bus = wired({"A1": "esp32-devkit-v1", "J1": "lcd-1602-i2c"}, ("A1.D21", "J1.SDA"), ("A1.D22", "J1.SCL"))
    assert "Wire.begin(PIN_J1_SDA, PIN_J1_SCL);" in sketch(bus)


def test_a_net_somebody_named_keeps_its_name() -> None:
    bus = bench(("A1", "arduino-nano"), ("U2", "dht22"))
    assert bus.dispatch("net.add", AddNetPayload(name="CLIMATE", nodes=(NetNode("A1", "9"), NetNode("U2", "2")))).ok
    assert "readDht(PIN_CLIMATE, data)" in sketch(bus)


def test_an_attiny_tries_what_needs_no_words() -> None:
    bus = wired({"U1": "attiny85", "BZ1": "buzzer-active-12mm", "U2": "dht22"}, ("U1.PB0", "BZ1.+"), ("U1.PB1", "U2.DATA"))
    text = sketch(bus)
    assert "beep(" in text and "readDht" not in text and "Serial" not in text
    assert "Not tried" in text


def test_no_plain_char_counts_below_zero() -> None:
    """A char has no sign on an ESP32 or a Pico: a loop that waits for one to go below zero never
    ends there, and only there."""
    from perfboard_studio import jobs

    for module in (jobs, testcode):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert not re.findall(r"(?<!signed )\bchar (\w+) = [^;]*; \1 (?:>=|>|<) 0|(?<!signed )\bchar \w+ = -", source)


def test_a_distance_is_measured_once_serial_has_said_everything() -> None:
    """The real core prints by interrupts, and ``pulseIn`` does not count while one runs."""
    ping = testcode._HELPERS["distance"]
    assert 0 < ping.index("Serial.flush();") < ping.index("pulseIn(")


def test_nothing_comes_between_the_bits_of_a_letter_that_is_sent_or_heard_by_hand() -> None:
    """The real core prints by interrupts, which made the first letter after a line unreadable."""
    timed = [text for text in (*dict.fromkeys(testcode._HELPERS.values()), *jobs.all_functions())
             if re.search(r"bit < (8|10); bit\+\+", text) and re.search(r"delayMicroseconds\(10[01]\)", text)]
    assert len(timed) >= 4
    for text in timed:
        for loop in re.finditer(r"for \(byte bit = 0; bit < \d+; bit\+\+", text):
            assert text.count("noInterrupts()", 0, loop.start()) == text.count(" interrupts()", 0, loop.start()) + 1
