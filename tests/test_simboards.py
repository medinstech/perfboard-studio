"""The boards between a chip and something bigger: level shifters, voltage converters, motor
drivers, a load cell's amplifier, microphones and an RS-485 driver."""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from perfboard_studio.model import SchematicPart
from perfboard_studio.simboards import trimmed_volts, weighed_kg
from perfboard_studio.simulation import Simulation
from tests.test_jobs import given
from tests.test_simchip import on, program
from tests.test_simulation import (
    DISC,
    LOOKUP,
    R,
    circuit,
    codes,
    part,
    pins_of,
    rises,
    run,
    stock,
    volts,
)


def joined(ref: str, id_: str, **nets: str) -> dict[str, str]:
    """``nets`` with the named pins of a catalog part on them: ``A="LV1 R1.1"``."""
    names = pins_of(id_)
    return {
        net: " ".join(f"{ref}.{names[pin]}" if "." not in pin else pin for pin in pins.split())
        for net, pins in nets.items()
    }


# -- level shifters -----------------------------------------------------------

_SHIFTERS = {
    "sparkfun-logic-level-converter": ("LV", "HV", "LV1", "HV1", ""),
    "ky-051-level-shifter": ("VCCa", "VCCb", "A1", "B1", " OE"),
}


def shifter(id_: str, *more, swapped: bool = False, **nets) -> Simulation:
    low, high, near, far, enable = _SHIFTERS[id_]
    threes, fives = (high, low) if swapped else (low, high)
    return run(circuit(
        [stock("J1", "power-header-2", "5V"), stock("J2", "power-header-2", "3.3V"),
         stock("U1", id_), part("R9", "1M", R), *more],
        **joined("U1", id_, P5V=f"J1.1 {fives}", P3V3=f"J2.1 {threes}{enable}",
                 GND=f"J1.2 J2.2 GND R9.2 {nets.pop('gnd', '')}", NEAR=f"{near} {nets.pop('near', '')}",
                 FAR=f"{far} R9.1 {nets.pop('far', '')}", **nets),
    ), 0.1)


@pytest.mark.parametrize("id_", _SHIFTERS)
def test_a_level_shifter_says_the_same_on_both_sides_each_at_its_own_voltage(id_: str) -> None:
    resting = shifter(id_)
    assert volts(resting, "NEAR") == pytest.approx(3.3, abs=0.05)
    assert volts(resting, "FAR") == pytest.approx(5.0, abs=0.05)
    # Pulled down at either end, the other goes with it.
    pull = part("R1", "100", R)
    for side in ("near", "far"):
        pulled = shifter(id_, pull, gnd="R1.2", **{side: "R1.1"})
        assert volts(pulled, "NEAR") < 0.4 and volts(pulled, "FAR") < 0.4
    assert not codes(pulled)


def test_a_level_shifter_with_its_supplies_swapped_says_so() -> None:
    assert "shifter-backwards" in codes(shifter("sparkfun-logic-level-converter", swapped=True))


def test_a_level_shifter_whose_enable_is_down_joins_nothing() -> None:
    names = pins_of("ky-051-level-shifter")
    simulation = run(circuit(
        [stock("J1", "power-header-2", "5V"), stock("J2", "power-header-2", "3.3V"),
         stock("U1", "ky-051-level-shifter"), part("R1", "100", R), part("R2", "1M", R)],
        P5V=f"J1.1 U1.{names['VCCb']}", P3V3=f"J2.1 U1.{names['VCCa']}",
        GND=f"J1.2 J2.2 U1.{names['GND']} U1.{names['OE']} R1.2 R2.2",
        FAR=f"U1.{names['B1']} R1.1", NEAR=f"U1.{names['A1']} R2.1",
    ), 0.1)
    assert volts(simulation, "FAR") < 0.1 and volts(simulation, "NEAR") > 3.0
    reading = simulation.reading("U1")
    assert reading is not None and reading.state == "off"


