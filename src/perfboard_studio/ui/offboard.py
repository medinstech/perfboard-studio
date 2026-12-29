"""What a part off the board looks like: the thing itself, at its own size, beside the board.

WHY THIS EXISTS. A part on wires (``flying-leads``: a panel pot, a battery clip, a motor) and a
module on the end of a cable (a catalog part "on a header": an LCD, a relay module) were drawn
as what touches the board and nothing more -- grey wires leaving an edge with their ends
labelled, or a bare header. A board with a 9 V battery, a motor and an emergency stop showed
three identical bundles of wire. The builder thinks of the battery, the motor and the button,
not of the pads they land in, so each is drawn here as itself, at its true size, with its
wires carried on from the board's edge to the lug or the pin they are soldered to.

WHAT IT IS, by what the document already says: a part matched to its catalog entry by its
package and its value (the way ``moduleart`` reads a module's value), or else a flying-leads
part by its ``PartSymbol`` and a word in its value ("E-STOP", "Uno"). A module on a header
the catalog does not know stays a header: there is no telling what is on the other end of a
plain header.

ONLY ON THE SCREEN. Nothing here is the board: the 1:1 print, the PDF, the board picture and
every export draw what is inside the outline, and ``BoardScene`` leaves the things out unless
the window asks for them. WHERE each one stands is the part's ``off_board_at`` once the
builder has dragged it, and is worked out (``lay_out``) until then -- past the edge its wires
leave by, clear of the others.

Everything is drawn in millimetres in the thing's own frame: centred on the origin, unturned,
with the side its wires come in on facing +y unless ``Art.facing`` says otherwise.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QGraphicsItem

from perfboard_studio.catalog import catalog_part, catalog_part_placed_as, stands_off_board
from perfboard_studio.geometry import (
    EDGE_DIRECTIONS,
    all_pin_holes,
    flying_lead_routes,
    flying_lead_side,
)
from perfboard_studio.model import ComponentInstance, Footprint, PerfDocument, Point2, pin_name_of
from perfboard_studio.schsymbols import jack_kind
from perfboard_studio.simparts import cell_volts
from perfboard_studio.simpixels import leds_in
from perfboard_studio.ui.theme import ACTIVE as THEME_TOKENS
from perfboard_studio.ui.valuestyle import said

#: How far past the board's edge a wire's run on the board ends: where the 2D view's flying
#: leads end, so a thing's cable carries on from the very point the part's wire stopped.
FLYING_LEAD_PAST_EDGE_MM = 3.5

#: A part is drawn turned a quarter so the side its wires come in on faces the board, and
#: never upside down: a thing below the board is drawn upright and its wires come round.
Facing = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Arm:
    """What turns on a thing while the circuit runs. The thing's own drawing has it in the middle."""

    #: What it turns about, in the thing's frame.
    shaft: tuple[float, float]
    #: Draws it round the origin, pointing up.
    draw: Callable[[QPainter], None]
    #: Draws the thing without it.
    rest: Callable[[QPainter], None]
    #: It goes in rather than turning, a lock's bolt: out at 0, and past a half not to be seen.
    goes_in: bool = False
    #: It turns round and round for as long as it runs, a fan's blades, and has no place to stand at.
    spins: bool = False
    #: How far from the shaft any of it is.
    reach: float = 12.0


@dataclass(frozen=True, slots=True)
class Art:
    """One kind of thing, drawn from above (or from the front, for a panel part)."""

    key: str
    #: Width and height, millimetres, unturned.
    size: tuple[float, float]
    #: Draws the thing centred on the origin.
    draw: Callable[[QPainter], None]
    #: Where wire ``i`` of ``n`` lands, in the thing's frame.
    lands: Callable[[int], list[QPointF]]
    #: The way a wire leaves a landing, in the thing's frame.
    facing: Facing = (0.0, 1.0)
    #: Lettered across its length (a display, a relay module): never turned, the wires come
    #: round to it.
    upright: bool = False
    #: Round, its wires leaving from behind it (a panel button, a piezo disc): never turned,
    #: and its wires come out of whichever side faces the board.
    round_lands: bool = False
    #: Something printed on it that would read upside down: never turned a half turn. A pot,
    #: a jack or a motor has nothing to read, and below the board it is turned over so its
    #: lugs face the board instead of its wires running round it.
    lettered: bool = True
    #: Nothing on it tells its lugs or its leads apart (a button's two, a cell holder's, a DC
    #: jack's): its wires, coloured and named at the board's edge, take them in the order that
    #: keeps them from crossing. On every other thing each wire ends on its own pin's lug,
    #: crossing or not.
    alike: bool = False
    #: What turns on it, a servo's arm, as something of its own.
    arm: Arm | None = None
    #: Where the size comes from.
    source: str = ""
    #: What of it lights up, in its frame: the glass of a display, the face of a clock.
    window: QRectF | None = None
    #: The one small LED on it that a simulation lights, in its frame: where, and how far across.
    lamp: tuple[float, float, float] | None = None
    #: The same where it has several, by what the simulation calls each: a relay's number.
    lamps: Mapping[str, tuple[float, float, float]] = field(default_factory=dict)


# --- drawing helpers -----------------------------------------------------------------------

#: Text is laid out this many pixels high and scaled down to millimetres: a font a millimetre
#: high is hinted to pieces.
_EM = 100.0


@lru_cache(maxsize=8)
def _font(bold: bool, mono: bool) -> QFont:
    font = QFont("Consolas" if mono else "Segoe UI")
    font.setPixelSize(int(_EM))
    font.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def text_width_mm(text: str, height_mm: float, bold: bool = False) -> float:
    return QFontMetricsF(_font(bold, False)).horizontalAdvance(text) * height_mm / _EM


def draw_text(
    painter: QPainter,
    at: QPointF,
    text: str,
    height_mm: float,
    colour: QColor,
    *,
    bold: bool = False,
    centre: bool = False,
    mono: bool = False,
) -> None:
    """``text`` with its middle at ``at``, ``height_mm`` to the em."""
    font = _font(bold, mono)
    width = QFontMetricsF(font).horizontalAdvance(text)
    painter.save()
    painter.translate(at)
    painter.scale(height_mm / _EM, height_mm / _EM)
    painter.setFont(font)
    painter.setPen(colour)
    left = -width / 2 if centre else 0.0
    painter.drawText(
        QRectF(left, -_EM, width + 2.0, 2 * _EM),
        int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
        text,
    )
    painter.restore()


def _box(painter: QPainter, rect: QRectF, radius: float, fill: QColor | QBrush,
         edge: QColor | None = None, edge_mm: float = 0.3) -> None:
    painter.setPen(QPen(edge, edge_mm) if edge is not None else Qt.PenStyle.NoPen)
    painter.setBrush(fill)
    painter.drawRoundedRect(rect, radius, radius)


def _disc(painter: QPainter, centre: QPointF, radius: float, fill: QColor | QBrush,
          edge: QColor | None = None, edge_mm: float = 0.3) -> None:
    painter.setPen(QPen(edge, edge_mm) if edge is not None else Qt.PenStyle.NoPen)
    painter.setBrush(fill)
    painter.drawEllipse(centre, radius, radius)


def _across(x0: float, x1: float, colours: Sequence[tuple[float, str]]) -> QBrush:
    """A gradient across x, for a can or a cylinder lying down."""
    gradient = QLinearGradient(x0, 0.0, x1, 0.0)
    for at, colour in colours:
        gradient.setColorAt(at, QColor(colour))
    return QBrush(gradient)


def _hole(painter: QPainter, centre: QPointF, radius: float) -> None:
    _disc(painter, centre, radius + 0.3, QColor("#d8c79a"))
    _disc(painter, centre, radius, QColor("#16181d"))


def _pins(painter: QPainter, x0: float, y: float, count: int, *, female: bool,
          vertical: bool = False) -> None:
    """A row of 2.54 mm header positions from ``(x0, y)``."""
    pitch = 2.54
    if vertical:
        body = QRectF(y - 1.27, x0 - 1.27, 2.54, count * pitch)
    else:
        body = QRectF(x0 - 1.27, y - 1.27, count * pitch, 2.54)
    _box(painter, body, 0.2, QColor("#141416"))
    for i in range(count):
        c = QPointF(y, x0 + i * pitch) if vertical else QPointF(x0 + i * pitch, y)
        if female:
            _box(painter, QRectF(c.x() - 0.5, c.y() - 0.5, 1.0, 1.0), 0.1, QColor("#050506"))
        else:
            _box(painter, QRectF(c.x() - 0.32, c.y() - 0.32, 0.64, 0.64), 0.05, QColor("#d9b54a"))


def _spread(n: int, centre: QPointF, step: float, along_x: bool = True) -> list[QPointF]:
    """``n`` landings ``step`` apart about ``centre``."""
    first = -(n - 1) / 2 * step
    if along_x:
        return [QPointF(centre.x() + first + i * step, centre.y()) for i in range(n)]
    return [QPointF(centre.x(), centre.y() + first + i * step) for i in range(n)]


def _cycle(points: Sequence[QPointF], n: int) -> list[QPointF]:
    """``n`` landings from a thing with a fixed set of lugs: more wires share them."""
    return [points[i % len(points)] for i in range(n)]


_INK = QColor("#eef0f4")
_DARK_INK = QColor("#141416")
_GOLD = QColor("#d9b54a")
_STEEL = [(0.0, "#6d7178"), (0.18, "#c9cdd3"), (0.35, "#f4f5f7"), (0.6, "#aeb2b9"), (1.0, "#5d6168")]


# --- the things --------------------------------------------------------------------------

def _draw_battery_9v(p: QPainter) -> None:
    w, h = 26.5, 48.5
    _box(p, QRectF(-w / 2, -h / 2, w, h), 2.2,
         _across(-w / 2, w / 2, [(0, "#1a1a1c"), (0.5, "#38383c"), (1, "#141416")]))
    band = QRectF(-w / 2, -h / 2 + 8, w, 20)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_across(-w / 2, w / 2, [(0, "#b07a10"), (0.5, "#f0b830"), (1, "#9a6a0c")]))
    p.drawRect(band)
    draw_text(p, band.center(), "9V", 9.0, _DARK_INK, bold=True, centre=True)
    _box(p, QRectF(-w / 2 + 1.5, h / 2 - 9.5, w - 3, 8.5), 1.2, QColor("#0e0e10"), QColor("#2c2c30"))
    p.setPen(QPen(QColor("#8a8e96"), 0.3))
    p.setBrush(QColor("#c7cbd2"))
    p.drawPolygon([
        QPointF(-6.35 + 3.4 * math.cos(math.radians(a)), h / 2 - 5.2 + 3.4 * math.sin(math.radians(a)))
        for a in range(0, 360, 60)
    ])
    p.drawEllipse(QPointF(6.35, h / 2 - 5.2), 2.9, 2.9)


#: From one round cell's middle to the next one's in a holder, and what the holder is wider
#: than its cells.
_CELL_STEP = 14.8
_HOLDER_RIM = 1.9


def _draw_aa_holder(p: QPainter, cells: int) -> None:
    w, h = cells * _CELL_STEP + _HOLDER_RIM, 57.5
    _box(p, QRectF(-w / 2, -h / 2, w, h), 1.6, QColor("#18181a"), QColor("#2e2e32"))
    for x in _xs(cells, _CELL_STEP):
        cell = QRectF(x - 7.1, -h / 2 + 3.5, 14.2, h - 7.0)
        _box(p, cell, 6.0, _across(cell.left(), cell.right(),
                                   [(0, "#7a2a10"), (0.4, "#e06a20"), (1, "#5a1a08")]))
        cap = QRectF(x - 7.1, -h / 2 + 3.5, 14.2, 9.0)
        _box(p, cap, 6.0, _across(cap.left(), cap.right(), _STEEL))
        draw_text(p, QPointF(x, 6.0), "AA", 4.0, _INK, bold=True, centre=True)
        _box(p, QRectF(x - 2.0, h / 2 - 3.6, 4.0, 1.6), 0.4, QColor("#c7cbd2"))


def _draw_18650_holder(p: QPainter) -> None:
    w, h = 21.0, 77.0
    _box(p, QRectF(-w / 2, -h / 2, w, h), 1.6, QColor("#18181a"), QColor("#2e2e32"))
    cell = QRectF(-9.0, -32.5, 18.0, 65.0)
    _box(p, cell, 1.4, _across(-9.0, 9.0, [(0, "#0f4a5e"), (0.4, "#35a3c4"), (1, "#0b3646")]))
    _box(p, QRectF(-9.0, -32.5, 18.0, 2.6), 1.0, _across(-9.0, 9.0, _STEEL))
    _box(p, QRectF(-3.2, -34.2, 6.4, 1.8), 0.5, _across(-3.2, 3.2, _STEEL))
    draw_text(p, QPointF(0.0, -20.0), "+", 6.0, _INK, bold=True, centre=True)
    draw_text(p, QPointF(0.0, 0.0), "18650", 4.4, _INK, bold=True, centre=True)
    draw_text(p, QPointF(0.0, 6.0), "3.7 V", 3.0, _INK, centre=True)
    for y in (-h / 2 + 0.7, h / 2 - 2.3):
        _box(p, QRectF(-3.5, y, 7.0, 1.6), 0.4, QColor("#c7cbd2"))


def _draw_lipo(p: QPainter) -> None:
    # A silver pouch, folded over at the end its leads leave from, under yellow tape.
    w, h = 34.0, 50.0
    _box(p, QRectF(-w / 2, -h / 2, w, h), 1.6,
         _across(-w / 2, w / 2, [(0, "#9aa0a8"), (0.3, "#dfe2e6"), (0.7, "#c3c7cd"), (1, "#8b9199")]), QColor("#7a8088"))
    _box(p, QRectF(-w / 2, h / 2 - 7.0, w, 7.0), 0.8, QColor("#d9a21c"), QColor("#a87a10"))
    draw_text(p, QPointF(0.0, -6.0), "LiPo", 6.0, _DARK_INK, bold=True, centre=True)
    draw_text(p, QPointF(0.0, 2.5), "3.7 V", 4.0, _DARK_INK, centre=True)


def _draw_usb_c(p: QPainter) -> None:
    # The socket from the front, in the two-screw plate it is sold on: 9 x 3.2 mm, both ends round.
    _box(p, QRectF(-13.0, -5.5, 26.0, 11.0), 5.0, QColor("#232428"), QColor("#43464d"))
    for x in (-9.2, 9.2):
        _disc(p, QPointF(x, 0.0), 1.7, _across(x - 1.7, x + 1.7, _STEEL), QColor("#6b6f78"), 0.2)
        _disc(p, QPointF(x, 0.0), 0.8, QColor("#3a3d44"))
    _box(p, QRectF(-5.0, -2.1, 10.0, 4.2), 2.1, _across(-5.0, 5.0, _STEEL), QColor("#6b6f78"), 0.2)
    _box(p, QRectF(-4.3, -1.4, 8.6, 2.8), 1.4, QColor("#0c0c0e"))
    _box(p, QRectF(-3.3, -0.35, 6.6, 0.7), 0.2, QColor("#3b3e45"))
    for i in range(12):
        _box(p, QRectF(-3.0 + i * 0.5, -0.3, 0.26, 0.6), 0.05, _GOLD)
    for x in (-3.0, 3.0):
        _box(p, QRectF(x - 1.0, 5.4, 2.0, 2.6), 0.3, QColor("#c9cdd3"), QColor("#7d828b"), 0.2)


def _draw_dc_jack(p: QPainter) -> None:
    # A panel jack from the front: the nut on its thread, and the 5.5 mm socket.
    p.setPen(QPen(QColor("#6b6f78"), 0.25))
    p.setBrush(_across(-6.5, 6.5, _STEEL))
    p.drawPolygon([QPointF(6.5 * math.cos(math.radians(a + 30)), 6.5 * math.sin(math.radians(a + 30)))
                   for a in range(0, 360, 60)])
    _disc(p, QPointF(0, 0), 4.0, _across(-4, 4, _STEEL), QColor("#6b6f78"), 0.2)
    _disc(p, QPointF(0, 0), 2.75, QColor("#101012"))
    _disc(p, QPointF(0, 0), 1.05, _across(-1, 1, _STEEL))
    for x in (-3.0, 3.0):
        _box(p, QRectF(x - 1.0, 6.4, 2.0, 3.4), 0.3, QColor("#c9cdd3"), QColor("#7d828b"), 0.2)


def _draw_pot(p: QPainter) -> None:
    # A 16 mm pot from the front of the panel: its body behind, the nut, the knurled shaft.
    _disc(p, QPointF(0, 0), 8.0, _across(-8, 8, _STEEL), QColor("#5d6168"), 0.25)
    for x in (-5.0, 0.0, 5.0):
        _box(p, QRectF(x - 1.1, 6.6, 2.2, 5.0), 0.4, QColor("#c9cdd3"), QColor("#7d828b"), 0.2)
        _disc(p, QPointF(x, 10.2), 0.55, QColor("#1b1d24"))
    p.setPen(QPen(QColor("#6b6f78"), 0.25))
    p.setBrush(_across(-5.0, 5.0, _STEEL))
    p.drawPolygon([QPointF(5.0 * math.cos(math.radians(a + 30)), 5.0 * math.sin(math.radians(a + 30)))
                   for a in range(0, 360, 60)])
    _disc(p, QPointF(0, 0), 3.0, _across(-3, 3, _STEEL), QColor("#5d6168"), 0.2)
    p.setPen(QPen(QColor("#7d828b"), 0.15))
    for i in range(24):
        a = math.radians(i * 15)
        p.drawLine(QPointF(2.3 * math.cos(a), 2.3 * math.sin(a)), QPointF(3.0 * math.cos(a), 3.0 * math.sin(a)))
    p.setPen(QPen(QColor("#3a3d44"), 0.45))
    p.drawLine(QPointF(-2.0, 0.0), QPointF(2.0, 0.0))


