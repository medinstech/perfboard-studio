"""Live 2D preview widget and quick engineering presets for CustomPartDialog."""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPixmap, QResizeEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from perfboard_studio.geometry import board_outline_mm
from perfboard_studio.model import (
    Board,
    ComponentInstance,
    DocumentMeta,
    Footprint,
    HoleCoord,
    PerfDocument,
    PinNames,
)

from . import theme
from .i18n import t
from .view2d import BoardScene

#: Quick one-click presets keyed by ``_CustomFamily.key``.
FAMILY_PRESETS: dict[str, tuple[tuple[str, dict[str, float]], ...]] = {
    "box": (
        ("2×4", {"cols": 4, "rows": 2, "col_step": 1, "row_step": 3, "width": 15.0, "depth": 10.0, "height": 8.0}),
        ("1×4", {"cols": 4, "rows": 1, "col_step": 1, "row_step": 1, "width": 12.0, "depth": 6.0, "height": 6.0}),
        ("2×6", {"cols": 6, "rows": 2, "col_step": 1, "row_step": 4, "width": 20.0, "depth": 14.0, "height": 10.0}),
    ),
    "module": (
        ("2×15", {"cols": 2, "rows": 15, "col_step": 6, "row_step": 1, "width": 18.0, "depth": 45.0, "top": 4.0, "socketed": 1.0}),
        ("2×12", {"cols": 2, "rows": 12, "col_step": 5, "row_step": 1, "width": 16.0, "depth": 35.0, "top": 4.0, "socketed": 1.0}),
        ("1×4", {"cols": 1, "rows": 4, "col_step": 1, "row_step": 1, "width": 10.0, "depth": 14.0, "top": 4.0, "socketed": 0.0}),
        ("1×8", {"cols": 1, "rows": 8, "col_step": 1, "row_step": 1, "width": 12.0, "depth": 24.0, "top": 4.0, "socketed": 0.0}),
    ),
    "dip": (
        ("DIP-8", {"pins": 8, "wide": 0}),
        ("DIP-14", {"pins": 14, "wide": 0}),
        ("DIP-16", {"pins": 16, "wide": 0}),
        ("DIP-20", {"pins": 20, "wide": 0}),
        ("DIP-28W", {"pins": 28, "wide": 1}),
    ),
    "smd": (
        ("SOIC-8", {"package": 0, "pins": 8, "rows": 0}),
        ("SOIC-16", {"package": 0, "pins": 16, "rows": 0}),
        ("TSSOP-20", {"package": 2, "pins": 20, "rows": 0}),
    ),
    "header": (
        ("1×4", {"rows": 1, "cols": 4}),
        ("1×8", {"rows": 1, "cols": 8}),
        ("2×5", {"rows": 2, "cols": 5}),
        ("2×8", {"rows": 2, "cols": 8}),
    ),
    "box_header": (
        ("2×5", {"per_row": 5}),
        ("2×8", {"per_row": 8}),
        ("2×10", {"per_row": 10}),
    ),
    "screw": (
        ("2P", {"ways": 2}),
        ("3P", {"ways": 3}),
        ("4P", {"ways": 4}),
        ("6P", {"ways": 6}),
    ),
    "screw_v": (
        ("2P", {"ways": 2}),
        ("3P", {"ways": 3}),
        ("4P", {"ways": 4}),
    ),
    "flying": (
        ("3-wire", {"wires": 3, "step": 1, "length": 0}),
        ("4-wire", {"wires": 4, "step": 1, "length": 0}),
        ("6-wire", {"wires": 6, "step": 1, "length": 150}),
    ),
    "axial": (
        ("4-hole", {"span": 4, "length": 6.5, "diameter": 2.5, "polarized": 0, "mount": 0}),
        ("6-hole", {"span": 6, "length": 9.5, "diameter": 3.5, "polarized": 0, "mount": 0}),
        ("8-hole", {"span": 8, "length": 12.0, "diameter": 5.0, "polarized": 1, "mount": 0}),
    ),
    "elec": (
        ("5 mm", {"pitch": 1, "diameter": 5.0, "height": 11.0}),
        ("8 mm", {"pitch": 2, "diameter": 8.0, "height": 12.0}),
        ("10 mm", {"pitch": 2, "diameter": 10.0, "height": 16.0}),
        ("16 mm", {"pitch": 5, "diameter": 16.0, "height": 25.0}),
    ),
    "disc": (
        ("5 mm", {"pitch": 2, "diameter": 5.0, "thickness": 2.5}),
        ("7 mm", {"pitch": 2, "diameter": 7.0, "thickness": 3.0}),
        ("10 mm", {"pitch": 3, "diameter": 10.0, "thickness": 4.0}),
    ),
    "film": (
        ("5 mm", {"pitch": 2, "length": 7.2, "width": 3.5, "height": 6.5}),
        ("7.5 mm", {"pitch": 3, "length": 10.0, "width": 5.0, "height": 8.0}),
        ("10 mm", {"pitch": 4, "length": 13.0, "width": 6.0, "height": 11.0}),
    ),
    "led": (
        ("3 mm", {"diameter": 3}),
        ("5 mm", {"diameter": 5}),
        ("8 mm", {"diameter": 8}),
        ("10 mm", {"diameter": 10}),
    ),
}


def footprint_hole_span(footprint: Footprint) -> tuple[int, int]:
    """Return ``(cols, rows)`` spanned by a footprint's pins (minimum 1×1)."""
    if not footprint.pins:
        return (1, 1)
    d_cols = [p.d_col for p in footprint.pins]
    d_rows = [p.d_row for p in footprint.pins]
    return (max(d_cols) - min(d_cols) + 1, max(d_rows) - min(d_rows) + 1)


