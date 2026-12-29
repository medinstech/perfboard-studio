"""The ready program that tries every part, run in the simulator on boards it has never seen."""

from __future__ import annotations

import re
import time
from dataclasses import replace
from pathlib import Path

import pytest

from perfboard_studio import boardtester, data_board_tester, testcode
from perfboard_studio.boardtester import board_test
from perfboard_studio.command import CommandBus
from perfboard_studio.firmware import detect_mcus, generate_arduino_smoke_test
from perfboard_studio.i2caddress import i2c_address
from perfboard_studio.model import PerfDocument
from perfboard_studio.powerup import bus_choices
from perfboard_studio.signalpin import signal_choices
from perfboard_studio.simbus import DotScreen
from perfboard_studio.simlcd import LcdScreen
from perfboard_studio.simulation import Simulation

from .test_powerup import bench, power
from .test_simchip import on_the_bus
from .test_testcode import LOOKUP, report, wired

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tools" / "board_tester"


def said(bus: CommandBus, seconds: float) -> list[str]:
    """What the program sends on its serial port in the board's first moments."""
    return tried(bus.document, seconds)[1]


def tried(doc: PerfDocument, seconds: float) -> tuple[Simulation, list[str]]:
    program = board_test(detect_mcus(doc, LOOKUP)[0])
    assert program is not None
    run = Simulation(doc, LOOKUP, wiring="circuit", window=0.05, programs={"A1": program})
    stop = time.monotonic() + 60
    run.advance(seconds, lambda: time.monotonic() < stop)
    return run, bytes(run.chips["A1"].take_sent()).decode().split("\r\n")[:-1]


def test_it_is_built_from_the_code_the_sketch_has() -> None:
    text = boardtester.source((HERE / "tester.cpp").read_text(encoding="utf-8"))
    header = (HERE / "Arduino.h").read_text(encoding="utf-8")
    assert boardtester.digest(text, header) == data_board_tester.DIGEST, (
        "run python tools/build_board_tester.py")


def test_every_way_of_asking_is_in_its_table() -> None:
    kinds = set(testcode.DeviceKind.__value__.__args__)
    assert set(boardtester._KIND_OF) == kinds - {"dht"}
    code = (HERE / "tester.cpp").read_text(encoding="utf-8")
    for kind in boardtester.KINDS:
        assert re.search(rf"case {kind}:", code), kind


def test_sensors_and_displays_answer() -> None:
    bus = wired(
        {"A1": "arduino-nano", "U1": "dht22", "U2": "hc-sr04", "U3": "adafruit-sht31", "J1": "lcd-1602-i2c",
         "BZ1": "buzzer-active-12mm", "DS1": "tm1637-display", "SW1": "tact-6x6", "RV1": "bourns-3296w"},
        ("A1.+5V", "U1.VDD", "U2.VCC", "U3.VIN", "J1.VCC", "DS1.VCC", "RV1.1"),
        ("A1.GND", "U1.GND", "U2.GND", "U3.GND", "J1.GND", "BZ1.-", "DS1.GND", "RV1.3", "SW1.2"),
        ("A1.D2", "U1.DATA"), ("A1.D3", "U2.TRIG"), ("A1.D4", "U2.ECHO"), ("A1.D5", "BZ1.+"),
        ("A1.D6", "DS1.CLK"), ("A1.D7", "DS1.DIO"), ("A1.D8", "SW1.1"), ("A1.A0", "RV1.W"),
        ("A1.A4", "U3.SDA", "J1.SDA"), ("A1.A5", "U3.SCL", "J1.SCL"))
    lines = said(bus, 3.4)
    assert re.fullmatch(r"RV1 3296W: 5\d\d", next(line for line in lines if "RV1" in line))
    assert "U1 DHT22: 22.00 C, 45.00 %" in lines
    assert any(re.fullmatch(r"U2 HC-SR04: \d+\.\d\d cm", line) for line in lines)
    assert "U3 SHT31: answers at 0x44" in lines and "J1 LCD1602 I2C: answers at 0x27" in lines
    assert "BZ1 Buzzer: beeps" in lines and "DS1 TM1637: counts" in lines
    assert "SW1: HIGH" in lines


@pytest.mark.parametrize("value", ["LCD1602 I2C 0x3F", "LCD1602 I2C 0x27", "LCD1602 I2C"])
def test_a_display_whose_value_says_its_address_is_tried(value: str) -> None:
    """It was none of the parts the program knew, and stood there with its blocks full."""
    doc = on_the_bus(lcd=value)
    run, lines = tried(doc, 0.5)
    at = "0x3F" if "3F" in value else "0x27"
    assert f"J1 {value}: answers at {at}" in lines and "U1 SSD1306 OLED: answers at 0x3C" in lines
    letters = run.screen("J1")
    assert isinstance(letters, LcdScreen) and letters.text == ("Hello!", "")
    assert f'sayI2c(F("J1 {value}"), tryLcd("Hello!"));' in generate_arduino_smoke_test(detect_mcus(doc, LOOKUP)[0])


