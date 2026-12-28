"""What is too high for a 3.3 V controller: said, mended, and never made by one click."""

from __future__ import annotations

import pytest

from perfboard_studio.catalog import CATALOG
from perfboard_studio.command import CommandBus
from perfboard_studio.commands import AddNetPayload, AddPartPayload, ConnectPinsPayload
from perfboard_studio.erc import run_erc
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.i2caddress import (
    _ANSWERS,
    SHIFTERS,
    answering,
    holds_its_wires_up,
    lines_of,
    other_side,
)
from perfboard_studio.jobs import find_job
from perfboard_studio.leadwiring import GIVERS
from perfboard_studio.model import NetNode
from perfboard_studio.powerup import bus_choices
from perfboard_studio.quickfix import QuickFix, suggest_quick_fixes
from perfboard_studio.siglevel import (
    RISES,
    SAFE,
    TAKES_3V3,
    fits,
    held_too_high,
    supply_volts,
    too_high,
)
from perfboard_studio.signalpin import _SIGNALS, signal_choices, weak_gates
from perfboard_studio.simulation import Simulation
from perfboard_studio.standin import job_program
from perfboard_studio.system import circuit_parts
from perfboard_studio.ui.engine_text import say_finding

from .test_jobs import given
from .test_powerup import LOOKUP, bench, choices, nets, power

LOW = [chip for chip, giver in GIVERS.items() if giver.volts == "+3V3"]


def pin(ref: str, part: str, name: str) -> NetNode:
    known = next(one for one in CATALOG if one.id == part)
    return NetNode(ref, next(number for number, called in known.pin_names if called == name))


def straight(part: str, output: str, supply: str = "5V", chip: str = "esp32-devkitc", at: str = "IO32") -> CommandBus:
    """``part`` on ``supply``, and its output on the controller as a drawing for an Uno has it."""
    bus = bench(("U1", chip), ("J1", part))
    power(bus, "J1", supply)
    assert bus.dispatch("net.add", AddNetPayload(
        name="OUT", net_class="signal", nodes=(pin("U1", chip, at), pin("J1", part, output)))).ok
    return bus


def told(bus: CommandBus) -> list[str]:
    return [found.message for found in run_erc(bus.document, LOOKUP) if found.rule == "signal-too-high"]


def fix(bus: CommandBus) -> QuickFix:
    (one,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="signal-too-high", refs=("J1", "U1"))
    return one


def test_every_part_named_is_in_the_library_with_that_pin() -> None:
    known = {part.id: {name.upper() for _, name in part.pin_names} for part in CATALOG}
    assert known.keys() >= SAFE
    assert all(set(names) <= known[id_] for id_, names in RISES.items())
    assert not SAFE & RISES.keys()


def test_an_echo_of_5_v_is_brought_down_by_two_resistors() -> None:
    bus = straight("hc-sr04", "ECHO")
    assert told(bus) == [
        "J1 pin 3 (ECHO) goes up to the 5 V it runs on, and IO32 of U1 takes 3.3 V. That can damage the controller."]
    before = bus.document
    one = fix(bus)
    assert one.label_key == "Add Two Resistors"
    assert bus.dispatch(one.command_type, one.payload).ok
    assert told(bus) == []
    assert nets(bus)["OUT"] == {"U1.13", "R1.2", "R2.1"}
    assert nets(bus)["J1_ECHO_5V"] == {"J1.3", "R1.1"}
    assert "R2.2" in nets(bus)["GND"]
    assert {p.ref: p.value for p in circuit_parts(bus.document) if p.ref[0] == "R"} == {"R1": "1k", "R2": "2k"}
    bus.undo()
    assert bus.document == before


@pytest.mark.parametrize(("part", "output"), [
    ("ttp223-touch", "SIG"), ("ky-023-joystick", "VRx"), ("ss49e", "VOUT"), ("adafruit-max4466", "OUT")])
