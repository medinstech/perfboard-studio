"""The ATtiny85 (``attiny.py``), and I2C that a program does by itself (``simline.py``).

``avr_programs/tiny.c`` and ``own.c`` are the programs, compiled by avr-gcc: they say there what
they leave where.
"""

from __future__ import annotations

from typing import Any

import pytest

from perfboard_studio.atmega import ATmega328P
from perfboard_studio.attiny import ATtiny85
from perfboard_studio.model import PerfDocument
from perfboard_studio.simchip import FLASH_BYTES, Program
from perfboard_studio.simline import WireEar
from perfboard_studio.simulation import MESSAGES, Simulation
from tests.test_simchip import program
from tests.test_simulation import DISC, LOOKUP, R, circuit, part, pins_of, stock, volts

_HZ = 8_000_000


def _run(doc: PerfDocument, what: Program, **more: Any) -> Simulation:
    return Simulation(doc, LOOKUP, programs={"U1": what}, **more)


def _codes(run: Simulation) -> set[str]:
    return {finding.code for finding in run.findings}


def _board(sda: str = "5", scl: str = "7") -> PerfDocument:
    """A clock and eight more pins on a tiny's I2C, a button with half a divider on PB3, and a
    filter on each of its two PWMs."""
    clock, more = pins_of("ds3231-rtc"), pins_of("pcf8574")
    ground = " ".join(f"U3.{more[name]}" for name in ("VSS", "A0", "A1", "A2"))
    return circuit(
        [stock("U1", "attiny85"), stock("J1", "power-header-2", "5V"), stock("U2", "ds3231-rtc"),
         stock("U3", "pcf8574"), stock("SW1", "tact-6x6"), part("C1", "100nF", DISC), part("C2", "100nF", DISC),
         *(part(ref, value, R) for ref, value in (
             ("R1", "4k7"), ("R2", "4k7"), ("R3", "10k"), ("R4", "30k"), ("R5", "10k"),
             ("R6", "10k")))],
        P5V=f"U1.8 J1.1 U2.{clock['VCC']} U3.{more['VDD']} R1.1 R2.1 R3.1",
        GND=f"U1.4 J1.2 U2.{clock['GND']} {ground} R4.1 SW1.1 C1.1 C2.1",
        SDA=f"U1.{sda} U2.{clock['SDA']} U3.{more['SDA']} R1.2",
        SCL=f"U1.{scl} U2.{clock['SCL']} U3.{more['SCL']} R2.2",
        IN="U1.2 R3.2 R4.2 SW1.2", A="U1.6 R5.1", AF="R5.2 C1.2", B="U1.3 R6.1", BF="R6.2 C2.2",
    )


def test_a_tiny_speaks_i2c_by_its_usi_and_does_the_rest_of_what_it_does() -> None:
    run = _run(_board(), program("tiny"))
    run.advance(0.055)
    chip = run.chips["U1"].chip
    # Nobody at 0x33, the clock at its first second, 0x0F read back, and three quarters of 5 V.
    assert chip.eeprom[:11].hex(" ") == "00 00 00 00 01 01 01 00 00 01 0f"
    assert chip.eeprom[11] == pytest.approx(191, abs=1)
    assert volts(run, "AF") == pytest.approx(1.25, abs=0.12)
    assert volts(run, "BF") == pytest.approx(3.75, abs=0.12)
    run.advance(0.1)
    assert volts(run, "B") < 0.1
    # Its clocks stand still now, and the button wakes it.
    run.set_control("SW1", 1.0)
    run.advance(0.12)
    assert volts(run, "B") > 4.5
    assert not run.findings and not chip.missing
    assert ("U1", "tiny-own-clock") in run.notes


def test_a_tinys_sda_and_scl_the_wrong_way_round_are_told() -> None:
    run = _run(_board("7", "5"), program("tiny"))
    run.advance(0.05)
    assert {("i2c-crossed", "U2"), ("i2c-crossed", "U3")} <= {(f.code, f.ref) for f in run.findings}


def tiny_lamp() -> PerfDocument:
    return circuit(
        [stock("U1", "attiny85"), stock("J1", "power-header-2", "5V"), stock("D1", "led-5mm"),
         part("R1", "330", R)],
        P5V="U1.8 J1.1", GND="U1.4 J1.2 D1.2", A="U1.3 R1.1", K="R1.2 D1.1",
    )