def footprint_body_box(footprint: Footprint) -> tuple[float, float, float, float]:
    """Return ``(min_x, min_y, max_x, max_y)`` in mm from ``body_outline``."""
    if not footprint.body_outline:
        return (0.0, 0.0, 0.0, 0.0)
    xs = [pt.x for pt in footprint.body_outline]
    ys = [pt.y for pt in footprint.body_outline]
    return (min(xs), min(ys), max(xs), max(ys))


def _preview_document(footprint: Footprint, pin_names: PinNames) -> PerfDocument:
    pitch = 2.54
    d_cols = [p.d_col for p in footprint.pins] or [0]
    d_rows = [p.d_row for p in footprint.pins] or [0]
    min_c, max_c = min(d_cols), max(d_cols)
    min_r, max_r = min(d_rows), max(d_rows)

    min_x, min_y, max_x, max_y = footprint_body_box(footprint)
    body_min_c = math.floor(min_x / pitch)
    body_max_c = math.ceil(max_x / pitch)
    body_min_r = math.floor(min_y / pitch)
    body_max_r = math.ceil(max_y / pitch)

    low_c = min(min_c, body_min_c)
    high_c = max(max_c, body_max_c)
    low_r = min(min_r, body_min_r)
    high_r = max(max_r, body_max_r)

    margin = 2
    cols = max(6, min(48, (high_c - low_c) + 1 + 2 * margin))
    rows = max(6, min(48, (high_r - low_r) + 1 + 2 * margin))

    anchor_col = max(0, min(cols - 1, -low_c + margin))
    anchor_row = max(0, min(rows - 1, -low_r + margin))
    # Centre inside minimum board size when footprint is smaller than 6×6.
    span_c = high_c - low_c + 1
    span_r = high_r - low_r + 1
    if cols > span_c + 2 * margin:
        anchor_col = -low_c + (cols - span_c) // 2
    if rows > span_r + 2 * margin:
        anchor_row = -low_r + (rows - span_r) // 2

    board = Board(
        type="pad-per-hole",
        cols=cols,
        rows=rows,
        pitch=pitch,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.7,
        drill_diameter=0.9,
    )
    comp = ComponentInstance(
        id="preview",
        ref="U1",
        value="",
        footprint_id=footprint.id,
        anchor=HoleCoord(anchor_col, anchor_row),
        rotation=0,
        pin_names=pin_names,
    )
    return PerfDocument(
        meta=DocumentMeta(name="preview", created="", modified=""),
        board=board,
        components=(comp,),
    )


class CustomPartPreview(QWidget):
    """High-DPI live 2D perfboard preview rendered by ``BoardScene``."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._footprint: Footprint | None = None
        self._pin_names: PinNames = ()
        self._pixmap = QPixmap()
        self._last_render_size = QSize()
        self._last_dpr = 0.0
        self.setMinimumSize(260, 220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def pixmap(self) -> QPixmap:
        return self._pixmap

    def set_footprint(self, footprint: Footprint | None, pin_names: PinNames = ()) -> None:
        if footprint == self._footprint and pin_names == self._pin_names and (
            footprint is None or not self._pixmap.isNull()
        ):
            return
        self._footprint = footprint
        self._pin_names = pin_names
        self._render()
        self.update()

    def _render(self) -> None:
        if self._footprint is None:
            self._pixmap = QPixmap()
            self._last_render_size = QSize()
            return
        w = max(240, self.width())
        h = max(200, self.height())
        dpr = max(1.0, float(self.devicePixelRatioF()))
        pad = 16
        avail_w = max(64, w - 2 * pad)
        avail_h = max(64, h - 2 * pad)

        doc = _preview_document(self._footprint, self._pin_names)
        outline = board_outline_mm(doc.board)
        scale = min(avail_w / outline.width, avail_h / outline.height)
        px_w = max(1, round(outline.width * scale * dpr))
        px_h = max(1, round(outline.height * scale * dpr))

        fp = self._footprint
        scene = BoardScene(
            doc,
            lambda fid: fp if fid == fp.id else None,
            side="top",
            show_ratsnest=False,
            show_rulers=False,
            show_pin_names=True,
            show_references=False,
        )
        pm = QPixmap(px_w, px_h)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        scene.render(
            painter,
            QRectF(0.0, 0.0, float(px_w), float(px_h)),
            QRectF(outline.x, outline.y, outline.width, outline.height),
            Qt.AspectRatioMode.KeepAspectRatio,
        )
        painter.end()
        pm.setDevicePixelRatio(dpr)
        self._pixmap = pm
        self._last_render_size = QSize(w, h)
        self._last_dpr = dpr

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._footprint is not None:
            dpr = max(1.0, float(self.devicePixelRatioF()))
            if self.size() != self._last_render_size or dpr != self._last_dpr:
                self._render()

    def paintEvent(self, _event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(rect, theme.RADIUS_MD, theme.RADIUS_MD)
        painter.setClipPath(clip)
        painter.fillRect(rect, QColor(theme.ACTIVE.canvas))
        if self._pixmap.isNull():
            painter.setPen(QColor(theme.ACTIVE.text_tertiary))
            painter.drawText(
                rect.adjusted(16, 16, -16, -16),
                int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                t("Those measurements do not make a part."),
            )
            painter.end()
            return
        shown = self._pixmap.deviceIndependentSize()
        pos = QPoint(
            round((self.width() - shown.width()) / 2.0),
            round((self.height() - shown.height()) / 2.0),
        )
        painter.drawPixmap(pos, self._pixmap)
        painter.end()
