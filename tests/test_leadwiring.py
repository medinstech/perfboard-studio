"""An LED, a button, a knob: wired to a controller whole, and what the board then does."""

from __future__ import annotations

import pytest

from perfboard_studio.boardtester import board_test
from perfboard_studio.catalog import CATALOG, catalog_part
from perfboard_studio.command import CommandBus
from perfboard_studio.commands import (
    AddNetPayload,
    ConnectPinsPayload,
    DeleteComponentPayload,
    PartPlacement,
    PlacePartsPayload,
)
from perfboard_studio.erc import run_erc
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.jobs import find_jobs
from perfboard_studio.leadwiring import GIVERS, RECIPES
from perfboard_studio.model import HoleCoord, NetNode, pin_name_of
from perfboard_studio.quickfix import suggest_quick_fixes
from perfboard_studio.signalpin import SignalChoice, signal_choices
from perfboard_studio.simulation import Simulation
from perfboard_studio.snippets import BUILTIN_SNIPPETS, plan_insert_snippet
from perfboard_studio.system import circuit_parts

from .test_boardtester import said
from .test_powerup import LOOKUP, bench, choices
from .test_testcode import report

#: What a controller alone is enough for: a 12 V coil has a test of its own.
ON_THE_CONTROLLER = [id_ for id_, recipes in RECIPES.items() if not recipes[0].coil_v]
ANODE_IN_COMMON = ("rgb-led-5mm-ca", "rgb-led-5mm-ca-kingbright")


def connect(bus: CommandBus, ref: str) -> SignalChoice:
    choice = signal_choices(bus.document, LOOKUP, ref)[0]
    assert choice.whole
    result = bus.dispatch("part.power", choice.payload)
    assert result.ok, result
    return choice


def nets(bus: CommandBus) -> dict[str, set[str]]:
    return {net.name: {f"{n.component_ref}.{n.pin}" for n in net.nodes} for net in bus.document.nets}


def powered(*parts: tuple[str, str]) -> CommandBus:
    bus = bench(("BT1", "battery-9v-clip"), ("A1", "arduino-nano"), *parts)
    assert bus.dispatch("part.power", choices(bus, "A1")[0].payload).ok
    return bus


def test_every_part_and_controller_named_is_in_the_library() -> None:
    assert {*RECIPES, *GIVERS} <= {part.id for part in CATALOG}


@pytest.mark.parametrize("chip", GIVERS)
def test_every_pin_given_out_is_one_a_program_can_use(chip: str) -> None:
    """An LED on each: the pin map calls it one, so none is an input only, and has its number."""
    count = len(GIVERS[chip].digital)
    bus = bench(("A1", chip), *((f"D{n}", "led-5mm") for n in range(1, count + 1)))
    given = [connect(bus, f"D{n}").pairs for n in range(1, count + 1)]
    assert [pin for ((_, pin),) in given] == list(GIVERS[chip].digital)
    mapped = [pin for pin in detect_mcus(bus.document, LOOKUP)[0].pins if pin.role == "led"]
    assert len(mapped) == count and all(pin.code_pin and pin.direction == "OUTPUT" for pin in mapped)


@pytest.mark.parametrize("chip", GIVERS)
@pytest.mark.parametrize("part", ON_THE_CONTROLLER)
def test_nothing_is_wrong_with_the_circuit_it_makes(chip: str, part: str) -> None:
    bus = bench(("A1", chip), ("P1", part))
    offered = signal_choices(bus.document, LOOKUP, "P1")
    if not offered:
        if len(GIVERS[chip].digital) < len(RECIPES[part][0].digital):
            return
        # A bare chip has no voltage of its own to give, and none has been named for it; and a
        # coil of 5 V needs a pin the board's 5 V comes out of.
        assert GIVERS[chip].volts != "+5V" and any(recipe.supply or recipe.to_supply for recipe in RECIPES[part])
        assert not GIVERS[chip].volts or RECIPES[part][0].wants_5v
        return
    connect(bus, "P1")
    assert not [found for found in run_erc(bus.document, LOOKUP) if "P1" in found.refs]
    bus.undo()
    assert not bus.document.nets and [p.ref for p in bus.document.parts if p.ref.startswith("R")] == []


