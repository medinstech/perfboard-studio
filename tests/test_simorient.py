"""The BNO055 of src/perfboard_studio/simorient.py by itself and read by a program."""

from __future__ import annotations

import math
import os
from collections import Counter

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from perfboard_studio.simi2c import Around
from perfboard_studio.simorient import Bno055
from perfboard_studio.simulation import Simulation

from .test_simchip import on, program
from .test_simi2c import ask, tell
from .test_simulation import BY_ID, LOOKUP, circuit, codes, pins_of, stock


def turned(heading: float, across: float, along: float, mode: int = 12) -> Bno055:
    device = Bno055(0x28, Around(across=across, along=along))
    device.heading = heading
    tell(device, 0x3D, mode)
    return device


def words(device: Bno055, at: int, count: int = 3) -> list[int]:
    data = ask(device, 2 * count, at)
    return [int.from_bytes(data[k:k + 2], "little", signed=True) for k in range(0, len(data), 2)]


def test_it_says_who_it_is_and_nothing_of_how_it_is_turned_until_it_is_set_to() -> None:
    device = Bno055(0x28, Around(across=30.0))
    assert ask(device, 4, 0x00) == b"\xA0\xFB\x32\x0F"
    assert words(device, 0x1A) == words(device, 0x2E) == words(device, 0x08) == [0, 0, 0]
    assert ask(device, 1, 0x35) == b"\x00" and ask(device, 1, 0x39) == b"\x00"
    tell(device, 0x3D, 1)  # only what it feels
    assert words(device, 0x08)[0] == round(980.665 / 2) and words(device, 0x2E) == [0, 0, 0]
    tell(device, 0x3D, 12)
    assert ask(device, 1, 0x35) == b"\xFF" and ask(device, 1, 0x39) == b"\x05"


def test_its_angles_go_as_android_or_windows_has_them() -> None:
    device = turned(90.0, 20.0, -35.0)
    assert words(device, 0x1A) == [90 * 16, 20 * 16, 35 * 16]
    tell(device, 0x3B, 0x04)
    assert words(device, 0x1A)[2] == 35 * 16, "its units are set only while it is being set up"
    tell(device, 0x3D, 0)
    tell(device, 0x3B, 0x04)
    tell(device, 0x3D, 12)
    assert words(device, 0x1A) == [round(math.radians(a) * 900) for a in (90, 20, -35)]


@pytest.mark.parametrize("way", [(0, 0, 0), (90, 0, 0), (200, 40, 0), (30, 0, -70), (310, -50, 65)])
def test_the_quaternion_says_the_same_as_gravity_and_the_compass(way: tuple[float, float, float]) -> None:
    device = turned(*way)
    w, x, y, z = (word / (1 << 14) for word in words(device, 0x20, 4))
    assert w * w + x * x + y * y + z * z == pytest.approx(1.0, abs=1e-3)

    def in_the_world(felt: list[int]) -> tuple[float, ...]:
        a, b, c = felt
        return (
            (1 - 2 * (y * y + z * z)) * a + 2 * (x * y - w * z) * b + 2 * (x * z + w * y) * c,
            2 * (x * y + w * z) * a + (1 - 2 * (x * x + z * z)) * b + 2 * (y * z - w * x) * c,
            2 * (x * z - w * y) * a + 2 * (y * z + w * x) * b + (1 - 2 * (x * x + y * y)) * c)

    # East, north and up.
    assert in_the_world(words(device, 0x2E)) == pytest.approx((0, 0, 980.7), abs=1.5)
    assert in_the_world(words(device, 0x0E)) == pytest.approx((0, 25 * 16, -40 * 16), abs=1.5)
    assert words(device, 0x28) == [0, 0, 0] == words(device, 0x14)


def test_a_program_starts_it_over_and_reads_where_it_points() -> None:
    legs = pins_of("adafruit-bno055")
    simulation = Simulation(
        circuit([stock("A1", "arduino-nano"), stock("J1", "adafruit-bno055")],
                GND=f"{on('GND')} J1.{legs['GND']}", P5V=f"{on('+5V')} J1.{legs['Vin']}",
                SDA=f"{on('A4')} J1.{legs['SDA']}", SCL=f"{on('A5')} J1.{legs['SCL']}"),
        LOOKUP, window=0.5, programs={"A1": program("north")})
    assert [control.key for control in simulation.controls] == ["J1 N", "J1 X", "J1 Y", "J1"]
    simulation.set_control("J1 N", 0.75)
    simulation.set_control("J1 X", 0.75)
    assert simulation.advance(1.0)
    said = simulation.chips["A1"].take_sent().decode().split()
    assert said[0] in ("R028A", "R0294"), "gone for 650 ms, asked every ten"
    assert set(said[1:-1]) == {f"E{270 * 16:04X}{45 * 16:04X}0000"}
    assert not codes(simulation)


def test_no_two_controls_of_a_part_in_the_library_are_turned_by_one_name() -> None:
    twice = {}
    for id_ in BY_ID:
        keys = Counter(c.key for c in Simulation(circuit([stock("U1", id_)]), LOOKUP).controls)
        if found := [key for key, count in keys.items() if count > 1]:
            twice[id_] = found
    assert not twice
