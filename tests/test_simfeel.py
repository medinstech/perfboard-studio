"""The sensors of src/perfboard_studio/simfeel.py, each read as its maker's Arduino library reads
it, and a program that asks two of them."""

from __future__ import annotations

import math
import os
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from perfboard_studio.simfeel import (
    COLOURS,
    Adxl345,
    Apds9960,
    As5600,
    Hmc5883,
    Lsm6ds3,
    Mpr121,
    Qmc5883p,
    Tcs34725,
    Vl53l0x,
    _Felt,
    heat_degrees,
    seen_colour,
    turned_degrees,
)
from perfboard_studio.simulation import Simulation

from .test_simchip import on, program
from .test_simi2c import ask, signed, tell
from .test_simulation import LOOKUP, circuit, codes, part, pins_of, stock, volts


def words(data: bytes, order: str = "little") -> list[int]:
    return [signed(data[k:k + 2], order) for k in range(0, len(data), 2)]


# -- each by itself -----------------------------------------------------------


def test_an_adxl345_feels_which_way_is_down() -> None:
    around = _Felt(across=30.0)
    device = Adxl345(0x53, around)
    assert ask(device, 1, 0x00) == b"\xe5"
    assert ask(device, 6, 0x32) == bytes(6)  # on standby
    tell(device, 0x2D, 0x08)
    assert words(ask(device, 6, 0x32)) == [128, 0, round(256 * math.cos(math.radians(30)))]
    # Sixteen g in ten bits, and in full resolution.
    tell(device, 0x31, 0x03)
    assert words(ask(device, 6, 0x32))[0] == 16
    tell(device, 0x31, 0x0B)
    assert words(ask(device, 6, 0x32))[0] == 128


def test_an_lsm6ds3_feels_which_way_is_down_and_how_warm_it_is() -> None:
    around = _Felt(across=30.0, warm=22.0)
    device = Lsm6ds3(0x6A, around)
    assert ask(device, 1, 0x0F) == b"\x69" and ask(device, 14, 0x20) == bytes(14)
    assert ask(device, 1, 0x1E) == b"\x00"
    # Its scales are not in order: 2, 16, 4 and 8 g.
    for how, milli in ((0x40, 0.061), (0x44, 0.488), (0x48, 0.122), (0x4C, 0.244)):
        tell(device, 0x10, how)
        warm, *turning, x, y, z = words(ask(device, 14, 0x20))
        assert (warm, turning, y) == (-48, [0, 0, 0], 0)
        assert x * milli == pytest.approx(500, abs=milli) and z * milli == pytest.approx(866, abs=1)
    assert ask(device, 1, 0x1E) == b"\x05"
    tell(device, 0x12, 0x01)  # told to start over
    assert ask(device, 1, 0x12) == b"\x04" and ask(device, 6, 0x28) == bytes(6)
    later = Lsm6ds3(0x6A, around, tr_c=True)
    tell(later, 0x11, 0x40)
    assert ask(later, 1, 0x0F) == b"\x6a" and words(ask(later, 2, 0x20)) == [-768]


def test_an_apds9960_sees_the_colour_and_what_is_near() -> None:
    around = _Felt(light=300.0, millimetres=100.0)
    device = Apds9960(0x39, around)
    assert ask(device, 1, 0x92) == b"\xab"
    assert ask(device, 10, 0x93) == bytes(10)
    tell(device, 0x80, 0x07)
    assert ask(device, 1, 0x93) == b"\x03"
    # As its datasheet measures it: 100 ms at a gain of 16, 100 uW/cm2 of white light.
    tell(device, 0x81, 0xDB)
    tell(device, 0x8F, 0x0A)
    clear, red, green, blue = words(ask(device, 8, 0x94))
    assert clear == 2360 and red == green == blue == 787
    # Eight pulses of 8 us, a gain of 4, a grey card at 10 cm; twice as far; and close by.
    tell(device, 0x8E, 0x47)
    assert ask(device, 1, 0x9C) == bytes([120])
    around.millimetres = 200.0
    assert ask(device, 1, 0x9C) == bytes([30])
    around.millimetres = 40.0
    assert ask(device, 1, 0x9C) == bytes([255])
    # It counts no further than its time lets it, and has no gesture to tell.
    around.light = 1e5
    tell(device, 0x81, 0xFF)
    assert int.from_bytes(ask(device, 2, 0x94), "little") == 1025
    tell(device, 0x80, 0x45)
    assert ask(device, 2, 0xAE) == bytes(2)


