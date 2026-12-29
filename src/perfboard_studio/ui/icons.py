"""Toolbar icons, drawn in code.

WHY NOT A SET OF SVG FILES. Twenty line drawings as assets would mean a Qt resource
system or a data directory to find at runtime, a licence to track, and a second place
where the palette lives -- and the first time the chrome colour changed, half of them
would be the old grey. These are drawn with the same ``theme`` tokens every panel uses,
so an icon cannot fall out of step with the window around it.

EACH ICON IS THREE PICTURES, inked for its state: secondary text with accent details at
rest, the accent when its tool is checked, and the tertiary text when it cannot be used.
One picture in one colour made a checked tool's icon the same grey as every other, so the
button's tint was the only thing saying which tool was armed.

Each drawing works in a 100 x 100 box and knows nothing about the icon's real size, so
the same function serves a 22 px toolbar and a hidpi screen. The pixmap is rendered at
twice the requested size and told so, which is what keeps the strokes sharp on a 200%
display instead of blurred like a scaled bitmap.

WHAT THE DRAWINGS SAY. Every conductor icon shows the SAME two pads and differs only in
what runs between them -- a solid bar for solder, a thin line for bare wire, a sleeved
line for insulated, an arc that lifts over the board for a top jumper. That is the one
distinction this application is about (``model.ConductorKind``), so it is the distinction
the icons are built around rather than four unrelated pictures.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QIconEngine,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)

from perfboard_studio.catalog import CatalogPart
from perfboard_studio.model import ComponentInstance, Footprint, HoleCoord

from . import theme

#: Logical icon size. 22 px is the toolbar's, and the only size anything asks for.
SIZE = 22

#: Everything is drawn in this box and scaled down, so the code reads in round numbers.
BOX = 100.0

#: Stroke width in box units: 7.5/100 of the icon, a crisp ~1.65 px at 22 px. It was 8,
#: and the lighter line is the weight the rendered candidates were chosen at.
STROKE = 7.5

_cache: dict[str, QIcon] = {}
_pixmap_cache: dict[tuple[str, str, QIcon.Mode, QIcon.State], QPixmap] = {}


@dataclass(slots=True)
class _Ink:
    """What the drawing in progress is inked with: its lines, and its one accent."""

    body: str
    accent: str


_ink = _Ink(theme.ACTIVE.text_secondary, theme.ACTIVE.accent)


def _state_inks(
    tokens: theme.Tokens, mode: QIcon.Mode, state: QIcon.State
) -> tuple[QIcon.Mode, QIcon.State, str, str]:
    """Normalise ``(mode, state)`` to one of the three inked pictures and return its colours."""
    if mode == QIcon.Mode.Disabled:
        return (QIcon.Mode.Disabled, QIcon.State.Off, tokens.text_tertiary, tokens.text_tertiary)
    if state == QIcon.State.On:
        return (QIcon.Mode.Normal, QIcon.State.On, tokens.accent_text, tokens.accent_text)
    return (QIcon.Mode.Normal, QIcon.State.Off, tokens.text_secondary, tokens.accent)


def _pen(colour: str, width: float = STROKE) -> QPen:
    pen = QPen(QColor(colour), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _pad(painter: QPainter, x: float, y: float, r: float = 11.0) -> None:
    """A pad: the ring every conductor icon starts and ends on."""
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QPointF(x, y), r, r)


def _dashed_segment(
    painter: QPainter,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    dashes: int = 3,
    ratio: float = 0.52,
) -> None:
    """Explicit round-cap dashes along a segment so Qt dash rounding never drifts at 22 px."""
    dx, dy = x1 - x0, y1 - y0
    step = 1.0 / dashes
    for index in range(dashes):
        t0 = index * step + step * (1.0 - ratio) * 0.5
        t1 = t0 + step * ratio
        painter.drawLine(QPointF(x0 + dx * t0, y0 + dy * t0), QPointF(x0 + dx * t1, y0 + dy * t1))


def _tray(painter: QPainter) -> None:
    """Open U-shaped tray shared by the Import and Export pair."""
    tray = QPainterPath(QPointF(16, 58))
    tray.lineTo(QPointF(16, 76))
    tray.quadTo(QPointF(16, 84), QPointF(24, 84))
    tray.lineTo(QPointF(76, 84))
    tray.quadTo(QPointF(84, 84), QPointF(84, 76))
    tray.lineTo(QPointF(84, 58))
    painter.drawPath(tray)


# ---------------------------------------------------------------------------
# The drawings
# ---------------------------------------------------------------------------


def _save(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(14, 14, 72, 72), 8, 8)
    p.drawRect(QRectF(34, 14, 32, 26))  # the shutter
    p.drawRect(QRectF(28, 56, 44, 30))  # the label


def _turn_arrow(p: QPainter, leftward: bool) -> None:
    """The undo/redo curve: over the top, with the head on the end it points at.

    One function for both, mirrored about the centre, so the pair cannot drift into
    looking like two different gestures.
    """
    # The drawing below points LEFT, which is undo; redo is the mirror of it.
    sign = 1.0 if leftward else -1.0

    def x(value: float) -> float:
        return 50.0 + sign * (value - 50.0)

    path = QPainterPath(QPointF(x(83), 80))
    path.cubicTo(QPointF(x(88), 24), QPointF(x(32), 14), QPointF(x(17), 45))
    p.drawPath(path)
    tip = QPointF(x(17), 45)
    p.drawLine(tip, QPointF(x(42), 45))
    p.drawLine(tip, QPointF(x(19), 20))


def _undo(p: QPainter) -> None:
    _turn_arrow(p, leftward=True)


def _redo(p: QPainter) -> None:
    _turn_arrow(p, leftward=False)


# The conductor tools are told apart by SHAPE, not by a line's weight. They were five
# lines between the same two pads -- thick, thick with a spine, thin, thin with a sleeve,
# curved -- and at 22 px Connect, Solder Trace, Bare Wire and Insulated Wire were all "a line
# between two dots": the builder could not tell them apart without a tooltip. Each is now
# what the thing looks like on a board: solder is beads flowed along a row of pads, a wire
# is bent up out of one hole and down into another, a jumper arches over a part, and
# Connect lays no copper at all, so its link is dashed -- an airwire.


def _beads(p: QPainter) -> None:
    """Three pads in a row with solder flowed along them: a bead on every pad it crosses,
    which is what a solder trace is and a wire is not."""
    p.setPen(_pen(_ink.body, 11.5))
    p.drawLine(QPointF(22, 50), QPointF(78, 50))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(_ink.body))
    for x in (22.0, 50.0, 78.0):
        p.drawEllipse(QPointF(x, 50), 13.0, 13.0)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _solder_trace(p: QPainter) -> None:
    _beads(p)
    # The holes, left open: a bead sits on a pad, around its hole.
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(theme.ACTIVE.bg_raised))
    for x in (22.0, 50.0, 78.0):
        p.drawEllipse(QPointF(x, 50), 4.0, 4.0)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _solder_trace_wired(p: QPainter) -> None:
    """The same beads with the wire they are flowed over showing through: the whole
    difference between the two."""
    _beads(p)
    p.setPen(_pen(_ink.accent, 5.5))
    p.drawLine(QPointF(14, 50), QPointF(86, 50))


def _bare_wire(p: QPainter) -> None:
    """Straight diagonal solid metal wire joining two symmetric pads."""
    _pad(p, 22, 78, 9.5)
    _pad(p, 78, 22, 9.5)
    p.setPen(_pen(_ink.body, 7.5))
    p.drawLine(QPointF(29.0, 71.0), QPointF(71.0, 29.0))


def _insulated_wire(p: QPainter) -> None:
    """Z-routed sleeved hook-up wire with bare stripped ends entering two offset pads."""
    _pad(p, 20, 76, 8.5)
    _pad(p, 80, 24, 8.5)
    core = QPainterPath(QPointF(28.5, 76))
    core.lineTo(QPointF(50, 76))
    core.lineTo(QPointF(50, 24))
    core.lineTo(QPointF(71.5, 24))
    p.setPen(_pen(_ink.body, 6.0))
    p.drawPath(core)
    sleeve = QPainterPath(QPointF(37, 76))
    sleeve.lineTo(QPointF(50, 76))
    sleeve.lineTo(QPointF(50, 24))
    sleeve.lineTo(QPointF(63, 24))
    p.setPen(_pen(_ink.accent, 14.5))
    p.drawPath(sleeve)


def _top_jumper(p: QPainter) -> None:
    """A tall flying arch leaping over a solid component block between two pads."""
    _pad(p, 20, 74, 8.5)
    _pad(p, 80, 74, 8.5)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(_ink.body))
    p.drawRoundedRect(QRectF(36, 56, 28, 26), 5, 5)
    p.setBrush(Qt.BrushStyle.NoBrush)
    arch = QPainterPath(QPointF(20, 65))
    arch.cubicTo(QPointF(20, 0), QPointF(80, 0), QPointF(80, 65))
    p.setPen(_pen(_ink.accent, 7.5))
    p.drawPath(arch)


def _new_net(p: QPainter) -> None:
    """A new net: two connected pads and a balanced accent plus in the open corner."""
    _pad(p, 26, 74, 9.5)
    _pad(p, 76, 46, 9.5)
    p.drawLine(QPointF(34.5, 69.2), QPointF(67.5, 50.8))
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawLine(QPointF(16, 28), QPointF(40, 28))
    p.drawLine(QPointF(28, 16), QPointF(28, 40))


def _connect(p: QPainter) -> None:
    """Two pins and a dashed link between them: joined on the net, and no copper laid --
    the airwire the board draws for a connection still to be wired."""
    _pad(p, 20, 74, 11)
    _pad(p, 80, 26, 11)
    pen = _pen(_ink.accent, 7)
    pen.setDashPattern([1.6, 2.0])
    p.setPen(pen)
    p.drawLine(QPointF(29, 66), QPointF(71, 34))


def _autoroute(p: QPainter) -> None:
    _pad(p, 18, 78, 9)
    _pad(p, 82, 22, 9)
    p.setPen(_pen(_ink.accent, 7))
    path = QPainterPath(QPointF(26, 78))
    for point in (QPointF(50, 78), QPointF(50, 50), QPointF(72, 50), QPointF(72, 30)):
        path.lineTo(point)
    p.drawPath(path)


def _autoplace(p: QPainter) -> None:
    """Auto-arrange / Auto-place: neatly aligned component blocks with an accent sparkle."""
    p.drawRoundedRect(QRectF(16, 18, 28, 26), 5, 5)
    p.drawRoundedRect(QRectF(16, 56, 28, 28), 5, 5)
    p.drawRoundedRect(QRectF(56, 52, 28, 32), 5, 5)
    cx, cy, r, w = 70.0, 29.0, 17.5, 4.6
    spark = QPainterPath(QPointF(cx, cy - r))
    spark.lineTo(QPointF(cx + w, cy - w))
    spark.lineTo(QPointF(cx + r, cy))
    spark.lineTo(QPointF(cx + w, cy + w))
    spark.lineTo(QPointF(cx, cy + r))
    spark.lineTo(QPointF(cx - w, cy + w))
    spark.lineTo(QPointF(cx - r, cy))
    spark.lineTo(QPointF(cx - w, cy - w))
    spark.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(_ink.accent))
    p.drawPath(spark)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _rotate(p: QPainter) -> None:
    """Clockwise circular arrow with a crisp right-angle head."""
    p.drawArc(QRectF(20, 20, 62, 62), 40 * 16, 275 * 16)
    p.setPen(_pen(_ink.accent, STROKE))
    tip = QPointF(76, 31)
    p.drawLine(tip, QPointF(76, 15))
    p.drawLine(tip, QPointF(60, 31))


def _mirror(p: QPainter) -> None:
    """Horizontal reflection across a dashed centre axis: solid left, accent outline right."""
    p.setPen(_pen(_ink.body, 6.0))
    for y0, y1 in ((15, 27), (44, 56), (73, 85)):
        p.drawLine(QPointF(50, y0), QPointF(50, y1))

    left = QPainterPath(QPointF(37, 24))
    left.lineTo(QPointF(16, 76))
    left.lineTo(QPointF(37, 76))
    left.closeSubpath()
    p.setPen(_pen(_ink.body, STROKE))
    p.setBrush(QColor(_ink.body))
    p.drawPath(left)

    right = QPainterPath(QPointF(63, 24))
    right.lineTo(QPointF(84, 76))
    right.lineTo(QPointF(63, 76))
    right.closeSubpath()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawPath(right)


def _flip(p: QPainter) -> None:
    """The board turned over: a horizontal board slab and an accent arrow wrapping around
    its edge from the top face to the underside."""
    p.drawRoundedRect(QRectF(16, 40, 44, 14), 5, 5)
    p.setPen(_pen(_ink.accent, STROKE))
    arc = QPainterPath(QPointF(44, 20))
    arc.cubicTo(QPointF(96, 20), QPointF(96, 74), QPointF(44, 74))
    p.drawPath(arc)
    tip = QPointF(44, 74)
    p.drawLine(tip, QPointF(56, 64))
    p.drawLine(tip, QPointF(56, 84))


def _ratsnest(p: QPainter) -> None:
    """Four open pads (matching Connect) joined by crisp dashed airwires."""
    for x, y in ((24, 24), (76, 24), (24, 76), (76, 76)):
        _pad(p, x, y, 8.5)
    p.setPen(_pen(_ink.accent, 6.5))
    _dashed_segment(p, 36, 24, 64, 24, dashes=2, ratio=0.52)
    _dashed_segment(p, 36, 76, 64, 76, dashes=2, ratio=0.52)
    _dashed_segment(p, 66, 34, 34, 66, dashes=3, ratio=0.50)


def _cube(p: QPainter) -> None:
    top = [QPointF(50, 12), QPointF(86, 32), QPointF(50, 52), QPointF(14, 32)]
    path = QPainterPath(top[0])
    for point in top[1:]:
        path.lineTo(point)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(14, 32), QPointF(14, 68))
    p.drawLine(QPointF(86, 32), QPointF(86, 68))
    p.drawLine(QPointF(50, 52), QPointF(50, 88))
    p.drawLine(QPointF(14, 68), QPointF(50, 88))
    p.drawLine(QPointF(86, 68), QPointF(50, 88))


def _fit(p: QPainter) -> None:
    for x, y, dx, dy in ((16, 16, 1, 1), (84, 16, -1, 1), (16, 84, 1, -1), (84, 84, -1, -1)):
        p.drawLine(QPointF(x, y), QPointF(x + 22 * dx, y))
        p.drawLine(QPointF(x, y), QPointF(x, y + 22 * dy))
    p.drawRect(QRectF(38, 38, 24, 24))


def _delete(p: QPainter) -> None:
    p.drawLine(QPointF(16, 26), QPointF(84, 26))
    p.drawLine(QPointF(40, 26), QPointF(40, 16))
    p.drawLine(QPointF(60, 26), QPointF(60, 16))
    p.drawLine(QPointF(40, 16), QPointF(60, 16))
    path = QPainterPath(QPointF(24, 26))
    path.lineTo(QPointF(30, 88))
    path.lineTo(QPointF(70, 88))
    path.lineTo(QPointF(76, 26))
    p.drawPath(path)


def _import(p: QPainter) -> None:
    """Import into the project: an open tray with an accent arrow arriving from above."""
    _tray(p)
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawLine(QPointF(50, 16), QPointF(50, 62))
    p.drawLine(QPointF(34, 46), QPointF(50, 62))
    p.drawLine(QPointF(66, 46), QPointF(50, 62))


def _guide(p: QPainter) -> None:
    """The build guide: a numbered list."""
    p.drawRoundedRect(QRectF(18, 12, 64, 76), 6, 6)
    p.setPen(_pen(_ink.accent, 7))
    for y in (34, 52, 70):
        p.drawLine(QPointF(32, y), QPointF(68, y))


def _board(p: QPainter) -> None:
    """The board: a rectangle of substrate with a grid of holes punched through it.

    Holes and not parts, because what distinguishes this panel from the schematic is the
    perfboard itself -- the grid is the whole picture at 22 px, where a resistor is four
    grey pixels.
    """
    p.drawRoundedRect(QRectF(12, 18, 76, 64), 6, 6)
    p.setPen(_pen(_ink.accent, 6))
    for x in (30, 50, 70):
        for y in (36, 50, 64):
            p.drawEllipse(QPointF(x, y), 5, 5)


def _schematic(p: QPainter) -> None:
    """The sheet: a resistor zig-zag between two leads, which is the one symbol nobody
    mistakes for anything else at this size."""
    p.drawLine(QPointF(10, 50), QPointF(26, 50))
    path = QPainterPath(QPointF(26, 50))
    for i, y in enumerate((26, 74, 26, 74, 26, 74)):
        path.lineTo(QPointF(32 + i * 8, y))
    path.lineTo(QPointF(80, 50))
    p.drawPath(path)
    p.setPen(_pen(_ink.accent, 7))
    p.drawLine(QPointF(80, 50), QPointF(90, 50))


def _sch_add(p: QPainter) -> None:
    """Adding a part to the design: a rounded symbol box with leads and a clean accent plus."""
    p.drawRoundedRect(QRectF(22, 40, 38, 40), 6, 6)
    p.drawLine(QPointF(14, 60), QPointF(22, 60))
    p.drawLine(QPointF(60, 60), QPointF(68, 60))
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawLine(QPointF(74, 20), QPointF(74, 44))
    p.drawLine(QPointF(62, 32), QPointF(86, 32))


def _sch_place(p: QPainter) -> None:
    """The design going onto the board: a perfboard substrate with holes and a downward arrow."""
    p.drawRoundedRect(QRectF(18, 46, 64, 38), 7, 7)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(_ink.body))
    for x in (34.0, 50.0, 66.0):
        p.drawEllipse(QPointF(x, 68), 4.5, 4.5)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawLine(QPointF(50, 16), QPointF(50, 48))
    p.drawLine(QPointF(36, 34), QPointF(50, 48))
    p.drawLine(QPointF(64, 34), QPointF(50, 48))


def _float(p: QPainter) -> None:
    """A panel coming out of the window: an open frame with an arrow stepping out top-right."""
    frame = QPainterPath(QPointF(48, 24))
    frame.lineTo(QPointF(24, 24))
    frame.quadTo(QPointF(16, 24), QPointF(16, 32))
    frame.lineTo(QPointF(16, 76))
    frame.quadTo(QPointF(16, 84), QPointF(24, 84))
    frame.lineTo(QPointF(68, 84))
    frame.quadTo(QPointF(76, 84), QPointF(76, 76))
    frame.lineTo(QPointF(76, 52))
    p.drawPath(frame)
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawLine(QPointF(46, 54), QPointF(84, 16))
    head = QPainterPath(QPointF(62, 16))
    head.lineTo(QPointF(84, 16))
    head.lineTo(QPointF(84, 38))
    p.drawPath(head)


def _export(p: QPainter) -> None:
    """Export out of the project: the matching tray with an accent arrow leaving upward."""
    _tray(p)
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawLine(QPointF(50, 62), QPointF(50, 16))
    p.drawLine(QPointF(34, 32), QPointF(50, 16))
    p.drawLine(QPointF(66, 32), QPointF(50, 16))


def _label(p: QPainter) -> None:
    """A net label: the pointed flag a name is written in, on a stub of wire."""
    p.drawLine(QPointF(14, 50), QPointF(24, 50))
    flag = QPainterPath(QPointF(24, 28))
    flag.lineTo(QPointF(68, 28))
    flag.lineTo(QPointF(86, 50))
    flag.lineTo(QPointF(68, 72))
    flag.lineTo(QPointF(24, 72))
    flag.closeSubpath()
    p.drawPath(flag)
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawLine(QPointF(38, 50), QPointF(62, 50))


def _ground(p: QPainter) -> None:
    """A ground: a stem down from a pin, and three shrinking bars under it -- the glyph the
    sheet itself draws, so the button that puts one down shows what it puts down."""
    p.drawLine(QPointF(50, 14), QPointF(50, 50))
    p.drawLine(QPointF(18, 50), QPointF(82, 50))
    p.drawLine(QPointF(30, 68), QPointF(70, 68))
    p.drawLine(QPointF(42, 86), QPointF(58, 86))


def _supply(p: QPainter) -> None:
    """A supply rail: a stem up into an upward VCC rail triangle, pairing with Ground."""
    p.drawLine(QPointF(50, 84), QPointF(50, 46))
    tri = QPainterPath(QPointF(50, 16))
    tri.lineTo(QPointF(78, 46))
    tri.lineTo(QPointF(22, 46))
    tri.closeSubpath()
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawPath(tri)


def _text(p: QPainter) -> None:
    """A capital A, which is what every drawing tool marks its text tool with."""
    path = QPainterPath(QPointF(20, 84))
    path.lineTo(QPointF(50, 18))
    path.lineTo(QPointF(80, 84))
    p.drawPath(path)
    p.drawLine(QPointF(32, 60), QPointF(68, 60))


def _shape(p: QPainter) -> None:
    """A rounded square and a circle: the two shapes an annotation is made of."""
    p.drawRoundedRect(QRectF(16, 16, 44, 44), 7, 7)
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawEllipse(QPointF(64, 64), 20, 20)


def _arrow(p: QPainter) -> None:
    """The pointer: the tool that is no tool, which every editor needs a way back to."""
    path = QPainterPath(QPointF(26, 12))
    path.lineTo(QPointF(26, 82))
    path.lineTo(QPointF(44, 64))
    path.lineTo(QPointF(56, 90))
    path.lineTo(QPointF(68, 84))
    path.lineTo(QPointF(56, 58))
    path.lineTo(QPointF(80, 54))
    path.closeSubpath()
    p.drawPath(path)


def _measure(p: QPainter) -> None:
    """A ruler laid across the box, with its ticks: Measure Distance."""
    p.save()
    p.translate(50, 50)
    p.rotate(-45)
    p.drawRoundedRect(QRectF(-42, -14, 84, 28), 5, 5)
    for x, tall in ((-26, False), (-12, True), (2, False), (16, True), (30, False)):
        p.drawLine(QPointF(x, -14), QPointF(x, -2 if tall else -6))
    p.restore()


def _show(p: QPainter) -> None:
    """Three stacked layers: what is drawn on the board, layer by layer."""
    top = QPainterPath(QPointF(50, 16))
    top.lineTo(QPointF(84, 33))
    top.lineTo(QPointF(50, 50))
    top.lineTo(QPointF(16, 33))
    top.closeSubpath()
    p.drawPath(top)
    mid = QPainterPath(QPointF(16, 50))
    mid.lineTo(QPointF(50, 67))
    mid.lineTo(QPointF(84, 50))
    p.drawPath(mid)
    bot = QPainterPath(QPointF(16, 67))
    bot.lineTo(QPointF(50, 84))
    bot.lineTo(QPointF(84, 67))
    p.drawPath(bot)


def _zoom(p: QPainter, inward: bool) -> None:
    p.drawEllipse(QPointF(42, 42), 26, 26)
    p.drawLine(QPointF(61, 61), QPointF(86, 86))
    p.drawLine(QPointF(30, 42), QPointF(54, 42))
    if inward:
        p.drawLine(QPointF(42, 30), QPointF(42, 54))


def _zoom_in(p: QPainter) -> None:
    _zoom(p, True)


def _zoom_out(p: QPainter) -> None:
    _zoom(p, False)


def _cut_strip(p: QPainter) -> None:
    """A copper strip broken at a hole: Cut Strip."""
    p.drawLine(QPointF(10, 50), QPointF(34, 50))
    p.drawLine(QPointF(66, 50), QPointF(90, 50))
    p.drawEllipse(QPointF(50, 50), 12, 12)
    p.drawLine(QPointF(38, 30), QPointF(62, 70))


def _lock(p: QPainter) -> None:
    """A padlock: Toggle Lock."""
    p.drawRoundedRect(QRectF(22, 46, 56, 40), 6, 6)
    p.drawArc(QRectF(32, 16, 36, 56), 0, 180 * 16)
    p.drawLine(QPointF(32, 44), QPointF(32, 46))
    p.drawLine(QPointF(68, 44), QPointF(68, 46))


def _more(p: QPainter) -> None:
    """Three dots: the rest of what a right-click offers."""
    p.save()
    p.setBrush(p.pen().color())
    for x in (24, 50, 76):
        p.drawEllipse(QPointF(x, 50), 5, 5)
    p.restore()


def _search(p: QPainter) -> None:
    """A magnifier: find a command by its name."""
    p.drawEllipse(QPointF(44, 44), 26, 26)
    p.drawLine(QPointF(63, 63), QPointF(86, 86))


def _settings(p: QPainter) -> None:
    """A gear: the window's own preferences (Settings, Ctrl+,)."""
    path = QPainterPath()
    for tooth in range(8):
        middle = tooth * math.tau / 8
        for angle, radius in ((-0.30, 31.0), (-0.17, 42.0), (0.17, 42.0), (0.30, 31.0)):
            point = QPointF(50 + radius * math.cos(middle + angle), 50 + radius * math.sin(middle + angle))
            if tooth == 0 and angle < -0.2:
                path.moveTo(point)
            else:
                path.lineTo(point)
    path.closeSubpath()
    p.drawPath(path)
    p.drawEllipse(QPointF(50, 50), 12, 12)


