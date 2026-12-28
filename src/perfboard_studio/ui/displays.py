"""What a display shows while the circuit runs, over the display on the sheet and on the board:
a seven-segment one's lit digits, a character one's letters, dot by dot, and a graphic one's
dots. What it says is the point of it, and one glow over all of it says nothing.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QTransform,
)
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem, QWidget

from perfboard_studio.catalog import stands_off_board
from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.simbus import ColourScreen, DotScreen, Lights
from perfboard_studio.simlcd import LcdScreen, character
from perfboard_studio.simparts import SEGMENTS, digits_shown

from . import theme
from .dotfont import dots
from .offboard import OffBoardItem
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

    #: How much of the part it covers, across and down, and how far above its middle it sits,
    #: as a share of how tall the part is.
    SHARE = (0.98, 0.98)
    RISE = 0.0

    count: int
    levels: dict[str, float] = field(default_factory=dict)
    #: The second one's point is a clock's two dots, between it and the third.
    colon: bool = False

    def take(self, now: Mapping[str, float]) -> None:
        for which, level in now.items():
            was = self.levels.get(which, level)
            self.levels[which] = level + (was - level) * 0.6

    @property
    def text(self) -> str:
        said = digits_shown(self.levels, self.count)
        return said.replace(".", ":") if self.colon else said

    def paint(self, painter: QPainter, box: QRectF) -> None:
        """Draw them as large as ``box`` holds, upright in the painter's own coordinates."""
        paint_digits(painter, self, face(self.count, box))


class Bar:
    """A row of LEDs in one block, each a segment of its own, from the first at the left."""

    SHARE = (0.98, 0.94)
    RISE = 0.0
    ground = _FACE

    def __init__(self, count: int) -> None:
        self.count = count
        self.levels = [0.0] * count
        self.colour = _LIT

    def take(self, now: Mapping[str, float], colour: str) -> None:
        # Not held on to as a digit's are: each has its own pin, and a light that runs along it
        # would drag a tail.
        self.levels = [now.get(f"A{at + 1}", 0.0) for at in range(self.count)]
        self.colour = QColor(colour).lighter(135)

    @property
    def text(self) -> str:
        return f"{sum(level > 0.02 for level in self.levels)}/{self.count}"

    def paint(self, painter: QPainter, box: QRectF) -> None:
        pitch = box.width() / self.count
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_FACE)
        painter.drawRoundedRect(box, pitch / 5, pitch / 5)
        unlit = self.colour.darker(420)
        for at, level in enumerate(self.levels):
            segment = QRectF(box.left() + (at + 0.2) * pitch, box.top() + box.height() * 0.22,
                             pitch * 0.6, box.height() * 0.56)
            for ink, opacity in ((unlit, 1.0), (self.colour, max(0.3, min(1.0, level) ** 0.3))):
                if ink is unlit or level > 0.004:
                    painter.setOpacity(opacity)
                    painter.setBrush(ink)
                    painter.drawRoundedRect(segment, pitch * 0.08, pitch * 0.08)
        painter.restore()


class Sliders:
    """The levers of a block of switches: the closed ones towards the side marked ON, which is
    the one with the first pins."""

    SHARE = (0.94, 0.46)
    RISE = 0.0
    ground = QColor(24, 26, 32)
    text = ""

    def __init__(self, count: int) -> None:
        self.count = count
        self.closed: frozenset[int] = frozenset()

    def paint(self, painter: QPainter, box: QRectF) -> None:
        pitch = box.width() / self.count
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        for at in range(self.count):
            slot = QRectF(box.left() + (at + 0.22) * pitch, box.top() + box.height() * 0.06,
                          pitch * 0.56, box.height() * 0.88)
            painter.setBrush(QColor(62, 66, 76))
            painter.drawRect(slot)
            on = at + 1 in self.closed
            lever = QRectF(slot.left(), slot.center().y() if on else slot.top(), slot.width(), slot.height() / 2)
            painter.setBrush(QColor(255, 255, 255) if on else QColor(176, 181, 192))
            painter.drawRect(lever)
        painter.restore()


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
                if not (digits.colon and segment == "DP"):
                    _stroke(painter, segment, ink)
                elif number == 1:
                    _colon(painter, ink)
        painter.translate(_WIDE, 0)
    painter.restore()


