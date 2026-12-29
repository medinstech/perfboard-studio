"""A program running in the simulated circuit (src/perfboard_studio/simchip.py).

``test_avr.py`` holds the processor to its manual; these hold the seam: that a pin moves in the
circuit when the program moves it, and that the program reads what the circuit has there.
"""

from __future__ import annotations

import pathlib
from dataclasses import replace
from itertools import pairwise

import pytest

from perfboard_studio.catalog import CATALOG
from perfboard_studio.model import PerfDocument
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.simbus import DotScreen
from perfboard_studio.simchip import Program, chip_pin, crystal_hz, pins_of
from perfboard_studio.simlcd import LcdScreen
from perfboard_studio.simparts import digits_shown, distance_cm
from perfboard_studio.simulation import UNO, Drive, Simulation

from .test_simulation import (
    BY_ID,
    DISC,
    LED,
    LOOKUP,
    R,
    circuit,
    codes,
    part,
    rises,
    stock,
    volts,
)
from .test_simulation import pins_of as legs_of

HERE = pathlib.Path(__file__).resolve().parent
EXAMPLES = HERE.parent / "examples"
_NANO = {name: number for number, name in BY_ID["arduino-nano"].pin_names or ()}


def program(name: str) -> Program:
    return Program.from_hex(name, (HERE / "avr_programs" / f"{name}.hex").read_text())


def on(*names: str) -> str:
    """The Nano's pins by name."""
    return " ".join(f"A1.{_NANO[name]}" for name in names)


def switched_on(
    doc: PerfDocument, name: str, seconds: float, *, ref: str = "A1", window: float = 1.0
) -> Simulation:
    simulation = Simulation(doc, LOOKUP, window=window, programs={ref: program(name)})
    assert simulation.advance(seconds)
    return simulation


def test_a_pin_wired_straight_to_ground_is_low_and_one_driven_high_into_it_is_overloaded() -> None:
    names = dict(P5V=on("+5V"), GND=on("GND", "D2", "D13"))
    simulation = switched_on(circuit([stock("A1", "arduino-nano")], **names), "blink", 0.3, window=0.1)
    chip = simulation.chips["A1"].chip
    assert not chip._high[18]
    assert "pin-overload" in {finding.code for finding in simulation.findings}


def test_a_program_blinks_its_led_when_it_says_so() -> None:
    doc = circuit([stock("A1", "arduino-nano"), part("R1", "220", R), part("D1", "Red LED", LED)],
                  L=f"{on('D13')} R1.1", M="R1.2 D1.1", GND=f"{on('GND')} D1.2")
    run = switched_on(doc, "blink", 0.95)
    up = rises(run, "L", 2.5)
    assert up == pytest.approx([0.1, 0.3, 0.5, 0.7, 0.9], abs=0.002)
    assert run.chips["A1"].take_sent() == b"012345678"
    assert run.reading("A1").state == "running"
    assert [supply.label for supply in run.supplies] == ["A1 USB"]
    # 25 ohms in the pin, the resistor and the LED share the five volts.
    assert run.advance(0.98)
    assert volts(run, "L") == pytest.approx(5 - 25 * volts(run, "M") / 1e9 - 0.3, abs=0.15)


def test_a_program_reads_a_voltage_and_answers_with_a_pwm() -> None:
    doc = circuit(
        [stock("A1", "arduino-nano"), part("R1", "10k", R), part("R2", "30k", R),
         part("R3", "10k", R), part("C1", "1uF", DISC)],
        P5V=f"{on('+5V')} R1.1", IN=f"{on('A0')} R1.2 R2.1", PWM=f"{on('D9')} R3.1",
        OUT="R3.2 C1.1", GND=f"{on('GND')} R2.2 C1.2",
    )
    run = switched_on(doc, "knob", 0.2, window=0.05)
    assert volts(run, "IN") == pytest.approx(3.75, abs=0.01)
    pwm = run.node_named("PWM")
    assert run.frequency(pwm.index) == pytest.approx(16e6 / 64 / 256, rel=0.01)
    # 3.75 V of 5 reads 767, and 767 >> 2 is 191: high for 192 ticks of 256.
    # (The filter's ripple is under 0.13 V either way.)
    assert volts(run, "OUT") == pytest.approx(5 * 192 / 256, abs=0.15)