def _next_step(p: QPainter) -> None:
    """A step forward to a bar: the next step not done yet."""
    path = QPainterPath(QPointF(24, 20))
    path.lineTo(QPointF(64, 50))
    path.lineTo(QPointF(24, 80))
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(78, 20), QPointF(78, 80))


def _clear(p: QPainter) -> None:
    """A circle with a cross: clears progress ticks and dismisses canvas hints."""
    p.drawEllipse(QPointF(50, 50), 34, 34)
    p.setPen(_pen(_ink.accent, STROKE))
    p.drawLine(QPointF(37, 37), QPointF(63, 63))
    p.drawLine(QPointF(63, 37), QPointF(37, 63))


def _exploded(p: QPainter) -> None:
    """An isometric component layer lifted off the board with accent lift guides."""
    board = QPainterPath(QPointF(50, 62))
    board.lineTo(QPointF(84, 73))
    board.lineTo(QPointF(50, 84))
    board.lineTo(QPointF(16, 73))
    board.closeSubpath()
    p.drawPath(board)
    part = QPainterPath(QPointF(50, 16))
    part.lineTo(QPointF(76, 26))
    part.lineTo(QPointF(50, 36))
    part.lineTo(QPointF(24, 26))
    part.closeSubpath()
    p.drawPath(part)
    p.setPen(_pen(_ink.accent, 6.5))
    p.drawLine(QPointF(28, 43), QPointF(28, 56))
    p.drawLine(QPointF(72, 43), QPointF(72, 56))