def test_what_runs_on_3v3_is_moved_to_it(part: str, output: str) -> None:
    bus = straight(part, output)
    assert len(told(bus)) == 1
    one = fix(bus)
    assert one.label_key == "Power It from 3.3 V"
    assert bus.dispatch(one.command_type, one.payload).ok
    assert told(bus) == []
    # The 5 V net had nothing else on it, so it is not left behind with one pin.
    assert "5V" not in nets(bus) and any(node.startswith("J1.") for node in nets(bus)["3V3"])
    assert not [found for found in run_erc(bus.document, LOOKUP) if "J1" in found.refs and found.rule != "part-unconnected"]


def test_nothing_is_said_where_nothing_is_too_high() -> None:
    assert told(straight("ttp223-touch", "SIG", "3V3")) == []
    # A sensor that gives 3.3 V from any supply, and a data line that is only pulled up.
    assert told(straight("hc-sr501", "OUT")) == []
    assert told(straight("dht22", "DATA")) == []
    # A Nano's pins take 5 V.
    assert told(straight("hc-sr04", "ECHO", "+5V", "arduino-nano", "D2")) == []


def test_a_controller_somebody_runs_on_3v3_is_a_low_one() -> None:
    bus = bench(("U1", "atmega328p"), ("U2", "ttp223-touch"))
    for name, nodes in (("+3V3", [pin("U1", "atmega328p", "VCC")]), ("+5V", [pin("U2", "ttp223-touch", "VCC")]),
                        ("OUT", [pin("U1", "atmega328p", "PD2"), pin("U2", "ttp223-touch", "SIG")])):
        assert bus.dispatch("net.add", AddNetPayload(
            name=name, net_class="signal" if name == "OUT" else "power", nodes=tuple(nodes))).ok
    assert [one.volts for one in too_high(bus.document, LOOKUP)] == [5.0]


@pytest.mark.parametrize("chip", LOW)
@pytest.mark.parametrize("part", _SIGNALS)
def test_one_click_never_makes_what_the_check_reports(chip: str, part: str) -> None:
    """Whatever a part is put on, what is then offered is right for the pin."""
    for supply in range(3):
        bus = bench(("U1", chip), ("J1", part))
        offered = choices(bus, "J1")
        if supply < len(offered):
            assert bus.dispatch("part.power", offered[supply].payload).ok
        elif supply:
            break
        for choice in signal_choices(bus.document, LOOKUP, "J1"):
            assert bus.dispatch("part.power", choice.payload).ok
            assert too_high(bus.document, LOOKUP) == ()
            assert not [one for one in run_erc(bus.document, LOOKUP)
                        if "J1" in one.refs and one.severity == "error" and one.rule != "supply-unconnected"]


@pytest.mark.parametrize("part", ["dht22", "ttp223-touch", "ky-040-encoder", "hc-sr04", "servo-header",
                                  "relay-module-1ch", "hc-sr501", "ky-023-joystick", "tmp36", "keypad-4x4"])
def test_what_the_first_supply_offered_makes_can_be_joined_to_an_esp32(part: str) -> None:
    """The first answer to each question is a board that works."""
    bus = bench(("U1", "esp32-devkitc"), ("J1", part))
    first = choices(bus, "J1")
    if first:
        assert bus.dispatch("part.power", first[0].payload).ok
    (choice,) = signal_choices(bus.document, LOOKUP, "J1")
    assert bus.dispatch("part.power", choice.payload).ok
    if part == "hc-sr04":
        assert [(one.ref, one.value) for one in choice.payload.parts] == [("R1", "1k"), ("R2", "2k")]
        # The pin map sees the sensor through the resistor, with both of its pins.
        assert sum("J1" in str(one) for one in detect_mcus(bus.document, LOOKUP)[0].pins) == 2
    else:
        # The thermometer only pulls its wire down: the resistor holds it up, to the 3.3 V it runs on.
        assert [(one.ref, one.value) for one in choice.payload.parts] == ([("R1", "4.7k")] if part == "dht22" else [])


def test_3v3_is_offered_first_only_beside_a_controller_of_3v3() -> None:
    assert [one.name for one in choices(bench(("U1", "esp32-devkitc"), ("J1", "dht22")), "J1")] == ["3V3", "5V"]
    assert [one.name for one in choices(bench(("U1", "arduino-nano"), ("J1", "dht22")), "J1")] == ["+5V", "3V3"]
    both = bench(("U1", "arduino-nano"), ("U2", "esp32-devkitc"), ("J1", "dht22"))
    assert choices(both, "J1")[0].volts == 5.0


