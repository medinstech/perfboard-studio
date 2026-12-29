"""The build guide's keys, and the board's, which the guide stands in front of."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
from collections.abc import Iterator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui import i18n
from perfboard_studio.ui.main import MainWindow

EXAMPLES = pathlib.Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def window() -> Iterator[MainWindow]:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    i18n.set_language("en")
    document = parse_document_or_throw((EXAMPLES / "ne555-astable.perf").read_text(encoding="utf-8"))
    shown = MainWindow(document)
    shown.show()
    shown.dock_guide.show()
    shown.dock_guide.raise_()
    QApplication.processEvents()
    shown._refresh_guide_panel()
    shown._show_bench()
    shown.bench.show_item(3)
    shown.activateWindow()
    shown.bench.setFocus()
    QTest.qWait(30)
    yield shown
    shown.hide()
    shown.deleteLater()


@pytest.mark.parametrize("key", [*"CDHJLMNPTWX", "Del"])
def test_a_tool_of_the_board_does_not_answer_to_the_guides_keys(window: MainWindow, key: str) -> None:
    """The step in front has its part selected on the board behind it, so M mirrored the very
    part the guide was saying how to fit, and W left the guide with a wire in hand."""
    before = window.bus.document
    assert window.scene.selected_component_ids()  # there is something for them to change
    if key == "Del":
        QTest.keyClick(window.bench, Qt.Key.Key_Delete)
    else:
        QTest.keyClick(window.bench, getattr(Qt.Key, f"Key_{key}"))
        QTest.keyClick(window.bench, getattr(Qt.Key, f"Key_{key}"), Qt.KeyboardModifier.ShiftModifier)
    QApplication.processEvents()
    assert window.bus.document == before
    assert window._is_in_front(window.dock_guide) and window.bench.current == 3


def test_the_guides_own_keys_still_walk_it(window: MainWindow) -> None:
    bench = window.bench
    QTest.keyClick(bench, Qt.Key.Key_Right)
    assert bench.current == 4
    QTest.keyClick(bench, Qt.Key.Key_Left)
    assert bench.current == 3 and bench.items[3].key not in bench.done
    QTest.keyClick(bench, Qt.Key.Key_Space)
    assert bench.current == 4 and bench.items[3].key in bench.done


def test_a_step_can_still_be_looked_for_by_name(window: MainWindow) -> None:
    window.bench.step_filter.setFocus()
    QTest.keyClicks(window.bench.step_filter, "LED1")
    assert window.bench.step_filter.text() == "LED1"