def _camera(p: QPainter) -> None:
    """A camera: put the 3D camera back where it starts."""
    p.drawRoundedRect(QRectF(14, 32, 72, 50), 8, 8)
    p.drawRoundedRect(QRectF(36, 20, 28, 12), 3, 3)
    p.drawEllipse(QPointF(50, 57), 14, 14)


def _home(p: QPainter) -> None:
    """A house: Home, the page with the boards and the examples on it."""
    roof = QPainterPath(QPointF(14, 50))
    roof.lineTo(QPointF(50, 18))
    roof.lineTo(QPointF(86, 50))
    p.drawPath(roof)
    walls = QPainterPath(QPointF(26, 40))
    walls.lineTo(QPointF(26, 84))
    walls.lineTo(QPointF(74, 84))
    walls.lineTo(QPointF(74, 40))
    p.drawPath(walls)
    door = QPainterPath(QPointF(42, 84))
    door.lineTo(QPointF(42, 62))
    door.lineTo(QPointF(58, 62))
    door.lineTo(QPointF(58, 84))
    p.drawPath(door)


def _menu(p: QPainter) -> None:
    """Three lines: the menus, all of them, behind one button in the header."""
    for y in (28, 50, 72):
        p.drawLine(QPointF(18, y), QPointF(82, y))


def _new_circuit(p: QPainter) -> None:
    """A sheet with a plus at its corner: a new circuit, drawn on the sheet first."""
    sheet = QPainterPath(QPointF(56, 84))
    sheet.lineTo(QPointF(22, 84))
    sheet.quadTo(QPointF(16, 84), QPointF(16, 78))
    sheet.lineTo(QPointF(16, 18))
    sheet.quadTo(QPointF(16, 12), QPointF(22, 12))
    sheet.lineTo(QPointF(64, 12))
    sheet.quadTo(QPointF(70, 12), QPointF(70, 18))
    sheet.lineTo(QPointF(70, 50))
    p.drawPath(sheet)
    p.setPen(_pen(_ink.accent, 7))
    p.drawLine(QPointF(72, 60), QPointF(72, 88))
    p.drawLine(QPointF(58, 74), QPointF(86, 74))


def _open(p: QPainter) -> None:
    """A folder: open a board or a project from disk."""
    folder = QPainterPath(QPointF(12, 78))
    folder.lineTo(QPointF(12, 26))
    folder.quadTo(QPointF(12, 22), QPointF(16, 22))
    folder.lineTo(QPointF(38, 22))
    folder.lineTo(QPointF(46, 32))
    folder.lineTo(QPointF(80, 32))
    folder.quadTo(QPointF(84, 32), QPointF(84, 36))
    folder.lineTo(QPointF(84, 44))
    p.drawPath(folder)
    front = QPainterPath(QPointF(12, 78))
    front.lineTo(QPointF(24, 46))
    front.lineTo(QPointF(92, 46))
    front.lineTo(QPointF(80, 78))
    front.closeSubpath()
    p.drawPath(front)


def _tour(p: QPainter) -> None:
    """A play mark in a ring: the tour, a board walked through step by step."""
    p.drawEllipse(QPointF(50, 50), 37, 37)
    play = QPainterPath(QPointF(42, 34))
    play.lineTo(QPointF(66, 50))
    play.lineTo(QPointF(42, 66))
    play.closeSubpath()
    p.setPen(_pen(_ink.accent, 7))
    p.drawPath(play)


def _document(p: QPainter) -> None:
    """A page with its corner turned down: what the File menu is about."""
    page = QPainterPath(QPointF(22, 12))
    page.lineTo(QPointF(58, 12))
    page.lineTo(QPointF(80, 34))
    page.lineTo(QPointF(80, 88))
    page.lineTo(QPointF(22, 88))
    page.closeSubpath()
    p.drawPath(page)
    p.setPen(_pen(_ink.accent, 7))
    p.drawPolyline([QPointF(58, 14), QPointF(58, 34), QPointF(78, 34)])


def _pencil(p: QPainter) -> None:
    """A pencil: what the Edit menu does."""
    body = QPainterPath(QPointF(14, 86))
    body.lineTo(QPointF(20, 62))
    body.lineTo(QPointF(66, 16))
    body.lineTo(QPointF(84, 34))
    body.lineTo(QPointF(38, 80))
    body.closeSubpath()
    p.drawPath(body)
    p.setPen(_pen(_ink.accent, 7))
    p.drawLine(QPointF(54, 28), QPointF(72, 46))


def _help(p: QPainter) -> None:
    """A question mark in a ring."""
    p.drawEllipse(QPointF(50, 50), 37, 37)
    p.setPen(_pen(_ink.accent, 7))
    hook = QPainterPath(QPointF(39, 41))
    hook.cubicTo(QPointF(39, 25), QPointF(62, 25), QPointF(62, 41))
    hook.cubicTo(QPointF(62, 50), QPointF(50, 49), QPointF(50, 59))
    p.drawPath(hook)
    p.drawPoint(QPointF(50, 71))


def _sun(p: QPainter) -> None:
    """A sun: the light theme. A disc and eight short rays, the rays in the accent."""
    p.drawEllipse(QPointF(50, 50), 17, 17)
    p.setPen(_pen(_ink.accent, 7))
    for step in range(8):
        angle = step * math.pi / 4
        dx, dy = math.cos(angle), math.sin(angle)
        p.drawLine(QPointF(50 + 29 * dx, 50 + 29 * dy), QPointF(50 + 39 * dx, 50 + 39 * dy))