@pytest.mark.parametrize("chip", ["raspberry-pi-pico", "esp32-devkit-v1", "nodemcu-devkit-1.0"])
def test_the_5_v_of_the_usb_is_a_supply_while_nothing_else_feeds_the_board(chip: str) -> None:
    usb = {"raspberry-pi-pico": "VBUS"}.get(chip, "VIN")
    bus = bench(("U1", chip), ("J1", "servo-header"), ("J2", "relay-module-1ch"))
    assert [(one.name, one.volts) for one in choices(bus, "J1")] == [("5V", 5.0)]
    power(bus, "J1", "5V")
    power(bus, "J2", "5V")
    at = pin("U1", chip, usb)
    assert f"U1.{at.pin}" in nets(bus)["5V"] and len(nets(bus)["5V"]) == 3
    assert len(signal_choices(bus.document, LOOKUP, "J1")) == 1
    assert not [one for one in run_erc(bus.document, LOOKUP) if one.severity == "error"]
    # With a battery on it, it is the battery's voltage.
    fed = bench(("BT1", "battery-9v-clip"), ("U1", chip), ("J1", "servo-header"), ("K1", "srd-05vdc-sl-c"))
    battery = next(p for p in circuit_parts(fed.document) if p.ref == "BT1")
    assert fed.dispatch("net.add", AddNetPayload(name="V+", net_class="power", nodes=(
        NetNode("BT1", dict((name, number) for number, name in battery.pin_names)["+"]), at))).ok
    assert all(one.volts != 5.0 for one in choices(fed, "J1"))
    assert signal_choices(fed.document, LOOKUP, "K1") == ()


def test_a_part_with_no_supply_yet_is_not_put_on_a_low_pin() -> None:
    bus = bench(("U1", "esp32-devkitc"), ("J1", "dht22"))
    parts = {part.ref: part for part in circuit_parts(bus.document)}
    assert fits(bus.document, LOOKUP, parts["J1"], parts["U1"]) == "no"
    assert signal_choices(bus.document, LOOKUP, "J1") == ()


def test_the_finding_is_said_in_turkish() -> None:
    from perfboard_studio.ui.i18n import set_language

    (message,) = told(straight("hc-sr04", "ECHO"))
    set_language("tr")
    try:
        assert say_finding(message).startswith("J1 parçasının 3. pini (ECHO) beslendiği 5 V'a kadar çıkıyor")
    finally:
        set_language("en")


def test_a_pin_leaves_its_net_only_where_it_is_asked_to() -> None:
    bus = straight("hc-sr04", "ECHO")
    echo = pin("J1", "hc-sr04", "ECHO")
    result = bus.dispatch("net.connect", ConnectPinsPayload(id=bus.document.nets[0].id, nodes=(echo,)))
    assert not result.ok


def on_a_nano(part: str, *joined: str, chip: str = "arduino-nano") -> CommandBus:
    """``part`` on 5 V or 3.3 V, and its inputs on a controller as a drawing without resistors has it."""
    bus = bench(("U1", chip), ("J1", part))
    power(bus, "J1", choices(bus, "J1")[0].name)
    at = ("D6", "D7", "D8", "D9", "D10") if chip == "arduino-nano" else ("IO25", "IO26", "IO27", "IO32", "IO33")
    for name, its in zip(joined, at, strict=False):
        assert bus.dispatch("net.add", AddNetPayload(
            name=f"N_{name}", net_class="signal", nodes=(pin("U1", chip, its), pin("J1", part, name)))).ok
    return bus


def low(bus: CommandBus) -> list[str]:
    return [found.message for found in run_erc(bus.document, LOOKUP) if found.rule == "signal-too-high-for-part"]


def test_every_input_of_3v3_is_a_pin_of_its_part() -> None:
    known = {part.id: {name for _, name in part.pin_names} for part in CATALOG}
    assert all(set(names) <= known[id_] for id_, names in TAKES_3V3.items())


