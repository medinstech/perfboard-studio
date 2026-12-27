"""The pulse sensor of src/perfboard_studio/simpulse.py by itself and read by a program, and the
VL53L1X of simfeel.py, whose registers go by two bytes, beside it."""

from __future__ import annotations

import os
from itertools import pairwise

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from perfboard_studio.simfeel import Vl53l1x, _Felt
from perfboard_studio.simi2c import Around
from perfboard_studio.simpulse import Max3010x, beats_a_minute
from perfboard_studio.simulation import Simulation

from .test_simchip import on, program
from .test_simi2c import ask, tell
from .test_simulation import LOOKUP, circuit, codes, pins_of, stock, volts


def set_up(device: Max3010x, mode: int = 3, gathers: int = 2, rolls: bool = True) -> None:
    """As SparkFun's library does by itself: 400 looks a second, four to a sample, 6.2 mA."""
    tell(device, 0x09, 0x40)
    for at, value in ((0x08, gathers << 5 | rolls << 4), (0x09, mode), (0x0A, 0x2F), (0x0C, 0x1F),
                      (0x0D, 0x1F), (0x0E, 0x1F), (0x11, 0x21), (0x12, 0x03),
                      (0x04, 0), (0x05, 0), (0x06, 0)):
        tell(device, at, value)


def samples(device: Max3010x, count: int, lights: int = 2) -> list[list[int]]:
    data = ask(device, 3 * lights * count, 0x07)
    words = [int.from_bytes(data[k:k + 3]) for k in range(0, len(data), 3)]
    return [words[k:k + lights] for k in range(0, len(words), lights)]


def waiting(device: Max3010x) -> int:
    return ask(device, 1, 0x04)[0] - ask(device, 1, 0x06)[0] & 31


# -- the MAX30105 by itself ---------------------------------------------------


def test_it_says_which_chip_it_is_and_starts_over_when_told() -> None:
    device = Max3010x(Around())
    assert ask(device, 1, 0xFF) == b"\x15"
    assert ask(device, 1, 0x00) == b"\x01"  # its power came
    assert ask(device, 1, 0x00) == b"\x00"
    tell(device, 0x0C, 0x40)
    tell(device, 0x09, 0x40)
    assert ask(device, 1, 0x09) == b"\x00" and ask(device, 1, 0x0C) == b"\x00"


def test_a_sample_comes_as_often_as_it_is_set_to() -> None:
    device = Max3010x(Around())
    set_up(device)
    device.at(0.095)
    assert waiting(device) == 9  # four of 400 a second to each
    device.at(0.101)
    assert waiting(device) == 10
    assert ask(device, 1, 0x00) == b"\x40"
    samples(device, 10)
    assert waiting(device) == 0
    tell(device, 0x09, 0x83)  # shut down
    device.at(1.0)
    assert waiting(device) == 0
    tell(device, 0x09, 0x03)
    device.at(1.021)
    assert waiting(device) == 2


def test_a_finger_and_the_air_are_told_apart() -> None:
    device = Max3010x(Around())
    set_up(device)
    device.at(0.2)
    assert all(red < 2000 and infrared < 2000 for red, infrared in samples(device, 20))
    device.finger = True
    device.at(0.4)
    assert all(red > 50000 and infrared > 90000 for red, infrared in samples(device, 20))


@pytest.mark.parametrize("beats", [48, 72, 150])
def test_the_light_goes_down_and_up_once_a_beat(beats: int) -> None:
    device = Max3010x(Around())
    set_up(device)
    device.finger, device.beats = True, float(beats)
    seen: list[int] = []
    for k in range(1, 101):
        device.at(k / 10 + 1e-4)
        seen += [infrared for _, infrared in samples(device, 10)]
    middle = (min(seen) + max(seen)) / 2
    falls = [k for k in range(1, len(seen)) if seen[k] < middle <= seen[k - 1]]
    apart = [b - a for a, b in pairwise(falls)]
    assert all(one == pytest.approx(6000 / beats, abs=1.01) for one in apart)
    # As much as in a finger: about half a percent.
    assert (max(seen) - min(seen)) / max(seen) == pytest.approx(0.005, rel=0.1)


def test_red_against_infrared_is_blood_full_of_oxygen() -> None:
    device = Max3010x(Around())
    set_up(device)
    device.finger = True
    seen = []
    for k in range(1, 31):
        device.at(k / 10 + 1e-4)
        seen += samples(device, 10)
    red, infrared = ([one[k] for one in seen] for k in (0, 1))
    ratio = ((max(red) - min(red)) / max(red)) / ((max(infrared) - min(infrared)) / max(infrared))
    # The curve of Maxim's reference design for it, RD117.
    assert -45.060 * ratio**2 + 30.354 * ratio + 94.845 == pytest.approx(98, abs=0.5)


