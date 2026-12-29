"""A program that does what a circuit is for: found by the circuit, and doing it in the simulator."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from perfboard_studio import jobs
from perfboard_studio.boardtester import job_program
from perfboard_studio.catalog import catalog_part
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    AddNetPayload,
    AddPartPayload,
    ConnectPinsPayload,
    DisconnectPinsPayload,
    create_document_id_generator,
    create_standard_registry,
)
from perfboard_studio.firmware import McuReport, detect_mcus
from perfboard_studio.jobs import (
    FILL_S,
    JOB_HINTS,
    JOB_NAMES,
    WAYS,
    Job,
    find_job,
    find_jobs,
    job_sketch,
)
from perfboard_studio.leadwiring import PWM
from perfboard_studio.model import NetNode
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.powerup import bus_choices, power_entry
from perfboard_studio.readycircuit import with_controller
from perfboard_studio.signalpin import signal_choices
from perfboard_studio.simbus import DotScreen, Lights
from perfboard_studio.simi2c import Ds3231
from perfboard_studio.simlcd import LcdScreen, character
from perfboard_studio.simparts import digits_shown
from perfboard_studio.simulation import Simulation
from perfboard_studio.system import circuit_parts
from perfboard_studio.ui import jobwords

from .test_powerup import LOOKUP, bench, choices
from .test_readycircuit import put

CIRCUITS = {
    "traffic-light": "traffic-light", "keypad-lock": "keypad-lock", "card-gate": "card-gate",
    "plant-watering": "plant-watering", "motion-light": "motion-lamp", "distance-alarm": "distance-alarm",
    "thermometer": "thermometer", "parking-sensor": "parking-aid", "button-lamp": "button-switch",
    "knob-servo": "knob-servo", "robot-arm": "knob-servos", "running-lights": "running-light", "level-bar": "level-bar",
    "eight-leds": "running-light", "four-digits": "stopwatch", "scrolling-text": "scrolling-text", "warm-fan": "warm-fan", "feel-ahead": "distance-shake", "desk-clock": "clock", "thermostat": "thermostat",
    "dark-lamp": "dark-lamp", "remote-lamp": "remote-lamp", "reaction-game": "reaction-game",
    "rainbow-strip": "rainbow-strip", "two-motors": "robot-drive", "robot-car": "robot-avoid",
    "stepper-a4988": "stepper-turn", "mp3-player": "music-player",
    "led-dimmer": "knob-dimmer", "motor-speed": "knob-dimmer", "power-meter": "power-meter", "oven-thermometer": "hot-thermometer",
    "door-alarm": "door-alarm", "tank-filler": "tank-filler", "doorbell": "doorbell", "dice": "dice", "pulse-meter": "pulse-meter",
    "door-opener": "door-opener",
    "temperature-logger": "temperature-logger",
    "phone-lamp": "phone-lamp", "phone-robot": "phone-robot", "phone-relays": "phone-relays",
}


def given(id_: str, chip: str = "arduino-nano") -> CommandBus:
    """A ready circuit with a controller and whatever brings its power in."""
    bus = bench()
    put(bus, id_)
    payload = with_controller(bus.document, LOOKUP, chip)
    assert payload is not None and bus.dispatch("snippet.insert", payload).ok
    if (entry := power_entry(bus.document, LOOKUP)) is not None:
        assert bus.dispatch("snippet.insert", entry).ok
    return bus


def job_of(bus: CommandBus) -> tuple[Job, McuReport]:
    (report,) = detect_mcus(bus.document, LOOKUP)
    job = find_job(bus.document, report)
    assert job is not None
    return job, report


class Bench:
    """A circuit doing its job, and what it has said so far."""

    def __init__(self, bus: CommandBus, expected: frozenset[str] = frozenset()) -> None:
        self.expected = expected
        job, report = job_of(bus)
        program = job_program(job, report)
        assert program is not None and program.name == f"job-{job.id}"
        self.chip = report.ref
        self.run = Simulation(bus.document, LOOKUP, window=0.5, programs={report.ref: program})
        self.at = 0.0

    def after(self, seconds: float) -> list[str]:
        self.at += seconds
        self.run.advance(self.at)
        assert {one.code for one in self.run.findings} <= self.expected
        return self.run.chips[self.chip].take_sent().decode().split("\r\n")[:-1]

    def turn(self, key: str, value: float) -> None:
        self.run.set_control(key, value)


@pytest.mark.parametrize(("circuit", "job"), CIRCUITS.items())
@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill"])
def test_a_ready_circuit_is_known_for_what_it_does(circuit: str, job: str, chip: str) -> None:
    if circuit == "rainbow-strip" and chip in ("raspberry-pi-pico", "blue-pill"):
        # Its bits are timed for an AVR and for an ESP32.
        bus = given(circuit, chip)
        assert find_job(bus.document, detect_mcus(bus.document, LOOKUP)[0]) is None
        return
    if (circuit, chip) == ("robot-arm", "raspberry-pi-pico"):
        return  # Three analog inputs for four knobs: that one is not offered.
    found, report = job_of(given(circuit, chip))
    assert found.id == job
    text = job_sketch(found, report, "My board")
    assert text.count("void loop() {") == 1 and re.search(
        rf"\b{WAYS[found.way][1]}\((PIN_|rows_|LEDS|KNOBS|\);)", text[text.index("void loop() {"):])
    assert "My board" in text and "{" not in found.says()
    # Nothing is in it that nothing calls: the parts' own tests are left out.
    for name in re.findall(r"^(?:void|bool|byte|char|float|int|unsigned long)\*? \*?(\w+)\(", text, re.MULTILINE):
        assert name in ("setup", "loop") or len(re.findall(rf"\b{name}\(", text)) > 1, name
    assert "watch(" not in text.replace("stopwatch(", "")
    # The ready program is for an Arduino's chip only; the sketch is for all of them.
    assert (job_program(found, report) is not None) == (chip == "arduino-nano")


_MAKES = re.compile(r"^[A-Za-z][\w ]*[ *&]([a-z]\w+)\([^;]*\) \{$", re.MULTILINE)


@pytest.mark.parametrize("circuit", CIRCUITS)
def test_a_sketch_holds_every_function_it_calls(circuit: str) -> None:
    """The simulator runs these ready built, so one that is missing shows on somebody's computer only."""
    bus = given(circuit)
    (report,) = detect_mcus(bus.document, LOOKUP)
    job = find_job(bus.document, report)
    assert job is not None
    sketch = job_sketch(job, report)
    ours = {name for code, _called in WAYS.values() for piece in code for name in _MAKES.findall(piece)}
    assert {"readAir", "figures", "oledLine"} <= ours
    assert not (ours & set(re.findall(r"\b([a-z]\w+)\(", sketch))) - set(_MAKES.findall(sketch))


def test_every_name_and_hint_is_somebody_s() -> None:
    assert {way.removesuffix("-oled").removesuffix("-lcd").replace("shift-lights", "running-light") for way in WAYS} == set(JOB_NAMES)
    assert {hint.removesuffix("-button").removesuffix("-knob").removesuffix("-motor").removesuffix("-sensor") for hint in JOB_HINTS} == set(JOB_NAMES)


