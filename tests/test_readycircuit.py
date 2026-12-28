"""A ready circuit beside a controller (``readycircuit.joined``): wired to it in the step that
brings it."""

from __future__ import annotations

import pytest

from perfboard_studio.boardtester import board_test
from perfboard_studio.catalog import catalog_part
from perfboard_studio.command import CommandBus
from perfboard_studio.commands import AddNetPayload, AddPartPayload, ConnectPinsPayload
from perfboard_studio.erc import run_erc
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.model import NetNode
from perfboard_studio.powerup import bus_choices, fed, level_converter, power_choices, power_entry
from perfboard_studio.readycircuit import joined, with_controller
from perfboard_studio.signalpin import signal_choices, unjoined, waiting
from perfboard_studio.simulation import Simulation
from perfboard_studio.snippets import BUILTIN_SNIPPETS, plan_insert_snippet
from perfboard_studio.system import circuit_parts

from .test_powerup import LOOKUP, bench, nets

CHIPS = ("arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill")


def put(bus: CommandBus, id_: str) -> None:
    block = next(one for one in BUILTIN_SNIPPETS if one.id == id_)
    payload = joined(bus.document, LOOKUP, plan_insert_snippet(bus.document, block))
    result = bus.dispatch("snippet.insert", payload)
    assert result.ok, result


@pytest.mark.parametrize("chip", CHIPS)
@pytest.mark.parametrize("id_", [one.id for one in BUILTIN_SNIPPETS])
def test_it_is_what_the_offers_would_have_made_one_by_one(id_: str, chip: str) -> None:
    at_once, by_hand = bench(("U90", chip)), bench(("U90", chip))
    before = at_once.document
    put(at_once, id_)
    block = next(one for one in BUILTIN_SNIPPETS if one.id == id_)
    payload = fed(by_hand.document, LOOKUP, plan_insert_snippet(by_hand.document, block))
    assert by_hand.dispatch("snippet.insert", payload).ok
    for part in payload.parts:
        for one in (*signal_choices(by_hand.document, LOOKUP, part.ref)[:1], *bus_choices(by_hand.document, LOOKUP, part.ref)[:1]):
            assert by_hand.dispatch("part.power", one.payload).ok
    for part in payload.parts:
        if (between := level_converter(by_hand.document, LOOKUP, part.ref)) is not None:
            assert by_hand.dispatch("part.power", between).ok
    assert nets(at_once) == nets(by_hand)
    assert [(part.ref, part.value) for part in at_once.document.parts] == [
        (part.ref, part.value) for part in by_hand.document.parts]
    assert "part-not-joined" not in {one.rule for one in run_erc(at_once.document, LOOKUP)}
    at_once.undo()
    assert at_once.document == before


def test_with_no_controller_or_with_two_it_is_only_fed() -> None:
    block = next(one for one in BUILTIN_SNIPPETS if one.id == "thermometer")
    for parts in ((), (("U90", "arduino-nano"), ("U91", "raspberry-pi-pico"))):
        bus = bench(*parts)
        plan = plan_insert_snippet(bus.document, block)
        assert joined(bus.document, LOOKUP, plan) == fed(bus.document, LOOKUP, plan)


def test_two_ready_circuits_after_each_other_share_nothing_but_the_supply() -> None:
    bus = bench(("U90", "arduino-nano"))
    put(bus, "thermometer")
    put(bus, "distance-alarm")
    assert not run_erc(bus.document, LOOKUP)
    pins = [node for name, nodes in nets(bus).items() if name not in ("+5V", "GND") for node in nodes if node.startswith("U90.")]
    assert len(pins) == len(set(pins)) == 6
    (report,) = detect_mcus(bus.document, LOOKUP)
    run = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": board_test(report)})
    run.advance(6.0)
    said = run.chips["U90"].take_sent().decode()
    assert all(word in said for word in ("22.00 C", "answers at 0x3C", " cm", "beeps")) and not run.findings