def four_digits() -> PerfDocument:
    """CC56-12 on a Nano as ``show.c`` has it, each segment behind its own resistor."""
    pins = {name: number for number, name in BY_ID["cc56-12"].pin_names}
    parts, nets = [stock("A1", "arduino-nano"), stock("U1", "cc56-12")], {}
    for k, segment in enumerate(("a", "b", "c", "d", "e", "f", "g", "DP")):
        parts.append(part(f"R{k + 1}", "330", R))
        nets[f"L{k}"] = f"{on(f'D{k + 2}')} R{k + 1}.1"
        nets[f"S{k}"] = f"R{k + 1}.2 U1.{pins[segment]}"
    for k in range(4):
        nets[f"K{k}"] = f"{on(f'D{k + 10}')} U1.{pins[f'DIG{k + 1}']}"
    return circuit(parts, **nets, GND=on("GND"))


def test_a_program_lights_four_digits_in_turn() -> None:
    run = switched_on(four_digits(), "show", 0.04)
    assert run.advance(0.08)
    levels = {lamp.which: lamp.level for lamp in run.lamps()}
    assert digits_shown(levels, run.models["U1"].digits) == "12.34"
    # A quarter of the time each, and nothing on a digit whose turn it is not.
    assert levels["1B"] == pytest.approx(levels["4G"], rel=0.2)
    assert levels["1A"] < 0.001


def written_to(contrast: str) -> PerfDocument:
    """An LCD 1602 on a Nano as the LiquidCrystal examples wire it, ``contrast`` on VO."""
    pins = {name: number for number, name in BY_ID["lcd-1602"].pin_names}
    wires = {"D12": "RS", "D11": "E", "D5": "D4", "D4": "D5", "D3": "D6", "D2": "D7"}
    return circuit(
        [stock("A1", "arduino-nano"), stock("U1", "lcd-1602"), part("R1", contrast, R)],
        V=f"{on('+5V')} U1.{pins['VDD']} U1.{pins['A']}", VO=f"R1.1 U1.{pins['VO']}",
        GND=f"{on('GND')} R1.2 U1.{pins['VSS']} U1.{pins['K']} U1.{pins['RW']}",
        **{f"L{k}": f"{on(chip)} U1.{pins[name]}" for k, (chip, name) in enumerate(wires.items())},
    )


def test_a_program_writes_on_a_character_display() -> None:
    run = switched_on(written_to("1k"), "letters", 0.2, window=5.0)
    screen = run.screen("U1")
    assert screen is not None
    assert screen.text == ("Hello, world! ▪", "23°C")
    assert screen.drawn[:8] == bytes([0, 10, 31, 31, 14, 4, 0, 0])
    assert not run.findings


def test_a_display_whose_contrast_is_wrong_is_told() -> None:
    run = switched_on(written_to("10k"), "letters", 0.6)
    screen = run.screen("U1")
    assert screen is not None and screen.text == ("", "")
    assert "lcd-faint" in codes(run)


def test_a_display_made_readable_by_its_trimmer_is_no_longer_called_faint() -> None:
    simulation = switched_on(written_to("10k"), "letters", 0.6)
    assert "lcd-faint" in codes(simulation)
    simulation.models["R1"].elements[0].set_ohms(1000.0)
    simulation.advance(0.8)
    assert "lcd-faint" not in codes(simulation)
    simulation.models["R1"].elements[0].set_ohms(10_000.0)
    simulation.advance(1.2)
    assert [f.code for f in simulation.findings] == ["lcd-faint"]


def on_the_bus(data: str = "A4", clock: str = "A5", lcd: str = "", **more: str) -> PerfDocument:
    """An OLED and a character display with a backpack on a Nano's two I2C wires."""
    oled = {name: number for number, name in BY_ID["ssd1306-i2c-gnd-vcc"].pin_names}
    back = {name: number for number, name in BY_ID["lcd-1602-i2c"].pin_names}
    behind = stock("J1", "lcd-1602-i2c")
    return circuit(
        [stock("A1", "arduino-nano"), stock("U1", "ssd1306-i2c-gnd-vcc"),
         replace(behind, value=lcd or behind.value)],
        V=f"{on('+5V')} U1.{oled['VCC']} J1.{back['VCC']}",
        GND=f"{on('GND')} U1.{oled['GND']} J1.{back['GND']}",
        DATA=f"{on(data)} U1.{oled['SDA']} J1.{back['SDA']}",
        CLK=f"{on(clock)} U1.{oled['SCL']} J1.{back['SCL']}", **more,
    )


