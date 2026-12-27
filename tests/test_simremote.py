"""An infrared receiver and its remote (src/perfboard_studio/simremote.py)."""

from __future__ import annotations

import pytest

from perfboard_studio.simremote import CODES, REMOTE, nec
from perfboard_studio.simulation import Simulation

from .test_simchip import on, program
from .test_simulation import LOOKUP, circuit, codes, pins_of, stock


def test_a_code_is_an_address_and_a_command_each_with_its_opposite() -> None:
    times = nec(0x45)
    assert len(times) == 2 + 64 + 1
    bits = [space > 1e-3 for space in times[3:-1:2]]
    said = [sum(bit << k for k, bit in enumerate(bits[at:at + 8])) for at in (0, 8, 16, 24)]
    assert said == [0x00, 0xFF, 0x45, 0xBA]
    # Its length is the same whatever the key.
    assert {round(sum(nec(code)), 6) for code in CODES.values()} == {round(sum(times), 6)}


def test_every_key_of_the_remote_has_a_code_of_its_own() -> None:
    keys = [key for row in REMOTE for key in row]
    assert sorted(keys) == sorted(CODES) and len(set(CODES.values())) == 21


def board(volts: str = "+5V") -> Simulation:
    p = pins_of("tsop38238")
    return Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("U1", "tsop38238")],
        P5V=f"{on('+5V')} U1.{p['VS']}", GND=f"{on('GND')} U1.{p['GND']}",
        IR=f"{on('D2')} U1.{p['OUT']}",
    ), LOOKUP, programs={"A1": program("remote")})


def press(simulation: Simulation, key: str, seconds: float) -> None:
    simulation.set_control(f"U1 {key}", 1.0)
    simulation.advance(simulation.time + seconds)
    simulation.set_control(f"U1 {key}", 0.0)


def test_a_program_hears_which_key_and_that_it_is_held() -> None:
    simulation = board()
    simulation.advance(0.02)
    assert [c.which for c in simulation.controls] == [key for row in REMOTE for key in row]
    # A tap shorter than its own code is sent whole, and only once.
    press(simulation, "5", 0.01)
    simulation.advance(0.3)
    press(simulation, "VOL+", 0.25)
    simulation.advance(0.8)
    assert simulation.chips["A1"].take_sent() == b"1c\n15\n++"
    assert not simulation.findings


def test_a_second_key_is_sent_after_the_first() -> None:
    simulation = board()
    simulation.advance(0.02)
    press(simulation, "1", 0.02)
    press(simulation, "2", 0.02)
    simulation.advance(0.3)
    assert simulation.chips["A1"].take_sent() == b"c\n18\n"


def test_its_output_rests_high() -> None:
    simulation = board()
    simulation.advance(0.01)
    volts = simulation.reading("U1").volts
    assert volts == pytest.approx(5.0, abs=0.05)


def test_a_receiver_on_nine_volts_is_told() -> None:
    p = pins_of("tsop38238")
    simulation = Simulation(circuit(
        [stock("BT1", "battery-9v-clip"), stock("U1", "tsop38238")],
        V=f"BT1.1 U1.{p['VS']}", GND=f"BT1.2 U1.{p['GND']}",
    ), LOOKUP)
    simulation.advance(0.5)
    assert "over-voltage" in codes(simulation)