def test_a_board_fed_from_12_volts_still_gives_its_5_to_what_waits_for_it() -> None:
    bus = bench(("J9", "power-terminal-2"))
    put(bus, "thermometer")
    ground = next(net for net in bus.document.nets if net.name == "GND")
    assert bus.dispatch("net.add", AddNetPayload(name="+12V", net_class="power", nodes=(NetNode("J9", "1"),))).ok
    assert bus.dispatch("net.connect", ConnectPinsPayload(id=ground.id, nodes=(NetNode("J9", "2"),))).ok
    payload = with_controller(bus.document, LOOKUP, "arduino-nano")
    assert payload is not None and bus.dispatch("snippet.insert", payload).ok
    wired = nets(bus)
    (nano,) = (part for part in circuit_parts(bus.document) if "NANO" in part.value.upper())
    vin, five = (next(pin for pin, name in nano.pin_names if name == said) for said in ("VIN", "+5V"))
    assert f"{nano.ref}.{vin}" in wired["+12V"] and f"{nano.ref}.{five}" in wired["+5V"]
    assert not run_erc(bus.document, LOOKUP)


@pytest.mark.parametrize("chip", CHIPS)
@pytest.mark.parametrize("id_", ["thermometer", "distance-alarm", "mp3-player", "npn-relay-driver", "stepper-a4988",
                                 "light-divider", "debounced-button", "plant-watering", "temperature-logger",
                                 "eight-leds", "four-digits", "scrolling-text", "warm-fan", "feel-ahead", "motion-light", "keypad-lock", "card-gate",
                                 "traffic-light", "parking-sensor", "button-lamp", "knob-servo", "robot-arm", "running-lights", "level-bar",
                                 "desk-clock", "thermostat", "dark-lamp", "remote-lamp", "reaction-game",
                                 "rainbow-strip", "robot-car", "led-dimmer", "motor-speed",
                                 "power-meter", "oven-thermometer", "door-alarm", "tank-filler", "doorbell", "dice", "pulse-meter", "door-opener", "phone-lamp", "phone-relays", "phone-robot"])
def test_a_controller_put_in_afterwards_takes_what_waits_for_one(id_: str, chip: str) -> None:
    bus = bench()
    put(bus, id_)
    assert waiting(bus.document, LOOKUP)
    before = bus.document
    payload = with_controller(bus.document, LOOKUP, chip)
    if (id_, chip) == ("robot-arm", "raspberry-pi-pico"):
        assert payload is None, "a Pico has three analog inputs for its four knobs"
        return
    assert payload is not None
    assert bus.dispatch("snippet.insert", payload).ok
    left = {one.rule for one in run_erc(bus.document, LOOKUP)}
    assert left <= ({"no-power-entry"} if id_ in ("stepper-a4988", "plant-watering", "robot-car", "phone-robot", "motor-speed", "tank-filler") else set())
    assert waiting(bus.document, LOOKUP) == () and with_controller(bus.document, LOOKUP, chip) is None
    if id_ == "thermometer":
        # All of it runs on 3.3 V too, and nothing gave it 5 yet.
        assert ("+5V" in nets(bus)) == (chip == "arduino-nano") and ("3V3" in nets(bus)) == (chip != "arduino-nano")
    bus.undo()
    assert bus.document == before


@pytest.mark.parametrize("chip", ["sparkfun-pro-micro", "seeed-xiao-esp32c3", "seeed-xiao-rp2040", "nodemcu-devkit-1.0"])
@pytest.mark.parametrize("id_", ["thermometer", "distance-shake", "button-lamp", "plant-watering"])
def test_a_small_board_with_a_usb_gives_its_supply_and_shares_its_ground(id_: str, chip: str) -> None:
    bus = bench()
    put(bus, {"distance-shake": "feel-ahead"}.get(id_, id_))
    payload = with_controller(bus.document, LOOKUP, chip)
    assert payload is not None and bus.dispatch("snippet.insert", payload).ok
    left = {one.rule for one in run_erc(bus.document, LOOKUP)}
    # A Pro Micro's VCC is 5 V on one and 3.3 V on another, so nobody says it feeds the +5V.
    assert left <= ({"no-power-entry"} if id_ == "plant-watering" or chip == "sparkfun-pro-micro" else set())
    grounds = [net for net in bus.document.nets if net.net_class == "ground"]
    (board,) = (part.ref for part in circuit_parts(bus.document) if part.footprint_id == catalog_part(chip).footprint_id)  # type: ignore[union-attr]
    assert len(grounds) == 1 and board in {node.component_ref for node in grounds[0].nodes}