def test_the_window_has_a_word_for_each() -> None:
    assert jobwords.job_names() == JOB_NAMES and jobwords.job_hints() == JOB_HINTS
    job, _report = job_of(given("keypad-lock"))
    assert jobwords.said(job) == ("Run the door lock", job.says()) and jobwords.sends(job) is None


@pytest.mark.parametrize(("circuit", "way"), [("phone-lamp", "_PHONE_LAMP"), ("phone-robot", "_PHONE_ROBOT"),
                                                 ("phone-relays", "_PHONE_RELAYS")])
def test_every_letter_there_is_a_button_for_is_one_its_program_knows(circuit: str, way: str) -> None:
    job, _report = job_of(given(circuit))
    told = jobwords.sends(job)
    assert told is not None and told[0] == "J1"
    letters = "".join(letter for letter, _words in told[1])
    assert jobwords.steers(job) == (circuit == "phone-robot")
    known = {"phone-lamp": "01", "phone-robot": "FBLRS", "phone-relays": "01234"}[circuit]
    assert sorted(letters) == sorted(known)
    assert circuit == "phone-relays" or all(one in getattr(jobs, way) for one in letters)


@pytest.mark.parametrize("id_", ["night-light", "npn-relay-driver", "light-divider"])
def test_a_circuit_that_says_nothing_of_a_purpose_has_no_job(id_: str) -> None:
    bus = bench(("U90", "arduino-nano"))
    put(bus, id_)
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert find_job(bus.document, report) is None


@pytest.mark.parametrize(("first", "second"), [
    ("traffic-light", "led-dimmer"), ("doorbell", "power-meter"), ("robot-car", "phone-lamp"), ("phone-robot", "phone-lamp"),
    ("door-opener", "dice"), ("desk-clock", "pulse-meter"), ("button-lamp", "phone-relays"), ("mp3-player", "motor-speed"),
    ("parking-sensor", "robot-car"), ("eight-leds", "reaction-game"), ("stepper-a4988", "doorbell"),
    ("keypad-lock", "phone-relays")])
def test_two_circuits_on_one_controller_have_a_job_each(first: str, second: str) -> None:
    """Each says it is nothing beside parts it does not know, but those are the other's."""
    for one, other in ((first, second), (second, first)):
        bus = given(one)
        put(bus, other)
        (report,) = detect_mcus(bus.document, LOOKUP)
        found = find_jobs(bus.document, report)
        assert sorted(job.id for job in found) == sorted((CIRCUITS[first], CIRCUITS[second]))
        assert find_job(bus.document, report) == found[0]
        worked = [ref for job in found for ref in {one.ref for one in job.devices} | set(job.pins)]
        assert len(worked) == len(set(worked)), "no part and no pin is in both"
        for job in found:
            program = job_program(job, report)
            assert program is not None
            run = Simulation(bus.document, LOOKUP, window=0.2, programs={report.ref: program})
            run.advance(0.4)
            # The second one's motor has a battery of its own, which is not drawn here.
            assert not run.lost and {one.code for one in run.findings} <= {"rail-unfed"}


def test_a_circuit_by_itself_has_one_job_and_a_part_nothing_knows_leaves_it_that() -> None:
    bus = given("doorbell")
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert [job.id for job in find_jobs(bus.document, report)] == ["doorbell"]
    bus = given("robot-car")
    put(bus, "button-lamp")
    put(bus, "traffic-light")
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert {job.id for job in find_jobs(bus.document, report)} == {"robot-avoid", "button-switch", "traffic-light"}


def test_a_relay_that_pulls_in_on_low_is_let_go_before_and_after_its_pin_is_an_output() -> None:
    """Before, so that an Arduino never pulls it; after, as an ESP32 does not listen until then."""
    text = job_sketch(*job_of(given("keypad-lock", "esp32-devkitc")))
    before, _pin, after = text.partition("pinMode(PIN_J3_IN, OUTPUT);")
    assert "digitalWrite(PIN_J3_IN, HIGH);" in before and "digitalWrite(PIN_J3_IN, HIGH);" in after


def test_the_traffic_light_goes_round_and_the_button_shortens_its_green() -> None:
    bench_ = Bench(given("traffic-light"))
    assert bench_.after(5.5) == ["red", "green"]
    bench_.turn("SW1", 1.0)
    assert bench_.after(2.0) == ["somebody wants to cross", "yellow"]
    bench_.turn("SW1", 0.0)
    assert bench_.after(2.0) == ["red"]
    # Left alone, green is eight seconds.
    assert bench_.after(5.0) == ["green"] and bench_.after(6.5) == [] and bench_.after(1.5) == ["yellow"]


def example(name: str) -> CommandBus:
    text = (Path(__file__).resolve().parents[1] / "examples" / f"{name}.perf").read_text(encoding="utf-8")
    document = parse_document_or_throw(text)
    return CommandBus(document, create_standard_registry(), CommandContext(create_document_id_generator(document)))


def lit(bench_: Bench) -> set[str]:
    return {lamp.ref for lamp in bench_.run.lamps() if lamp.level > 0.05}


def test_a_press_switches_the_relay_and_the_next_one_switches_it_back() -> None:
    """The boards somebody has opened as an example, whose LED says what the relay is."""
    bench_ = Bench(example("nano-relay"))
    bench_.after(0.3)
    for said, state in (("switched on", "energised"), ("switched off", "released")):
        bench_.turn("SW1", 1.0)
        assert bench_.after(0.3) == [said] and bench_.run.reading("K1").state == state
        assert ("D2" in lit(bench_)) == (state == "energised")
        bench_.turn("SW1", 0.0)
        assert bench_.after(0.3) == [] and bench_.run.reading("K1").state == state


def test_the_lights_run_and_the_button_has_them_all_on() -> None:
    bench_ = Bench(example("led-heart"))
    seen = []
    for _moment in range(12):
        bench_.after(0.12)
        seen += [ref for ref in lit(bench_) if ref not in seen]
    assert len(seen) == 12
    bench_.turn("SW1", 1.0)
    bench_.after(0.4)
    assert len(lit(bench_)) == 12


def with_a_button(bus: CommandBus) -> CommandBus:
    button = catalog_part("tact-6x6")
    assert button is not None
    assert bus.dispatch("part.add", AddPartPayload(
        ref="SW1", footprint_id=button.footprint_id, value=button.placed_value, pin_names=button.pin_names,
        symbol=button.symbol)).ok
    assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, "SW1")[0].payload).ok
    return bus


def figures_of(bench_: Bench) -> str:
    bench_.after(0.1)  # What was shown before it is averaged out.
    return digits_shown({lamp.which: lamp.level for lamp in bench_.run.lamps() if lamp.ref == "U2"}, 4)