def test_a_program_writes_on_two_displays_over_i2c() -> None:
    run = switched_on(on_the_bus(), "bus", 0.1)
    letters, dots = run.screen("J1"), run.screen("U1")
    assert isinstance(letters, LcdScreen) and isinstance(dots, DotScreen)
    assert letters.text == ("Hi", "") and letters.blue
    assert dots.pages[0] == 0xFF and not any(dots.pages[1:]) and dots.level > 0.5
    # Acknowledged twice and at 0x50 not; then called for reading, a byte without an
    # acknowledge, and that byte: the last half letter as it was written.
    assert run.chips["A1"].take_sent().split() == [b"18", b"18", b"20", b"40", b"58", b"99"]
    assert not run.findings
    assert [lamp.level > 0.3 for lamp in run.lamps() if lamp.ref == "J1"] == [True]


@pytest.mark.parametrize("chip", ["SH1106", "SSD1306"])
def test_an_sh1106_written_as_an_ssd1306_is_told(chip: str) -> None:
    doc = on_the_bus()
    doc = replace(doc, parts=tuple(replace(p, value=f"{chip} OLED") if p.ref == "U1" else p for p in doc.parts))
    run = switched_on(doc, "rows", 0.1)
    seen = run.screen("U1")
    assert isinstance(seen, DotScreen) and not run.findings
    # The SH1106's own way: on an SSD1306 the same picture starts two dots further on.
    first = 0 if chip == "SH1106" else 2
    assert [seen.pages[128 * page + first] for page in range(8)] == list(range(1, 9))
    run.advance(0.4)
    seen = run.screen("U1")
    assert isinstance(seen, DotScreen)
    if chip == "SSD1306":
        assert seen.pages == b"\xff" * 1024 and not run.findings
    else:
        assert seen.pages[128 * 3 : 128 * 7] != b"\xff" * 512
        assert [(f.code, f.ref) for f in run.findings] == [("display-other-chip", "U1")]


def test_sda_and_scl_the_wrong_way_round_are_told() -> None:
    run = switched_on(on_the_bus("A5", "A4"), "bus", 0.1)
    assert {("i2c-crossed", "J1"), ("i2c-crossed", "U1"), ("chip-i2c", "A1")} == {
        (finding.code, finding.ref) for finding in run.findings
    }
    screen = run.screen("J1")
    assert screen is not None and isinstance(screen, LcdScreen) and screen.blocks


def test_nobody_on_the_bus_is_told_and_the_wrong_address_too() -> None:
    alone = switched_on(circuit([stock("A1", "arduino-nano")], GND=on("GND")), "bus", 0.1)
    assert codes(alone) == {"chip-i2c"}
    pins = {name: number for number, name in BY_ID["lcd-1602-i2c"].pin_names}
    behind = replace(stock("J1", "lcd-1602-i2c"), value="LCD1602 I2C 0x3F")
    doc = circuit([stock("A1", "arduino-nano"), behind],
                  V=f"{on('+5V')} J1.{pins['VCC']}", GND=f"{on('GND')} J1.{pins['GND']}",
                  DATA=f"{on('A4')} J1.{pins['SDA']}", CLK=f"{on('A5')} J1.{pins['SCL']}")
    [finding] = switched_on(doc, "bus", 0.1).findings
    assert (finding.code, finding.pin) == ("chip-i2c-address", "J1")
    assert "0x27" in finding.message and "0x3F" in finding.message


def test_a_part_on_other_pins_than_the_programs_is_not_called_absent_from_its_own_address() -> None:
    # It was told that 0x27 is called and nobody answers, and that J1 is at 0x27.
    pins = {name: number for number, name in BY_ID["lcd-1602-i2c"].pin_names}
    doc = circuit([stock("A1", "arduino-nano"), stock("J1", "lcd-1602-i2c")],
                  V=f"{on('+5V')} J1.{pins['VCC']}", GND=f"{on('GND')} J1.{pins['GND']}",
                  DATA=f"{on('A3')} J1.{pins['SDA']}", CLK=f"{on('A5')} J1.{pins['SCL']}")
    run = switched_on(doc, "bus", 0.1)
    [finding] = run.findings
    assert (finding.code, finding.ref, finding.pin) == ("chip-i2c-pins", "A1", "J1")