@pytest.mark.parametrize(("first", "second"), [("parking-sensor", "robot-car"), ("card-gate", "two-motors")])
def test_a_motor_driver_beside_another_circuit_takes_the_pins_that_are_left(first: str, second: str) -> None:
    """Fewer than four of a Nano's that set a speed are: the rest are plain ones, and none is taken twice."""
    bus = bench(("U90", "arduino-nano"))
    put(bus, first)
    put(bus, second)
    assert not unjoined(bus.document, LOOKUP)


@pytest.mark.parametrize("chip", ["esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill"])
@pytest.mark.parametrize(("first", "second"), [("distance-alarm", "eight-leds"), ("distance-alarm", "plant-watering"),
                                               ("phone-robot", "stepper-a4988"), ("door-alarm", "thermometer")])
def test_what_runs_on_3v3_goes_on_that_beside_a_circuit_that_brought_5_v(first: str, second: str, chip: str) -> None:
    """At 5 V it would not hear a 3.3 V pin, or would put too much on one."""
    bus = bench(("U90", chip))
    put(bus, first)
    put(bus, second)
    assert not unjoined(bus.document, LOOKUP)
    assert "part-not-joined" not in {one.rule for one in run_erc(bus.document, LOOKUP)}
    bus.undo()
    bus.undo()
    assert len(bus.document.parts) == 1


def test_a_circuit_that_needs_no_controller_is_offered_none() -> None:
    for id_ in ("night-light", "ne555-astable", "reg-7805", "ac-5v", "led-indicator", "rev-polarity-pfet"):
        bus = bench()
        put(bus, id_)
        assert waiting(bus.document, LOOKUP) == () and with_controller(bus.document, LOOKUP, "arduino-nano") is None


@pytest.mark.parametrize("part", ["hc-05", "rc522-module", "lcd-1602-i2c", "servo-header", "hc-sr04", "dht22", "lcd-1602",
                                  "ws2812b-strip"])
def test_a_lone_module_is_given_a_controller_that_powers_it(part: str) -> None:
    bus = bench(("U1", part))
    payload = with_controller(bus.document, LOOKUP, "arduino-nano")
    assert payload is not None and bus.dispatch("snippet.insert", payload).ok
    assert not run_erc(bus.document, LOOKUP)


@pytest.mark.parametrize(("id_", "answers"), [
    ("plant-watering", ("Water pump 3V: runs", "Soil Moisture: ")),
    ("warm-fan", ("Fan 5V: runs",)),
    ("feel-ahead", ("Vibration motor: runs",)),
    ("temperature-logger", ("22.00 C", "answers at 0x68", "reads its card")),
    ("eight-leds", ("74HC595: one output after another",)),
    ("four-digits", ("MAX7219: every other dot",)),
    ("scrolling-text", ("MAX7219 8x32: every other dot",)),
    ("motion-light", ("U1 HC-SR501: ", "J1 SRD-05VDC: clicks")),
    ("keypad-lock", ("answers at 0x27", "J3 SRD-05VDC: clicks")),
    ("card-gate", ("SERVO: turns", "RC522: answers")),
    ("traffic-light", ("D1: on", "D2: on", "D3: on", "SW1: HIGH"))])
def test_every_part_of_it_answers_the_board_s_own_test(id_: str, answers: tuple[str, ...]) -> None:
    bus = bench(("U90", "arduino-nano"))
    put(bus, id_)
    if (entry := power_entry(bus.document, LOOKUP)) is not None:
        assert bus.dispatch("snippet.insert", entry).ok
    assert not run_erc(bus.document, LOOKUP)
    (report,) = detect_mcus(bus.document, LOOKUP)
    run = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": board_test(report)})
    run.advance(6.0)
    said = run.chips["U90"].take_sent().decode()
    assert all(word in said for word in answers) and not run.findings, said


def test_the_light_and_the_button_are_read_as_they_come() -> None:
    bus = bench(("U90", "arduino-nano"))
    put(bus, "light-divider")
    put(bus, "debounced-button")
    wired = nets(bus)
    assert "U90.24" in wired["LIGHT"] and "U90.9" in wired["BTN_OUT"], "A0 reads one and D2 the other"
    assert not run_erc(bus.document, LOOKUP)
    (report,) = detect_mcus(bus.document, LOOKUP)
    run = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": board_test(report)})
    run.advance(3.0)
    assert not run.findings
    said = run.chips["U90"].take_sent().decode()
    assert "R1" in said or "LIGHT" in said, said