def _colon(painter: QPainter, ink: QColor) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(ink)
    middle = (_RIGHT + _LEFT + _WIDE) / 2
    for y in (_MIDDLE - 3.2, _MIDDLE + 3.2):
        painter.drawEllipse(QPointF(middle, y), 0.95, 0.95)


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
#: The same of one with white letters, which has none to show without its light.
_BLUE_GLASS = (QColor(40, 88, 214), QColor(22, 40, 92))
_BLUE_INK = QColor(240, 246, 255)
#: A dot is drawn this many pixels wide, one of them the gap to the next.
_DOT = 5
#: Dots left free around the letters.
_RIM = 4


class Glass:
    """A character display's glass, drawn again only when something on it changes."""

    SHARE = (0.83, 0.435)
    RISE = 0.0

    def __init__(self) -> None:
        self.screen: LcdScreen | None = None
        self.lit = False
        self._image = QImage()

    def take(self, screen: LcdScreen, light: float) -> None:
        lit = light > 0.05
        # In steps, or a contrast that ripples would have it drawn again every frame.
        shown = replace(screen, contrast=round(screen.contrast * 20) / 20)
        if shown != self.screen or lit != self.lit:
            self.screen, self.lit = shown, lit
            self._image = _glass(shown, lit)

    @property
    def text(self) -> str:
        """Its rows, one after the other."""
        return "" if self.screen is None else " / ".join(row for row in self.screen.text if row)

    @property
    def ground(self) -> QColor:
        blue = self.screen is not None and self.screen.blue
        return (_BLUE_GLASS if blue else _GLASS)[0 if self.lit else 1]

    def paint(self, painter: QPainter, box: QRectF) -> None:
        if not self._image.isNull():
            _lay(painter, self._image, box)


def _glass(screen: LcdScreen, lit: bool) -> QImage:
    columns, rows = len(screen.rows[0]), len(screen.rows)
    image = QImage(
        (columns * 6 - 1 + 2 * _RIM) * _DOT, (rows * 9 - 1 + 2 * _RIM) * _DOT,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill((_BLUE_GLASS if screen.blue else _GLASS)[0 if lit else 1])
    ink = QColor(_BLUE_INK if screen.blue else _INK)
    if screen.blue and not lit:
        ink = QColor(70, 92, 150)
    painter = QPainter(image)
    font = QFont()
    font.setPixelSize(7 * _DOT)
    painter.setFont(font)
    for row, letters in enumerate(screen.rows):
        for column, code in enumerate(letters):
            x, y = (_RIM + column * 6) * _DOT, (_RIM + row * 9) * _DOT
            painter.setPen(ink)
            painter.setOpacity(0.05 + 0.05 * screen.contrast)
            painter.fillRect(x, y, 5 * _DOT, 8 * _DOT, ink)
            painter.setOpacity(screen.contrast)
            shape = dots(0xFF if screen.blocks and row % 2 == 0 else code, screen.drawn)
            if shape is None:
                box = QRectF(x, y, 5 * _DOT, 8 * _DOT)
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, character(code))
                continue
            if screen.cursor == (column, row):
                shape |= {(k, 7) for k in range(5)}
            for dot_x, dot_y in shape:
                painter.fillRect(x + dot_x * _DOT, y + dot_y * _DOT, _DOT - 1, _DOT - 1, ink)
    painter.end()
    return image


_PANEL = QColor(6, 8, 12)
_DOT_LIT = QColor(190, 232, 255)