def test_a_display_behind_level_shifters_is_drawn_whole() -> None:
    lcd, near = pins_of("nokia-5110"), pins_of("sparkfun-logic-level-converter")
    wires = [("D13", "CLK"), ("D11", "DIN"), ("D10", "CE"), ("D8", "DC"), ("D9", "RST")]
    nets = {}
    for k, (pin, name) in enumerate(wires):
        chip, channel = f"U{k // 4 + 1}", k % 4 + 1
        nets[f"H{k}"] = f"{on(pin)} {chip}.{near[f'HV{channel}']}"
        nets[f"L{k}"] = f"J1.{lcd[name]} {chip}.{near[f'LV{channel}']}"
    doc = circuit(
        [stock("A1", "arduino-nano"), stock("J1", "nokia-5110"),
         *(stock(f"U{k}", "sparkfun-logic-level-converter") for k in (1, 2))],
        P5V=f"{on('+5V')} U1.{near['HV']} U2.{near['HV']}",
        P3V3=f"{on('3V3')} J1.{lcd['VCC']} U1.{near['LV']} U2.{near['LV']}",
        GND=f"{on('GND', 'D2')} J1.{lcd['GND']} U1.{near['GND']} U2.{near['GND']}", **nets,
    )
    simulation = Simulation(doc, LOOKUP, window=0.01, programs={"A1": program("draw")})
    assert simulation.advance(0.02)
    assert simulation.models["J1"].spi.ear.direct and simulation.chips["A1"].chip.on_byte
    assert [at for at, byte in enumerate(simulation.screen("J1").pages) if byte] == [168, 169, 170]


# -- voltage converters -------------------------------------------------------


def converter(id_: str, supply: str, load: str = "100") -> Simulation:
    names = pins_of(id_)
    first = "VIN+" in names
    source, back, out, common = (
        ("VIN+", "VIN-", "VOUT+", "VOUT-") if first else ("IN+", "IN-", "OUT+", "OUT-"))
    return run(circuit(
        [stock("J1", "power-header-2", supply), stock("U1", id_), part("R1", load, R)],
        **joined("U1", id_, V=f"J1.1 {source}", GND=f"J1.2 {back}", OUT=f"{out} R1.1",
                 RET=f"{common} R1.2"),
    ), 0.2, window=0.1)


@pytest.mark.parametrize(("id_", "supply", "out"), [
    ("mt3608-boost", "3.7V", 5.0), ("xl6009-boost", "5V", 12.0), ("lm2596-module", "12V", 5.0),
])
def test_a_converter_gives_what_its_trimmer_is_set_to_and_takes_the_power_for_it(
    id_: str, supply: str, out: float
) -> None:
    simulation = converter(id_, supply)
    assert volts(simulation, "OUT") == pytest.approx(out, rel=0.03)
    given = volts(simulation, "OUT") ** 2 / 100
    taken = volts(simulation, "V") * simulation.supply_amps(simulation.supplies[0].id)
    assert given < taken < given / 0.8 + 0.1
    [control] = [c for c in simulation.controls if c.kind == "output"]
    assert trimmed_volts(control.value) == pytest.approx(out)
    simulation.set_control(control.key, control.value + 0.1)
    assert simulation.advance(0.4)
    assert volts(simulation, "OUT") == pytest.approx(trimmed_volts(control.value), rel=0.03)
    assert not codes(simulation) - {"over-power"}


def test_a_converter_says_what_it_cannot_do() -> None:
    assert "only-raises" in codes(converter("mt3608-boost", "9V"))
    assert volts(converter("mt3608-boost", "9V"), "OUT") == pytest.approx(8.6, abs=0.2)
    assert "regulator-set-high" in codes(converter("lm2596-module", "5V"))
    assert "regulator-limit" in codes(converter("mt3608-boost", "3.7V", "1"))
    assert "over-voltage" in codes(converter("mt3608-boost", "30V"))


# -- motor drivers ------------------------------------------------------------


def stepped(id_: str, more: str = "", supply: str = "12V", awake: bool = True) -> Simulation:
    names = pins_of(id_)
    a4988 = id_ == "pololu-a4988"
    coil = ("1A", "1B") if a4988 else ("A1", "A2")
    awake_pins = ("RESET SLEEP" if a4988 else "RST SLP") if awake else ""
    logic = f"VDD {awake_pins}" if a4988 else awake_pins
    grounds = " ".join(f"U1.{number}" for number, name in stock("U1", id_).pin_names if name == "GND")
    nets = joined("U1", id_, STEP=f"{on('D2')} STEP", DIR=f"{on('D3')} DIR", VMOT="J1.1 VMOT",
                  C1=f"{coil[0]} R1.1", C2=f"{coil[1]} R1.2",
                  P5V=f"{on('+5V')} {logic} {more}".strip())
    doc = circuit(
        [stock("A1", "arduino-nano"), stock("J1", "power-header-2", supply), stock("U1", id_),
         part("R1", "4", R)],
        GND=f"{on('GND', 'D5')} J1.2 {grounds}", **nets,
    )
    simulation = Simulation(doc, LOOKUP, window=0.05, programs={"A1": program("boards")})
    assert simulation.advance(0.02)
    assert names
    return simulation