@pytest.mark.parametrize(("part", "ear"), [("hc-05", "RXD"), ("hc-06", "RXD"), ("hc-12", "RXD"), ("gy-neo6mv2", "RX")])
def test_an_unos_tx_on_a_module_of_3v3_is_brought_down(part: str, ear: str) -> None:
    bus = on_a_nano(part, ear)
    assert low(bus) == [f"U1 works at 5 V, and these inputs of J1 take 3.3 V: {ear}. That can damage it."]
    before = bus.document
    (one,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="signal-too-high-for-part", refs=("J1", "U1"))
    assert one.label_key == "Add Two Resistors"
    assert bus.dispatch(one.command_type, one.payload).ok
    assert low(bus) == told(bus) == []
    ((chip_side, module_side),) = [(nets(bus)[f"J1_{ear}_5V"], nets(bus)[f"N_{ear}"])]
    assert {node.split(".")[0] for node in chip_side} == {"U1", "R1"}
    assert {node.split(".")[0] for node in module_side} == {"J1", "R1", "R2"}
    assert "R2.2" in nets(bus)["GND"]
    bus.undo()
    assert bus.document == before


def test_a_whole_spi_of_them_is_said_once_and_not_mended_with_ten_resistors() -> None:
    bus = on_a_nano("rc522-module", "SCK", "MOSI", "SDA", "RST", "MISO")
    (message,) = low(bus)
    assert "MISO" not in message and " and " in message.split(": ")[1]
    assert not suggest_quick_fixes(
        bus.document, LOOKUP, group="erc", rule="signal-too-high-for-part", refs=("J1", "U1"))


def test_nothing_is_said_of_a_part_of_3v3_on_a_controller_of_3v3() -> None:
    assert low(on_a_nano("hc-05", "RXD", chip="esp32-devkitc")) == []
    assert low(on_a_nano("rc522-module", "SCK", "MOSI", "SDA", "RST", chip="esp32-devkitc")) == []
    # What it says goes up to 3.3 V, which a Nano hears.
    assert low(on_a_nano("hc-05", "TXD")) == []
    # A pin held high by the supply is not a signal.
    bus = bench(("U1", "arduino-nano"), ("J1", "esp-01"))
    assert bus.dispatch("net.add", AddNetPayload(
        name="+3V3", net_class="power", nodes=(pin("U1", "arduino-nano", "3V3"), pin("J1", "esp-01", "EN")))).ok
    assert low(bus) == []


def test_a_driver_s_signals_go_by_its_logic_supply_and_not_by_its_motor_s() -> None:
    """The A4988's VMOT is its second pin and its VDD the fourteenth: read by the first supply there
    was, a driver on 3.3 V beside an ESP32 was a 12 V part and was offered nothing."""
    bus = bench(("U1", "pololu-a4988"))
    (driver,) = circuit_parts(bus.document)
    assert bus.dispatch("net.add", AddNetPayload(
        name="+12V", net_class="power", nodes=(pin("U1", "pololu-a4988", "VMOT"),))).ok
    # With its logic on nothing, nobody knows what its signals are.
    assert supply_volts(bus.document, LOOKUP, driver) is None
    assert bus.dispatch("net.add", AddNetPayload(
        name="3V3", net_class="power", nodes=(pin("U1", "pololu-a4988", "VDD"),))).ok
    assert supply_volts(bus.document, LOOKUP, driver) == 3.3


# -- a bus held up to 5 V ------------------------------------------------------


def on_the_bus(*parts: tuple[str, str, str], chip: str = "esp32-devkitc") -> CommandBus:
    """Parts on a controller's I2C, each with the supply it is put on."""
    bus = bench(("U1", chip), *((ref, id_) for ref, id_, _supply in parts))
    for ref, _id, supply in parts:
        power(bus, ref, supply)
        (choice, *_) = bus_choices(bus.document, LOOKUP, ref)
        assert bus.dispatch("part.power", choice.payload).ok
    return bus


def bus_fix(bus: CommandBus, ref: str) -> QuickFix:
    (one,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="i2c-too-high", refs=(ref, "U1"))
    return one


def held(bus: CommandBus) -> list[str]:
    return [found.message for found in run_erc(bus.document, LOOKUP) if found.rule == "i2c-too-high"]