class Dots:
    """A graphic display, dot for dot."""

    #: Where the panel of a 0.96 inch module is, by its maker's drawing (``ui/moduleart``).
    SHARE = (23.74 / 27.15, 12.86 / 27.15)
    RISE = 2.1 / 27.15
    ground = _PANEL
    #: A picture, and nothing to read out in a list.
    text = ""

    def __init__(self) -> None:
        self.screen: DotScreen | None = None
        self._image = QImage()

    def take(self, screen: DotScreen) -> None:
        if screen != self.screen:
            self.screen = screen
            self._image = (
                _leds(screen) if screen.red
                else _ink(screen) if screen.glass is not None else _dots(screen)
            )

    def paint(self, painter: QPainter, box: QRectF) -> None:
        if not self._image.isNull():
            # The 5110's dots are taller than they are wide, and fill its glass.
            glass = self.screen is not None and self.screen.glass is not None
            _lay(painter, self._image, box, fill=glass)


def _leds(screen: DotScreen) -> QImage:
    """A matrix of LEDs, each a round dot whether it is lit or not."""
    pitch = 20
    image = QImage(screen.width * pitch, screen.height * pitch, QImage.Format.Format_RGB32)
    image.fill(_FACE)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    for at, column in enumerate(screen.pages):
        page, x = divmod(at, screen.width)
        for bit in range(8):
            middle = QPointF((x + 0.5) * pitch, (page * 8 + bit + 0.5) * pitch)
            painter.setOpacity(1.0)
            painter.setBrush(_UNLIT)
            painter.drawEllipse(middle, pitch * 0.38, pitch * 0.38)
            if column >> bit & 1:
                painter.setOpacity(screen.level)
                painter.setBrush(_LIT)
                painter.drawEllipse(middle, pitch * 0.38, pitch * 0.38)
    painter.end()
    return image


def _dots(screen: DotScreen) -> QImage:
    image = QImage(screen.width, screen.height, QImage.Format.Format_RGB32)
    image.fill(_PANEL)
    if screen.level <= 0:
        return image
    red, green, blue = (
        round(channel(_PANEL) + (channel(_DOT_LIT) - channel(_PANEL)) * screen.level)
        for channel in (QColor.red, QColor.green, QColor.blue)
    )
    lit = QColor(red, green, blue).rgb()
    for at, column in enumerate(screen.pages):
        page, x = divmod(at, screen.width)
        while column:
            bit = column & -column
            image.setPixel(x, page * 8 + bit.bit_length() - 1, lit)
            column ^= bit
    return image


#: The Nokia 5110's glass with its light on and off, and its ink.
_GREY_GLASS = (QColor(190, 214, 196), QColor(132, 148, 130))
_GREY_INK = QColor(22, 28, 26)


def _ink(screen: DotScreen) -> QImage:
    """Dark dots on a lit glass, with the gaps between them there to see."""
    pitch = 5
    image = QImage(screen.width * pitch, screen.height * pitch, QImage.Format.Format_RGB32)
    image.fill(_GREY_GLASS[0 if screen.glass else 1])
    painter = QPainter(image)
    for at, column in enumerate(screen.pages):
        page, x = divmod(at, screen.width)
        for bit in range(8):
            dark = screen.level if column >> bit & 1 else screen.shade
            if dark > 0:
                painter.setOpacity(dark)
                painter.fillRect(x * pitch, (page * 8 + bit) * pitch, pitch - 1, pitch - 1, _GREY_INK)
    painter.end()
    return image


