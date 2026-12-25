"""Home goes when a panel or a change to the circuit comes, whoever asked for it."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QDockWidget, QFileDialog, QMessageBox

from perfboard_studio.ui import main as main_module
from tests.test_home_keys import _home_window
from tests.test_ui import _close


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication(["perfboard-studio-tests"])


def beside_home(window) -> list[str]:
    """The panels standing beside Home: there is no room for any."""
    if not window.home_is_showing():
        return []
    return [d.objectName() for d in window.findChildren(QDockWidget) if d.isVisible()]


NET = main_module.examples_dir() / "ne555-astable.net"


def test_a_netlist_dropped_on_home_is_shown_on_the_whole_window(monkeypatch) -> None:
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    window = _home_window(monkeypatch, 1366)
    try:
        window.import_netlist_from(NET)
        QApplication.processEvents()
        assert window.bus.document.parts
        assert not window.home_is_showing() and window.schematic_is_showing()
        assert not window.header.isHidden() and not window.statusBar().isHidden()
    finally:
        _close(window)


def test_an_import_called_off_leaves_home_where_it_is(monkeypatch) -> None:
    window = _home_window(monkeypatch, 1366)
    try:
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
        window.on_import_netlist()
        assert window.home_is_showing() and not beside_home(window)
        # A file chosen, and the look over its parts called off.
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(NET), ""))
        monkeypatch.setattr(
            main_module.KicadImportDialog, "exec", lambda self: QDialog.DialogCode.Rejected
        )
        window.on_import_netlist()
        assert window.home_is_showing() and not beside_home(window)
        assert not window.bus.document.parts
    finally:
        _close(window)


@pytest.mark.parametrize(
    ("command", "dock"),
    [
        ("act_schematic", "dock_schematic"), ("act_board_panel", "dock_board"),
        ("act_guide_panel", "dock_guide"), ("act_part_list_panel", "dock_part_list"),
        ("act_nets_panel", "dock_nets"),
    ],
)
def test_a_command_run_straight_from_the_menu_bar_leaves_home(monkeypatch, command, dock) -> None:
    """As Alt and a letter, and a Mac's own menu bar, run it: past what ☰ does first."""
    window = _home_window(monkeypatch, 1366)
    try:
        getattr(window, command).trigger()
        QApplication.processEvents()
        panel = getattr(window, dock)
        assert not window.home_is_showing()
        assert not panel.isHidden() and not panel.visibleRegion().isEmpty()
        # The rest of the window is back too, not that panel alone -- but for the guide, in
        # front of which the editing panels step aside (assembly mode).
        assert window.dock_properties.isHidden() == (dock == "dock_guide")
        assert not window.statusBar().isHidden()
    finally:
        _close(window)


def test_a_drawing_tool_picked_over_home_is_in_hand_on_the_board(monkeypatch) -> None:
    window = _home_window(monkeypatch, 1366)
    try:
        window.act_draw["bare-wire"].trigger()
        QApplication.processEvents()
        assert not window.home_is_showing() and window.board_is_showing()
        assert window.act_draw["bare-wire"].isChecked()
    finally:
        _close(window)
