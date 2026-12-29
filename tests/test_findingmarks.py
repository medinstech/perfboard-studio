"""The marks on the board where the Problems bar counts something (``ui/findingmarks.py``)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
from collections.abc import Iterator
from dataclasses import replace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFontDatabase, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from perfboard_studio.model import HoleCoord, PerfDocument
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui import i18n
from perfboard_studio.ui.findingmarks import FindingMark
from perfboard_studio.ui.main import ROLE_COMPONENT_IDS, MainWindow
from perfboard_studio.ui.problems import advice

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _board(path: str) -> PerfDocument:
    return parse_document_or_throw((ROOT / path).read_text(encoding="utf-8"))


def _two_parts_in_one_place() -> PerfDocument:
    """The NE555 board with R2 set down on the chip."""
    document = _board("examples/ne555-astable.perf")
    chip = next(c for c in document.components if c.ref == "U1")
    at = HoleCoord(chip.anchor.col, chip.anchor.row + 1)
    return replace(
        document,
        components=tuple(replace(c, anchor=at) if c.ref == "R2" else c for c in document.components),
    )


@pytest.fixture
def opened() -> Iterator:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    i18n.set_language("en")
    windows: list[MainWindow] = []

    def _open(document: PerfDocument) -> MainWindow:
        window = MainWindow(document)
        window.resize(1366, 768)
        window.show()
        window.show_board()
        QApplication.processEvents()
        window.view.fit_board()
        QApplication.processEvents()
        windows.append(window)
        return window

    yield _open
    for window in windows:
        window.bus.mark_saved() if hasattr(window.bus, "mark_saved") else None
        window.hide()
        window.deleteLater()


def _placed(window: MainWindow) -> dict[str | HoleCoord | None, QPointF]:
    """Each mark's middle in scene coordinates."""
    transform = window.view.transform()
    back = transform.inverted()[0]
    return {
        mark.component_id or mark.hole: back.map(rect.center())
        for mark, rect in window.scene.marks_layer.placed(transform)
    }


@pytest.mark.parametrize("path", sorted((ROOT / "examples").glob("*.perf")), ids=lambda path: path.stem)
def test_a_board_that_is_ready_to_build_has_no_mark(opened, path) -> None:
    """A gap the guide checks at the bench and a wire that could be neater are not wrong."""
    window = opened(_board(f"examples/{path.name}"))
    assert window.scene.finding_marks == ()


def test_each_part_in_the_wrong_place_has_one_mark_that_says_why(opened) -> None:
    window = opened(_two_parts_in_one_place())
    ids = {c.ref: c.id for c in window.bus.document.components}
    marked = [mark.component_id for mark in window.scene.finding_marks]
    assert len(marked) == len(set(marked)) and {ids["R2"], ids["U1"]} <= set(marked)
    mark = next(m for m in window.scene.finding_marks if m.component_id == ids["R2"])
    assert mark.severity == "error" and advice("drc", "body-overlap") in mark.note
    assert window.scene.finding_tip_at(_placed(window)[ids["R2"]]) == mark.note


def test_a_click_on_a_mark_opens_the_drawer_at_its_row(opened) -> None:
    window = opened(_two_parts_in_one_place())
    resistor = next(c for c in window.bus.document.components if c.ref == "R2")
    assert not window.problems_bar.expanded
    QTest.mouseClick(
        window.view.viewport(), Qt.MouseButton.LeftButton,
        pos=window.view.mapFromScene(_placed(window)[resistor.id]),
    )
    QApplication.processEvents()
    assert window.problems_bar.expanded
    row = window.drc_tree.currentItem()
    assert row is not None and resistor.id in row.data(0, ROLE_COMPONENT_IDS)


def test_a_part_is_pulled_away_by_its_mark(opened) -> None:
    """The mark of a part put down in the wrong place stands on its corner, where a hand goes
    to take it back: the press opened the drawer and the part stayed. It is that part that
    comes, though the chip it was put down on is what the mark stands over."""
    window = opened(_two_parts_in_one_place())
    port = window.view.viewport()
    resistor = next(c for c in window.bus.document.components if c.ref == "R2")
    # Selected once before: with no fonts to measure, Properties changes the board's room.
    window.scene.select_components([resistor.id])
    QTest.qWait(50)
    start = window.view.mapFromScene(_placed(window)[resistor.id])
    for kind, along in (
        (QEvent.Type.MouseButtonPress, 0),
        *((QEvent.Type.MouseMove, 13 * step) for step in range(1, 7)),
        (QEvent.Type.MouseButtonRelease, 78),
    ):
        at = QPointF(start - QPoint(along, 0))
        button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
        event = QMouseEvent(
            kind, at, QPointF(port.mapToGlobal(at.toPoint())), button, held, Qt.KeyboardModifier.NoModifier
        )
        QApplication.sendEvent(port, event)
        QApplication.processEvents()
    before = {c.id: c.anchor for c in _two_parts_in_one_place().components}
    moved = {c.id for c in window.bus.document.components if c.anchor != before[c.id]}
    assert moved == {resistor.id}
    assert not window.problems_bar.expanded