def _draw_motor_130(p: QPainter) -> None:
    w = 20.1
    _box(p, QRectF(-1.0, -22.5, 2.0, 8.4), 0.4, QColor("#c9cdd3"))
    _box(p, QRectF(-w / 2, -14.5, w, 25.0), 1.2, _across(-w / 2, w / 2, _STEEL))
    _box(p, QRectF(-3.0, -15.6, 6.0, 1.4), 0.4, QColor("#9ea2aa"))
    _box(p, QRectF(-w / 2 + 0.6, 10.5, w - 1.2, 5.5), 1.4,
         _across(-w / 2, w / 2, [(0, "#2a2a2c"), (0.4, "#58585c"), (1, "#202022")]))
    for x in (-5.0, 5.0):
        _box(p, QRectF(x - 1.2, 15.8, 2.4, 2.6), 0.3, _GOLD)
    _disc(p, QPointF(-7.4, 12.6), 0.6, QColor("#c03a2a"))


def _draw_pump(p: QPainter) -> None:
    """The pump on its side: a milky can, the head with its inlet, and the pipe out of it."""
    milk = [(0.0, "#cfd0c4"), (0.35, "#fbfbf4"), (0.7, "#efefe4"), (1.0, "#c3c4b6")]
    edge = QColor("#a3a494")
    x, w = -16.8, 23.9
    pipe = QLinearGradient(0.0, -20.6, 0.0, -13.2)
    for at, colour in milk:
        pipe.setColorAt(at, QColor(colour))
    _box(p, QRectF(x + w - 4.0, -20.6, 13.7, 7.4), 0.8, QBrush(pipe), edge)
    for dx in (4.0, 17.5):
        _box(p, QRectF(x + dx, -24.1, 2.4, 2.4), 0.5, QColor("#dcdccf"), edge)
    _box(p, QRectF(x, -22.0, w, 42.6), 1.6, _across(x, x + w, milk), edge)
    p.setPen(QPen(QColor("#b4b5a6"), 0.35))
    for y in (-13.0, 16.4):
        p.drawLine(QPointF(x + 0.3, y), QPointF(x + w - 0.3, y))
    _box(p, QRectF(x + 5.0, -10.0, 1.8, 23.0), 0.9, QColor(255, 255, 255, 150))
    _box(p, QRectF(x + w / 2 - 2.2, 20.4, 4.4, 2.6), 0.6, QColor("#2a2a2c"))


def _draw_vibration_motor(p: QPainter) -> None:
    _box(p, QRectF(-2.2, 3.4, 4.4, 3.2), 0.4, QColor("#f0f0ea"), QColor("#b9b9b0"), 0.1)
    for x in (-1.1, 1.1):
        _disc(p, QPointF(x, 5.5), 0.5, QColor("#c9b27a"))
    _disc(p, QPointF(0.0, -1.4), 5.0, _across(-5.0, 5.0, _STEEL), QColor("#6b6f78"), 0.12)
    _disc(p, QPointF(0.0, -1.4), 4.2, QColor("#3b3b40"), QColor("#2a2a2e"), 0.1)


def _draw_fan(p: QPainter) -> None:
    """A fan from the side it blows to: the frame with its four holes, seven blades and the hub."""
    _fan_frame(p)
    _fan_blades(p)


def _fan_frame(p: QPainter) -> None:
    _box(p, QRectF(-20.0, -20.0, 40.0, 40.0), 2.6, QColor("#26272a"), QColor("#101113"))
    _disc(p, QPointF(0.0, 0.0), 19.0, QColor("#0c0d0f"), QColor("#3c3e43"), 0.4)
    for x in (-16.0, 16.0):
        for y in (-16.0, 16.0):
            _disc(p, QPointF(x, y), 2.15, QColor("#85888f"), QColor("#4a4d53"), 0.4)


def _fan_blades(p: QPainter) -> None:
    p.setPen(QPen(QColor("#1a1b1e"), 0.25))
    p.setBrush(QColor("#3a3c41"))
    for blade in range(7):
        p.save()
        p.rotate(blade * 360.0 / 7.0)
        path = QPainterPath(QPointF(-3.4, -7.0))
        path.cubicTo(QPointF(-6.0, -12.0), QPointF(-5.4, -16.0), QPointF(-2.0, -18.2))
        path.quadTo(QPointF(3.6, -18.4), QPointF(7.4, -16.4))
        path.cubicTo(QPointF(4.0, -13.0), QPointF(3.0, -10.0), QPointF(3.4, -7.0))
        path.closeSubpath()
        p.drawPath(path)
        p.restore()
    _disc(p, QPointF(0.0, 0.0), 8.6, _across(-8.6, 8.6, [(0, "#26272a"), (0.4, "#4a4c52"), (1, "#202124")]),
          QColor("#17181a"))
    _disc(p, QPointF(0.0, 0.0), 6.6, QColor("#d9dbde"), QColor("#a9acb1"), 0.2)
    _box(p, QRectF(-3.6, -2.6, 7.2, 1.0), 0.3, QColor("#4a6ea8"))
    for y in (0.0, 1.6):
        _box(p, QRectF(-4.2, y, 8.4, 0.6), 0.2, QColor("#8d9096"))


#: Where a lock's bolt comes out of it, in its frame.
_LOCK_MOUTH = (0.0, -21.2)


def _lock_bolt(p: QPainter) -> None:
    bolt = QPainterPath(QPointF(-5.0, 0.0))
    for at in (QPointF(-5.0, -12.5), QPointF(5.0, -3.4), QPointF(5.0, 0.0), QPointF(-5.0, 0.0)):
        bolt.lineTo(at)
    p.setPen(QPen(QColor("#7d8188"), 0.3))
    p.setBrush(_across(-5.0, 5.0, [(0, "#f0f1f3"), (1, "#b4b8bf")]))
    p.drawPath(bolt)


def _draw_solenoid_lock(p: QPainter) -> None:
    _lock_body(p)
    p.save()
    p.translate(*_LOCK_MOUTH)
    _lock_bolt(p)
    p.restore()


def _lock_body(p: QPainter) -> None:
    """The lock from above: a steel cover over its coil on a plate with four slots."""
    top, foot = -19.9, 33.7
    _box(p, QRectF(-9.0, top - 1.0, 18.0, 1.6), 0.4, _GOLD)
    _box(p, QRectF(-21.0, top, 42.0, foot - top), 2.4, QColor("#cfd2d6"), QColor("#8d9198"))
    for x in (-16.0, 16.0):
        for y in (-7.6, 22.4):
            _box(p, QRectF(x - 1.6, y - 3.4, 3.2, 6.8), 1.6, QColor("#4a4d52"))
    _box(p, QRectF(-12.0, top, 24.0, foot - top), 0.8,
         _across(-12.0, 12.0, [(0, "#878b92"), (0.1, "#d9dbdf"), (0.5, "#c2c5ca"), (0.9, "#dcdee2"), (1, "#7e8289")]))
    for at in (QPointF(-7.0, 3.6), QPointF(7.0, 23.4)):
        _disc(p, at, 2.5, QColor("#e6e8ea"), QColor("#83878e"))
        p.setPen(QPen(QColor("#6a6e75"), 0.7))
        p.drawLine(at - QPointF(1.3, 0.0), at + QPointF(1.3, 0.0))
        p.drawLine(at - QPointF(0.0, 1.3), at + QPointF(0.0, 1.3))


def _draw_solenoid_valve(p: QPainter) -> None:
    """The valve from the coil's side: a white body, a threaded pipe each way, and its two tabs."""
    y = -2.5
    white, edge = [(0.0, "#c3c7ca"), (0.3, "#ffffff"), (0.7, "#f1f3f4"), (1.0, "#b9bdc1")], QColor("#a9adb1")
    shade = QLinearGradient(0.0, y - 10.2, 0.0, y + 10.2)
    for at, colour in white:
        shade.setColorAt(at, QColor(colour))
    _box(p, QRectF(-30.0, y - 7.4, 60.0, 14.8), 0.6, QBrush(shade), edge)
    for x in (-42.5, 23.0):
        _box(p, QRectF(x, y - 10.2, 19.5, 20.4), 0.8, QBrush(shade), edge)
        p.setPen(QPen(QColor(120, 126, 132, 120), 0.35))
        for ring in range(1, 10):
            p.drawLine(QPointF(x + ring * 1.95, y - 10.0), QPointF(x + ring * 1.95, y + 10.0))
    _box(p, QRectF(-16.75, y - 16.75, 33.5, 33.5), 4.0, QColor("#f4f6f7"), edge)
    for x in (-12.5, 12.5):
        for dy in (-12.5, 12.5):
            _disc(p, QPointF(x, y + dy), 2.6, QColor("#c9ccd1"), QColor("#83878e"))
    for x in (-7.5, 7.5):
        _box(p, QRectF(x - 2.4, 11.0, 4.8, 9.6), 0.5, QColor("#d5d8dc"), QColor("#8d9198"))
        _disc(p, QPointF(x, 17.8), 0.7, QColor("#5a5d62"))
    _box(p, QRectF(-12.5, y - 11.5, 25.0, 27.0), 2.0, QColor("#1d1d20"))
    _disc(p, QPointF(0.0, y), 10.8, _across(-10.8, 10.8, [(0, "#19191b"), (0.35, "#4b4b50"), (1, "#161618")]))
    _box(p, QRectF(-5.0, y - 13.5, 10.0, 19.0), 0.8, QColor("#b9a878"), QColor("#857748"))
    _disc(p, QPointF(0.0, y), 2.6, QColor("#8f9298"))


def _draw_piezo(p: QPainter) -> None:
    _disc(p, QPointF(0, 0), 13.5, _across(-13.5, 13.5, [(0, "#8a6a20"), (0.4, "#e8c060"), (1, "#7a5a18")]),
          QColor("#6a4e10"), 0.25)
    _disc(p, QPointF(0, 0), 9.85, QColor("#f2f2f2"), QColor("#c8c8c8"), 0.2)
    _disc(p, QPointF(0, 0), 8.6, _across(-8.6, 8.6, _STEEL))
    for at in (QPointF(0, 6.0), QPointF(0, 11.4)):
        _disc(p, at, 0.9, QColor("#b8bcc4"), QColor("#7a7e86"), 0.15)


def _draw_speaker(p: QPainter) -> None:
    _disc(p, QPointF(0, 0), 20.0, _across(-20.0, 20.0, _STEEL), QColor("#6d7178"), 0.25)
    _disc(p, QPointF(0, 0), 17.6, QColor("#2b2c30"), QColor("#17181a"), 0.3)
    for radius, shade in ((14.6, "#3a3b40"), (11.4, "#303136")):
        _disc(p, QPointF(0, 0), radius, QColor(shade), QColor("#202124"), 0.2)
    _disc(p, QPointF(0, 0), 6.4, _across(-6.4, 6.4, [(0, "#2a2b2f"), (0.35, "#63656c"), (1, "#1d1e21")]),
          QColor("#17181a"), 0.2)
    _box(p, QRectF(-5.6, 18.2, 11.2, 3.4), 0.5, QColor("#8a5a2a"))
    for x in (-3.4, 3.4):
        _box(p, QRectF(x - 1.1, 19.0, 2.2, 2.0), 0.3, _GOLD)


def _module_board(p: QPainter, w: float, h: float, colour: str, holes: bool = True) -> None:
    _box(p, QRectF(-w / 2, -h / 2, w, h), 0.8, QColor(colour), QColor(colour).darker(150))
    if holes:
        for x in (-w / 2 + 2.2, w / 2 - 2.2):
            for y in (-h / 2 + 2.2, h / 2 - 2.2):
                _hole(p, QPointF(x, y), 1.0)


def _draw_tp4056(p: QPainter) -> None:
    w, h = 26.0, 17.0
    _box(p, QRectF(-w / 2, -h / 2, w, h), 0.6, QColor("#1f4fa8"), QColor("#14336e"))
    _box(p, QRectF(-w / 2 - 1.0, -4.0, 6.0, 8.0), 0.8, _across(-4, 4, _STEEL))
    _box(p, QRectF(-2.5, -3.0, 5.0, 4.0), 0.3, QColor("#1c1c1f"))
    _box(p, QRectF(5.0, -5.5, 3.0, 2.0), 0.2, QColor("#1c1c1f"))
    _box(p, QRectF(5.0, 2.5, 3.0, 2.0), 0.2, QColor("#1c1c1f"))
    for x, y in ((-w / 2 + 2.0, -h / 2 + 2.0), (-w / 2 + 2.0, h / 2 - 2.0)):
        _disc(p, QPointF(x, y), 1.0, _GOLD)
    for label, y in (("IN+", -h / 2 + 2.0), ("IN-", h / 2 - 2.0)):
        draw_text(p, QPointF(-w / 2 + 5.0, y), label, 1.2, _INK, bold=True, centre=True)
    for i, label in enumerate(("OUT+", "B+", "B-", "OUT-")):
        y = -h / 2 + 2.0 + i * (h - 4.0) / 3
        _disc(p, QPointF(w / 2 - 2.0, y), 1.0, _GOLD)
        draw_text(p, QPointF(w / 2 - 6.5, y), label, 1.2, _INK, bold=True, centre=True)
    _disc(p, QPointF(-3.5, 5.5), 0.6, QColor("#ff3b30"))
    _disc(p, QPointF(-1.5, 5.5), 0.6, QColor("#30a0ff"))


def _draw_boost(p: QPainter, w: float, h: float, inductor: float) -> None:
    _box(p, QRectF(-w / 2, -h / 2, w, h), 0.6, QColor("#1f4fa8"), QColor("#14336e"))
    _box(p, QRectF(-inductor / 2 - 3.0, -inductor / 2, inductor, inductor), 1.2, QColor("#2a2b2f"))
    draw_text(p, QPointF(-3.0, 0.0), "220", 1.6, QColor("#9ea2aa"), bold=True, centre=True)
    _box(p, QRectF(w / 2 - 12.0, -h / 2 + 1.5, 6.5, 4.5), 0.4, QColor("#2f6fd0"), QColor("#1a4a90"), 0.2)
    _disc(p, QPointF(w / 2 - 10.0, -h / 2 + 3.75), 1.2, QColor("#c9a040"))
    _box(p, QRectF(w / 2 - 11.0, 2.0, 5.0, 3.0), 0.3, QColor("#1c1c1f"))
    for x in (-w / 2 + 2.2, w / 2 - 2.2):
        for y in (-h / 2 + 2.6, h / 2 - 2.6):
            _disc(p, QPointF(x, y), 1.2, _GOLD)
            _disc(p, QPointF(x, y), 0.6, QColor("#16181d"))
    draw_text(p, QPointF(-w / 2 + 5.0, -h / 2 + 2.6), "IN+", 1.2, _INK, bold=True, centre=True)
    draw_text(p, QPointF(-w / 2 + 5.0, h / 2 - 2.6), "IN-", 1.2, _INK, bold=True, centre=True)
    draw_text(p, QPointF(w / 2 - 5.2, -h / 2 + 2.6 + 4.4), "OUT+", 1.2, _INK, bold=True, centre=True)
    draw_text(p, QPointF(w / 2 - 5.2, h / 2 - 2.6), "OUT-", 1.2, _INK, bold=True, centre=True)


def _draw_ams1117(p: QPainter) -> None:
    w, h = 26.0, 11.0
    _box(p, QRectF(-w / 2, -h / 2, w, h), 0.6, QColor("#1f4fa8"), QColor("#14336e"))
    _box(p, QRectF(-3.3, -3.4, 6.6, 3.6), 0.2, QColor("#1c1c1f"))
    _box(p, QRectF(-1.5, -4.6, 3.0, 1.4), 0.1, QColor("#c4c8d0"))
    draw_text(p, QPointF(0.0, -1.6), "AMS1117", 0.9, QColor("#9ea2aa"), centre=True)
    _disc(p, QPointF(6.0, 2.5), 0.6, QColor("#ff3b30"))
    for i in range(4):
        _disc(p, QPointF(-w / 2 + 2.0, -3.81 + i * 2.54), 0.7, _GOLD)


def _draw_lcd_1602(p: QPainter) -> None:
    w, h = 80.0, 36.0
    _box(p, QRectF(-w / 2, -h / 2, w, h), 1.0, QColor("#1d6b33"), QColor("#124a22"))
    for x in (-w / 2 + 2.5, w / 2 - 2.5):
        for y in (-h / 2 + 2.5, h / 2 - 2.5):
            _hole(p, QPointF(x, y), 1.4)
    _box(p, QRectF(-35.5, -12.5, 71, 25), 0.6, QColor("#202226"))
    view = QRectF(-32.2, -7.7, 64.5, 15.4)
    gradient = QLinearGradient(0, view.top(), 0, view.bottom())
    gradient.setColorAt(0, QColor("#2f66e0"))
    gradient.setColorAt(1, QColor("#1f49b8"))
    _box(p, view, 0.3, QBrush(gradient))
    cell_w, cell_h, gap = 2.95, 5.55, 0.55
    x0 = -16 * (cell_w + gap) / 2 + gap / 2
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 18))
    for row in range(2):
        for col in range(16):
            p.drawRect(QRectF(x0 + col * (cell_w + gap), -6.4 + row * (cell_h + 0.7) + 0.2, cell_w, cell_h))
    _box(p, QRectF(-w / 2 - 0.2, -5.1, 2.6, 10.2), 0.2, QColor("#141416"))
    for i in range(4):
        _box(p, QRectF(-w / 2 - 4.0, -3.81 + i * 2.54 - 0.32, 5.5, 0.64), 0.05, _GOLD)


def _side_pins(p: QPainter, x: float, count: int) -> None:
    """The header at a module's left end, its pins bent out past the board's edge."""
    top = -(count - 1) / 2 * 2.54
    _box(p, QRectF(x - 0.2, top - 1.27, 2.5, count * 2.54), 0.2, QColor("#141416"))
    for i in range(count):
        _box(p, QRectF(x - 4.0, top + i * 2.54 - 0.32, 5.4, 0.64), 0.05, _GOLD)


def _side_lands(x: float, count: int) -> Callable[[int], list[QPointF]]:
    top = -(count - 1) / 2 * 2.54
    return lambda n: _cycle([QPointF(x - 4.0, top + i * 2.54) for i in range(count)], n)


def _side_names(p: QPainter, x: float, names: Sequence[str]) -> None:
    top = -(len(names) - 1) / 2 * 2.54
    for i, name in enumerate(names):
        draw_text(p, QPointF(x, top + i * 2.54), name, 1.35, _INK, bold=True)