def test_three_lights_and_a_max30102_without_a_green_one() -> None:
    for green in (True, False):
        device = Max3010x(Around(), green)
        set_up(device, mode=7)
        device.finger = True
        device.at(0.0101)
        [[red, infrared, last]] = samples(device, 1, 3)
        assert red > 50000 and infrared > 90000 and (last > 5000 if green else last == 0)


def test_what_nobody_reads_is_written_over_or_lost() -> None:
    device = Max3010x(Around())
    set_up(device, rolls=False)
    device.at(0.5001)
    assert waiting(device) == 0 and ask(device, 1, 0x05)[0] == 18  # full, which looks like empty
    assert ask(device, 1, 0x00) == b"\xc0"
    assert len(samples(device, 1)) == 1 and ask(device, 1, 0x05) == b"\x00"
    set_up(device)
    device.at(1.0002)
    assert ask(device, 1, 0x04)[0] == 50 % 32


def test_it_measures_its_own_temperature_once_it_is_asked() -> None:
    device = Max3010x(Around(warm=23.5))
    tell(device, 0x21, 0x01)
    device.at(0.02)
    assert ask(device, 1, 0x01) == b"\x00"
    device.at(0.03)
    assert ask(device, 1, 0x01) == b"\x02" and ask(device, 2, 0x1F) == b"\x17\x08"
    device.around.warm = -1.25
    tell(device, 0x21, 0x01)
    device.at(0.07)
    assert ask(device, 2, 0x1F) == b"\xfe\x0c"


# -- the VL53L1X by itself ----------------------------------------------------


def words(device: Vl53l1x, at: int, count: int = 1) -> int:
    return int.from_bytes(ask(device, count, at >> 8, at & 255))


def put(device: Vl53l1x, at: int, *data: int) -> None:
    tell(device, at >> 8, at & 255, *data)


def test_a_vl53l1x_looks_time_after_time_until_it_is_stopped() -> None:
    device = Vl53l1x(_Felt(millimetres=1234.0))
    assert words(device, 0x10F, 2) == 0xEACC and words(device, 0xE5) & 1
    assert words(device, 0x31) & 1 == 1  # low is that it has looked
    put(device, 0x87, 0x40)
    device.at(0.05)
    assert words(device, 0x31) & 1
    device.at(0.1)
    assert not words(device, 0x31) & 1
    assert words(device, 0x89) == 9 and words(device, 0x96, 2) == 1234
    device.around.millimetres = 5000.0
    device.at(0.3)
    assert words(device, 0x96, 2) == 1234  # what it saw stays until it is told to go on
    put(device, 0x86, 0x01)
    assert words(device, 0x31) & 1
    device.at(0.4)
    assert not words(device, 0x31) & 1 and words(device, 0x89) == 4
    put(device, 0x86, 0x01)
    put(device, 0x87, 0x00)
    device.at(2.0)
    assert words(device, 0x31) & 1


