"""The sensors, the clock and the memory on I2C (src/perfboard_studio/simi2c.py), each read as
its maker's datasheet says to, and who is found on a board's wires."""

from __future__ import annotations

import math

import pytest

from perfboard_studio.simbus import TwoWire
from perfboard_studio.simi2c import (
    Aht20,
    Around,
    Bh1750,
    Bosch,
    Ds1307,
    Eeprom,
    Mpu6050,
    Sht31,
    hectopascals,
    sensirion_crc,
    tilt_degrees,
)
from perfboard_studio.simparts import light_lux
from perfboard_studio.simulation import Simulation

from .test_simchip import on, program
from .test_simulation import LOOKUP, circuit, codes, pins_of, stock


def tell(device: TwoWire, *data: int) -> None:
    device.begin()
    for byte in data:
        device.write(byte)


def ask(device: TwoWire, count: int, *data: int) -> bytes:
    """``count`` bytes, from where ``data`` says if it says anything."""
    if data:
        tell(device, *data)
    device.begin()
    return bytes(device.read() for _ in range(count))


def signed(data: bytes, order: str = "little") -> int:
    return int.from_bytes(data, order, signed=True)  # type: ignore[arg-type]


def bosch_says(device: Bosch) -> tuple[float, float]:
    """Degrees and hectopascals, by the whole-number sums of Bosch's datasheet, 8.2."""
    trim = ask(device, 24, 0x88)
    t1 = int.from_bytes(trim[:2], "little")
    t2, t3 = signed(trim[2:4]), signed(trim[4:6])
    p1 = int.from_bytes(trim[6:8], "little")
    p2, p3, p4, p5, p6, p7, p8, p9 = (signed(trim[k:k + 2]) for k in range(8, 24, 2))
    data = ask(device, 6, 0xF7)
    raw_p, raw_t = (int.from_bytes(data[k:k + 3]) >> 4 for k in (0, 3))
    a = (((raw_t >> 3) - (t1 << 1)) * t2) >> 11
    b = (((((raw_t >> 4) - t1) * ((raw_t >> 4) - t1)) >> 12) * t3) >> 14
    fine = a + b
    v1 = fine - 128000
    v2 = v1 * v1 * p6 + ((v1 * p5) << 17) + (p4 << 35)
    v1 = ((v1 * v1 * p3) >> 8) + ((v1 * p2) << 12)
    v1 = (((1 << 47) + v1) * p1) >> 33
    p = (((1048576 - raw_p) << 31) - v2) * 3125 // v1
    v1 = (p9 * (p >> 13) * (p >> 13)) >> 25
    v2 = (p8 * p) >> 19
    p = ((p + v1 + v2) >> 8) + (p7 << 4)
    return ((fine * 5 + 128) >> 8) / 100, p / 25600


@pytest.mark.parametrize(("warm", "press"), [(22.0, 1013.0), (-19.5, 900.0), (84.0, 1100.0)])
def test_a_bmp280_is_read_by_its_datasheets_sums(warm: float, press: float) -> None:
    device = Bosch(0x76, Around(warm=warm, press=press), damp=False)
    assert ask(device, 1, 0xD0) == b"\x58"
    # Before it is told to measure there is nothing to read.
    assert ask(device, 6, 0xF7) == bytes([0x80, 0, 0]) * 2
    tell(device, 0xF4, 0x57)
    degrees, hpa = bosch_says(device)
    assert degrees == pytest.approx(warm, abs=0.02)
    assert hpa == pytest.approx(press, abs=0.1)


def test_a_bosch_sensor_measures_afresh_wherever_the_reading_begins() -> None:
    around = Around(warm=20.0)
    device = Bosch(0x76, around, damp=True)
    assert ask(device, 1, 0xD0) == b"\x60"
    tell(device, 0xF4, 0x57)
    before = ask(device, 3, 0xFA)
    around.warm = 30.0
    assert ask(device, 3, 0xFA) > before
    # Told to measure once, it keeps what it had then and goes back to sleep.
    tell(device, 0xF4, 0x55)
    assert ask(device, 1, 0xF4) == b"\x54"
    once = ask(device, 3, 0xFA)
    around.warm = 40.0
    assert ask(device, 3, 0xFA) == once