#: A digit's seven bars in a box of 6 by 10, in the order the middle one comes last.
_BARS = ((1.0, 0.0, 5.0, 0.0), (5.0, 0.0, 5.0, 5.0), (5.0, 5.0, 5.0, 10.0), (1.0, 10.0, 5.0, 10.0),
         (1.0, 5.0, 1.0, 10.0), (1.0, 0.0, 1.0, 5.0), (1.0, 5.0, 5.0, 5.0))


def _draw_clock(p: QPainter) -> None:
    w, h = 42.0, 24.0
    _module_board(p, w, h, "#1c3f8f", holes=False)
    for x in (-w / 2 + 2.2, w / 2 - 2.2):
        for y in (-h / 2 + 2.2, h / 2 - 2.2):
            _hole(p, QPointF(x, y), 1.1)
    _side_pins(p, -w / 2, 4)
    _side_names(p, -w / 2 + 2.9, ("CLK", "DIO", "VCC", "GND"))
    face = _CLOCK_FACE
    _box(p, face, 0.4, QColor("#141315"), QColor("#2c2a2e"), 0.25)
    dark = QPen(QColor("#4a2b2e"), 0.85)
    dark.setCapStyle(Qt.PenCapStyle.FlatCap)
    for digit in range(4):
        p.save()
        p.translate(face.left() + 1.1 + digit * 7.15, face.center().y() - 4.6)
        p.shear(-0.08, 0.0)
        p.setPen(dark)
        for x0, y0, x1, y1 in _BARS:
            inset_x, inset_y = (0.5, 0.0) if y0 == y1 else (0.0, 0.5)
            p.drawLine(QPointF(x0 + 0.7 + inset_x, (y0 + inset_y) * 0.92), QPointF(x1 + 0.7 - inset_x, (y1 - inset_y) * 0.92))
        p.restore()
    for y in (-2.0, 2.0):
        _disc(p, QPointF(face.center().x() - 0.1, face.center().y() + y), 0.5, QColor("#4a2b2e"))


_CLOCK_FACE = QRectF(-13.8, -7.0, 30.0, 14.0)


_MATRIX_FACE = QRectF(-7.5, -16.0, 32.0, 32.0)


def _draw_matrix(p: QPainter) -> None:
    w, h = 50.0, 32.4
    _module_board(p, w, h, "#1c3f8f", holes=False)
    _side_pins(p, -w / 2, 5)
    _side_names(p, -w / 2 + 2.9, ("VCC", "GND", "DIN", "CS", "CLK"))
    # Its chip lies beside the matrix, under it on some.
    _box(p, QRectF(-15.6, -12.0, 5.6, 12.6), 0.3, QColor("#1b1b1e"))
    p.save()
    p.translate(-12.8, -5.7)
    p.rotate(-90)
    draw_text(p, QPointF(0, 0), "MAX7219", 1.6, QColor("#9ea2aa"), bold=True, centre=True)
    p.restore()
    _box(p, QRectF(-14.4, 5.0, 3.4, 5.4), 0.4, QColor("#c9ccd2"))
    _box(p, _MATRIX_FACE, 0.5, QColor("#161518"), QColor("#2c2a2e"), 0.25)
    for row in range(8):
        for col in range(8):
            _disc(p, QPointF(_MATRIX_FACE.left() + 2.0 + col * 4.0, _MATRIX_FACE.top() + 2.0 + row * 4.0),
                  1.5, QColor("#4a3135"))


#: Four of the same with no gap between them, lettered so that its input is at the right.
_LONG_FACE = QRectF(-64.0, -16.0, 128.0, 32.0)


def _draw_long_matrix(p: QPainter) -> None:
    _module_board(p, 129.0, 32.4, "#1c3f8f", holes=False)
    for i in range(5):
        _box(p, QRectF(64.0, -5.08 + i * 2.54 - 0.32, 4.4, 0.64), 0.05, _GOLD)
    _box(p, QRectF(64.3, -6.35, 1.6, 12.7), 0.2, QColor("#141416"))
    for one in range(4):
        face = QRectF(_LONG_FACE.left() + one * 32.0, -16.0, 32.0, 32.0)
        _box(p, face, 0.5, QColor("#161518"), QColor("#2c2a2e"), 0.25)
        for row in range(8):
            for col in range(8):
                _disc(p, QPointF(face.left() + 2.0 + col * 4.0, face.top() + 2.0 + row * 4.0), 1.5, QColor("#4a3135"))


#: The keys of a 4 x 4 keypad, as they are printed on it.
_KEYPAD = ("123A", "456B", "789C", "*0#D")


def _draw_keypad(p: QPainter) -> None:
    w, h = 69.0, 77.0
    # The tail first: the sheet lies over its end.
    _box(p, QRectF(-10.2, h / 2 - 1.0, 20.4, 9.5), 0.3, QColor("#d8dade"), QColor("#a4a8b0"), 0.2)
    p.setPen(QPen(QColor("#8d929b"), 0.45))
    for i in range(8):
        x = -8.89 + i * 2.54
        p.drawLine(QPointF(x, h / 2), QPointF(x, h / 2 + 8.0))
    _box(p, QRectF(-10.4, h / 2 + 5.2, 20.8, 3.6), 0.3, QColor("#141416"))
    _box(p, QRectF(-w / 2, -h / 2, w, h), 2.5, QColor("#16181c"), QColor("#2c3036"))
    _box(p, QRectF(-w / 2 + 2.0, -h / 2 + 2.0, w - 4.0, h - 4.0), 1.8, QColor("#16181c"), QColor("#e6e9ee"), 0.35)
    for row, names in enumerate(_KEYPAD):
        for col, name in enumerate(names):
            red = name in "ABCD*#"
            key = QRectF(-w / 2 + 5.0 + col * 15.2, -h / 2 + 6.5 + row * 17.0, 13.4, 13.4)
            _box(p, key, 1.6, QColor("#c4231d" if red else "#1f5fc0"), QColor("#e6e9ee"), 0.35)
            draw_text(p, key.center(), name, 8.0, _INK, bold=True, centre=True)


def _knob(p: QPainter, centre: QPointF, radius: float, shades: tuple[str, str, str]) -> None:
    light = QRadialGradient(QPointF(centre.x() - radius * 0.35, centre.y() - radius * 0.4), radius * 1.6)
    for at, shade in zip((0.0, 0.5, 1.0), shades, strict=True):
        light.setColorAt(at, QColor(shade))
    _disc(p, centre, radius, QBrush(light), QColor(shades[2]), 0.25)


def _draw_encoder(p: QPainter) -> None:
    w, h = 26.0, 19.0
    _module_board(p, w, h, "#1e1f24", holes=False)
    for y in (-h / 2 + 2.3, h / 2 - 2.3):
        _hole(p, QPointF(w / 2 - 2.4, y), 1.3)
    _side_pins(p, -w / 2, 5)
    _side_names(p, -w / 2 + 2.8, ("CLK", "DT", "SW", "+", "GND"))
    can = QRectF(-3.6, -6.3, 12.4, 12.6)
    _box(p, can, 0.5, _across(can.left(), can.right(), _STEEL), QColor("#5d6168"), 0.25)
    middle = can.center()
    _knob(p, middle, 3.5, ("#eceef1", "#b0b4bb", "#6b6f78"))
    # The shaft, with its flat.
    _knob(p, middle, 2.9, ("#f6f7f8", "#c3c7cd", "#7d828b"))
    p.setPen(QPen(QColor("#5d6168"), 0.35))
    p.drawLine(QPointF(middle.x() - 2.1, middle.y() - 1.6), QPointF(middle.x() + 2.1, middle.y() - 1.6))


def _draw_joystick(p: QPainter) -> None:
    w, h = 34.0, 26.0
    _module_board(p, w, h, "#1e1f24")
    _side_pins(p, -w / 2, 5)
    _side_names(p, -w / 2 + 2.8, ("GND", "+5V", "VRx", "VRy", "SW"))
    middle = QPointF(4.0, 0.0)
    _box(p, QRectF(middle.x() - 8.4, middle.y() - 8.4, 16.8, 16.8), 1.0, QColor("#2a2c31"), QColor("#4a4e56"), 0.25)
    _knob(p, middle, 11.0, ("#5a5e66", "#2c2e33", "#101114"))
    _knob(p, middle, 7.6, ("#3a3d43", "#26282c", "#17181b"))


_COLOUR_LEDS: Mapping[str, tuple[tuple[str, ...], bool]] = {
    # The names its pins have, and whether its LED is a flat one of 5 x 5 mm.
    "ky-009-rgb-led": (("-", "G", "R", "B"), True),
    "ky-016-rgb-led": (("-", "R", "G", "B"), False),
    "ky-011-two-colour-led": (("G", "R", "-"), False),
}


#: Where the LED of one of these is, and how far across.
_COLOUR_LAMP = (4.6, 0.0, 5.0)


def _colour_led(id_: str) -> Art:
    names, flat = _COLOUR_LEDS[id_]
    w, h = 21.0, 15.0

    def draw(p: QPainter) -> None:
        _module_board(p, w, h, "#1e1f24", holes=False)
        _side_pins(p, -w / 2, len(names))
        _side_names(p, -w / 2 + 2.8, names)
        middle = QPointF(*_COLOUR_LAMP[:2])
        if flat:
            _box(p, QRectF(middle.x() - 2.5, middle.y() - 2.5, 5.0, 5.0), 0.4, QColor("#eceef0"), QColor("#b8bcc4"), 0.2)
            _knob(p, middle, 1.9, ("#fffdf0", "#efe7c4", "#c9bf95"))
        else:
            _knob(p, middle, 2.9, ("#ffffff", "#e4e8ee", "#aab0ba"))
            _knob(p, middle, 2.4, ("#ffffff", "#eef1f5", "#c2c8d1"))

    return Art(id_, (w + 8.0, h), draw, _side_lands(-w / 2, len(names)), facing=(-1.0, 0.0), upright=True,
               lamp=_COLOUR_LAMP, source="the KY sensor boards: about 19 x 15 mm")


#: How far apart the LEDs of a strip are drawn, 144 to the metre.
_STRIP_STEP = 7.0
#: As many LEDs of a strip as are drawn.
STRIP_MOST = 12


def strip(count: int) -> Art:
    shown = min(max(count, 1), STRIP_MOST)
    w, h = shown * _STRIP_STEP + 4.0, 10.0

    def draw(p: QPainter) -> None:
        _box(p, QRectF(-w / 2, -h / 2, w, h), 0.3, QColor("#17181b"), QColor("#2c3036"), 0.2)
        for y in (-2.54, 0.0, 2.54):
            _box(p, QRectF(-w / 2 + 0.3, y - 0.8, 2.0, 1.6), 0.4, QColor("#d9a066"))
        for k in range(shown):
            middle = QPointF(-w / 2 + 3.4 + (k + 0.5) * _STRIP_STEP - 0.6, 0.0)
            _box(p, QRectF(middle.x() - 2.5, -2.5, 5.0, 5.0), 0.4, QColor("#f2f3f4"), QColor("#b8bcc4"), 0.2)
            _disc(p, middle, 1.9, QColor("#d9d6c6"), QColor("#b9b5a2"), 0.15)
            _box(p, QRectF(middle.x() - 0.45, -0.45, 0.9, 0.9), 0.1, QColor("#3a3d44"))

    return Art(f"strip-{count}", (w, h), draw,
               lambda n: _cycle([QPointF(-w / 2 + 0.4, y) for y in (-2.54, 0.0, 2.54)], n),
               facing=(-1.0, 0.0), lettered=False,
               window=QRectF(-w / 2 + 2.8, -2.5, shown * _STRIP_STEP, 5.0), source="a WS2812B strip of 144 to the metre, 10 mm wide")


#: A small red LED that nothing feeds.
_UNLIT_RED = "#a8352e"
_RELAY_LAMPS = {"1": (-17.0, -7.0, 2.2)}


def _draw_relay_module(p: QPainter) -> None:
    w, h = 50.0, 26.0
    _box(p, QRectF(-w / 2, -h / 2, w, h), 0.8, QColor("#1c3f8f"), QColor("#12295e"))
    relay = QRectF(-6.0, -9.0, 19.0, 15.5)
    gradient = QLinearGradient(relay.topLeft(), relay.bottomRight())
    gradient.setColorAt(0, QColor("#3d8ff0"))
    gradient.setColorAt(1, QColor("#1f5fc0"))
    _box(p, relay, 0.8, QBrush(gradient))
    draw_text(p, QPointF(relay.center().x(), relay.top() + 3.5), "SONGLE", 2.4, _INK, bold=True, centre=True)
    draw_text(p, QPointF(relay.center().x(), relay.top() + 7.0), "SRD-05VDC-SL-C", 1.55, _INK, centre=True)
    draw_text(p, QPointF(relay.center().x(), relay.top() + 9.6), "10A 250VAC", 1.55, _INK, centre=True)
    terminal = QRectF(w / 2 - 8.0, -7.6, 7.6, 15.2)
    _box(p, terminal, 0.5, QColor("#2f6fd0"))
    for i, label in enumerate(("NO", "COM", "NC")):
        c = QPointF(terminal.center().x(), terminal.top() + 2.55 + i * 5.05)
        _disc(p, c, 1.8, QColor("#c9cdd3"), QColor("#6b6f78"), 0.2)
        p.setPen(QPen(QColor("#4a4e56"), 0.35))
        p.drawLine(QPointF(c.x() - 1.2, c.y()), QPointF(c.x() + 1.2, c.y()))
        draw_text(p, QPointF(terminal.left() - 3.0, c.y()), label, 1.5, _INK, bold=True, centre=True)
    _box(p, QRectF(-18.0, 3.5, 3.0, 4.5), 0.3, QColor("#151517"))
    for x, y, across in _RELAY_LAMPS.values():
        _disc(p, QPointF(x, y), across / 2, QColor(_UNLIT_RED))
    for i in range(3):
        _box(p, QRectF(-w / 2 - 3.5, -2.54 + i * 2.54 - 0.32, 5.5, 0.64), 0.05, _GOLD)
    _box(p, QRectF(-w / 2 + 0.6, -3.9, 2.6, 7.8), 0.2, QColor("#141416"))


_MOSFET_LAMP = (-12.6, 8.8, 2.2)


def _draw_mosfet_module(p: QPainter) -> None:
    w, h = 33.5, 25.5
    _box(p, QRectF(-w / 2, -h / 2, w, h), 0.8, QColor("#1b1c20"), QColor("#050506"))
    # The transistor stands at the back, its tab away from the terminals.
    _box(p, QRectF(-7.0, -h / 2 + 1.2, 10.2, 5.2), 0.3, QColor("#b9bec6"), QColor("#7a7f88"))
    _disc(p, QPointF(-1.9, -h / 2 + 3.4), 1.7, QColor("#1b1c20"), QColor("#7a7f88"), 0.2)
    _box(p, QRectF(-7.0, -h / 2 + 6.4, 10.2, 7.4), 0.4, QColor("#26272c"), QColor("#101114"))
    draw_text(p, QPointF(-1.9, -h / 2 + 10.1), "IRF520N", 1.7, _INK, bold=True, centre=True)
    for k in range(3):
        _box(p, QRectF(-4.84 + k * 2.54, -h / 2 + 13.8, 0.8, 3.0), 0.1, _GOLD)
    for k, (first, second) in enumerate((("V+", "V-"), ("VIN", "GND"))):
        terminal = QRectF(w / 2 - 8.2, -11.2 + k * 11.6, 7.8, 10.6)
        _box(p, terminal, 0.5, QColor("#2f6fd0"))
        for i, label in enumerate((first, second)):
            c = QPointF(terminal.center().x(), terminal.top() + 2.8 + i * 5.0)
            _disc(p, c, 1.8, QColor("#c9cdd3"), QColor("#6b6f78"), 0.2)
            p.setPen(QPen(QColor("#4a4e56"), 0.35))
            p.drawLine(QPointF(c.x() - 1.2, c.y()), QPointF(c.x() + 1.2, c.y()))
            draw_text(p, QPointF(terminal.left() - 2.0, c.y()), label, 1.5, _INK, bold=True, centre=True)
    _disc(p, QPointF(*_MOSFET_LAMP[:2]), _MOSFET_LAMP[2] / 2, QColor(_UNLIT_RED))
    for i, label in enumerate(("SIG", "VCC", "GND")):
        y = -2.54 + i * 2.54
        _box(p, QRectF(-w / 2 - 3.5, y - 0.32, 5.5, 0.64), 0.05, _GOLD)
        draw_text(p, QPointF(-w / 2 + 5.3, y), label, 1.4, _INK, bold=True, centre=True)
    _box(p, QRectF(-w / 2 + 0.6, -3.9, 2.6, 7.8), 0.2, QColor("#141416"), QColor("#3c3e45"))


def _relays(channels: int) -> Art:
    """A module of several relays: its header at the left, each relay with its own terminals at the right."""
    w, h = (50.0, 41.0) if channels == 2 else (52.7, 71.5)
    each = (h - 5.0) / channels
    lamps = {str(i + 1): (-8.1, -h / 2 + 2.5 + (i + 0.5) * each + 5.0, 1.8) for i in range(channels)}

    def draw(p: QPainter) -> None:
        _box(p, QRectF(-w / 2, -h / 2, w, h), 0.8, QColor("#1c3f8f"), QColor("#12295e"))
        for i in range(channels):
            y = -h / 2 + 2.5 + (i + 0.5) * each
            relay = QRectF(-3.5, y - 7.75, 19.0, 15.5)
            gradient = QLinearGradient(relay.topLeft(), relay.bottomRight())
            gradient.setColorAt(0, QColor("#3d8ff0"))
            gradient.setColorAt(1, QColor("#1f5fc0"))
            _box(p, relay, 0.8, QBrush(gradient))
            draw_text(p, QPointF(relay.center().x(), y - 3.2), "SONGLE", 2.4, _INK, bold=True, centre=True)
            draw_text(p, QPointF(relay.center().x(), y + 0.6), "SRD-05VDC-SL-C", 1.55, _INK, centre=True)
            draw_text(p, QPointF(relay.center().x(), y + 3.4), f"K{i + 1}", 2.0, _INK, bold=True, centre=True)
            terminal = QRectF(w / 2 - 8.2, y - 7.6, 7.6, 15.2)
            _box(p, terminal, 0.5, QColor("#2f6fd0"))
            for n in range(3):
                c = QPointF(terminal.center().x(), terminal.top() + 2.55 + n * 5.05)
                _disc(p, c, 1.8, QColor("#c9cdd3"), QColor("#6b6f78"), 0.2)
                p.setPen(QPen(QColor("#4a4e56"), 0.35))
                p.drawLine(QPointF(c.x() - 1.2, c.y()), QPointF(c.x() + 1.2, c.y()))
            _box(p, QRectF(-9.8, y - 2.3, 3.4, 4.6), 0.2, QColor("#151517"))
        for x, y, across in lamps.values():
            _disc(p, QPointF(x, y), across / 2, QColor(_UNLIT_RED))
        _side_pins(p, -w / 2, channels + 2)
        _side_names(p, -w / 2 + 2.9, ("GND", *(f"IN{i + 1}" for i in range(channels)), "VCC"))

    return Art(f"relay-module-{channels}", (w + 8.0, h), draw, _side_lands(-w / 2, channels + 2), facing=(-1.0, 0.0),
               upright=True, lamps=lamps, source=f"the common {channels}-channel SRD-05VDC module: {h} x {w} mm")


