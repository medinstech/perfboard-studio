"""Delete on the sheet, with more than one symbol selected."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from .test_header_home import _qapp  # noqa: F401
from .test_ui import _add, _blank_window, _close


def _drawn():  # type: ignore[no-untyped-def]
    window = _blank_window()
    for ref in ("R1", "R2", "R3"):
        _add(window, ref, "r-axial-3", "1k")
    window.show_schematic()
    QApplication.processEvents()
    return window


def test_deleting_every_symbol_is_one_undo_step() -> None:
    """Ctrl+A and Delete on eight symbols was eight undo steps, and the status bar named the
    last one alone."""
    window = _drawn()
    try:
        before = len(window.bus.history())
        window.show()
        window.library_filter.setFocus()
        QApplication.processEvents()
        window.on_select_all()
        window.on_sheet_delete()
        assert not window.bus.document.parts
        assert len(window.bus.history()) == before + 1
        assert "3 parts" in window.statusBar().currentMessage()
        window.bus.undo()
        assert [part.ref for part in window.bus.document.parts] == ["R1", "R2", "R3"]
    finally:
        _close(window)


def test_deleting_one_symbol_still_names_it() -> None:
    window = _drawn()
    try:
        window.schematic_view.set_selection(["R2"], [])
        window.on_sheet_delete()
        assert [part.ref for part in window.bus.document.parts] == ["R1", "R3"]
        assert "R2" in window.statusBar().currentMessage()
    finally:
        _close(window)


def test_delete_with_the_sheet_in_sight_leaves_the_board_behind_it_alone(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The menu's Delete, or the key with the keyboard in the Library: it took what was still
    selected on the board nobody could see."""
    from perfboard_studio.commands import PlaceComponentPayload
    from perfboard_studio.model import HoleCoord

    window = _drawn()
    try:
        placed = window.bus.dispatch("component.place", PlaceComponentPayload(
            ref="R9", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(5, 5)))
        assert placed.ok, placed.message
        window.scene.select_all()
        window.show()
        window.show_schematic()
        window.library_filter.setFocus()
        QApplication.processEvents()
        monkeypatch.setattr(type(window), "_confirm", lambda *_: True)
        window.schematic_view.set_selection(["R1"], [])
        window.act_delete.trigger()
        assert [c.ref for c in window.bus.document.components] == ["R9"]
        assert [part.ref for part in window.bus.document.parts] == ["R2", "R3"]
    finally:
        _close(window)


def test_the_windows_undo_labels_are_said_in_turkish() -> None:
    """Built in the window and so in no engine table: one said "Delete 1 conductor(s)"."""
    from perfboard_studio.ui import i18n
    from perfboard_studio.ui.engine_text import say

    i18n.set_language("tr")
    try:
        assert say("Delete 1 conductor") == "1 iletkeni sil"
        assert say("Use the current package on 3 parts") == "3 parçada güncel kılıfı kullan"
        assert say("Paste at A1") == "A1 deliğine yapıştır"
        assert say("Delete 3 parts from the schematic") == "Şemadan 3 parçayı sil"
    finally:
        i18n.set_language("en")


def test_the_sheet_deletes_a_wire_from_wherever_it_is_asked() -> None:
    """The Delete key knew a selected wire and the menu's Delete did not: it asked only for
    symbols and notes."""
    from perfboard_studio.model import NetNode

    window = _drawn()
    try:
        view = window.schematic_view
        asked: list[object] = []
        view.wireDeleteRequested.disconnect()
        view.wireDeleteRequested.connect(asked.append)
        assert not view.delete_selection()
        view.selected_wire = (NetNode("R1", "1"), NetNode("R2", "1"))
        assert view.delete_selection()
        assert asked == [[("R1", "1", "R2", "1")]]
        assert len(window.bus.document.parts) == 3
    finally:
        _close(window)
