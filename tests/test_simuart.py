"""The GPS receiver, the Bluetooth modules and the HC-12 (``simuart.py``)."""

from __future__ import annotations

import pytest

from perfboard_studio.simuart import sentence
from perfboard_studio.simulation import Simulation
from tests.test_simchip import on, program
from tests.test_simulation import LOOKUP, circuit, codes, pins_of, stock

_IDS = ("hc-05", "hc-06", "hc-12", "gy-neo6mv2")


def joined(id_: str, *low: str, crossed: bool = True) -> Simulation:
    """A module on the Nano's own serial port, each one's TX on the other's RX."""
    legs = pins_of(id_)
    rx, tx = legs.get("RXD") or legs["RX"], legs.get("TXD") or legs["TX"]
    if not crossed:
        rx, tx = tx, rx
    doc = circuit(
        [stock("A1", "arduino-nano"), stock("J1", id_)],
        P5V=f"{on('+5V')} J1.{legs['VCC']}", GND=f"{on('GND', *low)} J1.{legs['GND']}",
        OUT=f"{on('D1/TX')} J1.{rx}", IN=f"{on('D0/RX')} J1.{tx}")
    return Simulation(doc, LOOKUP, window=0.5, programs={"A1": program("echo")})


def sent(run: Simulation) -> str:
    return bytes(run.chips["A1"].chip.sent).decode("latin-1")


@pytest.mark.parametrize("id_", ["hc-05", "hc-06", "hc-12"])
def test_what_the_program_says_comes_out_at_the_far_end_and_can_be_answered(id_: str) -> None:
    run = joined(id_)
    assert not run.skipped
    far = run.models["J1"].far
    assert far is not None
    run.advance(0.05)
    assert far.take_sent() == b"hi\n" and far.take_sent() == b""
    far.says(b"on\n")
    run.advance(0.1)
    assert far.take_sent() == b"ON\n"
    assert not run.findings


def test_a_gps_tells_where_it_is_once_it_sees_the_sky() -> None:
    run = joined("gy-neo6mv2")
    run.advance(3.4)
    lines = sent(run).splitlines()
    assert lines[0] == "hi"
    for line in lines[1:]:
        assert sentence(line[1:-3]).decode().strip() == line
    # A line of the program's goes out as it hears one, so both are whole.
    assert [line[:6] for line in lines[1:]] == ["$GPRMC", "$GPGGA"] * 3
    assert lines[1].split(",")[1:4] == ["120001.00", "V", ""]
    assert lines[5].split(",")[1:7] == ["120003.00", "A", "4851.5000", "N", "00217.6700", "E"]
    assert lines[6].split(",")[6:10] == ["1", "08", "1.01", "35.0"]
    assert not run.findings and [c.kind for c in run.controls] == ["sky"]
    run.set_control("J1", 0.0)
    run.advance(4.4)
    assert sent(run).splitlines()[7].split(",")[2] == "V"


def test_the_check_is_the_standards() -> None:
    assert sentence("GPGLL,5300.97914,N,00259.98174,E,125926,A")[-4:] == b"28\r\n"


@pytest.mark.parametrize("id_", _IDS)
def test_two_tx_on_one_wire_are_told(id_: str) -> None:
    run = joined(id_, crossed=False)
    run.advance(0.1)
    assert "serial-not-crossed" in codes(run)


def test_a_program_at_another_speed_is_told_the_modules() -> None:
    run = joined("hc-05", "D2")
    far = run.models["J1"].far
    assert far is not None
    for _ in range(4):
        far.says(b"hello\n")
        run.advance(run.time + 0.1)
    assert codes(run) == {"serial-speed"}
    [finding] = run.findings
    assert finding.ref == "J1" and finding.numbers == {"limit": 9600.0}


def test_a_module_without_power_says_nothing_and_begins_again() -> None:
    run = joined("hc-05")
    far = run.models["J1"].far
    assert far is not None
    for supply in run.supplies:
        run.set_supply(supply.id, 5.0, False)
    far.says(b"lost\n")
    run.advance(0.05)
    assert run.reading("J1").state == "unpowered"
    for supply in run.supplies:
        run.set_supply(supply.id, 5.0, True)
    run.advance(0.15)
    far.take_sent()
    far.says(b"on\n")
    run.advance(0.25)
    assert far.take_sent() == b"ON\n"