def test_a_display_of_5_v_goes_behind_a_level_converter() -> None:
    bus = on_the_bus(("J1", "lcd-1602-i2c", "5V"))
    (message,) = held(bus)
    assert message == (
        "J1 holds SDA and SCL up to the 5 V it runs on, and IO21 and IO22 of U1 take 3.3 V. It often works all the "
        "same, but the controller's maker does not allow it.")
    before = bus.document
    one = bus_fix(bus, "J1")
    assert one.label_key == "Add a Level Converter"
    assert bus.dispatch(one.command_type, one.payload).ok
    assert not [found.rule for found in run_erc(bus.document, LOOKUP) if found.severity in ("error", "warning")]
    (report,) = detect_mcus(bus.document, LOOKUP)
    (display,) = report.devices
    assert (display.ref, display.kind, display.pins) == ("J1", "lcd", (("SDA", "PIN_SDA"), ("SCL", "PIN_SCL")))
    assert bus.undo() is not None
    assert bus.document == before


def test_what_runs_on_3_3_v_as_well_is_put_on_that() -> None:
    bus = on_the_bus(("J1", "sparkfun-max30105", "5V"))
    one = bus_fix(bus, "J1")
    assert one.label_key == "Power It from 3.3 V"
    assert bus.dispatch(one.command_type, one.payload).ok
    assert not held(bus)


def test_the_next_one_goes_behind_the_same_converter() -> None:
    bus = on_the_bus(("J1", "lcd-1602-i2c", "5V"))
    assert bus.dispatch("part.power", bus_fix(bus, "J1").payload).ok
    count = len(circuit_parts(bus.document))
    bus_part = next(one for one in CATALOG if one.id == "ds1307-tiny-rtc")
    assert bus.dispatch("part.add", AddPartPayload(
        ref="J2", footprint_id=bus_part.footprint_id, value=bus_part.placed_value, pin_names=bus_part.pin_names,
        symbol=bus_part.symbol, pin_roles=bus_part.pin_roles)).ok
    power(bus, "J2", "5V")
    (choice, *_) = bus_choices(bus.document, LOOKUP, "J2")
    assert bus.dispatch("part.power", choice.payload).ok
    assert len(held(bus)) == 1
    assert bus.dispatch("part.power", bus_fix(bus, "J2").payload).ok
    assert not held(bus) and len(circuit_parts(bus.document)) == count + 1
    # And both answer on what is one bus, whichever side of it they are on.
    assert len({one.bus for one in answering(bus.document, LOOKUP)}) == 1


def test_all_of_5_v_goes_across_and_what_is_on_3_3_v_stays() -> None:
    bus = on_the_bus(("J1", "lcd-1602-i2c", "5V"), ("J2", "ds3231-rtc", "5V"), ("J3", "adafruit-bh1750", "3V3"))
    assert bus.dispatch("part.power", bus_fix(bus, "J1").payload).ok
    on = {node.component_ref: net.name for net in bus.document.nets if net.name.startswith("SDA") for node in net.nodes}
    assert (on["J1"], on["J2"], on["J3"], on["U1"]) == ("SDA_5V", "SDA_5V", "SDA", "SDA")
    assert not held(bus)


def test_a_nano_and_a_bare_chip_are_told_nothing() -> None:
    assert not held(on_the_bus(("J1", "lcd-1602-i2c", "+5V"), chip="arduino-nano"))
    assert not held(on_the_bus(("J1", "pcf8574", "5V")))


def test_a_converter_has_four_wires_and_each_has_two_ends() -> None:
    for id_, (low, high) in SHIFTERS.items():
        names = {name.upper() for part in CATALOG if part.id == id_ for _, name in part.pin_names}
        for k in "1234":
            assert other_side(id_, f"{low}{k}") == f"{high}{k}" and other_side(id_, f"{high}{k}") == f"{low}{k}"
            assert {f"{low}{k}", f"{high}{k}"} <= names
        assert other_side(id_, low) is None and other_side(id_, "GND") is None