@pytest.mark.parametrize(("id_", "more", "turned"), [
    ("pololu-a4988", "", 6 * 1.8), ("pololu-a4988", "MS1", 6 * 0.9),
    ("pololu-a4988", "MS1 MS2 MS3", 6 * 1.8 / 16),
    ("pololu-drv8825", "", 6 * 1.8), ("pololu-drv8825", "M2", 6 * 1.8 / 16),
    ("pololu-drv8825", "M0 M2", 6 * 1.8 / 32),
])
def test_a_stepper_driver_counts_steps_forth_and_back(id_: str, more: str, turned: float) -> None:
    simulation = stepped(id_, more)
    reading = simulation.reading("U1")
    assert reading is not None and reading.state == ""
    assert reading.turned == pytest.approx(turned)
    assert not codes(simulation) - {"over-power"}


def test_a_steppers_coil_gets_its_share_of_the_current() -> None:
    # Two whole steps short of a full turn of the field: six steps are 540 degrees of it.
    simulation = stepped("pololu-a4988")
    amps = (volts(simulation, "C1") - volts(simulation, "C2")) / 4
    assert amps == pytest.approx(-0.707, rel=0.05)


@pytest.mark.parametrize("id_", ["pololu-a4988", "pololu-drv8825"])
def test_a_stepper_driver_left_in_reset_says_so(id_: str) -> None:
    simulation = stepped(id_, awake=False)
    reading = simulation.reading("U1")
    assert reading is not None and reading.state == "off" and reading.turned == 0
    assert "steps-lost" in codes(simulation)


def test_a_stepper_driver_wants_enough_for_its_motor() -> None:
    simulation = stepped("pololu-a4988", supply="5V")
    assert "motor-supply-low" in codes(simulation)
    reading = simulation.reading("U1")
    assert reading is not None and reading.state == "unpowered"


@pytest.mark.parametrize(("up", "turned", "code"), [
    ("", 6 * 1.8 / 8, set()), ("MS1", 6 * 1.8 / 32, set()), ("MS2", 6 * 1.8 / 64, set()),
    ("MS1 MS2", 6 * 1.8 / 16, set()), ("EN", 0.0, {"steps-while-off"}),
])
def test_a_tmc2209_counts_the_steps_of_a_motor_on_its_own_terminal(
    up: str, turned: float, code: set[str],
) -> None:
    nets = joined("J1", "adafruit-tmc2209", STEP=f"{on('D2')} STEP", DIR=f"{on('D3')} DIR",
                  P5V=f"{on('+5V')} VDD {up}".strip(), GND=f"{on('GND', 'D5')} GND")
    simulation = Simulation(
        circuit([stock("A1", "arduino-nano"), stock("J1", "adafruit-tmc2209")], **nets),
        LOOKUP, window=0.05, programs={"A1": program("boards")})
    assert simulation.advance(0.02)
    reading = simulation.reading("J1")
    assert reading.turned == pytest.approx(turned) and reading.state == ("off" if code else "")
    assert codes(simulation) == code and ("J1", "stepper-elsewhere") in simulation.notes


def bridge(first: bool, second: bool) -> Simulation:
    levels = {"P5V": "J2.1", "GND": "J1.2 J2.2 GND"}
    for pin, high in (("AIN1", first), ("AIN2", second)):
        levels["P5V" if high else "GND"] += f" {pin}"
    return run(circuit(
        [stock("J1", "power-header-2", "6V"), stock("J2", "power-header-2", "5V"),
         stock("U1", "pololu-drv8833"), part("R1", "10", R)],
        **joined("U1", "pololu-drv8833", V="J1.1 VIN", O1="AOUT1 R1.1", O2="AOUT2 R1.2", **levels),
    ), 0.05, window=0.05)


@pytest.mark.parametrize(("first", "second", "across", "state"), [
    (True, False, 5.8, "forwards"), (False, True, -5.8, "backwards"),
    (True, True, 0.0, "braking"), (False, False, 0.0, "off"),
])
def test_an_h_bridge_turns_its_motor_either_way_or_holds_it(
    first: bool, second: bool, across: float, state: str
) -> None:
    simulation = bridge(first, second)
    assert volts(simulation, "O1") - volts(simulation, "O2") == pytest.approx(across, abs=0.15)
    reading = simulation.reading("U1")
    assert reading is not None and reading.state == state
    assert not codes(simulation) - {"over-power", "battery-open"}