def test_an_mpu6050_feels_which_way_is_down() -> None:
    around = Around(across=30.0, warm=25.0)
    device = Mpu6050(0x68, around)
    assert ask(device, 1, 0x75) == b"\x68"
    assert ask(device, 14, 0x3B) == bytes(14)
    tell(device, 0x6B, 0)

    def felt() -> list[int]:
        data = ask(device, 14, 0x3B)
        return [signed(data[k:k + 2], "big") for k in range(0, 14, 2)]

    x, y, z, warm, *turning = felt()
    assert (x, y) == (8192, 0) and z == round(16384 * math.cos(math.radians(30)))
    assert warm / 340 + 36.53 == pytest.approx(25.0, abs=0.01)
    assert turning == [0, 0, 0]
    tell(device, 0x1C, 0x10)
    assert felt()[0] == 2048
    around.across, around.along = 0.0, -90.0
    assert felt()[:3] == [0, -4096, 0]


def test_an_sht31_checks_every_two_bytes() -> None:
    # The example of Sensirion's datasheet.
    assert sensirion_crc(b"\xbe\xef") == 0x92
    device = Sht31(0x44, Around(warm=-8.0, damp=45.0))
    data = ask(device, 6, 0x24, 0x00)
    assert sensirion_crc(data[:2]) == data[2] and sensirion_crc(data[3:5]) == data[5]
    assert -45 + 175 * int.from_bytes(data[:2]) / 65535 == pytest.approx(-8.0, abs=0.01)
    assert 100 * int.from_bytes(data[3:5]) / 65535 == pytest.approx(45.0, abs=0.01)


def test_an_aht20_packs_twenty_bits_of_each() -> None:
    device = Aht20(0x38, Around(warm=31.0, damp=63.0))
    assert ask(device, 1) == b"\x18"
    data = ask(device, 7, 0xAC, 0x33, 0x00)
    whole = int.from_bytes(data[1:6])
    assert (whole >> 20) / 2**20 * 100 == pytest.approx(63.0, abs=0.01)
    assert (whole & 0xFFFFF) / 2**20 * 200 - 50 == pytest.approx(31.0, abs=0.01)
    assert sensirion_crc(data[:6]) == data[6] and not data[0] & 0x80


def test_a_bh1750_gives_nothing_until_it_is_told_how() -> None:
    device = Bh1750(0x23, Around(light=250.0))
    assert ask(device, 2) == b"\0\0"
    assert int.from_bytes(ask(device, 2, 0x10)) == 300
    assert int.from_bytes(ask(device, 2, 0x11)) == 600
    device.around.light = 1e6
    assert ask(device, 2) == b"\xff\xff"


def test_a_ds1307_stands_still_until_it_is_set_and_then_goes() -> None:
    clock = Ds1307(Around(), goes=True)
    clock.at(5.0)
    assert ask(clock, 7, 0) == bytes([0x80, 0, 0, 1, 1, 1, 0])
    tell(clock, 0, 0x58, 0x59, 0x23, 4, 0x31, 0x12, 0x26)
    clock.at(8.2)
    assert ask(clock, 7, 0) == bytes([0x01, 0x00, 0x00, 5, 0x01, 0x01, 0x27])
    # Its own memory is behind the clock, and comes round to it again.
    tell(clock, 0x3F, 0xAB)
    assert ask(clock, 2, 0x3F) == b"\xab\x01"


def test_a_ds1307_tells_twelve_hours_and_needs_its_crystal() -> None:
    clock = Ds1307(Around(), goes=True)
    tell(clock, 0, 0x59, 0x59, 0x40 | 0x20 | 0x11, 1, 0x28, 0x02, 0x28)
    clock.at(1.0)
    # 11:59:59 at night on the 28th of February in a leap year.
    assert ask(clock, 7, 0) == bytes([0, 0, 0x40 | 0x12, 2, 0x29, 0x02, 0x28])
    still = Ds1307(Around(), goes=False)
    tell(still, 0, 0, 0, 0, 1, 1, 1, 0x26)
    still.at(100.0)
    assert ask(still, 1, 0) == b"\0"


