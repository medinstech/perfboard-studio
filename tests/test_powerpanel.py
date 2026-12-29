"""The power budget as the simulation window shows it (``ui/powerpanel.py``). The sums
themselves are ``tests/test_powerbudget.py``."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
from collections.abc import Callable, Iterator
from dataclasses import replace

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from perfboard_studio.persist import parse_document_or_throw, serialize_document
from perfboard_studio.powerbudget import Draw, Heat, Life, PowerBudget, Rail
from perfboard_studio.ui import i18n
from perfboard_studio.ui.main import MainWindow
from perfboard_studio.ui.powerpanel import MOST, NOW, PART, PowerPanel, amps, answers, how_long

EXAMPLES = pathlib.Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture(autouse=True)
def _english() -> Iterator[None]:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    i18n.set_language("en")
    yield
    i18n.set_language("en")


@pytest.fixture
def opened() -> Iterator[Callable[[str], MainWindow]]:
    windows: list[MainWindow] = []

    def show(name: str) -> MainWindow:
        window = MainWindow(parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8")))
        windows.append(window)
        window.show()
        window.act_power_budget.trigger()
        assert _waited(lambda: window._simulation_window.power.budget is not None, 10_000)
        return window

    yield show
    for window in windows:
        if window._simulation_window is not None:
            window._simulation_window.close()
        window.hide()
        window.deleteLater()


def _waited(ready: Callable[[], bool], most_ms: int) -> bool:
    for _ in range(most_ms // 20):
        if ready():
            return True
        QTest.qWait(20)
    return ready()


def _rail(**more: object) -> Rail:
    whole = Rail("+5V", None, 5.0, "U1", "regulator", (), 0.1, 0.4, False, 1.0, "", 0.6, None)
    return replace(whole, **more)  # type: ignore[arg-type]


@pytest.mark.parametrize(("current", "said"), [
    (0.0, "0 mA"), (3.5e-5, "35 µA"), (0.00054, "0.54 mA"), (0.0064, "6.4 mA"), (0.10251, "103 mA"),
    (0.9999, "1 A"), (1.5, "1.5 A"),
])
def test_a_current_is_said_as_a_meter_would(current: float, said: str) -> None:
    assert amps(current) == said and amps(current, True) == f"≥ {said}"


def test_a_life_is_said_in_the_unit_it_is_thought_in() -> None:
    assert [how_long(hours) for hours in (0.5, 6.31, 35.2, 100, 24 * 120, 24 * 800)] == [
        "30 minutes", "6.3 hours", "35 hours", "4 days", "4 months", "2 years"]


def test_what_is_wrong_is_said_first() -> None:
    too_much = _rail(peak=1.4, left=-0.4)
    hot = Heat("U1", 2.0, 4.0, 155.0, 285.0, 150.0, "onsemi", True, False)
    cool = Heat("U2", 0.1, 0.2, 31.0, 38.0, 150.0, "onsemi", False, False)
    dead_by_morning = Life("BT1", 500.0, True, 7.0, False, "")
    said = list(answers(PowerBudget((_rail(giver="BT1", giver_kind="battery", limit=None, left=None), too_much),
                                    (cool, hot), (dead_by_morning,))))
    assert [tone for _words, tone, _tip in said] == ["danger", "danger", "text"]
    assert said[0][0] == "U1 can give 1 A and is asked for 1.4 A with everything on."
    # It shuts itself off at its limit, so how hot the sum comes to is no temperature of it.
    assert said[1][0].startswith("U1 turns 4.0 W into heat") and "would pass the 150 °C" in said[1][0]
    assert "285" not in said[1][0]
    assert said[2][0].startswith("BT1 lasts about 7 hours")
    assert not any("U2" in words for words, _tone, _tip in said)  # A cool one is no news.


def test_what_nobody_knows_is_named_and_not_left_out() -> None:
    panel = PowerPanel()
    draws = (Draw("R1", 0.01, 0.02, "simulated", "in the simulation"), Draw("J3", None, None, "unknown", "no sheet"))
    panel.set_meter(lambda: PowerBudget((_rail(draws=draws, at_least=True),)), {"R1": "330", "J3": "Servo"})
    panel.show()
    assert _waited(lambda: panel.budget is not None, 2_000)
    assert "What these take is not known: J3. A sum marked ≥ may be more." in panel.said()
    top = panel.tree.topLevelItem(0)
    assert top.text(PART) == "+5V  ·  5 V  ·  from U1" and top.text(MOST) == "≥ 400 mA"
    assert [top.child(row).text(PART) for row in range(2)] == ["R1  330", "J3  Servo"]
    assert top.child(1).text(NOW) == top.child(1).text(MOST) == "?"
    top.child(1).setSelected(True)
    assert panel.source.text() == "J3: No sheet"
    panel.hide()


def test_what_usb_gives_is_said_when_it_is_enough_too() -> None:
    cable = _rail(giver="A1", giver_kind="usb", limit=0.5)
    assert [words for words, _tone, _tip in answers(PowerBudget((replace(cable, peak=0.021, left=0.479),)))] == [
        "With everything on it takes 21 mA of the 500 mA a USB port gives."]
    ((words, tone, _tip),) = answers(PowerBudget((replace(cable, peak=0.552, left=-0.052),)))
    assert words == "A USB port gives 500 mA and is asked for 552 mA with everything on." and tone == "danger"


def test_a_rail_with_no_supply_drawn_says_what_to_draw() -> None:
    ((words, tone, _tip),) = answers(PowerBudget((
        _rail(net="+12V", giver="", giver_kind="unfed", limit=None, left=None, peak=0.009),)))
    assert words.startswith("Nothing feeds +12V") and "9.0 mA" in words and tone == "warning"


def test_a_supply_is_asked_for_what_is_plugged_in_further_on_too() -> None:
    """The adjustable supply's output comes out on a connector, and "at least 7.6 mA" was said of
    the adapter that has to carry whatever is plugged in there."""
    output = _rail(net="VOUT", limit=None, left=None, draws=(Draw("J2", None, None, "unknown", ""),))
    into = _rail(net="VIN", giver="J1", giver_kind="connector", volts=12.0, limit=None, left=None, peak=0.0076,
                 at_least=True, draws=(Draw("U1", 0.0076, 0.0076, "datasheet", "", feeds="VOUT", at_least=True),))
    said = [words for words, _tone, _tip in answers(PowerBudget((into, output)))]
    assert "J1 needs a supply of 12 V that can give 7.6 mA and what J2 takes on top." in said


def test_the_wires_of_a_net_that_may_carry_more_than_was_written_down() -> None:
    said = [words for words, _tone, _tip in answers(PowerBudget((_rail(declared=0.2),)))]
    assert said == ["+5V is written down as 200 mA and may carry 400 mA: its wires are chosen for "
                    "the smaller of the two."]
    assert not list(answers(PowerBudget((_rail(declared=0.4),))))


def test_the_menu_opens_it_and_a_line_picks_its_part(opened) -> None:
    window = opened("parking-sensor")
    before = serialize_document(window.bus.system_document)
    simulation = window._simulation_window
    panel = simulation.power
    assert simulation.tabs.currentWidget() is panel and not simulation.scope.isVisible()
    assert any(words.startswith("BT1 lasts about") for words in panel.said())
    supply = panel.tree.topLevelItem(1)
    lamp = next(supply.child(row) for row in range(supply.childCount()) if supply.child(row).text(PART)[:4] == "LED1")
    lamp.setSelected(True)
    chosen = {item.comp.ref for item in window.scene.component_items.values() if item.isSelected()}
    assert chosen == {"LED1"} and panel.source.text().startswith("LED1: ")
    assert serialize_document(window.bus.system_document) == before

    window.act_simulate.trigger()  # Simulate means the traces.
    assert simulation.scope.isVisible() and simulation.tabs.currentWidget() is not panel


def test_the_sums_are_done_again_once_a_supply_has_settled(opened) -> None:
    window = opened("ne555-astable")
    simulation = window._simulation_window
    panel, running = simulation.power, simulation.simulation
    first = panel.budget
    supply = running.supplies[0]
    running.set_supply(supply.id, 9.0, True)
    panel.changed()
    assert panel.budget is first  # The figures stand while the knob is turned.
    assert _waited(lambda: panel.budget is not first, 5_000)
    assert panel.budget.rails[0].volts == pytest.approx(9.0) and panel.budget.rails[0].peak > first.rails[0].peak
    assert simulation.simulation is running


def test_nothing_is_added_up_behind_another_tab(opened, monkeypatch) -> None:
    window = opened("ne555-astable")
    simulation = window._simulation_window
    simulation.tabs.setCurrentIndex(0)
    asked = []
    simulation.power._meter = lambda: asked.append(1) or PowerBudget()
    simulation.power.changed()
    QTest.qWait(600)
    assert not asked
    simulation.show_power_budget()
    assert _waited(lambda: bool(asked), 2_000)


def test_save_traces_has_its_words_where_there_is_room_and_is_away_with_the_traces(opened) -> None:
    simulation = opened("ne555-astable")._simulation_window
    assert not simulation.save_button.isVisible()  # Power is in front, and no trace is.
    simulation.tabs.setCurrentIndex(0)
    assert simulation.save_button.isVisible()
    # The event and not the size: with no fonts the window is never narrow enough.
    for width, style in ((1160, Qt.ToolButtonStyle.ToolButtonTextBesideIcon), (806, Qt.ToolButtonStyle.ToolButtonIconOnly)):
        simulation.resizeEvent(QResizeEvent(QSize(width, 700), simulation.size()))
        assert simulation.save_button.toolButtonStyle() == style