@pytest.mark.parametrize("part", list(_ANSWERS))
def test_what_holds_the_wires_up_is_what_the_simulation_says(part: str) -> None:
    """To its supply, that is: a GY-521's own resistors go to the 3.3 V it makes."""
    supply = next((one for one in ("5V", "3V3") if one in {
        choice.name for choice in choices(bench(("U1", "esp32-devkitc"), ("J1", part)), "J1")}), None)
    assert supply is not None
    run = Simulation(on_the_bus(("J1", part, supply)).document, LOOKUP)
    run.advance(0.05)
    up = [run.volts[run.node_of("J1", pin("J1", part, name).pin)] > (3.75 if supply == "5V" else 2.5) for name in lines_of(part)]
    assert up == [holds_its_wires_up(part)] * 2


@pytest.mark.parametrize("chip", ["esp32-devkit-v1", "raspberry-pi-pico"])
@pytest.mark.parametrize("circuit", ["desk-clock", "keypad-lock", "pulse-meter", "reaction-game", "thermostat"])
def test_a_ready_circuit_puts_no_5_v_on_a_3_3_v_controller(circuit: str, chip: str) -> None:
    doc = given(circuit, chip).document
    assert not held_too_high(doc, LOOKUP) and not too_high(doc, LOOKUP)
    (report,) = detect_mcus(doc, LOOKUP)
    job = find_job(doc, report)
    assert job is not None
    program = job_program(job, report)
    assert program is not None
    run = Simulation(doc, LOOKUP, programs={report.ref: program})
    run.advance(0.4)
    assert not [one.code for one in run.findings]


@pytest.mark.parametrize(("chip", "at"), [("esp32-devkit-v1", "D13"), ("raspberry-pi-pico", "GP2")])
@pytest.mark.parametrize("over", [False, True])
def test_a_mosfet_for_10_v_on_a_3_3_v_controller_is_told_and_changed(chip: str, at: str, over: bool) -> None:
    def asked(chip: str, at: str, part: str = "irf540n", held: bool = False) -> CommandBus:
        bus = bench(("U1", chip), ("Q1", part))
        for ref in ("R1", "R2"):
            assert bus.dispatch("part.add", AddPartPayload(ref=ref, footprint_id="r-axial-4", value="1k")).ok
        out, gate = pin("U1", chip, at), pin("Q1", part, "SIG" if part == "irf520-module" else "G")
        for name, kind, nodes in (
            ("GATE", "signal", (gate, NetNode("R1", "2") if over else out, NetNode("R2", "1"))),
            ("CTRL", "signal", (out, NetNode("R1", "1")) if over else ()),
            ("+12V", "power", (NetNode("R2", "2"),)) if held else ("GND", "ground", (NetNode("R2", "2"),)),
        ):
            if nodes:
                assert bus.dispatch("net.add", AddNetPayload(name=name, net_class=kind, nodes=nodes)).ok
        return bus

    bus = asked(chip, at)
    (weak,) = weak_gates(bus.document, LOOKUP)
    assert (weak.ref, weak.controller, weak.pin_name) == ("Q1", "U1", at)
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="gate-too-low", refs=("Q1", "U1"))
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert next(part.value for part in circuit_parts(bus.document) if part.ref == "Q1") == "IRLZ44N"
    assert not weak_gates(bus.document, LOOKUP)
    # A 5 V pin turns it on far enough, and what holds its gate up to 12 V gives it all it wants.
    assert not weak_gates(asked("arduino-nano", "D3").document, LOOKUP)
    assert not weak_gates(asked(chip, at, held=True).document, LOOKUP)
    # One on a board of its own is told of, and has nothing to be changed for.
    module = asked(chip, at, "irf520-module").document
    assert len(weak_gates(module, LOOKUP)) == 1
    assert not suggest_quick_fixes(module, LOOKUP, group="erc", rule="gate-too-low", refs=("Q1", "U1"))


@pytest.mark.parametrize(("pin", "told"), [("PA1", True), ("PB12", False)])
def test_an_stm32_takes_5_volts_on_the_pins_its_maker_says_do(pin: str, told: bool) -> None:
    from .test_pinload import wired

    doc = wired(
        {"U1": "blue-pill", "J1": "hc-sr04"},
        {"5V": ("power", "U1.5V J1.VCC"), "GND": ("ground", "U1.GND J1.GND"), "T": ("signal", "U1.PB13 J1.TRIG"),
         "E": ("signal", f"U1.{pin} J1.ECHO")}).document
    assert bool(too_high(doc, LOOKUP)) is told
