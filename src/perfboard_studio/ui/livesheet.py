"""The live drawing of the simulation window: the circuit's sheet with its wires coloured by
voltage, the current moving along them, its LEDs lit and its buttons to press.

What a circuit run as it is drawn is shown on. It goes by no board, and a circuit just drawn
has none yet: the window's picture was an empty half with a line under it about holes.

The sheet is ``viewsch``'s, painted once into a picture; what moves is laid over it as
``simlive`` lays it over a board.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from itertools import pairwise
from time import perf_counter

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPicture,
    QPixmap,
    QResizeEvent,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import QStyleOptionGraphicsItem, QWidget

from perfboard_studio.model import NetId
from perfboard_studio.schematic import GRID_MM, SchematicDrawing, Symbol
from perfboard_studio.sheetflow import SheetRun

from . import motion, theme, viewsch
from .simlive import (
    LiveLines,
    glow_brush,
    glow_opacity,
    paint_doing,
    paint_mark,
    paint_scale,
    way_of,
)

#: Under the sheet in its picture: the colours' scale and the switch for them, as on a board.
BAND_PX = 34
#: How near a line the pointer has to be to mean it.
REACH_PX = 6.0
#: The most the wheel makes of a sheet that fits.
CLOSEST = 8.0
#: The least a live wire is wide: a sheet fitted into half a window is thin lines.
LEAST_PX = 2.2


def lines_of(runs: Sequence[SheetRun]) -> LiveLines:
    paths = []
    for run in runs:
        path = QPainterPath(QPointF(run.path[0].x, run.path[0].y))
        path.lineTo(run.path[1].x, run.path[1].y)
        paths.append(path)
    pitch = 2 * GRID_MM
    return LiveLines(paths, [run.begins / pitch for run in runs], pitch, least_px=LEAST_PX)


#: How long a drag or the wheel rests before the sheet is drawn again where it stopped.
SHARP_AFTER_MS = 90
#: How far past the widget its picture reaches, so that a drag has something to bring in.
SPARE_PX = 96


class SheetPicture(QWidget):
    """The drawing, fitted; the wheel goes closer and a drag moves it about."""

    pressed = Signal(str)
    released = Signal(str)
    #: The net of the wire under the pointer, or ""; and one clicked.
    net_pointed = Signal(str)
    net_probed = Signal(str)
    #: The part under the pointer, or ""; and one clicked where there is nothing to press.
    part_pointed = Signal(str)
    part_picked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(260, 200)
        self.drawing = SchematicDrawing()
        #: The parts a press does something to.
        self.live: set[str] = set()
        #: The ones with several switches of their own: each is worked where its pins are.
        self.blocks: set[str] = set()
        self.marks: dict[str, str] = {}
        #: Reference -> what it is doing, in a word.
        self.doing: dict[str, str] = {}
        self.live_lines: LiveLines | None = None
        self.scale_ends = ("", "")
        #: How long the last frame took to draw.
        self.paint_seconds = 0.0
        self._lamps: dict[str, tuple[float, str]] = {}
        self._wires: list[tuple[NetId, tuple[QPointF, ...]]] = []
        self._area = QRectF()
        self._closer = 1.0
        self._middle = QPointF()
        self._drawn: tuple[tuple[object, ...], QPixmap, QPixmap] | None = None
        #: What draws the sheet, and what it was made for. Kept while the sheet is moved:
        #: it knows where its names go at this zoom, which takes longer than drawing them.
        self._item: tuple[tuple[object, ...], viewsch.SheetItem] | None = None
        #: What is kept free around the sheet for its names, and what that was measured for.
        self._margins: tuple[tuple[object, ...], tuple[float, float, float, float]] | None = None
        #: The view ``_drawn`` was made under, and whether the sheet is on the move: until it
        #: rests, that picture is shown shifted or stretched.
        self._drawn_at = QTransform()
        self._moving = QTimer(self)
        self._moving.setSingleShot(True)
        self._moving.setInterval(SHARP_AFTER_MS)
        self._moving.timeout.connect(self.update)
        self._net = ""
        self._part = ""
        self._held = ""
        self._drag: QPointF | None = None
        self._corner: QWidget | None = None

    def sizeHint(self) -> QSize:
        return QSize(440, 340)

    def set_corner(self, widget: QWidget) -> None:
        """Keep ``widget`` in the bottom right corner, in the band under the sheet."""
        widget.setParent(self)
        widget.show()
        self._corner = widget
        self._place_corner()

    def _place_corner(self) -> None:
        if self._corner is not None and self._corner.parent() is self:
            self._corner.adjustSize()
            self._corner.move(
                self.width() - self._corner.width() - theme.SPACE["sm"],
                self.height() - (BAND_PX + self._corner.height()) // 2,
            )

    def show_sheet(self, drawing: SchematicDrawing) -> None:
        self.drawing = drawing
        self._drawn = None
        self.live_lines = None
        self._lamps = {}
        drawn = [(wire.net_id, wire.path) for wire in drawing.wires]
        drawn += [(rail.net_id, rail.path) for rail in drawing.rails]
        self._wires = [
            (net_id, tuple(QPointF(at.x, at.y) for at in path)) for net_id, path in drawn
        ]
        area = QRectF()
        for symbol in drawing.symbols:
            area = area.united(self._box(symbol))
        for _, path in self._wires:
            xs, ys = [at.x() for at in path], [at.y() for at in path]
            area = area.united(
                QRectF(min(xs), min(ys), max(xs) - min(xs) + 0.01, max(ys) - min(ys) + 0.01)
            )
        fresh = area.adjusted(-3 * GRID_MM, -3 * GRID_MM, 3 * GRID_MM, 2 * GRID_MM)
        if fresh != self._area:
            self._area = fresh
            self._closer, self._middle = 1.0, fresh.center()
        self._point_at("", "")
        self.update()

    def show_live(self, live: LiveLines | None) -> None:
        self.live_lines = live
        self.update()

    def set_lamps(self, lamps: dict[str, tuple[float, str]]) -> None:
        """Reference -> how brightly it glows, and in what colour."""
        self._lamps = lamps
        self.update()

    def set_marks(self, marks: dict[str, str]) -> None:
        if marks != self.marks:
            self.marks = marks
            self.update()

    def set_doing(self, doing: dict[str, str]) -> None:
        """Reference -> what it is doing, in a word."""
        if doing != self.doing:
            self.doing = doing
            self.update()

    # -- where things are --------------------------------------------------

    @staticmethod
    def _box(symbol: Symbol) -> QRectF:
        return QRectF(symbol.at.x, symbol.at.y, symbol.width, symbol.height)

    def _transform(self) -> QTransform:
        if self._area.isEmpty():
            return QTransform()
        key = (id(self.drawing), viewsch.SHEET, self.size().toTuple(), self.font().key())
        if self._margins is None or self._margins[0] != key:
            self._margins = (key, self._room_for_names())
        return self._fitted(self._margins[1], self._closer, self._middle)

    def _room_for_names(self) -> tuple[float, float, float, float]:
        """How far the sheet stays off each side, in pixels, for its names keep their size on a
        sheet drawn small: a value beside the last part of a wide one ran off the widget. Once
        is enough, for the names hardly move as it is drawn a little smaller."""
        least = (20.0, 14.0, 20.0, 0.0)
        made = QPicture()
        painter = QPainter(made)
        painter.setFont(self.font())
        painter.setTransform(self._fitted(least, 1.0, self._area.center()))
        self._sheet_item()._labels(painter)
        painter.end()
        names = QRectF(made.boundingRect())
        if names.isEmpty():
            return least
        over = (-names.left(), -names.top(), names.right() - self.width(),
                names.bottom() - (self.height() - BAND_PX))
        most = (self.width() / 5, self.height() / 5) * 2
        return tuple(  # type: ignore[return-value]
            min(kept + max(past + 4.0, 0.0), max(limit, kept))
            for kept, past, limit in zip(least, over, most, strict=True))

    def _fitted(
        self, margins: tuple[float, float, float, float], closer: float, middle: QPointF
    ) -> QTransform:
        left, top, right, bottom = margins
        room = QRectF(0, 0, self.width(), self.height() - BAND_PX).adjusted(left, top, -right, -bottom)
        fitted = min(room.width() / self._area.width(), room.height() / self._area.height())
        # A circuit of three parts is not blown up to fill the window.
        scale = min(fitted, 5.0) * closer
        made = QTransform()
        made.translate(room.center().x(), room.center().y())
        made.scale(scale, scale)
        made.translate(-middle.x(), -middle.y())
        return made

    def _on_sheet(self, at: QPointF) -> QPointF:
        return self._transform().inverted()[0].map(at)

    def net_at(self, at: QPointF) -> str:
        """The net of the nearest line within reach of a point of the widget, or ""."""
        point = self._on_sheet(at)
        reach = REACH_PX / self._transform().m11()
        best = (reach, "")
        for net_id, path in self._wires:
            for a, b in pairwise(path):
                along = b - a
                size = QPointF.dotProduct(along, along)
                share = QPointF.dotProduct(point - a, along) / size if size else 0.0
                near = a + along * min(1.0, max(0.0, share)) - point
                best = min(best, (math.hypot(near.x(), near.y()), net_id))
        return best[1]

    def part_at(self, at: QPointF) -> str:
        """The part there, the smallest of several, or ""."""
        point = self._on_sheet(at)
        there = [
            (box.width() * box.height(), symbol.ref) for symbol in self.drawing.symbols
            if (box := self._box(symbol)).contains(point)
        ]
        return min(there)[1] if there else ""

    def _switch_at(self, ref: str, at: QPointF) -> str:
        """What is worked by a press there on that part: it, or one switch of a block."""
        if ref not in self.blocks:
            return ref
        symbol = next(one for one in self.drawing.symbols if one.ref == ref)
        pins = {int(pin.number): QPointF(symbol.at.x + pin.at.x, symbol.at.y + pin.at.y)
                for pin in symbol.pins}
        return f"{ref} {way_of(self._on_sheet(at), pins)}"

    # -- the pointer -------------------------------------------------------

    def _point_at(self, net_id: str, part: str) -> None:
        if part != self._part:
            self._part = part
            self.part_pointed.emit(part)
            self.update()
        if net_id != self._net:
            self._net = net_id
            self.net_pointed.emit(net_id)
            self.update()

    def _read_at(self, at: QPointF) -> tuple[str, str]:
        part = self.part_at(at)
        return ("", part) if part else (self.net_at(at), "")

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        at = event.position()
        if self._drag is not None:
            moved, scale = at - self._drag, self._transform().m11()
            self._drag = at
            self._moving.start()
            self._look_at(self._middle - QPointF(moved.x() / scale, moved.y() / scale))
            return
        net_id, part = self._read_at(at)
        self._point_at(net_id, part)
        over = part in self.live or bool(net_id)
        self.setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        net_id, part = self._read_at(event.position())
        if part in self.live:
            self._held = self._switch_at(part, event.position())
            self.pressed.emit(self._held)
        elif part:
            self.part_picked.emit(part)
        elif net_id:
            self.net_probed.emit(net_id)
        elif self._closer > 1.0:
            self._drag = event.position()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self.let_go()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """The whole sheet again, off a part or a wire: there a second click is a click."""
        if any(self._read_at(event.position())):
            self.mousePressEvent(event)
        else:
            self._closer = 1.0
            self._look_at(self._area.center())

    def let_go(self) -> None:
        if self._held:
            ref, self._held = self._held, ""
            self.released.emit(ref)

    def enterEvent(self, event: QEnterEvent) -> None:
        self._point_at(*self._read_at(event.position()))

    def leaveEvent(self, event: object) -> None:
        self._point_at("", "")

    def wheelEvent(self, event: QWheelEvent) -> None:
        turned = event.angleDelta().y()
        if not turned or self._area.isEmpty():
            return
        at = event.position()
        held = self._on_sheet(at)
        self._closer = min(CLOSEST, max(1.0, self._closer * 1.0015**turned))
        self._moving.start()
        # What is under the pointer stays under it.
        self._look_at(self._middle + held - self._on_sheet(at))
        event.accept()

    def _look_at(self, middle: QPointF) -> None:
        """No further than the sheet goes, and all of it where all of it fits."""
        spare = (1.0 - 1.0 / self._closer) / 2
        across, down = self._area.width() * spare, self._area.height() * spare
        centre = self._area.center()
        self._middle = QPointF(
            min(centre.x() + across, max(centre.x() - across, middle.x())),
            min(centre.y() + down, max(centre.y() - down, middle.y())),
        )
        self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._place_corner()

    # -- drawing it --------------------------------------------------------

    def _sheet_item(self) -> viewsch.SheetItem:
        shows = (id(self.drawing), viewsch.SHEET)
        if self._item is None or self._item[0] != shows:
            self._item = (shows, viewsch.SheetItem(self.drawing))
        return self._item[1]

    def _still(self, transform: QTransform) -> tuple[QPixmap, QPixmap]:
        """What does not change while it runs: the sheet as it is drawn, and its names by
        themselves, to lay over a live wire that is wider than the drawn one."""
        ratio = self.devicePixelRatioF()
        shows = (id(self.drawing), viewsch.SHEET)
        key = (*shows, self.size().toTuple(), ratio, transform)
        if self._drawn is None or self._drawn[0] != key:
            item = self._sheet_item()

            def picture(ground: QColor, draw: Callable[[QPainter], None]) -> QPixmap:
                made = QPixmap((self.size() + QSize(2 * SPARE_PX, 2 * SPARE_PX)) * ratio)
                made.setDevicePixelRatio(ratio)
                made.fill(ground)
                painter = QPainter(made)
                painter.setRenderHints(
                    QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                )
                painter.setFont(self.font())
                painter.setTransform(transform * QTransform.fromTranslate(SPARE_PX, SPARE_PX))
                draw(painter)
                painter.end()
                return made

            option = QStyleOptionGraphicsItem()
            self._drawn = (
                key,
                picture(QColor(viewsch.SHEET), lambda painter: item.paint(painter, option)),
                picture(QColor(Qt.GlobalColor.transparent), item._labels),
            )
            self._drawn_at = transform
        return self._drawn[1], self._drawn[2]

    def paintEvent(self, event: QPaintEvent) -> None:
        began = perf_counter()
        transform = self._transform()
        painter = QPainter(self)
        since = self._drawn_at.inverted()[0] * transform
        stretched = QTransform()
        if (
            self._moving.isActive()
            and self._drawn is not None
            and self._drawn[0][:2] == (id(self.drawing), viewsch.SHEET)
            and (since.isScaling() or max(abs(since.dx()), abs(since.dy())) <= SPARE_PX)
        ):
            _key, sheet, names = self._drawn
            stretched = since
            painter.fillRect(self.rect(), QColor(viewsch.SHEET))
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setTransform(stretched)
        else:
            sheet, names = self._still(transform)
        painter.drawPixmap(-SPARE_PX, -SPARE_PX, sheet)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
        )
        painter.setTransform(transform)
        if self._net:
            pen = QPen(QColor(theme.ACTIVE.accent), 9.0 / transform.m11())
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setOpacity(0.4)
            for net_id, path in self._wires:
                if net_id == self._net:
                    painter.drawPolyline(path)
            painter.setOpacity(1.0)
        live = self.live_lines
        if live is not None:
            live.paint(painter, moving=motion.enabled())
        for symbol in self.drawing.symbols:
            level, colour = self._lamps.get(symbol.ref, (0.0, ""))
            if level > 0.004:
                box = self._box(symbol)
                reach = max(box.width(), box.height()) * 0.75
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setOpacity(glow_opacity(level))
                painter.setBrush(glow_brush(box.center(), reach, colour))
                painter.drawEllipse(box.center(), reach, reach)
                painter.setOpacity(1.0)
        painter.setTransform(stretched)
        painter.drawPixmap(-SPARE_PX, -SPARE_PX, names)
        painter.resetTransform()
        port = QRectF(self.rect())
        taken: list[QRectF] = []
        for symbol in self.drawing.symbols:
            box = transform.mapRect(self._box(symbol))
            if symbol.ref == self._part:
                painter.setPen(QPen(QColor(theme.ACTIVE.accent), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(box.adjusted(-3, -3, 3, 3), 5, 5)
            if word := self.doing.get(symbol.ref, ""):
                paint_doing(painter, word, box, port, self.font(), taken)
            if mark := self.marks.get(symbol.ref, ""):
                paint_mark(painter, mark, box, port, self.font())
        if live is not None and live.highest > 0:
            band = QRectF(0, port.bottom() - BAND_PX, port.width(), BAND_PX)
            paint_scale(painter, band, *self.scale_ends, self.font())
        painter.end()
        self.paint_seconds = perf_counter() - began


__all__ = ["SheetPicture", "lines_of"]
