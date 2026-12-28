"""The live board of the simulation window: its copper coloured by voltage, with the current
moving along it.

The numbers are ``simflow``'s; this file is where they are drawn. The window draws the board
once into a picture and lays this over it thirty times a second, so what is here is kept to
strokes and points.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from itertools import pairwise

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

from perfboard_studio.model import contacts_every_path_hole
from perfboard_studio.simflow import Run

from . import theme
from .view2d import BoardScene, _polyline, _rounded_wire_path, path_point_to_screen

#: From nought to the highest voltage on the board: lighter as well as warmer, so that it
#: reads without the hue, and nowhere the green of the board it lies on.
_RAMP: tuple[tuple[float, int, int, int], ...] = (
    (0.0, 74, 92, 214),
    (0.25, 146, 74, 214),
    (0.5, 222, 78, 150),
    (0.75, 250, 134, 76),
    (1.0, 255, 214, 92),
)
#: Below ground, which only a circuit with a negative rail has.
_BELOW = (64, 190, 214)
_STEPS = 32

#: The dots' spacing along a run, and the least current that shows any.
SPACING_HOLES = 1.6
LEAST_AMPS = 5e-6


def colour_of(volts: float, highest: float) -> QColor:
    """The colour of a voltage on a board whose highest is ``highest``."""
    if highest <= 0:
        return QColor(*_RAMP[0][1:])
    share = volts / highest
    if share < -0.02:
        return QColor(*_BELOW)
    share = min(1.0, max(0.0, round(share * _STEPS) / _STEPS))
    for (low, *a), (high, *b) in pairwise(_RAMP):
        if share <= high:
            part = (share - low) / (high - low)
            return QColor(*(round(x + (y - x) * part) for x, y in zip(a, b, strict=True)))
    return QColor(*_RAMP[-1][1:])


def speed_of(amps: float) -> float:
    """How fast the dots go, in holes a second, the way the current does. A board carries
    microamps and amps at once, so ten times the current is about twice the speed."""
    if abs(amps) < LEAST_AMPS:
        return 0.0
    return math.copysign(min(14.0, 2.4 * (abs(amps) / 1e-3) ** 0.28), amps)


class LiveLines:
    """Lines with the voltage and the current they have now: a board's copper, or the wires of
    a drawing."""

    def __init__(
        self, paths: Sequence[QPainterPath], begins: Sequence[float], pitch: float,
        *, least_px: float = 0.0,
    ) -> None:
        """``begins`` in ``pitch``es, which the dots are spaced by too. ``least_px`` is the
        least a line is wide on the screen, for a picture smaller than a board's."""
        self._pitch = pitch
        self._begins = list(begins)
        self._paths = list(paths)
        self._least_px = least_px
        self._lines: list[list[tuple[QPointF, QPointF, float]]] = []
        self._lengths: list[float] = []
        for path in paths:
            polygon = path.toSubpathPolygons()[0]
            corners = [polygon.at(i) for i in range(polygon.size())]
            line = [(a, b, math.hypot(b.x() - a.x(), b.y() - a.y())) for a, b in pairwise(corners)]
            self._lines.append(line)
            self._lengths.append(sum(length for _, _, length in line))
        #: None for copper that touches no pin: it has no voltage to show, and in the colour
        #: of nought it was taken for ground.
        self._colours: list[QColor | None] = [None] * len(self._paths)
        self._amps = [0.0] * len(self._paths)
        self._phase = [0.0] * len(self._paths)
        self.highest = 0.0
        self.lowest = 0.0

    def show(self, volts: Sequence[float | None], amps: Sequence[float], highest: float) -> None:
        """``volts`` and ``amps`` of each run; ``highest`` is the top of the colours."""
        self.highest = highest
        self.lowest = min((v for v in volts if v is not None), default=0.0)
        self._colours = [None if v is None else colour_of(v, highest) for v in volts]
        self._amps = list(amps)

    def move(self, seconds: float) -> None:
        """Take the dots on by that much of the wall clock."""
        spacing = SPACING_HOLES * self._pitch
        for k, amps in enumerate(self._amps):
            self._phase[k] = (
                self._phase[k] + speed_of(amps) * self._pitch * seconds
            ) % spacing

    def dots(self, k: int) -> list[QPointF]:
        """Where the dots of a run are now, in the scene."""
        spacing = SPACING_HOLES * self._pitch
        # From where its conductor begins, so that they go on over a pad in step.
        first = (self._phase[k] - self._begins[k] * self._pitch) % spacing
        found: list[QPointF] = []
        gone = 0.0
        at = first
        for a, b, length in self._lines[k]:
            while at < gone + length:
                part = (at - gone) / length
                found.append(QPointF(
                    a.x() + (b.x() - a.x()) * part, a.y() + (b.y() - a.y()) * part
                ))
                at += spacing
            gone += length
        return found

    def paint(self, painter: QPainter, *, moving: bool) -> None:
        """In the scene's millimetres. ``moving`` False marks the way with arrowheads instead
        of dots, for somebody who asked for less motion."""
        px = 1.0 / max(1e-6, painter.transform().m11())
        wide = max(0.72, self._least_px * px)
        round_cap, round_join = Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
        painter.setBrush(Qt.BrushStyle.NoBrush)
        casing = QPen(QColor(8, 10, 18, 190), wide * 1.6, Qt.PenStyle.SolidLine, round_cap, round_join)
        painter.setPen(casing)
        live = [
            (path, colour) for path, colour in zip(self._paths, self._colours, strict=True)
            if colour is not None
        ]
        for path, _ in live:
            painter.drawPath(path)
        for path, colour in live:
            painter.setPen(QPen(colour, wide, Qt.PenStyle.SolidLine, round_cap, round_join))
            painter.drawPath(path)
        small: list[QPointF] = []
        large: list[QPointF] = []
        for k, amps in enumerate(self._amps):
            if speed_of(amps) == 0.0:
                continue
            if moving:
                (large if abs(amps) >= 5e-3 else small).extend(self.dots(k))
            else:
                self._arrow(painter, k, amps, wide / 0.72)
        # As big as the trace has room for, and never too small to see on a small picture.
        for points, width in ((small, max(0.5, 3.0 * px)), (large, max(0.68, 4.0 * px))):
            if points:
                for ink, wide in ((QColor(8, 10, 18, 200), width + 1.6 * px),
                                  (QColor(255, 255, 255), width)):
                    painter.setPen(QPen(ink, wide, Qt.PenStyle.SolidLine, round_cap))
                    painter.drawPoints(points)

    def _arrow(self, painter: QPainter, k: int, amps: float, times: float) -> None:
        path = self._paths[k]
        if self._lengths[k] < self._pitch * 0.9 * times:
            return
        middle = path.pointAtPercent(0.5)
        ahead = path.pointAtPercent(0.52)
        dx, dy = ahead.x() - middle.x(), ahead.y() - middle.y()
        size = math.hypot(dx, dy) or 1.0
        way = math.copysign(1.0, amps)
        ux, uy = dx / size * way, dy / size * way
        painter.setPen(QPen(QColor(255, 255, 255, 235), 0.24 * times, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        reach = 0.5 * times
        tip = QPointF(middle.x() + ux * reach * 0.6, middle.y() + uy * reach * 0.6)
        for side in (1.0, -1.0):
            painter.drawLine(tip, QPointF(
                tip.x() - ux * reach - uy * reach * 0.7 * side,
                tip.y() - uy * reach + ux * reach * 0.7 * side,
            ))


class LiveCopper(LiveLines):
    """Every run of a board's copper."""

    def __init__(self, scene: BoardScene, runs: Sequence[Run]) -> None:
        board = scene.document.board
        kinds = {c.id: contacts_every_path_hole(c) for c in scene.document.conductors}
        paths: list[QPainterPath] = []
        for run in runs:
            points = [
                path_point_to_screen(hole, board, scene.side, scene.finger_cells)
                for hole in run.path
            ]
            straight = run.conductor_id is None or kinds.get(run.conductor_id, True)
            paths.append(_polyline(points) if straight else _rounded_wire_path(points))
        super().__init__(paths, [run.begins for run in runs], board.pitch)


#: A part's mark, on the board's own colours and so the same over either theme.
TROUBLE, LEFT_OUT = QColor(217, 45, 32), QColor(91, 98, 112)
DOING = QColor(21, 128, 61)


def paint_mark(painter: QPainter, mark: str, box: QRectF, port: QRectF, font: QFont) -> None:
    """A part's mark at the top right of its ``box``, and never out of ``port``: "!" on one in
    trouble, "?" on one left out."""
    port = port.adjusted(9, 9, -9, -9)
    at = QPointF(
        max(port.left(), min(port.right(), box.right())),
        max(port.top(), min(port.bottom(), box.top())),
    )
    painter.setPen(QPen(QColor(255, 255, 255), 1.5))
    painter.setBrush(TROUBLE if mark == "!" else LEFT_OUT)
    painter.drawEllipse(at, 8.5, 8.5)
    font = QFont(font)
    font.setPixelSize(12)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(QRectF(at.x() - 9, at.y() - 9, 18, 18), Qt.AlignmentFlag.AlignCenter, mark)


def paint_doing(
    painter: QPainter, word: str, box: QRectF, port: QRectF, font: QFont, taken: list[QRectF]
) -> None:
    """What a part is doing just now, on the lower edge of its ``box`` and never out of ``port``.
    ``taken`` is where the others of this frame are, and it goes above any it would cover."""
    font = QFont(font)
    font.setPixelSize(11)
    font.setBold(True)
    painter.setFont(font)
    metrics = painter.fontMetrics()
    wide, tall = metrics.horizontalAdvance(word) + 14.0, metrics.height() + 4.0
    port = port.adjusted(2, 2, -2, -2)
    pill = QRectF(
        max(port.left(), min(port.right() - wide, box.center().x() - wide / 2)),
        max(port.top(), min(port.bottom() - tall, box.bottom() - tall / 2)),
        wide, tall,
    )
    while (under := next((one for one in taken if one.intersects(pill)), None)) is not None:
        if under.top() - tall - 1 < port.top():
            break
        pill.moveBottom(under.top() - 1)
    taken.append(pill)
    painter.setPen(QPen(QColor(255, 255, 255), 1.0))
    painter.setBrush(DOING)
    painter.drawRoundedRect(pill, tall / 2, tall / 2)
    painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, word)


def way_of(at: QPointF, pins: Mapping[int, QPointF]) -> int:
    """Which switch of a block is nearest to ``at``: each is a pin and the one across from it, the
    first with the last. ``pins`` is where each pin of it is, by its number."""
    nearest = min(pins, key=lambda n: math.hypot(pins[n].x() - at.x(), pins[n].y() - at.y()))
    return min(nearest, len(pins) + 1 - nearest)


def glow_brush(centre: QPointF, reach: float, colour: str) -> QBrush:
    """A lamp's light, white in the middle."""
    shade = QRadialGradient(centre, reach)
    for at, alpha in ((0.0, 245), (0.3, 200), (0.6, 80), (1.0, 0)):
        ink = QColor(Qt.GlobalColor.white) if at == 0.0 else QColor(colour)
        ink.setAlpha(alpha)
        shade.setColorAt(at, ink)
    return QBrush(shade)


def glow_opacity(level: float) -> float:
    """The eye answers to a ratio of brightness, so a tenth of the current is well over a tenth
    of the glow."""
    return float(min(1.0, level**0.45))


def paint_scale(painter: QPainter, band: QRectF, low: str, high: str, font: QFont) -> None:
    """What the colours mean, at the left of the band under the board."""
    painter.setFont(font)
    metrics = painter.fontMetrics()
    wide, tall = 72.0, float(metrics.height())
    gap = float(theme.SPACE["xs"])
    low_wide, high_wide = metrics.horizontalAdvance(low), metrics.horizontalAdvance(high)
    box = QRectF(
        band.left() + 2 * gap, band.center().y() - tall / 2 - gap / 2,
        low_wide + high_wide + wide + 6 * gap, tall + gap,
    )
    if box.width() > band.width() / 2:
        return
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(12, 14, 22, 200))
    painter.drawRoundedRect(box, 6, 6)
    bar = QRectF(box.left() + low_wide + 3 * gap, box.center().y() - 3, wide, 6)
    ramp = QLinearGradient(bar.topLeft(), bar.topRight())
    for at, *ink in _RAMP:
        ramp.setColorAt(at, QColor(*ink))
    painter.setBrush(ramp)
    painter.drawRoundedRect(bar, 3, 3)
    painter.setPen(QColor(236, 238, 245))
    painter.drawText(
        QRectF(box.left() + 2 * gap, box.top(), low_wide + 1, box.height()),
        Qt.AlignmentFlag.AlignVCenter, low,
    )
    painter.drawText(
        QRectF(bar.right() + gap, box.top(), high_wide + 1, box.height()),
        Qt.AlignmentFlag.AlignVCenter, high,
    )


__all__ = [
    "LEAST_AMPS",
    "LEFT_OUT",
    "TROUBLE",
    "LiveCopper",
    "LiveLines",
    "colour_of",
    "glow_brush",
    "glow_opacity",
    "paint_doing",
    "paint_mark",
    "paint_scale",
    "speed_of",
    "way_of",
]