def test_an_led_has_a_resistor_and_uses_the_ground_there_is() -> None:
    bus = powered(("D1", "led-5mm"), ("SW1", "tact-6x6"), ("RV1", "pot-panel"))
    for ref in ("D1", "SW1", "RV1"):
        connect(bus, ref)
    wired = nets(bus)
    assert wired["D1_LED"] == {"A1.9", "R1.1"} and wired["D1_A_R"] == {"R1.2", "D1.1"}
    assert wired["SW1_BUTTON"] == {"A1.11", "SW1.1"} and wired["RV1_KNOB"] == {"A1.24", "RV1.2"}
    assert {"D1.2", "SW1.2", "RV1.1", "BT1.2"} <= wired["GND"] and "RV1.3" in wired["+5V"]
    assert next(p for p in bus.document.parts if p.ref == "R1").value == "330"


@pytest.mark.parametrize("part", ON_THE_CONTROLLER)
def test_the_board_s_own_test_finds_it_and_nothing_burns(part: str) -> None:
    bus = powered(("P1", part))
    connect(bus, "P1")
    program = board_test(report(bus))
    assert program is not None
    run = Simulation(bus.document, LOOKUP, wiring="circuit", window=1.0, programs={"A1": program})
    run.advance(1.4)
    # Its trimmer stands in the middle, where nothing can be read: it is turned by hand.
    assert [one.code for one in run.findings] == (["lcd-faint"] if part == "lcd-1602" else [])
    if part == "srd-05vdc-sl-c":
        assert "P1: clicks" in said(bus, 1.4)
    elif part != "ec11-encoder":  # it says something only when it is turned
        assert any(line.startswith("P1") for line in said(bus, 1.4))


def test_a_common_anode_led_is_known_by_its_leads() -> None:
    for part in ANODE_IN_COMMON:
        bus = powered(("D1", part))
        assert [mine for mine, _ in connect(bus, "D1").pairs] == ["RK", "GK", "BK"]
        assert "D1.2" in nets(bus)["+5V"]


def test_a_part_that_has_a_wire_is_somebody_s_own_circuit() -> None:
    bus = powered(("D1", "led-5mm"))
    ground = next(net for net in bus.document.nets if net.name == "GND")
    assert bus.dispatch("net.connect", ConnectPinsPayload(id=ground.id, nodes=(NetNode("D1", "2"),))).ok
    assert signal_choices(bus.document, LOOKUP, "D1") == ()


def test_the_checks_offer_it() -> None:
    bus = powered(("D1", "led-5mm"))
    fix, removal = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="part-unconnected", refs=("D1",))
    assert fix.label_key == "Connect It to a Free Pin" and removal.id == "remove-unconnected-part"
    result = bus.dispatch(fix.command_type, fix.payload)
    assert result.ok and not [f for f in run_erc(bus.document, LOOKUP) if "D1" in f.refs]


def test_a_coil_is_driven_by_a_transistor_with_a_diode_over_it() -> None:
    """And one undo takes all of it back; the contacts are nobody's business."""
    bus = powered(("K1", "srd-05vdc-sl-c"), ("X1", "power-terminal-2"))
    assert bus.dispatch("net.add", AddNetPayload(
        name="LAMP", net_class="signal", nodes=(NetNode("K1", "1"), NetNode("X1", "1")))).ok
    before = bus.document
    connect(bus, "K1")
    wired = nets(bus)
    assert wired["K1_RELAY"] == {"A1.9", "R1.1"} and wired["K1_BASE"] == {"R1.2", "Q1.2"}
    assert wired["K1_LOW"] == {"Q1.1", "K1.2", "D1.2"} and {"K1.5", "D1.1"} <= wired["+5V"]
    assert "Q1.3" in wired["GND"]
    bus.undo()
    assert bus.document == before