@pytest.mark.parametrize("hz", [1_000_000, _HZ, 16_000_000])
def test_the_ready_blink_is_half_a_second_on_a_tiny_too(hz: int) -> None:
    empty = Simulation(tiny_lamp(), LOOKUP)
    assert [(entry.hz, entry.pins.kind) for entry in empty.programmable] == [(_HZ, "tiny")]
    assert empty.pins_that_drive("U1") == (4,)
    chip = ATtiny85(Program.blink("blink", (4,), hz, tiny=True).flash, hz)
    turns = []
    for step in range(1, 160):
        chip.look([0.0] * 24, chip.cycle)
        chip.run(hz * step // 100)
        while chip.moves:
            cycle, pin, state = chip.moves.popleft()
            turns.append((round(cycle / hz, 2), pin, state))
    assert turns[1:] == [(0.0, 4, "high"), (0.5, 4, "low"), (1.0, 4, "high"), (1.5, 4, "low")]


def test_a_program_for_a_bigger_chip_is_refused_by_a_tiny() -> None:
    for flash in (program("blink").flash, Program.blink("blink", (4,), _HZ).flash):
        run = _run(tiny_lamp(), Program("uno", flash[:FLASH_BYTES]))
        run.advance(0.01)
        if flash[:2] == b"\x0c\x94":
            assert _codes(run) == {"program-other-chip"}
    assert "ATtiny85" in MESSAGES["program-other-chip"]


class _Kept:
    """Somebody at an address, who keeps what it is given and counts up from 0xA5."""

    address = 0x3C

    def __init__(self) -> None:
        self.given: list[int] = []
        self.next = 0xA5
        self.begun = 0

    def begin(self) -> None:
        self.begun += 1

    def write(self, value: int) -> None:
        self.given.append(value)

    def read(self) -> int:
        self.next += 1
        return self.next - 1

    def forget(self) -> None: ...


class _Hand:
    """The program's end of the two wires, worked by hand."""

    def __init__(self, ear: WireEar) -> None:
        self.ear = ear

    def bit(self, up: bool) -> bool:
        self.ear.moved(up, False)
        self.ear.moved(up, True)
        seen = up and not self.ear.pulls
        self.ear.moved(up, False)
        return seen

    def start(self) -> None:
        self.ear.moved(True, False)
        self.ear.moved(True, True)
        self.ear.moved(False, True)
        self.ear.moved(False, False)

    def stop(self) -> None:
        self.ear.moved(False, False)
        self.ear.moved(False, True)
        self.ear.moved(True, True)

    def give(self, value: int) -> bool:
        for k in range(7, -1, -1):
            self.bit(bool(value >> k & 1))
        return not self.bit(True)

    def take(self, *, more: bool) -> int:
        value = 0
        for _ in range(8):
            value = value << 1 | self.bit(True)
        self.bit(not more)
        return value


def test_the_far_end_of_two_wires_answers_whom_it_is_called_by() -> None:
    kept, told = _Kept(), []
    hand = _Hand(WireEar(lambda address, _reading: kept if address == 0x3C else None, lambda _who, value: told.append(value)))
    hand.start()
    assert hand.give(0x3C << 1) and hand.give(0x00) and hand.give(0xFF) and hand.give(0x5A)
    # A start with no stop before it, and it is asked instead.
    hand.start()
    assert hand.give(0x3C << 1 | 1)
    assert [hand.take(more=True), hand.take(more=True), hand.take(more=False)] == [0xA5, 0xA6, 0xA7]
    assert not hand.ear.pulls
    hand.stop()
    assert kept.given == [0x00, 0xFF, 0x5A] and kept.begun == 2 and told == [0x00, 0xFF, 0x5A, 0xA5, 0xA6, 0xA7]
    hand.start()
    assert not hand.give(0x20 << 1) and not hand.give(0x11)
    hand.stop()
    assert kept.given == [0x00, 0xFF, 0x5A] and not hand.ear.pulls


def test_a_nano_does_i2c_by_hand_on_two_ordinary_pins() -> None:
    nano, clock = pins_of("arduino-nano"), pins_of("ds3231-rtc")
    doc = circuit(
        [stock("U1", "arduino-nano"), stock("U2", "ds3231-rtc"), part("R1", "4k7", R),
         part("R2", "4k7", R)],
        P5V=f"U1.{nano['+5V']} U2.{clock['VCC']} R1.1 R2.1", GND=f"U1.{nano['GND']} U2.{clock['GND']}",
        SDA=f"U1.{nano['D2']} U2.{clock['SDA']} R1.2",
        SCL=f"U1.{nano['D3']} U2.{clock['SCL']} R2.2",
    )
    run = _run(doc, program("soft"))
    run.advance(0.03)
    assert run.chips["U1"].chip.eeprom[:3].hex(" ") == "42 00 01"
    assert not run.findings


def test_what_the_libraries_for_a_tiny_look_at_is_there() -> None:
    """ATTinyCore reads the signature row before ``setup``, which was once called writing to
    the flash, and TinyWireM says a message failed where no stop was flagged after it."""
    run = _run(_board(), program("own"))
    run.advance(0.05)
    chip = run.chips["U1"].chip
    assert chip.eeprom[:5].hex(" ") == "1e 93 0b 01 01"
    assert not run.findings and not chip.missing


@pytest.mark.parametrize(("asks", "row", "missing"), [(0x21, 0x95, set()), (0x03, None, {"flash-writing"})])
def test_only_the_reading_right_after_asking_is_out_of_the_signature_row(
    asks: int, row: int | None, missing: set[str],
) -> None:
    # r30 = 2, r31 = 0, r24 = asks; OUT SPMCSR, r24; LPM r16, Z; LPM r17, Z; and there it stays.
    words = (0xE0E2, 0xE0F0, 0xE080 | (asks & 0xF0) << 4 | asks & 15, 0xBF87, 0x9104, 0x9114, 0xCFFF)
    flash = b"".join(word.to_bytes(2, "little") for word in words)
    chip = ATmega328P(flash + b"\xff" * (FLASH_BYTES - len(flash)), 16_000_000)
    chip.run(40)
    assert chip.cpu.d[16] == (flash[2] if row is None else row)
    assert chip.cpu.d[17] == flash[2] and set(chip.missing) == missing


def test_a_chip_of_its_own_has_no_usb_to_be_fed_from() -> None:
    pins = pins_of("attiny85")
    doc = circuit([stock("U1", "attiny85"), part("R1", "330", R), stock("D1", "led-5mm")],
                  OUT=f"U1.{pins['PB1']} R1.1", LED="R1.2 D1.1", GND=f"D1.2 U1.{pins['GND']}")
    simulation = Simulation(doc, LOOKUP, programs={"U1": Program.blink("blink", (1,), 8_000_000, tiny=True)})
    assert not simulation.supplies
    assert "no-supply" in {finding.code for finding in simulation.findings}
