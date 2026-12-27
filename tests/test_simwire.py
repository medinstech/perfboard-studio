"""The sensors that answer over one wire (src/perfboard_studio/simwire.py): their protocols by
themselves, and read by a program on a board."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence

import pytest

from perfboard_studio.simulation import Simulation
from perfboard_studio.simwire import (
    crc8,
    dht_bits,
    dht_protocol,
    ds18b20_protocol,
    rom_code,
)

from .test_simchip import on, program
from .test_simulation import LOOKUP, R, circuit, codes, part, pins_of, stock

US = 1e-6


class Wire:
    """A program at the other end of the wire, with no circuit between: it holds the wire down
    or lets go of it, and every part on it hears what they all make of it."""

    def __init__(self, *parts: Callable) -> None:
        self.parts = parts
        self.now = 0.0
        self.held = False
        self.high = True
        self.memory = [None] * len(parts)
        self.pulls = [False] * len(parts)
        self.until = [math.inf] * len(parts)

    def _tell(self, k: int, event: str) -> None:
        self.memory[k], self.pulls[k], self.until[k] = self.parts[k](
            self.memory[k], event, self.high, self.now
        )

    def _settle(self) -> None:
        while (high := not (self.held or any(self.pulls))) is not self.high:
            self.high = high
            for k in range(len(self.parts)):
                self._tell(k, "up" if high else "down")

    def wait(self, seconds: float) -> None:
        end = self.now + seconds
        while (soonest := min(self.until)) <= end:
            self.now = max(self.now, soonest)
            for k, until in enumerate(self.until):
                if until <= self.now:
                    self._tell(k, "time")
            self._settle()
        self.now = end

    def hold(self, down: bool) -> None:
        self.held = down
        self._settle()

    def reset(self) -> bool:
        self.hold(True)
        self.wait(480 * US)
        self.hold(False)
        self.wait(70 * US)
        here = not self.high
        self.wait(410 * US)
        return here

    def slot(self, bit: int) -> int:
        self.hold(True)
        self.wait(3 * US)
        if bit:
            self.hold(False)
        self.wait(9 * US)
        heard = int(self.high)
        self.wait(50 * US)
        self.hold(False)
        self.wait(5 * US)
        return heard

    def write(self, *data: int) -> None:
        for byte in data:
            for k in range(8):
                self.slot(byte >> k & 1)

    def read(self, count: int) -> list[int]:
        return [sum(self.slot(1) << k for k in range(8)) for _ in range(count)]


def degrees_in(data: Sequence[int]) -> float:
    assert crc8(data[:8]) == data[8]
    return int.from_bytes(bytes(data[:2]), "little", signed=True) / 16


def thermometer(ref: str, degrees: float) -> Callable:
    return ds18b20_protocol(rom_code(ref), lambda: degrees)


def measured(wire: Wire, *who: int) -> float:
    call = (0x55, *who) if who else (0xCC,)
    wire.reset()
    wire.write(*call, 0x44)
    wire.wait(0.8)
    wire.reset()
    wire.write(*call, 0xBE)
    return degrees_in(wire.read(9))


def test_the_check_byte_is_the_makers() -> None:
    # The example of Maxim's application note 27.
    assert crc8([0x02, 0x1C, 0xB8, 0x01, 0x00, 0x00, 0x00]) == 0xA2


@pytest.mark.parametrize(("kind", "degrees", "humidity", "data"), [
    # The two of Aosong's DHT22 sheet, and one of a DHT11, which has no tenths and no frost.
    ("DHT22", 35.1, 65.2, [0x02, 0x8C, 0x01, 0x5F, 0xEE]),
    ("DHT22", -10.1, 65.2, [0x02, 0x8C, 0x80, 0x65, 0x73]),
    ("DHT11", 24.4, 53.0, [53, 0, 24, 0, 77]),
    ("DHT11", -5.0, 99.0, [90, 0, 0, 0, 90]),
])
def test_a_dht_says_it_as_its_sheet_does(
    kind: str, degrees: float, humidity: float, data: list[int]
) -> None:
    bits = dht_bits(kind, degrees, humidity)
    assert [int("".join(map(str, bits[k:k + 8])), 2) for k in range(0, 40, 8)] == data


@pytest.mark.parametrize(("kind", "held", "answers"), [
    ("DHT11", 18e-3, True), ("DHT11", 2e-3, False), ("DHT22", 1.1e-3, True),
    ("DHT22", 0.3e-3, False),
])
def test_a_dht_answers_when_it_was_asked_for_long_enough(
    kind: str, held: float, answers: bool
) -> None:
    wire = Wire(dht_protocol(kind, lambda: (20.0, 50.0)))
    for _ in range(2):  # and again after it has answered
        wire.hold(True)
        wire.wait(held)
        wire.hold(False)
        wire.wait(70 * US)
        assert wire.high is not answers
        wire.wait(10e-3)
        assert wire.high


def test_a_thermometer_says_85_until_it_has_measured() -> None:
    wire = Wire(thermometer("U1", -10.125))
    assert wire.reset()
    wire.write(0xCC, 0xBE)
    assert degrees_in(wire.read(9)) == 85.0
    wire.reset()
    wire.write(0xCC, 0x44)
    assert wire.slot(1) == 0
    wire.wait(0.8)
    assert wire.slot(1) == 1
    wire.reset()
    wire.write(0xCC, 0xBE)
    assert degrees_in(wire.read(9)) == -10.125


def test_a_coarser_thermometer_is_the_quicker_one() -> None:
    wire = Wire(thermometer("U1", 23.4375))
    wire.reset()
    wire.write(0xCC, 0x4E, 1, 2, 0x1F)
    wire.reset()
    wire.write(0xCC, 0x44)
    wire.wait(0.1)
    assert wire.slot(1) == 1
    wire.reset()
    wire.write(0xCC, 0xBE)
    data = wire.read(9)
    assert (degrees_in(data), data[2:5]) == (23.5, [1, 2, 0x1F])


def test_each_of_two_on_a_wire_answers_to_its_own_number() -> None:
    wire = Wire(thermometer("U1", 20.0), thermometer("U2", 60.0))
    assert measured(wire, *rom_code("U2")) == 60.0
    assert measured(wire, *rom_code("U1")) == 20.0
    alone = Wire(thermometer("U1", 20.0))
    alone.reset()
    alone.write(0x33)
    assert alone.read(8) == rom_code("U1")


def test_a_search_finds_every_one_on_the_wire() -> None:
    """Maxim's own way of finding them, a branch taken the other way each time round."""
    names = ["U1", "U2", "U3", "TEMP7"]
    wire = Wire(*(thermometer(name, 20.0) for name in names))
    found, last, branch = [], [0] * 64, -1
    while True:
        assert wire.reset()
        wire.write(0xF0)
        bits: list[int] = []
        open_at = -1
        for at in range(64):
            own, other = wire.slot(1), wire.slot(1)
            assert (own, other) != (1, 1)
            if own != other:
                take = own
            else:
                take = last[at] if at < branch else int(at == branch)
                if take == 0:
                    open_at = at
            wire.slot(take)
            bits.append(take)
        found.append([sum(b << k for k, b in enumerate(bits[at:at + 8])) for at in range(0, 64, 8)])
        last, branch = bits, open_at
        if branch < 0:
            break
    assert sorted(found) == sorted(rom_code(name) for name in names)