class Colours:
    """A colour display, dot for dot, as the program means it to be looked at: one it has turned
    on its side is shown lying."""

    #: Where the glass of a 1.14 inch module is, by its maker's drawing (``ui/moduleart``).
    SHARE = (24.91 / 31.75, 14.86 / 27.81)
    RISE = 0.0
    ground = _PANEL
    text = ""

    def __init__(self) -> None:
        self.screen: ColourScreen | None = None
        self._image = QImage()

    def take(self, screen: ColourScreen) -> None:
        if screen is self.screen or screen == self.screen:
            return
        self.screen = screen
        image = QImage(
            screen.pixels, screen.width, screen.height, 2 * screen.width,
            QImage.Format.Format_RGB16,
        ).convertToFormat(QImage.Format.Format_RGB32)
        if screen.level < 1.0:
            painter = QPainter(image)
            painter.setOpacity(1.0 - screen.level**0.4)
            painter.fillRect(image.rect(), _PANEL)
            painter.end()
        self._image = image.transformed(QTransform().rotate(-90 * screen.turned))

    @property
    def size(self) -> tuple[int, int]:
        """How many dots across and down, as it is shown."""
        return (self._image.width(), self._image.height()) if self.screen is not None else (128, 160)

    def paint(self, painter: QPainter, box: QRectF) -> None:
        """As large as ``box`` holds, lying on its side where that is how the glass is."""
        image = self._image
        if image.isNull():
            return
        if (image.width() > image.height()) != (box.width() > box.height()):
            image = image.transformed(QTransform().rotate(90))
        _lay(painter, image, box)


class Lamps:
    """A strip of coloured LEDs, each a round light, in rows as text runs."""

    SHARE = (0.9, 0.9)
    RISE = 0.0
    ground = _PANEL
    text = ""
    #: How many to a row, and how far apart they are drawn.
    ACROSS, PITCH = 16, 16.0

    def __init__(self) -> None:
        self.colours: tuple[tuple[int, int, int], ...] = ()

    def take(self, lights: Lights) -> None:
        self.colours = lights.colours

    @property
    def rows(self) -> int:
        return max(1, math.ceil(len(self.colours) / self.ACROSS))

    def paint(self, painter: QPainter, box: QRectF) -> None:
        across = min(max(len(self.colours), 1), self.ACROSS)
        pitch = min(box.width() / across, box.height() / self.rows)
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_PANEL)
        painter.drawRoundedRect(QRectF(box.topLeft(), QSizeF(pitch * across, pitch * self.rows)),
                                pitch / 5, pitch / 5)
        for at, colour in enumerate(self.colours):
            row, column = divmod(at, self.ACROSS)
            middle = box.topLeft() + QPointF((column + 0.5) * pitch, (row + 0.5) * pitch)
            painter.setBrush(_seen(colour))
            painter.drawEllipse(middle, pitch * 0.36, pitch * 0.36)
        painter.restore()

    def paint_row(self, painter: QPainter, box: QRectF, count: int) -> None:
        """The first ``count`` over the LEDs of a strip that is already drawn."""
        pitch = box.width() / count
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        for at, colour in enumerate(self.colours[:count]):
            middle = QPointF(box.left() + (at + 0.5) * pitch, box.center().y())
            painter.setBrush(_seen(colour))
            painter.drawRoundedRect(
                QRectF(middle.x() - 2.5, middle.y() - 2.5, 5.0, 5.0), 0.8, 0.8
            )
        painter.restore()


def _seen(colour: tuple[int, int, int]) -> QColor:
    """An LED as the eye has it: a tenth of its light is far more than a tenth as bright, and
    one that is dark is still there to see."""
    most = max(colour)
    if not most:
        return QColor(38, 42, 50)
    level = (most / 255) ** 0.4
    return QColor(*(round(38 + (part / most * 255 - 38) * level) if part else round(38 * (1 - level))
                    for part in colour))