def test_a_deleted_resistor_s_reference_is_not_given_out_with_its_wires() -> None:
    """The circuit still asks for R1, so what brings wires of its own is called R2."""
    bus = powered(("D1", "led-5mm"), ("D2", "led-3mm"))
    connect(bus, "D1")
    assert bus.dispatch("part.place", PlacePartsPayload(placements=(
        PartPlacement(next(p.id for p in bus.document.parts if p.ref == "R1"), HoleCoord(1, 1), 0),))).ok
    r1 = next(c.id for c in bus.document.components if c.ref == "R1")
    assert bus.dispatch("component.delete", DeleteComponentPayload(id=r1)).ok
    assert any("R1.1" in nodes for nodes in nets(bus).values())
    connect(bus, "D2")
    assert nets(bus)["D2_LED"] == {"A1.11", "R2.1"}
    for block in BUILTIN_SNIPPETS:
        assert bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, block)).ok, block.id


def test_a_part_can_be_deleted_from_the_design_too() -> None:
    bus = powered(("D1", "led-5mm"))
    connect(bus, "D1")
    assert bus.dispatch("part.place", PlacePartsPayload(placements=(
        PartPlacement(next(p.id for p in bus.document.parts if p.ref == "D1"), HoleCoord(1, 1), 0),))).ok
    d1 = next(c.id for c in bus.document.components if c.ref == "D1")
    assert bus.dispatch("component.delete", DeleteComponentPayload(id=d1, from_design=True)).ok
    assert not any(node.startswith("D1.") for nodes in nets(bus).values() for node in nodes)
    bus.undo()
    assert "D1.2" in nets(bus)["GND"]


def test_a_character_display_is_told_over_six_wires_and_says_hello_once_its_trimmer_is_turned() -> None:
    bus = bench(("A1", "arduino-nano"), ("U1", "lcd-1602"))
    assert connect(bus, "U1").pairs == (("RS", "D2"), ("E", "D3"), ("D4", "D4"), ("D5", "D5"), ("D6", "D6"), ("D7", "D7"))
    wired = nets(bus)
    assert {"U1.2", "RV1.3", "R1.1"} <= wired["+5V"] and {"U1.1", "U1.5", "U1.16", "RV1.1"} <= wired["GND"]
    assert wired["U1_VO"] == {"U1.3", "RV1.2"} and not run_erc(bus.document, LOOKUP)
    run = Simulation(bus.document, LOOKUP, window=1.0, programs={"A1": board_test(report(bus))})
    run.advance(0.5)
    assert [one.code for one in run.findings] == ["lcd-faint"]
    run.set_control("RV1", 0.1)
    run.advance(1.0)
    assert run.screen("U1").text == ("Hello!", "")


@pytest.mark.parametrize("chip", ["esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill"])
def test_the_same_display_runs_on_the_board_s_own_5_v_beside_a_3_3_v_controller(chip: str) -> None:
    bus = bench(("A1", chip), ("U1", "lcd-1602"))
    connect(bus, "U1")
    assert {"U1.2", "RV1.3"} <= nets(bus)["5V"] and not run_erc(bus.document, LOOKUP)


@pytest.mark.parametrize("part", ["rgb-led-5mm-cc", "ky-009-rgb-led", "ky-016-rgb-led", "ky-011-two-colour-led"])
def test_a_colour_goes_to_a_pin_that_can_dim_it_and_each_is_lit_in_turn(part: str) -> None:
    bus = bench(("A1", "arduino-nano"), ("J1", part))
    pairs = connect(bus, "J1").pairs
    assert [pin for _lead, pin in pairs] == ["D3", "D5", "D6"][:len(pairs)]
    assert [one.role for one in report(bus).pins] == ["led"] * len(pairs) and not run_erc(bus.document, LOOKUP)
    run = Simulation(bus.document, LOOKUP, window=1.0, programs={"A1": board_test(report(bus))})
    run.advance(1.9)
    said = [f"J1 {lead}: on" if part != "rgb-led-5mm-cc" else "J1: on" for lead, _pin in pairs]
    assert run.chips["A1"].take_sent().decode().split("\r\n")[:-1] == said


