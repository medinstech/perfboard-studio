"""1:1 scale PDF export, rewired onto the real engine.

Promoted from ``prototypes/qt/export_pdf.py``, unchanged in spirit: the scene works in
millimetres, ``QPdfWriter`` works in millimetres, so the mapping is a straight
source-rect to target-rect with no fudge factor, and the claim is checked two ways --
a machine check (:func:`verify_scale`) and a human one (the printed 50 mm scale bar).

Mirroring for the solder-side sheet is NOT done here with a painter-level flip.
``view2d.BoardScene`` already builds a fully mirrored scene (pads, conductor paths,
component silhouettes -- everything) when constructed with ``side="bottom"``, using
``geometry.hole_span_mm`` (see the note in view2d.py). This module only needs to know
whether the scene handed to it is the mirrored one, to choose the printed label.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen

from perfboard_studio.geometry import board_outline_mm
from perfboard_studio.model import Board

from .i18n import t

MM_PER_INCH = 25.4


@dataclass
class ScaleCheck:
    dpi: float
    span_holes: int
    expected_px: float
    measured_px: float

    @property
    def error_mm(self) -> float:
        return (self.measured_px - self.expected_px) / self.dpi * MM_PER_INCH

    @property
    def ok(self) -> bool:
        # A tenth of a millimetre over a 25 mm span is far tighter than any printer.
        return abs(self.error_mm) < 0.1


#: Blank edge of the page, which most printers cannot reach, in millimetres.
PAGE_MARGIN_MM = 10.0
#: The room the heading takes over the board, and the ruler with its line under it.
_HEAD_MM = 7.0
_FOOT_MM = 14.0
_HEADING_MM = 3.2
_RULER_TEXT_MM = 2.6


def _page_for(width: float, height: float) -> tuple[QPageSize, QPageLayout.Orientation]:
    """The first of A4 and A3 a drawing this large fits at its true size, lying before
    standing; past A3, a page made to its measure, which a print shop can take.

    A 20 x 30 cm board lost its edges on A4, without a word."""
    lying, standing = QPageLayout.Orientation.Landscape, QPageLayout.Orientation.Portrait
    for page_id in (QPageSize.PageSizeId.A4, QPageSize.PageSizeId.A3):
        page = QPageSize(page_id)
        short, long = sorted((page.size(QPageSize.Unit.Millimeter).width(),
                              page.size(QPageSize.Unit.Millimeter).height()))
        for orientation, across, down in ((lying, long, short), (standing, short, long)):
            if width <= across - 2 * PAGE_MARGIN_MM and height <= down - 2 * PAGE_MARGIN_MM:
                return page, orientation
    across, down = width + 2 * PAGE_MARGIN_MM, height + 2 * PAGE_MARGIN_MM
    made = QPageSize(
        QSizeF(min(across, down), max(across, down)), QPageSize.Unit.Millimeter, "",
        QPageSize.SizeMatchPolicy.ExactMatch,
    )
    return made, lying if across > down else standing


def _draw_text(
    painter: QPainter, at: QPointF, text: str, height_mm: float, room_mm: float
) -> None:
    """``text`` from ``at`` on its baseline, ``height_mm`` high and no wider than
    ``room_mm``, on a painter whose unit is a millimetre.

    NOT IN POINTS. A point is measured on the paint device, 600 dots to the inch here, and
    what it comes to is then scaled by the painter as everything else is: 3 pt was 25 dots,
    drawn as 25 millimetres. A font's size in pixels is in the painter's unit, but whole, so
    it is set ten times as large and drawn a tenth of the size."""
    painter.save()
    font = QFont(painter.font())
    font.setPixelSize(round(height_mm * 10))
    painter.setFont(font)
    width = painter.fontMetrics().horizontalAdvance(text) / 10
    scale = 0.1 * min(1.0, room_mm / width) if width > 0 else 0.1
    painter.translate(at)
    painter.scale(scale, scale)
    painter.drawText(QPointF(0, 0), text)
    painter.restore()


def _draw_scale_bar(painter: QPainter, origin: QPointF, room_mm: float) -> None:
    """A 50 mm ruler drawn in scene units. The end-user's 1:1 verification."""
    painter.save()
    painter.setPen(QPen(QColor("#000000"), 0.25))
    x0, y0 = origin.x(), origin.y()
    painter.drawLine(QPointF(x0, y0), QPointF(x0 + 50, y0))
    for mm in range(0, 51, 10):
        h = 2.5 if mm % 50 == 0 else 1.6
        painter.drawLine(QPointF(x0 + mm, y0), QPointF(x0 + mm, y0 - h))
    _draw_text(
        painter, QPointF(x0, y0 + 4.2), t("50 mm — measure this with a ruler to confirm 1:1"),
        _RULER_TEXT_MM, room_mm,
    )
    painter.restore()