def test_an_mpr121_counts_down_under_a_finger_once_it_runs() -> None:
    device = Mpr121(0x5A)
    assert ask(device, 1, 0x5D) == b"\x24"
    device.fingers = {0, 9}
    assert ask(device, 6, 0x00) == bytes(6)
    tell(device, 0x41, 12)
    tell(device, 0x41 + 18, 120)
    tell(device, 0x5E, 0x8C)
    # Its tenth pad is set to want more than a finger does.
    assert ask(device, 2, 0x00) == b"\x01\x00"
    assert words(ask(device, 4, 0x04)) == [150, 250] and ask(device, 1, 0x1E) == bytes([62])
    # Nothing else is written while it runs, and only as many pads as it is told are looked at.
    tell(device, 0x41 + 18, 12)
    assert ask(device, 1, 0x41 + 18) == bytes([120])
    tell(device, 0x5E, 0)
    tell(device, 0x41 + 18, 12)
    tell(device, 0x5E, 0x09)
    assert ask(device, 2, 0x00) == b"\x01\x00"
    tell(device, 0x5E, 0x0C)
    assert ask(device, 2, 0x00) == b"\x01\x02"
    tell(device, 0x80, 0x63)
    assert ask(device, 1, 0x5E) == b"\x00"


def test_an_mpr121_holds_its_irq_down_until_it_is_asked() -> None:
    p = pins_of("adafruit-mpr121")
    simulation = Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("U1", "adafruit-mpr121")],
        P5V=f"{on('+5V')} U1.{p['VIN']}", GND=f"{on('GND')} U1.{p['GND']}",
        SDA=f"{on('A4')} U1.{p['SDA']}", SCL=f"{on('A5')} U1.{p['SCL']}",
        IRQ=f"{on('D2')} U1.{p['IRQ']}",
    ), LOOKUP, programs={"A1": program("touch")})
    chip = simulation.chips["A1"]
    assert [c.which for c in simulation.controls] == [str(k) for k in range(12)]
    simulation.advance(0.02)
    # Its board pulls the pin up to 3.3 V, and the Nano's own pull-up a little further.
    assert volts(simulation, "IRQ") == pytest.approx(3.68, abs=0.1) and not chip.take_sent()
    for key, value in (("U1 0", 1.0), ("U1 11", 1.0), ("U1 0", 0.0), ("U1 11", 0.0)):
        simulation.set_control(key, value)
        simulation.advance(simulation.time + 0.01)
    assert chip.take_sent() == b"001\n801\n800\n000\n"
    assert volts(simulation, "IRQ") == pytest.approx(3.68, abs=0.1) and not codes(simulation)


@pytest.mark.parametrize(("id_", "tied", "address"), [
    ("adafruit-lsm6ds3", "", 0x6A), ("adafruit-lsm6ds3", "DO", 0x6B), ("adafruit-apds9960", "", 0x39),
    ("adafruit-mpr121", "", 0x5A), ("adafruit-mpr121", "ADDR", 0x5B),
])
def test_a_sensor_answers_at_the_address_its_pin_gives_it(id_: str, tied: str, address: int) -> None:
    p = pins_of(id_)
    up = f" U1.{p[tied]}" if tied else ""
    simulation = Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("U1", id_)],
        P5V=f"{on('+5V')} U1.{p['VIN']}{up}", GND=f"{on('GND')} U1.{p['GND']}",
        SDA=f"{on('A4')} U1.{p['SDA']}", SCL=f"{on('A5')} U1.{p['SCL']}",
    ), LOOKUP)
    bus = simulation.models["U1"].bus
    assert bus is not None and bus.device.address == address
    simulation.advance(0.1)
    assert not codes(simulation) and not [left for left in simulation.skipped if left.ref == "U1"]