def _moon(p: QPainter) -> None:
    """A crescent moon: the dark theme. One circle with a second taken out of it."""
    disc = QPainterPath()
    disc.addEllipse(QPointF(48, 52), 34, 34)
    bite = QPainterPath()
    bite.addEllipse(QPointF(68, 34), 28, 28)
    p.drawPath(disc.subtracted(bite))


#: Name -> drawing. The names are what the toolbar and the menus ask for.
def _history(p: QPainter) -> None:
    p.setPen(_pen(_ink.body))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(18, 18, 64, 64), 40 * 16, 285 * 16)
    p.drawLine(QPointF(22, 22), QPointF(20, 42))
    p.drawLine(QPointF(20, 42), QPointF(40, 38))
    p.setPen(_pen(_ink.accent))
    p.drawLine(QPointF(50, 34), QPointF(50, 52))
    p.drawLine(QPointF(50, 52), QPointF(65, 60))


def _xray(p: QPainter) -> None:
    p.setPen(_pen(_ink.body))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(18, 22, 64, 56), 8, 8)
    p.setPen(_pen(_ink.accent))
    _dashed_segment(p, 30, 50, 70, 50, dashes=3)
    p.drawEllipse(QPointF(30, 50), 6, 6)
    p.drawEllipse(QPointF(70, 50), 6, 6)


def _spotlight(p: QPainter) -> None:
    p.setPen(_pen(_ink.accent))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(50, 50), 26, 26)
    p.setPen(_pen(_ink.body))
    p.drawLine(QPointF(50, 12), QPointF(50, 22))
    p.drawLine(QPointF(50, 78), QPointF(50, 88))
    p.drawLine(QPointF(12, 50), QPointF(22, 50))
    p.drawLine(QPointF(78, 50), QPointF(88, 50))
    p.setBrush(QColor(_ink.accent))
    p.drawEllipse(QPointF(50, 50), 7, 7)


def _blocks(p: QPainter) -> None:
    p.setPen(_pen(_ink.body))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(16, 16, 30, 30), 6, 6)
    p.drawRoundedRect(QRectF(16, 54, 30, 30), 6, 6)
    p.drawRoundedRect(QRectF(54, 54, 30, 30), 6, 6)
    p.setPen(_pen(_ink.accent))
    p.drawRoundedRect(QRectF(54, 16, 30, 30), 6, 6)


def _analytics(p: QPainter) -> None:
    p.setPen(_pen(_ink.body))
    p.drawLine(QPointF(16, 82), QPointF(84, 82))
    p.drawLine(QPointF(28, 82), QPointF(28, 54))
    p.drawLine(QPointF(72, 82), QPointF(72, 40))
    p.setPen(_pen(_ink.accent))
    p.drawLine(QPointF(50, 82), QPointF(50, 22))


def _simulate(p: QPainter) -> None:
    """A scope's screen with a square wave across it."""
    p.setPen(_pen(_ink.body))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(14, 20, 72, 60), 8, 8)
    p.setPen(_pen(_ink.accent))
    p.drawPolyline(
        QPolygonF([QPointF(x, y) for x, y in (
            (26, 62), (38, 62), (38, 38), (52, 38), (52, 62), (64, 62), (64, 38), (74, 38),
        )])
    )


def _star(p: QPainter) -> None:
    p.setPen(_pen(_ink.accent))
    p.setBrush(Qt.BrushStyle.NoBrush)
    pts: list[QPointF] = []
    for i in range(10):
        ang = math.radians(-90 + i * 36)
        r = 34.0 if i % 2 == 0 else 15.0
        pts.append(QPointF(50 + r * math.cos(ang), 52 + r * math.sin(ang)))
    path = QPainterPath(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    path.closeSubpath()
    p.drawPath(path)


def _split_view(p: QPainter) -> None:
    """Side-by-side 2D board and 3D cube viewports."""
    p.setPen(_pen(_ink.body))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(12, 18, 76, 64), 8, 8)
    p.drawLine(QPointF(50, 18), QPointF(50, 82))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(_ink.body))
    for cx in (25, 37):
        for cy in (41, 59):
            p.drawEllipse(QPointF(cx, cy), 4.2, 4.2)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(_ink.accent, 6.2))
    cube = QPainterPath(QPointF(69, 36))
    cube.lineTo(QPointF(80, 43))
    cube.lineTo(QPointF(80, 57))
    cube.lineTo(QPointF(69, 64))
    cube.lineTo(QPointF(58, 57))
    cube.lineTo(QPointF(58, 43))
    cube.closeSubpath()
    p.drawPath(cube)
    p.drawLine(QPointF(69, 50), QPointF(69, 64))
    p.drawLine(QPointF(69, 50), QPointF(80, 43))
    p.drawLine(QPointF(69, 50), QPointF(58, 43))


def _ceiling(p: QPainter) -> None:
    p.setPen(_pen(_ink.accent))
    p.drawLine(QPointF(16, 26), QPointF(84, 26))
    p.setPen(_pen(_ink.body))
    p.drawLine(QPointF(50, 34), QPointF(50, 74))
    p.drawLine(QPointF(38, 46), QPointF(50, 34))
    p.drawLine(QPointF(62, 46), QPointF(50, 34))
    p.drawLine(QPointF(22, 80), QPointF(78, 80))


DRAWINGS: dict[str, Callable[[QPainter], None]] = {
    "save": _save,
    "undo": _undo,
    "redo": _redo,
    "import": _import,
    "guide": _guide,
    "solder-trace": _solder_trace,
    "solder-trace-wired": _solder_trace_wired,
    "bare-wire": _bare_wire,
    "insulated-wire": _insulated_wire,
    "top-jumper": _top_jumper,
    "new-net": _new_net,
    "connect": _connect,
    "autoroute": _autoroute,
    "autoplace": _autoplace,
    "rotate": _rotate,
    "mirror": _mirror,
    "flip": _flip,
    "ratsnest": _ratsnest,
    "3d": _cube,
    "board": _board,
    "schematic": _schematic,
    "sch-add": _sch_add,
    "sch-place": _sch_place,
    "float": _float,
    "export": _export,
    "label": _label,
    "ground": _ground,
    "supply": _supply,
    "text": _text,
    "shape": _shape,
    "arrow": _arrow,
    "fit": _fit,
    "delete": _delete,
    "menu": _menu,
    "home": _home,
    "next-step": _next_step,
    "clear": _clear,
    "exploded": _exploded,
    "camera": _camera,
    "search": _search,
    "settings": _settings,
    "measure": _measure,
    "cut-strip": _cut_strip,
    "lock": _lock,
    "more": _more,
    "show": _show,
    "zoom-in": _zoom_in,
    "zoom-out": _zoom_out,
    "new-circuit": _new_circuit,
    "open": _open,
    "tour": _tour,
    "document": _document,
    "pencil": _pencil,
    "help": _help,
    "sun": _sun,
    "moon": _moon,
    "history": _history,
    "xray": _xray,
    "spotlight": _spotlight,
    "blocks": _blocks,
    "analytics": _analytics,
    "simulate": _simulate,
    "star": _star,
    "ceiling": _ceiling,
    "split-view": _split_view,
}