def test_no_noise_on_the_wire_stops_it() -> None:
    rng = random.Random(1)
    for make in (lambda: thermometer("U1", 20.0), lambda: dht_protocol("DHT22", lambda: (20.0, 50.0))):
        wire = Wire(make())
        for _ in range(3000):
            wire.hold(rng.random() < 0.5)
            wire.wait(rng.choice((1, 5, 20, 70, 300, 600, 2000)) * US)
        wire.hold(False)
        wire.wait(0.1)
        assert wire.high


# ---------------------------------------------------------------------------
# On a board, read by a program
# ---------------------------------------------------------------------------


def board(kind: str = "dht22", pull_ups: bool = True, supply: str = "+5V"):
    first, second = pins_of(kind), pins_of("ds18b20")
    parts = [stock("A1", "arduino-nano"), stock("U1", kind), stock("U2", "ds18b20")]
    nets = {
        "P5V": f"{on(supply)} U1.{first['VDD']} U2.{second['VDD']}",
        "GND": f"{on('GND')} U1.{first['GND']} U2.{second['GND']}",
        "AIR": f"{on('D3')} U1.{first['DATA']}",
        "HOT": f"{on('D4')} U2.{second['DQ']}",
    }
    if pull_ups:
        parts += [part("R1", "10k", R), part("R2", "4k7", R)]
        nets["P5V"] += " R1.1 R2.1"
        nets["AIR"] += " R1.2"
        nets["HOT"] += " R2.2"
    return circuit(parts, **nets)