@pytest.mark.parametrize("word", [0x80, 0xA0])
def test_a_tcs34725_counts_more_with_more_light_time_and_gain(word: int) -> None:
    around = _Felt(light=100.0, colour=(1.0, 0.5, 0.25))
    device = Tcs34725(0x29, around)

    def seen() -> list[int]:
        return [int.from_bytes(ask(device, 2, word | at), "little") for at in range(0x14, 0x1C, 2)]

    assert ask(device, 1, word | 0x12) == b"\x44"
    assert seen() == [0] * 4 and ask(device, 1, word | 0x13) == b"\x00"
    tell(device, word | 0x00, 0x03)
    tell(device, word | 0x01, 256 - 21)
    assert ask(device, 1, word | 0x13) == b"\x01"
    clear, red, green, blue = seen()
    assert (red, green, blue) == (23, 12, 6) and abs(clear - red - green - blue) <= 1
    # Its maker's own sum gives the lux back, for light with no colour.
    around.colour = (1.0, 1.0, 1.0)
    tell(device, word | 0x0F, 0x02)
    _, red, green, blue = seen()
    lux = (0.136 * red + green - 0.444 * blue) * 310 / (21 * 2.4 * 16)
    assert lux == pytest.approx(100, rel=0.01)
    # It counts no further than the time it has lets it.
    around.light = 1e5
    assert seen()[0] == 21 * 1024


def test_an_as5600_gives_the_turn_whole_and_between_two_ends() -> None:
    around = _Felt(angle=90.0)
    device = As5600(0x36, around)

    def angle(at: int) -> int:
        return int.from_bytes(ask(device, 2, at)) & 0xFFF

    assert ask(device, 1, 0x0B) == b"\x20"  # a magnet is there
    assert angle(0x0C) == angle(0x0E) == 1024
    # Asked on and on it gives the same two bytes again.
    assert ask(device, 6, 0x0C) == ask(device, 2, 0x0C) * 3
    tell(device, 0x01, 0x02, 0x00)  # from 45 degrees
    assert angle(0x0C) == 1024 and angle(0x0E) == 512
    tell(device, 0x03, 0x06, 0x00)  # to 135
    assert angle(0x0E) == 2048
    around.angle = 200.0
    assert angle(0x0E) == 4095
    around.angle = 40.0
    assert angle(0x0E) == 0


@pytest.mark.parametrize("angle", [0.0, 77.0, 180.0, 301.0])
def test_a_compass_points_where_it_is_turned(angle: float) -> None:
    around = _Felt(angle=angle)
    old, new = Hmc5883(0x1E, around), Qmc5883p(0x2C, around)
    assert ask(old, 3, 0x0A) == b"H43" and ask(new, 1, 0x00) == b"\x80"
    assert ask(old, 6, 0x03) == ask(new, 6, 0x01) == bytes(6)
    tell(old, 0x02, 0x00)
    tell(new, 0x0A, 0x03)
    tell(new, 0x0B, 0x08)
    x, z, y = (raw / 1090 for raw in words(ask(old, 6, 0x03), "big"))
    for east, north, up in ((y, x, z), (*(raw / 3750 for raw in reversed(
            words(ask(new, 6, 0x01))[:2])), words(ask(new, 6, 0x01))[2] / 3750)):
        way = math.degrees(math.atan2(east, north)) % 360
        assert min(abs(way - angle), 360 - abs(way - angle)) < 0.5
        assert up < 0 and math.hypot(north, east) == pytest.approx(0.25, abs=0.01)


