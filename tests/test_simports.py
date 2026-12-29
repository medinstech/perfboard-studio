"""More pins and ADCs for a program (src/perfboard_studio/simports.py), by themselves and on a
board."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import pytest

from perfboard_studio.simbus import TwoWire
from perfboard_studio.simi2c import Around, Ds3231
from perfboard_studio.simparts import pot_ohms
from perfboard_studio.simports import Ads1115, Eyes, Ina219, Mcp4725, Mcp23017, Pca9685, Pcf8574
from perfboard_studio.simulation import Simulation

from .test_jobs import Bench, given
from .test_simchip import on, program
from .test_simulation import LOOKUP, R, circuit, codes, part, pins_of, stock


def tell(device: TwoWire, *data: int) -> None:
    device.begin()
    for byte in data:
        device.write(byte)


def ask(device: TwoWire, count: int, *data: int) -> bytes:
    if data:
        tell(device, *data)
    device.begin()
    return bytes(device.read() for _ in range(count))


def seeing(*volts: float, supply: float = 5.0) -> Eyes:
    """What a chip sees with these voltages on the pins it measures."""
    eyes = Eyes(0, 1, tuple(range(2, 2 + len(volts))), 2.0, lambda: None)
    eyes.supply, eyes.volts = supply, list(volts)
    return eyes


def test_a_pcf8574_changes_its_pins_only_when_told_something_new() -> None:
    chip = Pcf8574(0x20)
    tell(chip, 0xFF)
    assert chip.act() is None
    tell(chip, 0x0F)
    assert chip.act() is not None and chip.act() is None


def test_an_mcp23017_keeps_what_its_registers_are_told() -> None:
    chip = Mcp23017(0x20)
    assert ask(chip, 2, 0x00) == b"\xff\xff"
    tell(chip, 0x12, 0x5A, 0xA5)
    # What is written to the pins is in the latch, and the pins themselves are what they are.
    assert ask(chip, 2, 0x14) == b"\x5a\xa5" and ask(chip, 2, 0x12) == b"\0\0"
    # Told not to go on, it goes to and fro between the two halves.
    tell(chip, 0x0A, 0x20)
    assert ask(chip, 4, 0x14) == b"\x5a\xa5\x5a\xa5"
    # Its last register is followed by its first.
    tell(chip, 0x0A, 0x00)
    assert ask(chip, 2, 0x15) == b"\xa5\xff"


@pytest.mark.parametrize(("how", "volts"), [
    (0xC3, 2.0), (0xD3, 0.5), (0x83, 1.5), (0xE5, 2.048), (0xC1, 2.0),
])
def test_an_ads1115_measures_one_pin_or_two_against_each_other(how: int, volts: float) -> None:
    chip = Ads1115(0x48, 16)
    chip.eyes = seeing(2.0, 0.5, 3.0, 0.0)
    assert ask(chip, 2, 0x00) == b"\0\0"
    tell(chip, 0x01, how, 0x83)
    # The bit that says it is done.
    assert ask(chip, 1, 0x01)[0] & 0x80
    full = {0: 6.144, 1: 4.096, 2: 2.048}[how >> 1 & 7]
    code = int.from_bytes(ask(chip, 2, 0x00), signed=True)
    assert code == min(round(volts / full * 32768), 32767)
    # One look is one look: it does not follow until it is asked again.
    chip.eyes.volts[:] = [0.0] * 4
    assert int.from_bytes(ask(chip, 2, 0x00), signed=True) == code


def test_an_ads1015_has_twelve_bits() -> None:
    chip = Ads1115(0x48, 12)
    chip.eyes = seeing(1.2345, 0, 0, 0)
    tell(chip, 0x01, 0xC3, 0x83)
    code = int.from_bytes(ask(chip, 2, 0x00))
    assert code & 15 == 0 and code / 32768 * 4.096 == pytest.approx(1.2345, abs=0.002)


def test_an_ina219_multiplies_by_what_it_was_calibrated_with() -> None:
    chip = Ina219(0x40)
    chip.eyes = seeing(12.05, 12.0)
    assert int.from_bytes(ask(chip, 2, 0x01)) == 5000
    assert int.from_bytes(ask(chip, 2, 0x02)) >> 3 == 3000
    assert ask(chip, 2, 0x04) == b"\0\0"
    # 0.1 ohm and 0.1 mA to the bit, as Adafruit's library sets it.
    tell(chip, 0x05, 0x10, 0x00)
    assert int.from_bytes(ask(chip, 2, 0x04)) == 5000
    assert int.from_bytes(ask(chip, 2, 0x03)) == 3000
    chip.eyes.volts[:] = [12.0, 12.05]
    assert int.from_bytes(ask(chip, 2, 0x04), signed=True) == -5000


def test_an_mcp4725_is_told_two_ways_and_keeps_only_one_of_them() -> None:
    chip = Mcp4725(0x62)
    tell(chip, 0x01, 0x23)
    assert chip.value == 0x123
    tell(chip, 0x60, 0xAB, 0xC0)
    assert ask(chip, 5) == bytes([0xC0, 0xAB, 0xC0, 0x0A, 0xBC])
    tell(chip, 0x40, 0x10, 0x00)
    assert chip.value == 0x100
    chip.forget()
    assert chip.value == 0xABC


def test_a_ds3231_goes_at_once_and_knows_how_warm_it_is() -> None:
    clock = Ds3231(Around(warm=-10.25), goes=True)
    clock.at(3.0)
    assert ask(clock, 2, 0x00) == b"\x03\x00"
    # It says that it has been without power, until the bit is cleared.
    assert ask(clock, 1, 0x0F)[0] & 0x80
    tell(clock, 0x0F, 0x08)
    assert ask(clock, 1, 0x0F) == b"\x08"
    assert ask(clock, 2, 0x11) == bytes([0xF5, 0xC0])
    # And comes round to its seconds after its last register.
    assert ask(clock, 2, 0x12)[1] == 0x03


def test_a_ds3231_goes_from_the_time_it_is_told_the_run_begins() -> None:
    clock = Ds3231(Around(), goes=True, starts=datetime(2026, 12, 31, 23, 59, 58, 700_000))
    assert ask(clock, 7, 0x00) == bytes([0x58, 0x59, 0x23, 4, 0x31, 0x12, 0x26])  # a Thursday
    clock.at(3.0)
    assert ask(clock, 7, 0x00) == bytes([0x01, 0x00, 0x00, 5, 0x01, 0x01, 0x27])
    # It has yet to be set all the same, and what a program sets it to is what counts.
    assert ask(clock, 1, 0x0F)[0] & 0x80
    tell(clock, 0x00, 0x00, 0x30, 0x12)
    assert ask(clock, 3, 0x00) == b"\x00\x30\x12"


def test_a_ready_clock_shows_the_time_the_run_begins_at() -> None:
    bench_ = Bench(given("desk-clock"))
    programs = {ref: chip.program for ref, chip in bench_.run.chips.items()}
    for starts, first, note in ((None, "00:00:00", "clock-goes"),
                                (datetime(2026, 12, 27, 21, 5, 9), "21:05:09", "clock-now")):
        run = Simulation(bench_.run._doc, LOOKUP, window=0.5, programs=programs, starts=starts)
        run.advance(1.5)
        assert run.chips[bench_.chip].take_sent().decode().split()[0] == first
        assert note in {code for _, code in run.notes}


@pytest.mark.parametrize(("value", "ohms"), [
    ("10k", 1e4), ("B10K", 1e4), ("103", 1e4), ("3296W", 0.0), ("3296W-103", 1e4),
    ("3296W-1-502LF", 5e3), ("3296W 50k", 5e4), ("100", 100.0), ("W204", 2e5), ("", None),
])
def test_what_is_printed_on_a_trimmer(value: str, ohms: float | None) -> None:
    assert pot_ohms(value) == (None if ohms is None else pytest.approx(ohms))


# ---------------------------------------------------------------------------
# On a board
# ---------------------------------------------------------------------------


def board(reset: str = "P5V") -> Simulation:
    """GPB0 on GPA0 and P0 on P1, with half the supply on the first input of both ADCs."""
    m, p = pins_of("mcp23017"), pins_of("pcf8574")
    a, s = pins_of("adafruit-ads1115"), pins_of("mcp3008")
    nets = {
        "P5V": f"{on('+5V')} U1.{m['VDD']} U2.{p['VDD']} U2.{p['A0']} U3.{a['VIN']} "
               f"U4.{s['VDD']} U4.{s['VREF']} R1.1",
        "GND": f"{on('GND')} U1.{m['VSS']} U1.{m['A0']} U1.{m['A1']} U1.{m['A2']} "
               f"U2.{p['VSS']} U2.{p['A1']} U2.{p['A2']} U3.{a['GND']} "
               f"U4.{s['DGND']} U4.{s['AGND']} R2.2",
        "SDA": f"{on('A4')} U1.{m['SDA']} U2.{p['SDA']} U3.{a['SDA']}",
        "SCL": f"{on('A5')} U1.{m['SCL']} U2.{p['SCL']} U3.{a['SCL']}",
        "ONE": f"U1.{m['GPB0']} U1.{m['GPA0']}",
        "TWO": f"U2.{p['P0']} U2.{p['P1']}",
        "HALF": f"R1.2 R2.1 U3.{a['A0']} U4.{s['CH0']}",
        "CS": f"{on('D10')} U4.{s['CS/SHDN']}", "MOSI": f"{on('D11')} U4.{s['DIN']}",
        "MISO": f"{on('D12')} U4.{s['DOUT']}", "SCK": f"{on('D13')} U4.{s['CLK']}",
    }
    if reset:
        nets[reset] += f" U1.{m['RESET']}"
    simulation = Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("U1", "mcp23017"), stock("U2", "pcf8574"),
         stock("U3", "adafruit-ads1115"), stock("U4", "mcp3008"), part("R1", "10k", R),
         part("R2", "10k", R)], **nets,
    ), LOOKUP, programs={"A1": program("ports")})
    simulation.advance(0.05)
    return simulation


def test_a_program_reads_back_what_it_did_and_measures_a_divider() -> None:
    simulation = board()
    said = simulation.chips["A1"].take_sent().decode("ascii").split("\n")
    # The pin that is on the output follows it at once, and the rest are pulled up.
    assert said[:4] == ["fe fc", "ff ff", "fe fc", "ff ff"]
    assert int(said[4], 16) / 32768 * 4.096 == pytest.approx(2.5, abs=0.02)
    assert int(said[5], 16) / 1024 * 5 == pytest.approx(2.5, abs=0.02)
    assert not simulation.findings


def test_an_mcp23017_with_its_reset_left_open_answers_nobody() -> None:
    simulation = board(reset="")
    assert simulation.reading("U1").state == "in-reset"
    # Nobody there, so the byte is what the bus rests at.
    assert not simulation.chips["A1"].take_sent().startswith(b"fe")
    assert "floating-input" in codes(simulation)


def test_an_led_from_a_pcf8574_pin_to_ground_hardly_lights() -> None:
    """Its high is a hundred microamps, which is why its LEDs go to the supply."""
    p = pins_of("pcf8574")
    simulation = Simulation(circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", "pcf8574"), part("R1", "330", R),
         part("R2", "330", R)],
        P5V=f"J1.1 U1.{p['VDD']}", GND=f"J1.2 U1.{p['VSS']} R1.2", OUT=f"U1.{p['P0']} R1.1",
    ), LOOKUP)
    simulation.advance(0.05)
    amps = simulation.reading("R1").amps
    assert amps is not None and abs(amps) == pytest.approx(1e-4, rel=0.05)


def test_an_ina219_is_in_the_way_of_what_it_measures() -> None:
    p = pins_of("adafruit-ina219")
    simulation = Simulation(circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", "adafruit-ina219"), part("R1", "50", R)],
        P5V=f"J1.1 U1.{p['VCC']} U1.{p['VIN+']}", GND=f"J1.2 U1.{p['GND']} R1.2",
        LOAD=f"U1.{p['VIN-']} R1.1",
    ), LOOKUP)
    simulation.advance(0.05)
    amps = simulation.reading("R1").amps
    assert amps is not None and abs(amps) == pytest.approx(0.0998, rel=0.01)


def test_a_trimmer_as_the_library_places_it_is_ten_kilohms() -> None:
    p = pins_of("bourns-3296w")
    simulation = Simulation(circuit(
        [stock("J1", "power-header-2", "5V"), stock("RV1", "bourns-3296w")],
        P5V=f"J1.1 RV1.{p.get('1', '1')}", GND=f"J1.2 RV1.{p.get('3', '3')}",
    ), LOOKUP)
    simulation.advance(0.05)
    assert "trimmer-assumed" in simulation.models["RV1"].notes and not simulation.skipped


def test_a_pca9685_starts_asleep_and_changes_its_speed_only_there() -> None:
    chip = Pca9685(0x40, Around())
    assert ask(chip, 1, 0) == b"\x11" and chip.hertz == pytest.approx(197, abs=1)
    tell(chip, 0, 0x20)
    tell(chip, 0xFE, 121)
    assert chip.hertz > 190 and not chip.channels()
    tell(chip, 0, 0x30)
    tell(chip, 0xFE, 121)
    tell(chip, 6 + 4 * 3, 0, 0, 0x33, 0x01)
    assert chip.hertz == pytest.approx(50, abs=0.1) and not chip.channels()
    tell(chip, 0, 0xA0)
    [(number, turned, up)] = chip.channels()
    assert number == 3 and turned == pytest.approx(92.6, abs=0.5) and up == pytest.approx(307 / 4096)
    # All of them at once, full on; and full off beats it.
    tell(chip, 0xFA, 0, 0x10, 0, 0)
    assert chip.channels() == tuple((k, None, 1.0) for k in range(16))
    tell(chip, 0xFD, 0x10)
    assert not chip.channels()


def test_without_being_told_to_go_on_a_pca9685_keeps_writing_one_place() -> None:
    chip = Pca9685(0x40, Around())
    tell(chip, 0, 0)
    tell(chip, 6, 1, 2, 3, 4)
    assert ask(chip, 2, 6) == b"\x04\x04"


def servo_board(**more: str) -> Simulation:
    legs = pins_of("pca9685-servo-driver")
    nets = {"P5V": f"{on('+5V')} J1.{legs['VCC']}", "GND": f"{on('GND')} J1.{legs['GND']}",
            "SDA": f"{on('A4')} J1.{legs['SDA']}", "SCL": f"{on('A5')} J1.{legs['SCL']}"}
    for net, pin in more.items():
        nets[net] = f"{nets.get(net, '')} J1.{legs[pin]}"
    return Simulation(circuit([stock("A1", "arduino-nano"), stock("J1", "pca9685-servo-driver"),
                               part("R1", "10k", R)], **nets),
                      LOOKUP, window=0.1, programs={"A1": program("servos")})


@pytest.mark.parametrize("more", [{}, {"P5V": "V+"}])
def test_a_servo_boards_outputs_are_told_by_number(more: dict[str, str]) -> None:
    simulation = servo_board(**more)
    assert not simulation.skipped and simulation.advance(0.1)
    assert bytes(simulation.chips["A1"].chip.sent) == b"@40 @70 "
    reading = simulation.reading("J1")
    assert reading is not None and reading.state == "running"
    assert [(n, None if a is None else round(a)) for n, a, _ in reading.channels] == [
        (0, 93), (1, 180), (15, None)]
    assert reading.channels[2][2] == 0.5 and not simulation.findings


def test_a_servo_board_is_held_off_by_its_oe_and_wants_power_for_its_servos() -> None:
    simulation = servo_board(P5V="OE")
    simulation.advance(0.1)
    reading = simulation.reading("J1")
    assert reading is not None and reading.state == "off" and not reading.channels
    simulation = servo_board(GND="V+")
    simulation.advance(0.1)
    assert codes(simulation) == {"servos-unpowered"}


@pytest.mark.parametrize(("value", "names"), [("Load", ("OUT", "GND")), ("Load", ("+", "-")), ("OUT", ("+", "-"))])
def test_a_terminal_behind_a_meter_is_where_power_goes_out(value: str, names: tuple[str, str]) -> None:
    """One with + and - on it was a second supply of 5 V, and the 12 V ran into that."""
    p = pins_of("adafruit-ina219")
    out = replace(part("J2", value, "screw-terminal-2"), pin_names=(("1", names[0]), ("2", names[1])))
    simulation = Simulation(circuit(
        [replace(part("J1", "12V in", "screw-terminal-2"), pin_names=(("1", "+"), ("2", "-"))), out,
         stock("J3", "power-header-2", "5V"), stock("U1", "adafruit-ina219")],
        P5V=f"J3.1 U1.{p['VCC']}", GND=f"J1.2 J2.2 J3.2 U1.{p['GND']}",
        IN=f"J1.1 U1.{p['VIN+']}", LOAD=f"U1.{p['VIN-']} J2.1",
    ), LOOKUP)
    simulation.advance(0.05)
    assert {supply.id for supply in simulation.supplies} == {"J1", "J3"} and not simulation.findings
    if value == "Load":
        simulation.set_control("J2", 0.5)
        simulation.advance(0.1)
        assert simulation.reading("J2").amps == pytest.approx(0.5, rel=0.02)
        assert simulation.reading("J2").volts == pytest.approx(12.0 - 0.5 * 0.2, abs=0.02)


def test_a_load_that_nothing_feeds_draws_nothing_and_one_off_the_ground_is_a_plug() -> None:
    simulation = Simulation(circuit(
        [stock("J1", "power-header-2", "5V"), part("R1", "1k", R), part("J2", "LOAD", "screw-terminal-2")],
        P5V="J1.1 R1.1", GND="J1.2 R1.2", A="J2.1", B="J2.2"), LOOKUP)
    simulation.advance(0.05)
    assert "J2" not in simulation.models and not simulation.controls


def _two_dacs(channels: tuple[int, int] = (0, 1), *, turned: bool = False, d2: str = "", rst: str = "") -> Simulation:
    """Two MCP4725 with one address between them behind a TCA9548A, and a program for both."""
    m, d = pins_of("adafruit-tca9548a"), pins_of("adafruit-mcp4725")
    nets = {"V": f"{on('+5V')} U1.{m['VIN']} U2.{d['VDD']} U3.{d['VDD']}",
            "GND": f"{on('GND')} U1.{m['GND']} U2.{d['GND']} U3.{d['GND']}{d2}{rst}",
            "SDA": f"{on('A4')} U1.{m['SDA']}", "SCL": f"{on('A5')} U1.{m['SCL']}",
            "ONE": f"U2.{d['VOUT']} R1.1", "TWO": f"U3.{d['VOUT']} R2.1"}
    nets["GND"] += " R1.2 R2.2"
    for ref, channel in zip(("U2", "U3"), channels, strict=True):
        ends = ("SCL", "SDA") if turned else ("SDA", "SCL")
        for name, end in zip(("SD", "SC"), ends, strict=True):
            nets[f"{name}{channel}"] = f"{nets.get(f'{name}{channel}', f'U1.{m[f'{name}{channel}']}')} {ref}.{d[end]}"
    return Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("U1", "adafruit-tca9548a"), stock("U2", "adafruit-mcp4725"),
         stock("U3", "adafruit-mcp4725"), part("R1", "10k", R), part("R2", "10k", R)], **nets),
        LOOKUP, programs={"A1": program("lanes")})


def _volts(simulation: Simulation, name: str) -> float:
    node = simulation.node_named(name)
    assert node is not None
    return simulation.volts[node.index]


def test_two_of_one_address_are_told_apart_behind_a_multiplexer() -> None:
    simulation = _two_dacs()
    simulation.advance(0.05)
    assert _volts(simulation, "ONE") == pytest.approx(1.0, abs=0.02)
    assert _volts(simulation, "TWO") == pytest.approx(3.0, abs=0.02)
    assert bytes(simulation.chips["A1"].chip.sent).startswith(b"1212")
    assert not simulation.findings and not simulation.skipped


def test_a_program_that_forgets_the_channel_is_told_so() -> None:
    simulation = _two_dacs(d2=f" {on('D2')}")
    simulation.advance(0.1)
    assert codes(simulation) == {"chip-i2c-channel"}
    [finding] = simulation.findings
    assert (finding.ref, finding.pin, finding.numbers) == ("A1", "U2", {"address": 0x62, "limit": 0})


def test_a_multiplexers_channels_are_buses_of_their_own() -> None:
    assert codes(_two_dacs((0, 0))) == {"i2c-same-address"}
    assert codes(_two_dacs(turned=True)) == {"i2c-crossed"}
    # Held in reset it answers to nothing, and neither does what is behind it.
    simulation = _two_dacs(rst=f" U1.{pins_of('adafruit-tca9548a')['RST']}")
    simulation.advance(0.1)
    assert _volts(simulation, "ONE") == pytest.approx(2.5, abs=0.1)
    assert codes(simulation) == {"i2c-held-off"}


def test_a_multiplexer_may_be_behind_another() -> None:
    m, d = pins_of("adafruit-tca9548a"), pins_of("adafruit-mcp4725")
    simulation = Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("U1", "adafruit-tca9548a"), stock("U2", "adafruit-tca9548a"),
         stock("U3", "adafruit-mcp4725")],
        V=f"{on('+5V')} U1.{m['VIN']} U2.{m['VIN']} U2.{m['A0']} U3.{d['VDD']}",
        GND=f"{on('GND')} U1.{m['GND']} U2.{m['GND']} U3.{d['GND']}",
        SDA=f"{on('A4')} U1.{m['SDA']}", SCL=f"{on('A5')} U1.{m['SCL']}",
        SD=f"U1.{m['SD7']} U2.{m['SDA']}", SC=f"U1.{m['SC7']} U2.{m['SCL']}",
        D=f"U2.{m['SD3']} U3.{d['SDA']}", C=f"U2.{m['SC3']} U3.{d['SCL']}",
    ), LOOKUP, programs={"A1": program("blink")})
    simulation.advance(0.01)
    there = dict(simulation._on_two_wire(simulation.chips["A1"]))
    assert there["U3"].behind == (("U1", 7), ("U2", 3)) and there["U2"].device.address == 0x71
    assert there["U1"].awake() and not there["U2"].awake() and not there["U3"].awake()
    tell(there["U2"].device, 1 << 3)
    assert not there["U3"].awake()
    tell(there["U1"].device, 1 << 7)
    assert there["U2"].awake() and there["U3"].awake()


def test_an_mcp23008_is_one_half_of_an_mcp23017() -> None:
    chip = Mcp23017(0x20, 1)
    assert ask(chip, 1, 0x00) == b"\xff"
    tell(chip, 0x09, 0x5A)
    assert ask(chip, 2, 0x09) == b"\0\x5a"
    # Its last register is followed by its first, and told not to go on it stays where it is.
    assert ask(chip, 2, 0x0A) == b"\x5a\xff"
    tell(chip, 0x05, 0x20)
    assert ask(chip, 3, 0x0A) == b"\x5a\x5a\x5a"


def eights(*, reset: bool = True) -> Simulation:
    """GP0 on GP1, half the supply on the ADC's first input and the potentiometer's wiper on its second."""
    m, s, d = pins_of("mcp23008"), pins_of("mcp3208"), pins_of("mcp41010")
    simulation = Simulation(circuit(
        [stock("A1", "arduino-nano"), stock("U1", "mcp23008"), stock("U2", "mcp3208"), stock("U3", "mcp41010"),
         part("R1", "10k", R), part("R2", "10k", R), part("R3", "4.7k", R), part("R4", "4.7k", R)],
        P5V=f"{on('+5V')} U1.{m['VDD']} U2.{s['VDD']} U2.{s['VREF']} U3.{d['VDD']} U3.{d['PA0']} R1.1 R3.1 R4.1"
            + f" U1.{m['RESET']}" * reset,
        GND=f"{on('GND')} U1.{m['VSS']} U1.{m['A0']} U1.{m['A1']} U1.{m['A2']} U2.{s['DGND']} U2.{s['AGND']} "
            f"U3.{d['VSS']} U3.{d['PB0']} R2.2",
        SDA=f"{on('A4')} U1.{m['SDA']} R3.2", SCL=f"{on('A5')} U1.{m['SCL']} R4.2",
        ONE=f"U1.{m['GP0']} U1.{m['GP1']}", HALF=f"R1.2 R2.1 U2.{s['CH0']}", WIPER=f"U3.{d['PW0']} U2.{s['CH1']}",
        CS=f"{on('D10')} U2.{s['CS/SHDN']}", CS2=f"{on('D9')} U3.{d['CS']}",
        MOSI=f"{on('D11')} U2.{s['DIN']} U3.{d['SI']}", MISO=f"{on('D12')} U2.{s['DOUT']}",
        SCK=f"{on('D13')} U2.{s['CLK']} U3.{d['SCK']}",
    ), LOOKUP, programs={"A1": program("eights")})
    simulation.advance(0.05)
    return simulation


def test_a_program_works_the_eight_pins_the_twelve_bits_and_the_potentiometer() -> None:
    simulation = eights()
    assert not simulation.skipped and not simulation.findings
    said = [int(word, 16) for word in simulation.chips["A1"].take_sent().decode("ascii").split()]
    assert said[:4] == [0xFC, 0xFF, 0xFC, 0xFF]
    # Half of 4096, and the wiper in the middle as it wakes, at a quarter, and as high as it goes.
    assert said[4:] == pytest.approx([2048, 2048, 1024, 4080], abs=3)
    assert simulation.reading("U3").volts == pytest.approx(5 * 255 / 256, abs=0.01)


def test_an_mcp23008_with_its_reset_left_open_answers_nobody() -> None:
    simulation = eights(reset=False)
    assert simulation.reading("U1").state == "in-reset" and "floating-input" in codes(simulation)
    assert not simulation.chips["A1"].take_sent().startswith(b"fc")
