"""What the window puts up for a moment goes again: the menus a right-click opens, a dialog
once it is answered, and the status bar's Show when its message is no longer there."""

from __future__ import annotations

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox

from perfboard_studio import system
from perfboard_studio.commands import PlaceComponentPayload
from perfboard_studio.model import HoleCoord

from .test_header_home import _qapp  # noqa: F401
from .test_system_readers import _with_wire_to_r1
from .test_ui import _blank_window, _close


def _let_go() -> None:
    """Deferred deletes are not run by ``processEvents`` outside an event loop."""
    QApplication.processEvents()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_a_right_click_menu_goes_when_it_closes() -> None:
    window = _blank_window()
    try:
        assert window.bus.dispatch("component.place", PlaceComponentPayload(
            ref="R1", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(20, 10))).ok
        window.show()
        window.scene.select_components([window.bus.document.components[0].id])
        # The real exec, with somebody pressing Escape: PySide takes no stub for it.
        shown: list[str] = []

        def escape() -> None:
            menu = QApplication.activePopupWidget()
            if isinstance(menu, QMenu):
                shown.append(menu.actions()[0].text())
                menu.close()

        pressing = QTimer(window)
        pressing.timeout.connect(escape)
        pressing.start(5)
        _let_go()
        before = len(window.findChildren(QMenu))
        here = QPoint(20, 20)
        for _ in range(3):
            window._on_board_context_menu(here)
            window._on_sheet_context_menu(here)
            window._on_nets_context_menu(here)
            window._on_drc_context_menu(here)
        pressing.stop()
        window.scene.select_components([window.bus.document.components[0].id])
        window._on_selection_more()
        popup = QApplication.activePopupWidget()
        assert isinstance(popup, QMenu)
        popup.close()
        assert len(shown) == 12
        _let_go()
        assert len(window.findChildren(QMenu)) == before
    finally:
        _close(window)


def test_the_edit_menus_align_outlives_the_right_click_that_showed_it() -> None:
    """Closed once with two parts selected, it was gone from the Edit menu too, and the next
    right-click raised."""
    window = _blank_window()
    try:
        for ref, row in (("R1", 5), ("R2", 10)):
            assert window.bus.dispatch("component.place", PlaceComponentPayload(
                ref=ref, value="1k", footprint_id="r-axial-3", anchor=HoleCoord(10, row))).ok
        window.show()
        window.scene.select_components([c.id for c in window.bus.document.components])
        for _ in range(3):
            window._on_selection_more()
            popup = QApplication.activePopupWidget()
            assert isinstance(popup, QMenu)
            assert window.menu_board_align.menuAction() in popup.actions()
            popup.close()
            _let_go()
            assert shiboken6.isValid(window.menu_board_align) and window.menu_board_align.actions()
    finally:
        _close(window)


@pytest.mark.parametrize("undos", [1, 2])
def test_show_goes_when_the_move_is_undone(undos: int) -> None:
    """Undone twice the board itself is gone, and Show raised a KeyError on it."""
    from perfboard_studio.ui.main import MainWindow

    window = MainWindow(_with_wire_to_r1())
    try:
        window.on_add_board()
        added = window.bus.board_id
        window._on_board_picked(system.FIRST_BOARD)
        assert window.move_to_board("cmp-2", added).ok
        offer, act = window._status_offer, window._status_offer_act
        assert offer is not None and act is not None and not offer.isHidden()
        for _ in range(undos):
            window.on_undo()
        assert offer.isHidden() and window._status_offer_act is None
        # And pressed all the same, it takes nobody to a board the part is not on.
        act()
        assert window.bus.board_id == system.FIRST_BOARD
    finally:
        _close(window)


def test_a_part_gone_since_the_menu_opened_is_refused_and_raises_nothing() -> None:
    from perfboard_studio.ui.main import MainWindow

    window = MainWindow(_with_wire_to_r1())
    try:
        window.on_add_board()
        added = window.bus.board_id
        before = window.bus.system_document
        assert not window.move_to_board("cmp-99", added).ok
        assert "cmp-99" in window.statusBar().currentMessage() and window.bus.system_document is before
    finally:
        _close(window)


def test_a_dialog_goes_once_it_is_answered(monkeypatch: pytest.MonkeyPatch) -> None:
    window = _blank_window()
    try:
        # A dialog of the window's own takes a stub, as the menus' exec does not.
        monkeypatch.setattr(QMessageBox, "exec", lambda self: self.reject())
        asked: list[QDialog] = []

        class _Shut(QDialog):
            def exec(self) -> int:  # type: ignore[override]
                asked.append(self)
                return 0

        monkeypatch.setattr(type(window), "about_dialog", lambda self: _Shut(self))
        _let_go()
        before = len(window.findChildren(QDialog))
        for _ in range(2):
            window.on_about()
            assert not window._confirm("Title", "Body", "Delete")
        assert len(asked) == 2
        _let_go()
        assert len(window.findChildren(QDialog)) == before
    finally:
        _close(window)


def test_what_a_window_put_off_goes_with_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run after the window was deleted, one of these asked a deleted dock whether it was
    hidden: an access violation in whichever later test next waited."""
    window = _blank_window()
    ran: list[str] = []
    for name in ("_share_the_middle", "_pin_default_sizes", "_release_default_sizes"):
        monkeypatch.setattr(type(window), name, lambda self, n=name: ran.append(n))
    window.show()
    window._two_turns_on(window._share_the_middle)
    window._mark_saved()
    window.close()
    window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    ran.clear()
    QTest.qWait(50)
    assert ran == []
