"""The SCD4x and the CCS811 (``simair.py``)."""

from __future__ import annotations

import pytest

from perfboard_studio.simair import Ccs811, Scd4x, _Air
from perfboard_studio.simi2c import sensirion_crc
from perfboard_studio.simulation import Simulation
from tests.test_simchip import on, program
from tests.test_simi2c import ask, tell
from tests.test_simulation import LOOKUP, circuit, pins_of, stock


def words(data: bytes) -> list[int]:
    assert len(data) % 3 == 0
    for at in range(0, len(data), 3):
        assert data[at + 2] == sensirion_crc(data[at:at + 2])
    return [int.from_bytes(data[at:at + 2]) for at in range(0, len(data), 3)]


def test_the_datasheets_own_reading_comes_out_of_an_scd4x() -> None:
    """500 ppm at 25 degrees and 37 %. It prints 6667 for the 25 degrees, a rounding away, and 7b
    after 01f4, which is the check of another example's 7fce."""
    device = Scd4x(0x62, _Air(warm=25.0, damp=37.0, co2=500.0))
    tell(device, 0x21, 0xB1)
    device.at(4.9)
    assert words(ask(device, 3, 0xE4, 0xB8)) == [0x8000]
    assert ask(device, 3, 0xEC, 0x05) == b"\xff\xff\xff", "nothing yet"
    device.at(5.1)
    assert words(ask(device, 3, 0xE4, 0xB8))[0] & 0x7FF
    assert ask(device, 9, 0xEC, 0x05).hex() == "01f4336666935eb80d"
    assert words(ask(device, 3, 0xE4, 0xB8)) == [0x8000], "read once"
    device.at(10.1)
    assert words(ask(device, 3, 0xE4, 0xB8))[0] & 0x7FF


def test_an_scd4x_takes_no_other_command_while_it_measures_nor_just_after() -> None:
    device = Scd4x(0x62, _Air())
    assert len(set(words(ask(device, 9, 0x36, 0x82)))) == 3
    tell(device, 0x24, 0x27, 0x07, 0x9E, 0x09)
    assert words(ask(device, 3, 0x23, 0x22)) == [1950]
    tell(device, 0x21, 0xB1)
    assert ask(device, 3, 0x36, 0x82) == b"\xff\xff\xff"
    tell(device, 0x3F, 0x86)
    device.at(0.4)
    assert ask(device, 3, 0x36, 0x82) == b"\xff\xff\xff"
    device.at(0.6)
    assert words(ask(device, 3, 0x36, 0x82))
    tell(device, 0x21, 0x9D)
    device.at(5.7)
    assert words(ask(device, 3, 0xEC, 0x05)) == [800]
    device.at(20.0)
    assert words(ask(device, 3, 0xE4, 0xB8)) == [0x8000], "one shot is one"


def test_a_ccs811_measures_once_its_program_is_started() -> None:
    device = Ccs811(0x5A, _Air(co2=8192.0))
    assert ask(device, 1, 0x20) == b"\x81" and ask(device, 1, 0x00) == b"\x10"
    tell(device, 0x01, 0x10)
    device.at(2.0)
    assert ask(device, 1, 0x00) == b"\x10", "it is in its boot loader still"
    tell(device, 0xF4)
    tell(device, 0x01, 0x10)
    assert ask(device, 1, 0x00) == b"\x90"
    device.at(3.1)
    assert ask(device, 1, 0x00) == b"\x98"
    assert ask(device, 5, 0x02) == (8192).to_bytes(2) + (1187).to_bytes(2) + b"\x98"
    assert ask(device, 1, 0x00) == b"\x90"
    tell(device, 0xFF, 0x11, 0xE5, 0x72, 0x8A)
    assert ask(device, 1, 0x00) == b"\x10"


def smelling(wake: str = "GND") -> Simulation:
    scd, ccs = pins_of("adafruit-scd4x"), pins_of("adafruit-ccs811")
    nets = {"P5V": f"{on('+5V')} U1.{scd['VIN']} J1.{ccs['VIN']}",
            "GND": f"{on('GND')} U1.{scd['GND']} J1.{ccs['GND']}",
            "SDA": f"{on('A4')} U1.{scd['SDA']} J1.{ccs['SDA']}",
            "SCL": f"{on('A5')} U1.{scd['SCL']} J1.{ccs['SCL']}"}
    if wake:
        nets[wake] = f"{nets.get(wake, on(wake) if wake not in nets else '')} J1.{ccs['!WAKE']}"
    doc = circuit([stock("A1", "arduino-nano"), stock("U1", "adafruit-scd4x"),
                   stock("J1", "adafruit-ccs811")], **nets)
    return Simulation(doc, LOOKUP, window=1.0, programs={"A1": program("air")})


def said(run: Simulation) -> list[str]:
    return bytes(run.chips["A1"].chip.sent).decode("latin-1").splitlines()


def test_a_program_reads_both_and_what_is_set_on_them() -> None:
    run = smelling()
    run.advance(1.8)
    assert said(run) == ["e800 v61"] and not run.findings
    keys = {c.key: c for c in run.controls}
    assert [c.kind for c in run.controls if c.ref == "U1"] == ["co2", "temperature", "humidity"]
    run.set_control(next(k for k, c in keys.items() if c.ref == "J1"), 1.0)
    run.advance(5.9)
    assert said(run)[1] == "e5000 v701"
    assert [line for line in said(run) if line[0] == "c"] == ["c800 t2200 h4500"]


@pytest.mark.parametrize("wake", ["", "P5V"])
def test_a_ccs811_nobody_wakes_says_which_pin(wake: str) -> None:
    run = smelling(wake)
    run.advance(1.0)
    assert ("wake-not-low", "J1") in {(f.code, f.ref) for f in run.findings}
    assert said(run)[0] == "e?0"
    assert run.reading("J1").state == "off"