@pytest.mark.parametrize("window", [0.05, 5.0])
def test_a_program_times_the_echo_of_a_distance_sensor(window: float) -> None:
    pins = {name: number for number, name in BY_ID["hc-sr04"].pin_names}
    doc = circuit([stock("A1", "arduino-nano"), stock("U1", "hc-sr04")],
                  P5V=f"{on('+5V')} U1.{pins['VCC']}", T=f"{on('D9')} U1.{pins['TRIG']}",
                  E=f"{on('D10')} U1.{pins['ECHO']}", GND=f"{on('GND')} U1.{pins['GND']}")
    run = switched_on(doc, "ping", 0.05, window=window)
    for k, value in enumerate((None, 0.0, 1.0), 1):
        if value is not None:
            run.set_control("U1", value)
        run.chips["A1"].take_sent()
        assert run.advance(0.05 + 0.25 * k)
        said = run.chips["A1"].take_sent().split()
        true = distance_cm(0.26 if value is None else value) * 2 / 0.0343
        assert abs(int(said[-1]) - true) < 6, said
    assert not run.findings


def test_a_program_reads_a_button_through_its_own_pull_up() -> None:
    doc = circuit([stock("A1", "arduino-nano"), stock("SW1", "tact-6x6")],
                  B=f"{on('D2')} SW1.1", L=on("D13"), GND=f"{on('GND')} SW1.2")
    run = switched_on(doc, "knob", 0.05, window=0.1)
    assert volts(run, "B") == pytest.approx(5.0, abs=0.05)
    assert volts(run, "L") == pytest.approx(0.0, abs=0.05)
    run.set_control("SW1", 1.0)
    assert run.advance(0.1)
    assert volts(run, "B") < 0.05
    assert volts(run, "L") == pytest.approx(5.0, abs=0.05)


def test_the_chips_own_parts_find_one_another_across_the_board() -> None:
    """D11 wired to D12 is SPI heard by itself, and D4 to D5 and D2 a pin read, an edge counted
    and a change counted: each goes out through the circuit and comes back in."""
    doc = circuit([stock("A1", "arduino-nano")], SPI=on("D11", "D12"), PIN=on("D4", "D5", "D2"),
                  GND=on("GND"))
    run = switched_on(doc, "check", 0.12)
    assert run.chips["A1"].take_sent().decode().split("\n") == [
        "divide -100046", "remainder 25", "multiply -1522756", "float 1190019", "eeprom 42255",
        "spi 165060", "read back 20", "rising 10", "changes 20", "timer 100", "woke 1", "",
    ]
    assert not run.findings


def test_what_is_typed_to_the_program_reaches_it() -> None:
    run = switched_on(circuit([stock("A1", "arduino-nano")], GND=on("GND")), "knob", 0.01)
    run.chips["A1"].send(b"HAL")
    assert run.advance(0.1)
    assert run.chips["A1"].take_sent() == b"IBM"


@pytest.mark.parametrize("window", [0.01, 5.0])
def test_the_time_shown_does_not_change_what_the_program_does(window: float) -> None:
    doc = circuit([stock("A1", "arduino-nano")], SPI=on("D11", "D12"), PIN=on("D4", "D5", "D2"),
                  GND=on("GND"))
    run = switched_on(doc, "check", 0.05, window=window)
    assert b"read back 20\nrising 10\nchanges 20\ntimer 100\n" in run.chips["A1"].take_sent()


def test_a_chip_held_in_reset_or_switched_off_starts_over() -> None:
    doc = circuit([stock("A1", "arduino-nano"), stock("SW1", "tact-6x6")],
                  RST=f"{on('RESET')} SW1.1", L=on("D13"), GND=f"{on('GND')} SW1.2")
    run = switched_on(doc, "blink", 0.25)
    assert run.chips["A1"].take_sent() == b"01"
    run.set_control("SW1", 1.0)
    assert run.advance(0.3)
    assert run.reading("A1").state == "in-reset"
    assert volts(run, "L") == pytest.approx(0.0, abs=0.05)
    run.set_control("SW1", 0.0)
    assert run.advance(0.55)
    assert run.chips["A1"].take_sent() == b"01"  # and not on from 2
    run.set_supply("usb:A1", 5.0, on=False)
    assert run.advance(0.6)
    assert run.reading("A1").state == "unpowered"