def test_a_24lc256_writes_round_its_page_and_reads_on_past_it() -> None:
    memory = Eeprom(0x50, locked=False)
    assert ask(memory, 2, 0x12, 0x34) == b"\xff\xff"
    tell(memory, 0x00, 0x3E, 1, 2, 3)
    assert ask(memory, 3, 0x00, 0x3E) == b"\x01\x02\xff"
    assert ask(memory, 1, 0x00, 0x00) == b"\x03"
    memory.forget()
    assert ask(memory, 1, 0x00, 0x3E) == b"\x01"
    locked = Eeprom(0x50, locked=True)
    tell(locked, 0, 0, 1)
    assert ask(locked, 1, 0, 0) == b"\xff"


def test_what_the_sliders_stand_for() -> None:
    assert [hectopascals(x) for x in (0, 0.5, 1)] == [900, 1000, 1100]
    assert [tilt_degrees(x) for x in (0, 0.5, 1)] == [-90, 0, 90]
    assert light_lux(0) == 0 and light_lux(0.5) == pytest.approx(100)


# ---------------------------------------------------------------------------
# On a board
# ---------------------------------------------------------------------------


def on_the_wires(more: str = "", **wanted: str) -> Simulation:
    """A Nano that looks who is there. ``wanted`` is the parts, and ``more`` what else is on
    their supply. The bare BMP280 is fed 3.3 V."""
    nets = {"P5V": on("+5V"), "P3V3": on("3V3"), "GND": on("GND"), "SDA": on("A4"),
            "SCL": on("A5")}
    for ref, kind in wanted.items():
        p = pins_of(kind)
        plus = "P3V3" if kind.startswith("gy-bm") else "P5V"
        nets[plus] += f" {ref}.{p.get('VCC') or p['VIN']}"
        nets["GND"] += f" {ref}.{p.get('GND') or p['VSS']}"
        nets["SDA"] += f" {ref}.{p.get('SDA') or p['SDI']}"
        nets["SCL"] += f" {ref}.{p.get('SCL') or p['SCK']}"
    nets["P5V"] += more
    parts = [stock("A1", "arduino-nano"), *(stock(ref, kind) for ref, kind in wanted.items())]
    simulation = Simulation(circuit(parts, **nets), LOOKUP, programs={"A1": program("scan")})
    simulation.advance(0.1)
    return simulation


def found(simulation: Simulation) -> list[str]:
    return simulation.chips["A1"].take_sent().decode("ascii").split("\n")[:-1]


def test_a_program_finds_each_at_its_address() -> None:
    simulation = on_the_wires(
        U1="gy-bmp280", U2="adafruit-bme280", U3="gy-521", U4="24lc256", J5="adafruit-bh1750",
        J6="adafruit-sht31", J7="adafruit-aht20",
    )
    assert [line.split()[0] for line in found(simulation)] == [
        "23", "38", "44", "50", "68", "76", "77",
    ]
    assert not simulation.findings


def test_an_address_is_chosen_by_a_pin() -> None:
    p, m = pins_of("gy-521"), pins_of("24lc256")
    simulation = on_the_wires(
        f" U1.{p['AD0']} U2.{m['A0']} U2.{m['A2']}", U1="gy-521", U2="24lc256"
    )
    assert [line.split()[0] for line in found(simulation)] == ["55", "69"]


def test_two_at_one_address_are_told() -> None:
    simulation = on_the_wires(U1="gy-521", U2="ds1307")
    [finding] = [f for f in simulation.findings if f.code == "i2c-same-address"]
    assert {finding.ref, finding.pin} == {"U1", "U2"} and finding.numbers == {"address": 0x68}