def two_supplies(*up: str, motor: str = "6V") -> Simulation:
    levels = {"P5V": "J2.1 VCC", "GND": "J1.2 J2.2 GND"}
    for pin in ("STBY", "AIN1", "AIN2", "PWMA"):
        if pin in up:
            levels["P5V"] += f" {pin}"
        elif pin != "STBY":
            levels["GND"] += f" {pin}"
    return run(circuit(
        [stock("J1", "power-header-2", motor), stock("J2", "power-header-2", "5V"),
         stock("U1", "sparkfun-tb6612fng"), part("R1", "10", R)],
        **joined("U1", "sparkfun-tb6612fng", V="J1.1 VM", O1="A01 R1.1", O2="A02 R1.2", **levels),
    ), 0.05, window=0.05)


@pytest.mark.parametrize(("up", "across", "state"), [
    (("STBY", "AIN1", "PWMA"), 5.7, "forwards"), (("STBY", "AIN2", "PWMA"), -5.7, "backwards"),
    (("STBY", "AIN1", "AIN2", "PWMA"), 0.0, "braking"), (("STBY", "AIN1"), 0.0, "braking"),
    (("STBY", "PWMA"), 0.0, "off"),
    # Nobody holds STBY up, and the chip's own resistor holds it down.
    (("AIN1", "PWMA"), 0.0, "off"),
])
def test_a_tb6612_follows_its_datasheets_table(
    up: tuple[str, ...], across: float, state: str
) -> None:
    simulation = two_supplies(*up)
    assert volts(simulation, "O1") - volts(simulation, "O2") == pytest.approx(across, abs=0.15)
    reading = simulation.reading("U1")
    assert reading is not None and reading.state == state
    asleep = {"motor-asleep"} if "STBY" not in up else set()
    assert codes(simulation) - {"over-power", "battery-open"} == asleep


def test_a_tb6612_wants_enough_for_its_motor() -> None:
    assert "motor-supply-low" in codes(two_supplies("STBY", "AIN1", "PWMA", motor="2V"))
    assert "motor-supply-low" not in codes(two_supplies("STBY", "AIN1", "PWMA", motor="3.7V"))


def test_a_driver_whose_motor_has_no_pins_says_which_way() -> None:
    simulation = run(circuit(
        [stock("J1", "power-header-2", "12V"), stock("J2", "power-header-2", "5V"),
         stock("U1", "adafruit-drv8871")],
        **joined("U1", "adafruit-drv8871", V="J1.1 VM", GND="J1.2 J2.2 GND IN1", P5V="J2.1 IN2"),
    ), 0.05)
    reading = simulation.reading("U1")
    assert reading is not None and reading.state == "backwards"
    assert ("U1", "motor-on-its-terminal") in simulation.notes


# -- a load cell --------------------------------------------------------------


def weighing() -> Simulation:
    doc = circuit(
        [stock("A1", "arduino-nano"), stock("U1", "sparkfun-hx711")],
        **joined("U1", "sparkfun-hx711", P5V=f"{on('+5V')} VCC VDD", GND=f"{on('GND')} GND",
                 SCK=f"{on('D4')} SCK", DAT=f"{on('D5')} DAT"),
    )
    return Simulation(doc, LOOKUP, window=0.5, programs={"A1": program("boards")})


def test_a_program_reads_the_weight_that_is_set() -> None:
    simulation = weighing()
    [control] = [c for c in simulation.controls if c.kind == "weight"]
    readings = []
    for value in (0.0, 0.2, 1.0):
        simulation.set_control(control.key, value)
        assert simulation.advance(simulation.time + 0.45)
        sent = simulation.chips["A1"].take_sent()
        assert len(sent) % 3 == 0 and 9 <= len(sent) <= 15  # ten times a second
        readings.append(int.from_bytes(sent[-3:], "big"))
    assert readings == [0, round(0.2 * 0.256 * 2**23), round(0.256 * 2**23)]
    assert weighed_kg(0.2) == pytest.approx(1.0)
    assert not codes(simulation)


# -- microphones --------------------------------------------------------------


