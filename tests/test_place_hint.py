"""What the Library says about the part in hand, by which view is in front."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from .test_header_home import _qapp  # noqa: F401
from .test_ui import _blank_window, _close


def test_the_library_says_what_comes_next_on_the_view_in_front() -> None:
    """It asked for a hole to be clicked with the sheet in front, where there is none."""
    window = _blank_window()
    try:
        window.on_schematic_add_part()
        window._select_library_footprint("r-axial-3")
        assert "Press Enter to put <b>R1</b>" in window.label_place_hint.text()
        window._on_library_item_activated(window.library_tree.currentItem())
        assert window.label_place_hint.text().startswith("<b>R1</b> is on the sheet. Press C")
        window.show_board()
        QApplication.processEvents()
        assert window.label_place_hint.text().startswith("Click a hole to place <b>R1</b>")
        window.show_schematic()
        QApplication.processEvents()
        assert window.label_place_hint.text().startswith("<b>R1</b> is on the sheet. Press C")
    finally:
        _close(window)
