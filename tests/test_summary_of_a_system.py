"""Design Summary, opened from the window on a document of several boards."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui.main import MainWindow

EXAMPLE = (
    pathlib.Path(__file__).resolve().parent.parent / "examples" / "relay-and-supply.perf"
)


@pytest.fixture
def window(monkeypatch):
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    monkeypatch.setattr(MainWindow, "_create_3d_widget", lambda self: QWidget())
    made = MainWindow(parse_document_or_throw(EXAMPLE.read_text(encoding="utf-8")))
    yield made
    made._saved_document = made.bus.system_document
    made.close()
    made.deleteLater()


def test_the_window_gives_the_summary_the_whole_document(window, monkeypatch) -> None:
    """Scored on the board in front alone, a finished board had 24 warnings about the parts
    on the other one and 28 points of 100."""
    from perfboard_studio.ui.bomsummary import BomSummaryDialog

    seen = []
    real = BomSummaryDialog.refresh

    def refresh(self, doc, system=None) -> None:
        seen.append((doc, system))
        real(self, doc, system)

    monkeypatch.setattr(BomSummaryDialog, "refresh", refresh)
    window.on_bom_summary()
    window.flush_pending_checks()
    # A change of theme rebuilds the dialog as well.
    window._bom_dialog.refresh_theme()
    assert seen
    for doc, system in seen:
        assert doc is window.bus.document and system is window.bus.system_document