def test_what_can_be_set_on_each() -> None:
    simulation = on_the_wires(U1="adafruit-bme280", U2="gy-521")
    assert [(c.key, c.kind) for c in simulation.controls] == [
        ("U1", "temperature"), ("U1 P", "pressure"), ("U1 RH", "humidity"),
        ("U2 X", "tilt"), ("U2 Y", "tilt"), ("U2", "temperature"),
    ]


def test_a_sensor_wired_for_spi_is_left_out_with_the_reason() -> None:
    p = pins_of("adafruit-bme280")
    simulation = Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("U1", "adafruit-bme280")],
        P5V=f"{on('+5V')} U1.{p['VIN']}", GND=f"{on('GND')} U1.{p['GND']}",
        CS=f"{on('D10')} U1.{p['CS']}", SCK=f"{on('D13')} U1.{p['SCK']}",
        MISO=f"{on('D12')} U1.{p['SDO']}", MOSI=f"{on('D11')} U1.{p['SDI']}",
    ), LOOKUP)
    assert [(left.ref, left.reason) for left in simulation.skipped if left.ref == "U1"] == [
        ("U1", "wired-for-spi")
    ]


@pytest.mark.parametrize(("part", "feeds", "told"), [
    ("gy-bmp280", "VCC", True), ("gy-bme280-3v3", "VCC", True), ("gy-bme280", "VIN", False),
])
def test_five_volts_is_too_much_for_a_bare_module_and_not_for_one_with_a_regulator(
    part: str, feeds: str, told: bool,
) -> None:
    p = pins_of(part)
    simulation = Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("U1", part)],
        P5V=f"{on('+5V')} U1.{p[feeds]}", GND=f"{on('GND')} U1.{p['GND']}",
    ), LOOKUP)
    simulation.advance(0.5)
    assert ("over-voltage" in codes(simulation)) is told


def over_a_converter(*, low: str = "V", swap: bool = False) -> Simulation:
    """A GY-521 whose two wires come to a Nano's through a level converter."""
    p, c = pins_of("gy-521"), pins_of("sparkfun-logic-level-converter")
    one, two = ("2", "1") if swap else ("1", "2")
    nets = {
        "V": f"{on('+5V')} U1.{p['VCC']} U2.{c['HV']}", "GND": f"{on('GND')} U1.{p['GND']} U2.{c['GND']}",
        "DATA": f"{on('A4')} U2.{c['LV1']}", "CLK": f"{on('A5')} U2.{c['LV2']}",
        "FAR_DATA": f"U1.{p['SDA']} U2.{c['HV' + one]}", "FAR_CLK": f"U1.{p['SCL']} U2.{c['HV' + two]}",
    }
    nets[low] += f" U2.{c['LV']}"
    simulation = Simulation(
        circuit([stock("A1", "arduino-nano"), stock("U1", "gy-521"), stock("U2", "sparkfun-logic-level-converter")],
                **nets), LOOKUP, window=0.1, programs={"A1": program("scan")})
    assert simulation.advance(0.1)
    return simulation


def test_a_part_behind_a_level_converter_answers_while_that_has_power() -> None:
    through = over_a_converter()
    assert [line.split()[0] for line in found(through)] == ["68"] and not codes(through) & {"chip-i2c", "i2c-crossed"}
    dark = over_a_converter(low="GND")
    assert found(dark) == []


def test_two_wires_crossed_behind_a_converter_are_told() -> None:
    assert "i2c-crossed" in codes(over_a_converter(swap=True))


def test_a_gy_521_holds_its_wires_at_the_voltage_its_own_regulator_makes() -> None:
    p = pins_of("gy-521")
    for fed, held in ((5.0, 3.3), (3.3, 3.1)):
        simulation = Simulation(
            circuit([stock("J1", "power-header-2", f"{fed}V"), stock("U1", "gy-521")],
                    V=f"J1.1 U1.{p['VCC']}", GND=f"J1.2 U1.{p['GND']}"),
            LOOKUP, window=0.1)
        assert simulation.advance(0.05)
        assert simulation.volts[simulation.node_of("U1", p["SDA"])] == pytest.approx(held, abs=0.03)