@pytest.mark.parametrize(("id_", "plus", "rest", "swing"), [
    ("adafruit-max4466", "VCC", 2.5, 1.5), ("adafruit-max9814", "VDD", 1.23, 1.0),
])
def test_a_microphone_swings_about_its_middle_as_loud_as_it_is_set(
    id_: str, plus: str, rest: float, swing: float
) -> None:
    simulation = Simulation(circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", id_), part("C1", "1nF", DISC)],
        **joined("U1", id_, P5V=f"J1.1 {plus}", GND="J1.2 GND C1.2", OUT="OUT C1.1"),
    ), LOOKUP, window=0.02)
    assert simulation.advance(0.05)
    assert volts(simulation, "OUT") == pytest.approx(rest, abs=0.03)
    simulation.set_control("U1", 1.0)
    assert simulation.advance(0.1)
    node = simulation.node_named("OUT")
    assert node is not None
    heard = [v[node.index] for t, v in simulation.trace if t > 0.08]
    assert max(heard) == pytest.approx(rest + swing, abs=0.06)
    assert min(heard) == pytest.approx(rest - swing, abs=0.06)
    assert 3 <= len(rises(simulation, "OUT", rest)) <= 5  # 200 Hz over what is still kept
    # Shown over seconds, a step was two whole waves long and its line lay flat.
    simulation.set_window(5.0)
    assert simulation.advance(0.3)
    heard = [v[node.index] for t, v in simulation.trace if t > 0.2]
    assert max(heard) - min(heard) == pytest.approx(2 * swing, abs=0.12)


# -- RS-485 and a quick optocoupler -------------------------------------------


CELL_AND_CHARGER = [
    stock("BT1", "battery-18650-holder"), stock("U1", "tp4056-module"),
]


def fed_by_a_cell(ohms: str, *, usb: bool = False, short: bool = False) -> Simulation:
    legs, cell = pins_of("tp4056-module"), pins_of("battery-18650-holder")
    ends = list(cell.values())
    plus = cell.get("+", ends[0])
    minus = cell.get("-", ends[1])
    parts = [*CELL_AND_CHARGER, part("R1", ohms, R)]
    nets = {
        "CELLP": f"BT1.{plus} U1.{legs['B+']}", "CELLN": f"BT1.{minus} U1.{legs['B-']}",
        "OUT": f"U1.{legs['OUT+']} R1.1{' SW1.1' if short else ''}",
        "GND": f"U1.{legs['OUT-']} U1.{legs['IN-']} R1.2{' J1.2' if usb else ''}{' SW1.2' if short else ''}",
    }
    if short:
        parts.append(stock("SW1", "tact-6x6"))
    if usb:
        parts.append(stock("J1", "power-header-2", "5V"))
        nets["VIN"] = f"J1.1 U1.{legs['IN+']}"
    return Simulation(circuit(parts, **nets), LOOKUP, window=0.2)


def test_a_cell_feeds_its_circuit_through_its_charger() -> None:
    simulation = fed_by_a_cell("100")
    assert simulation.advance(0.3)
    assert volts(simulation, "OUT") - volts(simulation, "GND") == pytest.approx(3.7, abs=0.1)
    assert simulation.reading("U1").amps == pytest.approx(0.037, abs=0.003)
    assert not simulation.findings


@pytest.mark.parametrize("cell_first", [True, False])
def test_the_circuits_ground_is_measured_from_and_not_the_cells_own_minus(cell_first: bool) -> None:
    legs = pins_of("tp4056-module")
    nets = [("CELL-", f"BT1.2 U1.{legs['B-']}"), ("GND", f"U1.{legs['OUT-']} D1.2"),
            ("CELL+", f"BT1.1 U1.{legs['B+']}"), ("OUT+", f"U1.{legs['OUT+']} R1.1"),
            ("K", "R1.2 D1.1")]
    if not cell_first:
        nets.reverse()
    doc = circuit([*CELL_AND_CHARGER, part("R1", "330", R), stock("D1", "led-5mm")], **dict(nets))
    doc = replace(doc, nets=tuple(
        replace(net, net_class="ground") if net.name in ("CELL-", "GND") else net for net in doc.nets))
    simulation = Simulation(doc, LOOKUP, window=0.2)
    assert simulation.advance(0.3)
    assert volts(simulation, "GND") == 0.0 and volts(simulation, "OUT+") == pytest.approx(3.7, abs=0.05)
    assert simulation.reading("D1").state == "lit" and not simulation.findings


def test_an_empty_cell_is_cut_off_and_a_charger_brings_it_back() -> None:
    flat = fed_by_a_cell("100")
    flat.set_supply("BT1", volts=2.2)
    assert flat.advance(0.3)
    assert volts(flat, "OUT") - volts(flat, "GND") < 0.1
    assert "cell-cut-off" in codes(flat) and flat.reading("U1").state == "off"
    charged = fed_by_a_cell("100", usb=True)
    assert charged.advance(0.3)
    assert charged.reading("U1").state == "charging"
    # A cell that is not full takes all the charger gives, and is lifted by its own resistance.
    assert 3.75 < volts(charged, "OUT") - volts(charged, "GND") < 3.95
    charged.set_supply("BT1", volts=4.15)
    assert charged.advance(0.6)
    assert volts(charged, "OUT") - volts(charged, "GND") == pytest.approx(4.2, abs=0.05)
    assert not charged.findings