def test_a_sensor_something_else_reads_or_on_more_than_the_pins_take_is_left_alone() -> None:
    block = next(one for one in BUILTIN_SNIPPETS if one.id == "light-divider")
    bus = bench(("U90", "esp32-devkitc"))
    assert bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, block)).ok
    # As it is drawn it is on 5 V, and the ESP32's pins take 3.3.
    ref = next(part.ref for part in bus.document.parts if part.value.upper().startswith("GL"))
    assert signal_choices(bus.document, LOOKUP, ref) == ()
    assert "part-not-joined" not in {one.rule for one in run_erc(bus.document, LOOKUP)}
    bus = bench(("U90", "arduino-nano"))
    put(bus, "night-light")
    assert "part-not-joined" not in {one.rule for one in run_erc(bus.document, LOOKUP)}


def test_a_transformer_s_supply_has_nothing_left_to_ask_for() -> None:
    bus = bench()
    put(bus, "ac-5v")
    assert not run_erc(bus.document, LOOKUP)
    run = Simulation(bus.document, LOOKUP, window=0.5)
    (supply,) = run.supplies
    assert (supply.volts, supply.hz) == (9.0, 50.0)
    run.advance(0.5)
    (lamp,) = run.lamps()
    out = run.reading("C3")
    assert not run.findings and not run.skipped and lamp.level > 0.1
    assert out is not None and out.volts == pytest.approx(5.0, abs=0.1)


def test_a_pump_with_nothing_to_run_it_is_said_and_a_cell_puts_it_right() -> None:
    bus = bench(("U90", "arduino-nano"))
    put(bus, "plant-watering")
    (found,) = run_erc(bus.document, LOOKUP)
    assert found.rule == "no-power-entry" and "+3V7" in found.message and found.refs == ("M1",)
    entry = power_entry(bus.document, LOOKUP)
    assert entry is not None and bus.dispatch("snippet.insert", entry).ok
    assert not run_erc(bus.document, LOOKUP)


def test_the_board_s_own_test_lights_eight_leds_in_turn_and_reads_eight_inputs() -> None:
    bus = bench(("U90", "arduino-nano"), ("U91", "mcp3008"))
    assert bus.dispatch("part.power", power_choices(bus.document, LOOKUP, "U91")[0].payload).ok
    (choice,) = signal_choices(bus.document, LOOKUP, "U91")
    assert bus.dispatch("part.power", choice.payload).ok
    # Its first input on its own supply and the second on ground.
    ids = {net.name: net.id for net in bus.document.nets}
    for name, pin in (("+5V", "1"), ("GND", "2")):
        assert bus.dispatch("net.connect", ConnectPinsPayload(id=ids[name], nodes=(NetNode("U91", pin),))).ok
    put(bus, "eight-leds")
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert {one.kind for one in report.devices} == {"channels", "shift"}
    run = Simulation(bus.document, LOOKUP, window=0.05, programs={"U90": board_test(report)})
    leds = [part.ref for part in bus.document.parts if part.value == "Red LED"]
    lit: list[str] = []
    while run.time < 3.0:
        run.advance(run.time + 0.05)
        on = [ref for ref in leds if (run.reading(ref).amps or 0) > 1e-3]
        assert len(on) <= 2
        lit += [ref for ref in on if ref not in lit]
    said = run.chips["U90"].take_sent().decode()
    assert lit == leds and "MCP3008: 1023 0 " in said and not run.findings, (lit, said)


@pytest.mark.parametrize("id_", ["led-indicator", "light-divider", "mp3-player", "temperature-logger", "eight-leds"])
def test_a_ready_circuit_alone_is_said_to_want_power_and_not_a_better_spelling(id_: str) -> None:
    bus = bench()
    put(bus, id_)
    assert [one.rule for one in run_erc(bus.document, LOOKUP)] == ["no-power-entry"]
    entry = power_entry(bus.document, LOOKUP)
    assert entry is not None and bus.dispatch("snippet.insert", entry).ok
    # A socket has 5 V, and the logger's clock and sensor are on 3.3.
    assert [one.message[:21] for one in run_erc(bus.document, LOOKUP)] == (
        ["Nothing brings +3V3 on"[:21]] if id_ == "temperature-logger" else [])