def test_how_long_a_vl53l1x_looks_is_what_pololu_works_out() -> None:
    """Its getMeasurementTimingBudget, on what its setMeasurementTimingBudget(50000) writes."""
    device = Vl53l1x(_Felt())
    guard, turns = 4528, []
    for period in (0x0F, 0x0D):
        clock = (1 << 30) // words(device, 0x06, 2)
        turn = ((2304 * clock >> 6) * (2 * (period + 1))) >> 6
        left = (((50000 - guard) // 2 << 12) + (turn >> 1)) // turn - 1
        high = 0
        while left > 255:
            left, high = left >> 1, high + 1
        turns.append((high, left))
    put(device, 0x5E, *turns[0])
    put(device, 0x61, *turns[1])
    assert device._look() == pytest.approx(0.05, abs=0.0005)


def test_a_vl53l1x_sees_less_far_when_it_is_set_to_short() -> None:
    device = Vl53l1x(_Felt(millimetres=2000.0))
    for period, sees in ((0x0F, 9), (0x0B, 9), (0x07, 4)):
        put(device, 0x60, period)
        put(device, 0x86, 0x01)
        put(device, 0x87, 0x10)
        device.at(device._now + 0.2)
        assert words(device, 0x89) == sees
        put(device, 0x86, 0x01)
        device.at(device._now + 1.0)
        assert words(device, 0x31) & 1  # once is once


def test_a_vl53l1x_takes_another_address_until_it_is_started_over() -> None:
    device = Vl53l1x(_Felt())
    put(device, 0x01, 0x30)
    assert device.address == 0x30
    put(device, 0x00, 0x00)
    assert device.address == 0x29


# -- on a board ---------------------------------------------------------------


def bench(*without: str) -> Simulation:
    nets = {"+5V": on("+5V"), "GND": on("GND"), "SDA": on("A4"), "SCL": on("A5")}
    for ref, id_ in (("J1", "sparkfun-max30105"), ("J2", "adafruit-vl53l1x")):
        for name, pin in pins_of(id_).items():
            net = "+5V" if name in ("5V", "VIN") else name
            if net in nets and ref not in without:
                nets[net] += f" {ref}.{pin}"
    return Simulation(
        circuit([stock("A1", "arduino-nano"), stock("J1", "sparkfun-max30105"),
                 stock("J2", "adafruit-vl53l1x")], **nets),
        LOOKUP, window=0.2, programs={"A1": program("beat")})


def said(simulation: Simulation) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {"I": [], "B": [], "L": []}
    for one in simulation.chips["A1"].take_sent().decode().split("\n")[1:-1]:
        found[one[0]].append(int(one[1:], 16))
    return found


def test_a_program_counts_the_beats_and_reads_the_distance() -> None:
    simulation = bench()
    assert {c.key: c.kind for c in simulation.controls} == {
        "J1": "finger", "J1 BPM": "pulse", "J2": "distance"}
    simulation.set_control("J2", 0.5)
    assert simulation.advance(0.5)
    first = said(simulation)
    assert first["I"] and max(first["I"]) < 2000 and not first["B"]
    assert set(first["L"]) == {1015}
    simulation.set_control("J1", 1.0)
    simulation.set_control("J1 BPM", (100 - 40) / 140)
    assert beats_a_minute((100 - 40) / 140) == pytest.approx(100)
    assert simulation.advance(2.0)
    said(simulation)
    simulation.set_control("J2", 1.0)
    assert simulation.advance(4.5)
    then = said(simulation)
    assert min(then["I"]) > 90000 and set(then["L"][1:]) == {0}
    assert len(then["B"]) >= 3 and all(one == pytest.approx(600, abs=11) for one in then["B"])
    assert not codes(simulation)
    assert {code for _, code in simulation.notes} >= {"pulse-sensor", "laser-far"}


def test_a_program_goes_on_without_them() -> None:
    simulation = bench("J1", "J2")
    assert simulation.advance(0.1)
    # Every bit of an answer nobody gives is up.
    assert set(simulation.chips["A1"].take_sent().decode().split()) <= {"LFFFF"}


# -- the AD8232 ---------------------------------------------------------------


def electrodes(window: float = 5.0, **more: str) -> Simulation:
    legs = pins_of("sparkfun-ad8232")
    return Simulation(
        circuit([stock("J1", "sparkfun-ad8232")], GND=f"J1.{legs['GND']} {more.get('GND', '')}",
                P3V3=f"J1.{legs['3.3V']}", OUT=f"J1.{legs['OUTPUT']}", UP=f"J1.{legs['LO+']}",
                DOWN=f"J1.{legs['LO-']}"), LOOKUP, window=window)


def beats_seen(simulation: Simulation, until: float) -> list[float]:
    """When its output was at the top of an R."""
    seen = []
    while simulation.time < until:
        assert simulation.advance(simulation.time + 0.004)
        seen.append((simulation.time, volts(simulation, "OUT")))
    return [now[0] for was, now, then in zip(seen, seen[1:], seen[2:], strict=False)
            if was[1] < now[1] >= then[1] and now[1] > 2.4]


def test_a_heart_monitor_swings_about_half_its_supply_once_a_beat() -> None:
    simulation = electrodes()
    assert {code for _, code in simulation.notes} == {"heart-monitor"}
    assert simulation.advance(0.4)
    assert volts(simulation, "OUT") == pytest.approx(1.65, abs=0.05)
    assert volts(simulation, "UP") < 0.1 and volts(simulation, "DOWN") < 0.1
    apart = [b - a for a, b in pairwise(beats_seen(simulation, 5.2))]
    assert len(apart) >= 4 and all(one == pytest.approx(60 / 72, abs=0.01) for one in apart)
    simulation.set_control("J1 BPM", (150 - 40) / 140)
    apart = [b - a for a, b in pairwise(beats_seen(simulation, 8.0))]
    assert len(apart) >= 5 and all(one == pytest.approx(0.4, abs=0.01) for one in apart)
    assert not codes(simulation)


def test_a_heart_monitor_says_when_its_electrodes_are_off_or_it_is_shut_down() -> None:
    simulation = electrodes()
    simulation.set_control("J1 EL", 0.0)
    assert simulation.advance(0.2)
    assert min(volts(simulation, name) for name in ("OUT", "UP", "DOWN")) > 3.2
    shut = electrodes(GND=f"J1.{pins_of('sparkfun-ad8232')['!SDN']}")
    assert shut.advance(0.2)
    reading = shut.reading("J1")
    assert reading is not None and reading.state == "off"


def test_a_beat_is_not_stepped_over_however_much_time_is_shown() -> None:
    simulation = electrodes(window=60.0)
    assert simulation.advance(10.0)
    node = simulation.node_named("OUT")
    assert node is not None
    trace = [at[1][node.index] for at in simulation.trace]
    assert max(trace) > 2.4