def test_a_strip_gets_its_data_through_a_resistor_and_runs_through_its_colours() -> None:
    bus = bench(("A1", "arduino-nano"), ("J1", "ws2812b-strip"))
    assert bus.dispatch("part.power", choices(bus, "J1")[0].payload).ok
    (choice,) = signal_choices(bus.document, LOOKUP, "J1")
    assert choice.pairs == (("DIN", "D2"),) and bus.dispatch("part.power", choice.payload).ok
    assert nets(bus)["J1_DIN"] == {"A1.9", "R1.1"} and nets(bus)["J1_DIN_R"] == {"R1.2", "J1.2"}
    assert not run_erc(bus.document, LOOKUP)
    run = Simulation(bus.document, LOOKUP, window=1.0, programs={"A1": board_test(report(bus))})
    seen = []
    for at in (0.2, 0.5, 0.8, 1.2):
        run.advance(at)
        seen.append(run.screen("J1").colours[:3])
    green, red, blue, off = (0, 40, 0), (40, 0, 0), (0, 0, 40), (0, 0, 0)
    assert seen == [(green, red, blue), (red, blue, green), (blue, green, red), (off, off, off)]
    assert not run.findings and "runs through its colours" in run.chips["A1"].take_sent().decode()


@pytest.mark.parametrize(("chip", "tried"), [("arduino-nano", True), ("esp32-devkitc", True), ("raspberry-pi-pico", False)])
def test_a_strip_is_offered_to_every_controller_and_tried_where_the_sketch_can(chip: str, tried: bool) -> None:
    bus = bench(("A1", chip), ("J1", "ws2812b-strip"))
    assert bus.dispatch("part.power", choices(bus, "J1")[0].payload).ok
    assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, "J1")[0].payload).ok
    assert bool(report(bus).devices) == tried


@pytest.mark.parametrize(("driver", "outputs"), [
    ("l293d", (("1Y", "2Y"), ("3Y", "4Y"))), ("sparkfun-tb6612fng", (("A01", "A02"), ("B01", "B02"))),
    ("pololu-drv8833", (("AOUT1", "AOUT2"), ("BOUT1", "BOUT2")))])
def test_two_motors_go_to_the_two_halves_of_a_driver_and_turn(driver: str, outputs: tuple[tuple[str, str], ...]) -> None:
    bus = bench(("A1", "arduino-nano"), ("U1", driver), ("M1", "dc-motor-130"), ("M2", "dc-motor-130"), ("M3", "dc-motor-130"))
    for ref, pair in zip(("M1", "M2"), outputs, strict=True):
        assert connect(bus, ref).pairs == (("A", pair[0]), ("B", pair[1]))
    assert signal_choices(bus.document, LOOKUP, "M3") == ()
    while left := choices(bus, "U1"):
        assert bus.dispatch("part.power", left[0].payload).ok
    assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, "U1")[0].payload).ok
    if driver != "pololu-drv8833":  # which runs its motors from the Nano's 5 V
        (fix, *_) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="supply-unconnected", refs=("U1",))
        assert bus.dispatch(fix.command_type, fix.payload).ok
    assert {one.rule for one in run_erc(bus.document, LOOKUP)} <= {"part-unconnected"}
    run = Simulation(bus.document, LOOKUP, wiring="circuit", window=1.0, programs={"A1": board_test(report(bus))})
    most = {"M1": 0.0, "M2": 0.0}
    for k in range(1, 40):
        run.advance(k * 0.1)
        for ref in most:
            most[ref] = max(most[ref], abs(run.reading(ref).amps))
    assert all(amps > 0.05 for amps in most.values()), (most, run.findings)


def test_a_motor_is_not_put_on_a_controller() -> None:
    bus = bench(("A1", "arduino-nano"), ("M1", "dc-motor-130"))
    assert signal_choices(bus.document, LOOKUP, "M1") == ()


@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill"])
def test_a_line_sensor_has_its_two_resistors_and_reads_low_over_white(chip: str) -> None:
    bus = bench(("A1", chip), ("U1", "tcrt5000"))
    ((lead, pin),) = connect(bus, "U1").pairs
    assert lead == "C" and pin in GIVERS[chip].analog and not run_erc(bus.document, LOOKUP)
    assert sorted(part.value for part in circuit_parts(bus.document) if part.ref.startswith("R")) == ["10k", "220"]
    if chip != "arduino-nano":
        return
    run = Simulation(bus.document, LOOKUP, wiring="circuit", window=1.0, programs={"A1": board_test(report(bus))})
    read = {}
    for light, until in ((0.0, 3.0), (1.0, 6.0)):
        run.set_control("U1", light)
        run.advance(until)
        read[light] = run.reading("U1").volts
    assert read[0.0] > 3.0 and read[1.0] < 1.0 and not run.findings, read


