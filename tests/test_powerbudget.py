"""What each supply has to give and what it has (src/perfboard_studio/powerbudget.py)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from perfboard_studio import powerbudget
from perfboard_studio.catalog import CATALOG
from perfboard_studio.model import PerfDocument, pin_name_of, supply_kind
from perfboard_studio.persist import deserialize_document
from perfboard_studio.powerbudget import (
    _DRAWS,
    SOURCES,
    Budgeting,
    Draw,
    Life,
    PowerBudget,
    Rail,
    power_budget,
    stated_amps,
    stated_mah,
)
from perfboard_studio.simchip import Program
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
    # Down to the 7 V the regulator needs, which leaves a quarter of the 600 mAh in it.
    assert (life.ends_at, life.ends_for, life.stated, life.at_most) == (pytest.approx(7, abs=0.05), "U9", False, False)
    assert life.mah == pytest.approx(445, abs=5) and life.hours == pytest.approx(life.mah / (nine.typical * 1000))
    assert "Energizer 522" in life.source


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
    assert usb.typical == pytest.approx(25e-3 + 13.5e-3)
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
    # It lies in a drawer until somebody presses it, and lasts so long with a finger on it.
    assert (life.hours, life.why) == (None, "no-draw") and life.hours_at_peak == pytest.approx(39, abs=3)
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


JACK = "dc-jack-panel"


def test_a_battery_with_its_plus_on_ground_feeds_the_rail_below() -> None:
    for switch in (False, True):
        parts = [NINE, stock("BT2", "battery-9v-clip"), stock("U1", "tl072")] + [stock("S1", "toggle-panel")] * switch
        nets = {"P9V": "BT1.1 U1.8", "VNEG": "BT2.2 U1.4", "GND": "BT1.2 BT2.1"}
        if switch:
            nets |= {"GND": "BT1.2 S1.1", "a": "S1.2 BT2.1"}
        found = budget(circuit(parts, **nets))
        below = rail(found, "VNEG")
        assert (below.giver, below.giver_kind, below.volts) == ("BT2", "battery", -9)
        assert below.typical == pytest.approx(rail(found, "+9V").typical, rel=0.05) and below.typical > 2e-3
        assert len(found.rails) == 2 and all(life.hours is not None for life in found.lives)


def test_a_negative_regulator_is_not_what_feeds_its_own_input() -> None:
    found = budget(circuit(
        [stock("J1", JACK, "15V"), stock("J2", JACK, "15V"), stock("U8", "7812"), stock("U9", "7912"), stock("U1", "tl072")],
        VPOS15="J1.1 U8.1", GND="J1.2 J2.1 U8.2 U9.1", VNEG15="J2.2 U9.2", P12V="U8.3 U1.8", N12V="U9.3 U1.4"))
    assert {one.net: one.giver for one in found.rails} == {"VPOS15": "J1", "VNEG15": "J2", "+12V": "U8", "N12V": "U9"}
    into, out = rail(found, "VNEG15"), rail(found, "N12V")
    assert into.volts == -15 and into.typical == pytest.approx(out.typical + 3e-3)
    # Behind the diode that guards it, a negative rail goes on as a positive one does.
    found = budget(circuit([stock("J2", JACK, "15V"), stock("D1", "1n4007"), stock("U9", "7912"), part("R1", "1k", R)],
                           GND="J2.1 U9.1 R1.1", VNEG15="J2.2 D1.1", a="D1.2 U9.2", N12V="U9.3 R1.2"))
    assert [one.net for one in found.rails] == ["VNEG15", "N12V"]
    assert [one.ref for one in rail(found, "VNEG15").draws] == ["U9"]


def test_two_batteries_in_a_row_both_carry_the_current() -> None:
    two = [NINE, stock("BT2", "battery-9v-clip"), part("R1", "1k", R)]
    for nets in ({"P18V": "BT1.1 R1.1", "MID": "BT1.2 BT2.1", "GND": "BT2.2 R1.2"},
                 {"P18V": "BT1.1 R1.1", "MID": "BT1.2 S1.1", "b": "S1.2 BT2.1", "GND": "BT2.2 R1.2"}):
        found = budget(circuit(two + [stock("S1", "toggle-panel")] * ("b" in nets), **nets))
        upper = rail(found, "+18V")
        (lower,) = (one for one in found.rails if one.giver == "BT2")
        assert (upper.giver, upper.volts, lower.volts) == ("BT1", 18, 9)
        assert upper.typical == lower.typical == pytest.approx(18e-3, rel=0.02)
        assert [(one.ref, one.feeds) for one in lower.draws] == [("BT1", "+18V")]
        assert found.lives[0].hours == found.lives[1].hours is not None
    # What is between the middle and the upper one does not go through the lower one.
    found = budget(circuit([*two, part("R2", "1k", R)], P18V="BT1.1 R1.1", MID="BT1.2 BT2.1 R1.2 R2.1", GND="BT2.2 R2.2"))
    assert rail(found, "+18V").typical == pytest.approx(9e-3, rel=0.02)
    assert rail(found, "MID").typical == pytest.approx(9e-3, rel=0.02)
    # A 7805 on both is out at 7 V, which is 3.5 for each: under where the sheet stops.
    found = budget(circuit([*two, stock("U9", "7805")], P18V="BT1.1 U9.1", MID="BT1.2 BT2.1", GND="BT2.2 U9.2 R1.2",
                           P5V="U9.3 R1.1"))
    assert [life.ends_at for life in found.lives] == [pytest.approx(3.5, abs=0.05)] * 2
    assert all("4.8 V" in life.source for life in found.lives)


def test_a_chargers_cell_gives_what_its_board_does() -> None:
    parts = [stock("BT1", "battery-9v-clip", "LiPo 3.7V 1000mAh"), stock("U1", "tp4056-module"), part("R1", "100", R)]
    nets = {"BP": "U1.5 BT1.1", "BM": "U1.6 BT1.2", "OUT": "U1.3 R1.1", "GND": "U1.4 R1.2"}
    found = budget(circuit(parts, **nets))
    assert (rail(found, "OUT").giver, rail(found, "BP").giver) == ("U1", "BT1")
    assert rail(found, "OUT").typical == rail(found, "BP").typical == pytest.approx(37e-3, rel=0.02)
    assert found.lives[0].hours == pytest.approx(27, abs=1)
    charging = budget(circuit([*parts, stock("J1", JACK, "5V")], **nets, P5V="J1.1 U1.1", IM="J1.2 U1.2"))
    assert draw(rail(charging, "+5V"), "U1").typical == pytest.approx(1.0, rel=0.01)


def test_a_strip_of_leds_is_counted_by_how_many_it_has() -> None:
    def strip(value: str) -> tuple[Rail, Draw]:
        found = rail(budget(circuit(
            [stock("A1", "arduino-nano"), stock("J1", "ws2812b-strip", value), stock("J2", "ky-040-encoder")],
            P5V=f"{on('+5V')} J1.1 J2.4", GND=f"{on('GND')} J1.3 J2.5", D=f"{on('D6')} J1.2", C=f"{on('D2')} J2.1")), "+5V")
        assert draw(found, "J2").basis == "simulated"
        return found, draw(found, "J1")

    usb, eight = strip("WS2812B x8")
    assert (eight.typical, eight.peak, eight.basis) == (pytest.approx(8e-3, rel=1e-3), pytest.approx(0.48), "datasheet")
    assert usb.left is not None and usb.left == pytest.approx(0.5 - 0.0195 - 0.48, abs=1e-3) and not usb.at_least
    usb, some = strip("WS2812B")
    assert (some.typical, some.peak, some.basis) == (None, None, "unknown") and usb.at_least
    assert "how many" in some.source


def test_the_most_is_not_what_the_program_happens_to_do() -> None:
    """The parking sensor with nothing near it: its program lights nothing, and it still can."""
    doc = load("parking-sensor")
    code = Program.from_hex("parking", (EXAMPLES[0].parent / "parking-sensor.hex").read_text())
    ref = Simulation(doc, LOOKUP).programmable[0].ref
    most = []
    for near in (0.0, 1.0):
        run = Simulation(doc, LOOKUP, programs={ref: code})
        run.set_control("U1", near)
        five = rail(power_budget(doc, LOOKUP, run=run), "+5V")
        most.append(five.peak)
        assert draw(five, "LED1").off == bool(near)
        assert (five.typical > 0.07) == (not near)
    assert most[0] == pytest.approx(most[1], rel=0.01) == pytest.approx(73.6e-3, rel=0.02)


def test_a_battery_ends_where_what_it_feeds_does() -> None:
    def life(value: str, volts: str, *parts: Any, **nets: str) -> Life:
        (one,) = budget(circuit([stock("BT1", "battery-9v-clip", value), *parts], **{volts: nets.pop("plus"), **nets})).lives
        return one

    five = (stock("U9", "7805"), part("R1", "220", R))
    on_five = {"GND": "BT1.2 U9.2 R1.2", "P5V": "U9.3 R1.1"}
    block = life("9V", "P9V", *five, plus="BT1.1 U9.1", **on_five)
    # The sheet's own figure: 270 ohm, about what this takes, brings it to 7.1 V in twelve hours.
    assert block.hours == pytest.approx(12.5, abs=1) and not block.at_most and "270 ohm" in block.source
    nano = life("9V", "P9V", stock("A1", "arduino-nano"), plus=f"BT1.1 {on('VIN')}", GND=f"BT1.2 {on('GND')}")
    assert (nano.ends_at, nano.ends_for) == (7.0, "A1")
    guarded = life("9V", "P9V", *five, stock("D1", "1n4007"), plus="BT1.1 D1.2", a="D1.1 U9.1", **on_five)
    assert guarded.ends_at is not None and guarded.ends_at > 7.5 and guarded.hours is not None
    assert block.hours is not None and guarded.hours < block.hours
    # Past what the sheet draws, no more than that; and with four AA cells it never starts.
    hard = life("9V", "P9V", five[0], part("R1", "100", R), plus="BT1.1 U9.1", **on_five)
    assert hard.at_most and hard.hours is not None
    cells = life("4xAA", "P6V", *five, plus="BT1.1 U9.1", **on_five)
    assert (cells.hours, cells.hours_at_peak, cells.why) == (None, None, "too-low")
    # A resistor has no end of its own, so the sheet's stands.
    plain = life("9V", "P9V", part("R1", "1k", R), plus="BT1.1 R1.1", GND="BT1.2 R1.2")
    assert (plain.ends_at, plain.ends_for, plain.at_most) == (None, "", False) and "4.8 V" in plain.source
    assert life("LiPo 3.7V", "P3V7", part("R1", "1k", R), plus="BT1.1 R1.1", GND="BT1.2 R1.2").why == "no-capacity"


def test_a_converter_takes_in_the_power_it_gives_and_what_it_loses() -> None:
    cell = stock("BT1", "battery-9v-clip", "LiPo 3.7V 2000mAh")
    found = budget(circuit([cell, stock("U1", "mt3608-boost", "MT3608 5V"), stock("U2", "gy-neo6mv2")],
                           P3V7="BT1.1 U1.1", GND="BT1.2 U1.2 U1.4 U2.4", P5V="U1.3 U2.1"))
    five, into = rail(found, "+5V"), rail(found, "+3V7")
    assert five.typical == pytest.approx(39e-3) and five.peak == pytest.approx(67e-3)
    # The module's 39 mA is off its sheet, which the run knows nothing of.
    assert into.typical == pytest.approx(39e-3 * 5 / 3.7 / 0.87, rel=0.01) and not into.at_least
    assert into.peak == pytest.approx(into.typical * 67 / 39) and "MT3608" in draw(into, "U1", "+5V").source
    found = budget(circuit([stock("J1", JACK, "12V 2A"), stock("U1", "lm2596-module", "LM2596 module 5V"), part("R1", "10", R)],
                           P12V="J1.1 U1.1", GND="J1.2 U1.3 U1.4 R1.2", P5V="U1.2 R1.1"))
    assert rail(found, "+12V").typical == pytest.approx(0.5 * 5 / 12 / 0.8 + 5e-3, rel=0.02)
    assert rail(found, "+5V").limit == 3.0
    (heat,) = found.heats
    assert heat.watts == pytest.approx(2.5 / 0.8 - 2.5 + 0.06, rel=0.05) and heat.junction is None


def test_why_there_is_nothing_to_show() -> None:
    doc = circuit([NINE, part("R1", "1k", R)], P9V="BT1.1 R1.1", GND="R1.2 BT1.2")
    run = Simulation(doc, LOOKUP)
    run.supplies[0].on = False
    assert power_budget(doc, LOOKUP, run=run) == PowerBudget(reason="switched-off")


def test_a_usb_ports_limit_is_not_the_boards() -> None:
    (usb,) = budget(circuit([stock("A1", "arduino-nano"), part("R1", "1k", R)],
                            P5V=f"{on('+5V')} R1.1", GND=f"{on('GND')} R1.2")).rails
    assert (usb.giver, usb.giver_kind, usb.limit_by) == ("A1", "usb", "usb-port")
    (jack,) = budget(circuit([stock("J1", JACK, "12V 2A"), part("R1", "1k", R)], P12V="J1.1 R1.1", GND="J1.2 R1.2")).rails
    assert jack.limit_by == "giver"


def test_a_supply_that_is_only_a_name_is_added_up_and_said_to_be_fed_by_nothing() -> None:
    """The list said that nothing feeds it, and ``fed`` that something does."""
    parts = [stock("U9", "7805"), part("R1", "470", R)]
    nets = {"GND": "U9.2 R1.2", "P5V": "U9.3 R1.1"}
    found = budget(circuit(parts, P12V="U9.1", **nets))
    into, five = rail(found, "+12V"), rail(found, "+5V")
    assert (into.giver_kind, into.giver, into.fed, into.volts) == ("unfed", "", False, 12)
    assert not five.fed and five.volts == pytest.approx(5, abs=0.1)
    assert into.typical == pytest.approx(5 / 470 + 4e-3, rel=0.15) and not into.at_least
    joined = budget(circuit([*parts, stock("J1", JACK, "12V 2A")], P12V="U9.1 J1.1", **{**nets, "GND": "U9.2 R1.2 J1.2"}))
    assert rail(joined, "+12V").fed and rail(joined, "+5V").fed


def test_a_lithium_cell_is_not_counted_down_past_where_its_maker_stops() -> None:
    """Behind an MT3608 it was "down to 2 V", which is where the converter stops and the cell is long gone."""
    def ends(value: str) -> tuple[float | None, str]:
        doc = circuit([stock("BT1", "battery-9v-clip", value), stock("U1", "mt3608-boost"), part("R1", "100", R)],
                      P3V7="BT1.1 U1.1", GND="BT1.2 U1.2 U1.4 R1.2", P5V="U1.3 R1.1")
        (life,) = budget(doc).lives
        return life.ends_at, life.ends_for
    assert ends("18650 3.7V 2600mAh") == (2.5, "BT1")
    assert ends("LiPo 3.7V 2000mAh") == (3.0, "BT1")
    volts, part_ = ends("4.5V 2000mAh")
    assert part_ == "U1" and volts == pytest.approx(2.0, abs=0.1)


def test_a_regulator_with_nothing_on_its_input_gives_a_rail_that_is_not_fed() -> None:
    for nets in ({"VIN": "U9.1"}, {}):
        found = budget(circuit([stock("U9", "7805"), part("R1", "470", R), stock("U2", "hc-sr04")],
                               GND="U9.2 R1.2 U2.4", P5V="U9.3 R1.1 U2.1", **nets))
        five = rail(found, "+5V")
        (into,) = (one for one in found.rails if one.giver_kind == "unfed")
        for one in (five, into):
            assert not one.fed and one.volts is None and one.at_least
        assert (draw(five, "U2").typical, draw(five, "R1").basis) == (pytest.approx(15e-3), "unknown")
        assert into.typical == pytest.approx(19e-3) and not found.heats


def test_the_sums_come_out_the_same_in_pieces() -> None:
    doc = load("two-led-flasher")
    sums, pieces = Budgeting(doc, LOOKUP), 0
    while not sums.advance(lambda: False):
        assert sums.budget is None
        pieces += 1
    assert pieces > 100 and sums.budget == budget(doc) and sums.advance()


def test_every_part_in_the_catalogue_is_counted_or_said(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each of them on 5 V: it has a line, or gives a rail, or the circuit is said to have none."""
    for name, short in (("_RUN", 0.1), ("_GETS_GOING", 0.05), ("_HELD", 0.03), ("_WORKED_FOR", 0.03)):
        monkeypatch.setattr(powerbudget, name, short)
    passed_over = []
    for known in CATALOG:
        one = stock("U1", known.id)
        footprint = LOOKUP(one.footprint_id)
        assert footprint is not None
        names = {pin.number: (pin_name_of(one, pin) or "").strip().upper() for pin in footprint.pins}
        fed = [f"U1.{number}" for number, name in names.items() if powerbudget._is_fed_at(name)]
        ground = [f"U1.{number}" for number, name in names.items()
                  if supply_kind(name) == "ground" or name in ("VIN-", "IN-", "-")]
        found = budget(circuit([stock("J9", JACK, "5V"), one], P5V=" ".join(["J9.1", *fed]), GND=" ".join(["J9.2", *ground])))
        lines = {draw.ref for rail in found.rails for draw in rail.draws} | {rail.giver for rail in found.rails}
        if fed and ground and "U1" not in lines:
            passed_over.append(known.id)
    assert passed_over == []


def test_a_motor_drivers_two_supplies_both_have_it() -> None:
    found = budget(circuit([stock("J1", JACK, "5V"), stock("J2", JACK, "9V"), stock("U1", "l293d")],
                           P5V="J1.1 U1.16", VM="J2.1 U1.8", GND="J1.2 J2.2 U1.4"))
    assert draw(rail(found, "+5V"), "U1").basis == draw(rail(found, "VM"), "U1").basis == "unknown"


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
            "what it gives +5V and 4 mA of its own", *SOURCES}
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
