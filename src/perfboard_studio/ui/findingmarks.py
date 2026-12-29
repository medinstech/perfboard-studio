"""A small mark on the board where something is wrong with it (Show > Show Problem Marks).

An error drew its part's outline red and a warning drew nothing: the board looked finished
while the bar under it said "Problems 3", and which three was a list to read. What the board
check finds wrong is marked where it is -- on the part, or at the hole where it names no part
-- with one mark to a part however many it has. Resting on one says what is wrong and what to
do; a click goes to its row.

NOT marked, because nothing is wrong there: a gap the build guide checks at the bench, a pin
still waiting for its wire, a wire that could be neater. And a solder gap that IS wrong has its
rings already (``view2d.RiskRingsItem``).

On the screen only. A scene is given its marks by the window, so a print, a picture and the
guide's drawings, which build scenes of their own, have none.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QGraphicsItem

from ..model import HoleCoord
from .theme import CANVAS_ERROR, CANVAS_MARK_EDGE, CANVAS_MARK_SIGN, CANVAS_WARNING

if TYPE_CHECKING:
    from .view2d import BoardScene

#: Across, in pixels: at the zoom names are read at, and further out.
MARK_PX = 15.0
MARK_FAR_PX = 11.0


@dataclass(frozen=True, slots=True)
class FindingMark:
    """What is wrong in one place: on a part, or at a hole."""

    severity: Literal["error", "warning"]
    #: What the pointer resting on it is told, as rich text.
    note: str
    #: The sentence of the finding's own row in the drawer, the worst one's where a part has
    #: several: a hole is named by other findings too, and a click went to the first of them.
    row: str = ""
    component_id: str | None = None
    hole: HoleCoord | None = None
    #: The wire or the copper it is about, where it names no part and no hole.
    conductor_id: str | None = None


class FindingMarksItem(QGraphicsItem):
    """Every mark of the board in view, over the parts and their names, in pixels."""

    def __init__(self, scene: BoardScene) -> None:
        super().__init__()
        self._board_scene = scene
        self.setZValue(71)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def boundingRect(self) -> QRectF:
        scene = self.scene()
        return scene.sceneRect() if scene is not None else QRectF()

    def shape(self) -> QPainterPath:
        return QPainterPath()  # The scene asks ``mark_at``; what is under a mark is the part.

    def placed(self, transform: QTransform) -> list[tuple[FindingMark, QRectF]]:
        """Each mark and its square in device pixels at this zoom.

        A part's stands on a corner of its body, or just off one where the body is as small as
        a two-pin header's: the place with the least under it of any name, of the part's own
        holes and pin names, and of the marks placed before it. Off the body only where that
        is clearly better, since a mark standing apart may be read as its neighbour's. A
        hole's stands beside its hole, off any part that has no pin in it."""
        from .view2d import REF_LABEL_MIN_SCALE, hole_to_screen

        scene = self._board_scene
        size = MARK_PX if transform.m11() >= REF_LABEL_MIN_SCALE else MARK_FAR_PX
        off = size * 0.6
        names = [
            scene.component_items[key].reference_rect(transform.map(where[0]), where[1])
            for key, where in scene.reference_placements(transform).items()
            if where is not None and key in scene.component_items
        ] if transform.m11() >= REF_LABEL_MIN_SCALE else []
        found: list[tuple[FindingMark, QRectF]] = []

        def square(at: QPointF) -> QRectF:
            return QRectF(at.x() - size / 2, at.y() - size / 2, size, size)

        for mark in scene.finding_marks:
            taken = [rect for _mark, rect in found]
            if mark.component_id is not None:
                item = scene.component_items.get(mark.component_id)
                if item is None or not item.isVisible():
                    continue
                body = transform.mapRect(item.mapRectToScene(item.mark_rect()))
                under = [*names, *taken, *item.what_a_mark_may_not_cover(transform)]
                _cost, _order, rect = min(
                    (apart + sum(_shared(tried, other) for other in under), order, tried)
                    for order, (apart, tried) in enumerate(
                        (apart, square(corner))
                        for box, apart in (
                            (body, 0.0),
                            (body.adjusted(-off, -off, off, off), 0.3 * size * size),
                        )
                        for corner in (
                            box.topRight(), box.topLeft(), box.bottomRight(), box.bottomLeft()
                        )
                    )
                )
            elif mark.hole is not None:
                at = transform.map(hole_to_screen(mark.hole, scene.document.board, scene.side))
                beside = ((1, -1), (-1, -1), (1, 1), (-1, 1), (1.3, 0), (-1.3, 0), (0, -1.3), (0, 1.3))
                others = [
                    transform.mapRect(item.mapRectToScene(item.mark_rect()))
                    for item in scene.component_items.values()
                    if item.isVisible() and not item.has_pin_at(mark.hole)
                ]
                rect = min(
                    (square(at + QPointF(dx * size * 0.8, dy * size * 0.8)) for dx, dy in beside),
                    key=lambda tried: sum(_shared(tried, other) for other in (*names, *taken, *others)),
                )
            else:
                continue
            found.append((mark, rect))
        return found

    def mark_at(self, pos: QPointF, transform: QTransform) -> FindingMark | None:
        """The mark at ``pos`` (scene), a little more generous than it is drawn."""
        at = transform.map(pos)
        return next(
            (mark for mark, rect in reversed(self.placed(transform))
             if rect.adjusted(-2, -2, 2, 2).contains(at)),
            None,
        )

    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        transform = painter.transform()
        back, invertible = transform.inverted()
        if not invertible:
            return
        for mark, rect in self.placed(transform):
            painter.save()
            painter.translate(back.map(rect.center()))
            painter.scale(1 / transform.m11(), 1 / transform.m11())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            draw_mark(painter, mark.severity, rect.width())
            painter.restore()


def _shared(a: QRectF, b: QRectF) -> float:
    both = a.intersected(b)
    return both.width() * both.height() if a.intersects(b) else 0.0


def draw_mark(painter: QPainter, severity: str, size: float) -> None:
    """The mark itself round the origin: a disc for an error and a triangle for a warning, so
    the two are told apart without their colours. The sign is drawn, not written: no font
    centres an exclamation mark at eleven pixels."""
    half = size / 2
    error = severity == "error"
    edge = QPen(QColor(CANVAS_MARK_EDGE), size * 0.1)
    edge.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(edge)
    painter.setBrush(QBrush(QColor(CANVAS_ERROR if error else CANVAS_WARNING)))
    if error:
        painter.drawEllipse(QPointF(0, 0), half * 0.92, half * 0.92)
        top, foot, dot = -half * 0.5, half * 0.12, half * 0.5
    else:
        painter.drawPolygon(QPolygonF([
            QPointF(0, -half * 0.92), QPointF(half * 0.98, half * 0.8), QPointF(-half * 0.98, half * 0.8),
        ]))
        top, foot, dot = -half * 0.32, half * 0.2, half * 0.52
    sign = QPen(QColor(CANVAS_MARK_SIGN if error else CANVAS_MARK_EDGE), size * 0.13)
    sign.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(sign)
    painter.drawLine(QPointF(0, top), QPointF(0, foot))
    painter.drawPoint(QPointF(0, dot))


__all__ = ["MARK_FAR_PX", "MARK_PX", "FindingMark", "FindingMarksItem", "draw_mark"]