def test_two_displays_of_a_kind_are_each_tried_at_their_own_address() -> None:
    bus = wired(
        {"A1": "arduino-nano", "J1": "lcd-1602-i2c", "J2": "lcd-1602-i2c", "U1": "ssd1306-i2c-gnd-vcc",
         "U2": "sh1106-i2c-gnd-vcc"},
        ("A1.+5V", "J1.VCC", "J2.VCC", "U1.VCC", "U2.VCC"), ("A1.GND", "J1.GND", "J2.GND", "U1.GND", "U2.GND"),
        ("A1.A4", "J1.SDA", "J2.SDA", "U1.SDA", "U2.SDA"), ("A1.A5", "J1.SCL", "J2.SCL", "U1.SCL", "U2.SCL"))
    values = {"J2": " 0x3F", "U2": " 0x3D"}
    doc = replace(bus.document, parts=tuple(
        replace(part, value=part.value + values.get(part.ref, "")) for part in bus.document.parts))
    sketch = generate_arduino_smoke_test(detect_mcus(doc, LOOKUP)[0])
    for call in ('tryLcd("Hello!", 0x27)', 'tryLcd("Hello!", 0x3F)', "tryOled(0x3C)", "tryOled(0x3D)"):
        assert sketch.count(call) == 1
    assert sketch.index("oledFirst = 0;", sketch.index("void loop")) < sketch.index("tryOled(0x3C)")
    pictures = []
    for seconds in (1.0, 3.0):
        run, lines = tried(doc, seconds)
        assert {line.split(": ")[1] for line in lines} == {f"answers at 0x{at}" for at in ("27", "3F", "3C", "3D")}
        for ref in ("J1", "J2"):
            letters = run.screen(ref)
            assert isinstance(letters, LcdScreen) and letters.text == ("Hello!", "")
        dots = [run.screen(ref) for ref in ("U1", "U2")]
        assert all(isinstance(one, DotScreen) and any(one.pages) for one in dots)
        pictures.append([bytes(one.pages) for one in dots if isinstance(one, DotScreen)])
    # The squares change places on each, every round.
    assert all(one != other for one, other in zip(*pictures, strict=True))


def test_a_display_where_nobody_looks_for_one_is_tried_there() -> None:
    doc = on_the_bus(lcd="LCD1602 I2C 0x22")
    assert 'tryLcd("Hello!", 0x22)' in generate_arduino_smoke_test(detect_mcus(doc, LOOKUP)[0])
    letters = tried(doc, 1.0)[0].screen("J1")
    assert isinstance(letters, LcdScreen) and letters.text == ("Hello!", "")


@pytest.mark.parametrize("id_", sorted(testcode._ADDRESSES))
def test_every_part_with_an_address_answers_once_the_menu_has_wired_it(id_: str) -> None:
    """The supply, the two data wires, the address asked and the simulator's own model of the
    part, all from one place each: what a newcomer gets from three clicks."""
    bus = bench(("A1", "arduino-nano"), ("U2", id_))
    power(bus, "U2", "3V3" if id_.endswith("3v3") or id_ == "gy-bmp280" else "+5V")
    (joined,) = bus_choices(bus.document, LOOKUP, "U2")
    assert bus.dispatch("part.power", joined.payload).ok
    answers = [line for line in said(bus, 1.2) if line.startswith("U2 ")]
    part = next(p for p in bus.document.parts if p.ref == "U2")
    at = i2c_address(id_, part.value, {})
    assert at is not None and answers and answers[0].endswith(f"answers at 0x{at:02X}"), answers


def test_a_part_that_is_not_there_is_said_to_give_no_answer() -> None:
    bus = wired({"A1": "arduino-nano", "U1": "ds18b20", "U3": "adafruit-sht31"},
                ("A1.D2", "U1.DQ"), ("A1.A4", "U3.SDA"), ("A1.A5", "U3.SCL"))
    lines = said(bus, 0.3)
    assert "U1 DS18B20: no answer" in lines and "U3 SHT31: no answer" in lines


def test_a_chip_it_was_not_built_for_and_a_board_with_nothing_on_it_have_none() -> None:
    assert board_test(report(wired({"A1": "arduino-nano", "U2": "nrf24l01"}, ("A1.D9", "U2.CE")))) is None
    for chip, pin in (("esp32-devkit-v1", "D4"), ("sparkfun-pro-micro", "D4")):
        assert board_test(report(wired({"A1": chip, "U1": "dht22"}, (f"A1.{pin}", "U1.DATA")))) is None


def test_more_parts_than_the_table_holds_leave_the_program_whole() -> None:
    parts = {"A1": "arduino-nano", **{f"U{n}": "adafruit-sht31" for n in range(80)}}
    bus = wired(parts, ("A1.A4", *(f"U{n}.SDA" for n in range(80))), ("A1.A5", *(f"U{n}.SCL" for n in range(80))))
    program, short = board_test(report(bus)), board_test(report(wired(
        {"A1": "arduino-nano", "U1": "dht22"}, ("A1.D2", "U1.DATA"))))
    assert program is not None and short is not None
    at = program.flash.index(b"PSTESTER") + 1024
    assert program.flash[at:] == short.flash[at:] and program.flash[at - 1] == 0




def test_each_light_and_each_switch_of_one_body_is_called_by_its_own_lead() -> None:
    bus = bench(("A1", "arduino-nano"), ("U1", "led-bargraph-10"), ("SW1", "dip-switch-4"), ("D1", "led-5mm"))
    for ref in ("U1", "SW1", "D1"):
        assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, ref)[0].payload).ok
    answers = {line.split(":")[0] for line in said(bus, 12.0)}
    assert {*(f"U1 A{n}" for n in range(1, 11)), *(f"SW1 A{n}" for n in range(1, 5)), "D1"} <= answers, answers