def _picture(draw: Callable[[QPainter], None], lines: str, accent: str) -> QPixmap:
    """One drawing in one pair of inks."""
    _ink.body, _ink.accent = lines, accent
    scale = 2  # Drawn at 2x and told so, which is what keeps it sharp on a hidpi screen.
    pixmap = QPixmap(SIZE * scale, SIZE * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(SIZE * scale / BOX, SIZE * scale / BOX)
    painter.setPen(_pen(lines))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    draw(painter)
    painter.end()
    pixmap.setDevicePixelRatio(float(scale))
    return pixmap


class _ThemedIconEngine(QIconEngine):
    """Paints a named icon from ``theme.ACTIVE`` so live theme switches recolour every
    action, button and menu without rebuilding them."""

    def __init__(
        self, name: str, draw: Callable[[QPainter], None], *, on_accent: bool = False
    ) -> None:
        super().__init__()
        self._name = name
        self._draw = draw
        self._on_accent = on_accent

    def _base(self, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        tokens = theme.ACTIVE
        norm_mode, norm_state, lines, accent = _state_inks(tokens, mode, state)
        if self._on_accent and norm_mode != QIcon.Mode.Disabled:
            lines = accent = tokens.text_on_accent
        name = f"{self._name}@accent" if self._on_accent else self._name
        key = (tokens.name, name, norm_mode, norm_state)
        cached = _pixmap_cache.get(key)
        if cached is not None:
            return cached
        built = _picture(self._draw, lines, accent)
        _pixmap_cache[key] = built
        return built

    def actualSize(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QSize:
        return size.boundedTo(QSize(SIZE, SIZE))

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        base = self._base(mode, state)
        if size.isEmpty() or (size.width() >= SIZE and size.height() >= SIZE):
            return base
        scale = base.devicePixelRatio()
        scaled = base.scaled(
            QSize(max(1, round(size.width() * scale)), max(1, round(size.height() * scale))),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(scale)
        return scaled

    def scaledPixmap(
        self, size: QSize, mode: QIcon.Mode, state: QIcon.State, scale: float
    ) -> QPixmap:
        return self.pixmap(size, mode, state)

    def paint(
        self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State
    ) -> None:
        painter.drawPixmap(rect, self._base(mode, state))

    def clone(self) -> QIconEngine:
        return _ThemedIconEngine(self._name, self._draw, on_accent=self._on_accent)


def icon(name: str, *, on_accent: bool = False) -> QIcon:
    """The named icon, backed by a live theme engine and cached per name; in the one ink of
    the words beside it on a button filled with the accent (``on_accent``).

    An unknown name gives an empty icon rather than raising: a missing picture is a
    cosmetic fault, and taking the window down over one would not be.
    """
    key = f"{name}@accent" if on_accent else name
    cached = _cache.get(key)
    if cached is not None:
        return cached

    draw = DRAWINGS.get(name)
    if draw is None:
        return QIcon()

    built = QIcon(_ThemedIconEngine(name, draw, on_accent=on_accent))
    _cache[key] = built
    return built


# ---------------------------------------------------------------------------
# Part pictures
# ---------------------------------------------------------------------------
#
# The library listed sixty-one parts as sixty-one lines of grey text, which is a poor way
# to answer the question people actually bring to it: "which of these is the fat blue one
# with a stripe". So each row now carries a small picture of the part.
#
# THE COLOURS ARE NOT DECORATION AND THEY ARE NOT CHOSEN HERE. Every one comes from
# ``bodies.style_for`` -- the same fill, edge and accent the 2D board and the 3D view draw
# that part with. An electrolytic is the same dark blue in the library, on the board and in
# the render, so picking one from the list and finding it on the board is recognition
# rather than reading. A second palette would drift the first time either was touched.
#
# The VIEW is per archetype, and deliberately not the board's top-down one: a resistor is
# recognised side-on by its bands, a DIP from above by its notch. These are pictures of
# parts as they sit in a drawer, because that is the question this list answers -- the
# board next to it is what shows the footprint.


#: Icon size for a tree row: the picture on its tile. Smaller than the toolbar's, which
#: is a button.
PART_SIZE = 28
#: The picture itself, inside the tile.
PICTURE_SIZE = 22
#: The tile's corner.
TILE_RADIUS = 7

#: Tinned component lead. Matches ``view2d.LEAD``, kept local so the icons do not drag in
#: the whole 2D scene module to draw a wire.
LEAD = "#c2c8d0"
_LEAD_EDGE = "#636e7c"
_LEAD_CORE = "#dde4ee"
_GOLD_EDGE = "#8f5d06"
_GOLD_FILL = "#eab308"
_GOLD_HI = "#fef08a"

_part_cache: dict[str, QIcon] = {}
_part_pixmap_cache: dict[str, QPixmap] = {}


def _fill(p: QPainter, style: Any, colour: str | None = None) -> None:
    p.setBrush(QColor(colour or style.fill))
    p.setPen(_pen(style.edge, 4.5))


def _body_grad(rect: QRectF, fill: str, *, horizontal: bool = False) -> QLinearGradient:
    """Clean 3-stop directional gradient derived from ``fill``."""
    base = QColor(fill)
    grad = QLinearGradient(
        rect.left(), rect.top(), rect.right() if horizontal else rect.left(),
        rect.top() if horizontal else rect.bottom(),
    )
    grad.setColorAt(0.0, base.lighter(118))
    grad.setColorAt(0.45, base)
    grad.setColorAt(1.0, base.darker(118))
    return grad


def _metal_grad(rect: QRectF, *, horizontal: bool = True) -> QLinearGradient:
    """Brushed aluminium / steel gradient matching the 2D board artwork."""
    grad = QLinearGradient(
        rect.left(), rect.top(), rect.right() if horizontal else rect.left(),
        rect.top() if horizontal else rect.bottom(),
    )
    grad.setColorAt(0.0, QColor("#eef3f8"))
    grad.setColorAt(0.32, QColor("#cbd4df"))
    grad.setColorAt(0.68, QColor("#9aa5b4"))
    grad.setColorAt(1.0, QColor("#6e7989"))
    return grad


def _metal_lead(
    p: QPainter, x0: float, y0: float, x1: float, y1: float, width: float = 6.5
) -> None:
    """Two-pass gleaming tinned metallic lead."""
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(_LEAD_EDGE, width + 2.4))
    p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
    p.setPen(_pen(_LEAD_CORE, max(2.2, width - 0.8)))
    p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
    p.setPen(_pen("#f8fafc", max(1.0, width * 0.28)))
    dx, dy = x1 - x0, y1 - y0
    if abs(dx) >= abs(dy):
        p.drawLine(QPointF(x0, y0 - width * 0.16), QPointF(x1, y1 - width * 0.16))
    else:
        p.drawLine(QPointF(x0 - width * 0.16, y0), QPointF(x1 - width * 0.16, y1))


def _gold_pin(
    p: QPainter, x: float, y0: float, y1: float, width: float = 7.0
) -> None:
    """Beveled gold header pin with specular edge highlight."""
    rect = QRectF(x - width / 2, min(y0, y1), width, abs(y1 - y0))
    grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.top())
    grad.setColorAt(0.0, QColor(_GOLD_HI))
    grad.setColorAt(0.45, QColor(_GOLD_FILL))
    grad.setColorAt(1.0, QColor(_GOLD_EDGE))
    p.setPen(_pen(_GOLD_EDGE, 2.0))
    p.setBrush(grad)
    p.drawRoundedRect(rect, 1.5, 1.5)


def _leads(p: QPainter, xs: tuple[float, ...], top: float, bottom: float) -> None:
    for x in xs:
        _metal_lead(p, x, top, x, bottom, width=5.8)


def _gold_ring_pad(p: QPainter, cx: float, cy: float, r: float = 5.0) -> None:
    """Miniature gold-ringed PCB through-hole pad."""
    p.setPen(_pen(_GOLD_EDGE, 1.6))
    p.setBrush(QColor(_GOLD_FILL))
    p.drawEllipse(QPointF(cx, cy), r, r)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#14171d"))
    p.drawEllipse(QPointF(cx, cy), r * 0.42, r * 0.42)


def _resistor_peanut_path(rect: QRectF) -> QPainterPath:
    """Sculpted axial resistor dumbbell silhouette inside ``rect``."""
    left, right, top, bottom = rect.left(), rect.right(), rect.top(), rect.bottom()
    mid_y = rect.center().y()
    bulb_w = rect.width() * 0.25
    waist = rect.height() * 0.14
    path = QPainterPath(QPointF(left + bulb_w, top + waist))
    path.cubicTo(QPointF(left + bulb_w * 0.55, top), QPointF(left, top), QPointF(left, mid_y))
    path.cubicTo(QPointF(left, bottom), QPointF(left + bulb_w * 0.55, bottom), QPointF(left + bulb_w, bottom - waist))
    path.lineTo(QPointF(right - bulb_w, bottom - waist))
    path.cubicTo(QPointF(right - bulb_w * 0.55, bottom), QPointF(right, bottom), QPointF(right, mid_y))
    path.cubicTo(QPointF(right, top), QPointF(right - bulb_w * 0.55, top), QPointF(right - bulb_w, top + waist))
    path.closeSubpath()
    return path


def _axial(p: QPainter, style: Any, polarized: bool) -> None:
    """A sculpted peanut resistor side-on -- or, polarized, a glossy DO-41 diode."""
    _metal_lead(p, 4, 50, 26, 50, width=6.2)
    _metal_lead(p, 74, 50, 96, 50, width=6.2)
    body = QRectF(21, 30, 58, 40)
    if polarized:
        # Glossy black DO-41 diode capsule with silver cathode band.
        grad = QLinearGradient(body.left(), body.top(), body.left(), body.bottom())
        grad.setColorAt(0.0, QColor("#4d5564"))
        grad.setColorAt(0.28, QColor("#242832"))
        grad.setColorAt(0.75, QColor("#12151b"))
        grad.setColorAt(1.0, QColor("#090b0f"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(body, 11, 11)
        band = QRectF(62, body.top() + 0.5, 9.5, body.height() - 1.0)
        b_grad = QLinearGradient(band.left(), band.top(), band.left(), band.bottom())
        b_grad.setColorAt(0.0, QColor("#f5f8fc"))
        b_grad.setColorAt(0.35, QColor(style.accent))
        b_grad.setColorAt(1.0, QColor("#6e7989"))
        p.setBrush(b_grad)
        p.drawRect(band)
        p.setPen(_pen("#f8fafc", 3.0))
        p.drawLine(QPointF(29, 38), QPointF(58, 38))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(style.edge, 3.2))
        p.drawRoundedRect(body, 11, 11)
        return

    path = _resistor_peanut_path(body)
    p.save()
    p.setClipPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    base = QColor(style.fill)
    cyl = QLinearGradient(body.left(), body.top(), body.left(), body.bottom())
    cyl.setColorAt(0.0, base.lighter(128))
    cyl.setColorAt(0.35, base)
    cyl.setColorAt(0.78, base.darker(118))
    cyl.setColorAt(1.0, base.darker(142))
    p.fillPath(path, cyl)
    for x, bw, colour in (
        (33.5, 6.0, "#6b4423"),
        (43.5, 6.0, "#c8372d"),
        (53.5, 6.0, style.accent),
        (64.5, 5.0, "#d4af37"),
    ):
        band_col = QColor(colour)
        bg = QLinearGradient(x, body.top(), x, body.bottom())
        bg.setColorAt(0.0, band_col.lighter(130))
        bg.setColorAt(0.4, band_col)
        bg.setColorAt(1.0, band_col.darker(138))
        p.setBrush(bg)
        p.drawRect(QRectF(x, body.top() - 1, bw, body.height() + 2))
    # Glossy cylindrical top highlight.
    p.setBrush(QColor(255, 255, 255, 72))
    p.drawRoundedRect(QRectF(27, 36, 46, 5.5), 2.5, 2.5)
    p.restore()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(style.edge, 3.2))
    p.drawPath(path)


def _axial_upright(p: QPainter, style: Any, polarized: bool) -> None:
    """An upright resistor or diode with bent top hairpin metallic lead."""
    # Bent top hairpin lead.
    hairpin = QPainterPath(QPointF(38, 22))
    hairpin.lineTo(QPointF(38, 12))
    hairpin.arcTo(QRectF(38, 4, 28, 16), 180, -180)
    hairpin.lineTo(QPointF(66, 94))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(_LEAD_EDGE, 8.2))
    p.drawPath(hairpin)
    p.setPen(_pen(_LEAD_CORE, 5.0))
    p.drawPath(hairpin)
    _metal_lead(p, 38, 76, 38, 94, width=5.6)

    body = QRectF(22, 18, 32, 62)
    if polarized:
        grad = QLinearGradient(body.left(), body.top(), body.right(), body.top())
        grad.setColorAt(0.0, QColor("#4d5564"))
        grad.setColorAt(0.32, QColor("#242832"))
        grad.setColorAt(1.0, QColor("#0c0e13"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(body, 9, 9)
        band = QRectF(body.left() + 0.5, 27, body.width() - 1.0, 9.5)
        b_grad = QLinearGradient(band.left(), band.top(), band.right(), band.top())
        b_grad.setColorAt(0.0, QColor("#f5f8fc"))
        b_grad.setColorAt(0.35, QColor(style.accent))
        b_grad.setColorAt(1.0, QColor("#6e7989"))
        p.setBrush(b_grad)
        p.drawRect(band)
        p.setPen(_pen("#f8fafc", 2.8))
        p.drawLine(QPointF(30, 41), QPointF(30, 72))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(style.edge, 3.2))
        p.drawRoundedRect(body, 9, 9)
        return

    # Rotate coordinate frame to reuse sculpted peanut silhouette vertically.
    p.save()
    p.translate(body.center())
    p.rotate(90)
    h_rect = QRectF(-body.height() / 2, -body.width() / 2, body.height(), body.width())
    path = _resistor_peanut_path(h_rect)
    p.setClipPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    base = QColor(style.fill)
    cyl = QLinearGradient(h_rect.left(), h_rect.top(), h_rect.left(), h_rect.bottom())
    cyl.setColorAt(0.0, base.lighter(128))
    cyl.setColorAt(0.38, base)
    cyl.setColorAt(1.0, base.darker(135))
    p.fillPath(path, cyl)
    for x, bw, colour in (
        (-16.0, 5.8, "#6b4423"),
        (-6.0, 5.8, "#c8372d"),
        (4.0, 5.8, style.accent),
        (15.0, 5.0, "#d4af37"),
    ):
        band_col = QColor(colour)
        bg = QLinearGradient(x, h_rect.top(), x, h_rect.bottom())
        bg.setColorAt(0.0, band_col.lighter(128))
        bg.setColorAt(0.4, band_col)
        bg.setColorAt(1.0, band_col.darker(135))
        p.setBrush(bg)
        p.drawRect(QRectF(x, h_rect.top() - 1, bw, h_rect.height() + 2))
    p.setBrush(QColor(255, 255, 255, 68))
    p.drawRoundedRect(QRectF(-22, -10.5, 44, 4.5), 2.0, 2.0)
    p.restore()

    p.save()
    p.translate(body.center())
    p.rotate(90)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(style.edge, 3.2))
    p.drawPath(_resistor_peanut_path(h_rect))
    p.restore()


def _electrolytic(p: QPainter, style: Any) -> None:
    """Cylindrical radial electrolytic capacitor with exact ``style.fill`` centre band."""
    # Unequal metallic leads (anode longer).
    _metal_lead(p, 40, 72, 40, 96, width=5.8)
    _metal_lead(p, 60, 72, 60, 88, width=5.8)

    body = QRectF(24, 18, 52, 56)
    body_path = QPainterPath()
    body_path.addRoundedRect(body, 7, 7)

    # Solid exact style.fill across the core so colour-parity tests see >150 exact pixels.
    p.save()
    p.setClipPath(body_path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(style.fill))
    p.drawRect(body)
    # Narrow specular highlight strip on the far left only (leaves x=35..57 untouched).
    p.setBrush(QColor(255, 255, 255, 36))
    p.drawRect(QRectF(25, 18, 9, 56))
    # Crisp silver cathode polarity stripe down the right side with '-' bars.
    stripe = QRectF(57, 18, 12, 56)
    sg = QLinearGradient(stripe.left(), stripe.top(), stripe.right(), stripe.top())
    sg.setColorAt(0.0, QColor(style.accent).lighter(115))
    sg.setColorAt(0.5, QColor(style.accent))
    sg.setColorAt(1.0, QColor(style.accent).darker(120))
    p.setBrush(sg)
    p.drawRect(stripe)
    p.setBrush(QColor(style.edge))
    for my in (30, 50):
        p.drawRoundedRect(QRectF(59.8, my, 6.4, 10), 1.6, 1.6)
    # Narrow shade strip on far right edge.
    p.setBrush(QColor(0, 0, 0, 48))
    p.drawRect(QRectF(69, 18, 8, 56))
    p.restore()

    # Brushed aluminium top cap & crimped rim.
    cap_rim = QRectF(24, 10, 52, 12)
    p.setPen(_pen("#6b7686", 2.4))
    p.setBrush(_metal_grad(cap_rim, horizontal=True))
    p.drawRoundedRect(cap_rim, 5.5, 5.5)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(style.edge, 3.2))
    p.drawPath(body_path)


