"""A key pressed over Home is the command its menu entry is: it goes back to the window
first, by the menu's own rule (``MainWindow._left_home_for``)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from perfboard_studio.ui import i18n
from perfboard_studio.ui.main import _install_qt_translations

from .test_header_home import _home_window, _qapp  # noqa: F401
from .test_ui import _close, _settle_events

CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
NONE = Qt.KeyboardModifier.NoModifier


def _press(window, key, modifier) -> None:
    window.activateWindow()
    _settle_events(QApplication)
    QTest.keyClick(window._home_page or window, key, modifier)
    _settle_events(QApplication)


@pytest.mark.parametrize(
    ("key", "modifier"),
    [
        (Qt.Key.Key_1, CTRL), (Qt.Key.Key_2, CTRL), (Qt.Key.Key_3, CTRL), (Qt.Key.Key_4, CTRL),
        (Qt.Key.Key_5, CTRL), (Qt.Key.Key_6, CTRL), (Qt.Key.Key_7, CTRL), (Qt.Key.Key_8, CTRL),
        (Qt.Key.Key_3, CTRL | SHIFT), (Qt.Key.Key_M, CTRL), (Qt.Key.Key_N, CTRL | SHIFT),
        (Qt.Key.Key_C, NONE),
    ],
)
def test_a_key_that_needs_the_board_leaves_home_first(monkeypatch, key, modifier) -> None:
    window = _home_window(monkeypatch, 1380)
    try:
        assert window.home_is_showing()
        _press(window, key, modifier)
        assert not window.home_is_showing()
    finally:
        _close(window)


@pytest.mark.parametrize(
    ("key", "dock"),
    [
        (Qt.Key.Key_2, "dock_schematic"), (Qt.Key.Key_4, "dock_guide"),
        (Qt.Key.Key_5, "dock_library"), (Qt.Key.Key_6, "dock_nets"),
        (Qt.Key.Key_8, "dock_part_list"),
    ],
)
def test_the_panel_asked_for_over_home_is_shown_and_never_shut(monkeypatch, key, dock) -> None:
    window = _home_window(monkeypatch, 1380)
    try:
        window.leave_home()
        getattr(window, dock).show()
        window.on_home()
        _settle_events(QApplication)
        _press(window, key, CTRL)
        assert not getattr(window, dock).isHidden()
        assert not getattr(window, dock).visibleRegion().isEmpty()
    finally:
        _close(window)


def test_the_menu_over_home_shows_a_panel_that_was_open(monkeypatch) -> None:
    window = _home_window(monkeypatch, 1380)
    try:
        window.leave_home()
        window.dock_library.show()
        window.on_home()
        window._run_from_home(window.act_parts_panel, False)
        assert not window.home_is_showing() and not window.dock_library.isHidden()
    finally:
        _close(window)


def test_in_chinese_qt_says_its_own_buttons_in_chinese() -> None:
    app = QApplication.instance()
    before = i18n.language()
    i18n.set_language("zh")
    translator = _install_qt_translations(app)
    try:
        assert translator is not None, "PySide6 ships qtbase_zh_CN.qm; it was not found"
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        assert i18n.bare(box.buttons()[0].text()) == "取消"
        box.deleteLater()
    finally:
        if translator is not None:
            app.removeTranslator(translator)
        i18n.set_language(before)


@pytest.mark.parametrize("width", [300, 1200])
def test_the_problems_list_shows_both_its_columns(monkeypatch, width) -> None:
    window = _home_window(monkeypatch, 1380)
    try:
        tree = window.drc_tree
        tree.setParent(None)
        tree.resize(width, 200)
        tree.show()
        _settle_events(QApplication)
        first = tree.columnWidth(0)
        assert first <= 260
        assert tree.viewport().width() - first >= min(260, tree.viewport().width() // 2)
        tree.close()
    finally:
        _close(window)