def test_a_supply_on_vin_goes_through_the_boards_own_regulator() -> None:
    doc = circuit([stock("A1", "arduino-nano"), stock("J1", "power-header-2", "9V"),
                   part("R1", "100", R)],
                  VIN=f"{on('VIN')} J1.1", P5V=f"{on('+5V')} R1.1", GND=f"{on('GND')} J1.2 R1.2")
    run = switched_on(doc, "blink", 0.05, window=0.05)
    assert [supply.label for supply in run.supplies] == ["J1"]
    assert volts(run, "+5V") == pytest.approx(5.0, abs=0.1)
    # The load, and what the board draws by itself, all come out of the 9 V.
    assert run.supply_amps(run.supplies[0].id) == pytest.approx(0.05 + 0.02, abs=0.01)


def test_a_pin_shorted_or_overdriven_is_named() -> None:
    doc = circuit([stock("A1", "arduino-nano"), part("R1", "10", R)],
                  L=f"{on('D13')} R1.1", GND=f"{on('GND')} R1.2")
    run = switched_on(doc, "blink", 0.19, window=0.1)
    found = next(f for f in run.findings if f.code == "pin-overload")
    assert (found.ref, found.pin) == ("A1", "D13")
    doc = circuit([stock("A1", "arduino-nano"), stock("J1", "power-header-2", "9V")],
                  IN=f"{on('A0')} J1.1", GND=f"{on('GND')} J1.2")
    run = switched_on(doc, "blink", 0.1)
    found = next(f for f in run.findings if f.code == "pin-overvoltage")
    assert (found.ref, found.pin) == ("A1", "A0")
    assert found.message == "A1 pin A0 has 9.0 V on it; it takes 5.5 V at most"


def test_a_pin_that_only_reads_is_overdriven_too() -> None:
    doc = circuit([stock("A1", "arduino-nano"), stock("J1", "power-header-2", "12V"),
                   part("R1", "1k", R), part("R2", "1k", R)],
                  P12V="J1.1 R1.1", IN=f"{on('A7')} R1.2 R2.1", GND=f"{on('GND')} J1.2 R2.2")
    run = switched_on(doc, "blink", 0.1)
    assert [(f.code, f.pin) for f in run.findings] == [("pin-overvoltage", "A7")]


@pytest.mark.parametrize("window", [0.05, 5.0])
def test_one_boards_serial_port_is_heard_by_another(window: float) -> None:
    """Bit by bit over the wire, at either end's own pace: "blink" sends its digits to "knob",
    which sends each back one higher."""
    b = {name: number for number, name in BY_ID["arduino-nano"].pin_names}
    doc = circuit([stock("A1", "arduino-nano"), stock("A2", "arduino-nano")],
                  LINK=f"{on('D1/TX')} A2.{b['D0/RX']}", GND=f"{on('GND')} A2.{b['GND']}")
    run = Simulation(doc, LOOKUP, window=window,
                     programs={"A1": program("blink"), "A2": program("knob")})
    assert run.advance(0.45)
    assert run.chips["A1"].take_sent() == b"0123"
    assert run.chips["A2"].take_sent() == b"1234"


@pytest.mark.parametrize("window", [0.05, 1.0])
def test_a_pin_that_moves_does_not_change_a_timers_top(window: float) -> None:
    """With ICR1 as the timer's top the capture pin is let go of. D8 is that pin, and every
    edge on it rewrote the top: a servo's 20 ms came out as 18."""
    # Timer 1 mode 14 at 2 MHz with ICR1 = 39999 and OCR1A = 2999; timer 2 beats and D8 with it.
    words = [0xE203, 0xB904, 0xE802, 0x9300, 0x0080]  # DDRB = D8, D9 out; TCCR1A = COM1A1|WGM11
    for address, value in ((0x87, 0x9C), (0x86, 0x3F), (0x89, 0x0B), (0x88, 0xB7), (0x81, 0x1A)):
        words += [0xE000 | (value & 0xF0) << 4 | value & 15, 0x9300, address]
    # Turn D8 over, count to 768 three words at a time, and again.
    words += [0xE001, 0xB903, 0xEF8F, 0xE092, 0x9701, 0xF7F1, 0xCFF9]
    flash = b"".join(w.to_bytes(2, "little") for w in words).ljust(32768, b"\xff")
    doc = circuit([stock("A1", "arduino-nano"), part("R1", "1k", R), part("R2", "1k", R)],
                  SERVO=f"{on('D9')} R1.1", BEEP=f"{on('D8')} R2.1",
                  GND=f"{on('GND')} R1.2 R2.2")
    run = Simulation(doc, LOOKUP, window=window, programs={"A1": Program("both", flash)})
    assert run.advance(0.1)
    memory = run.chips["A1"].chip.cpu.d
    assert memory[0x86] | memory[0x87] << 8 == 39999
    up = rises(run, "SERVO", 2.5)
    assert len(rises(run, "BEEP", 2.5)) > 20
    assert len(up) >= 2
    # As near as the trace of so long a window is drawn.
    assert [b - a for a, b in pairwise(up)] == pytest.approx(
        [0.02] * (len(up) - 1), abs=max(2e-6, window / 2000))


