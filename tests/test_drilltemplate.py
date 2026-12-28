"""The Case window: dragging holes about, what it says, and the page it saves."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import dataclasses
from pathlib import Path

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from perfboard_studio import enclosure as enc
from perfboard_studio.commands import SetEnclosurePayload
from perfboard_studio.model import CaseSide, Enclosure, PerfDocument
from perfboard_studio.ui.drilltemplate import DrillTemplateDialog
from tests.test_enclosure import LOOKUP, PEDAL, _bus, _id


def _dialog(doc: PerfDocument | None = None) -> DrillTemplateDialog:
    app = QApplication.instance() or QApplication([])
    dialog = DrillTemplateDialog(doc or _bus().document, LOOKUP, "en", None)
    dialog.show()
    app.processEvents()
    return dialog


def _hole(dialog: DrillTemplateDialog, ref: str) -> int:
    part = _id(dialog._doc, ref)
    return next(i for i, hole in enumerate(dialog.enclosure.holes) if hole.part == part)


def _drag(dialog: DrillTemplateDialog, start: QPointF, end: QPointF) -> None:
    QTest.mousePress(dialog.view, Qt.MouseButton.LeftButton, pos=start.toPoint())
    QTest.mouseMove(dialog.view, end.toPoint())
    QTest.mouseRelease(dialog.view, Qt.MouseButton.LeftButton, pos=end.toPoint())


def test_it_opens_with_everything_laid_out_and_ready_to_keep() -> None:
    dialog = _dialog()
    assert len(dialog.enclosure.holes) == len(PEDAL)
    assert dialog.verdict.text() == "Everything fits, the board too."
    bus = _bus()
    assert bus.dispatch("enclosure.set", SetEnclosurePayload(dialog.enclosure)).ok


@pytest.mark.parametrize("side", enc.SIDES)
def test_a_point_of_a_side_is_found_again_under_the_mouse(side: CaseSide) -> None:
    dialog = _dialog()
    view = dialog.view
    x, y = 6.0, 9.0
    there, back_x, back_y = view.from_view(view.to_view(side, x, y), "face")
    assert (there, back_x, back_y) == (side, pytest.approx(x), pytest.approx(y))


def test_a_hole_is_dragged_to_another_side_and_said_when_it_does_not_fit() -> None:
    dialog = _dialog()
    view = dialog.view
    index = _hole(dialog, "RV1")
    hole = dialog.enclosure.holes[index]
    foot = dialog.enclosure.holes[_hole(dialog, "SW1")]
    _drag(dialog, view.to_view("face", hole.x, hole.y), view.to_view("face", foot.x, foot.y))
    assert "too close" in dialog.verdict.text()
    now = dialog.enclosure.holes[index]
    _drag(dialog, view.to_view("face", now.x, now.y), view.to_view("bottom", 0.0, 15.0))
    moved = dialog.enclosure.holes[_hole(dialog, "RV1")]
    assert moved.side == "bottom" and abs(moved.x) <= 1.0 and abs(moved.y - 15.0) <= 1.0
    assert moved.x * 2 == round(moved.x * 2)


@pytest.mark.parametrize("side", enc.SIDES)
def test_an_arrow_key_moves_a_hole_the_way_it_points(side: CaseSide) -> None:
    dialog = _dialog()
    part = _id(dialog._doc, "D1")
    dialog._set(Enclosure("1590n1", holes=(enc.PanelHole(side, 0.0, 10.0, 5.0, part),)))
    dialog._pick(0)
    view = dialog.view
    for key, way in ((Qt.Key.Key_Left, (-1, 0)), (Qt.Key.Key_Up, (0, -1)), (Qt.Key.Key_Right, (1, 0)), (Qt.Key.Key_Down, (0, 1))):
        before = dialog.enclosure.holes[0]
        QTest.keyClick(view, key)
        after = dialog.enclosure.holes[0]
        step = view.to_view(side, after.x, after.y) - view.to_view(side, before.x, before.y)
        assert (round(step.x() / view._scale() * 2), round(step.y() / view._scale() * 2)) == way
    QTest.keyClick(view, Qt.Key.Key_R)
    assert dialog.enclosure.holes[0].turn == 1


def test_a_part_loses_its_hole_and_gets_it_back() -> None:
    dialog = _dialog()
    row = next(r for r in range(dialog.parts.count()) if dialog.parts.item(r).text().startswith("RV2"))
    dialog.parts.item(row).setCheckState(Qt.CheckState.Unchecked)
    assert len(dialog.enclosure.holes) == len(PEDAL) - 1
    assert "RV2" in dialog.verdict.text()
    # Choosing another case leaves it out still.
    dialog.case.setCurrentIndex(dialog.case.findData("1590bb"))
    assert dialog.enclosure.turned and len(dialog.enclosure.holes) == len(PEDAL) - 1
    others = dialog.enclosure.holes
    dialog.parts.item(row).setCheckState(Qt.CheckState.Checked)
    assert dialog.enclosure.holes[:-1] == others
    assert dialog.verdict.text() == "Everything fits, the board too."


def test_a_case_of_ones_own_keeps_its_holes_and_what_was_typed() -> None:
    dialog = _dialog()
    before = dialog.enclosure.holes
    dialog.case.setCurrentIndex(dialog.case.findData(enc.CUSTOM))
    assert dialog.enclosure.holes == before and dialog.own.isVisibleTo(dialog)
    dialog.sizes["length"].setValue(140.0)
    assert dialog.enclosure.size is not None and dialog.enclosure.size.length == 140.0
    assert dialog.enclosure.holes == before
    dialog._on_again()
    assert dialog.enclosure.case == enc.CUSTOM and len(dialog.enclosure.holes) == len(PEDAL)
    assert _bus().dispatch("enclosure.set", SetEnclosurePayload(dialog.enclosure)).ok
    dialog.case.setCurrentIndex(dialog.case.findData("1590n1"))
    assert dialog.enclosure.size is None


def test_a_hole_whose_part_was_deleted_is_not_kept() -> None:
    bus = _bus()
    laid = enc.arrange(bus.document, LOOKUP)
    doc = dataclasses.replace(
        bus.document, enclosure=laid, parts=tuple(part for part in bus.document.parts if part.ref != "RV1")
    )
    dialog = _dialog(doc)
    assert len(dialog.enclosure.holes) == len(laid.holes) - 1


def test_the_page_is_saved_at_its_true_size(tmp_path: Path) -> None:
    dialog = _dialog()
    path = tmp_path / "case.pdf"
    assert dialog.on_save(path)
    pdf = QPdfDocument()
    pdf.load(str(path))
    points = pdf.pagePointSize(0)
    assert (points.width() / 72 * 25.4, points.height() / 72 * 25.4) == (pytest.approx(210, abs=0.5), pytest.approx(297, abs=0.5))
    pdf.close()
    # Past A3 a PDF would be scaled down to its page, so only the drawing is offered.
    dialog.case.setCurrentIndex(dialog.case.findData(enc.CUSTOM))
    dialog.sizes["length"].setValue(400.0)
    assert dialog.default_path().suffix == ".svg"
    assert dialog.on_save(tmp_path / "large.pdf")
    assert not (tmp_path / "large.pdf").exists() and (tmp_path / "large.pdf.svg").exists()