def test_a_supply_spelled_two_ways_is_still_called_that() -> None:
    bus = bench()
    put(bus, "led-indicator")
    assert bus.dispatch("part.add", AddPartPayload(ref="R9", footprint_id="r-axial-4", value="1k")).ok
    assert bus.dispatch("net.add", AddNetPayload(name="5V", net_class="power", nodes=(NetNode("R9", "1"),))).ok
    said = [one.message.split(" reaches")[0] for one in run_erc(bus.document, LOOKUP) if one.rule == "single-pin-net"]
    assert "+5V" in said and "5V" in said


@pytest.mark.parametrize(("id_", "said"), [
    ("npn-relay-driver", "TRIG reaches only R1 pin 1, so nothing switches Q1 yet."),
    ("mosfet-lowside", "CTRL reaches only R1 pin 1, so nothing switches Q1 yet."),
    ("li-ion-5v", "+5V comes from U2 pin 3 and nothing runs on it yet."),
    ("ne555-astable", "OUT comes out of U1 pin 3 and leads nowhere yet."),
])
def test_what_a_ready_circuit_alone_still_wants_is_said_as_it_is(id_: str, said: str) -> None:
    bus = bench()
    put(bus, id_)
    (found,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "single-pin-net"]
    assert found.message.startswith(said)


def test_a_controller_beside_a_motor_s_own_battery_shares_its_ground() -> None:
    bus = bench()
    put(bus, "two-motors")
    entry = power_entry(bus.document, LOOKUP)
    assert entry is not None and bus.dispatch("snippet.insert", entry).ok
    made = with_controller(bus.document, LOOKUP, "arduino-nano")
    assert made is not None and bus.dispatch("snippet.insert", made).ok
    nets = {net.name: {node.component_ref for node in net.nodes} for net in bus.document.nets}
    assert "U2" in nets["GND"] and "U2" not in nets["+3V7"]
    assert not run_erc(bus.document, LOOKUP)


@pytest.mark.parametrize("chip", CHIPS)
def test_what_a_transistor_switches_is_said_to_want_its_supply_with_a_controller_there(chip: str) -> None:
    bus = bench()
    put(bus, "mosfet-lowside")
    made = with_controller(bus.document, LOOKUP, chip)
    assert made is not None and bus.dispatch("snippet.insert", made).ok
    (found,) = run_erc(bus.document, LOOKUP)
    assert found.rule == "no-power-entry" and found.message.startswith("Nothing brings +12V onto the board")
    # The load on its connector, across the diode, takes it as well.
    ends = {net.name: net for net in bus.document.nets}
    low = next(net for net in bus.document.nets if {node.component_ref for node in net.nodes} == {"D1", "Q1"})
    assert bus.dispatch("part.add", AddPartPayload(ref="J5", footprint_id="hdr-1x2", value="LOAD")).ok
    for net, pin in ((ends["+12V"], "1"), (low, "2")):
        assert bus.dispatch("net.connect", ConnectPinsPayload(id=net.id, nodes=(NetNode("J5", pin),))).ok
    assert [one.rule for one in run_erc(bus.document, LOOKUP)] == ["no-power-entry"]
    entry = power_entry(bus.document, LOOKUP)
    assert entry is not None and bus.dispatch("snippet.insert", entry).ok
    assert not run_erc(bus.document, LOOKUP)


@pytest.mark.parametrize("chip", CHIPS)
def test_a_stepper_driver_goes_with_every_controller_on_the_voltage_it_talks_at(chip: str) -> None:
    bus = bench()
    put(bus, "stepper-a4988")
    made = with_controller(bus.document, LOOKUP, chip)
    assert made is not None and bus.dispatch("snippet.insert", made).ok
    logic = next(net.name for net in bus.document.nets if NetNode("U1", "14") in net.nodes)
    assert logic == ("+5V" if chip == "arduino-nano" else "3V3")