def _disc(p: QPainter, style: Any) -> None:
    """Smooth ceramic disc capacitor with spherical lens shading."""
    _metal_lead(p, 38, 66, 38, 95, width=5.6)
    _metal_lead(p, 62, 66, 62, 95, width=5.6)
    base = QColor(style.fill)
    # Little dipped ceramic skirts around top of legs.
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(base.darker(118))
    p.drawRoundedRect(QRectF(33.5, 62, 9, 10), 3, 3)
    p.drawRoundedRect(QRectF(57.5, 62, 9, 10), 3, 3)

    cx, cy, r = 50.0, 42.0, 30.0
    grad = QRadialGradient(QPointF(cx - 10, cy - 11), r * 1.45)
    grad.setColorAt(0.0, base.lighter(142))
    grad.setColorAt(0.45, base)
    grad.setColorAt(0.85, base.darker(118))
    grad.setColorAt(1.0, base.darker(135))
    p.setBrush(grad)
    p.setPen(_pen(style.edge, 3.2))
    p.drawEllipse(QPointF(cx, cy), r, r)
    # Delicate upper-left specular crescent.
    p.setPen(_pen("#fff7ed", 3.4))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(cx - 21, cy - 21, 42, 42), 115 * 16, 48 * 16)


def _box_film(p: QPainter, style: Any) -> None:
    """Beveled polypropylene box film capacitor."""
    _metal_lead(p, 34, 72, 34, 95, width=5.8)
    _metal_lead(p, 66, 72, 66, 95, width=5.8)
    box = QRectF(18, 16, 64, 56)
    p.setBrush(_body_grad(box, style.fill))
    p.setPen(_pen(style.edge, 3.4))
    p.drawRoundedRect(box, 6, 6)
    # Subtle top bevel highlight.
    p.setPen(QPen(QColor(255, 255, 255, 85), 2.8))
    p.drawLine(QPointF(24, 22), QPointF(76, 22))
    # Clean marking bar.
    p.setPen(_pen(style.accent, 4.8))
    p.drawLine(QPointF(30, 38), QPointF(70, 38))
    p.setPen(QPen(QColor(style.accent).lighter(115), 2.6))
    p.drawLine(QPointF(36, 51), QPointF(64, 51))


def _dip(p: QPainter, style: Any) -> None:
    """Top-down DIP IC with tapered metallic legs, two-tier chamfered body and notch."""
    for y in (24, 41, 59, 76):
        # Tapered metallic shoulder legs.
        p.setPen(_pen(_LEAD_EDGE, 2.0))
        p.setBrush(QColor(_LEAD_CORE))
        p.drawRoundedRect(QRectF(10, y - 4.0, 16, 8.0), 2, 2)
        p.drawRoundedRect(QRectF(74, y - 4.0, 16, 8.0), 2, 2)
    outer = QRectF(23, 12, 54, 76)
    p.setBrush(_body_grad(outer, style.fill))
    p.setPen(_pen(style.edge, 3.2))
    p.drawRoundedRect(outer, 4, 4)
    # Inner stepped top face.
    inner = outer.adjusted(4.5, 4.5, -4.5, -4.5)
    top_col = QColor(style.fill).lighter(124)
    p.setBrush(top_col)
    p.setPen(QPen(QColor(255, 255, 255, 36), 1.6))
    p.drawRoundedRect(inner, 2.5, 2.5)
    # Recessed semicircular pin-1 notch.
    p.setBrush(QColor("#111318"))
    p.setPen(_pen(style.edge, 2.2))
    p.drawChord(QRectF(40, 5, 20, 18), 180 * 16, 180 * 16)
    # Pin-1 dimple & laser-etched marking bars.
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#d0d7e2"))
    p.drawEllipse(QPointF(34, 26), 3.6, 3.6)
    p.setBrush(QColor(210, 218, 228, 120))
    p.drawRoundedRect(QRectF(36, 44, 28, 4.2), 1.5, 1.5)
    p.drawRoundedRect(QRectF(40, 54, 20, 3.6), 1.5, 1.5)


def _to92(p: QPainter, style: Any) -> None:
    """Sculpted 3/4-view TO-92 D-shaped package."""
    _metal_lead(p, 34, 66, 34, 95, width=5.4)
    _metal_lead(p, 50, 66, 50, 95, width=5.4)
    _metal_lead(p, 66, 66, 66, 95, width=5.4)

    dome = QPainterPath()
    dome.moveTo(QPointF(21, 56))
    dome.arcTo(QRectF(21, 10, 58, 60), 180, -180)
    dome.lineTo(QPointF(79, 66))
    dome.lineTo(QPointF(21, 66))
    dome.closeSubpath()

    base = QColor(style.fill)
    grad = QRadialGradient(QPointF(42, 26), 44)
    grad.setColorAt(0.0, base.lighter(155))
    grad.setColorAt(0.5, base.lighter(108))
    grad.setColorAt(1.0, base.darker(122))
    p.setBrush(grad)
    p.setPen(_pen(style.edge, 3.2))
    p.drawPath(dome)
    # Crisp flat front bevel face with bright upper rim catch.
    face = QRectF(22.5, 50, 55, 15.5)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(base.lighter(126))
    p.drawRoundedRect(face, 2, 2)
    p.setPen(QPen(QColor(255, 255, 255, 85), 2.4))
    p.drawLine(QPointF(26, 50.5), QPointF(74, 50.5))


def _to220(p: QPainter, style: Any) -> None:
    """TO-220 package with brushed-aluminium heatsink tab and stepped epoxy body."""
    for x in (32, 50, 68):
        _metal_lead(p, x, 76, x, 96, width=5.6)
        p.setPen(_pen(_LEAD_EDGE, 1.6))
        p.setBrush(QColor(_LEAD_CORE))
        p.drawRect(QRectF(x - 4.8, 72, 9.6, 8.0))
    # Brushed aluminium heatsink tab with beveled mounting hole.
    tab = QRectF(24, 8, 52, 28)
    p.setBrush(_metal_grad(tab, horizontal=True))
    p.setPen(_pen("#5d6776", 2.8))
    p.drawRoundedRect(tab, 3, 3)
    p.setBrush(QColor("#20242c"))
    p.setPen(_pen("#4e5866", 2.2))
    p.drawEllipse(QPointF(50, 20), 8.0, 8.0)
    # Stepped epoxy body.
    body = QRectF(21, 33, 58, 41)
    p.setBrush(_body_grad(body, style.fill))
    p.setPen(_pen(style.edge, 3.2))
    p.drawRoundedRect(body, 3.5, 3.5)
    p.setPen(QPen(QColor(255, 255, 255, 65), 2.2))
    p.drawLine(QPointF(25, 37.5), QPointF(75, 37.5))
    # Subtle laser marking line.
    p.setPen(QPen(QColor(210, 218, 228, 125), 3.4))
    p.drawLine(QPointF(34, 54), QPointF(66, 54))


