"""A resized window: the side panels keep their widths and the views take the room.

Qt shares a window's growth between its docks in proportion, so a window opened small and
maximised gave most of the new room to the parts list.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib

import pytest
from PySide6.QtCore import Qt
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
    made.resize(1200, 750)
    made.show()
    settle()
    yield made
    made.close()
    made.deleteLater()


def widths(window: MainWindow) -> tuple[int, int, int]:
    return (
        window.dock_library.width(), window.dock_board.width(), window.dock_properties.width()
    )


def test_the_board_takes_the_room_a_window_gains(window) -> None:
    left, board, right = widths(window)
    window.resize(1920, 1000)
    # In the same turn, or the panels jump under a window being dragged.
    assert widths(window) == (left, board + 720, right)
    settle()
    assert widths(window) == (left, board + 720, right)
    window.resize(1200, 750)
    settle()
    assert widths(window) == (left, board, right)


def test_a_panel_squeezed_by_a_narrow_window_comes_back(window) -> None:
    was = widths(window)
    window.resize(820, 700)
    settle()
    assert widths(window) != was and window.dock_board.width() > 200
    window.resize(1200, 750)
    settle()
    assert widths(window) == was


def test_a_width_somebody_dragged_is_the_one_kept(window) -> None:
    left, board, right = widths(window)
    window.resizeDocks(
        [window.dock_library, window.dock_board, window.dock_properties],
        [left + 60, board - 60, right], Qt.Orientation.Horizontal,
    )
    settle()
    dragged = widths(window)
    assert dragged[0] == left + 60
    window.resize(1700, 900)
    settle()
    assert widths(window) == (left + 60, dragged[1] + 500, right)


def test_two_views_side_by_side_share_it(window) -> None:
    window.resize(1500, 900)
    window.act_split_2d_3d.trigger()
    settle()
    left, board, right = widths(window)
    other = window.dock_3d.width()
    window.resize(1900, 900)
    settle()
    assert (window.dock_library.width(), window.dock_properties.width()) == (left, right)
    assert window.dock_board.width() + window.dock_3d.width() == board + other + 400
    assert abs(window.dock_board.width() - window.dock_3d.width() - (board - other)) < 60


def test_the_tab_behind_does_not_speak_for_its_group(window) -> None:
    """The panel behind a tab keeps the width it last had in front."""
    window.dock_nets.raise_()
    settle()
    left = window.dock_nets.width()
    window.resize(1800, 900)
    window.dock_library.raise_()
    settle()
    window.resize(1500, 900)
    settle()
    assert window.dock_library.width() == left


def test_the_parts_list_alone_with_no_view_beside_it_is_left_to_qt(window) -> None:
    for dock in window._view_docks():
        dock.close()
    settle()
    window.resize(1700, 900)
    settle()
    assert window.dock_library.width() > 0


@pytest.mark.parametrize("size", [(1600, 900), (1100, 700), (1600, 560), (1100, 560)])
def test_beside_the_3d_view_the_boards_bar_fits_and_clears_the_rail(window, size) -> None:
    """The bar in the board's corner looked at the canvas's width and not at the rail down its
    side, and had nothing left to give up at 288 px: it ran off both edges."""
    window.act_split_2d_3d.trigger()
    window.resize(*size)
    settle()
    bar, rail = window.board_view_tools, window.board_tools
    assert window.view.rect().contains(bar.geometry())
    assert not bar.geometry().intersects(rail.geometry())
    shown = [b.defaultAction() for b in bar.buttons if b.isVisibleTo(bar)]
    assert window.act_simulate in shown and window.act_fit in shown
    # What was given up is back with the room, except the words the font may not leave.
    window.act_split_2d_3d.trigger()
    window.resize(3000, 1000)
    settle()
    assert all(b.isVisibleTo(bar) for b in bar.buttons)


def test_the_sheets_bar_clears_its_rail_too(window) -> None:
    window.act_show_schematic.trigger()
    for size in ((1100, 700), (820, 520), (1900, 1000)):
        window.resize(*size)
        settle()
        bar, sheet = window.sheet_view_tools, window.schematic_view
        assert sheet.rect().contains(bar.geometry()), size
        assert not bar.geometry().intersects(window.sheet_tools.geometry()), size
        assert window.sheet_simulate_button.isVisibleTo(bar)


@pytest.mark.parametrize(("width", "library", "kept"), [
    (1280, 526, False), (1366, 569, False), (1440, 606, False), (1920, 952, False),
    (1280, 450, True), (1920, 600, True),
])
def test_a_saved_library_over_the_board_is_put_right_and_a_wide_one_is_kept(
    monkeypatch, width: int, library: int, kept: bool
) -> None:
    """At 1920 px a layout with the library across half of the window was put right, and the
    same layout on a laptop came back as it was, with Properties squeezed beside it."""
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    monkeypatch.setattr(MainWindow, "_create_3d_widget", lambda self: QWidget())
    doc = parse_document_or_throw(EXAMPLE.read_text(encoding="utf-8"))

    def start() -> MainWindow:
        made = MainWindow(doc)
        made.resize(width, 750)
        made.show()
        settle()
        return made

    first = start()
    row = [first.dock_library, first.dock_board, first.dock_properties]
    first.resizeDocks(row, [library, width - library - 240, 240], Qt.Orientation.Horizontal)
    settle()
    saved = first.dock_library.width()
    assert abs(saved - library) <= 12
    first.close()
    first.deleteLater()

    again = start()
    try:
        left, _board, right = widths(again)
        if kept:
            assert abs(left - saved) <= 2
        else:
            assert abs(left - again.LAYOUT_LEFT_WIDTH) <= 40 and right >= 290
    finally:
        again.close()
        again.deleteLater()