def test_a_short_behind_the_charger_is_cut_off_until_it_is_gone() -> None:
    simulation = fed_by_a_cell("100", short=True)
    assert simulation.advance(0.1)
    simulation.set_control("SW1", 1.0)
    assert simulation.advance(0.3)
    assert simulation.reading("U1").state == "off" and "cell-cut-off" in codes(simulation)
    simulation.set_control("SW1", 0.0)
    assert simulation.advance(0.5)
    assert simulation.reading("U1").state == "off", "the load itself still holds it"


@pytest.mark.parametrize("says", [True, False])
def test_what_one_rs485_driver_says_the_other_hears(says: bool) -> None:
    one, two = pins_of("max485"), pins_of("max485-module")
    levels = {"P5V": "J1.1", "GND": "J1.2"}
    levels["P5V"] += f" U1.{one['VCC']} U1.{one['DE']} J2.{two['VCC']} U1.{one['RE']}"
    levels["GND"] += f" U1.{one['GND']} J2.{two['GND']} J2.{two['DE']} J2.{two['RE']} J2.{two['DI']}"
    levels["P5V" if says else "GND"] += f" U1.{one['DI']}"
    simulation = run(circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", "max485"), stock("J2", "max485-module"),
         part("R1", "120", R), part("R2", "10k", R)],
        LA=f"U1.{one['A']} J2.{two['A']} R1.1", LB=f"U1.{one['B']} J2.{two['B']} R1.2",
        HEARD=f"J2.{two['RO']} R2.1", GND=levels["GND"] + " R2.2", P5V=levels["P5V"],
    ), 0.05, window=0.05)
    across = volts(simulation, "LA") - volts(simulation, "LB")
    assert (across if says else -across) > 1.5
    assert volts(simulation, "HEARD") == pytest.approx(5.0 if says else 0.0, abs=0.2)


@pytest.mark.parametrize(("ohms", "low"), [("330", True), ("2.2k", False)])
def test_a_quick_optocoupler_pulls_down_from_five_milliamps(ohms: str, low: bool) -> None:
    simulation = run(circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", "6n137"), part("R1", ohms, R),
         part("R2", "1k", R)],
        **joined("U1", "6n137", P5V="J1.1 VCC R1.1 R2.1", LED="R1.2 A", OUT="VO R2.2",
                 GND="J1.2 GND K"),
    ), 0.05, window=0.05)
    assert (volts(simulation, "OUT") < 0.6) == low
    assert low or volts(simulation, "OUT") > 4.8


# -- the counter that keeps its own time --------------------------------------


def test_a_4060_keeps_its_own_time_and_halves_it() -> None:
    # About 1 / (2.2 R C): 455 Hz, and Q4 a sixteenth of it.
    simulation = run(circuit(
        [stock("J1", "power-header-2", "9V"), stock("U1", "cd4060"), part("R1", "10k", R),
         part("R2", "100k", R), part("C1", "100nF", DISC)],
        **joined("U1", "cd4060", P9V="J1.1 VDD", GND="J1.2 VSS RESET", RT="~PHO R1.1",
                 CT="PHO C1.1", MID="R1.2 C1.2 R2.1", IN="PHI R2.2", Q4="Q4", Q5="Q5"),
    ), 0.6, window=0.6)
    node = simulation.node_named("RT")
    assert node is not None
    beats = len(rises(simulation, "RT", 4.5))
    assert beats / 0.6 == pytest.approx(455, rel=0.15)
    model = simulation.models["U1"]
    count = model.elements[0].state[2][1]
    assert abs(count - beats) <= 1


# -- drivers whose motors are on their own terminals ----------------------


def geared(*low: str) -> Simulation:
    pins = pins_of("arduino-nano")
    nets = joined("J1", "uln2003-board", P5V=f"{on('+5V')} +", GND=f"{on('GND', *low)} -",
                  **{f"I{k}": f"A1.{pins[f'D{7 + k}']} IN{k}" for k in range(1, 5)})
    doc = circuit([stock("A1", "arduino-nano"), stock("J1", "uln2003-board")], **nets)
    return Simulation(doc, LOOKUP, window=0.1, programs={"A1": program("coils")})