def _led(p: QPainter, style: Any) -> None:
    """Jewel-like round LED with unequal leads, flared flange and curved glass glint."""
    # Anode longer than cathode.
    _metal_lead(p, 40, 70, 40, 96, width=5.6)
    _metal_lead(p, 60, 70, 60, 86, width=5.6)

    base = QColor(style.fill)
    dome = QPainterPath()
    dome.moveTo(QPointF(24, 62))
    dome.lineTo(QPointF(24, 42))
    dome.arcTo(QRectF(24, 14, 52, 56), 180, -180)
    dome.lineTo(QPointF(76, 62))
    dome.closeSubpath()

    glow = QRadialGradient(QPointF(42, 30), 42)
    glow.setColorAt(0.0, base.lighter(172))
    glow.setColorAt(0.4, base)
    glow.setColorAt(0.86, base.darker(122))
    glow.setColorAt(1.0, base.darker(148))
    p.setBrush(glow)
    p.setPen(_pen(style.edge, 3.0))
    p.drawPath(dome)

    # Subtle internal reflector cup silhouette.
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 48))
    p.drawPolygon([QPointF(42, 58), QPointF(58, 58), QPointF(53, 47), QPointF(47, 47)])

    # Flared lower flange rim.
    flange = QRectF(19, 60, 62, 11)
    fg = QLinearGradient(flange.left(), flange.top(), flange.right(), flange.top())
    fg.setColorAt(0.0, base.lighter(135))
    fg.setColorAt(0.48, base)
    fg.setColorAt(1.0, base.darker(135))
    p.setBrush(fg)
    p.setPen(_pen(style.edge, 3.0))
    p.drawRoundedRect(flange, 4.0, 4.0)

    # Curved white glass specular glint on upper-left lens.
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen("#ffffff", 4.0))
    p.drawArc(QRectF(31, 21, 30, 32), 115 * 16, 52 * 16)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 200))
    p.drawEllipse(QPointF(41, 26), 3.6, 3.6)


def _pin_header(p: QPainter, style: Any) -> None:
    """Male pin header: gleaming beveled gold posts through a dark nylon carrier bar."""
    for x in (24, 41.3, 58.7, 76):
        _gold_pin(p, x, 11, 44, width=7.2)
        _gold_pin(p, x, 66, 91, width=6.4)
    bar = QRectF(13, 41, 74, 27)
    p.setBrush(_body_grad(bar, style.fill))
    p.setPen(_pen(style.edge, 3.0))
    p.drawRoundedRect(bar, 3, 3)
    p.setPen(QPen(QColor(0, 0, 0, 120), 2.0))
    for x in (32.6, 50.0, 67.4):
        p.drawLine(QPointF(x, 42.5), QPointF(x, 66.5))


def _pin_socket(p: QPainter, style: Any) -> None:
    """Female header: tall beveled dark nylon shroud with gold-lined square mouths."""
    for x in (24, 41.3, 58.7, 76):
        _gold_pin(p, x, 73, 93, width=6.0)
    shroud = QRectF(13, 14, 74, 62)
    p.setBrush(_body_grad(shroud, style.fill))
    p.setPen(_pen(style.edge, 3.0))
    p.drawRoundedRect(shroud, 4, 4)
    p.setPen(QPen(QColor(255, 255, 255, 42), 2.0))
    p.drawLine(QPointF(17, 18), QPointF(83, 18))
    for x in (24, 41.3, 58.7, 76):
        p.setPen(_pen("#080a0e", 1.8))
        p.setBrush(QColor("#111419"))
        p.drawRect(QRectF(x - 5.2, 22, 10.4, 11.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(_GOLD_FILL))
        p.drawRect(QRectF(x - 2.6, 26.5, 5.2, 4.0))


def _right_angle(p: QPainter, style: Any, female: bool) -> None:
    """Right-angle header/socket side profile with bent beveled gold pin."""
    reach = 48 if female else 91
    pin_path = QPainterPath(QPointF(20, 92))
    pin_path.lineTo(QPointF(20, 52))
    pin_path.lineTo(QPointF(reach, 52))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(_GOLD_EDGE, 10.0))
    p.drawPath(pin_path)
    p.setPen(_pen(_GOLD_FILL, 6.4))
    p.drawPath(pin_path)
    p.setPen(_pen(_GOLD_HI, 2.2))
    p.drawLine(QPointF(20, 50.2), QPointF(reach - 3, 50.2))

    if female:
        body = QRectF(36, 28, 54, 48)
        p.setBrush(_body_grad(body, style.fill))
        p.setPen(_pen(style.edge, 3.0))
        p.drawRoundedRect(body, 4, 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0a0c10"))
        p.drawRect(QRectF(80, 44, 9, 16))
        p.setBrush(QColor(_GOLD_FILL))
        p.drawRect(QRectF(80, 49.5, 4.5, 5.0))
    else:
        body = QRectF(36, 32, 22, 40)
        p.setBrush(_body_grad(body, style.fill))
        p.setPen(_pen(style.edge, 3.0))
        p.drawRoundedRect(body, 3, 3)


def _pin_header_ra(p: QPainter, style: Any) -> None:
    _right_angle(p, style, female=False)


def _pin_socket_ra(p: QPainter, style: Any) -> None:
    _right_angle(p, style, female=True)


def _box_header(p: QPainter, style: Any) -> None:
    """Shrouded box header with recessed cavity, keyway notch and 2x4 gold pins."""
    shroud = QRectF(12, 22, 76, 56)
    p.setBrush(_body_grad(shroud, style.fill))
    p.setPen(_pen(style.edge, 3.0))
    p.drawRoundedRect(shroud, 4, 4)
    # Recessed dark cavity.
    cavity = QRectF(20, 30, 60, 40)
    p.setBrush(QColor("#111419"))
    p.setPen(_pen("#080a0e", 2.0))
    p.drawRect(cavity)
    # Center keyway notch cut into bottom wall.
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#111419"))
    p.drawRect(QRectF(40, 68, 20, 12))
    # 2x4 gleaming gold square pin tips.
    for x in (30, 43.3, 56.7, 70):
        for y in (42, 57):
            p.setPen(_pen(_GOLD_EDGE, 1.4))
            p.setBrush(QColor(_GOLD_FILL))
            p.drawRect(QRectF(x - 3.6, y - 3.6, 7.2, 7.2))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(_GOLD_HI))
            p.drawRect(QRectF(x - 2.4, y - 2.4, 2.4, 2.4))


def _screw_terminal(p: QPainter, style: Any) -> None:
    """Phoenix-style 3-zone green screw terminal block with combo steel screws."""
    _metal_lead(p, 33, 76, 33, 95, width=6.2)
    _metal_lead(p, 67, 76, 67, 95, width=6.2)
    body = QRectF(14, 18, 72, 60)
    base = QColor(style.fill)
    p.setBrush(_body_grad(body, style.fill))
    p.setPen(_pen(style.edge, 3.0))
    p.drawRoundedRect(body, 5, 5)
    # Top ridge highlight & sloped lower apron.
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(base.lighter(124))
    p.drawRoundedRect(QRectF(16, 20, 68, 9), 3, 3)
    p.setBrush(base.darker(122))
    p.drawRoundedRect(QRectF(16, 62, 68, 14), 2, 2)
    # Interlock seam between poles.
    p.setPen(QPen(QColor(0, 0, 0, 95), 2.2))
    p.drawLine(QPointF(50, 19), QPointF(50, 77))
    # Dark lower wire-entry mouths.
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#0a2616"))
    for x in (33, 67):
        p.drawRoundedRect(QRectF(x - 9, 65, 18, 9), 2, 2)
    # Recessed circular screw wells + brushed steel combo screws.
    for x in (33, 67):
        well = QRectF(x - 13, 31, 26, 26)
        p.setBrush(QColor("#0a2c19"))
        p.setPen(_pen(base.darker(140).name(), 1.8))
        p.drawEllipse(well)
        head = QRectF(x - 10, 34, 20, 20)
        p.setBrush(_metal_grad(head, horizontal=True))
        p.setPen(_pen("#6e7989", 1.6))
        p.drawEllipse(head)
        p.setPen(_pen("#333c48", 3.4))
        p.drawLine(QPointF(x - 6, 44), QPointF(x + 6, 44))
        p.drawLine(QPointF(x, 38), QPointF(x, 50))


def _potentiometer(p: QPainter, style: Any) -> None:
    """Rotary potentiometer with brushed aluminium collar and slotted shaft rotor."""
    _metal_lead(p, 30, 76, 30, 95, width=5.4)
    _metal_lead(p, 50, 76, 50, 95, width=5.4)
    _metal_lead(p, 70, 76, 70, 95, width=5.4)
    body = QRectF(18, 36, 64, 42)
    p.setBrush(_body_grad(body, style.fill))
    p.setPen(_pen(style.edge, 3.0))
    p.drawRoundedRect(body, 6, 6)
    # Brushed aluminium circular flange / bushing.
    ring = QRectF(29, 12, 42, 42)
    p.setBrush(_metal_grad(ring, horizontal=True))
    p.setPen(_pen("#5d6776", 2.8))
    p.drawEllipse(ring)
    # Inner slotted rotor shaft.
    p.setBrush(QColor(style.accent))
    p.setPen(_pen("#48505c", 2.4))
    p.drawEllipse(QPointF(50, 33), 13, 13)
    p.setPen(_pen("#1f242d", 4.5))
    p.drawLine(QPointF(50, 21), QPointF(50, 35))


def _tactile(p: QPainter, style: Any) -> None:
    """Tactile switch with brushed steel bezel, corner rivets and dimensional cap."""
    for x, y in ((20, 26), (20, 74), (80, 26), (80, 74)):
        _metal_lead(p, x, y, x + (12 if x > 50 else -12), y, width=5.6)
    bezel = QRectF(20, 16, 60, 68)
    p.setBrush(_metal_grad(bezel, horizontal=True))
    p.setPen(_pen("#5d6776", 3.0))
    p.drawRoundedRect(bezel, 5, 5)
    # Corner rivets.
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#3e4652"))
    for rx, ry in ((28, 24), (72, 24), (28, 76), (72, 76)):
        p.drawEllipse(QPointF(rx, ry), 3.2, 3.2)
    # Recessed collar & matte charcoal pushbutton cap.
    p.setBrush(QColor("#1a1d24"))
    p.drawEllipse(QPointF(50, 50), 20, 20)
    cap_grad = QRadialGradient(QPointF(44, 43), 22)
    cap_grad.setColorAt(0.0, QColor("#565e6d"))
    cap_grad.setColorAt(0.55, QColor(style.accent))
    cap_grad.setColorAt(1.0, QColor("#181b22"))
    p.setBrush(cap_grad)
    p.setPen(_pen("#14171d", 2.0))
    p.drawEllipse(QPointF(50, 50), 16, 16)


def _crystal(p: QPainter, style: Any) -> None:
    """HC-49 brushed stainless-steel quartz crystal can."""
    _metal_lead(p, 38, 74, 38, 95, width=5.4)
    _metal_lead(p, 62, 74, 62, 95, width=5.4)
    can = QRectF(22, 12, 56, 58)
    p.setBrush(_metal_grad(can, horizontal=True))
    p.setPen(_pen(style.edge, 3.0))
    p.drawRoundedRect(can, 24, 24)
    # Bright vertical metallic specular streak.
    p.setPen(_pen("#ffffff", 4.2))
    p.drawLine(QPointF(34, 25), QPointF(34, 57))
    # Stepped metal base flange.
    flange = QRectF(16, 65, 68, 10)
    p.setBrush(_metal_grad(flange, horizontal=True))
    p.setPen(_pen(style.edge, 2.8))
    p.drawRoundedRect(flange, 4, 4)


