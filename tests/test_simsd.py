"""The micro SD card (``simsd.py``). Arduino's own SD library was tried on it by hand; it is
under a licence of its own, so what runs here is ours."""

from __future__ import annotations

import time

import pytest

from perfboard_studio.simsd import BLOCK, Files, SdCard
from perfboard_studio.simulation import Simulation
from tests.test_simchip import on, program
from tests.test_simulation import LOOKUP, circuit, codes, pins_of, stock


def order(card: SdCard, command: int, argument: int, check: int = 0xFF, more: int = 0) -> bytes:
    """The answer to a command, and ``more`` bytes after it."""
    card.select()
    for value in (command | 0x40, *argument.to_bytes(4, "big"), check):
        card.byte(value)
    said = [card.byte(0xFF) for _ in range(2 + more)]
    assert said[0] == 0xFF
    return bytes(said[1:])


def awake() -> SdCard:
    card = SdCard()
    assert order(card, 0, 0, 0x95) == b"\x01"
    assert order(card, 8, 0x1AA, 0x87, 4) == b"\x01\0\0\x01\xaa"
    assert order(card, 55, 0) == b"\x01" and order(card, 41, 1 << 30) == b"\x01"
    card.now = 0.1
    assert order(card, 55, 0) == b"\x01" and order(card, 41, 1 << 30) == b"\0"
    return card


def test_a_card_does_nothing_before_it_is_woken() -> None:
    card = SdCard()
    assert order(card, 0, 0, 0x00) == b"\x09", "the one command whose check is looked at"
    assert order(card, 17, 0) == b"\x05"
    # A program that does not say it knows big cards waits for ever.
    card.now = 5.0
    for _ in range(3):
        order(card, 55, 0)
        assert order(card, 41, 0) == b"\x01"
    assert order(awake(), 58, 0, more=4) == b"\0\xc0\xff\x80\0"


def test_blocks_are_written_one_or_many_and_read_back() -> None:
    card = awake()
    first, second = bytes(range(256)) * 2, bytes(BLOCK - 1) + b"!"
    assert order(card, 24, 900) == b"\0"
    for value in (0xFF, 0xFE, *first, 0, 0):
        card.byte(value)
    assert card.byte(0xFF) & 0x1F == 5 and card.byte(0xFF) == 0, "busy"
    card.now += 0.01
    assert card.byte(0xFF) == 0xFF
    assert order(card, 25, 901) == b"\0"
    for block in (second, first):
        for value in (0xFC, *block, 0, 0):
            card.byte(value)
        assert card.byte(0xFF) & 0x1F == 5
        card.now += 0.01
    card.byte(0xFD)
    card.now += 0.01
    assert order(card, 17, 901, more=BLOCK + 4) == b"\0\xff\xfe" + second + b"\0\0"
    said = order(card, 18, 900, more=3 * (BLOCK + 4))
    for block in (first, second, first):
        at = said.index(b"\xfe") + 1
        assert said[at:at + BLOCK] == block
        said = said[at + BLOCK + 2:]
    assert order(card, 12, 0) == b"\0" and card.byte(0xFF) == 0xFF
    assert order(card, 17, 1 << 30) == b"\x40"
    assert card.writes == 3


@pytest.mark.parametrize("command", [24, 25])
@pytest.mark.parametrize("sent", [0, 1, 100])
def test_a_program_that_starts_again_in_the_middle_of_a_block_wakes_it(command: int, sent: int) -> None:
    card = awake()
    order(card, command, 900)
    for value in (0xFE if command == 24 else 0xFC, *b"@" * BLOCK)[:sent]:
        card.byte(value)
    if not sent:
        assert order(card, 13, 0) == b"\0", "even while it is still selected"
        order(card, command, 900)
    card.release()
    assert order(card, 0, 0, 0x95) == b"\x01" and not card.writes


def test_what_is_on_it_outlives_its_power_and_nobody_answers_without_it() -> None:
    card = awake()
    card.blocks[900] = b"x" * BLOCK
    card.insert(0.0)
    card.select()
    assert {card.byte(value) for value in (0x40, 0, 0, 0, 0, 0x95, 0xFF, 0xFF)} == {0xFF}
    card.insert(1.0)
    assert card.blocks[900] == b"x" * BLOCK and order(card, 0, 0, 0x95) == b"\x01"


