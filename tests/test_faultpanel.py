"""Find a Fault in the simulation window: what it asks, what it lists, and what it rings."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
from collections.abc import Iterator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from perfboard_studio.faultfinder import Fault
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import HoleCoord, PerfDocument
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui import faultpanel, simpanel
from perfboard_studio.ui.i18n import language, set_language
from perfboard_studio.ui.simpanel import SimulationWindow

EXAMPLES = pathlib.Path(__file__).resolve().parent.parent / "examples"


def _example(name: str) -> PerfDocument:
    return parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))


@pytest.fixture
def window(monkeypatch: pytest.MonkeyPatch) -> Iterator[SimulationWindow]:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    monkeypatch.setattr(simpanel, "FIRST_INSTANT_S", 60.0)
    picked: list[tuple[str, ...]] = []
    made = SimulationWindow(
        None, footprint_lookup(), on_select_refs=picked.append, on_select_net=lambda net: None
    )
    made.picked = picked
    document = _example("ne555-astable")
    made.refresh(document, document)
    made.show()
    made.show_fault_finder()
    QApplication.processEvents()
    yield made
    made.close()
    made.deleteLater()


def test_simulate_shows_the_traces_after_find_a_fault(window) -> None:
    assert window.tabs.currentWidget() is window.faults
    window.leave_fault_finder()
    assert window.tabs.currentWidget() is window.net_table
    window.tabs.setCurrentWidget(window.part_table)
    window.leave_fault_finder()
    assert window.tabs.currentWidget() is window.part_table, "a tab somebody chose stays"


def _read(window: SimulationWindow, net: str, volts: float) -> None:
    panel = window.faults
    assert panel._bench is not None
    at = next(i for i, point in enumerate(panel._bench.points) if point.net == net)
    panel.where.setCurrentIndex(at)
    panel.volts.setValue(volts)
    panel.add.click()


def test_it_asks_for_the_supply_first_and_looks_for_nothing_yet(window) -> None:
    panel = window.faults
    assert panel.verdict.text() == "Measure VCC first, at J1.1 (R1)."
    assert panel.findings is None and panel.fault_table.isHidden() and panel.start_over.isHidden()
    assert window.picture.probe == window._pin_at[("J1", "1")], "the probe's hole is ringed"
    assert window.scope.isHidden(), "the traces are of the board as it should be"
    window.tabs.setCurrentWidget(window.net_table)
    assert not window.scope.isHidden() and window.picture.probe is None


def test_readings_that_are_right_ask_for_the_next_and_list_no_fault(window) -> None:
    panel = window.faults
    _read(window, "VCC", 5.0)
    assert panel.findings is not None and panel.findings.healthy
    assert panel.verdict.text().startswith("So far the board reads as it should. Measure ")
    assert panel.fault_table.isHidden()
    after = panel.findings.measure_next
    assert after is not None and panel.where.currentData() == after.pin, "ready for the next one"


def test_the_faults_are_listed_and_ringed_and_the_part_is_picked(window) -> None:
    panel = window.faults
    for net, volts in (("VCC", 5.0), ("OUT", 3.8), ("THRESH", 0.0)):
        _read(window, net, volts)
    said = [panel.fault_table.item(row, 0).text() for row in range(panel.fault_table.rowCount())]
    assert "A joint of R1 does not hold: solder R1.1 (T1) again." in said
    assert any(text.startswith("Solder joins GND and THRESH: look between ") for text in said)
    row = said.index("A joint of R1 does not hold: solder R1.1 (T1) again.")
    panel.fault_table.selectRow(row)
    assert window.picture.places == (window._pin_at[("R1", "1")],)
    assert window.picked[-1] == ("R1",)
    panel.start_over.click()
    assert not panel.readings and window.picture.places == ()
    assert panel.verdict.text().startswith("Measure VCC first")


def test_a_net_read_again_replaces_its_reading_and_delete_takes_one_out(window) -> None:
    panel = window.faults
    _read(window, "VCC", 5.0)
    _read(window, "VCC", 4.8)
    assert [reading.volts for reading in panel.readings] == [4.8]
    panel.read_table.selectRow(0)
    QTest.keyClick(panel.read_table, Qt.Key.Key_Delete)
    assert not panel.readings and panel.verdict.text().startswith("Measure VCC first")


def test_a_search_can_be_stopped_and_says_so(window, monkeypatch) -> None:
    panel = window.faults
    monkeypatch.setattr(faultpanel, "_BAR_AFTER_S", -1.0)
    asked: list[bool] = []
    real = panel.bar.setValue

    def cancel(share: int) -> None:
        asked.append(panel.cancel.isVisible())
        real(share)
        panel.cancel.click()

    monkeypatch.setattr(panel.bar, "setValue", cancel)
    _read(window, "VCC", 5.0)
    assert asked == [True], "it stopped at once"
    assert panel.findings is None and panel.verdict.text().startswith("Stopped.")
    assert panel.cancel.isHidden() and panel.add.isEnabled() and window.timer.isActive()


def test_another_board_keeps_no_reading_of_a_pin_it_has_not(window) -> None:
    _read(window, "VCC", 5.0)
    other = _example("night-light")
    window.refresh(other, other)
    QApplication.processEvents()
    panel = window.faults
    pins = {point.pin for point in panel._bench.points}
    assert all(reading.pin in pins for reading in panel.readings)


@pytest.mark.parametrize("code", ["en", "tr", "zh"])
def test_every_kind_of_fault_is_said_with_its_places(code: str) -> None:
    before = language()
    set_language(code)
    try:
        bench = faultpanel.Bench(
            points=(), say_pin=lambda pin: ".".join(pin), say_hole=lambda hole: f"<{hole.col}>",
            values={"R1": "10k"}, look=lambda readings, going: None,
        )
        at = (HoleCoord(1, 0), HoleCoord(2, 0))
        for fault, has in (
            (Fault("open-joint", ("R1",), (("R1", "2"),), ("A",), at[:1]), ["R1.2"]),
            (Fault("broken-run", (), (), ("A",), at), ["A", "<1>", "<2>"]),
            (Fault("bridge", (), (), ("A", "B"), at), ["A", "B", "<1>-<2>"]),
            (Fault("turned-round", ("D1",)), ["D1"]),
            (Fault("wrong-value", ("R1",), value="100k"), ["R1", "100k", "10k"]),
            (Fault("swapped", ("R1", "R2")), ["R1", "R2"]),
        ):
            said = faultpanel.fault_said(fault, bench)
            assert all(word in said for word in has), said
            assert "{" not in said
    finally:
        set_language(before)