def test_a_geared_stepper_turns_as_far_as_it_is_stepped_and_back() -> None:
    simulation = geared()
    simulation.advance(0.335)
    there = simulation.reading("J1")
    assert there is not None and there.turned is not None
    assert abs(there.turned) == pytest.approx(22.5, abs=0.2) and there.state == "off"
    simulation.advance(0.359)
    # Two coils of 50 ohms on what the driver leaves of 5 V.
    assert simulation.reading("J1").amps == pytest.approx(0.164, abs=0.01)
    simulation.advance(0.55)
    assert abs(simulation.reading("J1").turned) == pytest.approx(11.25, abs=0.2)
    assert not simulation.findings and ("J1", "geared-stepper") in simulation.notes


@pytest.mark.parametrize(("low", "code"), [("D2", "coils-out-of-order"), ("D3", "steps-too-fast")])
def test_a_geared_stepper_that_only_shakes_says_why(low: str, code: str) -> None:
    simulation = geared(low)
    simulation.advance(0.2)
    assert codes(simulation) == {code}
    assert abs(simulation.reading("J1").turned) < 1.0


@pytest.mark.parametrize(("up", "state"), [
    ("ENA IN1 ENB IN3", "forwards"), ("ENA IN2 ENB IN4", "backwards"), ("ENA IN1 ENB IN4", "turning"),
    ("IN1 IN3", "off"), ("ENA ENB IN1 IN2 IN3 IN4", "braking"),
])
def test_an_l298n_board_says_which_way_it_is_told_to_turn(up: str, state: str) -> None:
    down = " ".join({"ENA", "ENB", "IN1", "IN2", "IN3", "IN4"} - set(up.split()))
    simulation = run(circuit(
        [stock("J2", "power-header-2", "5V"), stock("J1", "l298n-board"), part("R1", "1k", R)],
        **joined("J1", "l298n-board", P5V=f"J2.1 R1.1 {up}", GND=f"J2.2 R1.2 {down}"),
    ), 0.05)
    # Every pin on one net is a part with both its ends joined, which is said too.
    assert simulation.reading("J1").state == state and codes(simulation) <= {"part-bypassed"}


def test_an_l298n_board_left_on_its_jumpers_turns() -> None:
    simulation = run(circuit(
        [stock("J2", "power-header-2", "5V"), stock("J1", "l298n-board")],
        **joined("J1", "l298n-board", P5V="J2.1 IN1", GND="J2.2 IN2"),
    ), 0.05)
    assert simulation.reading("J1").state == "forwards"


@pytest.mark.parametrize(("up", "down", "state"), [
    ("1A", "2A", "forwards"), ("2A", "1A", "backwards"), ("", "1A 2A", "off"),
])
def test_an_l293d_says_which_way_the_motor_between_its_outputs_turns(
    up: str, down: str, state: str
) -> None:
    simulation = run(circuit(
        [stock("J1", "power-header-2", "9V"), stock("J2", "power-header-2", "5V"),
         stock("U1", "l293d"), part("R1", "33", R)],
        **joined("U1", "l293d", V="J1.1 VCC2", P5V=f"J2.1 VCC1 EN12 {up}",
                 GND=f"J1.2 J2.2 GND 3A 4A EN34 {down}", O1="1Y R1.1", O2="2Y R1.2"),
    ), 0.05)
    assert simulation.reading("U1").state == state


@pytest.mark.parametrize("id_", ["adafruit-rfm9x-lora"])
def test_a_module_on_a_cable_with_no_model_is_listed_as_left_out(id_: str) -> None:
    names = pins_of(id_)
    simulation = Simulation(circuit(
        [stock("J2", "power-header-2", "5V"), stock("J1", id_)],
        P5V=f"J2.1 J1.{names['VIN']}", GND=f"J2.2 J1.{names['GND']}"), LOOKUP, window=0.1)
    assert [(s.ref, s.reason) for s in simulation.skipped] == [("J1", "plugged-in")]