def test_files_are_found_by_long_names_and_in_folders() -> None:
    card = SdCard()
    assert Files(card.blocks).all() == {}
    table, root = 14494, 16384

    def entry(name: bytes, kind: int, cluster: int, size: int) -> bytes:
        return name + bytes([kind]) + bytes(14) + cluster.to_bytes(2, "little") + size.to_bytes(4, "little")

    long = "temperature.csv".encode("utf-16-le").ljust(52, b"\xff")
    long = long[:30] + b"\0\0" + long[32:]
    pieces = [bytes([0x42 - 0x41 * k if k else 0x42]) + part[:10] + b"\x0f\0\0" + part[10:22] + b"\0\0"
              + part[22:] for k, part in ((0, long[26:]), (1, long[:26]))]
    card.blocks[root] = b"".join([
        entry(b"MY CARD    ", 0x08, 0, 0), b"\xe5" + entry(b"GONE    TXT", 0x20, 9, 9)[1:],
        *pieces, entry(b"TEMPER~1CSV", 0x20, 3, 40_000), entry(b"LOGS       ", 0x10, 5, 0),
    ]).ljust(BLOCK, b"\0")
    # It goes on from the third cluster to the sixth.
    chain = bytearray(card.blocks[table])
    for at, following in ((3, 6), (6, 0x0FFFFFFF), (5, 0x0FFFFFFF), (7, 0x0FFFFFFF)):
        chain[4 * at:4 * at + 4] = following.to_bytes(4, "little")
    card.blocks[table] = bytes(chain)
    card.blocks[root + 64], card.blocks[root + 4 * 64] = b"a" * BLOCK, b"b" * BLOCK
    card.blocks[root + 3 * 64] = (entry(b".          ", 0x10, 5, 0) + entry(b"..         ", 0x10, 0, 0)
                                  + entry(b"DAY1       ", 0x20, 7, 2)).ljust(BLOCK, b"\0")
    card.blocks[root + 5 * 64] = b"ok".ljust(BLOCK, b"\0")
    found = Files(card.blocks).all()
    assert list(found) == ["temperature.csv", "LOGS/DAY1"] and found["LOGS/DAY1"] == b"ok"
    data = found["temperature.csv"]
    assert len(data) == 40_000 and data[:BLOCK] == b"a" * BLOCK and data[32768:32770] == b"bb"


def wired(volts: str = "+5V") -> Simulation:
    legs = pins_of("micro-sd-module")
    return Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("J1", "micro-sd-module")],
        V=f"{on(volts)} J1.{legs['VCC']}", GND=f"{on('GND')} J1.{legs['GND']}",
        CS=f"{on('D10')} J1.{legs['CS']}", SCK=f"{on('D13')} J1.{legs['SCK']}",
        MOSI=f"{on('D11')} J1.{legs['MOSI']}", MISO=f"{on('D12')} J1.{legs['MISO']}",
    ), LOOKUP, window=0.1, programs={"A1": program("card")})


def test_a_program_makes_a_file_on_the_card() -> None:
    simulation = wired()
    assert not simulation.skipped and [c.kind for c in simulation.controls] == ["memory"]
    files = simulation.models["J1"].files
    assert files is not None and files() == {}
    simulation.advance(0.1)
    assert bytes(simulation.chips["A1"].chip.sent) == b"01 AA 00 C0 05 05 05 hello"
    assert files() == {"HELLO.TXT": b"hello"} and not simulation.findings


@pytest.mark.parametrize("gone", ["card", "volts"])
def test_without_a_card_or_enough_volts_nobody_answers(gone: str) -> None:
    simulation = wired("+5V" if gone == "card" else "3V3")
    if gone == "card":
        simulation.set_control("J1", 0.0)
    began = time.perf_counter()
    simulation.advance(0.05)
    # The program asks again without a break, and the circuit was once solved for every bit of it.
    assert time.perf_counter() - began < 8
    assert bytes(simulation.chips["A1"].chip.sent)[:2] != b"01"
    assert codes(simulation) == (set() if gone == "card" else {"sd-needs-5v"})