def test_eight_lights_on_a_shift_register_go_up_and_down() -> None:
    bench_ = Bench(with_a_button(given("eight-leds")))
    seen: list[str] = []
    for _moment in range(76):
        bench_.after(0.025)
        now = "".join(sorted(ref[1:] for ref in lit(bench_)))
        if len(now) == 1 and now not in seen[-1:]:
            seen.append(now)
    assert "".join(seen).startswith("12345678765432123")
    bench_.turn("SW1", 1.0)
    bench_.after(0.4)
    assert len(lit(bench_)) == 8


def test_the_fan_runs_from_28_degrees_until_it_is_26() -> None:
    bench_ = Bench(given("warm-fan"))
    warm = next(one for one in bench_.run.controls if one.ref == "U1" and one.kind == "temperature")
    for degrees, runs in ((24.0, False), (27.5, False), (28.5, True), (27.0, True), (25.5, False)):
        bench_.turn(warm.key, (degrees + 20.0) / 120.0)
        said = bench_.after(4.5)
        gate = bench_.run.volts[bench_.run.node_of("Q1", "1")]
        assert (gate > 4.0) is runs, (degrees, gate, said)


def test_the_motor_shakes_faster_the_nearer_it_is() -> None:
    bench_ = Bench(given("feel-ahead"))
    gate = bench_.run.node_of("Q1", "1")

    def shakes(value: float) -> int:
        bench_.turn("U1", value)
        bench_.after(0.7)
        many, was = 0, False
        for _ in range(100):
            bench_.after(0.02)
            on = bench_.run.volts[gate] > 2.5
            many, was = many + (on and not was), on
        return many

    far, some, near = shakes(1.0), shakes(0.4), shakes(0.1)
    assert far == 0 < some < near, (far, some, near)


def test_words_run_over_four_matrices_and_others_are_typed() -> None:
    bus = given("scrolling-text")
    (report,) = detect_mcus(bus.document, LOOKUP)
    (job,) = find_jobs(bus.document, report)
    assert jobwords.writes(job) and jobwords.sends(job) is None
    program = job_program(job, report)
    assert program is not None
    run = Simulation(bus.document, LOOKUP, window=0.3, programs={report.ref: program})

    def seen(until: float) -> list[tuple[int, ...]]:
        """What the display showed, one look for each step of it."""
        looks: list[tuple[int, ...]] = []
        while run.time < until:
            run.advance(run.time + 0.02)
            screen = run.screen("J1")
            assert isinstance(screen, DotScreen) and screen.width == 32
            if not looks or tuple(screen.pages) != looks[-1]:
                looks.append(tuple(screen.pages))
        return looks

    hello = (0x7F, 0x08, 0x08, 0x08, 0x7F, 0, 0x7F, 0x49, 0x49, 0x49, 0x41, 0)
    looks = seen(2.0)
    assert any(look[at:at + 12] == hello for look in looks for at in range(20)), "HE, the first of it on the left"
    first = [next(at for at in range(32) if look[at]) for look in looks if any(look) and not look[0]]
    assert first == sorted(first, reverse=True) and len(set(first)) > 20, "from right to left, a dot at a time"
    run.chips[report.ref].send(b"Hi ~\r\n")
    looks = seen(4.0)
    assert run.chips[report.ref].take_sent() == b"Hi ~\r\n"
    assert any(look[at:at + 9] == (0x7F, 0x08, 0x08, 0x08, 0x7F, 0, 0, 0x44, 0x7D) for look in looks for at in range(20))
    # The letters Turkish has besides, each two bytes on the wire, and one that is not in there.
    run.chips[report.ref].send("ışĞé→\n".encode())
    looks = seen(6.0)
    assert run.chips[report.ref].take_sent() == "ışĞ\r\n".encode()
    assert any(look[at:at + 17] == (0, 0x44, 0x7C, 0x40, 0, 0, 0x48, 0x54, 0xD4, 0x54, 0x20, 0, 0x38, 0x45, 0x46, 0x55, 0x34)
               for look in looks for at in range(16))
    # A line longer than there is room for ends where the room does.
    run.chips[report.ref].send(b"x" * 50)
    seen(6.2)
    run.chips[report.ref].send(b"y" * 30 + b"\n")
    seen(6.4)
    assert run.chips[report.ref].take_sent() == b"x" * 50 + b"y" * 10 + b"\r\n"


def test_the_stopwatch_counts_and_the_button_starts_it_again() -> None:
    bench_ = Bench(with_a_button(given("four-digits")))
    assert bench_.after(2.4) == ["0:00", "0:01", "0:02"]
    assert figures_of(bench_) == "00.02"
    bench_.after(58.8)
    assert figures_of(bench_) == "01.01"
    bench_.turn("SW1", 1.0)
    bench_.after(0.2)
    bench_.turn("SW1", 0.0)
    assert bench_.after(1.3)[-1] == "0:01" and figures_of(bench_) == "00.01"


def test_the_parking_sensor_is_no_traffic_light() -> None:
    bench_ = Bench(example("parking-sensor"))
    control = next(one for one in bench_.run.controls if one.key == "U1")
    seen = {}
    for where in (0.03, control.value, 1.0):
        bench_.turn("U1", where)
        said = bench_.after(1.5)[-1]
        colours = {lamp.ref: lamp.colour for lamp in bench_.run.lamps()}
        seen[tuple(sorted(str(colours[ref]) for ref in lit(bench_)))] = float(said.split()[0])
    assert seen[("red",)] < 30 and all(value > 100 for key, value in seen.items() if key == ("green",))
    assert len(seen) >= 2


@pytest.mark.parametrize("name", ["nano-relay", "led-heart", "parking-sensor", "room-thermometer", "relay-and-supply"])
def test_an_examples_sketch_is_whole(name: str) -> None:
    job, report = job_of(example(name))
    text = job_sketch(job, report, name)
    call = text.split("void loop() {\n  ")[1].split("(")[0]
    given, wanted = (one.split(")")[0].count(",") for one in (
        text.split(f"  {call}(")[-1], re.split(rf"\n(?:void|float) {call}\(", text)[1]))
    assert given == wanted


def test_the_lock_opens_on_its_code_and_on_no_other() -> None:
    bench_ = Bench(given("keypad-lock"))
    assert bench_.after(0.5) == ["type the code"]

    def types(code: str) -> list[str]:
        said = []
        for key in code:
            bench_.turn(f"J1 {key}", 1.0)
            said += bench_.after(0.3)
            bench_.turn(f"J1 {key}", 0.0)
            said += bench_.after(0.2)
        return said

    assert types("1243") == ["wrong code"] and bench_.run.reading("J3").state == "released"
    assert bench_.after(3.0) == ["type the code"]
    assert types("1234") == ["open"] and bench_.run.reading("J3").state == "energised"
    assert bench_.after(3.0) == ["type the code"] and bench_.run.reading("J3").state == "released"


def test_the_gate_opens_for_the_first_card_it_saw() -> None:
    bench_ = Bench(given("card-gate"))
    assert bench_.after(1.0) == ["hold a card to the reader"]
    bench_.turn("J1", 1.0)
    assert bench_.after(0.3) == ["this card opens the gate from now on", "open"]
    bench_.turn("J1", 0.0)
    bench_.after(3.5)
    bench_.turn("J1", 2.0)
    assert bench_.after(0.5) == ["not this card"]
    bench_.turn("J1", 0.0)
    bench_.after(2.5)
    bench_.turn("J1", 1.0)
    assert bench_.after(0.5) == ["open"]


