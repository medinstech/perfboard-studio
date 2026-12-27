"""What a display shows while the circuit runs, over the display on the sheet and on the board:
a seven-segment one's lit digits, and a character one's letters, dot by dot. What it says is
the point of it, and one glow over all of it says nothing.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QTransform
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem, QWidget

from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.simlcd import LcdScreen, character
from perfboard_studio.simparts import SEGMENTS, digits_shown

from .dotfont import dots
from .view2d import ComponentItem, hole_to_screen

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


@dataclass
class Digits:
    """How brightly each segment of a display is seen to glow. The eye holds on to a light for
    a moment, which is what makes digits lit in turn stand still; so does this."""

    #: How much of the part it covers, across and down.
    SHARE = (0.98, 0.98)

    count: int
    levels: dict[str, float] = field(default_factory=dict)

    def take(self, now: Mapping[str, float]) -> None:
        for which, level in now.items():
            was = self.levels.get(which, level)
            self.levels[which] = level + (was - level) * 0.6

    @property
    def text(self) -> str:
        return digits_shown(self.levels, self.count)

    def paint(self, painter: QPainter, box: QRectF) -> None:
        """Draw them as large as ``box`` holds, upright in the painter's own coordinates."""
        paint_digits(painter, self, face(self.count, box))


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


#: The glass of a character display and its ink: with its light behind it, and without.
_GLASS = (QColor(181, 197, 52), QColor(98, 108, 56))
_INK = QColor(24, 30, 14)
#: A dot is drawn this many pixels wide, one of them the gap to the next.
_DOT = 5
#: Dots left free around the letters.
_RIM = 4


class Glass:
    """A character display's glass, drawn again only when something on it changes."""

    SHARE = (0.83, 0.435)

    def __init__(self) -> None:
        self.screen: LcdScreen | None = None
        self.lit = False
        self._image = QImage()

    def take(self, screen: LcdScreen, light: float) -> None:
        lit = light > 0.05
        # In steps, or a contrast that ripples would have it drawn again every frame.
        shown = LcdScreen(screen.rows, screen.drawn, round(screen.contrast * 20) / 20,
                          screen.blocks, screen.cursor)
        if shown != self.screen or lit != self.lit:
            self.screen, self.lit = shown, lit
            self._image = _glass(shown, lit)

    @property
    def text(self) -> str:
        """Its rows, one after the other."""
        return "" if self.screen is None else " / ".join(row for row in self.screen.text if row)

    def paint(self, painter: QPainter, box: QRectF) -> None:
        if self._image.isNull():
            return
        scale = min(box.width() / self._image.width(), box.height() / self._image.height())
        wide, tall = self._image.width() * scale, self._image.height() * scale
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(
            QRectF(box.center().x() - wide / 2, box.center().y() - tall / 2, wide, tall), self._image
        )
        painter.restore()


def _glass(screen: LcdScreen, lit: bool) -> QImage:
    columns, rows = len(screen.rows[0]), len(screen.rows)
    image = QImage(
        (columns * 6 - 1 + 2 * _RIM) * _DOT, (rows * 9 - 1 + 2 * _RIM) * _DOT,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(_GLASS[0 if lit else 1])
    painter = QPainter(image)
    font = QFont()
    font.setPixelSize(7 * _DOT)
    painter.setFont(font)
    for row, letters in enumerate(screen.rows):
        for column, code in enumerate(letters):
            x, y = (_RIM + column * 6) * _DOT, (_RIM + row * 9) * _DOT
            painter.setPen(_INK)
            painter.setOpacity(0.05 + 0.05 * screen.contrast)
            painter.fillRect(x, y, 5 * _DOT, 8 * _DOT, _INK)
            painter.setOpacity(screen.contrast)
            shape = dots(0xFF if screen.blocks and row % 2 == 0 else code, screen.drawn)
            if shape is None:
                box = QRectF(x, y, 5 * _DOT, 8 * _DOT)
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, character(code))
                continue
            if screen.cursor == (column, row):
                shape |= {(k, 7) for k in range(5)}
            for dot_x, dot_y in shape:
                painter.fillRect(x + dot_x * _DOT, y + dot_y * _DOT, _DOT - 1, _DOT - 1, _INK)
    painter.end()
    return image


type Display = Digits | Glass


class DisplayItem(QGraphicsItem):
    """What a display shows, over it on the board: ``frame`` lays ``box``, upright and around
    its own middle, onto the part as it is turned."""

    def __init__(self, display: Display, box: QRectF, frame: QTransform) -> None:
        super().__init__()
        self.display = display
        self._box = box
        self.setTransform(frame)
        self.setZValue(1000)

    def boundingRect(self) -> QRectF:
        return self._box

    def paint(
        self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None
    ) -> None:
        # Over all of it: what the part is drawn with is in the way of this.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(
            _FACE if isinstance(self.display, Digits) else _GLASS[0 if self.display.lit else 1]
        )
        painter.drawRoundedRect(self._box, 0.6, 0.6)
        self.display.paint(painter, self._box)


def display_over(item: ComponentItem, display: Display) -> DisplayItem | None:
    """What a display shows laid over it as it stands on the board. Its pins say which way is
    up: digits have theirs in two rows, along the bottom from the left and back along the top,
    and a character display has one row, from the left along its top."""
    holes = {pin.number: hole for pin, hole in all_pin_holes(item.comp, item.fp)}
    count = len(holes)
    row = count // 2 if isinstance(display, Digits) else count
    ends = [holes.get(str(number)) for number in (1, row, count)]
    first, along, last = (
        None if hole is None else hole_to_screen(hole, item.board, item.side) for hole in ends
    )
    if first is None or along is None or last is None:
        return None
    outline = item.mapToScene(item._local_outline()).boundingRect()
    middle = outline.center()
    right = along - first
    down = first - last if isinstance(display, Digits) else middle - first
    wide = math.hypot(right.x(), right.y())
    if not wide:
        return None
    right = QPointF(right.x() / wide, right.y() / wide)
    # Square to the row, on the side the rest of it is on.
    turned = QPointF(-right.y(), right.x())
    down = turned if QPointF.dotProduct(turned, down) > 0 else -turned
    level = abs(right.x()) > abs(right.y())
    across, high = outline.width(), outline.height()
    if not level:
        across, high = high, across
    across, high = across * display.SHARE[0], high * display.SHARE[1]
    frame = QTransform(right.x(), right.y(), down.x(), down.y(), middle.x(), middle.y())
    return DisplayItem(display, QRectF(-across / 2, -high / 2, across, high), frame)


__all__ = [
    "Digits",
    "Display",
    "DisplayItem",
    "Glass",
    "display_over",
    "face",
    "paint_digits",
]