#: Where a servo's arm turns, in its own frame.
_SERVO_SHAFT = (-5.5, 0.0)


def _servo_body(p: QPainter) -> None:
    w, h = 32.2, 12.2
    _box(p, QRectF(-w / 2, -1.25, w, 2.5), 0.6, QColor("#2f6fd0"))
    for x in (-w / 2 + 2.3, w / 2 - 2.3):
        _disc(p, QPointF(x, 0), 1.0, QColor("#16181d"))
    _box(p, QRectF(-11.1, -h / 2, 22.2, h), 0.8, QColor("#2f6fd0"), QColor("#1a4a90"))
    _disc(p, QPointF(-5.5, 0), 5.8, QColor("#3a7ee0"), QColor("#1a4a90"), 0.2)
    draw_text(p, QPointF(4.5, 0), "SG90", 2.2, _INK, bold=True, centre=True)


def _servo_arm(p: QPainter) -> None:
    # One long arm, so that which way it points can be told from the way opposite.
    _box(p, QRectF(-1.6, -10.5, 3.2, 14.0), 1.6, QColor("#f2f2f2"), QColor("#b8bcc4"), 0.2)
    _disc(p, QPointF(0, 0), 2.4, QColor("#f2f2f2"), QColor("#b8bcc4"), 0.2)
    for y in (-8.6, -6.4, -4.2):
        _disc(p, QPointF(0, y), 0.45, QColor("#8d929b"))


def _draw_servo(p: QPainter) -> None:
    _servo_body(p)
    p.save()
    p.translate(*_SERVO_SHAFT)
    _servo_arm(p)
    p.restore()


def _draw_estop(p: QPainter) -> None:
    # A 22 mm emergency stop: the yellow legend plate and the red mushroom head.
    gradient = QRadialGradient(QPointF(0, 0), 30)
    gradient.setColorAt(0, QColor("#ffd94a"))
    gradient.setColorAt(1, QColor("#e5b300"))
    _disc(p, QPointF(0, 0), 30.0, QBrush(gradient), QColor("#9c7a00"))
    for i, ch in enumerate("EMERGENCY STOP"):
        a = math.radians(-152 + i * (124 / 13))
        p.save()
        p.translate(26.0 * math.cos(a), 26.0 * math.sin(a))
        p.rotate(math.degrees(a) + 90)
        draw_text(p, QPointF(0, 0), ch, 3.4, _DARK_INK, bold=True, centre=True)
        p.restore()
    _disc(p, QPointF(0, 0), 21.5, QColor("#2a2a2c"), QColor("#202020"))
    head = QRadialGradient(QPointF(-6, -7), 26)
    head.setColorAt(0, QColor("#ff6a5c"))
    head.setColorAt(0.45, QColor("#d4231b"))
    head.setColorAt(1, QColor("#7e0f0b"))
    _disc(p, QPointF(0, 0), 20.0, QBrush(head), QColor("#5e0a08"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 70))
    p.drawEllipse(QPointF(-7, -8.5), 6.5, 3.7)


def _draw_pushbutton(p: QPainter) -> None:
    # A 22 mm panel pushbutton: the bezel and a flush cap.
    _disc(p, QPointF(0, 0), 14.5, _across(-14.5, 14.5, _STEEL), QColor("#5d6168"))
    _disc(p, QPointF(0, 0), 11.0, QColor("#2a2a2c"))
    cap = QRadialGradient(QPointF(-3, -4), 14)
    cap.setColorAt(0, QColor("#6adf7a"))
    cap.setColorAt(1, QColor("#1f8a32"))
    _disc(p, QPointF(0, 0), 10.0, QBrush(cap), QColor("#14581f"))


def _draw_toggle(p: QPainter) -> None:
    # A miniature toggle from the front: the nut, the bushing and the bat.
    p.setPen(QPen(QColor("#6b6f78"), 0.25))
    p.setBrush(_across(-5.5, 5.5, _STEEL))
    p.drawPolygon([QPointF(5.5 * math.cos(math.radians(a + 30)), 5.5 * math.sin(math.radians(a + 30)))
                   for a in range(0, 360, 60)])
    _disc(p, QPointF(0, 0), 3.0, _across(-3, 3, _STEEL), QColor("#5d6168"), 0.2)
    _box(p, QRectF(-1.3, -9.5, 2.6, 9.5), 1.3, _across(-1.3, 1.3, _STEEL), QColor("#5d6168"), 0.2)
    for x in (-3.8, 0.0, 3.8):
        _box(p, QRectF(x - 0.9, 6.0, 1.8, 3.6), 0.3, QColor("#c9cdd3"), QColor("#7d828b"), 0.2)


def _hexagon(p: QPainter, radius: float) -> None:
    """A nut from the front, in steel."""
    p.setPen(QPen(QColor("#6b6f78"), 0.25))
    p.setBrush(_across(-radius, radius, _STEEL))
    p.drawPolygon([QPointF(radius * math.cos(math.radians(a + 30)), radius * math.sin(math.radians(a + 30)))
                   for a in range(0, 360, 60)])


def _draw_dpdt(p: QPainter) -> None:
    # The same toggle with two rows of lugs, which show at both ends of its body behind the panel.
    for y in (-10.0, 6.4):
        for x in (-4.7, 0.0, 4.7):
            _box(p, QRectF(x - 1.0, y, 2.0, 3.6), 0.3, QColor("#c9cdd3"), QColor("#7d828b"), 0.2)
    _box(p, QRectF(-6.6, -6.4, 13.2, 12.8), 0.8, QColor("#2b4c8c"), QColor("#1a2f58"))
    _hexagon(p, 5.0)
    _disc(p, QPointF(0, 0), 3.0, _across(-3, 3, _STEEL), QColor("#5d6168"), 0.2)
    _box(p, QRectF(-1.3, -5.6, 2.6, 5.6), 1.3, _across(-1.3, 1.3, _STEEL), QColor("#5d6168"), 0.2)