def test_the_pump_runs_while_the_soil_is_dry() -> None:
    bench_ = Bench(given("plant-watering"))
    # As it stands when it is opened, so that the first thing it shows is that it works.
    assert "watering" in " ".join(bench_.after(1.0)) and bench_.run.reading("M1").amps > 0.02
    bench_.turn("J1", 0.9)
    bench_.after(5.0)
    assert "watering" not in " ".join(bench_.after(4.0)) and abs(bench_.run.reading("M1").amps) < 0.001


def test_the_alarm_sounds_while_the_door_is_open() -> None:
    bench_ = Bench(given("door-alarm"))

    def heard() -> bool:
        """Whether it beeps at all: it is quiet between two beeps."""
        states = []
        for _ in range(40):
            bench_.after(0.01)
            states.append(bench_.run.reading("BZ1").state)
        return "sounding" in states

    assert bench_.after(1.0) == ["the door is open"] and heard()
    bench_.turn("SW1", 1.0)
    assert bench_.after(1.0) == ["the door is shut"] and not heard()


def test_the_bell_plays_two_notes_for_each_press() -> None:
    bench_ = Bench(given("doorbell"))

    def heard() -> bool:
        """Whether the pin goes up and down: the disc moves with it."""
        volts = []
        for _ in range(20):
            bench_.after(0.0101)
            volts.append(bench_.run.reading("LS1").volts)
        return max(volts) - min(volts) > 3.0

    assert bench_.after(0.5) == [] and not heard()
    bench_.turn("SW1", 1.0)
    assert bench_.after(0.1) == ["ding dong"] and heard()
    # Held down, it does not ring again.
    assert bench_.after(2.0) == [] and not heard()
    bench_.turn("SW1", 0.0)
    bench_.after(0.2)
    bench_.turn("SW1", 1.0)
    assert bench_.after(0.1) == ["ding dong"]


