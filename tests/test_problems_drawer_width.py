"""The problems drawer in the widths a window gives it: the names and the sentences of its
list can be read in all of them."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

from .test_ui import _close, _load_dense, _settle_events, _window_on


@pytest.fixture
def window(monkeypatch):
    from perfboard_studio.ui.main import MainWindow

    if not isinstance(QApplication.instance(), QApplication):
        QApplication(["perfboard-studio-tests"])
    monkeypatch.setattr(MainWindow, "_create_3d_widget", lambda self: None)
    made = _window_on(_load_dense())
    yield made
    _close(made)


def _opened_at(window, width: int) -> None:
    window.resize(width, 800)
    window.show()
    window.set_problems_open(True)
    _settle_events(QApplication)


def test_in_a_narrow_window_the_list_has_the_drawer(window) -> None:
    """At 1100 px, with the library and Properties open, the explanation left the list so
    little that a problem's name was one letter."""
    _opened_at(window, 1100)
    tree = window.drc_tree
    assert window.drc_panel.width() < 560, "not the narrow drawer this is about"
    assert not window.drc_detail.isVisible()
    assert tree.width() > window.drc_panel.width() * 0.9
    assert tree.columnWidth(0) >= 140
    assert tree.viewport().width() - tree.columnWidth(0) >= 140


def test_in_a_wide_window_the_explanation_is_beside_the_list(window) -> None:
    _opened_at(window, 1100)
    _opened_at(window, 2600)
    assert window.drc_panel.width() >= 560, "not the wide drawer this is about"
    assert window.drc_detail.isVisible()
    left = window.drc_tree.mapTo(window, window.drc_tree.rect().topRight()).x()
    assert window.drc_detail.mapTo(window, window.drc_detail.rect().topLeft()).x() > left
    assert window.drc_tree.columnWidth(0) >= 180


def test_in_a_narrow_window_a_fix_is_offered_below_the_list(window) -> None:
    _opened_at(window, 1100)
    height = window.drc_tree.height()
    window.drc_fix_layout.addWidget(QPushButton("Fix"))
    window.drc_fix_bar.show()
    _settle_events(QApplication)
    bar = window.drc_fix_bar
    assert bar.isVisible()
    assert bar.mapTo(window, bar.rect().topLeft()).y() >= (
        window.drc_tree.mapTo(window, window.drc_tree.rect().bottomLeft()).y()
    )
    assert window.drc_tree.height() > height - 60