def test_a_program_that_runs_off_its_end_stops_and_says_so() -> None:
    doc = circuit([stock("A1", "arduino-nano"), part("R1", "1k", R)],
                  L=f"{on('D13')} R1.1", GND=f"{on('GND')} R1.2")
    run = Simulation(doc, LOOKUP, window=1.0,
                     programs={"A1": Program("empty", b"\x00\x00" + b"\xff" * 32766)})
    assert run.advance(0.1)
    assert run.reading("A1").state == "stopped"
    assert codes(run) == {"program-blank"}


# -- which parts are one ----------------------------------------------------


@pytest.mark.parametrize(
    ("name", "pin"),
    [("D0", 16), ("D7", 23), ("D8", 0), ("D13", 5), ("A0", 8), ("A5", 13), ("A7", 25),
     ("D13/SCK", 5), ("PB1", 1), ("PD3", 19), ("RXD", 16), ("TXO", 17), ("MISO", 4),
     ("GND", None), ("D14", None), ("AREF", None), ("3V3", None)],
)
def test_a_pin_is_known_by_either_of_its_names(name: str, pin: int | None) -> None:
    assert chip_pin(name) == pin


def test_no_other_microcontroller_in_the_library_takes_the_program() -> None:
    """The wrong chip run without a word would be worse than one not run at all."""
    taken = set()
    for known in CATALOG:
        footprint = LOOKUP(known.footprint_id)
        names = {number: name.upper() for number, name in known.pin_names or ()}
        if footprint and pins_of(known.placed_value, known.id, footprint.body.archetype, names):
            taken.add(known.id)
    assert taken == {"arduino-nano", "sparkfun-pro-mini", "atmega328p", "attiny85"}


@pytest.mark.parametrize(
    "value", ["Arduino Nano Every", "Nano 33 IoT", "Arduino Nano ESP32", "Nano RP2040 Connect", "Jetson Nano"]
)
def test_a_nano_that_is_another_chip_is_not_a_nano(value: str) -> None:
    names = {number: name.upper() for name, number in _NANO.items()}
    assert pins_of("Arduino Nano", "", "module-board", names) is not None
    assert pins_of(value, "", "module-board", names) is None


def test_a_chip_runs_at_what_its_crystal_says_or_its_own_eight() -> None:
    assert (crystal_hz("16MHz"), crystal_hz("8.000 MHz"), crystal_hz("Y")) == (
        16_000_000, 8_000_000, None)
    doc = parse_document_or_throw((EXAMPLES / "atmega328-relay.perf").read_text(encoding="utf-8"))
    run = switched_on(doc, "blink", 0.25, ref="U1")
    assert run.programmable[0].hz == 16_000_000
    assert run.chips["U1"].take_sent() == b"01"
    alone = circuit([stock("U1", "atmega328p"), stock("J1", "power-header-2", "5V")],
                    P5V="U1.7 U1.20 J1.1", GND="U1.8 U1.22 J1.2")
    run = switched_on(alone, "blink", 0.25, ref="U1")
    assert run.programmable[0].hz == 8_000_000
    assert ("U1", "chip-own-clock") in run.notes
    # Built for 16 MHz and run at half of that: everything takes twice as long.
    assert run.chips["U1"].take_sent() == b"0"


def test_a_shield_runs_the_uno_it_plugs_onto() -> None:
    doc = parse_document_or_throw(
        (EXAMPLES / "arduino-io-shield.perf").read_text(encoding="utf-8"))
    by_hand = Simulation(doc, LOOKUP)
    assert [entry.ref for entry in by_hand.programmable] == [UNO]
    assert by_hand.drive_pins
    run = switched_on(doc, "knob", 0.05, ref=UNO)
    assert not run.drive_pins
    assert volts(run, "D5_BTN") == pytest.approx(5.0, abs=0.05)