def test_the_die_on_the_display_has_the_pips_it_says() -> None:
    bench_ = Bench(given("dice"))

    def pips() -> int:
        """The dark places of the nine on the white die."""
        screen = bench_.run.screen("U1")
        assert isinstance(screen, DotScreen)
        return sum(not screen.pages[(4 + y) // 8 * 128 + 36 + x] >> ((4 + y) % 8) & 1
                   for y in (12, 28, 44) for x in (12, 28, 44))

    assert bench_.after(0.5) == [] and pips() == 1
    rolled = set()
    for wait in (0.1, 0.113, 0.127, 0.131, 0.149, 0.158):
        bench_.after(wait)
        bench_.turn("SW1", 1.0)
        said = bench_.after(1.4)
        bench_.turn("SW1", 0.0)
        assert len(said) == 1 and 1 <= int(said[0]) <= 6 and pips() == int(said[0]), said
        rolled.add(said[0])
    assert len(rolled) > 2


@pytest.mark.parametrize("circuit", ["thermometer", "dice", "power-meter"])
def test_a_larger_display_with_another_chip_shows_the_very_same(circuit: str) -> None:
    """An SH1106 has 132 columns behind 128 dots, and is told a row at a time or shows nonsense."""
    small = given(circuit)
    part = catalog_part("sh1106-i2c-gnd-vcc")
    assert part is not None
    large = CommandBus(replace(small.document, parts=tuple(
        replace(one, footprint_id=part.footprint_id, value=part.placed_value) if one.value == "SSD1306 OLED" else one
        for one in small.document.parts)), create_standard_registry(), CommandContext(create_document_id_generator(small.document)))
    shown = []
    for bus in (small, large):
        job, report = job_of(bus)
        (ref,) = [one.ref for one in job.devices if one.kind == "oled"]
        assert ("oledFirst = 2;" in job_sketch(job, report)) is (bus is large)
        bench_ = Bench(bus)
        bench_.after(3.0)
        screen = bench_.run.screen(ref)
        assert isinstance(screen, DotScreen) and any(screen.pages) and screen.level > 0
        shown.append(screen.pages)
    assert shown[0] == shown[1]


def test_the_door_opens_for_three_seconds_and_no_longer_however_long_the_button_is_held() -> None:
    bench_ = Bench(given("door-opener"))
    gate = bench_.run.node_of("Q1", "1")
    assert bench_.after(0.5) == [] and bench_.run.volts[gate] < 0.5
    bench_.turn("SW1", 1.0)
    assert bench_.after(0.3) == ["open"] and bench_.run.volts[gate] > 4.0
    assert bench_.after(2.5) == [] and bench_.run.reading("SOL1").state == "unlocked"
    assert bench_.after(4.0) == ["locked"] and bench_.run.reading("SOL1").state == "locked"
    bench_.turn("SW1", 0.0)
    assert bench_.after(0.3) == []
    bench_.turn("SW1", 1.0)
    assert bench_.after(0.3) == ["open"]


def test_a_valve_waters_as_a_pump_does_and_a_lock_opens_for_a_code_with_no_relay() -> None:
    def fed(*parts: tuple[str, str]) -> CommandBus:
        bus = bench(("A1", "arduino-nano"), ("J1", "dc-jack-panel"), *parts)
        for name, nodes in (("+12V", ("J1.1", "A1.1")), ("GND", ("J1.2", "A1.4"))):
            assert bus.dispatch("net.add", AddNetPayload(
                name=name, net_class="power" if name == "+12V" else "ground", voltage_v=12.0 if name == "+12V" else None,
                nodes=tuple(NetNode(*one.split(".")) for one in nodes))).ok
        for ref, _id in parts:
            for fed_from in choices(bus, ref)[:1]:
                assert bus.dispatch("part.power", fed_from.payload).ok
            for joined in (*bus_choices(bus.document, LOOKUP, ref), *signal_choices(bus.document, LOOKUP, ref))[:1]:
                assert bus.dispatch("part.power", joined.payload).ok
        return bus

    valve = ("SOL1", "solenoid-valve-12v")
    assert job_of(fed(("SW1", "float-switch"), valve))[0].id == "tank-filler"
    assert job_of(fed(("U1", "sparkfun-soil-moisture-cable"), valve))[0].id == "plant-watering"
    lock = job_of(fed(("U2", "keypad-4x4"), ("DS1", "lcd-1602-i2c"), ("SOL1", "solenoid-lock-12v")))[0]
    assert lock.id == "keypad-lock" and dict(lock.fields)["lock"] == "SOL1"
    # A valve is no lamp: a button beside it does not switch it for good.
    assert find_job((bus := fed(("SW1", "tact-6x6"), valve)).document, detect_mcus(bus.document, LOOKUP)[0]) is None


def test_the_pulse_meter_counts_the_beats_and_draws_them() -> None:
    bench_ = Bench(given("pulse-meter"))
    assert bench_.after(0.6) == ["lay a finger on the sensor"]
    bench_.turn("J1", 1.0)
    for value, beats in ((None, 72), (0.5, 110)):
        if value is not None:
            bench_.turn("J1 BPM", value)
        said = bench_.after(6.0)
        assert len(said) > 5 and all(line.endswith(" BPM") for line in said)
        assert abs(int(said[-1].split()[0]) - beats) <= 3, said
    screen = bench_.run.screen("U1")
    assert isinstance(screen, DotScreen)
    # The line goes well up and down, and all along the lower half but for the gap before it.
    columns = [[y for y in range(32, 64) if screen.pages[y // 8 * 128 + x] >> (y % 8) & 1] for x in range(128)]
    drawn = [column for column in columns if column]
    assert len(drawn) > 115 and min(map(min, drawn)) < 40 and max(map(max, drawn)) > 48
    bench_.turn("J1", 0.0)
    assert bench_.after(0.5) == ["lay a finger on the sensor"]


def test_the_logger_adds_a_line_to_the_file_on_its_card_and_says_when_there_is_none() -> None:
    bench_ = Bench(given("temperature-logger"))

    def file() -> list[str]:
        ((name, held),) = bench_.run.models["J2"].files().items()
        assert name == "LOG.CSV" and held.endswith(b"\r\n")
        return held.decode("ascii").split("\r\n")[:-1]

    first = bench_.after(12.0)
    assert file() == ["time,temperature C,humidity %", *first] and len(first) == 2
    assert first[0].split(",")[1:] == ["22.0", "45.0"] and first[1].split(",")[0].endswith(":10")
    bench_.turn("J2", 0.0)
    assert bench_.after(10.0) == ["no card to write to"]
    bench_.turn("J2", 1.0)
    bench_.turn("U1", 0.0)
    (cold,) = bench_.after(10.0)
    assert file() == ["time,temperature C,humidity %", *first, cold]
    assert cold.split(",")[1].startswith("-"), "colder than nought has its sign"


def test_a_log_goes_on_past_the_end_of_a_block_of_its_card() -> None:
    bench_ = Bench(given("temperature-logger"))
    lines = bench_.after(170.0)
    (held,) = bench_.run.models["J2"].files().values()
    assert len(held) > 512 and held.decode("ascii").split("\r\n")[1:-1] == lines


@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill"])
def test_a_clock_s_sketch_sets_it_to_when_it_was_compiled(chip: str) -> None:
    for circuit, there in (("temperature-logger", True), ("desk-clock", True), ("thermostat", False)):
        job, report = job_of(given(circuit, chip))
        sketch = job_sketch(job, report)
        assert ("  setClock(__DATE__, __TIME__);" in sketch) is there is ("void setClock(" in sketch)
        assert ("#include <SD.h>" in sketch) is (circuit == "temperature-logger")


def test_the_pump_stops_when_the_float_is_lifted() -> None:
    bench_ = Bench(given("tank-filler"))
    assert bench_.after(1.0) == ["filling"] and bench_.run.reading("M1").amps > 0.02
    bench_.turn("SW1", 1.0)
    assert bench_.after(1.5) == ["the tank is full"] and abs(bench_.run.reading("M1").amps) < 0.001


def test_a_pump_does_not_run_for_ever_where_the_float_never_answers() -> None:
    """A cut wire looks like an empty tank."""
    bench_ = Bench(given("tank-filler"))
    bench_.after(FILL_S - 2.0)
    assert bench_.run.reading("M1").amps > 0.02
    assert bench_.after(4.0) == ["stopped: the tank never got full"] and abs(bench_.run.reading("M1").amps) < 0.001


def test_the_lamp_is_on_while_somebody_moves() -> None:
    bench_ = Bench(given("motion-light"))
    assert bench_.after(0.5) == ["nobody is here"] and bench_.run.reading("J1").state == "released"
    bench_.turn("U1", 1.0)
    assert bench_.after(0.5) == ["somebody is here"] and bench_.run.reading("J1").state == "energised"


def test_the_alarm_is_faster_the_nearer_something_is() -> None:
    bench_ = Bench(given("distance-alarm"))
    control = next(one for one in bench_.run.controls if one.key == "U1")
    counts = []
    for where in (0.05, control.value, 1.0):
        bench_.turn("U1", where)
        bench_.after(1.0)
        counts.append(len(bench_.after(3.0)))
    assert counts[0] > counts[1]


def test_the_thermometer_says_and_shows_what_it_measures() -> None:
    bench_ = Bench(given("thermometer"))
    assert bench_.after(4.5)[0] == "22.00"
    display = next(one.ref for one in job_of(given("thermometer"))[0].devices if one.kind == "oled")
    screen = bench_.run.screen(display)
    assert isinstance(screen, DotScreen)
    # Upright: "22.0 C" from the top left, in letters three times their size.
    two = ["###", "#   #", "    #", "   #", "  #", " #", "#####"]
    for y, row in enumerate(two):
        dots = "".join("#" if screen.pages[(y * 3 // 8) * 128 + x * 3] >> (y * 3 % 8) & 1 else " " for x in range(5))
        assert dots.strip() == row.strip(), (y, dots)


def lines_of(bench_: Bench, ref: str) -> list[str]:
    screen = bench_.run.screen(ref)
    assert isinstance(screen, LcdScreen)
    return ["".join(map(character, row)).rstrip() for row in screen.rows]


def test_the_clock_goes_and_is_set_by_its_button() -> None:
    bench_ = Bench(given("desk-clock"))
    assert bench_.after(3.0)[:2] == ["00:00:00", "00:00:01"]
    assert lines_of(bench_, "J2") == ["00:00:02", "22.0 C"]
    bench_.turn("SW1", 1.0)
    told = [line[:5] for line in bench_.after(4.5)]
    bench_.turn("SW1", 0.0)
    # A minute at a time, then ten, and sixty of them are an hour.
    assert told[:3] == ["00:01", "00:02", "00:03"] and told[19:25] == ["00:29", "00:39", "00:49", "00:59", "01:09", "01:19"]
    first, *_, last = bench_.after(2.5)
    assert first[:5] == last[:5] and first[6:] != last[6:] and last[:5] in told


def test_a_clock_that_counted_twelve_hours_is_read_right_and_goes_past_midnight(monkeypatch: pytest.MonkeyPatch) -> None:
    start = Ds3231.start

    def late(clock: Ds3231) -> dict[int, int]:
        held = start(clock)
        clock._from, clock._twelve = datetime(2000, 1, 1, 23, 59, 58), True
        return held

    monkeypatch.setattr(Ds3231, "start", late)
    bench_ = Bench(given("desk-clock"))
    assert bench_.after(4.0)[:4] == ["23:59:58", "23:59:59", "00:00:00", "00:00:01"]


def test_the_thermostat_heats_up_to_what_the_knob_asks_for() -> None:
    bench_ = Bench(given("thermostat"))
    bench_.turn("RV1", 0.0)
    bench_.after(4.0)
    assert lines_of(bench_, "J1") == ["Now 22.0 C", "Set 5.0 C"] and bench_.run.reading("J2").state == "released"
    bench_.turn("RV1", 1.0)
    assert "heating" in bench_.after(4.0) and bench_.run.reading("J2").state == "energised"
    assert lines_of(bench_, "J1")[1] == "Set 30.0 C"
    warm = next(one for one in bench_.run.controls if one.ref == "U1" and one.kind == "temperature")
    bench_.turn(warm.key, 1.0)
    assert "warm enough" in bench_.after(4.0) and bench_.run.reading("J2").state == "released"


def test_the_rainbow_runs_along_the_strip_as_bright_as_the_knob_says() -> None:
    bench_ = Bench(given("rainbow-strip"))
    bench_.after(1.0)

    def colours() -> tuple[tuple[int, int, int], ...]:
        shown = bench_.run.screen("J1")
        assert isinstance(shown, Lights)
        return shown.colours

    before = colours()
    assert len(before) == 60 and len(set(before)) > 20 and {sum(one) for one in before} == {42}
    bench_.after(0.2)
    assert colours() != before
    bench_.turn("RV1", 1.0)
    bench_.after(0.2)
    assert {sum(one) for one in colours()} == {85} and bench_.run.supply_amps(bench_.run.supplies[0].id) < 0.5
    bench_.turn("RV1", 0.0)
    bench_.after(0.2)
    assert not any(map(sum, colours()))


def test_any_key_of_a_remote_switches_the_lamp() -> None:
    bench_ = Bench(given("remote-lamp"))
    assert bench_.after(1.0) == [] and bench_.run.reading("J1").state == "released"
    bench_.turn("U1 5", 1.0)
    # Held for a second it says itself again and again, and is one press all the same.
    assert bench_.after(1.0) == ["switched on"] and bench_.run.reading("J1").state == "energised"
    bench_.turn("U1 5", 0.0)
    assert bench_.after(1.0) == []
    bench_.turn("U1 VOL+", 1.0)
    assert bench_.after(0.5) == ["switched off"] and bench_.run.reading("J1").state == "released"


def test_the_lamp_for_the_dark_goes_on_in_it() -> None:
    bench_ = Bench(given("dark-lamp"))
    # As it stands, in the light of a room and with its knob in the middle, there is nothing to light.
    assert bench_.after(1.0) == [] and bench_.run.reading("J1").state == "released"
    bench_.turn("RV1", 0.3)
    bench_.turn("R1", 1.0)
    assert bench_.after(2.0)[-1:] in ([], ["it is light"]) and bench_.run.reading("J1").state == "released"
    bench_.turn("R1", 0.0)
    assert bench_.after(1.0) == ["it is dark"] and bench_.run.reading("J1").state == "energised"
    # The knob all the way down: it is never dark enough.
    bench_.turn("R1", 0.3)
    bench_.turn("RV1", 0.0)
    assert bench_.after(1.0) == ["it is light"] and bench_.run.reading("J1").state == "released"


def test_a_light_sensor_wired_the_other_way_round_has_no_lamp_for_the_dark() -> None:
    bus = given("dark-lamp")
    nets_ = {net.name: net.id for net in bus.document.nets}
    for name, node in (("+3V3", NetNode("R1", "1")), ("GND", NetNode("R2", "2"))):
        assert bus.dispatch("net.disconnect", DisconnectPinsPayload(id=nets_[name], nodes=(node,))).ok
        assert bus.dispatch("net.connect", ConnectPinsPayload(id=nets_["GND" if name == "+3V3" else "+3V3"], nodes=(node,))).ok
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert find_job(bus.document, report) is None


def test_the_reaction_game_counts_from_the_light_and_not_before() -> None:
    bench_ = Bench(given("reaction-game"))
    assert bench_.after(1.0) == ["wait for the light"] and lines_of(bench_, "J1")[0] == "Wait for the LED"
    bench_.turn("SW1", 1.0)
    assert bench_.after(0.5) == ["too soon"] and lines_of(bench_, "J1") == ["Too soon!", ""]
    bench_.turn("SW1", 0.0)

    def react(after: float) -> int:
        while not any(lamp.ref == "D1" and lamp.level > 0.05 for lamp in bench_.run.lamps()):
            bench_.after(0.02)
            assert bench_.at < 30
        bench_.after(after)
        bench_.turn("SW1", 1.0)
        said = next(line for line in bench_.after(0.2) if line.endswith(" ms"))
        bench_.turn("SW1", 0.0)
        return int(said.split()[0])

    first = react(0.3)
    assert 300 <= first <= 330 and lines_of(bench_, "J1") == [f"{first} ms", f"Best {first} ms"]
    slower = react(0.5)
    assert 500 <= slower <= 530 and lines_of(bench_, "J1") == [f"{slower} ms", f"Best {first} ms"]


def test_a_thermostat_whose_sensor_does_not_answer_heats_nothing() -> None:
    bus = given("thermostat")
    power = next(net for net in bus.document.nets if NetNode("U1", "1") in net.nodes)
    assert bus.dispatch("net.disconnect", DisconnectPinsPayload(id=power.id, nodes=(NetNode("U1", "1"),))).ok
    bench_ = Bench(bus, frozenset({"power-pin-open"}))
    bench_.turn("RV1", 1.0)
    assert set(bench_.after(5.0)) == {"the sensor does not answer"}
    assert bench_.run.reading("J2").state == "released"


def test_each_knob_of_the_arm_turns_its_own_servo_and_no_other() -> None:
    bench_ = Bench(given("robot-arm"))
    for n in range(1, 5):
        bench_.turn(f"RV{n}", 0.5)
    bench_.after(1.5)
    def stand() -> list[float]:
        return [bench_.run.reading(f"J{n}").turned or 0.0 for n in range(1, 5)]

    at = stand()
    assert max(at) - min(at) < 2, at
    for n, where in enumerate((0.0, 1.0, 0.25, 0.75), 1):
        bench_.turn(f"RV{n}", where)
        bench_.after(1.0)
        now = stand()
        assert abs(now[n - 1] - at[n - 1]) > 30, (n, at, now)
        assert all(abs(now[k] - at[k]) < 2 for k in range(4) if k != n - 1), (n, at, now)
        at = now
    assert at[0] < at[2] < at[3] < at[1]


def test_the_same_circuit_drawn_by_hand_is_known_too() -> None:
    """A servo and a knob, which no ready circuit has."""
    bus = bench(("U1", "arduino-nano"), ("J1", "servo-header"), ("RV1", "rv09-pot"))
    for ref in ("J1", "RV1"):
        for offered in (choices(bus, ref), signal_choices(bus.document, LOOKUP, ref)):
            if offered:
                assert bus.dispatch("part.power", offered[0].payload).ok
    job, _report = job_of(bus)
    assert job.id == "knob-servo" and job.says() == "Turn RV1: J1 turns with it."
    bench_ = Bench(bus)
    turned = []
    for value in (0.0, 1.0):
        bench_.turn("RV1", value)
        bench_.after(1.5)
        turned.append(bench_.run.reading("J1").turned)
    assert abs(turned[1] - turned[0]) > 160


UNPOWERED = frozenset({"power-pin-open", "i2c-no-power"})


def cut(bus: CommandBus, ref: str, pin: str) -> None:
    net = next(net for net in bus.document.nets if NetNode(ref, pin) in net.nodes)
    assert bus.dispatch("net.disconnect", DisconnectPinsPayload(id=net.id, nodes=(NetNode(ref, pin),))).ok


def test_the_robot_backs_off_and_turns_before_what_is_in_its_way() -> None:
    bench_ = Bench(given("robot-car"))
    assert bench_.after(1.0) == ["forwards"]

    def currents() -> tuple[bool, bool]:
        both = [bench_.run.reading(ref) for ref in ("M1", "M2")]
        return tuple(one is not None and one.amps is not None and one.amps > 0 for one in both)  # type: ignore[return-value]

    assert currents() == (True, True) and bench_.after(1.0) == []
    bench_.turn("U1", 0.03)
    assert bench_.after(0.7) == ["something is in the way"] and currents() == (False, False)
    # Turning on the spot: one wheel each way.
    bench_.after(0.7)
    assert currents() == (True, False)
    bench_.turn("U1", 0.8)
    assert bench_.after(1.5) == ["forwards"] and currents() == (True, True)


def tell(bench_: Bench, ref: str, words: bytes) -> None:
    far = bench_.run.models[ref].far
    assert far is not None
    far.says(words)


def test_a_lamp_goes_on_and_off_from_a_phone_which_is_told_so() -> None:
    bench_ = Bench(given("phone-lamp"))
    assert bench_.after(0.5) == [] and bench_.run.reading("J2").state == "released"
    far = bench_.run.models["J1"].far
    assert far is not None
    far.take_sent()  # Its line is low until the program begins, which is a letter of nothing.
    for words, said, state in ((b"1\r\n", "switched on", "energised"), (b"hello 7", None, "energised"), (b"0", "switched off", "released"),
                               (b"1", "switched on", "energised")):
        tell(bench_, "J1", words)
        assert bench_.after(0.4) == ([] if said is None else [said])
        assert bench_.run.reading("J2").state == state
    assert far.take_sent() == b"on\r\noff\r\non\r\n"


def test_each_relay_goes_over_at_its_own_number_and_all_go_off_at_a_nought() -> None:
    bench_ = Bench(given("phone-relays"))

    def on() -> str:
        return "".join(str(number) for number, _turned, _up in bench_.run.reading("J2").channels)

    assert bench_.after(0.5) == [] and on() == ""
    far = bench_.run.models["J1"].far
    assert far is not None
    far.take_sent()
    for words, said, now in ((b"2", ["relay 2 on"], "2"), (b"4\r\n", ["relay 4 on"], "24"), (b"2", ["relay 2 off"], "4"),
                             (b"7", [], "4"), (b"1", ["relay 1 on"], "14"), (b"0", ["all relays off"], "")):
        tell(bench_, "J1", words)
        assert bench_.after(0.4) == said and on() == now
    assert far.take_sent().startswith(b"2 on\r\n4 on\r\n2 off\r\n")


def test_a_robot_is_driven_from_a_phone_and_stops_when_it_hears_no_more() -> None:
    bench_ = Bench(given("phone-robot"))

    def goes() -> tuple[int, ...]:
        both = [bench_.run.reading(ref).amps or 0.0 for ref in ("M1", "M2")]
        return tuple(0 if abs(amps) < 0.001 else 1 if amps > 0 else -1 for amps in both)

    assert bench_.after(0.5) == [] and goes() == (0, 0)
    tell(bench_, "J1", b"F")
    assert bench_.after(0.6) == ["forwards"] and goes() == (1, 1)
    tell(bench_, "J1", b"F")
    assert bench_.after(0.8) == [] and goes() == (1, 1), "each letter is a second more"
    tell(bench_, "J1", b"l\r\n")
    assert bench_.after(0.8) == ["turning left"] and goes() == (-1, 1)
    assert bench_.after(1.0) == ["stopped"] and goes() == (0, 0)
    tell(bench_, "J1", b"B")
    assert bench_.after(0.5) == ["backwards"] and goes() == (-1, -1)
    tell(bench_, "J1", b"S")
    assert bench_.after(1.5) == ["stopped"] and goes() == (0, 0)


def test_two_motors_with_no_eye_go_every_way_and_never_ask_for_more_than_their_driver_gives() -> None:
    # What it asks for beyond that is a finding, which the bench allows none of.
    said = Bench(given("two-motors")).after(10.0)
    assert said[:6] == ["forwards", "turning left", "forwards", "turning right", "backwards", "forwards"]


def test_the_knob_sets_how_bright_a_light_is_and_how_fast_a_motor() -> None:
    bench_ = Bench(given("led-dimmer"))
    levels = []
    for where in (0.0, 0.3, 0.7, 1.0):
        bench_.turn("RV1", where)
        bench_.after(0.1)
        bench_.after(0.2)
        levels.append(max(lamp.level for lamp in bench_.run.lamps() if lamp.ref == "D1"))
    assert levels[0] < 0.01 and levels[0] < levels[1] < levels[2] < levels[3], levels
    bench_ = Bench(given("motor-speed"))
    amps = []
    for where in (0.0, 0.5, 1.0):
        bench_.turn("RV1", where)
        bench_.after(1.0)
        amps.append(bench_.run.supply_amps(bench_.run.supplies[0].id))
    assert amps[0] < 0.001 < amps[1] < amps[2], amps


def test_the_power_meter_says_and_shows_what_goes_through_it() -> None:
    bus = given("power-meter")
    names = {net.name: net.id for net in bus.document.nets}
    assert bus.dispatch("part.add", AddPartPayload(ref="R9", footprint_id="r-axial-4", value="1k")).ok
    for net, pin in (("METER_OUT", "1"), ("GND", "2")):
        assert bus.dispatch("net.connect", ConnectPinsPayload(id=names[net], nodes=(NetNode("R9", pin),))).ok
    bench_ = Bench(bus)
    said = bench_.after(2.2)
    assert said[0] == "11.98 V 0.112 A" and len(said) >= 3
    display = next(one.ref for one in job_of(bus)[0].devices if one.kind == "oled")
    screen = bench_.run.screen(display)
    assert isinstance(screen, DotScreen)
    # The V at the end of the first line and the A under it, in letters three times their size.
    for at, letter in ((0, ["#   #"] * 5 + [" # #", "  #"]), (4, [" ###", *["#   #"] * 3, "#####", "#   #", "#   #"])):
        for y, row in enumerate(letter):
            dots = "".join("#" if screen.pages[(at + y * 3 // 8) * 128 + 108 + x * 3] >> (y * 3 % 8) & 1 else " "
                           for x in range(5))
            assert dots.rstrip() == row, (at, y, dots)


def test_the_oven_thermometer_follows_the_heat_and_says_when_its_thermocouple_is_off() -> None:
    bench_ = Bench(given("oven-thermometer"))
    assert set(bench_.after(1.2)) == {"25.00"}, "from the first line on"
    bench_.turn("J1", 0.9995)
    assert bench_.after(1.2)[-1] == "999.50"
    screen = bench_.run.screen(next(one.ref for one in job_of(given("oven-thermometer"))[0].devices if one.kind == "oled"))
    assert isinstance(screen, DotScreen)
    column = [screen.pages[page * 128 + 6 * 18 + 3] for page in range(3, 6)]
    assert any(column), "the C is the seventh letter of its line"
    bench_.turn("J1 TC", 0.0)
    assert bench_.after(1.2)[-1] == "no thermocouple"


def test_the_stepper_turns_one_way_and_back() -> None:
    assert Bench(given("stepper-a4988")).after(5.0)[:3] == ["one way round", "the other way round", "one way round"]


def test_the_player_goes_from_track_to_track_and_the_button_to_the_next() -> None:
    bench_ = Bench(with_a_button(given("mp3-player")))
    assert bench_.after(2.0) == ["playing"]
    bench_.turn("SW1", 1.0)
    assert bench_.after(0.5) == ["next track"]
    bench_.turn("SW1", 0.0)
    # Five seconds a track.
    assert bench_.after(4.0) == [] and bench_.after(1.5) == ["next track"]


def test_what_does_not_answer_is_said_and_the_rest_goes_on() -> None:
    def parts(bus: CommandBus) -> dict[str, str]:
        return {part.value: part.ref for part in circuit_parts(bus.document)}

    bus = given("thermometer")
    cut(bus, parts(bus)["DHT22"], "1")
    assert Bench(bus, UNPOWERED).after(7.0)[:2] == ["the sensor does not answer"] * 2
    bus = given("thermometer")
    display = next(part.ref for part in circuit_parts(bus.document) if "SSD1306" in part.value or "OLED" in part.value)
    cut(bus, display, next(number for number, name in dict.fromkeys(
        (number, name) for part in circuit_parts(bus.document) if part.ref == display for number, name in part.pin_names)
        if name == "VCC"))
    said = Bench(bus, UNPOWERED).after(7.0)
    assert said.count("22.00") >= 2 and said.count("the display does not answer") >= 2


def test_a_button_in_the_panel_is_a_button_to_a_program() -> None:
    """It stands on two pads like anything on wires, and is known by what it is called."""
    bus = bench(("U1", "arduino-nano"), ("SW1", "push-button-panel"), ("J1", "relay-module-1ch"))
    for ref in ("SW1", "J1"):
        for supply in choices(bus, ref):
            assert bus.dispatch("part.power", supply.payload).ok
            break
        (signal,) = signal_choices(bus.document, LOOKUP, ref)
        assert bus.dispatch("part.power", signal.payload).ok
    job, _ = job_of(bus)
    assert (job.id, dict(job.fields)["button"]) == ("button-switch", "SW1")
    bench_ = Bench(bus)
    bench_.after(0.5)
    bench_.turn("SW1", 1.0)
    assert bench_.after(0.3) == ["switched on"]


@pytest.mark.parametrize("chip", ["wemos-d1-mini", "sparkfun-pro-micro", "seeed-xiao-rp2040"])
def test_a_board_that_prints_sda_on_its_pin_throws_the_dice_too(chip: str) -> None:
    doc = given("dice", chip).document
    (report,) = detect_mcus(doc, LOOKUP)
    job = find_job(doc, report)
    assert job is not None and job.id == "dice"


def test_an_esp32_sends_the_strip_all_of_its_lights() -> None:
    """Its sketch builds the pulses itself: one of 0.8 and 0.4 microseconds for each bit, in the way
    each of its cores asks for. The knob gives four times as much as an AVR's."""
    found, report = job_of(given("rainbow-strip", "esp32-devkit-v1"))
    text = job_sketch(found, report, "x")
    assert found.id == "rainbow-strip" and "neopixelWrite" not in text and ", 4095);" in text
    assert "static rmt_data_t pulses[180 * 8];" in text and "sendStrip(strip, colours, 180);" in text
    newer, older = text.split("#if ESP_ARDUINO_VERSION_MAJOR >= 3")[1].split("#else")[:2]
    assert "10000000" in newer and "rmtWrite(pin, pulses, size," in newer
    assert "rmtSetTick(senders[pin], 100)" in older and "rmtWriteBlocking(senders[pin], pulses, size)" in older


def test_a_mosfet_s_module_is_worked_as_a_relay_s_is_and_dimmed_as_a_motor() -> None:
    for other, job in (("push-button-panel", "button-switch"), ("pot-panel", "knob-dimmer")):
        bus = bench(("U1", "arduino-nano"), ("X1", other), ("J1", "irf520-module"))
        assert bus.dispatch("part.power", choices(bus, "J1")[0].payload).ok
        for ref in ("J1", "X1"):
            (signal,) = signal_choices(bus.document, LOOKUP, ref)
            assert bus.dispatch("part.power", signal.payload).ok
        found, report = job_of(bus)
        assert found.id == job and "J1" in found.says() and found.levels[0], "a HIGH is on"
        assert next(pin.pin_name for pin in report.pins if pin.macro_name == "PIN_J1_SIG") in PWM["arduino-nano"]


def lit_bar(run: Simulation, ref: str = "U1") -> list[int]:
    return sorted(int(lamp.which[1:]) for lamp in run.lamps() if lamp.ref == ref and lamp.level > 0.3)


def test_the_bar_lights_as_far_as_the_knob_is_turned_and_from_its_first_segment() -> None:
    bench_ = Bench(given("level-bar"))
    for turned in (0.0, 0.32, 0.5, 1.0):
        bench_.turn("RV1", turned)
        said = bench_.after(0.3)
        many = round(turned * 10)
        assert lit_bar(bench_.run) == list(range(1, many + 1))
        assert said[-1] == f"{many} lit"
    assert bench_.after(0.3) == [], "said once, and not again while nobody turns it"


@pytest.mark.parametrize(("sensor", "low", "high"), [("gl5528", 0.0, 1.0), ("ntc-mf52", 0.0, 90.0)])
def test_the_bar_shows_what_a_sensor_in_the_knob_s_place_senses(sensor: str, low: float, high: float) -> None:
    bus = bench(("A1", "arduino-nano"), ("U1", "led-bargraph-10"), ("X1", sensor))
    for ref in ("U1", "X1"):
        assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, ref)[0].payload).ok
    job, _report = job_of(bus)
    assert (job.id, job.hint) == ("level-bar", "level-bar-sensor") and "X1" in job.says()
    bench_ = Bench(bus)
    key = next(one.key for one in bench_.run.controls if one.ref == "X1")
    bench_.turn(key, low)
    bench_.after(0.3)
    few = lit_bar(bench_.run)
    bench_.turn(key, high)
    bench_.after(0.3)
    assert len(lit_bar(bench_.run)) > len(few) + 4


def test_a_dip_switch_is_not_the_button_somebody_is_told_to_hold() -> None:
    bus = bench(("A1", "arduino-nano"), ("U1", "led-bargraph-10"), ("SW1", "dip-switch-4"))
    for ref in ("U1", "SW1"):
        assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, ref)[0].payload).ok
    job, _report = job_of(bus)
    assert (job.id, job.hint) == ("running-light", "running-light") and "SW1" not in job.says()