def test_a_circuit_made_to_stand_between_two_others_is_not_told_of_a_wrong_label() -> None:
    bus = bench()
    put(bus, "rev-polarity-pfet")
    alone = [one.message.split(",")[0] for one in run_erc(bus.document, LOOKUP) if one.rule == "single-pin-net"]
    assert alone == ["VIN reaches only Q1 pin 2", "VPROT reaches only Q1 pin 3", "GND reaches only R1 pin 2"]
    put(bus, "i2c-pullups")
    said = [one.message for one in run_erc(bus.document, LOOKUP) if one.rule == "single-pin-net"]
    assert [one.split(",")[0] for one in said if "a supply with nothing else on it yet" in one] == [
        "VIN reaches only Q1 pin 2", "VPROT reaches only Q1 pin 3"]
    assert [one for one in said if "held up" in one] == [
        f"{line} is held up by {ref} and nothing else is on it yet." for line, ref in (("SDA", "R2"), ("SCL", "R3"))]
    assert not [one for one in said if "usual cause" in one]


@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkit-v1", "raspberry-pi-pico", "blue-pill"])
@pytest.mark.parametrize("part", [
    "sa56-11", "sc56-11", "tcrt5000", "ec11-encoder", "buzzer-passive-12mm", "ky-009-rgb-led", "ky-016-rgb-led",
    "ky-011-two-colour-led", "led-bargraph-10"])
def test_a_plain_part_that_shows_or_says_nothing_alone_is_joined_whole_to_any_controller(part: str, chip: str) -> None:
    bus = bench(("X1", part))
    assert waiting(bus.document, LOOKUP) == ("X1",)
    made = with_controller(bus.document, LOOKUP, chip)
    assert made is not None and bus.dispatch("snippet.insert", made).ok
    assert [f.message for f in run_erc(bus.document, LOOKUP) if f.severity == "error"] == []
    assert waiting(bus.document, LOOKUP) == ()
    assert any(node.component_ref == "X1" for net in bus.document.nets for node in net.nodes)


def test_a_tmc2209_gets_a_controller_whose_own_test_turns_it() -> None:
    """Its motor is on its own terminal, so what is seen is the count: 200 eighths of a step are 45 degrees."""
    bus = bench(("J1", "adafruit-tmc2209"))
    made = with_controller(bus.document, LOOKUP, "arduino-nano")
    assert made is not None and bus.dispatch("snippet.insert", made).ok
    assert not run_erc(bus.document, LOOKUP)
    (report,) = detect_mcus(bus.document, LOOKUP)
    simulation = Simulation(bus.document, LOOKUP, wiring="circuit", programs={report.ref: board_test(report)})
    furthest, said = 0.0, b""
    for step in range(1, 40):
        simulation.advance(step / 10)
        furthest = max(furthest, abs(simulation.reading("J1").turned or 0.0))
        said += simulation.chips[report.ref].take_sent()
    assert furthest == pytest.approx(45, abs=1) and b"TMC2209: turns" in said
    assert "steps-while-off" not in {finding.code for finding in simulation.findings}


def test_four_digits_are_lit_through_a_max7219() -> None:
    bus = bench(("U90", "arduino-nano"))
    put(bus, "four-digits")
    (report,) = detect_mcus(bus.document, LOOKUP)
    run = Simulation(bus.document, LOOKUP, wiring="circuit", programs={"U90": board_test(report)})
    shown = next(part.ref for part in bus.document.parts if part.value == "CC56-12")
    lit: set[str] = set()
    for step in range(1, 9):
        run.advance(step / 10)
        lit |= {lamp.which for lamp in run.lamps() if lamp.ref == shown and lamp.level > 0.05}
    assert len(lit) >= 16, lit


def test_the_adjustable_regulator_runs_from_twelve_volts_and_its_knob_is_of_use_all_the_way() -> None:
    bus = bench()
    put(bus, "reg-lm317")
    entry = power_entry(bus.document, LOOKUP)
    assert entry is not None and bus.dispatch("snippet.insert", entry).ok
    run = Simulation(bus.document, LOOKUP)
    assert [one.volts for one in run.supplies] == [12.0]
    out = run.node_of("U1", "2")
    assert out is not None
    given = []
    for place in (0.1, 0.4, 0.7):
        run.set_control("RV1", place)
        run.advance(run.time + 0.3)
        given.append(run.volts[out])
    assert sorted(given) == given == pytest.approx([1.25 * (1 + 2000 * share / 240) for share in (0.1, 0.4, 0.7)], rel=0.05)
    assert not run.findings