def test_without_its_program_a_chip_is_set_by_hand_as_before() -> None:
    doc = circuit([stock("A1", "arduino-nano"), part("R1", "1k", R)],
                  L=f"{on('D13')} R1.1", GND=f"{on('GND')} R1.2")
    run = Simulation(doc, LOOKUP, window=1.0)
    assert [(s.ref, s.reason) for s in run.skipped] == [("A1", "no-program")]
    pin = next(p for p in run.drive_pins if p.name == "D13")
    run.set_drive(pin.id, Drive("high", 5.0))
    assert run.advance(0.1)
    assert volts(run, "L") == pytest.approx(5.0, abs=0.2)


# -- measuring --------------------------------------------------------------


def test_every_hole_reads_what_the_circuit_has_there() -> None:
    doc = parse_document_or_throw((EXAMPLES / "ne555-astable.perf").read_text(encoding="utf-8"))
    run = Simulation(doc, LOOKUP, wiring="board", window=1.0)
    holes = run.holes(doc, LOOKUP)
    from perfboard_studio.geometry import all_pin_holes

    for component in doc.components:
        for pin, hole in all_pin_holes(component, LOOKUP(component.footprint_id)):
            assert holes[(hole.col, hole.row)] == run.node_of(component.ref, pin.number)
    for conductor in doc.conductors:
        assert (conductor.path[0].col, conductor.path[0].row) in holes
    assert len(holes) < doc.board.cols * doc.board.rows


def test_the_trace_is_saved_as_a_table() -> None:
    doc = circuit([stock("J1", "power-header-2", "5V"), part("R1", "1k", R), part("R2", "1k", R)],
                  P5V="J1.1 R1.1", MID="R1.2 R2.1", GND="R2.2 J1.2")
    run = Simulation(doc, LOOKUP, window=0.1)
    assert run.advance(0.05)
    rows = run.trace_csv([run.node_named("MID").index]).splitlines()
    assert rows[0] == "time (s),MID (V)"
    assert len(rows) == len(run.trace) + 1
    at, mid = rows[-1].split(",")
    assert float(at) == pytest.approx(run.time)
    assert float(mid) == pytest.approx(2.5, abs=0.01)




# -- the blink test --------------------------------------------------------


@pytest.mark.parametrize(("name", "ref", "pins"), [
    ("nano-relay", "A1", "D2 D13"),
    ("atmega328-relay", "U1", "D7"),
    ("arduino-io-shield", UNO, "D2 D3 D4"),
    ("led-heart", "A1", "D2 D3 D4 D5 D6 D7 D8 D9 D10 D11 A3 A4"),
])
def test_the_pins_that_turn_something_on_and_no_button(name: str, ref: str, pins: str) -> None:
    doc = parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))
    found = Simulation(doc, LOOKUP).pins_that_drive(ref)
    assert found == tuple(sorted(at for p in pins.split() if (at := chip_pin(p)) is not None))
    # The same with a program in, when the window asks again.
    loaded = {ref: Program.blink("b", found, 16_000_000)}
    assert Simulation(doc, LOOKUP, programs=loaded).pins_that_drive(ref) == found


def test_a_pin_something_else_may_hold_is_not_driven() -> None:
    doc = circuit(
        [stock("A1", "arduino-nano"), part("R1", "1k", R), part("R2", "10k", R),
         part("R3", "1k", R), stock("U1", "ne555"), part("D1", "LED", LED), stock("Q1", "bc547")],
        OUT=f"{on('D2')} U1.3 R1.1", X=f"R1.2 {on('GND')} D1.2", P5V=f"{on('+5V')} R2.1 U1.8",
        SENSED=f"{on('D3')} R2.2 Q1.1", LAMP=f"{on('D5')} R3.1", M="R3.2 D1.1",
    )
    assert Simulation(doc, LOOKUP).pins_that_drive("A1") == (chip_pin("D5"),)


@pytest.mark.parametrize("hz", [8_000_000, 16_000_000, 20_000_000])
def test_the_blink_test_is_half_a_second_on_and_half_off(hz: int) -> None:
    doc = circuit([stock("A1", "arduino-nano"), part("R1", "220", R), part("D1", "Red LED", LED)],
                  L=f"{on('D13')} R1.1", M="R1.2 D1.1", GND=f"{on('GND')} D1.2")
    from perfboard_studio.simchip import ATmega328P

    pins = Simulation(doc, LOOKUP).pins_that_drive("A1")
    assert pins == (chip_pin("D13"),)
    blink = Program.blink("b", pins, hz)
    chip = ATmega328P(blink.flash, hz, watched=pins)
    chip.reset(1)
    moves = []
    while chip.cycle < 2.2 * hz:
        chip.run(int(2.2 * hz))
        moves += [(at / hz, state) for at, _, state in chip.moves]
        chip.moves.clear()
    assert [state for _, state in moves][-5:] == ["high", "low", "high", "low", "high"]
    assert [b - a for (a, _), (b, _) in pairwise(moves[-4:])] == pytest.approx([0.5] * 3, abs=1e-4)