def _relay(p: QPainter, style: Any) -> None:
    """Glossy cobalt relay box with crisp bevel highlight and white coil/contact mark."""
    _metal_lead(p, 28, 76, 28, 95, width=5.4)
    _metal_lead(p, 50, 76, 50, 95, width=5.4)
    _metal_lead(p, 72, 76, 72, 95, width=5.4)
    body = QRectF(14, 14, 72, 64)
    p.setBrush(_body_grad(body, style.fill))
    p.setPen(_pen(style.edge, 3.2))
    p.drawRoundedRect(body, 6, 6)
    p.setPen(QPen(QColor(255, 255, 255, 78), 2.4))
    p.drawLine(QPointF(21, 20), QPointF(79, 20))
    # Minimalist white silkscreen coil + switch contact diagram.
    p.setPen(_pen(style.accent, 3.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(25, 36, 18, 14))
    p.drawLine(QPointF(34, 30), QPointF(34, 36))
    p.drawLine(QPointF(34, 50), QPointF(34, 56))
    p.drawLine(QPointF(54, 46), QPointF(69, 35))
    p.drawLine(QPointF(69, 49), QPointF(75, 49))
    p.setBrush(QColor(style.accent))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(54, 46), 3.0, 3.0)
    p.drawEllipse(QPointF(70, 35), 2.6, 2.6)


def _module(p: QPainter, style: Any) -> None:
    """Development module PCB with USB port, rotated TQFP chip and gold edge pads."""
    pcb = QRectF(20, 8, 60, 84)
    p.setBrush(_body_grad(pcb, style.fill))
    p.setPen(_pen(style.edge, 3.0))
    p.drawRoundedRect(pcb, 4, 4)
    # Brushed metal USB port at bottom center.
    usb = QRectF(39, 71, 22, 21)
    p.setBrush(_metal_grad(usb, horizontal=True))
    p.setPen(_pen("#5d6776", 2.0))
    p.drawRoundedRect(usb, 2, 2)
    # Rotated 45-degree TQFP microcontroller in center.
    p.save()
    p.translate(50, 44)
    p.rotate(45)
    p.setPen(_pen("#cfd7e2", 3.6))
    for off in (-6, 0, 6):
        p.drawLine(QPointF(-15, off), QPointF(15, off))
        p.drawLine(QPointF(off, -15), QPointF(off, 15))
    p.setPen(_pen("#0e1015", 1.8))
    p.setBrush(QColor("#1e222b"))
    p.drawRoundedRect(QRectF(-10, -10, 20, 20), 2, 2)
    p.restore()
    # Two columns of gleaming gold edge pads.
    for y in (20, 35, 50, 65, 80):
        _gold_ring_pad(p, 28, y, r=4.4)
        _gold_ring_pad(p, 72, y, r=4.4)


def _smd_adapter(p: QPainter, style: Any) -> None:
    """Square SMD breakout board with SOIC chip, silver legs and gold-ringed pads."""
    pcb = QRectF(14, 14, 72, 72)
    p.setBrush(_body_grad(pcb, style.fill))
    p.setPen(_pen(style.edge, 3.0))
    p.drawRoundedRect(pcb, 4, 4)
    # Silver gull-wing SOIC legs.
    for y in (38, 50, 62):
        _metal_lead(p, 32, y, 42, y, width=3.4)
        _metal_lead(p, 58, y, 68, y, width=3.4)
    # Central charcoal SOIC IC + pin-1 dot.
    ic = QRectF(39, 30, 22, 40)
    p.setBrush(_body_grad(ic, "#2b303b"))
    p.setPen(_pen("#0e1015", 1.8))
    p.drawRoundedRect(ic, 2, 2)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(style.accent))
    p.drawEllipse(QPointF(44.5, 36), 2.8, 2.8)
    for y in (24, 37, 50, 63, 76):
        _gold_ring_pad(p, 23, y, r=4.5)
        _gold_ring_pad(p, 77, y, r=4.5)


def _flying_leads(p: QPainter, style: Any) -> None:
    """Three gold-ringed pads with glossy sweeping insulated flying leads."""
    for x, colour in ((26, "#dc2626"), (50, "#eab308"), (74, "#272c36")):
        _gold_ring_pad(p, x, 82, r=8.2)
        path = QPainterPath(QPointF(x, 78))
        path.cubicTo(QPointF(x, 42), QPointF(x + 4, 24), QPointF(x + 18, 12))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(style.edge, 11.2))
        p.drawPath(path)
        p.setPen(_pen(colour, 7.2))
        p.drawPath(path)
        hi = QColor(colour).lighter(155)
        hi.setAlpha(155)
        p.setPen(_pen(hi.name(), 2.2))
        p.drawPath(path)


def _generic(p: QPainter, style: Any) -> None:
    """Clean beveled generic box component."""
    _metal_lead(p, 36, 72, 36, 95, width=5.6)
    _metal_lead(p, 64, 72, 64, 95, width=5.6)
    body = QRectF(20, 18, 60, 54)
    p.setBrush(_body_grad(body, style.fill))
    p.setPen(_pen(style.edge, 3.2))
    p.drawRoundedRect(body, 5, 5)
    p.setPen(QPen(QColor(255, 255, 255, 72), 2.4))
    p.drawLine(QPointF(25, 24), QPointF(75, 24))


#: Archetype -> drawing. One per member of ``model.BodyArchetype``; a test fails if the
#: model gains one and this does not, because a part with no picture in a list of pictures
#: reads as a broken row rather than a missing icon.
PART_DRAWINGS: dict[str, Callable[[QPainter, Any], None]] = {
    "radial-electrolytic": _electrolytic,
    "disc-ceramic": _disc,
    "box-film": _box_film,
    "dip": _dip,
    "to92": _to92,
    "to220": _to220,
    "led-round": _led,
    "pin-header": _pin_header,
    "pin-socket": _pin_socket,
    "pin-header-ra": _pin_header_ra,
    "pin-socket-ra": _pin_socket_ra,
    "screw-terminal": _screw_terminal,
    "potentiometer": _potentiometer,
    "tactile-switch": _tactile,
    "crystal-hc49": _crystal,
    "relay-box": _relay,
    "generic-box": _generic,
    "box-header": _box_header,
    "wire-to-board": _box_header,
    "screw-terminal-vertical": _screw_terminal,
    "module-board": _module,
    "flying-leads": _flying_leads,
    "smd-adapter": _smd_adapter,
}


def _on_a_tile(key: str, tile_hex: str, draw: Callable[[QPainter], None]) -> QPixmap:
    """``draw``'s picture, in a box ``BOX`` a side, on the list's tile. Drawn once a ``key``."""
    key = f"{key}:{tile_hex}"
    cached = _part_pixmap_cache.get(key)
    if cached is not None:
        return cached

    scale = 2
    pixmap = QPixmap(PART_SIZE * scale, PART_SIZE * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale, scale)
    # A soft tile under the picture: the parts are drawn in their own colours, and a black
    # TO-92 or a dark-blue electrolytic straight on the dark panel was a hole in the row.
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(tile_hex))
    painter.drawRoundedRect(QRectF(0.5, 0.5, PART_SIZE - 1, PART_SIZE - 1), TILE_RADIUS, TILE_RADIUS)
    inset = (PART_SIZE - PICTURE_SIZE) / 2
    painter.translate(inset, inset)
    painter.scale(PICTURE_SIZE / BOX, PICTURE_SIZE / BOX)
    draw(painter)
    painter.end()
    pixmap.setDevicePixelRatio(float(scale))
    _part_pixmap_cache[key] = pixmap
    return pixmap


class _PartIconEngine(QIconEngine):
    """Paints a part picture on ``theme.ACTIVE.icon_tile`` so library rows follow live switches."""

    def __init__(self, key: str, draw: Callable[[QPainter], None]) -> None:
        super().__init__()
        self._key = key
        self._draw = draw

    def _base(self) -> QPixmap:
        return _on_a_tile(self._key, theme.ACTIVE.icon_tile, self._draw)

    def actualSize(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QSize:
        return size.boundedTo(QSize(PART_SIZE, PART_SIZE))

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        base = self._base()
        if size.isEmpty() or (size.width() >= PART_SIZE and size.height() >= PART_SIZE):
            return base
        scale = base.devicePixelRatio()
        scaled = base.scaled(
            QSize(max(1, round(size.width() * scale)), max(1, round(size.height() * scale))),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(scale)
        return scaled

    def scaledPixmap(
        self, size: QSize, mode: QIcon.Mode, state: QIcon.State, scale: float
    ) -> QPixmap:
        return self.pixmap(size, mode, state)

    def paint(
        self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State
    ) -> None:
        painter.drawPixmap(rect, self._base())

    def clone(self) -> QIconEngine:
        return _PartIconEngine(self._key, self._draw)


def part_icon(footprint: Any, value: str | None = None) -> QIcon:
    """A small colour picture of this part, in the colours the board draws it in."""
    from .bodies import style_for

    archetype = footprint.body.archetype
    polarized = bool(footprint.polarized)
    style = style_for(footprint, value)
    key = f"{archetype}:{polarized}:{style.fill}:{style.edge}:{style.accent}"
    cached = _part_cache.get(key)
    if cached is not None:
        return cached

    def draw(painter: QPainter) -> None:
        if archetype == "axial-cylinder":
            _axial(painter, style, polarized)
        elif archetype == "axial-upright":
            _axial_upright(painter, style, polarized)
        else:
            PART_DRAWINGS.get(archetype, _generic)(painter, style)

    built = QIcon(_PartIconEngine(key, draw))
    _part_cache[key] = built
    return built


def catalog_icon(part: CatalogPart, footprint: Footprint) -> QIcon:
    """What a catalog part's row shows: the thing itself where it stands beside the board on
    wires, whose package is only the holes the wires go in, and its package otherwise."""
    from .offboard import art_for

    key = f"catalog:{part.id}"
    cached = _part_cache.get(key)
    if cached is not None:
        return cached
    art = art_for(
        ComponentInstance(
            id=part.id, ref="", value=part.placed_value, footprint_id=part.footprint_id,
            anchor=HoleCoord(0, 0), pin_names=part.pin_names, symbol=part.symbol,
        ),
        footprint,
    )
    if art is None:
        return part_icon(footprint, part.placed_value)
    thing = art

    def draw(painter: QPainter) -> None:
        w, h = thing.size
        by = BOX / max(w, h)
        painter.translate(BOX / 2, BOX / 2)
        painter.scale(by, by)
        thing.draw(painter)
        if thing.key.startswith("module:"):
            # Most makers' boards are black, and so is the tile in the dark.
            painter.setPen(QPen(QColor(LEAD), 3.5 / by))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(-w / 2, -h / 2, w, h), 1.5, 1.5)

    built = QIcon(_PartIconEngine(key, draw))
    _part_cache[key] = built
    return built
