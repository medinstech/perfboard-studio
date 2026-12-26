"""A part picked on the sheet is the selection, and the board behind it holds no other."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from perfboard_studio.commands import PlaceComponentPayload
from perfboard_studio.model import HoleCoord

from .test_header_home import _qapp  # noqa: F401
from .test_ui import _add, _blank_window, _close


def test_a_key_on_the_sheet_does_not_reach_a_part_left_selected_on_the_board() -> None:
    window = _blank_window()
    try:
        _add(window, "R1", "r-axial-3", "1k")
        assert window.bus.dispatch("component.place", PlaceComponentPayload(
            ref="R9", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(20, 10))).ok
        window.show()
        window.show_board()
        window.scene.select_components([window.bus.document.components[0].id])
        window.show_schematic()
        QApplication.processEvents()
        view = window.schematic_view

        def click(ref: str) -> None:
            symbol = next(s for s in view.item.drawing.symbols if s.ref == ref)
            middle = view.item.mapToScene(symbol.at.x + symbol.width / 2, symbol.at.y + symbol.height / 2)
            at: QPoint = view.mapFromScene(middle)
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=at)
            QApplication.processEvents()

        click("R1")
        assert view.selected_refs == ["R1"]
        assert not window.scene.selected_component_ids()
        assert window._current_selection().source == "sheet"
        view.setFocus()
        QTest.keyClick(view, Qt.Key.Key_L)
        assert not window.bus.document.components[0].locked

        # One that is on the board is picked there too, and the key is about it.
        click("R9")
        assert list(window.scene.selected_component_ids()) == [window.bus.document.components[0].id]
        QTest.keyClick(view, Qt.Key.Key_L)
        assert window.bus.document.components[0].locked
    finally:
        _close(window)