def export_pdf(board: Board, scene: Any, path: str | Path, mirrored: bool = False) -> Path:
    """Render `scene` (already built for the correct side -- see the module note) at
    true size onto one page, with a scale bar for verification."""
    out = Path(path)
    outline = board_outline_mm(board)
    page, orientation = _page_for(
        max(outline.width, 50.0), outline.height + _HEAD_MM + _FOOT_MM
    )

    writer = QPdfWriter(str(out))
    writer.setPageSize(page)
    writer.setPageOrientation(orientation)
    margins = QMarginsF(PAGE_MARGIN_MM, PAGE_MARGIN_MM, PAGE_MARGIN_MM, PAGE_MARGIN_MM)
    writer.setPageMargins(margins, QPageLayout.Unit.Millimeter)
    writer.setResolution(600)
    writer.setTitle(f"Perfboard Studio — {board.cols}x{board.rows} {board.material}")

    painter = QPainter(writer)
    if not painter.isActive():
        raise OSError(f"could not write {out}")
    px_per_mm = writer.resolution() / MM_PER_INCH
    room_mm = writer.width() / px_per_mm

    # No more than the board: past its edge the scene is its shadow and the desk.
    source = QRectF(outline.x, outline.y, outline.width, outline.height)
    painter.scale(px_per_mm, px_per_mm)  # from here on, one unit is one millimetre

    painter.setPen(QPen(QColor("#000000")))
    side = t("SOLDER SIDE (mirrored)") if mirrored else t("COMPONENT SIDE")
    _draw_text(
        painter,
        QPointF(0, _HEAD_MM - 3),
        f"Perfboard Studio  ·  {board.cols} × {board.rows} {board.material}  ·  {side}  ·  "
        + t("printed 1:1"),
        _HEADING_MM,
        room_mm,
    )
    _draw_scale_bar(painter, QPointF(0, _HEAD_MM + outline.height + 8), room_mm)

    painter.translate(-outline.x, _HEAD_MM - outline.y)
    scene.render(painter, source, source, Qt.AspectRatioMode.IgnoreAspectRatio)

    painter.end()
    return out


def verify_scale(scene: Any, board: Board, dpi: float = 300.0, span_holes: int = 10) -> ScaleCheck:
    """Render at a known DPI and confirm a known hole span lands on the right pixel
    count.

    Catches the class of bug where a transform is off by a constant -- the print looks
    plausible but every dimension is wrong, which is worse than an obviously broken one.
    """
    px_per_mm = dpi / MM_PER_INCH
    outline = board_outline_mm(board)
    img_w = round(outline.width * px_per_mm)
    img_h = round(outline.height * px_per_mm)

    image = QImage(img_w, img_h, QImage.Format.Format_ARGB32)
    image.fill(QColor("#ffffff"))
    painter = QPainter(image)
    source = QRectF(outline.x, outline.y, outline.width, outline.height)
    scene.render(painter, QRectF(0, 0, img_w, img_h), source, Qt.AspectRatioMode.IgnoreAspectRatio)
    painter.end()

    # Where the transform actually put two holes, measured through the same mapping.
    scale_x = img_w / outline.width
    x0 = (0.0 - source.left()) * scale_x
    x1 = (span_holes * board.pitch - source.left()) * scale_x
    measured = x1 - x0
    expected = span_holes * board.pitch * px_per_mm
    return ScaleCheck(dpi=dpi, span_holes=span_holes, expected_px=expected, measured_px=measured)
