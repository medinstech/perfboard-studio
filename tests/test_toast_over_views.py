"""Where a toast stands: over the bottom bar of the view in front, whichever that is."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QWidget

from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui.main import MainWindow

EXAMPLE = pathlib.Path(__file__).resolve().parent.parent / "examples" / "nano-relay.perf"


def settle() -> None:
    for _ in range(30):
        QApplication.processEvents()


@pytest.fixture
def window(monkeypatch):
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    monkeypatch.setattr(MainWindow, "_create_3d_widget", lambda self: QWidget())
    made = MainWindow(parse_document_or_throw(EXAMPLE.read_text(encoding="utf-8")))
    made.resize(1440, 900)
    made.show()
    settle()
    yield made
    made.close()
    made.deleteLater()


def test_a_toast_stands_at_the_bottom_whichever_view_is_in_front(window) -> None:
    """Behind its tab the board's bar is still visible to Qt and parked off the window, and a
    toast that cleared it was at the very top, over the header's button."""
    window.notify("Saved", duration_ms=0)
    card = window.toasts.cards[-1]
    for view in (
        window.act_show_schematic, window.act_show_board, window.act_show_3d,
        window.act_show_guide, window.act_show_board,
    ):
        view.trigger()
        settle()
        assert card.geometry().top() > window.height() / 2, view.text()
        assert card.geometry().bottom() <= window.height()
        window.notify("Again", duration_ms=0)
        assert window.toasts.cards[-1].geometry().top() > window.height() / 2, view.text()
        window.toasts.cards[-1].dismiss()
        settle()


@pytest.mark.parametrize(("show", "bar"), [
    ("act_show_board", "board_view_tools"), ("act_show_schematic", "sheet_view_tools"),
])
def test_a_toast_clears_the_bar_of_the_view_in_front(window, show: str, bar: str) -> None:
    getattr(window, show).trigger()
    settle()
    window.notify("Saved", duration_ms=0)
    settle()
    tools = getattr(window, bar)
    top = tools.mapTo(window, QPoint(0, 0)).y()
    from perfboard_studio.ui.toast import _SHADOW_PAD

    assert window.toasts.cards[-1].geometry().bottom() - _SHADOW_PAD <= top