def test_a_12_v_relay_s_coil_goes_to_the_net_that_has_12_v_and_nowhere_without_one() -> None:
    bus = bench(("A1", "arduino-nano"), ("J1", "dc-jack-panel"), ("K1", "srd-12vdc-sl-c"))
    assert signal_choices(bus.document, LOOKUP, "K1") == ()
    for name, volts, nodes in (("+12V", 12.0, ("J1.1",)), ("GND", None, ("J1.2", "A1.4"))):
        assert bus.dispatch("net.add", AddNetPayload(
            name=name, net_class="ground" if volts is None else "power", voltage_v=volts,
            nodes=tuple(NetNode(*one.split(".")) for one in nodes))).ok
    assert connect(bus, "K1").pairs == (("2", "D2"),)
    assert {"K1.5", "D1.2"} & nets(bus)["+12V"] >= {"K1.5"} and not [one for one in run_erc(bus.document, LOOKUP) if "K1" in one.refs]
    run = Simulation(bus.document, LOOKUP, wiring="circuit", window=1.0, programs={"A1": board_test(report(bus))})
    run.advance(0.4)
    assert run.reading("K1").state == "energised" and not run.findings


@pytest.mark.parametrize(("load", "high", "low"), [("vibration-motor", "2", "1"), ("fan-5v", "1", "2")])
@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill"])
def test_a_small_motor_and_a_fan_are_switched_by_a_mosfet_on_5_v(chip: str, load: str, high: str, low: str) -> None:
    bus = bench(("A1", chip), ("M1", load))
    assert len(connect(bus, "M1").pairs) == 1
    assert sorted(part.value for part in circuit_parts(bus.document) if part.ref[0] in "RQD") == ["100", "10k", "1N4007", "IRLZ44N"]
    joined = [nodes for nodes in nets(bus).values() if f"M1.{high}" in nodes or f"M1.{low}" in nodes]
    assert {f"M1.{high}", "D1.1"} in [nodes - {one for one in nodes if one.startswith("A1")} for nodes in joined]
    assert {f"M1.{low}", "D1.2", "Q1.2"} in joined
    assert not [one for one in run_erc(bus.document, LOOKUP) if "M1" in one.refs]
    assert [one.kind for one in report(bus).devices] == ["motor"]


def test_a_pump_waits_for_a_supply_of_its_own() -> None:
    bus = bench(("A1", "arduino-nano"), ("M1", "water-pump-3v"))
    assert signal_choices(bus.document, LOOKUP, "M1") == ()


@pytest.mark.parametrize("coil", ["solenoid-lock-12v", "solenoid-valve-12v"])
@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill"])
def test_a_solenoid_is_switched_by_a_mosfet_on_the_12_v_there_is(chip: str, coil: str) -> None:
    bus = bench(("A1", chip), ("J1", "dc-jack-panel"), ("SOL1", coil))
    assert signal_choices(bus.document, LOOKUP, "SOL1") == ()
    controller = bus.document.parts[0]
    shape = LOOKUP(controller.footprint_id)
    assert shape is not None
    ground = "J1.2", next(f"A1.{pin.number}" for pin in shape.pins if pin_name_of(controller, pin) == "GND")
    for name, volts, nodes in (("+12V", 12.0, ("J1.1",)), ("GND", None, ground)):
        assert bus.dispatch("net.add", AddNetPayload(
            name=name, net_class="ground" if volts is None else "power", voltage_v=volts,
            nodes=tuple(NetNode(*one.split(".")) for one in nodes))).ok
    assert len(connect(bus, "SOL1").pairs) == 1
    assert sorted(part.value for part in circuit_parts(bus.document) if part.ref[0] in "RQD") == ["100", "10k", "1N4007", "IRLZ44N"]
    assert nets(bus)["+12V"] == {"J1.1", "SOL1.2", "D1.1"} and nets(bus)["SOL1_LOW"] == {"SOL1.1", "D1.2", "Q1.2"}
    assert not [one for one in run_erc(bus.document, LOOKUP) if "SOL1" in one.refs]
    assert [pin.role for pin in report(bus).pins if pin.connected_refs] == ["relay"], report(bus).pins


