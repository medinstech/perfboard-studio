"""The Tolerance tab (``ui/spreadpanel.py``). The runs themselves are ``tests/test_simspread.py``."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
from collections.abc import Callable, Iterator
from dataclasses import replace

import pytest
from PySide6.QtWidgets import QApplication

from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.simspread import Spread, SpreadReport
from perfboard_studio.ui import i18n
from perfboard_studio.ui.main import MainWindow
from perfboard_studio.ui.simpanel import SimulationWindow
from perfboard_studio.ui.spreadpanel import Drawer, SpreadPanel, mark_of, rows_of, said

EXAMPLES = pathlib.Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture(autouse=True)
def _app() -> None:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    i18n.set_language("en")


def _swings(net: str, **changed: object) -> Spread:
    usual = Spread(net, None, 1, "hertz", 0.69, 0.56, 0.83, 0.55, 0.9, "C1", 0.79)
    return replace(usual, **changed)  # type: ignore[arg-type]


def _rests(net: str, **changed: object) -> Spread:
    usual = Spread(net, None, 2, "volts", 3.75, 1.98, 4.77, 1.61, 5.46, "R2", 0.38)
    return replace(usual, **changed)  # type: ignore[arg-type]


def _report(*spreads: Spread, **changed: object) -> SpreadReport:
    return replace(SpreadReport(spreads, (("R2", 0.05),), 40, 55, 0), **changed)  # type: ignore[arg-type]


def _asked(panel: SpreadPanel, answer: SpreadReport | None) -> list[tuple[float, float]]:
    """Press the button on a circuit whose runs come to ``answer``."""
    asked: list[tuple[float, float]] = []

    def run(resistor: float, capacitor: float, going: Callable[[int, int], bool]) -> SpreadReport | None:
        asked.append((resistor, capacitor))
        return answer if going(1, 55) else None

    panel.set_drawer(Drawer(9.0, run))
    panel.start.click()
    return asked


def _cells(panel: SpreadPanel) -> list[list[str]]:
    table = panel.table
    return [[table.item(r, c).text() for c in range(table.columnCount())] for r in range(table.rowCount())]


def test_values_are_said_in_one_unit_the_way_their_builder_would() -> None:
    assert said(_swings("OUT"), 0.56, 0.83) == "0.56 – 0.83 Hz"  # and not 560 mHz
    assert said(_swings("OUT"), 988.0, 1240.0) == "0.99 – 1.24 kHz"
    assert said(_rests("BASE"), 0.796, 0.905) == "796 – 905 mV"
    assert said(_rests("C"), 9.0, 12.04) == "9.0 – 12.0 V"
    assert said(_rests("C"), 5.001, 5.002) == "5.00 V"


def test_nets_of_one_oscillator_are_one_line() -> None:
    report = _report(
        _rests("COLLECTOR"), _swings("DISCH"), _swings("LED_A", node=3, uncertain=True),
        _swings("OUT", node=4), _swings("THRESH", node=5), _swings("SLOW", node=6, low=0.1),
        _rests("GND", node=7, part=None),
    )
    assert [row.named for row in rows_of(report)] == ["COLLECTOR", "DISCH, LED_A ? +2", "SLOW"]


def test_a_mark_is_measured_against_the_supply_or_the_frequency() -> None:
    volts = mark_of(_rests("C"), 9.0)
    assert volts.worst == pytest.approx(((1.61 - 3.75) / 9, (5.46 - 3.75) / 9))
    hertz = mark_of(_swings("OUT"), 9.0)
    assert hertz.usual == pytest.approx(((0.56 - 0.69) / 0.69, (0.83 - 0.69) / 0.69))
    # It swings in some of the runs only: the middle of them stands for what is drawn.
    assert mark_of(_swings("OUT", nominal=None), 9.0).usual == pytest.approx((-0.1942, 0.1942), abs=1e-3)


def test_the_runs_are_made_when_asked_for_and_at_the_chosen_tolerance() -> None:
    panel = SpreadPanel()
    assert not panel.start.isEnabled()
    asked = _asked(panel, _report(_rests("COLLECTOR")))
    assert asked == [(0.05, 0.20)]
    assert _cells(panel) == [["COLLECTOR", "3.75 V", "1.98 – 4.77 V", "", "R2  38%"]]
    assert panel.verdict.text() == "COLLECTOR goes furthest: 1.61 – 5.46 V at worst. R2 moves it most."
    # Another tolerance is another question: the old answer does not stand under it.
    panel.resistors.setCurrentIndex(0)
    assert panel.report is None and panel.table.isHidden()
    panel.start.click()
    assert asked[-1] == (0.01, 0.20)


def test_an_oscillator_that_may_not_start_is_said_first_thing() -> None:
    panel = SpreadPanel()
    _asked(panel, _report(_swings("OUT", stopped=3), _swings("SLOW", node=9, part="C2", worst_stopped=True)))
    assert "In 3 of 40 tries OUT did not start at all." in panel.verdict.text()
    assert "At worst SLOW does not start at all." in panel.verdict.text()


@pytest.mark.parametrize(
    ("reason", "word"), [("program", "program"), ("nothing-to-vary", "no resistor"), ("unsolved", "no answer")]
)
def test_why_there_is_nothing_to_show_is_said(reason: str, word: str) -> None:
    panel = SpreadPanel()
    _asked(panel, _report(reason=reason))
    assert word in panel.verdict.text() and panel.table.isHidden()


def test_a_circuit_that_changes_under_the_runs_ends_them() -> None:
    panel = SpreadPanel()
    went_on: list[bool] = []

    def run(_r: float, _c: float, going: Callable[[int, int], bool]) -> SpreadReport | None:
        went_on.append(going(1, 55))
        panel.set_drawer(Drawer(5.0, run))
        went_on.append(going(2, 55))
        return _report(_rests("OLD"))

    panel.set_drawer(Drawer(9.0, run))
    panel.start.click()
    assert went_on == [True, False]
    assert panel.report is None and panel.table.isHidden() and panel.start.isEnabled()


@pytest.fixture
def window() -> Iterator[Callable[[str], SimulationWindow]]:
    opened: list[MainWindow] = []

    def _open(name: str) -> SimulationWindow:
        document = parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))
        main = MainWindow(document)
        opened.append(main)
        main.show()
        main.act_simulate.trigger()
        QApplication.processEvents()
        assert main._simulation_window is not None
        return main._simulation_window

    yield _open
    for main in opened:
        if main._simulation_window is not None:
            main._simulation_window.hide()
        main.hide()
        main.deleteLater()


def test_a_board_is_tried_in_the_simulation_window(window: Callable[[str], SimulationWindow]) -> None:
    simulation = window("night-light")
    simulation.tabs.setCurrentWidget(simulation.spread)
    panel = simulation.spread
    assert panel.table.isHidden()  # nothing is run until it is asked for
    panel.start.click()
    assert _cells(panel)[0][0] == "SET" and _cells(panel)[0][4] == "R1  100%"
    assert simulation.timer.isActive()  # the run goes on where it stood
    picked: list[tuple[str, ...]] = []
    simulation._on_select_refs = picked.append
    panel.table.selectRow(0)
    assert picked == [("R1",)]


def test_a_board_with_a_program_on_it_is_not_tried(window: Callable[[str], SimulationWindow]) -> None:
    simulation = window("night-light")
    simulation._programs["U1"] = type("Loaded", (), {"program": object()})()  # type: ignore[assignment]
    simulation.spread.start.click()
    assert "program" in simulation.spread.verdict.text()
    simulation._programs.clear()
