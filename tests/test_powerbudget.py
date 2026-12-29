"""What each supply has to give and what it has (src/perfboard_studio/powerbudget.py)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from perfboard_studio.model import PerfDocument
from perfboard_studio.persist import deserialize_document
from perfboard_studio.powerbudget import (
    _DRAWS,
    Draw,
    PowerBudget,
    Rail,
    power_budget,
    stated_amps,
    stated_mah,
)
from perfboard_studio.simulation import Simulation
from tests.test_simchip import on, program
from tests.test_simulation import BY_ID, LED, LOOKUP, R, circuit, part, stock

EXAMPLES = sorted((Path(__file__).resolve().parents[1] / "examples").glob("*.perf"))
NINE = stock("BT1", "battery-9v-clip")
CAN = "c-elec-d5-p2"


def budget(doc: PerfDocument) -> PowerBudget:
    return power_budget(doc, LOOKUP)


def rail(found: PowerBudget, net: str) -> Rail:
    (one,) = (rail for rail in found.rails if rail.net == net)
    return one


def draw(rail: Rail, ref: str, feeds: str = "") -> Draw:
    (one,) = (draw for draw in rail.draws if draw.ref == ref and draw.feeds == feeds)
    return one


def load(name: str) -> PerfDocument:
    path = next(path for path in EXAMPLES if path.stem == name)
    loaded = deserialize_document(path.read_text(encoding="utf-8"))
    assert loaded.ok
    return loaded.document


def test_a_battery_gives_what_the_regulator_hands_on_and_what_it_keeps() -> None:
    found = budget(circuit([NINE, stock("U9", "7805"), stock("U1", "ne555")],
                           P9V="BT1.1 U9.1", GND="BT1.2 U9.2 U1.1", P5V="U9.3 U1.8 U1.4"))
    five, nine = rail(found, "+5V"), rail(found, "+9V")
    assert (five.giver, five.giver_kind, nine.giver, nine.giver_kind) == ("U9", "regulator", "BT1", "battery")
    # TI's 3 mA, and not the tenth of it the timer runs on in the simulation.
    assert five.typical == pytest.approx(3.3e-3, abs=0.4e-3) and draw(five, "U1").basis == "datasheet"
    assert nine.typical == pytest.approx(five.typical + 4e-3) and nine.peak == pytest.approx(five.peak + 4e-3)
    assert not nine.at_least and nine.limit is None and nine.left is None
    assert five.limit == 1.5 and five.left == pytest.approx(1.5 - five.peak)
    (life,) = found.lives
    assert (life.mah, life.stated, life.at_most) == (600, False, False)
    assert life.hours == pytest.approx(600 / (nine.typical * 1000)) and "Energizer 522" in life.source


def test_a_regulator_that_runs_too_hot_to_touch_is_said() -> None:
    def heat(ohms: str) -> tuple[float, float | None, bool]:
        found = budget(circuit([stock("J1", "dc-jack-panel", "12V 2A"), stock("U9", "7805"), part("R1", ohms, R)],
                               P12V="J1.1 U9.1", GND="J1.2 U9.2 R1.2", P5V="U9.3 R1.1"))
        assert rail(found, "+12V").limit == 2.0
        (one,) = found.heats
        return one.watts, one.junction, one.too_hot

    watts, junction, hot = heat("10")
    assert watts == pytest.approx(7 * 0.5 + 12 * 4e-3, rel=0.03)
    assert junction == pytest.approx(25 + 65 * watts) and hot
    watts, junction, hot = heat("100")
    assert junction == pytest.approx(25 + 65 * watts) and junction < 60 and not hot


def test_a_boards_own_supply_pin_and_its_usb() -> None:
    found = budget(circuit([stock("A1", "raspberry-pi-pico"), stock("U2", "nrf24l01"), stock("K1", "relay-module-1ch")],
                           P5V="A1.2 K1.1", P3V3="A1.10 U2.2", GND="A1.5 U2.1 K1.2"))
    usb, three = rail(found, "+5V"), rail(found, "+3V3")
    assert (usb.giver, usb.giver_kind, usb.limit) == ("A1", "usb", 0.5)
    assert (three.giver, three.giver_kind, three.limit) == ("A1", "module-pin", 0.3)
    assert three.typical == pytest.approx(13.5e-3)
    relay = draw(usb, "K1")
    assert (relay.off, relay.typical, relay.peak) == (True, 0.0, pytest.approx(71.4e-3))
    assert usb.typical == pytest.approx(86.5e-3 + 13.5e-3)
    assert usb.peak == pytest.approx(91.6e-3 + 13.5e-3 + 71.4e-3)
    # With its 5 V on no net, the cable is a rail all the same.
    found = budget(circuit([stock("A1", "esp32-devkitc"), stock("U2", "nrf24l01")], P3V3="A1.1 U2.2", GND="A1.2 U2.1"))
    usb = rail(found, "USB")
    assert usb.net_id is None and usb.peak == pytest.approx(0.379 + 0.0135) and usb.left == pytest.approx(0.1075)


def test_what_nobody_knows_is_listed_and_every_sum_it_is_in_says_so() -> None:
    found = budget(circuit([NINE, stock("U9", "7805"), stock("U2", "tm1637-display"), part("R1", "1k", R)],
                           P9V="BT1.1 U9.1", GND="BT1.2 U9.2 U2.4 R1.2", P5V="U9.3 U2.3 R1.1"))
    five, nine = rail(found, "+5V"), rail(found, "+9V")
    display = draw(five, "U2")
    assert (display.typical, display.peak, display.basis) == (None, None, "unknown")
    assert five.draws[-1] == display
    assert five.at_least and nine.at_least and draw(nine, "U9", "+5V").at_least
    assert five.typical == pytest.approx(5e-3, rel=0.02)
    assert found.lives[0].at_most and found.heats[0].at_least


def test_an_led_a_program_lights_is_beside_the_chip_and_not_in_it_twice() -> None:
    doc = circuit([stock("A1", "arduino-nano"), part("R1", "220", R), part("D1", "Red LED", LED)],
                  L=f"{on('D13')} R1.1", M="R1.2 D1.1", GND=f"{on('GND')} D1.2")
    run = Simulation(doc, LOOKUP, programs={"A1": program("blink")})
    found = power_budget(doc, LOOKUP, run=run)
    assert run.time == 0.0  # The run on the screen is where it was.
    (usb,) = found.rails
    lamp, board = draw(usb, "D1"), draw(usb, "A1")
    assert board.typical == board.peak == pytest.approx(19e-3)
    assert lamp.basis == "simulated" and lamp.peak is not None and lamp.typical is not None
    assert lamp.peak == pytest.approx(12e-3, abs=3e-3)
    assert lamp.typical == pytest.approx(lamp.peak / 2, rel=0.1)  # It is on half of the time.
    assert usb.typical == pytest.approx(19e-3 + lamp.typical)
    # With no program in it the LED is dark, and what it takes when lit is known all the same.
    (usb,) = budget(doc).rails
    lamp = draw(usb, "D1")
    assert lamp.off and lamp.typical == 0.0 and lamp.peak == pytest.approx(12e-3, abs=3e-3)
    assert "held there" in lamp.source


def test_a_rail_goes_on_behind_a_switch_a_fuse_and_the_diode_that_guards_it() -> None:
    parts = [NINE, stock("S1", "toggle-panel"), stock("D1", "1n4007"), stock("F1", "ptc-radial"),
             stock("U9", "7805"), stock("U1", "lm358")]
    found = budget(circuit(parts, P9V="BT1.1 S1.2", a="S1.1 D1.2", b="D1.1 F1.1", c="F1.2 U9.1",
                           GND="BT1.2 U9.2 U1.4", P5V="U9.3 U1.8"))
    assert [found_rail.net for found_rail in found.rails] == ["+9V", "+5V"]
    assert [one.ref for one in rail(found, "+9V").draws] == ["U9"]


def test_a_button_and_the_dark_turn_things_on() -> None:
    doc = circuit([NINE, stock("S1", "push-button-panel"), part("R1", "470", R), part("D1", "red", LED)],
                  x="BT1.1 R1.1", y="R1.2 S1.1", z="S1.2 D1.1", GND="D1.2 BT1.2")
    (nine,) = budget(doc).rails
    (lamp,) = nine.draws
    assert lamp.off and lamp.peak == pytest.approx(15e-3, abs=2e-3) and "button" in lamp.source
    (life,) = budget(doc).lives
    assert life.hours is None  # It lies in a drawer until somebody presses it.
    night = rail(budget(load("night-light")), "VCC")
    assert draw(night, "LED1").off and draw(night, "LED1").peak == pytest.approx(7.9e-3, abs=1e-3)


def test_a_switch_in_the_supply_is_taken_as_closed_unless_the_run_has_it_open() -> None:
    doc = circuit([NINE, stock("S1", "toggle-panel"), part("R1", "1k", R)],
                  P9V="BT1.1 S1.2", a="S1.1 R1.1", GND="R1.2 BT1.2")
    assert rail(budget(doc), "+9V").typical == pytest.approx(9e-3, rel=0.02)
    run = Simulation(doc, LOOKUP)
    run.set_control("S1", 1.0)
    assert power_budget(doc, LOOKUP, run=run).rails[0].typical == 0.0
    run.set_control("S1", 0.0)
    run.set_supply("BT1", 6.0)
    assert power_budget(doc, LOOKUP, run=run).rails[0].typical == pytest.approx(6e-3, rel=0.02)


def test_an_amplifier_takes_from_both_its_supplies() -> None:
    found = budget(circuit(
        [NINE, stock("U3", "icl7660"), part("C1", "10uF", CAN), part("C2", "10uF", CAN), stock("U1", "tl072")],
        P9V="BT1.1 U3.8 U1.8", GND="BT1.2 U3.3 C2.1", cp="U3.2 C1.1", cm="U3.4 C1.2", VNEG="U3.5 C2.2 U1.4"))
    below = rail(found, "VNEG")
    assert below.volts is not None and below.volts < -8 and draw(below, "U1").typical == pytest.approx(2.8e-3, abs=2e-4)
    assert rail(found, "+9V").at_least  # The converter's own losses with that load are not in the run.


def test_mains_through_a_rectifier() -> None:
    found = budget(circuit(
        [stock("J1", "dc-jack-panel", "12V AC"), stock("D1", "db107"), part("C1", "1000uF", CAN), stock("U9", "7805"),
         part("R1", "100", R)],
        a="J1.1 D1.3", b="J1.2 D1.4", P="D1.1 C1.1 U9.1", GND="D1.2 C1.2 U9.2 R1.2", P5V="U9.3 R1.1"))
    assert rail(found, "P").giver == "D1" and rail(found, "P").typical == pytest.approx(54e-3, rel=0.03)
    assert rail(found, "a").giver == "J1" and rail(found, "a").typical == pytest.approx(54e-3, rel=0.1)


def test_a_rail_nothing_feeds_and_a_circuit_with_none() -> None:
    found = budget(circuit([NINE, part("R1", "1k", R), stock("U2", "nrf24l01")],
                           P9V="BT1.1 R1.1", P3V3="U2.2", GND="BT1.2 R1.2 U2.1"))
    left_out = rail(found, "+3V3")
    assert (left_out.giver_kind, left_out.giver, left_out.volts) == ("unfed", "", None)
    assert rail(found, "+9V").typical == pytest.approx(9e-3, rel=0.02)
    assert budget(circuit([part("R1", "1k", R)], GND="R1.1", x="R1.2")) == PowerBudget(reason="no-supply")


def test_a_current_the_builder_wrote_down_is_shown_beside_the_sum() -> None:
    doc = circuit([NINE, part("R1", "1k", R), part("J2", "OUT", "screw-terminal-2")],
                  P9V="BT1.1 R1.1 J2.1", GND="BT1.2 R1.2 J2.2")
    nine = rail(budget(doc), "+9V")
    assert draw(nine, "J2").basis == "unknown" and nine.at_least and nine.declared is None
    said = dataclasses.replace(doc, nets=tuple(
        dataclasses.replace(net, current_a=0.3) if net.name == "+9V" else net for net in doc.nets))
    nine = rail(budget(said), "+9V")
    assert nine.declared == 0.3 and draw(nine, "J2").basis == "declared" and not nine.at_least
    assert nine.typical == pytest.approx(0.309, rel=0.01)


@pytest.mark.parametrize(("value", "mah", "stated"), [
    ("LiPo 3.7V 2000mAh", 2000, True), ("18650 3.7V 2.6Ah", 2600, True), ("9V 200mAh NiMH", 200, True),
    ("LiPo 3.7V", None, False), ("18650 3.7V", None, False), ("9V NiMH", None, False), ("4.5V", None, False),
    ("3xAAA", None, False), ("4xAA", 2950, False), ("CR2032", 240, False), ("9V", 600, False), ("9V BAT", 600, False),
])
def test_what_a_battery_holds_is_read_off_it_or_off_its_type(value: str, mah: float | None, stated: bool) -> None:
    doc = circuit([stock("BT1", "battery-9v-clip", value), part("R1", "10k", R)], x="BT1.1 R1.1", GND="R1.2 BT1.2")
    (life,) = budget(doc).lives
    assert (life.mah, life.stated) == (None if mah is None else pytest.approx(mah), stated)
    assert (life.hours is None) == (mah is None)


def test_what_is_written_on_a_supply() -> None:
    assert [stated_amps(value) for value in ("12V 2A", "9V 500mA", "5 V, 1.5 A", "12V DC", "9V 2Ah", "USB-A")] == [
        2.0, 0.5, 1.5, None, None, None]
    assert [stated_mah(value) for value in ("2000mAh", "2,5 Ah", "2A", "LiPo")] == [2000, 2500, None, None]


def test_every_row_is_of_a_part_there_is_and_says_where_it_was_read() -> None:
    assert set(_DRAWS) <= set(BY_ID)
    for name, row in _DRAWS.items():
        assert ":" in row.source or "page" in row.source or "sheet" in row.source or row.source.startswith("TI "), name
        for _, typical, most in row.at:
            assert typical is not None or most is not None, name
            assert typical is None or most is None or 0 < typical <= most, name


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_every_example_adds_up_and_says_the_same_twice(path: Path) -> None:
    doc = load(path.stem)
    found = budget(doc)
    assert found.reason is None and found == budget(doc)
    by_net = {rail.net: rail for rail in found.rails}
    for one in found.rails:
        assert one.typical == pytest.approx(sum(draw.typical or 0.0 for draw in one.draws))
        assert one.peak >= one.typical - 1e-9
        assert one.at_least == any(draw.typical is None or draw.peak is None or draw.at_least for draw in one.draws)
        assert all(draw.source for draw in one.draws)
        for handed in (draw for draw in one.draws if draw.feeds):
            assert by_net[handed.feeds].giver == handed.ref
    # A cable between two boards of one document is not a plug nobody knows the other end of.
    if path.stem == "relay-and-supply":
        assert not any(rail.at_least for rail in found.rails)


@pytest.mark.parametrize("name", ["lpb1-booster", "two-led-flasher", "night-light"])
def test_a_circuit_the_run_knows_all_of_adds_up_to_what_its_supply_gives(name: str) -> None:
    doc = load(name)
    run = Simulation(doc, LOOKUP, window=3.0)
    run.watch_currents = True
    run.advance(1.0)
    run.advance(3.0)
    supply = run.supplies[0]
    given = -next(amps for pin, amps in run.pin_amps().items() if run.node_of(*pin) == supply.plus
                  and pin[0] == supply.label)
    assert budget(doc).rails[0].typical == pytest.approx(given, rel=0.03)


@pytest.mark.parametrize("language", ["tr", "zh"])
def test_where_a_figure_is_from_is_said_in_the_windows_language(language: str) -> None:
    from perfboard_studio.ui import i18n
    from perfboard_studio.ui.engine_text import say_source

    said = {"written on J1: 12V 2A", "written on +5V", "L7805: what it is made for", "what it gives +5V",
            "what it gives +5V and 4 mA of its own"}
    for path in EXAMPLES:
        found = budget(load(path.stem))
        said |= {draw.source for rail in found.rails for draw in rail.draws}
        said |= {one.source for one in (*found.heats, *found.lives)} | {rail.limit_source for rail in found.rails}
    said -= {"", "TI LM393-N", "TI LM339-N"}
    was = i18n.language()
    try:
        i18n.set_language(language)
        assert {text for text in said if say_source(text) == text} == set()
        assert "4 mA" in say_source("what it gives +5V and 4 mA of its own")
    finally:
        i18n.set_language(was)