def _lay(painter: QPainter, image: QImage, box: QRectF, *, fill: bool = False) -> None:
    """Draw ``image`` as large as ``box`` holds, in its middle, or over all of it."""
    across, down = box.width() / image.width(), box.height() / image.height()
    if not fill:
        across = down = min(across, down)
    wide, tall = image.width() * across, image.height() * down
    # Drawn at less than half its size a picture loses whole rows of dots: they are averaged
    # first, to as many as there are pixels on the screen.
    seen = painter.worldTransform()
    zoom = math.hypot(seen.m11(), seen.m12()) * painter.device().devicePixelRatioF()
    if zoom * min(across, down) < 0.5 and zoom > 0:
        image = image.scaled(
            max(1, round(wide * zoom)), max(1, round(tall * zoom)),
            Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
        )
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(
        QRectF(box.center().x() - wide / 2, box.center().y() - tall / 2, wide, tall), image
    )
    painter.restore()


type Display = Digits | Bar | Sliders | Glass | Dots | Colours | Lamps


class DisplayItem(QGraphicsItem):
    """What a display shows, over it on the board: ``frame`` lays ``box``, upright and around
    its own middle, onto the part as it is turned. ``lights`` is how many LEDs of a strip are
    drawn there."""

    def __init__(
        self, display: Display, box: QRectF, frame: QTransform, lights: int | None = None
    ) -> None:
        super().__init__()
        self.display = display
        self._lights = lights
        self._box = box
        self.setTransform(frame)
        self.setZValue(1000)

    @property
    def whole(self) -> bool:
        """Whether all of it is to be seen here."""
        display = self.display
        return not isinstance(display, Lamps) or self._lights is None or (
            len(display.colours) <= self._lights
        )

    def boundingRect(self) -> QRectF:
        return self._box

    def paint(
        self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None
    ) -> None:
        if isinstance(self.display, Lamps) and self._lights is not None:
            self.display.paint_row(painter, self._box, self._lights)
            return
        # Over all of it: what the part is drawn with is in the way of this.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_FACE if isinstance(self.display, Digits) else self.display.ground)
        painter.drawRoundedRect(self._box, 0.6, 0.6)
        self.display.paint(painter, self._box)


#: The ends of a strip that hold its pads and no LED, on the drawing of it, in millimetres.
_STRIP_START, _STRIP_ENDS, _STRIP_STEP = 2.8, 4.0, 7.0


def _over_thing(thing: OffBoardItem, display: Display) -> DisplayItem | None:
    """The same for a display that stands beside the board, on the window its drawing has."""
    frame = QTransform().translate(thing.pos().x(), thing.pos().y()).rotate(thing.turn)
    if isinstance(display, Lamps):
        wide, high = thing.art.size
        box = QRectF(_STRIP_START - wide / 2, -high / 2, wide - _STRIP_ENDS, high)
        return DisplayItem(display, box, frame, round(box.width() / _STRIP_STEP))
    if thing.art.window is None:
        return None
    return DisplayItem(display, thing.art.window, frame)


def display_over(
    item: ComponentItem, display: Display, thing: OffBoardItem | None = None
) -> DisplayItem | None:
    """What a display shows laid over it as it stands on the board. Its pins say which way is
    up: digits, bars and blocks of switches have theirs in two rows, along the bottom from the left and back along the top,
    and a character display has one row, from the left along its top. ``thing`` is the drawing
    of one at the end of a cable; None where there is no place on either."""
    if thing is not None:
        return _over_thing(thing, display)
    if stands_off_board(item.comp, item.fp):
        return None
    holes = {pin.number: hole for pin, hole in all_pin_holes(item.comp, item.fp)}
    count = len(holes)
    two_rows = isinstance(display, Digits | Bar | Sliders)
    row = count // 2 if two_rows else count
    ends = [holes.get(str(number)) for number in (1, row, count)]
    first, along, last = (
        None if hole is None else hole_to_screen(hole, item.board, item.side) for hole in ends
    )
    if first is None or along is None or last is None:
        return None
    outline = item.mapToScene(item._local_outline()).boundingRect()
    middle = outline.center()
    right = along - first
    down = first - last if two_rows else middle - first
    wide = math.hypot(right.x(), right.y())
    if not wide:
        return None
    right = QPointF(right.x() / wide, right.y() / wide)
    # Square to the row, on the side the rest of it is on.
    turned = QPointF(-right.y(), right.x())
    if isinstance(display, Colours):
        down = turned  # its row is along the bottom, from the left
    else:
        down = turned if QPointF.dotProduct(turned, down) > 0 else -turned
    level = abs(right.x()) > abs(right.y())
    across, high = outline.width(), outline.height()
    if not level:
        across, high = high, across
    across, high = across * display.SHARE[0], high * display.SHARE[1]
    rise = display.RISE * (outline.height() if level else outline.width())
    frame = QTransform(right.x(), right.y(), down.x(), down.y(), middle.x(), middle.y())
    return DisplayItem(display, QRectF(-across / 2, -high / 2 - rise, across, high), frame)


