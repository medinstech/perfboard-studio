"""The RC522 and the cards held in front of it (``simcards.py``)."""

from __future__ import annotations

import pytest

from perfboard_studio.simcards import CARDS, Card, Reader, crc_a
from perfboard_studio.simulation import Simulation
from tests.test_simchip import on, program
from tests.test_simulation import LOOKUP, circuit, pins_of, stock

_USUAL = {"SCK": "D13", "MISO": "D12", "MOSI": "D11", "SDA": "D10", "RST": "D9"}


def reading(supply: str = "3V3", **moved: str) -> Simulation:
    legs = pins_of("rc522-module")
    nets = {name: f"{on(pin)} J1.{legs[name]}" for name, pin in {**_USUAL, **moved}.items()}
    nets |= {"SUP": f"{on(supply)} J1.{legs['3.3V']}", "GND": f"{on('GND')} J1.{legs['GND']}"}
    doc = circuit([stock("A1", "arduino-nano"), stock("J1", "rc522-module")], **nets)
    return Simulation(doc, LOOKUP, window=0.5, programs={"A1": program("cards")})


def said(run: Simulation) -> list[str]:
    return bytes(run.chips["A1"].chip.sent).decode("latin-1").split()


def test_a_program_reads_the_card_that_is_held_there_and_writes_on_it() -> None:
    run = reading()
    run.advance(0.12)
    assert said(run) == ["v92"]
    run.set_control("J1", 1.0)
    run.advance(0.3)
    first = CARDS[0].replace(" ", "")
    # It sleeps after that, and is not found again while it stays.
    assert said(run) == ["v92", first, "0"]
    run.set_control("J1", 0.0)
    run.advance(0.35)
    run.set_control("J1", 1.0)
    run.advance(0.5)
    run.set_control("J1", 2.0)
    run.advance(0.7)
    assert said(run)[3:] == [first, "1", CARDS[1].replace(" ", ""), "0"]
    assert not run.findings and ("J1", "card-reader") in run.notes


def test_a_reader_on_other_pins_than_the_spi_ports_says_so() -> None:
    run = reading(MISO="D11", MOSI="D12")
    assert [(f.code, f.ref) for f in run.findings if f.code == "spi-not-on-port"] == [
        ("spi-not-on-port", "J1")]


def beside_a_card_module(supply: str) -> Simulation:
    legs, theirs = pins_of("rc522-module"), pins_of("micro-sd-module")
    nets = {name: f"{on(pin)} J1.{legs[name]}" for name, pin in _USUAL.items()}
    for name in ("SCK", "MISO", "MOSI"):
        nets[name] += f" J2.{theirs[name]}"
    doc = circuit(
        [stock("A1", "arduino-nano"), stock("J1", "rc522-module"), stock("J2", "micro-sd-module")],
        CARD=f"{on('D4')} J2.{theirs['CS']}", **nets, SUP=f"{on('3V3')} J1.{legs['3.3V']}",
        P5V=f"{on(supply)} J2.{theirs['VCC']}" if supply == "+5V" else f"J2.{theirs['VCC']}",
        GND=f"{on('GND')} J1.{legs['GND']} J2.{theirs['GND']}")
    return Simulation(doc, LOOKUP, window=0.5, programs={"A1": program("cards")})


def test_a_reader_is_not_heard_beside_a_card_module_that_holds_the_wire() -> None:
    """The small module's buffer is on whether or not its card is selected."""
    run = beside_a_card_module("+5V")
    assert run.advance(0.12)
    assert said(run) == ["vFF"]
    assert ("spi-held", "J1", "J2") in {(f.code, f.ref, f.pin) for f in run.findings}
    without = beside_a_card_module("none")
    assert without.advance(0.12)
    assert said(without) == ["v92"] and "spi-held" not in {f.code for f in without.findings}


def test_a_reader_on_5_v_is_told_it_is_too_much() -> None:
    run = reading("+5V")
    run.advance(0.05)
    assert ("over-voltage", "J1") in {(f.code, f.ref) for f in run.findings}


def test_the_check_is_the_standards() -> None:
    """ISO/IEC 14443-3 gives two messages with theirs, 00 00 and 12 34."""
    assert crc_a(b"\x00\x00") == b"\xa0\x1e"
    assert crc_a(b"\x12\x34") == b"\x26\xcf"


def _chosen(card: Card) -> None:
    number = card.hears(b"\x26", 7) and card.hears(b"\x93\x20", 0)
    assert card.hears((told := b"\x93\x70" + number) + crc_a(told), 0)[:1] == b"\x08"


def test_a_card_is_shut_to_a_wrong_key_and_never_gives_its_first_one_back() -> None:
    card = Card(bytes.fromhex(CARDS[0]))
    number = card.number
    ask = lambda *said: card.hears(bytes(said) + crc_a(bytes(said)), 0)  # noqa: E731
    _chosen(card)
    assert ask(0x30, 4) == b"", "not before it is opened"
    _chosen(card)
    assert not card.unlock(0x60, 4, b"\x00" * 6, number)
    _chosen(card)
    assert card.unlock(0x61, 4, b"\xff" * 6, number)
    assert ask(0x30, 7)[:10] == bytes(6) + b"\xff\x07\x80\x69"
    assert ask(0x30, 8) == b"\x04", "of another sector"
    _chosen(card)
    assert card.unlock(0x60, 0, b"\xff" * 6, number)
    assert ask(0x30, 0)[:4] == number
    assert ask(0xA0, 0) == b"\x04", "its number is written once"


@pytest.mark.parametrize("asleep", [False, True])
def test_a_sleeping_card_answers_only_a_call_to_wake_up(asleep: bool) -> None:
    card = Card(bytes.fromhex(CARDS[1]))
    _chosen(card)
    if asleep:
        assert card.hears(b"\x50\x00" + crc_a(b"\x50\x00"), 0) == b""
        assert card.hears(b"\x26", 7) == b""
        assert card.hears(b"\x52", 7) == b"\x04\x00"
    else:
        # Asked again without having been sent to sleep, it is lost and then found.
        assert card.hears(b"\x26", 7) == b"" and card.hears(b"\x26", 7) == b"\x04\x00"


def test_the_timer_says_that_nobody_answered() -> None:
    reader = Reader()

    def put(at: int, value: int) -> None:
        reader.select()
        reader.byte(at << 1)
        reader.byte(value)

    def get(at: int) -> int:
        reader.select()
        reader.byte(0x80 | at << 1)
        return reader.byte(0)

    for at, value in ((0x2A, 0x80), (0x2B, 0xA9), (0x2C, 0x03), (0x2D, 0xE8), (0x14, 0x83),
                      (0x04, 0x7F), (0x09, 0x26), (0x01, 12), (0x0D, 0x87)):
        put(at, value)
    reader.now = 0.0249
    assert get(0x04) & 0x31 == 0
    reader.now = 0.0251
    assert get(0x04) & 0x31 == 1