@pytest.mark.parametrize(
    ("battery", "plus", "said"),
    [
        ("9V", "7 U1.20", {"over-voltage"}),
        ("3xAA 4.5V", "7 U1.20", set()),
        ("5V", "7 U1.20", set()),
        ("5V", "8 U1.22", {"supply-reversed"}),
    ],
)
def test_a_chip_with_no_program_is_warned_about_its_supply(battery, plus, said) -> None:
    """Nothing in it is simulated yet, and 9 V burns it all the same."""
    minus = "8 U1.22" if plus.startswith("7") else "7 U1.20"
    doc = circuit([stock("U1", "atmega328p"), stock("BT1", "battery-9v-clip", battery)],
                  VCC=f"BT1.1 U1.{plus}", GND=f"BT1.2 U1.{minus}")
    run = Simulation(doc, LOOKUP, window=1.0)
    assert run.advance(0.2)
    assert [(s.ref, s.reason) for s in run.skipped] == [("U1", "no-program")]
    assert {f.code for f in run.findings if f.ref == "U1"} == said


@pytest.mark.parametrize("wired", [False, True])
def test_a_wire_nobody_hears_does_not_hold_the_run_up(wired: bool) -> None:
    """A program that speaks fast on SPI to nobody, or to a part with no model, had the circuit
    solved for every bit: a second of it took minutes."""
    legs = legs_of("nrf24l01")
    parts = [stock("A1", "arduino-nano"), stock("U1", "nrf24l01")]
    nets = {"GND": f"{on('GND')} U1.{legs['GND']}", "V": f"{on('3V3')} U1.{legs['VCC']}"}
    if wired:
        nets |= {name: f"{on(pin)} U1.{legs[name]}" for name, pin in (
            ("SCK", "D13"), ("MOSI", "D11"), ("MISO", "D12"), ("CSN", "D10"))}
    run = Simulation(circuit(parts, **nets), LOOKUP, window=0.5, programs={"A1": program("cards")})
    steps = 0

    def counted() -> bool:
        nonlocal steps
        steps += 1
        return steps < 2000

    assert run.advance(0.05, counted), "it took more than 2000 steps"
    # Still in the picture, and as the program itself reads it: D10 selects and lets go.
    at = run.chips["A1"].node_at(2)
    seen = [volts[at] for _, volts in run.trace] + [
        volts for _, low, high in run.folds for volts in (low[at], high[at])]
    assert min(seen) < 0.5 and max(seen) > 4.0


@pytest.mark.parametrize(("supply", "id_", "told"), [
    ("12V", "bc557", True), ("12V", "irf9540n", True), ("5V", "bc557", False),
])
def test_a_transistor_on_12_v_that_5_v_does_not_turn_off_is_told(supply: str, id_: str, told: bool) -> None:
    u, q = ({name: n for n, name in BY_ID[k].pin_names} for k in ("arduino-nano", id_))
    top, control, bottom = (q[a] for a in (("E", "B", "C") if "E" in q else ("S", "G", "D")))
    doc = circuit(
        [stock("J1", "power-header-2", supply), stock("U1", "arduino-nano"), stock("Q1", id_),
         part("R1", "4.7k", R), part("R2", "1k", R)],
        **{f"P{supply}": f"J1.1 Q1.{top} U1.{u['VIN' if supply == '12V' else '+5V']}",
           "GND": f"J1.2 U1.{u['GND']} R2.2", "PIN": f"U1.{u['D13']} R1.1", "BASE": f"R1.2 Q1.{control}",
           "OUT": f"Q1.{bottom} R2.1"})
    simulation = Simulation(doc, LOOKUP, programs={"U1": Program.blink("b", (5,), 16_000_000)})
    assert simulation.advance(1.2), simulation.error
    found = [f for f in simulation.findings if f.code == "stays-on"]
    assert [(f.ref, f.pin) for f in found] == ([("Q1", "U1 D13")] if told else [])
    if told:
        assert found[0].numbers["volts"] == pytest.approx(12, abs=0.1)
        assert found[0].numbers["limit"] == pytest.approx(5, abs=0.3)
