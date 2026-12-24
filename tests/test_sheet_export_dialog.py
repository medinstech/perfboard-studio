"""What the schematic's export dialog fills in for the title block."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from perfboard_studio.ui.main import SchematicExportDialog


def test_the_revision_is_the_drawings_and_not_the_programs() -> None:
    """It came filled with the application's version, and a drawing went out as
    "REV v0.33.0.dev0"."""
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    dialog = SchematicExportDialog("NE555 Astable")
    dialog.include_block.setChecked(True)
    block = dialog.title_block()
    assert block is not None and block.revision == "1"
    dialog.revision_edit.setText(" B ")
    block = dialog.title_block()
    assert block is not None and block.revision == "B"
    dialog.deleteLater()