def lines(simulation: Simulation, seconds: float) -> list[str]:
    simulation.advance(seconds)
    return simulation.chips["A1"].take_sent().decode("ascii").split("\n")[:-1]


@pytest.mark.parametrize(("kind", "said"), [
    ("dht22", "1 f4 80 32 a7"), ("dht11", "32 0 0 0 32"),
])
@pytest.mark.parametrize("window", [0.05, 5.0])
def test_a_program_reads_them_whatever_time_is_shown(kind: str, said: str, window: float) -> None:
    simulation = Simulation(board(kind), LOOKUP, window=window, programs={"A1": program("wire")})
    assert [(c.key, c.kind) for c in simulation.controls] == [
        ("U1", "temperature"), ("U1 RH", "humidity"), ("U2", "temperature"),
    ]
    simulation.set_control("U1", 15 / 120)
    simulation.set_control("U1 RH", 0.5)
    simulation.set_control("U2", 45 / 120)
    air, before, after = lines(simulation, 0.85)
    assert air == said
    assert degrees_in([int(x, 16) for x in before.split()]) == 85.0
    assert degrees_in([int(x, 16) for x in after.split()]) == 25.0
    assert not simulation.findings


def test_with_no_pull_up_nobody_is_heard_and_it_is_told() -> None:
    simulation = Simulation(board(pull_ups=False), LOOKUP, programs={"A1": program("wire")})
    # A wire nobody holds up is as good as down: noughts, which a check byte does not catch.
    assert lines(simulation, 0.3) == ["-", " ".join("0" * 9)]
    assert {(f.code, f.ref) for f in simulation.findings} >= {
        ("data-needs-pull-up", "U1"), ("data-needs-pull-up", "U2"),
    }


def test_too_much_on_its_supply_is_told() -> None:
    names = pins_of("ds18b20")
    simulation = Simulation(circuit(
        [stock("U1", "ds18b20"), part("R1", "4k7", R), part("R2", "1k", R)],
        P9V=f"U1.{names['VDD']} R1.1 R2.1", GND=f"U1.{names['GND']} R2.2",
        DQ=f"U1.{names['DQ']} R1.2",
    ), LOOKUP)
    simulation.advance(0.5)
    assert "over-voltage" in codes(simulation)


def test_one_that_lives_off_its_data_wire_is_left_out_with_the_reason() -> None:
    names = pins_of("ds18b20")
    simulation = Simulation(circuit(
        [stock("U1", "ds18b20"), part("R1", "4k7", R)],
        P5V="R1.1", GND=f"U1.{names['GND']} U1.{names['VDD']}", DQ=f"U1.{names['DQ']} R1.2",
    ), LOOKUP)
    assert "fed-by-its-data-wire" in {left.reason for left in simulation.skipped}