@pytest.mark.parametrize("path", ["tools/diffcheck/golden/dense.perf", ""])
def test_every_mark_goes_to_its_own_row(opened, path) -> None:
    """A hole is named by the findings of the parts in it too, and the first row that named
    it was not the one the mark had just said."""
    window = opened(_board(path) if path else _two_parts_in_one_place())
    assert window.scene.finding_marks
    for mark in window.scene.finding_marks:
        window.scene.findingPicked.emit(mark)
        assert window.drc_tree.currentItem().text(1) == mark.row


def test_a_holes_mark_keeps_off_a_part_that_is_not_in_it(opened) -> None:
    window = opened(_board("examples/ne555-astable.perf"))
    chip = next(c for c in window.bus.document.components if c.ref == "U1")
    item = window.scene.component_items[chip.id]
    # The hole beside the chip's first pin column: a diagonal to the right is on its body.
    beside = HoleCoord(chip.anchor.col - 1, chip.anchor.row)
    assert not item.has_pin_at(beside) and item.has_pin_at(chip.anchor)
    window.scene.set_finding_marks([FindingMark("warning", "", hole=beside)])
    transform = window.view.transform()
    ((_mark, rect),) = window.scene.marks_layer.placed(transform)
    shared = transform.mapRect(item.mapRectToScene(item.mark_rect())).intersected(rect)
    assert max(0.0, shared.width()) * max(0.0, shared.height()) < 0.1 * rect.width() * rect.height()


def test_a_warning_is_marked_as_one_and_a_part_with_an_error_too_as_an_error(opened) -> None:
    window = opened(_board("tools/diffcheck/golden/dense.perf"))
    wrong = {
        cid for v in window._last_violations if v.severity == "error" for cid in v.component_ids
    }
    for mark in window.scene.finding_marks:
        if mark.component_id is not None:
            assert (mark.severity == "error") == (mark.component_id in wrong)
    assert any(m.severity == "warning" and m.component_id for m in window.scene.finding_marks)
    assert any(m.component_id is None and m.hole for m in window.scene.finding_marks)


def test_marks_follow_the_board_and_can_be_put_away(opened) -> None:
    window = opened(_two_parts_in_one_place())
    before = _placed(window)
    window.on_flip_board()
    QApplication.processEvents()
    flipped = _placed(window)
    assert set(flipped) == set(before)
    for part, at in flipped.items():
        item = window.scene.component_items[part]
        reach = 18 / window.view.transform().m11()
        assert item.mapRectToScene(item.mark_rect()).adjusted(-reach, -reach, reach, reach).contains(at)

    at = next(iter(flipped.values()))
    window.act_problem_marks.setChecked(False)
    assert not window.scene.marks_layer.isVisible() and window.scene.finding_mark_at(at) is None
    # The scene is drawn afresh by every command, and stays as it was asked to be.
    window.scene.set_document(window.bus.document)
    assert not window.scene.marks_layer.isVisible()


def test_a_mark_keeps_off_the_name_and_the_holes_of_its_part_where_it_can(opened) -> None:
    if not QFontDatabase.families():
        pytest.skip("no fonts to measure the names with")
    window = opened(_board("examples/ne555-astable.perf"))
    marks = [
        FindingMark("warning", "", component_id=c.id) for c in window.bus.document.components
    ]
    window.scene.set_finding_marks(marks)
    transform = window.view.transform()
    names = [
        window.scene.component_items[key].reference_rect(transform.map(where[0]), where[1])
        for key, where in window.scene.reference_placements(transform).items() if where is not None
    ]
    placed = window.scene.marks_layer.placed(transform)
    assert len(placed) == len(marks)
    for mark, rect in placed:
        item = window.scene.component_items[mark.component_id]
        for other in (*names, *item.what_a_mark_may_not_cover(transform)):
            shared = other.intersected(rect)
            covered = max(0.0, shared.width()) * max(0.0, shared.height())
            assert covered <= 0.3 * rect.width() * rect.height(), item.comp.ref


def test_a_print_and_a_picture_have_none() -> None:
    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.ui.view2d import print_scene

    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    assert print_scene(_two_parts_in_one_place(), footprint_lookup(), "top").finding_marks == ()