@pytest.mark.parametrize("driver", ["pololu-drv8833", "sparkfun-tb6612fng"])
def test_a_motor_may_start_from_a_driver_but_not_be_held_still(driver: str) -> None:
    """A start is over what the driver gives for long, and lasts a tenth of a second."""
    if driver == "pololu-drv8833":
        levels = {"V": "BT1.1 VIN AIN1", "GND": "BT1.2 GND AIN2", "O1": "AOUT1 M1.1", "O2": "AOUT2 M1.2"}
    else:
        levels = {"V": "BT1.1 VM VCC STBY PWMA AIN1", "GND": "BT1.2 GND AIN2", "O1": "A01 M1.1",
                  "O2": "A02 M1.2"}
    simulation = Simulation(circuit(
        [stock("BT1", "battery-lipo"), stock("U1", driver), part("M1", "DC motor", "wire-2")],
        **joined("U1", driver, **levels)), LOOKUP, window=0.5)
    simulation.advance(1.0)
    assert simulation.reading("M1").state == "turning" and not simulation.findings
    simulation.set_control("M1", 1.0)
    simulation.advance(1.2)
    assert not simulation.findings
    simulation.advance(2.0)
    [held] = simulation.findings
    assert (held.code, held.ref) == ("over-current", "U1") and set(held.numbers) == {"amps", "limit"}


def test_the_plug_of_a_steppers_motor_is_not_left_out() -> None:
    """The driver is modelled with the motor on it, so nothing is missing where it plugs in."""
    simulation = Simulation(given("stepper-a4988").document, LOOKUP)
    assert "J1" not in {entry.ref for entry in simulation.skipped}
    assert not any(node.uncertain for node in simulation.nodes if node.name.startswith("MOTOR"))


# -- a microphone's capsule ------------------------------------------------


def _hearing(**more: str) -> tuple[list[SchematicPart], dict[str, str]]:
    return (
        [stock("J1", "power-header-2", "5V"), stock("MK1", "electret-mic-9mm"), part("R1", "10k", R)],
        {"P5V": "J1.1 R1.1", "MIC": "R1.2 MK1.1", "GND": "J1.2 MK1.2", **more})


def _swing(simulation: Simulation, name: str) -> float:
    node = simulation.node_named(name)
    assert node is not None
    seen = [v[node.index] for _, v in simulation.trace]
    return max(seen) - min(seen)


def test_a_capsule_rests_in_the_middle_and_moves_with_what_it_hears() -> None:
    parts, nets = _hearing()
    simulation = run(circuit(parts, **nets), 0.1, window=0.05)
    assert volts(simulation, "MIC") == pytest.approx(2.5, abs=0.1) and _swing(simulation, "MIC") < 1e-3
    assert simulation.reading("MK1").state == "silent" and not simulation.findings
    # 44 dB under a volt with 2.2 kilohms is 6.3 mV for a pascal, and 10 kilohms make 28.7 of it.
    simulation.set_control("MK1", 0.5)
    assert simulation.advance(0.3)
    assert _swing(simulation, "MIC") == pytest.approx(2 * 0.0287, rel=0.08)
    simulation.set_control("MK1", 0.0)
    simulation.set_control("MK1 clap", 1.0)
    assert simulation.advance(0.33)
    assert _swing(simulation, "MIC") > 0.4
    simulation.set_control("MK1 clap", 0.0)
    assert simulation.advance(0.6)
    assert _swing(simulation, "MIC") < 1e-3 and simulation.reading("MK1").state == "silent"
    # And the steps are long again.
    assert simulation._solver.max_step == pytest.approx(simulation.window / 500)


def test_a_clap_lights_an_led_for_a_moment() -> None:
    """The first circuit people make with one: a transistor held near where it starts to conduct, and
    another it lets go."""
    q = pins_of("bc547")
    parts, nets = _hearing(IN=f"C1.2 R2.2 Q1.{q['B']}", MID=f"Q1.{q['C']} R3.1 Q2.{q['B']}", LED="R4.2 D1.1",
                           LOW=f"D1.2 Q2.{q['C']}")
    parts += [part("C1", "100nF", DISC), part("R2", "1M", R), part("R3", "10k", R), part("R4", "330", R),
              stock("Q1", "bc547"), stock("Q2", "bc547"), stock("D1", "led-5mm", "red")]
    nets["P5V"] += " R2.1 R3.2 R4.1"
    nets["MIC"] += " C1.1"
    nets["GND"] += f" Q1.{q['E']} Q2.{q['E']}"
    simulation = run(circuit(parts, **nets), 0.5, window=0.1)
    before = simulation.reading("D1").amps
    simulation.set_control("MK1 clap", 1.0)
    assert simulation.advance(0.52)
    lamp = simulation.models["D1"].elements[0]
    assert max(lamp.currents(v)[0] for _, v in simulation.trace) > (before or 0.0) + 2e-3


def test_a_capsule_the_wrong_way_round_is_told() -> None:
    parts, nets = _hearing(MIC="R1.2 MK1.2", GND="J1.2 MK1.1")
    assert "supply-reversed" in codes(run(circuit(parts, **nets), 0.1))
