"""A seven-segment display's digits as they are lit, over the display on the sheet and on the
board. What a display says is the point of it, and one red glow over all of it says nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QTransform
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem, QWidget

from perfboard_studio.simparts import SEGMENTS, digits_shown

#: One digit is drawn in a box this wide and this tall, its point included.
_WIDE, _TALL = 12.0, 18.0
_LEFT, _RIGHT, _TOP, _MIDDLE, _BOTTOM = 2.6, 8.6, 2.0, 9.0, 16.0
_LINES: dict[str, tuple[float, float, float, float]] = {
    "A": (_LEFT, _TOP, _RIGHT, _TOP),
    "B": (_RIGHT, _TOP, _RIGHT, _MIDDLE),
    "C": (_RIGHT, _MIDDLE, _RIGHT, _BOTTOM),
    "D": (_LEFT, _BOTTOM, _RIGHT, _BOTTOM),
    "E": (_LEFT, _MIDDLE, _LEFT, _BOTTOM),
    "F": (_LEFT, _TOP, _LEFT, _MIDDLE),
    "G": (_LEFT, _MIDDLE, _RIGHT, _MIDDLE),
}
#: How far each stroke stops short of its corners, so that they do not run into one another.
_GAP = 1.1
_FACE = QColor(16, 14, 17)
#: How far they lean to the right, as printed ones do.
_LEAN = 0.1
_UNLIT = QColor(66, 40, 44)
_LIT = QColor(255, 62, 54)


@dataclass(slots=True)
class Digits:
    """How brightly each segment of a display is seen to glow. The eye holds on to a light for
    a moment, which is what makes digits lit in turn stand still; so does this."""

    count: int
    levels: dict[str, float] = field(default_factory=dict)

    def take(self, now: Mapping[str, float]) -> None:
        for which, level in now.items():
            was = self.levels.get(which, level)
            self.levels[which] = level + (was - level) * 0.6

    @property
    def text(self) -> str:
        return digits_shown(self.levels, self.count)


def face(count: int, box: QRectF) -> QRectF:
    """The largest face for ``count`` digits that ``box`` holds, in its middle."""
    scale = min(box.width() / (count * _WIDE), box.height() / _TALL)
    wide, tall = count * _WIDE * scale, _TALL * scale
    return QRectF(box.center().x() - wide / 2, box.center().y() - tall / 2, wide, tall)


def paint_digits(painter: QPainter, digits: Digits, at: QRectF) -> None:
    """Draw them in ``at``, a :func:`face`, upright in the painter's own coordinates."""
    scale = at.height() / _TALL
    painter.save()
    painter.translate(at.topLeft())
    painter.scale(scale, scale)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_FACE)
    painter.drawRoundedRect(QRectF(0, 0, digits.count * _WIDE, _TALL), 1.2, 1.2)
    painter.translate(_LEAN * _MIDDLE, 0)
    painter.shear(-_LEAN, 0)
    for number in range(digits.count):
        front = "" if digits.count == 1 else str(number + 1)
        for segment in SEGMENTS:
            level = digits.levels.get(front + segment, 0.0)
            shares = [(_UNLIT, 1.0)]
            if level > 0.004:
                # Kinder to a faint one than a lamp's glow is: a segment is read, or it is not.
                shares.append((_LIT, max(0.3, min(1.0, level) ** 0.3)))
            for ink, opacity in shares:
                painter.setOpacity(opacity)
                _stroke(painter, segment, ink)
        painter.translate(_WIDE, 0)
    painter.restore()


def _stroke(painter: QPainter, segment: str, ink: QColor) -> None:
    if segment == "DP":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink)
        painter.drawEllipse(QPointF(_RIGHT + 2.0, _BOTTOM), 0.9, 0.9)
        return
    x1, y1, x2, y2 = _LINES[segment]
    along = _GAP if x1 != x2 else 0.0
    down = _GAP if y1 != y2 else 0.0
    painter.setPen(QPen(ink, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(QPointF(x1 + along, y1 + down), QPointF(x2 - along, y2 - down))


class DigitsItem(QGraphicsItem):
    """The digits over a display on the board: ``frame`` lays the face, upright and around its
    own middle, onto the part as it is turned."""

    def __init__(self, digits: Digits, box: QRectF, frame: QTransform) -> None:
        super().__init__()
        self.digits = digits
        self._box = box
        self._face = face(digits.count, box)
        self.setTransform(frame)
        self.setZValue(1000)

    def boundingRect(self) -> QRectF:
        return self._box

    def paint(
        self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None
    ) -> None:
        # Over all of the part: the digits it is drawn with are in the way of these.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_FACE)
        painter.drawRoundedRect(self._box, 0.6, 0.6)
        paint_digits(painter, self.digits, self._face)


__all__ = ["Digits", "DigitsItem", "face", "paint_digits"]