@pytest.mark.parametrize("part", ["sc56-11", "sa56-11"])
def test_a_digit_has_a_resistor_to_each_segment_and_lights_them_one_after_another(part: str) -> None:
    bus = bench(("A1", "arduino-nano"), ("U1", part))
    assert connect(bus, "U1").pairs == tuple(
        zip((*"ABCDEFG", "DP"), (f"D{n}" for n in range(2, 10)), strict=True))
    assert [one.value for one in circuit_parts(bus.document) if one.ref.startswith("R")] == ["330"] * 8
    assert not run_erc(bus.document, LOOKUP)
    pins = [one for one in report(bus).pins if one.role == "led"]
    assert len(pins) == 8 and {one.active_low for one in pins} == {part == "sa56-11"}
    run = Simulation(bus.document, LOOKUP, wiring="circuit", window=1.0, programs={"A1": board_test(report(bus))})
    seen = []
    for tick in range(1, 100):
        run.advance(tick * 0.05)
        lit = {lamp.which for lamp in run.lamps() if lamp.ref == "U1" and lamp.level > 0.3}
        assert len(lit) < 2
        seen += [one for one in lit if one not in seen]
    assert sorted(seen) == ["A", "B", "C", "D", "DP", "E", "F", "G"] and not run.findings


@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkitc", "raspberry-pi-pico", "blue-pill"])
def test_a_bar_of_ten_leds_is_joined_with_a_resistor_to_each_and_runs_from_its_first_to_its_tenth(chip: str) -> None:
    bus = bench(("A1", chip), ("U1", "led-bargraph-10"))
    assert [lead for lead, _pin in connect(bus, "U1").pairs] == [f"A{n}" for n in range(1, 11)]
    assert [one.value for one in circuit_parts(bus.document) if one.ref.startswith("R")] == ["330"] * 10
    assert not run_erc(bus.document, LOOKUP)
    (job,) = find_jobs(bus.document, report(bus))
    assert (job.id, job.pins) == ("running-light", tuple(f"PIN_LED_U1_A{n}" for n in range(1, 11)))


@pytest.mark.parametrize(("part", "ways"), [("dip-switch-4", 4), ("dip-switch-8", 8)])
def test_each_switch_of_a_dip_switch_is_a_pin_held_up_by_the_controller_and_named_by_its_own(part: str, ways: int) -> None:
    bus = bench(("A1", "arduino-nano"), ("SW1", part))
    assert connect(bus, "SW1").pairs == tuple((f"A{n}", f"D{n + 1}") for n in range(1, ways + 1))
    assert not run_erc(bus.document, LOOKUP)
    pins = [one for one in report(bus).pins if one.role == "button"]
    assert [one.macro_name for one in pins] == [f"PIN_BTN_SW1_A{n}" for n in range(1, ways + 1)]
    assert {(one.direction, one.active_low) for one in pins} == {("INPUT_PULLUP", True)}
    # Across from each other and never along a side: pin 1 and the last one are one switch.
    named = dict(catalog_part(part).pin_names)
    assert all(named[str(n)] == f"A{n}" and named[str(2 * ways + 1 - n)] == f"B{n}" for n in range(1, ways + 1))


def test_a_controller_whose_ground_is_open_is_told_so_but_where_every_current_comes_back_through_a_pin() -> None:
    bus = bench(("A1", "arduino-nano"), ("D1", "led-5mm"))
    assert bus.dispatch("net.add", AddNetPayload(name="X", nodes=(NetNode("A1", "5"), NetNode("D1", "1")))).ok
    # The LED's other lead goes nowhere, and this is the one thing that says so.
    assert [one.refs for one in run_erc(bus.document, LOOKUP) if one.rule == "supply-unconnected"] == [("A1",)]
    bus = bench(("A1", "arduino-nano"), ("U1", "sa56-11"), ("U2", "dht22"))
    connect(bus, "U1")
    assert not [one for one in run_erc(bus.document, LOOKUP) if "A1" in one.refs]
    assert bus.dispatch("net.add", AddNetPayload(name="DATA", nodes=(NetNode("A1", "25"), NetNode("U2", "2")))).ok
    assert ("A1",) in [one.refs for one in run_erc(bus.document, LOOKUP) if one.rule == "supply-unconnected"]