def test_a_compass_told_to_measure_once_keeps_what_it_measured() -> None:
    around = _Felt(angle=0.0)
    device = Hmc5883(0x1E, around)
    tell(device, 0x02, 0x01)
    first = ask(device, 6, 0x03)
    around.angle = 90.0
    assert ask(device, 6, 0x03) == first
    tell(device, 0x02, 0x01)
    assert ask(device, 6, 0x03) != first


def test_a_vl53l0x_takes_its_time_and_says_what_is_too_far() -> None:
    around = _Felt(millimetres=432.0)
    device = Vl53l0x(around)
    assert ask(device, 1, 0xC0) == b"\xee"
    tell(device, 0x00, 0x01)
    device.at(0.030)
    assert ask(device, 1, 0x13) == b"\x00"
    device.at(0.034)
    assert ask(device, 1, 0x13)[0] & 7 and ask(device, 2, 0x1E) == (432).to_bytes(2)
    assert ask(device, 1, 0x14)[0] >> 3 == 11
    tell(device, 0x0B, 0x01)
    device.at(1.0)
    assert ask(device, 1, 0x13) == b"\x00"  # once is once
    around.millimetres = 1500.0
    tell(device, 0x00, 0x02)
    for at in (1.04, 1.08):
        device.at(at)
        assert ask(device, 1, 0x13)[0] & 7 and ask(device, 2, 0x1E) == (8190).to_bytes(2)
        tell(device, 0x0B, 0x01)
        assert ask(device, 1, 0x13) == b"\x00"


def test_a_vl53l0x_keeps_its_pages_apart_and_takes_another_address() -> None:
    device = Vl53l0x(_Felt())
    tell(device, 0xFF, 0x01)
    tell(device, 0x00, 0x01)  # no measuring: this is another page
    device.at(1.0)
    tell(device, 0xFF, 0x00)
    assert ask(device, 1, 0x13) == b"\x00"
    tell(device, 0x8A, 0x30)
    assert device.address == 0x30
    device.forget()
    assert device.address == 0x29


def test_what_the_sliders_stand_for() -> None:
    assert [seen_colour(k / (len(COLOURS) - 1)) for k in range(len(COLOURS))] == [
        name for name, _ in COLOURS]
    assert turned_degrees(0.5) == 180 and heat_degrees(0.25) == 250


# -- on a board ---------------------------------------------------------------


def bench(*sensors: str, **more: str) -> Simulation:
    nets = {"P5V": on("+5V"), "GND": on("GND"), "SDA": on("A4"), "SCL": on("A5"),
            "DO": on("D12"), "CLK": on("D13"), "CS": on("D10")}
    names = {"VIN": "P5V", "VCC": "P5V", "GND": "GND", "SDA": "SDA", "SCL": "SCL", "DO": "DO",
             "CLK": "CLK", "CS": "CS"}
    for k, id_ in enumerate(sensors, 1):
        for name, pin in pins_of(id_).items():
            if (net := names.get(name.upper())) and (net != "CS" or "31855" in id_):
                nets[net] += f" J{k}.{pin}"
    for net, pins in more.items():
        nets[net] = f"{nets.get(net, '')} {pins}".strip()
    nets = {net: pins for net, pins in nets.items() if " " in pins}
    return Simulation(
        circuit([stock("A1", "arduino-nano"),
                 *(stock(f"J{k}", id_) for k, id_ in enumerate(sensors, 1))], **nets),
        LOOKUP, window=0.2, programs={"A1": program("feel")})


def test_a_program_reads_the_heat_and_the_distance_that_are_set() -> None:
    simulation = bench("adafruit-max31855", "adafruit-vl53l0x")
    simulation.set_control("J1", 0.4215)
    simulation.set_control("J2", 0.26)
    assert simulation.advance(0.2)
    lines = simulation.chips["A1"].take_sent().decode().split()
    assert set(lines[2:-1]) == {f"H{round(421.5 * 4) << 18 | 400 << 4:08X}", "D0121"}
    simulation.set_control("J2", 1.0)
    assert simulation.advance(0.4)
    assert "D1FFE" in simulation.chips["A1"].take_sent().decode()
    assert not codes(simulation)
    assert {code for _, code in simulation.notes} >= {"thermocouple", "laser-distance"}