def _footswitch_lugs() -> list[QPointF]:
    """Lugs 1 to 9 as the maker's bottom view has them: three columns, each numbered upwards."""
    return [QPointF((i // 3 - 1) * 5.3, (1 - i % 3) * 4.8) for i in range(9)]


def _draw_footswitch(p: QPainter) -> None:
    # From behind, where it is wired: the blue body, its nine lugs lying flat, each pole a column.
    _box(p, QRectF(-9.8, -8.5, 19.6, 17.0), 0.8, QColor("#2c5fb0"), QColor("#1a3a70"))
    _box(p, QRectF(-8.4, -7.1, 16.8, 14.2), 0.5, QColor("#a5402f"))
    for y in (-2.4, 2.4):
        _box(p, QRectF(-7.4, y - 0.35, 14.8, 0.7), 0.1, QColor("#7e2c1f"))
    for i, at in enumerate(_footswitch_lugs()):
        _box(p, QRectF(at.x() - 1.3, at.y() - 0.6, 2.6, 1.2), 0.5, _across(at.x() - 1.3, at.x() + 1.3, _STEEL),
             QColor("#6b6f78"), 0.15)
        draw_text(p, QPointF(at.x(), at.y() - 1.35), str(i + 1), 1.3, _INK, centre=True)


def _draw_big_jack(p: QPainter, lugs: Sequence[tuple[float, str]]) -> None:
    # A 6.35 mm jack from the front: the body behind the panel, a nut 12 mm across, the hole for the plug.
    for x, _name in lugs:
        _box(p, QRectF(x - 1.2, 6.6, 2.4, 5.2), 0.5, QColor("#c9cdd3"), QColor("#7d828b"), 0.2)
        _disc(p, QPointF(x, 10.6), 0.6, QColor("#1b1d24"))
    _box(p, QRectF(-7.4, -7.4, 14.8, 14.8), 2.4, QColor("#26282d"), QColor("#0f1013"))
    _hexagon(p, 6.9)
    _disc(p, QPointF(0, 0), 4.5, _across(-4.5, 4.5, _STEEL), QColor("#5d6168"), 0.2)
    _disc(p, QPointF(0, 0), 3.2, QColor("#0c0c0e"))
    for x, name in lugs:
        draw_text(p, QPointF(x, 8.6), name, 1.7, QColor("#1b1d24"), bold=True, centre=True)


def _draw_small_jack(p: QPainter) -> None:
    # A 3.5 mm jack from the front: an 8 mm barrel under a knurled nut.
    for x, name in ((-3.0, "T"), (0.0, "S"), (3.0, "R")):
        _box(p, QRectF(x - 0.9, 3.6, 1.8, 4.6), 0.3, QColor("#c9cdd3"), QColor("#7d828b"), 0.2)
        draw_text(p, QPointF(x, 6.4), name, 1.4, QColor("#1b1d24"), bold=True, centre=True)
    _disc(p, QPointF(0, 0), 4.6, _across(-4.6, 4.6, _STEEL), QColor("#6b6f78"), 0.25)
    p.setPen(QPen(QColor("#8b9099"), 0.25))
    for a in range(0, 360, 15):
        turn = QPointF(math.cos(math.radians(a)), math.sin(math.radians(a)))
        p.drawLine(turn * 3.9, turn * 4.5)
    _disc(p, QPointF(0, 0), 3.0, _across(-3, 3, _STEEL), QColor("#5d6168"), 0.2)
    _disc(p, QPointF(0, 0), 1.8, QColor("#0c0c0e"))


def _draw_small_button(p: QPainter) -> None:
    # E-Switch PS1024AL from the front: the nut on its M7 thread, and a red cap.
    p.setPen(QPen(QColor("#6b6f78"), 0.25))
    p.setBrush(_across(-6.4, 6.4, _STEEL))
    p.drawPolygon([QPointF(6.4 * math.cos(math.radians(a)), 6.4 * math.sin(math.radians(a))) for a in range(0, 360, 60)])
    cap = QRadialGradient(QPointF(-1.6, -1.8), 7.0)
    cap.setColorAt(0, QColor("#ff8a7c"))
    cap.setColorAt(0.5, QColor("#d4231b"))
    cap.setColorAt(1, QColor("#8e120d"))
    _disc(p, QPointF(0, 0), 5.0, QBrush(cap), QColor("#5e0a08"), 0.2)


def _draw_limit_switch(p: QPainter) -> None:
    # Omron V from its side: the case with its two holes, the lever over it and the three tags.
    for x in (-9.0, 0.0, 9.0):
        _box(p, QRectF(x - 1.6, 6.0, 3.2, 7.0), 0.3, _across(x - 1.6, x + 1.6, _STEEL), QColor("#7d828b"), 0.2)
    p.setPen(QPen(QColor("#b9bec6"), 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(-11.0, -8.4), QPointF(14.0, -11.6))
    _box(p, QRectF(5.4, -9.6, 2.8, 2.6), 0.4, QColor("#c4402f"))
    _box(p, QRectF(-13.9, -8.0, 27.8, 15.9), 0.8, QColor("#26282d"), QColor("#0f1013"))
    for x, y in ((-11.1, 5.0), (11.1, -5.2)):
        _disc(p, QPointF(x, y), 1.55, QColor("#5d6168"))
    draw_text(p, QPointF(0, 0.6), "COM  NC  NO", 2.3, _INK, bold=True, centre=True)


def _draw_door_contact(p: QPainter) -> None:
    # The magnet, and under it the switch with its wires: 27 x 14 mm each, a gap apart.
    for y in (-15.5, 0.5):
        _box(p, QRectF(-13.5, y, 27.0, 14.0), 1.4, QColor("#f0efe9"), QColor("#a9a79d"))
        for x in (-9.6, 9.6):
            _disc(p, QPointF(x, y + 7.0), 1.5, QColor("#8d8b82"), QColor("#6b6a63"), 0.2)
    draw_text(p, QPointF(0, -8.5), "MAGNET", 2.3, _DARK_INK, bold=True, centre=True)
    draw_text(p, QPointF(0, 7.5), "MC-38", 2.3, _DARK_INK, bold=True, centre=True)


def _draw_float_switch(p: QPainter) -> None:
    # Stood as it hangs in a tank: the thread its wires leave by, the stem, and the float on it.
    _box(p, QRectF(-2.0, -22.0, 4.0, 34.0), 0.8, _across(-2.0, 2.0, _WHITE_ROUND), QColor("#a9adb4"), 0.2)
    _box(p, QRectF(-9.0, -17.5, 18.0, 15.0), 2.6, _across(-9.0, 9.0, _WHITE_ROUND), QColor("#a9adb4"), 0.25)
    _box(p, QRectF(-3.4, -22.6, 6.8, 1.6), 0.5, QColor("#8d929b"))
    _box(p, QRectF(-7.5, 5.0, 15.0, 3.4), 0.6, _across(-7.5, 7.5, _WHITE_ROUND), QColor("#a9adb4"), 0.2)
    _box(p, QRectF(-4.7, 8.4, 9.4, 13.6), 0.6, _across(-4.7, 4.7, _WHITE_ROUND), QColor("#a9adb4"), 0.2)
    p.setPen(QPen(QColor("#b7bbc2"), 0.25))
    for k in range(8):
        p.drawLine(QPointF(-4.7, 9.6 + k * 1.5), QPointF(4.7, 10.2 + k * 1.5))


#: White plastic, turned.
_WHITE_ROUND = [(0.0, "#b9bdc4"), (0.3, "#ffffff"), (0.7, "#eceef1"), (1.0, "#a7abb3")]


def _draw_panel_led(p: QPainter) -> None:
    _disc(p, QPointF(0, 0), 5.0, _across(-5, 5, _STEEL), QColor("#5d6168"), 0.25)
    lens = QRadialGradient(QPointF(-1, -1.2), 4)
    lens.setColorAt(0, QColor("#ffb0a8"))
    lens.setColorAt(1, QColor("#c8201a"))
    _disc(p, QPointF(0, 0), 3.0, QBrush(lens))


def _draw_uno(p: QPainter) -> None:
    w, h = 68.6, 53.3
    _box(p, QRectF(-w / 2, -h / 2, w, h), 1.6, QColor("#007f86"), QColor("#005a60"))
    for x, y in ((-w / 2 + 14, -h / 2 + 2.5), (-w / 2 + 15.3, h / 2 - 2.5),
                 (w / 2 - 2.6, -h / 2 + 7.6), (w / 2 - 2.6, h / 2 - 7.6)):
        _hole(p, QPointF(x, y), 1.6)
    _box(p, QRectF(-w / 2 - 6.3, -h / 2 + 9.5, 16.0, 12.0), 0.6, _across(0, 1, _STEEL), QColor("#6b6f78"), 0.2)
    _box(p, QRectF(-w / 2 - 1.8, h / 2 - 17.0, 13.7, 9.0), 0.8, QColor("#151517"))
    _pins(p, -w / 2 + 18.0, -h / 2 + 1.6, 10, female=True)
    _pins(p, -w / 2 + 44.0, -h / 2 + 1.6, 8, female=True)
    _pins(p, -w / 2 + 27.5, h / 2 - 1.6, 8, female=True)
    _pins(p, -w / 2 + 50.4, h / 2 - 1.6, 6, female=True)
    chip = QRectF(-w / 2 + 31, h / 2 - 15.5, 35.5, 7.6)
    _box(p, chip.adjusted(-0.6, -1.6, 0.6, 1.6), 0.3, QColor("#e8e3d8"))
    _box(p, chip, 0.4, QColor("#1c1c1f"))
    draw_text(p, chip.center(), "ATMEGA328P", 1.9, QColor("#9ea2aa"), bold=True, centre=True)
    _box(p, QRectF(-w / 2 + 6.5, -h / 2 + 24.5, 6.0, 6.0), 0.5, QColor("#c9ccd2"))
    _disc(p, QPointF(-w / 2 + 9.5, -h / 2 + 27.5), 1.7, QColor("#2a2a2c"))
    draw_text(p, QPointF(w / 2 - 20, -h / 2 + 15), "UNO", 6.0, _INK, bold=True, centre=True)
    draw_text(p, QPointF(w / 2 - 20, -h / 2 + 20.5), "ARDUINO", 2.4, _INK, bold=True, centre=True)


def _uno_lands(n: int) -> list[QPointF]:
    w, h = 68.6, 53.3
    xs = [-w / 2 + 27.5 + i * 2.54 for i in range(8)] + [-w / 2 + 50.4 + i * 2.54 for i in range(6)]
    return [QPointF(xs[i % len(xs)], h / 2 - 1.6) for i in range(n)]


def _estop_lands(n: int) -> list[QPointF]:
    # The contact block is behind the plate; its wires show at the plate's lower rim.
    return [QPointF(x, 29.0) for x in _xs(n, 4.0)]


def _xs(n: int, step: float) -> list[float]:
    return [-(n - 1) / 2 * step + i * step for i in range(n)]


#: Board colours by maker, for a module nobody has drawn: the prefix of its catalog id.
_MAKER_COLOURS: Sequence[tuple[str, str]] = (
    ("adafruit-", "#1c1d20"),
    ("sparkfun-", "#b8262b"),
    ("ky-", "#1e1f24"),
    ("gy-", "#3b2c7e"),
)
_MODULE_BLUE = "#1c3f8f"


def _generic_module(name: str, pins: Sequence[str], catalog_id: str) -> Art:
    """A module the catalog knows and nobody has drawn: its maker's board colour, the header
    its cable plugs into with each pin's name printed beside it -- which is what its own
    silkscreen says -- and its name."""
    count = max(1, len(pins))
    w = max(24.0, count * 2.54 + 10.0)
    h = 20.0
    colour = next((c for prefix, c in _MAKER_COLOURS if catalog_id.startswith(prefix)), _MODULE_BLUE)
    first = -(count - 1) / 2 * 2.54

    def draw(p: QPainter) -> None:
        _module_board(p, w, h, colour)
        _pin_row(p, pins, first, h)
        _chip(p, QPointF(0.0, -0.6), 3.4, 3.4)
        _crumbs(p, (-4.2, -1.6), (-4.2, 0.4), (4.2, -1.6), (4.2, 0.4))
        if catalog_id.startswith("adafruit-") and {"SDA", "SCL"} <= set(pins):
            # The plug a cable with nothing to solder goes into, one at either end.
            for x in (-w / 2, w / 2 - 4.2):
                _box(p, QRectF(x, -3.4, 4.2, 6.0), 0.3, QColor("#e6e2d6"), QColor("#a8a498"), 0.2)
                for k in range(4):
                    _box(p, QRectF(x + 0.9, -1.95 + k, 2.4, 0.3), 0.0, _GOLD)
        draw_text(p, QPointF(0, -h / 2 + 4.4), name, 2.4, _INK, bold=True, centre=True)

    return Art(f"module:{catalog_id}", (w, h), draw,
               lambda n: _cycle([QPointF(first + i * 2.54, h / 2 - 1.6) for i in range(count)], n),
               source="no drawing of this module yet: its header, its pin names and its name")


# Modules with their header along the bottom edge, which is where their cable plugs in.

def _chip(p: QPainter, at: QPointF, w: float, h: float, said: str = "", legs: int = 0) -> None:
    """A black package, its legs out of its left and right sides."""
    for i in range(legs):
        y = at.y() - h / 2 + (i + 0.5) * h / legs
        _box(p, QRectF(at.x() - w / 2 - 0.7, y - 0.2, w + 1.4, 0.4), 0.0, QColor("#c4c8d0"))
    _box(p, QRectF(at.x() - w / 2, at.y() - h / 2, w, h), 0.25, QColor("#1b1b1e"), QColor("#4a4d55"), 0.15)
    if not said:
        return
    size = min(1.5, 0.8 * (w if h <= w else h) / max(text_width_mm(said, 1.0, bold=True), 0.1))
    p.save()
    p.translate(at)
    if h > w:
        p.rotate(-90)
    draw_text(p, QPointF(0, 0), said, size, QColor("#9ea2aa"), bold=True, centre=True)
    p.restore()


def _crumbs(p: QPainter, *at: tuple[float, float]) -> None:
    """The resistors and capacitors nobody looks at: two bright ends and a body."""
    for i, (x, y) in enumerate(at):
        _box(p, QRectF(x - 0.8, y - 0.4, 1.6, 0.8), 0.05, QColor("#c9ccd2"))
        _box(p, QRectF(x - 0.45, y - 0.4, 0.9, 0.8), 0.0, QColor("#a98a62" if i % 2 else "#222226"))


def _screws(p: QPainter, rect: QRectF, ways: int, colour: str = "#2f6fd0") -> None:
    """A screw terminal from above, its ways along the longer side."""
    _box(p, rect, 0.4, QColor(colour), QColor("#1a3f7a"), 0.15)
    level = rect.width() >= rect.height()
    step = (rect.width() if level else rect.height()) / ways
    for i in range(ways):
        c = QPointF(rect.left() + (i + 0.5) * step, rect.center().y()) if level else QPointF(rect.center().x(), rect.top() + (i + 0.5) * step)
        _disc(p, c, 1.5, QColor("#c9cdd3"), QColor("#6b6f78"), 0.2)
        p.setPen(QPen(QColor("#4a4e56"), 0.35))
        p.drawLine(QPointF(c.x() - 1.0, c.y()), QPointF(c.x() + 1.0, c.y()))


def _metal(p: QPainter, rect: QRectF) -> None:
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    for at, colour in ((0.0, "#e4e7eb"), (0.5, "#b4b9c1"), (1.0, "#8a9099")):
        gradient.setColorAt(at, QColor(colour))
    _box(p, rect, 0.4, QBrush(gradient), QColor("#6b6f78"), 0.2)


def _corners(p: QPainter, w: float, h: float, inset: float, radius: float, lower: bool = True) -> None:
    for x in (-w / 2 + inset, w / 2 - inset):
        for y in (-h / 2 + inset, h / 2 - inset) if lower else (-h / 2 + inset,):
            _hole(p, QPointF(x, y), radius)


def _l298n(p: QPainter) -> None:
    _corners(p, 43.0, 43.0, 3.0, 1.5, lower=False)
    sink = QRectF(-12.0, -20.5, 24.0, 15.5)
    _box(p, sink, 0.3, QColor("#1a1b1e"), QColor("#303238"), 0.2)
    for i in range(8):
        _box(p, QRectF(-11.0 + i * 2.9, -20.0, 1.5, 12.5), 0.1, QColor("#3b3e45"))
    _chip(p, QPointF(0.0, -4.2), 19.6, 4.4, "L298N")
    for side in (-1, 1):
        _screws(p, QRectF(side * 17.2 - 3.8, -7.5, 7.6, 10.2), 2)
        _disc(p, QPointF(side * 8.0, 5.6), 3.3, QColor("#2a2b2f"), QColor("#c9cdd3"), 0.4)
    _screws(p, QRectF(-20.0, 13.5, 15.2, 7.6), 3)
    _disc(p, QPointF(0.0, 9.0), 0.7, QColor("#ff3b30"))


def _uln2003(p: QPainter) -> None:
    _corners(p, 32.0, 35.0, 2.5, 1.4)
    _box(p, QRectF(-6.7, -16.5, 13.4, 5.8), 0.3, QColor("#f0f0ea"), QColor("#c4c4ba"), 0.2)
    for i in range(5):
        _box(p, QRectF(-5.4 + i * 2.5, -14.6, 0.8, 2.6), 0.0, _GOLD)
    _chip(p, QPointF(0.0, -1.2), 19.3, 6.4, "ULN2003APG")
    for i, x in enumerate((-9.0, -3.0, 3.0, 9.0)):
        _disc(p, QPointF(x, 6.2), 1.3, QColor("#e0564c"), QColor("#8c2a24"), 0.15)
        draw_text(p, QPointF(x, -7.0), "ABCD"[i], 1.5, _INK, bold=True, centre=True)


def _rc522(p: QPainter) -> None:
    _corners(p, 40.0, 60.0, 3.2, 1.5)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for i in range(4):
        p.setPen(QPen(QColor("#7fa0e8"), 0.55))
        p.drawRoundedRect(QRectF(-17.5 + i * 1.1, -23.5 + i * 1.1, 35.0 - i * 2.2, 33.0 - i * 2.2), 2.4, 2.4)
    draw_text(p, QPointF(0.0, -7.0), "RFID-RC522", 3.4, _INK, bold=True, centre=True)
    _chip(p, QPointF(-3.0, 17.0), 5.0, 5.0, "MFRC522")
    _metal(p, QRectF(5.0, 14.8, 10.5, 4.3))
    _crumbs(p, (-10.0, 14.0), (-10.0, 17.0), (-10.0, 20.0), (3.0, 12.6), (8.0, 12.6))


def _bluetooth(name: str) -> Callable[[QPainter], None]:
    def draw(p: QPainter) -> None:
        _box(p, QRectF(-6.5, -17.8, 13.0, 27.0), 0.2, QColor("#1f7a3e"), QColor("#125228"), 0.2)
        p.setPen(QPen(_GOLD, 0.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        # The aerial: a track folded back and forth at the far end.
        p.drawPolyline([QPointF(-5.2 + (i // 2) * 1.7, -16.8 if (i // 2 + i) % 2 else -13.2) for i in range(14)])
        _chip(p, QPointF(0.0, -6.4), 6.0, 6.0, "BC417")
        _chip(p, QPointF(0.0, 3.0), 5.6, 7.4, "", legs=6)
        for i in range(12):
            for x in (-6.5, 6.5):
                _box(p, QRectF(x - 0.55, -10.6 + i * 1.5, 1.1, 0.8), 0.1, _GOLD)
        draw_text(p, QPointF(0.0, 10.9), name, 1.8, _INK, bold=True, centre=True)
    return draw


def _gps(p: QPainter) -> None:
    # The receiver under its shield; its aerial is a square of ceramic on a lead of its own.
    _metal(p, QRectF(-8.0, -12.0, 12.2, 16.0))
    draw_text(p, QPointF(-1.9, -6.6), "NEO-6M", 2.2, _DARK_INK, bold=True, centre=True)
    draw_text(p, QPointF(-1.9, -2.8), "GPS", 2.6, _DARK_INK, bold=True, centre=True)
    _disc(p, QPointF(8.4, -11.0), 1.3, _GOLD)
    _disc(p, QPointF(8.4, -11.0), 0.5, QColor("#f4f4f4"))
    _coin(p, QPointF(8.4, -2.6), 2.4)
    _chip(p, QPointF(8.4, 4.6), 3.6, 4.4, "", legs=4)


def _hc12(p: QPainter) -> None:
    _metal(p, QRectF(-6.0, -9.5, 12.0, 11.5))
    draw_text(p, QPointF(0.0, -5.2), "HC-12", 2.4, _DARK_INK, bold=True, centre=True)
    draw_text(p, QPointF(0.0, -2.2), "433 MHz", 1.4, _DARK_INK, centre=True)
    _disc(p, QPointF(5.0, -11.8), 1.0, _GOLD)
    _disc(p, QPointF(-4.4, -11.8), 1.1, _GOLD)


def _coin(p: QPainter, at: QPointF, radius: float) -> None:
    _box(p, QRectF(at.x() - radius - 1.0, at.y() - 3.0, 2 * radius + 2.0, 6.0), 0.3, QColor("#c9a94a"))
    gradient = QRadialGradient(QPointF(at.x() - radius / 3, at.y() - radius / 3), radius * 1.4)
    for where, colour in ((0.0, "#f2f4f6"), (0.6, "#bcc1c8"), (1.0, "#8a9099")):
        gradient.setColorAt(where, QColor(colour))
    _disc(p, at, radius, QBrush(gradient), QColor("#6b6f78"), 0.3)
    draw_text(p, QPointF(at.x(), at.y() - 1.5), "+", 3.6, QColor("#5a5e66"), bold=True, centre=True)
    draw_text(p, QPointF(at.x(), at.y() + 2.2), "3V", 2.4, QColor("#5a5e66"), bold=True, centre=True)


def _ds3231(p: QPainter) -> None:
    _corners(p, 22.0, 38.0, 2.4, 1.2, lower=False)
    _chip(p, QPointF(0.0, -6.0), 7.5, 10.3, "DS3231", legs=8)
    _chip(p, QPointF(-3.0, 5.6), 3.9, 4.9, "24C32", legs=4)
    _disc(p, QPointF(6.0, 3.6), 0.6, QColor("#ff3b30"))
    _crumbs(p, (6.0, 5.6), (6.0, 7.2), (3.2, 3.2), (8.2, -4.0), (-8.2, -4.0))
    draw_text(p, QPointF(0.0, -14.8), "RTC", 2.6, _INK, bold=True, centre=True)


def _tiny_rtc(p: QPainter) -> None:
    _coin(p, QPointF(-2.5, -3.6), 8.4)
    _chip(p, QPointF(10.0, -7.0), 3.9, 4.9, "DS1307", legs=4)
    _metal(p, QRectF(8.8, -1.8, 2.4, 6.2))


_TFT_GLASS = QRectF(-14.8, -22.6, 29.6, 36.8)
_TFT_LARGE_GLASS = QRectF(-22.0, -34.0, 44.0, 58.5)
_NOKIA_GLASS = QRectF(-18.0, -14.6, 36.0, 26.0)


def _tft(p: QPainter) -> None:
    _corners(p, 34.0, 56.0, 2.4, 1.4)
    _box(p, QRectF(-16.6, -24.0, 33.2, 40.5), 0.4, QColor("#e9ebee"), QColor("#b8bcc4"), 0.2)
    _box(p, _TFT_GLASS, 0.2, QColor("#101216"))
    draw_text(p, QPointF(0.0, -5.5), "128 × 160", 2.6, QColor("#4b515b"), bold=True, centre=True)


def _tft_large(p: QPainter) -> None:
    _corners(p, 52.0, 84.0, 2.6, 1.4, lower=False)
    _box(p, QRectF(-25.2, -36.8, 50.4, 69.0), 0.4, QColor("#e9ebee"), QColor("#b8bcc4"), 0.2)
    _box(p, _TFT_LARGE_GLASS, 0.2, QColor("#101216"))
    draw_text(p, QPointF(0.0, -5.0), "240 × 320", 3.6, QColor("#4b515b"), bold=True, centre=True)


def _nokia(p: QPainter) -> None:
    _corners(p, 43.6, 45.0, 2.4, 1.3)
    _metal(p, QRectF(-20.0, -17.4, 40.0, 33.0))
    _box(p, _NOKIA_GLASS, 0.6, QColor("#8fa38a"), QColor("#56624f"), 0.3)
    draw_text(p, QPointF(0.0, -1.6), "84 × 48", 3.0, QColor("#5d6d59"), bold=True, centre=True)


def _micro_sd(p: QPainter) -> None:
    _corners(p, 24.0, 42.0, 2.4, 1.2, lower=False)
    _metal(p, QRectF(-7.2, -20.6, 14.4, 15.4))
    _box(p, QRectF(-5.5, -21.6, 11.0, 3.0), 0.3, QColor("#1b1b1e"))
    draw_text(p, QPointF(0.0, -11.0), "microSD", 2.0, _DARK_INK, bold=True, centre=True)
    _chip(p, QPointF(-4.0, 2.4), 3.9, 6.2, "", legs=7)
    _chip(p, QPointF(5.0, 2.4), 3.5, 6.5, "1117")
    _crumbs(p, (-4.0, -2.6), (5.0, -2.6), (-4.0, 8.0), (5.0, 8.0))


def _hot(p: QPainter) -> None:
    _screws(p, QRectF(-5.1, -13.4, 10.2, 7.6), 2)
    draw_text(p, QPointF(-5.9, -4.4), "+", 2.0, _INK, bold=True, centre=True)
    draw_text(p, QPointF(5.9, -4.4), "-", 2.0, _INK, bold=True, centre=True)
    _chip(p, QPointF(0.0, 0.2), 3.9, 4.9, "6675", legs=4)
    _crumbs(p, (-5.4, 1.2), (5.4, 1.2))


def _ftdi(p: QPainter) -> None:
    _metal(p, QRectF(-3.9, -19.5, 7.8, 9.0))
    _chip(p, QPointF(0.0, -1.4), 5.3, 10.2, "FT232RL", legs=14)
    for x, colour in ((-6.4, "#57d06a"), (6.4, "#ff3b30")):
        _disc(p, QPointF(x, -8.0), 0.7, QColor(colour))
    _crumbs(p, (-6.6, -3.0), (-6.6, 1.0), (6.6, -3.0), (6.6, 1.0))


def _touch(p: QPainter) -> None:
    _corners(p, 24.0, 24.0, 2.2, 1.0)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(_INK, 0.35))
    for radius in (6.6, 5.6):
        p.drawEllipse(QPointF(0.0, -2.6), radius, radius)
    draw_text(p, QPointF(0.0, -2.6), "TOUCH", 1.9, _INK, bold=True, centre=True)


def _tiny_sensor(name: str) -> Callable[[QPainter], None]:
    def draw(p: QPainter) -> None:
        _metal(p, QRectF(-1.25, -3.7, 2.5, 2.5))
        _disc(p, QPointF(-0.6, -3.0), 0.22, QColor("#26282c"))
        _crumbs(p, (-3.4, -3.2), (3.4, -3.2), (3.4, -1.8))
        draw_text(p, QPointF(-4.6, -4.8), name, 1.0, _INK, bold=True)
    return draw


def _soil(p: QPainter) -> None:
    """A probe of two gold fingers, pointing away from its header."""
    for x in (-7.62, 7.62):
        _box(p, QRectF(x - 3.81, -26.7, 7.62, 40.6), 0.3, QColor("#d9b04a"))
        _box(p, QRectF(x - 1.27, -30.4, 2.54, 4.0), 0.3, QColor("#d9b04a"))
        _hole(p, QPointF(x * 8.89 / 7.62, 27.0), 1.7)
    _chip(p, QPointF(0.0, 20.0), 1.4, 2.9)
    _crumbs(p, (-2.6, 20.0), (2.6, 20.0))


def _servo_driver(p: QPainter) -> None:
    _corners(p, 25.5, 62.5, 2.8, 1.3)
    for i in range(16):
        y = -24.4 + i * 2.54 + (i // 4) * 1.4
        for k, colour in enumerate(("#e0b83a", "#c8322a", "#1b1b1e")):
            c = QPointF(4.4 + k * 2.54, y)
            _box(p, QRectF(c.x() - 1.2, c.y() - 1.2, 2.4, 2.4), 0.15, QColor(colour))
            _box(p, QRectF(c.x() - 0.32, c.y() - 0.32, 0.64, 0.64), 0.05, QColor("#e8dcae"))
    _chip(p, QPointF(-6.4, 4.0), 4.4, 9.7, "PCA9685", legs=14)
    _screws(p, QRectF(-11.6, -14.0, 7.6, 10.2), 2)
    _crumbs(p, (-6.4, 12.0), (-6.4, 14.0))


def _lora(p: QPainter) -> None:
    _corners(p, 29.0, 25.4, 2.4, 1.2, lower=False)
    _box(p, QRectF(-8.0, -11.0, 16.0, 16.0), 0.2, QColor("#1f7a3e"), QColor("#125228"), 0.2)
    _metal(p, QRectF(-6.8, -9.6, 13.6, 11.6))
    draw_text(p, QPointF(0.0, -4.0), "RFM9x", 2.6, _DARK_INK, bold=True, centre=True)


@dataclass(frozen=True, slots=True)
class _Drawn:
    """A module somebody has drawn: its board, and what stands on it over its header."""

    size: tuple[float, float]
    colour: str
    parts: Callable[[QPainter], None]
    source: str
    #: The middle of its header, along its bottom edge.
    header: float = 0.0
    #: A display's glass, which the simulation lights up.
    window: QRectF | None = None


_DRAWN: Mapping[str, _Drawn] = {
    "l298n-board": _Drawn((43.0, 43.0), "#b3242a", _l298n, "the common L298N board: 43 x 43 mm", 11.5),
    "uln2003-board": _Drawn((32.0, 35.0), "#1f6b3a", _uln2003, "the common ULN2003 board: 35 x 32 mm"),
    "rc522-module": _Drawn((40.0, 60.0), "#1c3f8f", _rc522, "the common RC522 module: 60 x 40 mm"),
    "hc-05": _Drawn((15.6, 37.5), "#1c3f8f", _bluetooth("HC-05"), "the ZS-040 board: 37 x 15 mm"),
    "gy-neo6mv2": _Drawn((25.0, 35.0), "#1b4fa3", _gps, "the common GY-NEO6MV2 board, about 25 x 35 mm"),
    "hc-06": _Drawn((15.6, 37.5), "#1c3f8f", _bluetooth("HC-06"), "the ZS-040 board: 37 x 15 mm"),
    "hc-12": _Drawn((14.4, 27.8), "#1c3f8f", _hc12, "HC-12 manual: 27.8 x 14.4 mm"),
    "ds3231-rtc": _Drawn((22.0, 38.0), "#1c3f8f", _ds3231, "the ZS-042 board: 38 x 22 mm"),
    "ds1307-tiny-rtc": _Drawn((28.0, 27.0), "#1c3f8f", _tiny_rtc, "the common Tiny RTC board: 28 x 27 mm"),
    "st7735-tft-18": _Drawn((34.0, 56.0), "#b3242a", _tft, "the common 1.8 inch module: 56 x 34 mm",
                            window=_TFT_GLASS),
    "adafruit-ili9341-tft": _Drawn((52.0, 84.0), "#1c1d20", _tft_large, "Adafruit 1770: about 84 x 52 mm",
                                   window=_TFT_LARGE_GLASS),
    "nokia-5110": _Drawn((43.6, 45.0), "#b3242a", _nokia, "the common 5110 module: 45 x 43 mm",
                          window=_NOKIA_GLASS),
    "micro-sd-module": _Drawn((24.0, 42.0), "#1c3f8f", _micro_sd, "the common micro SD module: 42 x 24 mm"),
    "max6675-module": _Drawn((15.0, 25.0), "#1c3f8f", _hot, "the common MAX6675 module: 25 x 15 mm"),
    "ftdi-basic": _Drawn((17.8, 37.0), "#b8262b", _ftdi, "an FT232RL board with its 6-pin header: about 37 x 18 mm"),
    "ttp223-touch": _Drawn((24.0, 24.0), "#1c3f8f", _touch, "the common TTP223B module: 24 x 24 mm"),
    "sparkfun-soil-moisture-cable": _Drawn(
        (22.86, 60.96), "#c8262c", _soil, "SparkFun's Eagle board for SEN-13322: 22.86 x 60.96 mm"),
    "gy-bmp280": _Drawn((15.6, 11.8), "#3b2c7e", _tiny_sensor("BMP280"), "the common GY-BMP280: 15 x 12 mm"),
    "gy-bme280": _Drawn((13.0, 11.8), "#3b2c7e", _tiny_sensor("BME280"), "the common GY-BME280: 13 x 10 mm"),
    "gy-bme280-3v3": _Drawn((15.6, 11.8), "#3b2c7e", _tiny_sensor("BME280"), "the common GY-BME280-3.3: 15 x 12 mm"),
    "pca9685-servo-driver": _Drawn((25.5, 62.5), "#1c3f8f", _servo_driver, "Adafruit 815: 62.5 x 25.4 mm"),
    "adafruit-rfm9x-lora": _Drawn((29.0, 25.4), "#1c1d20", _lora, "Adafruit 3072: 29 x 25 mm"),
}


def _drawn_module(drawn: _Drawn, pins: Sequence[str], catalog_id: str) -> Art:
    w, h = drawn.size
    count = max(1, len(pins))
    first = drawn.header - (count - 1) / 2 * 2.54

    def draw(p: QPainter) -> None:
        _module_board(p, w, h, drawn.colour, holes=False)
        drawn.parts(p)
        _pin_row(p, pins, first, h)

    return Art(f"module:{catalog_id}", (w, h), draw,
               lambda n: _cycle([QPointF(first + i * 2.54, h / 2 - 1.6) for i in range(count)], n),
               source=drawn.source, window=drawn.window)


def _pin_row(p: QPainter, pins: Sequence[str], first: float, h: float) -> None:
    """The header along a module's bottom edge, each pin's name printed over it."""
    _pins(p, first, h / 2 - 1.6, max(1, len(pins)), female=False)
    for i, pin in enumerate(pins):
        p.save()
        p.translate(first + i * 2.54, h / 2 - 3.4)
        p.rotate(-90)
        draw_text(p, QPointF(0, 0), pin, 1.15, _INK, bold=True)
        p.restore()


def _generic_thing(name: str) -> Art:
    w, h = max(20.0, text_width_mm(name, 2.0, bold=True) + 6.0), 14.0

    def draw(p: QPainter) -> None:
        _box(p, QRectF(-w / 2, -h / 2, w, h), 2.0, QColor("#3a3d44"), QColor("#5a5e66"))
        draw_text(p, QPointF(0, 0), name, 2.0, _INK, bold=True, centre=True)

    return Art("thing", (w, h), draw, lambda n: [QPointF(x, h / 2) for x in _xs(n, 2.54)],
               alike=True, source="no idea what it is: a box with its name")


def _holder(cells: int) -> Art:
    # Its two leads leave from the first cell and the last; those of one cell, from its two sides.
    out = max(4.0, (cells - 1) * _CELL_STEP / 2)
    return Art(f"battery-aa-{cells}", (cells * _CELL_STEP + _HOLDER_RIM, 57.5), lambda p: _draw_aa_holder(p, cells),
               lambda n: _cycle([QPointF(-out, 28.0), QPointF(out, 28.0)], n), alike=True,
               source=f"{cells} AA cells side by side, 14.5 x 50.5 mm each")


#: A battery of one to four round cells, which is most of them that are not a 9 V block.
HOLDERS: Mapping[int, Art] = {cells: _holder(cells) for cells in range(1, 5)}


#: The things the catalog sells, by catalog id. Sizes are the maker's where ``source`` names
#: one and the common part's otherwise.
BY_CATALOG_ID: Mapping[str, Art] = {
    "battery-9v-clip": Art("battery-9v", (26.5, 48.5), _draw_battery_9v,
                           # The plus on the side of the round stud, which is a 9 V block's plus.
                           lambda n: _cycle([QPointF(2.0, 24.0), QPointF(-2.0, 24.0)], n),
                           source="IEC 6LR61 (PP3): 48.5 x 26.5 x 17.5 mm"),
    # Two to four cells: three where nobody says, which is what the simulation takes it for.
    "battery-aa-holder": HOLDERS[3],
    "battery-18650-holder": Art("battery-18650", (21.0, 77.0), _draw_18650_holder,
                                lambda n: _cycle([QPointF(-4.0, 37.5), QPointF(4.0, 37.5)], n), alike=True,
                                source="IEC 61960 18650: 18 x 65 mm, in the common one-cell holder"),
    "battery-lipo": Art("battery-lipo", (34.0, 50.0), _draw_lipo,
                        lambda n: _cycle([QPointF(-2.0, 24.0), QPointF(2.0, 24.0)], n), alike=True,
                        source="a 1000 mAh cell, about 34 x 50 mm; they are sold in every size"),
    "usb-c-panel": Art("usb-c", (26.0, 16.0), _draw_usb_c,
                       lambda n: _cycle([QPointF(-3.0, 7.8), QPointF(3.0, 7.8)], n), lettered=False, alike=True,
                       source="USB Type-C receptacle, 8.94 x 3.2 mm, on the common two-screw plate"),
    "dc-jack-panel": Art("dc-jack", (13.0, 20.0), _draw_dc_jack,
                         lambda n: _cycle([QPointF(-3.0, 9.8), QPointF(3.0, 9.8)], n), lettered=False, alike=True,
                         source="5.5 x 2.1 mm panel jack on an M8 thread"),
    "dc-jack-pedal": Art("dc-jack", (13.0, 20.0), _draw_dc_jack,
                         lambda n: _cycle([QPointF(-3.0, 9.8), QPointF(3.0, 9.8)], n), lettered=False, alike=True,
                         source="5.5 x 2.1 mm panel jack on an M8 thread"),
    "footswitch-3pdt": Art("footswitch", (19.6, 17.0), _draw_footswitch,
                           lambda n: _cycle(_footswitch_lugs(), n), upright=True,
                           source="Aion FX 3PDT stomp switch: 19.6 x 17 mm, lugs 5.3 x 4.8 mm apart"),
    "toggle-dpdt": Art("toggle-dpdt", (13.2, 20.0), _draw_dpdt,
                       lambda n: _cycle([QPointF(x, y) for y in (9.6, -9.6) for x in (-4.7, 0.0, 4.7)], n),
                       lettered=False, source="NKK M2022: a 13.2 x 12.8 mm body on a 6 mm bushing"),
    "jack-6m35-mono": Art("jack-6m35-mono", (14.8, 23.6), lambda p: _draw_big_jack(p, ((-3.6, "T"), (3.6, "S"))),
                          lambda n: _cycle([QPointF(-3.6, 11.4), QPointF(3.6, 11.4)], n),
                          source="Lumberg KLB 3: 14.8 x 14.75 mm body, M9 thread, its lugs brought to one side"),
    "jack-6m35-stereo": Art("jack-6m35-stereo", (14.8, 23.6),
                            lambda p: _draw_big_jack(p, ((-4.8, "T"), (0.0, "R"), (4.8, "S"))),
                            lambda n: _cycle([QPointF(-4.8, 11.4), QPointF(0.0, 11.4), QPointF(4.8, 11.4)], n),
                            source="Lumberg KLB 3: 14.8 x 14.75 mm body, M9 thread, its lugs brought to one side"),
    "jack-3m5-stereo": Art("jack-3m5", (9.2, 16.4), _draw_small_jack,
                           lambda n: _cycle([QPointF(-3.0, 7.9), QPointF(3.0, 7.9), QPointF(0.0, 7.9)], n),
                           source="Lumberg KLB 4: 8 mm barrel, its contacts 6.35 mm apart"),
    "pot-panel": Art("pot", (16.0, 23.0), _draw_pot,
                     lambda n: _cycle([QPointF(-5.0, 11.6), QPointF(0.0, 11.6), QPointF(5.0, 11.6)], n),
                     lettered=False, source="Alpha RV16: 16 mm body, M7 bushing, 6 mm shaft"),
    "dc-motor-130": Art("motor-130", (20.1, 41.0), _draw_motor_130,
                        lambda n: _cycle([QPointF(-5.0, 18.4), QPointF(5.0, 18.4)], n), lettered=False, alike=True,
                        source="Mabuchi FA-130: 20.1 x 15.1 x 25.1 mm can, 2 mm shaft"),
    "water-pump-3v": Art("water-pump", (33.6, 47.1), _draw_pump,
                         lambda n: _cycle([QPointF(-5.8, 22.8), QPointF(-3.9, 22.8)], n), lettered=False, alike=True,
                         source="the drawing on Adafruit's page for its 4546: 42.6 x 23.9 mm, its pipe 9.75 mm long"),
    "vibration-motor": Art("vibration-motor", (10.0, 13.0), _draw_vibration_motor,
                           lambda n: _cycle([QPointF(-1.1, 6.2), QPointF(1.1, 6.2)], n), lettered=False, alike=True,
                           source="the data sheet of Adafruit's 1201: 10 mm across"),
    **dict.fromkeys(("fan-5v", "fan-12v"), Art(
        "fan-40", (40.0, 40.0), _draw_fan, lambda n: _cycle([QPointF(-13.0, 19.6), QPointF(-11.2, 19.6)], n), lettered=False, alike=True,
        arm=Arm((0.0, 0.0), _fan_blades, _fan_frame, spins=True, reach=19.5),
        source="Orion Fans OD4010: 40 x 40 mm, its holes 32 mm apart")),
    "solenoid-lock-12v": Art("solenoid-lock", (42.0, 67.5), _draw_solenoid_lock,
                             lambda n: _cycle([QPointF(-1.6, 33.4), QPointF(1.6, 33.4)], n), lettered=False, alike=True,
                             arm=Arm(_LOCK_MOUTH, _lock_bolt, _lock_body, goes_in=True),
                             source="the drawing on Adafruit's page for its 1512"),
    "solenoid-valve-12v": Art("solenoid-valve", (85.0, 41.0), _draw_solenoid_valve,
                              lambda n: _cycle([QPointF(-7.5, 20.0), QPointF(7.5, 20.0)], n), lettered=False, alike=True,
                              source="the drawing on Adafruit's page for its 997"),
    "push-button-panel": Art("push-button-panel", (12.8, 12.8), _draw_small_button,
                             lambda n: [QPointF(x, 5.4) for x in _xs(n, 4.0)], upright=True, round_lands=True, alike=True,
                             source="E-Switch PS1024AL: a 10 mm cap on an M7 thread"),
    "limit-switch": Art("limit-switch", (27.8, 26.0), _draw_limit_switch,
                        lambda n: _cycle([QPointF(-9.0, 12.6), QPointF(0.0, 12.6), QPointF(9.0, 12.6)], n), lettered=False,
                        source="Omron V: 27.8 x 15.9 x 10.3 mm"),
    "door-contact": Art("door-contact", (27.0, 31.0), _draw_door_contact,
                        lambda n: _cycle([QPointF(-2.0, 14.3), QPointF(2.0, 14.3)], n), lettered=False, alike=True,
                        source="MC-38: a switch and a magnet of 27 x 14 x 8 mm"),
    "float-switch": Art("float-switch", (18.0, 45.2), _draw_float_switch,
                        lambda n: _cycle([QPointF(-1.6, 21.8), QPointF(1.6, 21.8)], n), lettered=False, alike=True,
                        source="the common small vertical float switch, about 45 mm: no maker's drawing found"),
    "piezo-disc-7bb": Art("piezo", (27.0, 27.0), _draw_piezo,
                          lambda n: _cycle([QPointF(0.0, 6.0), QPointF(0.0, 11.4)], n), upright=True, round_lands=True,
                          source="Murata 7BB-27-4: 27 mm plate, 19.7 mm element"),
    "speaker-40mm": Art("speaker", (40.0, 43.2), _draw_speaker,
                        lambda n: _cycle([QPointF(-3.4, 20.0), QPointF(3.4, 20.0)], n), lettered=False, alike=True,
                        source="Adafruit 3968: 40 mm across"),
    "tp4056-module": Art("tp4056", (28.0, 17.0), _draw_tp4056,
                         lambda n: _cycle([QPointF(-11.0, -6.5), QPointF(-11.0, 6.5), QPointF(11.0, -6.5),
                                           QPointF(11.0, 6.5), QPointF(11.0, -2.17), QPointF(11.0, 2.17)], n),
                         facing=(1.0, 0.0), source="the common TP4056 module with protection: 26 x 17 mm"),
    "mt3608-boost": Art("mt3608", (37.0, 17.0), lambda p: _draw_boost(p, 37.0, 17.0, 7.0),
                        lambda n: _cycle([QPointF(-16.3, -5.9), QPointF(-16.3, 5.9),
                                          QPointF(16.3, -5.9), QPointF(16.3, 5.9)], n),
                        facing=(0.0, 1.0), source="the common MT3608 module: 37 x 17 mm"),
    "xl6009-boost": Art("xl6009", (43.0, 21.0), lambda p: _draw_boost(p, 43.0, 21.0, 12.0),
                        lambda n: _cycle([QPointF(-19.3, -7.9), QPointF(-19.3, 7.9),
                                          QPointF(19.3, -7.9), QPointF(19.3, 7.9)], n),
                        facing=(0.0, 1.0), source="the common XL6009 module: 43 x 21 mm"),
    "ams1117-33-module": Art("ams1117", (26.0, 11.0), _draw_ams1117,
                             lambda n: _cycle([QPointF(-11.0, -3.81 + i * 2.54) for i in range(4)], n),
                             facing=(-1.0, 0.0), source="the common AMS1117 module: 26 x 11 mm"),
    "lcd-1602-i2c": Art("lcd-1602", (89.0, 36.0), _draw_lcd_1602,
                        lambda n: _cycle([QPointF(-44.0, -3.81 + i * 2.54) for i in range(4)], n),
                        facing=(-1.0, 0.0), upright=True, source="1602 character LCD: 80 x 36 mm",
                        window=QRectF(-32.2, -7.7, 64.5, 15.4)),
    "tm1637-display": Art("tm1637", (50.0, 24.0), _draw_clock, _side_lands(-21.0, 4),
                          facing=(-1.0, 0.0), upright=True,
                          source="the common TM1637 clock module: 42 x 24 mm, its 0.36 inch display 30 x 14 mm",
                          window=_CLOCK_FACE),
    "max7219-matrix": Art("max7219", (58.0, 32.4), _draw_matrix, _side_lands(-25.0, 5),
                          facing=(-1.0, 0.0), upright=True,
                          source="the common MAX7219 module: 50 x 32 mm, its 1088AS matrix 32 x 32 mm",
                          window=_MATRIX_FACE),
    "max7219-matrix-4": Art("max7219-4", (137.0, 32.4), _draw_long_matrix,
                            lambda n: _cycle([QPointF(68.4, -5.08 + i * 2.54) for i in range(5)], n),
                            facing=(1.0, 0.0), upright=True,
                            source="FC-16 module, four 1088AS matrices of 32 x 32 mm: 128 x 32 mm",
                            window=_LONG_FACE),
    "keypad-4x4": Art("keypad", (69.0, 94.0), _draw_keypad,
                      lambda n: _cycle([QPointF(8.89 - i * 2.54, 47.0) for i in range(8)], n),
                      upright=True, source="the common 4 x 4 membrane keypad: 69 x 77 mm and its tail"),
    "ky-040-encoder": Art("ky-040", (34.0, 19.0), _draw_encoder, _side_lands(-13.0, 5),
                          facing=(-1.0, 0.0), upright=True, source="Joy-IT KY-040: 26 x 19 mm"),
    "ky-023-joystick": Art("ky-023", (42.0, 26.0), _draw_joystick, _side_lands(-17.0, 5),
                           facing=(-1.0, 0.0), upright=True, source="Joy-IT KY-023: 34 x 26 mm"),
    **{id_: _colour_led(id_) for id_ in _COLOUR_LEDS},
    "ws2812b-strip": strip(8),
    "relay-module-1ch": Art("relay-module", (57.0, 26.0), _draw_relay_module,
                            lambda n: _cycle([QPointF(-28.5, -2.54 + i * 2.54) for i in range(3)], n),
                            facing=(-1.0, 0.0), upright=True, lamps=_RELAY_LAMPS,
                            source="the common 1-channel SRD-05VDC module: 50 x 26 mm"),
    "irf520-module": Art("mosfet-module", (40.5, 25.5), _draw_mosfet_module,
                         lambda n: _cycle([QPointF(-20.25, -2.54 + i * 2.54) for i in range(3)], n),
                         facing=(-1.0, 0.0), upright=True, lamp=_MOSFET_LAMP,
                         source="ShillehTek DS-NA078: 33.5 x 25.5 mm; the rest from its picture"),
    "relay-module-2ch": _relays(2),
    "relay-module-4ch": _relays(4),
    "servo-header": Art("servo", (32.2, 22.0), _draw_servo,
                        lambda n: _cycle([QPointF(-1.0 + i, 6.1) for i in range(3)], n),
                        arm=Arm(_SERVO_SHAFT, _servo_arm, _servo_body),
                        source="TowerPro SG90: 22.2 x 11.8 mm body, 32.2 mm over the tabs"),
}

#: Things a part on wires is, by what it is called, for parts the catalog did not supply.
BY_SYMBOL: Mapping[str, Art] = {
    "battery": BY_CATALOG_ID["battery-9v-clip"],
    "jack": BY_CATALOG_ID["dc-jack-panel"],
    "potentiometer": BY_CATALOG_ID["pot-panel"],
    "motor": BY_CATALOG_ID["dc-motor-130"],
    "buzzer": BY_CATALOG_ID["piezo-disc-7bb"],
    "button": Art("pushbutton", (29.0, 29.0), _draw_pushbutton,
                  lambda n: [QPointF(x, 14.0) for x in _xs(n, 4.0)], upright=True, round_lands=True, alike=True,
                  source="a 22 mm panel pushbutton: 29 mm bezel"),
    "switch": Art("toggle", (11.0, 20.0), _draw_toggle,
                  lambda n: _cycle([QPointF(-3.8, 9.6), QPointF(0.0, 9.6), QPointF(3.8, 9.6)], n),
                  lettered=False, source="a miniature toggle on a 6 mm bushing"),
    "led": Art("panel-led", (10.0, 10.0), _draw_panel_led,
               lambda n: [QPointF(x, 5.0) for x in _xs(n, 2.54)], upright=True, round_lands=True,
               source="a 5 mm LED in a chrome bezel"),
}


def round_cells(value: str) -> int | None:
    """How many round cells make the battery a value names, where up to four do: "3V", "4.5",
    "3xAA". None for a coin or a lithium cell, which says so, and for any other voltage."""
    volts = cell_volts(value)
    if volts is None or re.search(r"CR\d|LI", value, re.IGNORECASE):
        return None
    cells = volts / 1.5
    return int(cells) if cells in HOLDERS else None


#: Words in a value that say what a part on wires is, before its symbol does.
BY_WORD: Sequence[tuple[tuple[str, ...], Art]] = (
    (("e-stop", "estop", "emergency"), Art("estop", (60.0, 60.0), _draw_estop, _estop_lands, upright=True, round_lands=True, alike=True,
                                           source="a 22 mm e-stop: 40 mm mushroom, 60 mm legend plate")),
    (("arduino uno", "uno r3"), Art("uno", (75.0, 53.3), _draw_uno, _uno_lands,
                                    alike=True, source="Arduino Uno R3: 68.6 x 53.3 mm")),
)


def _audio_jack(comp: ComponentInstance) -> Art | None:
    """The audio jack ``comp`` is, by its lugs: one of the catalog's told which jack it is,
    "Jack 6.35 mm IN" as the ready pedals have it, is a jack still and not a plain box."""
    names = [name for _pin, name in comp.pin_names]
    if jack_kind(comp.value, "box", names) != "audio-jack":
        return None
    if re.search(r"3[.,]5", comp.value) is not None:
        return BY_CATALOG_ID["jack-3m5-stereo"] if len(names) == 3 else None
    return BY_CATALOG_ID["jack-6m35-stereo" if len(names) == 3 else "jack-6m35-mono"]


def lugs_of(comp: ComponentInstance, footprint: Footprint, art: Art) -> tuple[int, ...]:
    """Which of the thing's landings each of ``comp``'s pins is, in the footprint's order.

    ``Art.lands`` is in the order the catalog has the part's pins, and the letters on the
    drawing are the catalog's too, so a part whose pins were named in another order ("S"
    before "T") finds its lugs by name. Whatever has other names on it goes in order."""
    said = [(pin_name_of(comp, pin) or pin.number).upper() for pin in footprint.pins]
    sold = next((catalog_part(id_) for id_, known in BY_CATALOG_ID.items() if known is art), None)
    if sold is not None:
        lugs = [name.upper() for _pin, name in sold.pin_names or ()]
        if len(set(lugs)) == len(lugs) and sorted(lugs) == sorted(said):
            return tuple(lugs.index(name) for name in said)
    return tuple(range(len(said)))


def art_for(comp: ComponentInstance, footprint: Footprint) -> Art | None:
    """What ``comp`` is drawn as off the board, or None when it is on it.

    A part on wires is always off the board; a header is only when the catalog says a
    cable plugs into it -- a plain header could have anything on the other end, or nothing.
    """
    if not stands_off_board(comp, footprint):
        return None
    part = catalog_part_placed_as(comp)
    cabled = footprint.body.archetype != "flying-leads"
    if part is not None and part.id == "ws2812b-strip" and (count := leds_in(comp.value)) is not None:
        return strip(count)
    if part is not None and part.id in BY_CATALOG_ID:
        return BY_CATALOG_ID[part.id]
    if cabled and part is not None:
        names = [pin_name_of(comp, pin) or pin.number for pin in footprint.pins]
        if part.id in _DRAWN:
            return _drawn_module(_DRAWN[part.id], names, part.id)
        return _generic_module(comp.value or part.name, names, part.id)
    value = comp.value.lower()
    for words, art in BY_WORD:
        if any(word in value for word in words):
            return art
    if comp.symbol == "battery" and cell_volts(comp.value) not in (None, 9.0):
        if (cells := round_cells(comp.value)) is not None:
            return HOLDERS[cells]
        # A block with 9V printed on it is not the 5 V this one gives.
        return _generic_thing(comp.value)
    if comp.symbol is not None and comp.symbol in BY_SYMBOL:
        return BY_SYMBOL[comp.symbol]
    if (jack := _audio_jack(comp)) is not None:
        return jack
    return _generic_thing(comp.value or comp.ref)


# --- where they stand ----------------------------------------------------------------------

#: The edge a thing stands beyond, as the unit vector pointing off the board.
Side = tuple[float, float]

#: How far past the wires' ends a thing stands, and the room kept between two things.
STAND_OFF_MM = 8.0
CLEARANCE_MM = 3.0


def _turned(v: Facing, degrees: float) -> Facing:
    """``v`` turned on screen (y down) the way ``QPainter.rotate`` turns it."""
    a = math.radians(degrees)
    return (v[0] * math.cos(a) - v[1] * math.sin(a), v[0] * math.sin(a) + v[1] * math.cos(a))


def turn_for(art: Art, side: Side) -> float:
    """Degrees to turn the thing so its wires come in from the board's side.

    A quarter turn either way or none, never a half: a thing upside down has its print
    upside down, and a battery below the board is drawn upright with its wires coming round.
    A round or lettered thing (``Art.upright``) is never turned at all.
    """
    if art.upright:
        return 0.0
    towards = (-side[0], -side[1])

    def facing_the_board(degrees: float) -> float:
        f = _turned(art.facing, degrees)
        return f[0] * towards[0] + f[1] * towards[1]

    turns = (0.0, 90.0, -90.0) if art.lettered else (0.0, 90.0, -90.0, 180.0)
    return max(turns, key=facing_the_board)


def turned_size(art: Art, turn: float) -> tuple[float, float]:
    w, h = art.size
    return (h, w) if abs(turn) == 90.0 else (w, h)


def _angle_to(v: Facing, target: Facing) -> float:
    """Degrees that turn ``v`` onto ``target``, both unit vectors."""
    return math.degrees(math.atan2(target[1], target[0]) - math.atan2(v[1], v[0]))


def lands_of(art: Art, turn: float, side: Side, n: int) -> tuple[list[QPointF], QPointF]:
    """Where ``n`` wires land on the thing as drawn, and the way they come in, in the
    thing's frame. A round thing's lands turn to face the board; the drawing does not."""
    spin = _angle_to(art.facing, (-side[0], -side[1])) if art.round_lands else turn
    points = []
    for p in art.lands(n):
        x, y = _turned((p.x(), p.y()), spin)
        points.append(QPointF(x, y))
    nx, ny = _turned(art.facing, spin)
    return points, QPointF(nx, ny)


@dataclass(frozen=True, slots=True)
class Wanted:
    """A thing to stand somewhere: its size as drawn, where its wires end and which edge
    they left by."""

    key: str
    size: tuple[float, float]
    ends: tuple[QPointF, ...]
    side: Side
    #: The middle of its lugs, from its centre: a display wired at one end stands with
    #: that end over the wires, not its middle.
    lands_centre: tuple[float, float] = (0.0, 0.0)


def _beyond(want: Wanted, outline: QRectF) -> QRectF:
    """The first place for it: past the board on its wires' side, centred on their ends."""
    w, h = want.size
    xs = [p.x() for p in want.ends]
    ys = [p.y() for p in want.ends]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    lcx, lcy = want.lands_centre
    if want.side == (0.0, -1.0):
        cx, cy = mx - lcx, min(min(ys), outline.top()) - STAND_OFF_MM - h / 2
    elif want.side == (0.0, 1.0):
        cx, cy = mx - lcx, max(max(ys), outline.bottom()) + STAND_OFF_MM + h / 2
    elif want.side == (1.0, 0.0):
        cx, cy = max(max(xs), outline.right()) + STAND_OFF_MM + w / 2, my - lcy
    else:
        cx, cy = min(min(xs), outline.left()) - STAND_OFF_MM - w / 2, my - lcy
    return QRectF(cx - w / 2, cy - h / 2, w, h)


#: A cable, for the layout: from the middle of its wires' ends to the middle of its lugs.
Corridor = tuple[QPointF, QPointF]
#: Half the width of the band a bundle of cables takes.
CORRIDOR_HALF_MM = 2.0
#: The last stretch of a cable, where it arrives at its own lugs: allowed over its own thing.
ARRIVAL_MM = 4.0
#: How far a thing is tried along its edge, and in what steps.
SEARCH_STEP_MM = 1.5
SEARCH_STEPS = 160
#: The same, for one that is looked for in both directions at once.
ASKEW_STEP_MM = 5.0


#: Where the first thing is started from, in its own widths along the edge.
ASIDE = (0.0, -0.5, 0.5, -1.0, 1.0)
#: Up to so many things are tried that way; more fill the room round a board whatever is done.
FEW = 4
#: How much wider than tall the view is that the board and its things are framed in.
VIEW_SHAPE = 1.3
#: What a cable under a thing costs, in views.
CROSSING_COST = 0.25


def _middle(points: Sequence[QPointF]) -> QPointF:
    return QPointF(sum(p.x() for p in points) / len(points), sum(p.y() for p in points) / len(points))


def _corridor(want: Wanted, rect: QRectF) -> Corridor:
    lx, ly = want.lands_centre
    return _middle(want.ends), QPointF(rect.center().x() + lx, rect.center().y() + ly)


def _crosses(corridor: Corridor, rect: QRectF) -> bool:
    """Whether the band a cable takes runs through ``rect`` before it arrives (Liang-Barsky
    on the segment, against the rectangle grown by half the band)."""
    a, b = corridor
    dx, dy = b.x() - a.x(), b.y() - a.y()
    run = math.hypot(dx, dy)
    if run <= ARRIVAL_MM:
        return False
    stop = 1.0 - ARRIVAL_MM / run
    grown = rect.adjusted(-CORRIDOR_HALF_MM, -CORRIDOR_HALF_MM, CORRIDOR_HALF_MM, CORRIDOR_HALF_MM)
    low, high = 0.0, stop
    for p, q in (
        (-dx, a.x() - grown.left()),
        (dx, grown.right() - a.x()),
        (-dy, a.y() - grown.top()),
        (dy, grown.bottom() - a.y()),
    ):
        if p == 0.0:
            if q < 0.0:
                return False
            continue
        t = q / p
        if p < 0.0:
            low = max(low, t)
        else:
            high = min(high, t)
        if low > high:
            return False
    return True


def _inside(rect: QRectF) -> QRectF:
    """A thing's own body, for its own cable: short of the edge its lugs are on."""
    m = CORRIDOR_HALF_MM + 1.0
    return rect.adjusted(m, m, -m, -m)


def _clear(
    want: Wanted,
    rect: QRectF,
    board: QRectF,
    taken: Sequence[QRectF],
    corridors: Sequence[Corridor],
    cables_too: bool,
) -> bool:
    """Whether ``want`` can stand at ``rect``: clear of the board and of every thing standing
    and, with ``cables_too``, off every other thing's cable, with its own cable running past
    nothing -- itself included, so a display wired at one end is not stood with that end away
    from the board and its cable under it."""
    grown = rect.adjusted(-CLEARANCE_MM, -CLEARANCE_MM, CLEARANCE_MM, CLEARANCE_MM)
    if grown.intersects(board) or any(grown.intersects(other) for other in taken):
        return False
    if not cables_too:
        return True
    if any(_crosses(corridor, rect) for corridor in corridors):
        return False
    own = _corridor(want, rect)
    return not any(_crosses(own, other) for other in [*taken, _inside(rect)])


def _nearest_clear(
    want: Wanted,
    board: QRectF,
    taken: Sequence[QRectF],
    corridors: Sequence[Corridor],
    outline: QRectF,
    aside: float = 0.0,
) -> QRectF:
    """The smallest move along the edge, either way, or outward, to where it is clear --
    of the cables too if anywhere is, and of the things alone if nowhere is. Started
    ``aside`` along the edge of its own first place, in its own widths."""
    side = want.side
    along = (abs(side[1]), abs(side[0]))
    first = _beyond(want, outline).translated(
        along[0] * aside * want.size[0], along[1] * aside * want.size[1]
    )
    for cables_too in (True, False):
        if _clear(want, first, board, taken, corridors, cables_too):
            return first
        for i in range(1, SEARCH_STEPS):
            step = i * SEARCH_STEP_MM
            for dx, dy in (
                (along[0] * step, along[1] * step),
                (-along[0] * step, -along[1] * step),
                (side[0] * step, side[1] * step),
            ):
                moved = first.translated(dx, dy)
                if _clear(want, moved, board, taken, corridors, cables_too):
                    near = _askew(want, first, board, taken, corridors, step) if cables_too else None
                    return moved if near is None else near
    return first


def _askew(
    want: Wanted, first: QRectF, board: QRectF, taken: Sequence[QRectF],
    corridors: Sequence[Corridor], reached: float,
) -> QRectF | None:
    """A place both outward and along the edge, for one that went further than its own size one
    way alone: a third display is stood under the second rather than a hand's width past it."""
    if reached <= max(want.size) + CLEARANCE_MM:
        return None
    side, along = want.side, (abs(want.side[1]), abs(want.side[0]))
    for total in range(2, int(reached / ASKEW_STEP_MM)):
        for out in range(1, total):
            for way in (total - out, out - total):
                at = first.translated(
                    (along[0] * way + side[0] * out) * ASKEW_STEP_MM,
                    (along[1] * way + side[1] * out) * ASKEW_STEP_MM,
                )
                if _clear(want, at, board, taken, corridors, True):
                    return at
    return None


def _greedy(
    order: Sequence[Wanted],
    board: QRectF,
    outline: QRectF,
    kept: Mapping[str, QPointF],
    aside: float,
) -> dict[str, QRectF]:
    """Each thing of ``order`` where it first fits, the first of them started ``aside``."""
    placed: dict[str, QRectF] = {}
    taken: list[QRectF] = []
    corridors: list[Corridor] = []
    for want in order:
        centre = kept.get(want.key)
        if centre is not None:
            w, h = want.size
            rect = QRectF(centre.x() - w / 2, centre.y() - h / 2, w, h)
            if rect.intersects(board):
                # Dropped on the board, or the board grew under it since: drawn there it
                # would hide the parts it stands on, so it is laid out like one never moved.
                continue
            placed[want.key] = rect
            taken.append(rect)
            corridors.append(_corridor(want, rect))
    for want in order:
        if want.key in placed:
            continue
        rect = _nearest_clear(want, board, taken, corridors, outline, aside)
        aside = 0.0
        placed[want.key] = rect
        taken.append(rect)
        corridors.append(_corridor(want, rect))
    return placed


def _cost(
    wanted: Sequence[Wanted], placed: Mapping[str, QRectF], outline: QRectF
) -> tuple[float, float]:
    """How bad a layout is: how small the board is in a view that holds it all, each cable
    that runs under a thing counted as a view a quarter larger, then how far things went."""
    crossings = 0
    moved = 0.0
    for want in wanted:
        rect = placed[want.key]
        corridor = _corridor(want, rect)
        crossings += sum(
            1 for other in wanted if other.key != want.key and _crosses(corridor, placed[other.key])
        )
        crossings += _crosses(corridor, _inside(rect))
        first = _beyond(want, outline).center()
        moved += math.hypot(rect.center().x() - first.x(), rect.center().y() - first.y())
    frame = QRectF(outline)
    for rect in placed.values():
        frame = frame.united(rect)
    seen = max(frame.width() / VIEW_SHAPE, frame.height()) * (1.0 + CROSSING_COST * crossings)
    return round(seen, 3), round(moved, 6)


def lay_out(
    wanted: Sequence[Wanted], outline: QRectF, kept: Mapping[str, QPointF]
) -> dict[str, QRectF]:
    """Where each thing stands: where it was dragged to, or past its edge, clear of the rest.

    The board, grown by the room its wires' markers take, is in the way of every thing worked
    out; so is every thing already standing, and every cable already running to one -- a
    battery laid over a display's cable hides the cable it would have to be lifted off. A
    thing's own cable may not run under another thing, or under itself, either.

    One thing at a time, each where it first fits, so the order matters: a battery placed
    first can take the very place a relay module beside it needed. So a few orders are tried
    -- the document's, the biggest first, the smallest first, along the board either way -- each with the
    first thing straight over its wires and moved aside, and the one that leaves the board
    largest in the view, with the fewest cables under a thing, is kept: a
    battery that would not step aside sent the relay module beside it out past the board's
    corner, and the board was drawn half the size it could be. Dragged things stand first in
    every order, so one the builder put somewhere is never pushed.
    Deterministic: the same board lays out the same way every time it is drawn.
    """
    if not wanted:
        return {}
    asked = (
        tuple(
            (w.key, w.size, tuple((p.x(), p.y()) for p in w.ends), w.side, w.lands_centre)
            for w in wanted
        ),
        (outline.x(), outline.y(), outline.width(), outline.height()),
        tuple(sorted((key, at.x(), at.y()) for key, at in kept.items())),
    )
    known = _LAID_OUT.get(asked)
    if known is None:
        known = _laid_out(wanted, outline, kept)
        if len(_LAID_OUT) >= LAID_OUT_LIMIT:
            _LAID_OUT.pop(next(iter(_LAID_OUT)))
        _LAID_OUT[asked] = known
    return {key: QRectF(rect) for key, rect in known.items()}


#: The layouts worked out last, by all they are worked out from: the board is drawn again
#: after every edit, and most edits move no wire that leaves it.
_LAID_OUT: dict[object, dict[str, QRectF]] = {}
LAID_OUT_LIMIT = 32


def _laid_out(
    wanted: Sequence[Wanted], outline: QRectF, kept: Mapping[str, QPointF]
) -> dict[str, QRectF]:
    board = outline.adjusted(-STAND_OFF_MM + 2.0, -STAND_OFF_MM + 2.0, STAND_OFF_MM - 2.0, STAND_OFF_MM - 2.0)

    def area(want: Wanted) -> float:
        return want.size[0] * want.size[1]

    def along(want: Wanted) -> tuple[float, float, float]:
        middle = _middle(want.ends)
        return (want.side[0], want.side[1], middle.x() + middle.y())

    orders = (
        list(wanted),
        sorted(wanted, key=area, reverse=True),
        sorted(wanted, key=area),
        sorted(wanted, key=along),
        # Displays wired at their left end stack up under their wires from the right.
        sorted(wanted, key=along, reverse=True),
        list(reversed(wanted)),
    )
    best: dict[str, QRectF] | None = None
    best_cost: tuple[float, float] | None = None
    tried: set[tuple[tuple[str, ...], float]] = set()
    free = sum(want.key not in kept for want in wanted)
    for aside in ASIDE if 1 < free <= FEW else (0.0,):
        for order in orders:
            key = (tuple(want.key for want in order), aside)
            if key in tried:
                continue
            tried.add(key)
            placed = _greedy(order, board, outline, kept, aside)
            cost = _cost(wanted, placed, outline)
            if best_cost is None or cost < best_cost:
                best, best_cost = placed, cost
    assert best is not None
    return best


# --- the item ------------------------------------------------------------------------------

#: How far a cable runs straight out of the board's edge and into a lug before it bends.
CABLE_REACH_MM = 6.0
#: A cable's jacket, as the flying leads on the board draw it.
CABLE_MM = 1.0
#: The housing a jumper's end is crimped into, pushed over a header pin.
DUPONT_MM = 2.4
#: The name under a thing, millimetres high.
TAG_MM = 2.4
TAG_GAP_MM = 2.0
#: From one line of a name to the next.
TAG_LINE_MM = 3.2
#: How far a name may run past its thing on each side before it goes on to another line.
TAG_PAST_MM = 1.0
#: On the canvas, not on the thing: the theme's, as the ruler is, so it reads on the light
#: canvas too -- a fixed pale grey was white on white there.
TAG_INK = QColor(THEME_TOKENS.canvas_ruler_major)


@dataclass(frozen=True, slots=True)
class Cable:
    """One wire from the board to the thing: the run on the board (header modules only,
    pin to past the edge; a part on wires draws its own), its colour, and the way it
    leaves the board's edge."""

    on_board: tuple[QPointF, ...]
    end: QPointF
    colour: QColor
    #: Which of the thing's landings it ends on (``lugs_of``).
    lug: int


def tag_lines(comp: ComponentInstance, width: float) -> list[str]:
    """The name under a thing ``width`` wide, broken between words where it would run into
    the name of the thing beside it: a pedal's two jacks read "OJ2 Jack" where "Jack 6.35
    mm OUT" met "J2"."""
    room = width + 2 * TAG_PAST_MM
    whole = f"{comp.ref}  {comp.value}".strip() if comp.value else comp.ref
    if text_width_mm(whole, TAG_MM, bold=True) <= room:
        return [whole]
    lines = [comp.ref]
    for word in comp.value.split():
        gap = "  " if lines == [comp.ref] else " "
        longer = f"{lines[-1]}{gap}{word}"
        if text_width_mm(longer, TAG_MM, bold=True) <= room:
            lines[-1] = longer
        else:
            lines.append(word)
    return lines


def tag_size(lines: Sequence[str]) -> tuple[float, float]:
    """How wide and how tall a name of these lines is."""
    return (
        max(text_width_mm(line, TAG_MM, bold=True) for line in lines),
        TAG_MM + (len(lines) - 1) * TAG_LINE_MM,
    )


class OffBoardItem(QGraphicsItem):
    """The thing a part off the board is, standing beside the board with its wires to it.

    Dragged, it moves itself while the button is down and leaves where it was let go with
    the scene (``on_dropped``), which dispatches ``component.placeOffBoard`` once the
    release is over -- the command rebuilds the scene, and an item that dispatched from its
    own handler would be destroyed inside it. Pressed, it selects its PART, so Properties,
    the right-click menu and Delete all act on the part it is a picture of.
    """

    #: Over the board and everything on it.
    LEVEL = 55.0

    def __init__(
        self,
        comp: ComponentInstance,
        art: Art,
        turn: float,
        centre: QPointF,
        cables: Sequence[Cable],
        side: Side,
        owner: QGraphicsItem | None,
        on_dropped: Callable[[str, Point2], None] | None = None,
    ) -> None:
        super().__init__()
        #: Told where the thing was let go, once a drag is over -- the scene, which
        #: dispatches the command after the release has finished with this item.
        self.on_dropped = on_dropped
        self.comp = comp
        self.art = art
        self.turn = turn
        self.cables = tuple(cables)
        self.side = side
        self.owner = owner
        self.setPos(centre)
        self.setZValue(self.LEVEL)
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(f"{comp.ref} {comp.value}".strip())
        self._press: QPointF | None = None
        self._start = QPointF()
        self.moved = False
        self._degrees: float | None = None
        w, h = turned_size(art, turn)
        self._body = QRectF(-w / 2, -h / 2, w, h)
        self._tag = tag_lines(comp, w)
        #: Its name is on the other side from where it goes first (:func:`stack`).
        self._tag_over = False

    def set_degrees(self, degrees: float | None) -> None:
        """How far its arm is turned while the circuit runs, 0 to 180 and the other way round from a
        clock's hand, or for a bolt 0 out and 1 in, and what goes round at any number of them; None
        as it is drawn, at 90 and out."""
        if self.art.arm is not None and degrees != self._degrees:
            self._degrees = degrees
            self.update()

    # -- geometry -------------------------------------------------------------------------

    def lands(self) -> list[QPointF]:
        """Where each cable lands on the thing, in item coordinates: on its own pin's lug,
        since somebody solders from this picture. Only where nothing tells the lugs apart
        (``Art.alike``) are they taken in the order both lie along the board's edge, so that
        the wires do not cross on the way.

        They all used to be paired that way, and a jack turned about had its ground on the
        lug lettered T."""
        points, _normal = lands_of(self.art, self.turn, self.side, len(self.cables))
        if not self.art.alike:
            return [points[cable.lug] for cable in self.cables]
        along = (abs(self.side[1]), abs(self.side[0]))

        def key(p: QPointF) -> float:
            return p.x() * along[0] + p.y() * along[1]

        order = sorted(range(len(self.cables)), key=lambda i: key(self.mapFromScene(self.cables[i].end)))
        paired: list[QPointF] = [QPointF()] * len(self.cables)
        for slot, land in zip(order, sorted(points, key=key), strict=True):
            paired[slot] = land
        return paired

    def _land_normal(self) -> QPointF:
        return lands_of(self.art, self.turn, self.side, len(self.cables))[1]

    def _paths(self) -> list[tuple[QPainterPath, QColor, list[QPointF]]]:
        """Each cable as a path in item coordinates: along the board, then a curve from the
        edge to its lug, leaving the edge straight and arriving square to the lug."""
        normal = self._land_normal()
        out = []
        for cable, land in zip(self.cables, self.lands(), strict=True):
            end = self.mapFromScene(cable.end)
            path = QPainterPath()
            board = [self.mapFromScene(p) for p in cable.on_board]
            if board:
                path.moveTo(board[0])
                for p in board[1:]:
                    path.lineTo(p)
                path.lineTo(end)
            else:
                path.moveTo(end)
            reach = min(CABLE_REACH_MM * 2.5, max(CABLE_REACH_MM, math.hypot(land.x() - end.x(), land.y() - end.y()) / 2.5))
            out_of_edge = QPointF(end.x() + self.side[0] * reach, end.y() + self.side[1] * reach)
            into_lug = QPointF(land.x() + normal.x() * reach, land.y() + normal.y() * reach)
            path.cubicTo(out_of_edge, into_lug, land)
            out.append((path, cable.colour, [*board, end, out_of_edge, into_lug, land]))
        return out

    def passes(self, other: OffBoardItem) -> bool:
        """Whether one of its wires runs over ``other``."""
        body = self.mapRectFromItem(other, other._body)
        return any(
            body.contains(path.pointAtPercent(step / 40))
            for path, _colour, _points in self._paths()
            for step in range(41)
        )

    def turn_name_over(self) -> None:
        """Put its name on its other side."""
        self.prepareGeometryChange()
        self._tag_over = not self._tag_over

    def name_rect(self) -> QRectF:
        """Where its name is printed, in item coordinates."""
        wide, tall = tag_size(self._tag)
        at = self._tag_centre()
        return QRectF(at.x() - wide / 2, at.y() - tall / 2, wide, tall)

    def _tag_centre(self) -> QPointF:
        # Not where its cable comes in.
        cable = self._land_normal().y()
        above = cable > 0.9 if abs(cable) > 0.9 and not self.art.round_lands else self.side == (0.0, -1.0)
        half = TAG_GAP_MM + tag_size(self._tag)[1] / 2
        return QPointF(0.0, self._body.top() - half if above != self._tag_over else self._body.bottom() + half)

    def boundingRect(self) -> QRectF:
        rect = self._body.adjusted(-1.0, -1.0, 1.0, 1.0)
        rect = rect.united(self.name_rect().adjusted(-1.0, -TAG_MM / 2, 1.0, TAG_MM / 2))
        for _path, _colour, points in self._paths():
            for p in points:
                rect = rect.united(QRectF(p.x() - 2.0, p.y() - 2.0, 4.0, 4.0))
        return rect

    def shape(self) -> QPainterPath:
        """The thing and its name: what a click picks up. Not its cables, which cross the
        board over the parts a click there means."""
        path = QPainterPath()
        path.addRect(self._body)
        return path

    # -- painting -------------------------------------------------------------------------

    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for path, colour, points in self._paths():
            for pen_colour, width in ((QColor(0, 0, 0, 150), CABLE_MM + 0.22), (colour, CABLE_MM)):
                pen = QPen(pen_colour, width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
            if len(points) > 5:
                # A jumper's housing, pushed over the header pin the run starts at.
                pin = points[0]
                _box(painter, QRectF(pin.x() - DUPONT_MM / 2, pin.y() - DUPONT_MM / 2, DUPONT_MM, DUPONT_MM),
                     0.25, QColor("#141416"), QColor(colour), 0.3)
        painter.save()
        painter.rotate(self.turn)
        if (arm := self.art.arm) is not None and self._degrees is not None:
            arm.rest(painter)
            if not arm.goes_in or self._degrees < 0.5:
                painter.save()
                painter.translate(*arm.shaft)
                painter.rotate(0.0 if arm.goes_in else 90.0 - self._degrees)
                arm.draw(painter)
                painter.restore()
        else:
            self.art.draw(painter)
        painter.restore()
        if self.owner is not None and self.owner.isSelected():
            pen = QPen(SELECTED_RING, 0)
            pen.setWidthF(2.0)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(self._body.adjusted(-1.2, -1.2, 1.2, 1.2), 1.5, 1.5)
        tag = self._tag_centre()
        for k, line in enumerate(self._tag):
            down = (k - (len(self._tag) - 1) / 2) * TAG_LINE_MM
            draw_text(painter, QPointF(tag.x(), tag.y() + down), line, TAG_MM, TAG_INK, bold=True, centre=True)

    # -- dragging -------------------------------------------------------------------------

    def mousePressEvent(self, event: Any) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        scene = self.scene()
        if self.owner is not None and scene is not None:
            if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                scene.clearSelection()
            self.owner.setSelected(True)
        self._press = event.scenePos()
        self._start = self.pos()
        self.moved = False
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        event.accept()

    def mouseMoveEvent(self, event: Any) -> None:
        if self._press is None:
            return
        if not self.moved:
            travelled = event.screenPos() - event.buttonDownScreenPos(Qt.MouseButton.LeftButton)
            if travelled.manhattanLength() < QApplication.startDragDistance():
                return
        self.moved = True
        self.prepareGeometryChange()
        self.setPos(self._start + (event.scenePos() - self._press))

    def mouseReleaseEvent(self, event: Any) -> None:
        self._press = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if self.moved and self.on_dropped is not None:
            self.on_dropped(self.comp.id, Point2(round(self.x(), 2), round(self.y(), 2)))
        event.accept()


#: The ring round a thing whose part is selected: the 2D view's selection colour.
SELECTED_RING = QColor("#4f8cff")


def things_for(
    document: PerfDocument,
    lookup: Callable[[str], Footprint | None],
    colour_of: Callable[[ComponentInstance, str], QColor],
    owners: Mapping[str, QGraphicsItem],
    outline: QRectF,
    on_dropped: Callable[[str, Point2], None] | None = None,
) -> list[OffBoardItem]:
    """Every part off the board on ``document``, as the thing it is, laid out beside it.

    A part on the solder side is left out: its wires are drawn from that side, and a thing
    standing beside the component side would be wired to nothing.
    """
    board = document.board
    found: list[tuple[ComponentInstance, Art, float, Side, list[Cable]]] = []
    for comp in document.components:
        if comp.side != "top":
            continue
        fp = lookup(comp.footprint_id)
        if fp is None:
            continue
        art = art_for(comp, fp)
        if art is None:
            continue
        routes = flying_lead_routes(comp, fp, board, FLYING_LEAD_PAST_EDGE_MM)
        if not routes:
            continue
        holes = [at for _pin, at in all_pin_holes(comp, fp)]
        d_col, d_row = EDGE_DIRECTIONS[flying_lead_side(holes, board)]
        side: Side = (float(d_col), float(d_row))
        drawn_by_part = fp.body.archetype == "flying-leads"
        cables = [
            Cable(
                on_board=() if drawn_by_part else tuple(QPointF(p.x, p.y) for p in points[:-1]),
                end=QPointF(points[-1].x, points[-1].y),
                colour=colour_of(comp, number),
                lug=lug,
            )
            for (number, points), lug in zip(routes, lugs_of(comp, fp, art), strict=True)
        ]
        # Its name and its tip say the value as the rest of the board does.
        value = said(comp.value, fp, comp.symbol)
        named = replace(comp, value=value) if value != comp.value else comp
        found.append((named, art, turn_for(art, side), side, cables))
    wanted = []
    for comp, art, turn, side, cables in found:
        w, h = turned_size(art, turn)
        lands, _normal = lands_of(art, turn, side, len(cables))
        centre = (sum(p.x() for p in lands) / len(lands), sum(p.y() for p in lands) / len(lands))
        # Its name stands above or below it: room for it is part of the room it takes.
        wide, tall = tag_size(tag_lines(comp, w))
        wanted.append(
            Wanted(comp.id, (max(w, wide), h + 2 * (TAG_GAP_MM + tall)), tuple(c.end for c in cables), side, centre)
        )
    kept = {
        comp.id: QPointF(comp.off_board_at.x, comp.off_board_at.y)
        for comp, *_rest in found
        if comp.off_board_at is not None
    }
    rects = lay_out(wanted, outline, kept)
    items = [
        OffBoardItem(
            comp, art, turn, rects[comp.id].center(), cables, side, owners.get(comp.id), on_dropped
        )
        for comp, art, turn, side, cables in found
    ]
    stack(items)
    return items


def stack(items: Sequence[OffBoardItem]) -> None:
    """Which is drawn over which: a thing that others' wires have to pass goes over them. A
    footswitch's nine ran across the S on the jack beside it."""
    for item in items:
        passing = sum(other.passes(item) for other in items if other is not item)
        item.setZValue(OffBoardItem.LEVEL + passing * 0.001)
    # A name with wires over it goes to the thing's other side, where there are none: the
    # footswitch's own nine ran over its name beside the distortion, and over the jack's.
    wires = [
        item.mapToScene(path.pointAtPercent(step / 60))
        for item in items
        for path, _colour, _points in item._paths()
        for step in range(61)
    ]

    def covered(item: OffBoardItem) -> bool:
        name = item.mapRectToScene(item.name_rect().adjusted(-CABLE_MM / 2, 0.0, CABLE_MM / 2, 0.0))
        return any(name.contains(at) for at in wires) or any(
            name.intersects(other.mapRectToScene(other._body)) for other in items if other is not item
        )

    for item in items:
        if covered(item):
            item.turn_name_over()
            if covered(item):
                item.turn_name_over()