class DisplayStrip(QWidget):
    """The displays the picture has no room to show, large enough to read, with their names."""

    picked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._shown: dict[str, Display] = {}
        self._cards: list[tuple[str, QRectF]] = []
        self.hide()

    def show_displays(self, displays: dict[str, Display]) -> None:
        tallest = max((shape(display)[1] for display in displays.values()), default=0.0)
        if self.height() != (tall := round(tallest) + self._name_tall()):
            self.setFixedHeight(tall)
        self.setVisible(bool(displays))
        self._shown = dict(displays)
        self.update()

    def _name_tall(self) -> int:
        return self.fontMetrics().height() + theme.SPACE["xs"]

    def paintEvent(self, _event: QPaintEvent) -> None:
        gap = theme.SPACE["md"]
        shapes = [shape(display) for display in self._shown.values()]
        room = self.width() - gap * (len(shapes) - 1)
        scale = min(1.0, room / max(sum(wide for wide, _ in shapes), 1.0))
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
        )
        x, top = 0.0, self._name_tall()
        self._cards = []
        for (ref, display), (wide, tall) in zip(self._shown.items(), shapes, strict=True):
            box = QRectF(x, top, wide * scale, tall * scale)
            painter.setPen(self.palette().color(self.foregroundRole()))
            painter.drawText(QRectF(x, 0, box.width(), top), Qt.AlignmentFlag.AlignVCenter, ref)
            display.paint(painter, box)
            self._cards.append((ref, box))
            x += box.width() + gap
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        for ref, box in self._cards:
            if box.contains(event.position()):
                self.picked.emit(ref)
                return
        super().mousePressEvent(event)


def shape(display: Display) -> tuple[float, float]:
    """How wide and how tall a display is drawn by itself, in pixels."""
    if isinstance(display, Digits):
        return display.count * _WIDE * 3.5, _TALL * 3.5
    if isinstance(display, Bar | Sliders):
        return display.count * 20.0, 44.0
    if isinstance(display, Glass):
        rows = len(display.screen.rows) if display.screen is not None else 2
        columns = len(display.screen.rows[0]) if display.screen is not None else 16
        return (columns * 6 + 7) * 3.0, (rows * 9 + 7) * 3.0
    if isinstance(display, Lamps):
        across = min(max(len(display.colours), 1), display.ACROSS)
        return across * display.PITCH, display.rows * display.PITCH
    if isinstance(display, Colours):
        wide, tall = display.size
        scale = min(1.0, 200.0 / tall)
        return wide * scale, tall * scale
    if display.screen is not None and display.screen.red:
        # A dot is as large on a row of matrices as on one, as long as the panel holds them.
        dot = min(12.0, 400.0 / display.screen.width)
        return display.screen.width * dot, display.screen.height * dot
    if display.screen is not None and display.screen.glass is not None:
        return 84 * 2.5, 48 * 2.5
    return 192.0, 96.0


__all__ = [
    "Bar",
    "Colours",
    "Digits",
    "Display",
    "DisplayItem",
    "DisplayStrip",
    "Dots",
    "Glass",
    "Lamps",
    "Sliders",
    "display_over",
    "face",
    "paint_digits",
    "shape",
]