def heat_module() -> Simulation:
    """A MAX6675 module's five pins on a header, as it stands beside a board."""
    header = replace(part("J1", "MAX6675", "hdr-1x5"), pin_names=(
        ("1", "GND"), ("2", "VCC"), ("3", "SCK"), ("4", "CS"), ("5", "SO")))
    return Simulation(
        circuit([stock("A1", "arduino-nano"), header],
                GND=f"{on('GND')} J1.1", P5V=f"{on('+5V')} J1.2", SCK=f"{on('D13')} J1.3",
                CS=f"{on('D10')} J1.4", SO=f"{on('D12')} J1.5"),
        LOOKUP, window=0.5, programs={"A1": program("hot")})


def test_a_max6675_measures_between_two_questions_and_says_the_old_value_to_who_asks_too_soon() -> None:
    simulation = heat_module()
    assert {code for _, code in simulation.notes} >= {"thermocouple-slow"}
    heard = b""

    def lines(until: float) -> list[int]:
        nonlocal heard
        assert simulation.advance(until)
        heard += simulation.chips["A1"].take_sent()
        *whole, heard = heard.split(b"\n")
        return [int(line[1:], 16) for line in whole]

    simulation.set_control("J1", 0.4215)
    # The clock is low before the first look and high before the second: both read the same.
    assert lines(0.55) == [421 * 4 + 2 << 3] * 2
    simulation.set_control("J1 TC", 0.0)
    assert lines(0.8) == [0b100]
    simulation.set_control("J1 TC", 1.0)
    simulation.set_control("J1", 0.1)
    assert lines(1.05) == [400 << 3]
    # Every 50 ms from here on, which leaves it no time to measure.
    simulation.set_control("J1", 0.9)
    told = lines(1.5)
    assert len(told) >= 6 and set(told) == {400 << 3}
    assert not codes(simulation)


def test_a_max31855_says_when_its_thermocouple_is_off() -> None:
    simulation = bench("adafruit-max31855")
    simulation.set_control("J1 TC", 0.0)
    assert simulation.advance(0.1)
    assert f"H{400 << 4 | 0x10001:08X}" in simulation.chips["A1"].take_sent().decode()


def test_a_distance_sensor_held_down_by_its_shdn_pin_does_not_answer() -> None:
    shdn = pins_of("adafruit-vl53l0x")["SHDN"]
    simulation = bench("adafruit-vl53l0x", GND=f"J1.{shdn}")
    assert simulation.advance(0.1)
    assert "DFFFF" in simulation.chips["A1"].take_sent().decode()
    reading = simulation.reading("J1")
    assert reading is not None and reading.state == "off"


def test_two_of_one_address_are_told_unless_a_pin_can_keep_one_away() -> None:
    both = ("adafruit-vl53l0x", "adafruit-vl53l0x")
    assert "i2c-same-address" in codes(bench(*both))
    shdn = pins_of(both[0])["SHDN"]
    assert "i2c-same-address" not in codes(
        bench(*both, S1=f"J1.{shdn} {on('D2')}", S2=f"J2.{shdn} {on('D3')}"))


def test_an_as5600_gives_its_angle_as_a_voltage_too() -> None:
    out = pins_of("adafruit-as5600")["OUT"]
    simulation = bench("adafruit-as5600", OUT=f"J1.{out} {on('A0')}")
    simulation.set_control("J1", 0.25)
    assert simulation.advance(0.05)
    assert volts(simulation, "OUT") == pytest.approx(3.3 / 4, abs=0.02)


def test_an_adxl345_wired_for_spi_is_not_taken_for_one_on_i2c() -> None:
    cs = pins_of("adafruit-adxl345")["CS"]
    assert "J1" in bench("adafruit-adxl345").models
    [skipped] = bench("adafruit-adxl345", CS=f"J1.{cs}").skipped
    assert (skipped.ref, skipped.reason) == ("J1", "wired-for-spi")
