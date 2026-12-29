"""The build guide's keys, and the board's, which the guide stands in front of."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
import time
from collections.abc import Callable, Iterator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabBar

from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui import i18n
from perfboard_studio.ui.main import MainWindow

EXAMPLES = pathlib.Path(__file__).resolve().parents[1] / "examples"


def _guide_has_the_keys(window: MainWindow) -> bool:
    pages, now = window._guide_pages_widget, window.focusWidget()
    return pages is not None and now is not None and window._is_in_front(window.dock_guide) and pages.isAncestorOf(now)


def _until(happened: Callable[[], bool]) -> None:
    """The guide is made as its tab is first clicked, and the panels are laid out again after
    it: a wait of 50 ms was over before that on the Qt the releases are built with."""
    deadline = time.monotonic() + 5
    while not happened():
        assert time.monotonic() < deadline, "it never happened"
        QTest.qWait(20)
    QTest.qWait(60)
    assert happened(), "it did not last"


@pytest.fixture
def window() -> Iterator[MainWindow]:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    i18n.set_language("en")
    document = parse_document_or_throw((EXAMPLES / "ne555-astable.perf").read_text(encoding="utf-8"))
    shown = MainWindow(document)
    shown.show()
    shown.activateWindow()
    # As it is come to: the board was being worked on, and then the guide's tab is clicked.
    # A test that gave the guide the focus itself missed that nothing else did.
    shown.view.setFocus()
    QTest.qWait(30)
    tabs = next(bar for bar in shown.findChildren(QTabBar) for index in range(bar.count())
                if bar.isVisible() and bar.tabText(index) == shown.dock_guide.windowTitle())
    at = next(i for i in range(tabs.count()) if tabs.tabText(i) == shown.dock_guide.windowTitle())
    QTest.mouseClick(tabs, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, tabs.tabRect(at).center())
    _until(lambda: _guide_has_the_keys(shown))
    shown.bench.show_item(3)
    yield shown
    shown.hide()
    shown.deleteLater()


def _press(window: MainWindow, key: Qt.Key, held: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier) -> None:
    """At whatever has the focus, which is where a key goes."""
    QTest.keyClick(window.focusWidget(), key, held)


@pytest.mark.parametrize("key", [*"CDHJLMNPTWX", "Del"])
def test_a_tool_of_the_board_does_not_answer_to_the_guides_keys(window: MainWindow, key: str) -> None:
    """The step in front has its part selected on the board behind it, so M mirrored the very
    part the guide was saying how to fit, and W left the guide with a wire in hand."""
    before = window.bus.document
    assert window.scene.selected_component_ids()  # there is something for them to change
    _press(window, Qt.Key.Key_Delete if key == "Del" else getattr(Qt.Key, f"Key_{key}"))
    if key != "Del":
        _press(window, getattr(Qt.Key, f"Key_{key}"), Qt.KeyboardModifier.ShiftModifier)
    QApplication.processEvents()
    assert window.bus.document == before
    assert window._is_in_front(window.dock_guide) and window.bench.current == 3


def test_the_guides_own_keys_still_walk_it(window: MainWindow) -> None:
    bench = window.bench
    _press(window, Qt.Key.Key_Right)
    assert bench.current == 4
    _press(window, Qt.Key.Key_Left)
    assert bench.current == 3 and bench.items[3].key not in bench.done
    _press(window, Qt.Key.Key_Space)
    assert bench.current == 4 and bench.items[3].key in bench.done


def test_a_step_can_still_be_looked_for_by_name(window: MainWindow) -> None:
    window.bench.step_filter.setFocus()
    QTest.keyClicks(window.bench.step_filter, "LED1")
    assert window.bench.step_filter.text() == "LED1"


@pytest.mark.parametrize("key", "RMLW")
def test_the_overviews_list_keeps_its_keys_too(window: MainWindow, key: str) -> None:
    window._show_guide_overview()
    assert window.focusWidget() is window.guide_tree
    before = window.bus.document
    _press(window, getattr(Qt.Key, f"Key_{key}"))
    assert window.bus.document == before and window._is_in_front(window.dock_guide)


def test_a_click_on_one_of_its_buttons_leaves_the_guide_its_keys(window: MainWindow) -> None:
    bench = window.bench
    QTest.mouseClick(bench.back, Qt.MouseButton.LeftButton)
    before = window.bus.document
    for key in (Qt.Key.Key_R, Qt.Key.Key_M, Qt.Key.Key_W):
        _press(window, key)
    assert window.bus.document == before and window._is_in_front(window.dock_guide)


def test_somebody_typing_is_not_interrupted(window: MainWindow) -> None:
    window.show_board()
    window.library_filter.setFocus()
    typing = window.focusWidget()
    window._take_hands_to_guide()
    assert window.focusWidget() is typing


def test_the_view_that_comes_in_front_of_the_guide_has_the_keys(window: MainWindow) -> None:
    """A widget behind another tab keeps the focus: back on the board, R read a step nobody
    could see, and Space ticked it as done."""
    bench = window.bench
    part = window.bus.document.components[0]
    window.show_board()
    _until(lambda: window.focusWidget() is window.view)
    window.scene.select_components([part.id])
    done, at = set(bench.done), bench.current
    before = window.bus.document
    for key in (Qt.Key.Key_Space, Qt.Key.Key_Right):
        _press(window, key)
    assert bench.done == done and bench.current == at
    _press(window, Qt.Key.Key_L)
    assert window.bus.document != before, "the board's own keys are its own again"
    window._raise_view(window.dock_guide)
    _until(lambda: _guide_has_the_keys(window))
    window.show_schematic()
    _until(lambda: window.focusWidget() is window.schematic_view)
