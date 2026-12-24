"""Bespoke Fritzing / modern-EDA vector 2D artwork for core through-hole archetypes.

KiCad's top-view mesh projections capture exact physical envelopes, but projecting raw
3D triangles into 2D produces jagged notches, stray corner triangles and mismatched
shading across sizes. This module replaces those projections for the fifteen everyday
through-hole archetypes with crisp, unified, resolution-independent vector art built
from smooth cubic Beziers, chamfered profiles, and consistent screen-top-left studio
lighting.

All drawings stay inside the part's real physical footprint bounds (and use
``view.body`` / ``view.marking`` when supplied by ``topview`` for exact DIP widths and
screw-terminal mouths). Specialized packages and modules keep their existing painters.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QLinearGradient,
    QPaintEngine,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)

from perfboard_studio.footprints import wire_entry
from perfboard_studio.model import Footprint

from .bodies import (
    FLAT_FACE_LOCAL,
    BodyPlacement,
    BodyStyle,
    flat_face_profile,
)
from .topview import TopView

#: Core through-hole archetypes drawn by :func:`paint_bespoke_2d`.
BESPOKE_ARCHETYPES: frozenset[str] = frozenset(
    {
        "axial-cylinder",
        "led-round",
        "radial-electrolytic",
        "disc-ceramic",
        "dip",
        "to92",
        "to220",
        "screw-terminal",
        "pin-header",
        "pin-socket",
        "tactile-switch",
        "relay-box",
        "potentiometer",
        "crystal-hc49",
        "box-film",
    }
)

_METALLIC_BANDS: frozenset[str] = frozenset(
    {"#d4af37", "#c9a227", "#b8962e", "#c0c0c0", "#b8bcc4"}
)

_POT_BUSHING_SHARE = 0.44
_POT_SHAFT_SHARE = 0.375
_POT_KNURL_TEETH = 24

_ContactShadow = Callable[[QPainter, QPainterPath], None]
_ScreenOffset = Callable[[QPainter, float, float], QPointF]


def writes_svg(painter: QPainter) -> bool:
    """Whether what is painted goes into an SVG document (a pinout card), whose writer
    knows neither a clip nor a pen with a gradient."""
    engine = painter.paintEngine()
    return engine is not None and engine.type() == QPaintEngine.Type.SVG


def _body_rect(placement: BodyPlacement) -> QRectF:
    return QRectF(
        placement.centre_x - placement.size_x / 2,
        placement.centre_y - placement.size_y / 2,
        placement.size_x,
        placement.size_y,
    )


def _keyed_dir(placement: BodyPlacement, keyed: tuple[float, float] | None) -> float:
    if keyed is None:
        return -1.0
    if placement.axis == "x":
        return 1.0 if keyed[0] >= placement.centre_x else -1.0
    return 1.0 if keyed[1] >= placement.centre_y else -1.0


def _screen_top_left_unit(
    painter: QPainter, screen_offset: _ScreenOffset
) -> tuple[float, float]:
    towards = screen_offset(painter, -1.0, -1.0)
    length = math.hypot(towards.x(), towards.y()) or 1.0
    return (towards.x() / length, towards.y() / length)


def _outline_pen(selected: bool, edge_hex: str, selected_colour: QColor, width: float = 0.13) -> QPen:
    return QPen(selected_colour if selected else QColor(edge_hex), 0.24 if selected else width)


def _paint_metallic_lead(
    painter: QPainter,
    start: QPointF,
    end: QPointF,
    width_mm: float,
    on_screen: bool,
) -> None:
    """Sleek cylindrical tinned-wire lead from a pad into the component body."""
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    rim = QPen(QColor(18, 22, 30, 185), width_mm + 0.18)
    rim.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(rim)
    painter.drawLine(start, end)
    base = QPen(QColor("#aeb8c6"), width_mm)
    base.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(base)
    painter.drawLine(start, end)
    if on_screen:
        core = QPen(QColor("#eef3fa"), max(0.12, width_mm * 0.48))
        core.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(core)
        dx, dy = end.x() - start.x(), end.y() - start.y()
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * (width_mm * 0.14), dx / length * (width_mm * 0.14)
        painter.drawLine(QPointF(start.x() + nx, start.y() + ny), QPointF(end.x() + nx, end.y() + ny))
    painter.restore()


def _paint_pad_lead_cap(
    painter: QPainter, at: QPointF, radius_mm: float, on_screen: bool
) -> None:
    """Crisp metallic lead entry resting inside the pad hole."""
    painter.save()
    if on_screen:
        grad = QRadialGradient(
            at, radius_mm, QPointF(at.x() - radius_mm * 0.28, at.y() - radius_mm * 0.28)
        )
        grad.setColorAt(0.0, QColor("#f8fafc"))
        grad.setColorAt(0.5, QColor("#c4cedb"))
        grad.setColorAt(1.0, QColor("#7d8796"))
        painter.setBrush(QBrush(grad))
    else:
        painter.setBrush(QBrush(QColor("#c4cedb")))
    painter.setPen(QPen(QColor(22, 26, 34, 195), 0.08))
    painter.drawEllipse(at, radius_mm, radius_mm)
    painter.restore()


def _chamfer_rect_path(rect: QRectF, chamfer: float) -> QPainterPath:
    c = min(chamfer, rect.width() * 0.4, rect.height() * 0.4)
    left, right, top, bottom = rect.left(), rect.right(), rect.top(), rect.bottom()
    poly = QPolygonF(
        [
            QPointF(left + c, top),
            QPointF(right - c, top),
            QPointF(right, top + c),
            QPointF(right, bottom - c),
            QPointF(right - c, bottom),
            QPointF(left + c, bottom),
            QPointF(left, bottom - c),
            QPointF(left, top + c),
        ]
    )
    path = QPainterPath()
    path.addPolygon(poly)
    path.closeSubpath()
    return path


def _stadium_path(rect: QRectF) -> QPainterPath:
    path = QPainterPath()
    rad = min(rect.width(), rect.height()) / 2
    path.addRoundedRect(rect, rad, rad)
    return path


def _peanut_path(rect: QRectF, axis: str) -> QPainterPath:
    """Iconic smooth cubic-Bezier resistor hourglass/peanut silhouette."""
    cx, cy = rect.center().x(), rect.center().y()
    if axis == "x":
        length, diam = rect.width(), rect.height()
        half_l, half_d = length / 2, diam / 2
        waist = half_d * 0.82
        cap = min(half_l * 0.25, half_d * 0.85)
        sh = half_l - cap
        nb = half_l * 0.48
        path = QPainterPath(QPointF(cx - half_l, cy))
        path.cubicTo(QPointF(cx - half_l, cy - half_d * 0.92), QPointF(cx - sh, cy - half_d), QPointF(cx - nb, cy - half_d * 0.98))
        path.cubicTo(QPointF(cx - nb * 0.65, cy - half_d * 0.96), QPointF(cx - nb * 0.48, cy - waist), QPointF(cx - nb * 0.22, cy - waist))
        path.lineTo(QPointF(cx + nb * 0.22, cy - waist))
        path.cubicTo(QPointF(cx + nb * 0.48, cy - waist), QPointF(cx + nb * 0.65, cy - half_d * 0.96), QPointF(cx + nb, cy - half_d * 0.98))
        path.cubicTo(QPointF(cx + sh, cy - half_d), QPointF(cx + half_l, cy - half_d * 0.92), QPointF(cx + half_l, cy))
        path.cubicTo(QPointF(cx + half_l, cy + half_d * 0.92), QPointF(cx + sh, cy + half_d), QPointF(cx + nb, cy + half_d * 0.98))
        path.cubicTo(QPointF(cx + nb * 0.65, cy + half_d * 0.96), QPointF(cx + nb * 0.48, cy + waist), QPointF(cx + nb * 0.22, cy + waist))
        path.lineTo(QPointF(cx - nb * 0.22, cy + waist))
        path.cubicTo(QPointF(cx - nb * 0.48, cy + waist), QPointF(cx - nb * 0.65, cy + half_d * 0.96), QPointF(cx - nb, cy + half_d * 0.98))
        path.cubicTo(QPointF(cx - sh, cy + half_d), QPointF(cx - half_l, cy + half_d * 0.92), QPointF(cx - half_l, cy))
        path.closeSubpath()
        return path

    length, diam = rect.height(), rect.width()
    half_l, half_d = length / 2, diam / 2
    waist = half_d * 0.82
    cap = min(half_l * 0.25, half_d * 0.85)
    sh = half_l - cap
    nb = half_l * 0.48
    path = QPainterPath(QPointF(cx, cy - half_l))
    path.cubicTo(QPointF(cx - half_d * 0.92, cy - half_l), QPointF(cx - half_d, cy - sh), QPointF(cx - half_d * 0.98, cy - nb))
    path.cubicTo(QPointF(cx - half_d * 0.96, cy - nb * 0.65), QPointF(cx - waist, cy - nb * 0.48), QPointF(cx - waist, cy - nb * 0.22))
    path.lineTo(QPointF(cx - waist, cy + nb * 0.22))
    path.cubicTo(QPointF(cx - waist, cy + nb * 0.48), QPointF(cx - half_d * 0.96, cy + nb * 0.65), QPointF(cx - half_d * 0.98, cy + nb))
    path.cubicTo(QPointF(cx - half_d, cy + sh), QPointF(cx - half_d * 0.92, cy + half_l), QPointF(cx, cy + half_l))
    path.cubicTo(QPointF(cx + half_d * 0.92, cy + half_l), QPointF(cx + half_d, cy + sh), QPointF(cx + half_d * 0.98, cy + nb))
    path.cubicTo(QPointF(cx + half_d * 0.96, cy + nb * 0.65), QPointF(cx + waist, cy + nb * 0.48), QPointF(cx + waist, cy + nb * 0.22))
    path.lineTo(QPointF(cx + waist, cy - nb * 0.22))
    path.cubicTo(QPointF(cx + waist, cy - nb * 0.48), QPointF(cx + half_d * 0.96, cy - nb * 0.65), QPointF(cx + half_d * 0.98, cy - nb))
    path.cubicTo(QPointF(cx + half_d, cy - sh), QPointF(cx + half_d * 0.92, cy - half_l), QPointF(cx, cy - half_l))
    path.closeSubpath()
    return path


def _paint_axial_resistor(
    painter: QPainter,
    footprint: Footprint,
    placement: BodyPlacement,
    style: BodyStyle,
    selected: bool,
    pitch: float,
    bands: tuple[str, ...] | None,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    centre = rect.center()
    lead_w = max(0.46, footprint.lead_diameter or 0.5)
    for pin in footprint.pins:
        pt = QPointF(pin.d_col * pitch, pin.d_row * pitch)
        _paint_metallic_lead(painter, pt, centre, lead_w, on_screen)
        _paint_pad_lead_cap(painter, pt, 0.34, on_screen)

    peanut = _peanut_path(rect, placement.axis)
    if on_screen:
        contact_shadow(painter, peanut)

    base = QColor(style.fill)
    if on_screen:
        if placement.axis == "x":
            grad = QLinearGradient(centre.x(), rect.top(), centre.x(), rect.bottom())
        else:
            grad = QLinearGradient(rect.left(), centre.y(), rect.right(), centre.y())
        grad.setColorAt(0.0, base.lighter(110))
        grad.setColorAt(0.24, base.lighter(124))
        grad.setColorAt(0.55, base)
        grad.setColorAt(1.0, base.darker(126))
        painter.setBrush(QBrush(grad))
    else:
        painter.setBrush(QBrush(base))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(peanut)

    if bands:
        along = rect.width() if placement.axis == "x" else rect.height()
        bw = along * 0.115
        painter.save()
        painter.setClipPath(peanut)
        for idx, hex_col in enumerate(bands):
            frac = 0.14 + idx * 0.16 if idx < len(bands) - 1 else 0.81
            band = QRectF(rect)
            if placement.axis == "x":
                band.setWidth(bw)
                band.moveLeft(rect.left() + along * frac)
            else:
                band.setHeight(bw)
                band.moveTop(rect.top() + along * frac)
            bcol = QColor(hex_col)
            painter.setPen(Qt.PenStyle.NoPen)
            if on_screen and hex_col.lower() in _METALLIC_BANDS:
                bg = (
                    QLinearGradient(band.left(), band.top(), band.left(), band.bottom())
                    if placement.axis == "x"
                    else QLinearGradient(band.left(), band.top(), band.right(), band.top())
                )
                bg.setColorAt(0.0, bcol.darker(114))
                bg.setColorAt(0.26, bcol.lighter(138))
                bg.setColorAt(0.55, bcol)
                bg.setColorAt(0.68, bcol)
                bg.setColorAt(1.0, bcol.darker(128))
                painter.setBrush(QBrush(bg))
            else:
                painter.setBrush(QBrush(bcol))
            painter.drawRect(band)
            painter.setPen(QPen(QColor(0, 0, 0, 56), 0.05))
            if placement.axis == "x":
                painter.drawLine(band.topLeft(), band.bottomLeft())
                painter.drawLine(band.topRight(), band.bottomRight())
            else:
                painter.drawLine(band.topLeft(), band.topRight())
                painter.drawLine(band.bottomLeft(), band.bottomRight())
        if on_screen:
            if placement.axis == "x":
                wrap = QLinearGradient(centre.x(), rect.top(), centre.x(), rect.bottom())
            else:
                wrap = QLinearGradient(rect.left(), centre.y(), rect.right(), centre.y())
            wrap.setColorAt(0.0, QColor(255, 255, 255, 16))
            wrap.setColorAt(0.22, QColor(255, 255, 255, 56))
            wrap.setColorAt(0.55, QColor(255, 255, 255, 0))
            wrap.setColorAt(1.0, QColor(0, 0, 0, 38))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(wrap))
            painter.drawPath(peanut)
        painter.restore()

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.13))
    painter.drawPath(peanut)


def _paint_axial_diode(
    painter: QPainter,
    footprint: Footprint,
    placement: BodyPlacement,
    style: BodyStyle,
    keyed: tuple[float, float] | None,
    selected: bool,
    pitch: float,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    centre = rect.center()
    lead_w = max(0.56, footprint.lead_diameter or 0.65)
    for pin in footprint.pins:
        pt = QPointF(pin.d_col * pitch, pin.d_row * pitch)
        _paint_metallic_lead(painter, pt, centre, lead_w, on_screen)
        _paint_pad_lead_cap(painter, pt, 0.38, on_screen)

    rad = min(rect.width(), rect.height()) * 0.24
    body = QPainterPath()
    body.addRoundedRect(rect, rad, rad)
    if on_screen:
        contact_shadow(painter, body)

    fill = QColor(style.fill)
    if on_screen:
        if placement.axis == "x":
            grad = QLinearGradient(centre.x(), rect.top(), centre.x(), rect.bottom())
        else:
            grad = QLinearGradient(rect.left(), centre.y(), rect.right(), centre.y())
        grad.setColorAt(0.0, fill.lighter(128))
        grad.setColorAt(0.24, QColor(74, 80, 92))
        grad.setColorAt(0.50, fill)
        grad.setColorAt(1.0, QColor(12, 13, 18))
        painter.setBrush(QBrush(grad))
    else:
        painter.setBrush(QBrush(fill))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(body)

    if keyed is not None:
        painter.save()
        painter.setClipPath(body)
        band = QRectF(rect)
        if placement.axis == "x":
            bw = max(rect.width() * 0.19, 0.55)
            band.setWidth(bw)
            if _keyed_dir(placement, keyed) > 0:
                band.moveRight(rect.right() - rect.width() * 0.13)
            else:
                band.moveLeft(rect.left() + rect.width() * 0.13)
            bg = QLinearGradient(band.left(), band.top(), band.left(), band.bottom())
        else:
            bh = max(rect.height() * 0.19, 0.55)
            band.setHeight(bh)
            if _keyed_dir(placement, keyed) > 0:
                band.moveBottom(rect.bottom() - rect.height() * 0.13)
            else:
                band.moveTop(rect.top() + rect.height() * 0.13)
            bg = QLinearGradient(band.left(), band.top(), band.right(), band.top())
        if on_screen:
            bg.setColorAt(0.0, QColor("#cbd5e1"))
            bg.setColorAt(0.26, QColor("#ffffff"))
            bg.setColorAt(0.62, QColor("#d5dde8"))
            bg.setColorAt(1.0, QColor("#8591a2"))
            painter.setBrush(QBrush(bg))
        else:
            painter.setBrush(QBrush(QColor(style.accent)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRect(band)
        painter.setPen(QPen(QColor(8, 10, 14, 180), 0.06))
        if placement.axis == "x":
            painter.drawLine(band.topLeft(), band.bottomLeft())
            painter.drawLine(band.topRight(), band.bottomRight())
        else:
            painter.drawLine(band.topLeft(), band.topRight())
            painter.drawLine(band.bottomLeft(), band.bottomRight())
        painter.restore()

    if on_screen:
        painter.save()
        painter.setClipPath(body)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 58))
        if placement.axis == "x":
            painter.drawRoundedRect(
                QRectF(rect.left() + 0.35, rect.top() + rect.height() * 0.18, rect.width() - 0.70, rect.height() * 0.16),
                0.15,
                0.15,
            )
        else:
            painter.drawRoundedRect(
                QRectF(rect.left() + rect.width() * 0.18, rect.top() + 0.35, rect.width() * 0.16, rect.height() - 0.70),
                0.15,
                0.15,
            )
        painter.restore()

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.13))
    painter.drawPath(body)


def _paint_led(
    painter: QPainter,
    placement: BodyPlacement,
    style: BodyStyle,
    keyed: tuple[float, float] | None,
    selected: bool,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    screen_offset: _ScreenOffset,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    centre = rect.center()
    r = min(rect.width(), rect.height()) / 2
    circle = QPainterPath()
    circle.addEllipse(centre, r, r)

    # Smooth D-cut cathode flat opposite pin 1 (anode).
    if keyed is not None:
        clip_r = QRectF(centre.x() - r, centre.y() - r, 2 * r, 2 * r)
        flat = r * 0.86
        if placement.axis == "x":
            if _keyed_dir(placement, keyed) < 0:
                clip_r.setRight(centre.x() + flat)
            else:
                clip_r.setLeft(centre.x() - flat)
        else:
            if _keyed_dir(placement, keyed) < 0:
                clip_r.setBottom(centre.y() + flat)
            else:
                clip_r.setTop(centre.y() - flat)
        chord = QPainterPath()
        chord.addRect(clip_r)
        flange = circle.intersected(chord)
    else:
        flange = circle

    if on_screen:
        contact_shadow(painter, flange)

    col = QColor(style.fill)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(col.darker(128) if on_screen else col))
    painter.drawPath(flange)

    if on_screen:
        painter.save()
        painter.setClipPath(flange)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 76), 0.11))
        painter.drawEllipse(centre, r * 0.94, r * 0.94)
        painter.restore()

    dome_r = r * 0.80
    if on_screen:
        ux, uy = _screen_top_left_unit(painter, screen_offset)
        focal = QPointF(centre.x() + ux * dome_r * 0.34, centre.y() + uy * dome_r * 0.34)
        dome = QRadialGradient(centre, dome_r, focal)
        dome.setColorAt(0.0, col.lighter(145))
        dome.setColorAt(0.45, col)
        dome.setColorAt(0.84, col.darker(128))
        dome.setColorAt(1.0, col.darker(160))
        painter.setBrush(QBrush(dome))
        painter.setPen(QPen(col.darker(165), 0.08))
        painter.drawEllipse(centre, dome_r, dome_r)

        # Soft opposite caustic bounce arc inside acrylic lens.
        cdeg = math.degrees(math.atan2(-uy, ux))
        caustic = QPainterPath()
        cr = dome_r * 0.78
        crect = QRectF(centre.x() - cr, centre.y() - cr, cr * 2, cr * 2)
        caustic.arcMoveTo(crect, cdeg + 150)
        caustic.arcTo(crect, cdeg + 150, 60)
        cpen = QPen(QColor(255, 240, 235, 72), max(0.18, r * 0.09))
        cpen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(cpen)
        painter.drawPath(caustic)

        # Single crisp screen-top-left glass reflection crescent + pinpoint glint.
        arc_r = dome_r * 0.62
        arect = QRectF(centre.x() - arc_r, centre.y() - arc_r, arc_r * 2, arc_r * 2)
        glint = QPainterPath()
        glint.arcMoveTo(arect, cdeg - 24)
        glint.arcTo(arect, cdeg - 24, 48)
        gpen = QPen(QColor(255, 255, 255, 226), max(0.22, r * 0.12))
        gpen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(gpen)
        painter.drawPath(glint)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 240))
        painter.drawEllipse(
            QPointF(centre.x() + ux * dome_r * 0.42, centre.y() + uy * dome_r * 0.42),
            r * 0.08,
            r * 0.06,
        )
    else:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(style.edge), 0.09))
        painter.drawEllipse(centre, dome_r, dome_r)

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.13))
    painter.drawPath(flange)


def _paint_electrolytic(
    painter: QPainter,
    placement: BodyPlacement,
    style: BodyStyle,
    keyed: tuple[float, float] | None,
    selected: bool,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    screen_offset: _ScreenOffset,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    centre = rect.center()
    r = min(rect.width(), rect.height()) / 2
    sleeve = QPainterPath()
    sleeve.addEllipse(centre, r, r)
    if on_screen:
        contact_shadow(painter, sleeve)

    base = QColor(style.fill)
    if on_screen:
        ux, uy = _screen_top_left_unit(painter, screen_offset)
        sg = QRadialGradient(centre, r, QPointF(centre.x() + ux * r * 0.25, centre.y() + uy * r * 0.25))
        sg.setColorAt(0.0, base.lighter(138))
        sg.setColorAt(0.68, base)
        sg.setColorAt(1.0, base.darker(150))
        painter.setBrush(QBrush(sg))
    else:
        painter.setBrush(QBrush(base))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(sleeve)

    # Curved bright silver-white cathode polarity stripe on side opposite pin 1 (+).
    if keyed is not None:
        painter.save()
        painter.setClipPath(sleeve)
        stripe = QRectF(centre.x() - r, centre.y() - r, 2 * r, 2 * r)
        sw = 2 * r * 0.26
        if placement.axis == "x":
            neg_right = _keyed_dir(placement, keyed) < 0
            stripe.setWidth(sw)
            if neg_right:
                stripe.moveRight(centre.x() + r)
            else:
                stripe.moveLeft(centre.x() - r)
            sc = QPointF(stripe.center().x(), centre.y())
        else:
            neg_bottom = _keyed_dir(placement, keyed) < 0
            stripe.setHeight(sw)
            if neg_bottom:
                stripe.moveBottom(centre.y() + r)
            else:
                stripe.moveTop(centre.y() - r)
            sc = QPointF(centre.x(), stripe.center().y())
        painter.setBrush(QBrush(QColor(style.accent)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRect(stripe)
        # Subtle miniature "-" bar(s) tucked cleanly inside the cathode band rim.
        painter.setPen(QPen(QColor(22, 32, 52, 220), max(0.11, r * 0.05)))
        bar = max(0.32, r * 0.14)
        edge_bias = (r * 0.87)
        if placement.axis == "x":
            bx = centre.x() + (edge_bias if _keyed_dir(placement, keyed) < 0 else -edge_bias)
            for dy in (-r * 0.22, r * 0.22):
                painter.drawLine(QPointF(bx - bar * 0.45, centre.y() + dy), QPointF(bx + bar * 0.45, centre.y() + dy))
        else:
            by = centre.y() + (edge_bias if _keyed_dir(placement, keyed) < 0 else -edge_bias)
            for dx in (-r * 0.22, r * 0.22):
                painter.drawLine(QPointF(centre.x() + dx, by - bar * 0.45), QPointF(centre.x() + dx, by + bar * 0.45))
        del sc
        painter.restore()

    # Recessed spun brushed-aluminium top cap.
    cap_r = r * 0.74
    cap = QPainterPath()
    cap.addEllipse(centre, cap_r, cap_r)
    if on_screen:
        ang = QLinearGradient(centre.x() - cap_r, centre.y() - cap_r, centre.x() + cap_r, centre.y() + cap_r)
        ang.setColorAt(0.0, QColor("#f4f7fb"))
        ang.setColorAt(0.28, QColor("#bdc7d4"))
        ang.setColorAt(0.52, QColor("#ffffff"))
        ang.setColorAt(0.76, QColor("#8e9aac"))
        ang.setColorAt(1.0, QColor("#dce4ee"))
        painter.setBrush(QBrush(ang))
    else:
        painter.setBrush(QBrush(QColor("#d5dce6")))
    painter.setPen(QPen(QColor(10, 14, 22, 210), 0.13))
    painter.drawPath(cap)

    # Crisp 45-degree rotated X-vent stamped score lines.
    arm = cap_r * 0.76 * 0.7071
    painter.save()
    painter.setClipPath(cap)
    painter.setPen(QPen(QColor(30, 36, 46, 175), 0.10))
    painter.drawLine(QPointF(centre.x() - arm, centre.y() - arm), QPointF(centre.x() + arm, centre.y() + arm))
    painter.drawLine(QPointF(centre.x() - arm, centre.y() + arm), QPointF(centre.x() + arm, centre.y() - arm))
    if on_screen:
        painter.setPen(QPen(QColor(255, 255, 255, 180), 0.055))
        painter.drawLine(QPointF(centre.x() - arm, centre.y() - arm + 0.08), QPointF(centre.x() + arm, centre.y() + arm + 0.08))
        painter.drawLine(QPointF(centre.x() - arm, centre.y() + arm + 0.08), QPointF(centre.x() + arm, centre.y() - arm + 0.08))
    painter.restore()

    # Subtle "+" mark on the anode side of the sleeve rim.
    if keyed is not None:
        d = _keyed_dir(placement, keyed)
        px = centre.x() + (d * r * 0.86 if placement.axis == "x" else 0.0)
        py = centre.y() + (d * r * 0.86 if placement.axis == "y" else 0.0)
        pm = max(0.24, r * 0.10)
        painter.setPen(QPen(QColor(235, 242, 252, 195), max(0.09, r * 0.04)))
        painter.drawLine(QPointF(px - pm, py), QPointF(px + pm, py))
        painter.drawLine(QPointF(px, py - pm), QPointF(px, py + pm))

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.13))
    painter.drawPath(sleeve)


def _paint_disc_ceramic(
    painter: QPainter,
    footprint: Footprint,
    placement: BodyPlacement,
    style: BodyStyle,
    selected: bool,
    pitch: float,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    screen_offset: _ScreenOffset,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    centre = rect.center()
    lead_w = max(0.45, footprint.lead_diameter or 0.5)
    for pin in footprint.pins:
        pt = QPointF(pin.d_col * pitch, pin.d_row * pitch)
        _paint_metallic_lead(painter, pt, centre, lead_w, on_screen)
        _paint_pad_lead_cap(painter, pt, 0.34, on_screen)

    if placement.axis == "x":
        draw_rect = QRectF(
            centre.x() - rect.width() / 2,
            centre.y() - max(2.3, rect.height()) / 2,
            rect.width(),
            max(2.3, rect.height()),
        )
    else:
        draw_rect = QRectF(
            centre.x() - max(2.3, rect.width()) / 2,
            centre.y() - rect.height() / 2,
            max(2.3, rect.width()),
            rect.height(),
        )
    body = _stadium_path(draw_rect)
    if on_screen:
        contact_shadow(painter, body)

    fill = QColor("#d88c42")
    if on_screen:
        ux, uy = _screen_top_left_unit(painter, screen_offset)
        rm = max(draw_rect.width(), draw_rect.height()) / 2
        glaze = QRadialGradient(
            centre, rm, QPointF(centre.x() + ux * rm * 0.32, centre.y() + uy * rm * 0.32)
        )
        glaze.setColorAt(0.0, QColor("#f7d7ad"))
        glaze.setColorAt(0.36, fill.lighter(110))
        glaze.setColorAt(0.78, fill)
        glaze.setColorAt(1.0, QColor("#9a571e"))
        painter.setBrush(QBrush(glaze))
    else:
        painter.setBrush(QBrush(fill))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(body)

    if on_screen:
        painter.save()
        painter.setClipPath(body)
        ux, uy = _screen_top_left_unit(painter, screen_offset)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 244, 222, 130))
        painter.drawEllipse(
            QPointF(centre.x() + ux * draw_rect.width() * 0.16, centre.y() + uy * draw_rect.height() * 0.18),
            draw_rect.width() * 0.24,
            draw_rect.height() * 0.20,
        )
        painter.restore()

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_outline_pen(selected, "#6e3a10", selected_colour, 0.13))
    painter.drawPath(body)


def _paint_dip(
    painter: QPainter,
    footprint: Footprint,
    placement: BodyPlacement,
    style: BodyStyle,
    keyed: tuple[float, float] | None,
    selected: bool,
    pitch: float,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
    view: TopView | None,
    body_light: _ContactShadow | None = None,
) -> None:
    # Exact physical DIP body rectangle narrower than pin rows.
    if view is not None and not view.body.isEmpty():
        body_rect = view.body.boundingRect()
    else:
        full = _body_rect(placement)
        inset = 0.65
        body_rect = (
            full.adjusted(inset, 0.0, -inset, 0.0)
            if placement.axis == "y"
            else full.adjusted(0.0, inset, 0.0, -inset)
        )

    # Sculpted silver metallic shoulder legs extending cleanly out to every pin hole.
    for pin in footprint.pins:
        px, py = pin.d_col * pitch, pin.d_row * pitch
        if placement.axis == "y":
            on_left = px < body_rect.center().x()
            bx = body_rect.left() + 0.1 if on_left else body_rect.right() - 0.1
            sx = -1.0 if on_left else 1.0
            sh_end = px - sx * 0.55
            leg = QPolygonF(
                [
                    QPointF(bx, py - 0.62),
                    QPointF(sh_end, py - 0.62),
                    QPointF(px - sx * 0.18, py - 0.29),
                    QPointF(px + sx * 0.29, py - 0.29),
                    QPointF(px + sx * 0.29, py + 0.29),
                    QPointF(px - sx * 0.18, py + 0.29),
                    QPointF(sh_end, py + 0.62),
                    QPointF(bx, py + 0.62),
                ]
            )
            lg = QLinearGradient(bx, py - 0.62, px, py + 0.62)
        else:
            on_top = py < body_rect.center().y()
            by = body_rect.top() + 0.1 if on_top else body_rect.bottom() - 0.1
            sy = -1.0 if on_top else 1.0
            sh_end = py - sy * 0.55
            leg = QPolygonF(
                [
                    QPointF(px - 0.62, by),
                    QPointF(px - 0.62, sh_end),
                    QPointF(px - 0.29, py - sy * 0.18),
                    QPointF(px - 0.29, py + sy * 0.29),
                    QPointF(px + 0.29, py + sy * 0.29),
                    QPointF(px + 0.29, py - sy * 0.18),
                    QPointF(px + 0.62, sh_end),
                    QPointF(px + 0.62, by),
                ]
            )
            lg = QLinearGradient(px - 0.62, by, px + 0.62, py)
        if on_screen:
            lg.setColorAt(0.0, QColor("#eef3f9"))
            lg.setColorAt(0.45, QColor("#c1cad6"))
            lg.setColorAt(1.0, QColor("#8692a3"))
            painter.setBrush(QBrush(lg))
        else:
            painter.setBrush(QBrush(QColor("#c4cedb")))
        painter.setPen(QPen(QColor(18, 22, 30, 185), 0.08))
        painter.drawPolygon(leg)

    outer = QPainterPath()
    outer.addRoundedRect(body_rect, 0.30, 0.30)
    if on_screen:
        contact_shadow(painter, outer)

    # Tier 1: Outer chamfered matte-black epoxy skirt.
    painter.setBrush(QBrush(QColor("#1a1d24")))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(outer)

    # Tier 2: Inset flat charcoal top face with sharp top-left inner bevel.
    top_rect = body_rect.adjusted(0.42, 0.42, -0.42, -0.42)
    top_path = QPainterPath()
    top_path.addRoundedRect(top_rect, 0.16, 0.16)
    if on_screen:
        tg = QLinearGradient(top_rect.topLeft(), top_rect.bottomRight())
        tg.setColorAt(0.0, QColor("#323744"))
        tg.setColorAt(0.5, QColor("#2b2f3a"))
        tg.setColorAt(1.0, QColor("#22252f"))
        painter.setBrush(QBrush(tg))
    else:
        painter.setBrush(QBrush(QColor("#2b2f3a")))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(top_path)

    if on_screen and body_light is not None:
        body_light(painter, top_path)

    if on_screen:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 52), 0.10))
        painter.drawLine(top_rect.bottomLeft(), top_rect.topLeft())
        painter.drawLine(top_rect.topLeft(), top_rect.topRight())
        painter.setPen(QPen(QColor(0, 0, 0, 110), 0.10))
        painter.drawLine(top_rect.topRight(), top_rect.bottomRight())
        painter.drawLine(top_rect.bottomRight(), top_rect.bottomLeft())

    # Razor-sharp semicircular pin-1 notch centered on keyed end edge.
    if keyed is not None:
        notch_r = min(body_rect.width(), body_rect.height()) * 0.14
        painter.save()
        painter.setClipPath(outer)
        if placement.axis == "y":
            nc = QPointF(
                body_rect.center().x(),
                body_rect.top() if _keyed_dir(placement, keyed) < 0 else body_rect.bottom(),
            )
        else:
            nc = QPointF(
                body_rect.left() if _keyed_dir(placement, keyed) < 0 else body_rect.right(),
                body_rect.center().y(),
            )
        painter.setBrush(QColor("#111318"))
        painter.setPen(QPen(QColor(215, 224, 236, 130), 0.09))
        if writes_svg(painter):
            # QSvgGenerator writes no clip, and the notch stood out of its chip as a disc.
            whole = QPainterPath()
            whole.addEllipse(nc, notch_r, notch_r)
            painter.drawPath(whole.intersected(outer))
        else:
            painter.drawEllipse(nc, notch_r, notch_r)
        painter.restore()

        # Crisp recessed circular pin-1 dot beside pin 1.
        dot_r = max(0.32, min(body_rect.width(), body_rect.height()) * 0.075)
        inset = dot_r * 2.1
        dx = math.copysign(top_rect.width() / 2 - inset * 0.75, keyed[0] - body_rect.center().x())
        dy = math.copysign(top_rect.height() / 2 - inset * 0.75, keyed[1] - body_rect.center().y())
        dot_c = QPointF(body_rect.center().x() + dx, body_rect.center().y() + dy)
        painter.setBrush(QColor("#181b22"))
        painter.setPen(QPen(QColor(200, 210, 225, 115), 0.08))
        painter.drawEllipse(dot_c, dot_r, dot_r)

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.14))
    painter.drawPath(outer)


def _d_body_path(placement: BodyPlacement, shrink: float = 0.0) -> QPainterPath:
    profile = flat_face_profile(placement.size_x, placement.size_y)
    towards_x, towards_y = FLAT_FACE_LOCAL
    cx = placement.centre_x + profile.shift * towards_x
    cy = placement.centre_y + profile.shift * towards_y
    r = max(0.4, profile.radius - shrink)
    flat = max(0.2, profile.flat - shrink)
    circle = QPainterPath()
    circle.addEllipse(QPointF(cx, cy), r, r)
    side = QRectF(cx - r, cy - r, 2 * r, 2 * r)
    if towards_y > 0:
        side.setBottom(cy + flat)
    elif towards_y < 0:
        side.setTop(cy - flat)
    elif towards_x > 0:
        side.setRight(cx + flat)
    else:
        side.setLeft(cx - flat)
    chord = QPainterPath()
    chord.addRect(side)
    return circle.intersected(chord)


def _paint_to92(
    painter: QPainter,
    footprint: Footprint,
    placement: BodyPlacement,
    style: BodyStyle,
    selected: bool,
    pitch: float,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
) -> None:
    centre = QPointF(placement.centre_x, placement.centre_y)
    for pin in footprint.pins:
        pt = QPointF(pin.d_col * pitch, pin.d_row * pitch)
        _paint_metallic_lead(painter, pt, centre, 0.42, on_screen)
        _paint_pad_lead_cap(painter, pt, 0.32, on_screen)

    outer = _d_body_path(placement, 0.0)
    if on_screen:
        contact_shadow(painter, outer)
    painter.setBrush(QBrush(QColor("#1c1f26")))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(outer)

    inner = _d_body_path(placement, 0.28)
    box = inner.boundingRect()
    if on_screen:
        tg = QLinearGradient(box.topLeft(), box.bottomRight())
        tg.setColorAt(0.0, QColor("#363b48"))
        tg.setColorAt(0.5, QColor("#2c303b"))
        tg.setColorAt(1.0, QColor("#20232c"))
        painter.setBrush(QBrush(tg))
    else:
        painter.setBrush(QBrush(QColor("#2c303b")))
    painter.drawPath(inner)

    if on_screen:
        obox = outer.boundingRect()
        fx, fy = FLAT_FACE_LOCAL
        painter.save()
        painter.setClipPath(outer)
        painter.setPen(QPen(QColor(220, 228, 240, 130), 0.12))
        if abs(fy) >= abs(fx):
            ye = obox.bottom() - 0.12 if fy > 0 else obox.top() + 0.12
            painter.drawLine(QPointF(obox.left() + 0.35, ye), QPointF(obox.right() - 0.35, ye))
        else:
            xe = obox.right() - 0.12 if fx > 0 else obox.left() + 0.12
            painter.drawLine(QPointF(xe, obox.top() + 0.35), QPointF(xe, obox.bottom() - 0.35))
        painter.restore()

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.13))
    painter.drawPath(outer)


def _paint_to220(
    painter: QPainter,
    footprint: Footprint,
    placement: BodyPlacement,
    style: BodyStyle,
    selected: bool,
    pitch: float,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    centre = rect.center()
    pin_avg_x = sum(p.d_col * pitch for p in footprint.pins) / max(len(footprint.pins), 1)
    pin_avg_y = sum(p.d_row * pitch for p in footprint.pins) / max(len(footprint.pins), 1)
    for pin in footprint.pins:
        pt = QPointF(pin.d_col * pitch, pin.d_row * pitch)
        _paint_metallic_lead(painter, pt, QPointF(pt.x(), centre.y()) if placement.axis == "x" else QPointF(centre.x(), pt.y()), 0.62, on_screen)
        _paint_pad_lead_cap(painter, pt, 0.38, on_screen)

    outer = QPainterPath()
    outer.addRoundedRect(rect, 0.22, 0.22)
    if on_screen:
        contact_shadow(painter, outer)

    # Split into heatsink tab (away from pins) and dark epoxy body (near pins).
    if placement.axis == "x":
        tab_top = pin_avg_y >= centre.y()
        tab_h = rect.height() * 0.32
        tab_rect = QRectF(rect.left(), rect.top() if tab_top else rect.bottom() - tab_h, rect.width(), tab_h)
        body_rect = QRectF(rect.left(), tab_rect.bottom() if tab_top else rect.top(), rect.width(), rect.height() - tab_h)
        mg = QLinearGradient(tab_rect.topLeft(), tab_rect.bottomRight())
    else:
        tab_left = pin_avg_x >= centre.x()
        tab_w = rect.width() * 0.32
        tab_rect = QRectF(rect.left() if tab_left else rect.right() - tab_w, rect.top(), tab_w, rect.height())
        body_rect = QRectF(tab_rect.right() if tab_left else rect.left(), rect.top(), rect.width() - tab_w, rect.height())
        mg = QLinearGradient(tab_rect.topLeft(), tab_rect.bottomRight())

    painter.save()
    painter.setClipPath(outer)
    if on_screen:
        mg.setColorAt(0.0, QColor("#eef3f8"))
        mg.setColorAt(0.32, QColor("#b2becd"))
        mg.setColorAt(0.65, QColor("#e4ebf4"))
        mg.setColorAt(1.0, QColor("#8894a6"))
        painter.setBrush(QBrush(mg))
    else:
        painter.setBrush(QBrush(QColor("#c8d0dc")))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRect(tab_rect)

    # Stepped mounting-bolt notch hint at outer tab center.
    painter.setBrush(QColor(32, 38, 48, 120))
    if placement.axis == "x":
        painter.drawEllipse(QPointF(tab_rect.center().x(), tab_rect.top() if pin_avg_y >= centre.y() else tab_rect.bottom()), 1.0, 0.45)
    else:
        painter.drawEllipse(QPointF(tab_rect.left() if pin_avg_x >= centre.x() else tab_rect.right(), tab_rect.center().y()), 0.45, 1.0)

    # Epoxy body skirt + flat top.
    painter.setBrush(QBrush(QColor("#1c1f26")))
    painter.drawRect(body_rect)
    top_r = body_rect.adjusted(0.30, 0.26, -0.30, -0.26)
    if on_screen:
        bg = QLinearGradient(top_r.topLeft(), top_r.bottomRight())
        bg.setColorAt(0.0, QColor("#343946"))
        bg.setColorAt(1.0, QColor("#232630"))
        painter.setBrush(QBrush(bg))
    else:
        painter.setBrush(QBrush(QColor("#2a2e38")))
    painter.drawRoundedRect(top_r, 0.14, 0.14)

    # Separation seam between tab and body.
    painter.setPen(QPen(QColor(8, 10, 14, 210), 0.14))
    if placement.axis == "x":
        sy = body_rect.top() if pin_avg_y >= centre.y() else body_rect.bottom()
        painter.drawLine(QPointF(rect.left(), sy), QPointF(rect.right(), sy))
    else:
        sx = body_rect.left() if pin_avg_x >= centre.x() else body_rect.right()
        painter.drawLine(QPointF(sx, rect.top()), QPointF(sx, rect.bottom()))
    painter.restore()

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.14))
    painter.drawPath(outer)


def _paint_screw_terminal(
    painter: QPainter,
    footprint: Footprint,
    placement: BodyPlacement,
    style: BodyStyle,
    selected: bool,
    pitch: float,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
) -> None:
    del style
    rect = _body_rect(placement)
    outer = _chamfer_rect_path(rect, 0.34)
    if on_screen:
        contact_shadow(painter, outer)

    # Real inter-pole pitch from pin coordinates (5.08 mm on KF301, NOT 2.54 mm grid pitch).
    along_x = placement.axis == "x"
    coords = sorted({(p.d_col if along_x else p.d_row) * pitch for p in footprint.pins})
    if len(coords) >= 2:
        pole_pitch = min(b - a for a, b in itertools.pairwise(coords))
    else:
        pole_pitch = rect.width() if along_x else rect.height()
    depth = rect.height() if along_x else rect.width()

    entry = wire_entry(footprint)
    dx, dy = entry if entry is not None else (0.0, 1.0)
    # Signed direction across the depth axis pointing TOWARD the wire-entry mouth.
    entry_sign = dy if along_x else dx
    if entry_sign == 0.0:
        entry_sign = 1.0

    # Vivid Phoenix/KF301 green distinct from FR-4 olive substrate.
    green = QColor("#1f9a54")
    if on_screen:
        hg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        hg.setColorAt(0.0, QColor("#29b364"))
        hg.setColorAt(0.52, green)
        hg.setColorAt(1.0, QColor("#15733d"))
        painter.setBrush(QBrush(hg))
    else:
        painter.setBrush(QBrush(green))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(outer)

    # 3 architectural depth zones: raised back ridge (20%), screw deck (56%), sloped apron (24%).
    ridge_d = depth * 0.20
    apron_d = depth * 0.24
    deck_d = depth - ridge_d - apron_d

    if along_x:
        if entry_sign > 0:
            ridge_rect = QRectF(rect.left(), rect.top(), rect.width(), ridge_d)
            apron_rect = QRectF(rect.left(), rect.bottom() - apron_d, rect.width(), apron_d)
            deck_mid = rect.top() + ridge_d + deck_d / 2
            ridge_seam = rect.top() + ridge_d
            apron_seam = rect.bottom() - apron_d
        else:
            ridge_rect = QRectF(rect.left(), rect.bottom() - ridge_d, rect.width(), ridge_d)
            apron_rect = QRectF(rect.left(), rect.top(), rect.width(), apron_d)
            deck_mid = rect.top() + apron_d + deck_d / 2
            ridge_seam = rect.bottom() - ridge_d
            apron_seam = rect.top() + apron_d
    else:
        if entry_sign > 0:
            ridge_rect = QRectF(rect.left(), rect.top(), ridge_d, rect.height())
            apron_rect = QRectF(rect.right() - apron_d, rect.top(), apron_d, rect.height())
            deck_mid = rect.left() + ridge_d + deck_d / 2
            ridge_seam = rect.left() + ridge_d
            apron_seam = rect.right() - apron_d
        else:
            ridge_rect = QRectF(rect.right() - ridge_d, rect.top(), ridge_d, rect.height())
            apron_rect = QRectF(rect.left(), rect.top(), apron_d, rect.height())
            deck_mid = rect.left() + apron_d + deck_d / 2
            ridge_seam = rect.right() - ridge_d
            apron_seam = rect.left() + apron_d

    painter.save()
    painter.setClipPath(outer)

    # Back wall ridge (lighter raised lip opposite wire entry).
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#28af62" if on_screen else "#26a65d"))
    painter.drawRect(ridge_rect)

    # Sloped front wire-entry apron (deeper bevelled edge on wire entry side).
    painter.setBrush(QColor("#177b41" if on_screen else "#188244"))
    painter.drawRect(apron_rect)

    if on_screen:
        # Crisp step shadow cast by raised back ridge into the screw deck.
        if along_x:
            sh_y = ridge_seam + (0.28 if entry_sign > 0 else -0.28)
            sh = QLinearGradient(rect.left(), ridge_seam, rect.left(), sh_y)
            sh.setColorAt(0.0, QColor(6, 28, 14, 155))
            sh.setColorAt(1.0, QColor(6, 28, 14, 0))
            painter.fillRect(
                QRectF(rect.left(), min(ridge_seam, sh_y), rect.width(), abs(sh_y - ridge_seam)), sh
            )
            painter.setPen(QPen(QColor(180, 255, 205, 95), 0.12))
            painter.drawLine(QPointF(rect.left(), ridge_seam), QPointF(rect.right(), ridge_seam))
            # Crisp bevel transition line into the sloped front apron.
            painter.setPen(QPen(QColor(165, 245, 195, 72), 0.10))
            painter.drawLine(QPointF(rect.left(), apron_seam), QPointF(rect.right(), apron_seam))
            painter.setPen(QPen(QColor(7, 32, 17, 130), 0.09))
            adj = -0.10 if entry_sign > 0 else 0.10
            painter.drawLine(QPointF(rect.left(), apron_seam + adj), QPointF(rect.right(), apron_seam + adj))
        else:
            sh_x = ridge_seam + (0.28 if entry_sign > 0 else -0.28)
            sh = QLinearGradient(ridge_seam, rect.top(), sh_x, rect.top())
            sh.setColorAt(0.0, QColor(6, 28, 14, 155))
            sh.setColorAt(1.0, QColor(6, 28, 14, 0))
            painter.fillRect(
                QRectF(min(ridge_seam, sh_x), rect.top(), abs(sh_x - ridge_seam), rect.height()), sh
            )
            painter.setPen(QPen(QColor(180, 255, 205, 95), 0.12))
            painter.drawLine(QPointF(ridge_seam, rect.top()), QPointF(ridge_seam, rect.bottom()))
            painter.setPen(QPen(QColor(165, 245, 195, 72), 0.10))
            painter.drawLine(QPointF(apron_seam, rect.top()), QPointF(apron_seam, rect.bottom()))
            painter.setPen(QPen(QColor(7, 32, 17, 130), 0.09))
            adj = -0.10 if entry_sign > 0 else 0.10
            painter.drawLine(QPointF(apron_seam + adj, rect.top()), QPointF(apron_seam + adj, rect.bottom()))

    # Inter-pole dovetail divider seams with interlock jog on the back ridge.
    if len(coords) >= 2:
        for a, b in itertools.pairwise(coords):
            mid = (a + b) / 2
            step_j = 0.24
            if along_x:
                s0 = ridge_rect.bottom() if entry_sign > 0 else ridge_rect.top()
                outer_y = rect.top() if entry_sign > 0 else rect.bottom()
                seam = QPainterPath(QPointF(mid - step_j, outer_y))
                seam.lineTo(mid + step_j, s0 - (ridge_d * 0.45) * entry_sign)
                seam.lineTo(mid, s0)
                seam.lineTo(mid, rect.bottom() if entry_sign > 0 else rect.top())
            else:
                s0 = ridge_rect.right() if entry_sign > 0 else ridge_rect.left()
                outer_x = rect.left() if entry_sign > 0 else rect.right()
                seam = QPainterPath(QPointF(outer_x, mid - step_j))
                seam.lineTo(s0 - (ridge_d * 0.45) * entry_sign, mid + step_j)
                seam.lineTo(s0, mid)
                seam.lineTo(rect.right() if entry_sign > 0 else rect.left(), mid)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(7, 30, 16, 205), 0.16))
            painter.drawPath(seam)
            if on_screen:
                painter.setPen(QPen(QColor(150, 245, 185, 80), 0.08))
                painter.drawPath(seam.translated(0.11 if along_x else 0.0, 0.0 if along_x else 0.11))

    # Properly scaled turret screw wells + combo Phillips/slotted steel screws + wire funnels.
    well_r = max(0.75, min(pole_pitch * 0.37, deck_d * 0.44))
    screw_r = well_r * 0.80
    mouth_w = pole_pitch * 0.54
    mouth_d = apron_d * 0.72

    for pin in footprint.pins:
        px, py = pin.d_col * pitch, pin.d_row * pitch

        # Wire funnel mouth recessed cleanly in the sloped front apron.
        if along_x:
            my = rect.bottom() - mouth_d if entry_sign > 0 else rect.top()
            mrect = QRectF(px - mouth_w / 2, my, mouth_w, mouth_d)
            cage = QRectF(mrect.left() + mouth_w * 0.16, mrect.center().y() - 0.18, mouth_w * 0.68, 0.36)
            sc = QPointF(px, deck_mid)
        else:
            mx = rect.right() - mouth_d if entry_sign > 0 else rect.left()
            mrect = QRectF(mx, py - mouth_w / 2, mouth_d, mouth_w)
            cage = QRectF(mrect.center().x() - 0.18, mrect.top() + mouth_w * 0.16, 0.36, mouth_w * 0.68)
            sc = QPointF(deck_mid, py)

        painter.setBrush(QColor("#092213"))
        painter.setPen(QPen(QColor(180, 255, 205, 42), 0.07))
        painter.drawRoundedRect(mrect, 0.16, 0.16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(185, 165, 115, 110))
        painter.drawRoundedRect(cage, 0.08, 0.08)

        # Keep screw turret strictly inside housing deck.
        sc = QPointF(
            max(rect.left() + well_r + 0.25, min(rect.right() - well_r - 0.25, sc.x())),
            max(rect.top() + well_r + 0.25, min(rect.bottom() - well_r - 0.25, sc.y())),
        )

        # Concentric raised plastic turret ring around the screw well.
        turret_r = well_r + 0.16
        painter.setBrush(QColor("#23a359" if on_screen else green))
        painter.setPen(QPen(QColor(180, 255, 205, 92) if on_screen else QColor("#0b3d20"), 0.10))
        painter.drawEllipse(sc, turret_r, turret_r)

        # Deep dark cylindrical screw well with radial inner shadow.
        if on_screen:
            wg = QRadialGradient(sc, well_r)
            wg.setColorAt(0.0, QColor("#081d11"))
            wg.setColorAt(0.72, QColor("#0b2616"))
            wg.setColorAt(1.0, QColor("#05140b"))
            painter.setBrush(QBrush(wg))
        else:
            painter.setBrush(QColor("#0b2616"))
        painter.setPen(QPen(QColor(4, 18, 9, 220), 0.08))
        painter.drawEllipse(sc, well_r, well_r)

        # Large brushed-steel combo Phillips + slotted screw head.
        if on_screen:
            sg = QLinearGradient(sc.x() - screw_r, sc.y() - screw_r, sc.x() + screw_r, sc.y() + screw_r)
            sg.setColorAt(0.0, QColor("#f5f8fc"))
            sg.setColorAt(0.32, QColor("#c4cedb"))
            sg.setColorAt(0.62, QColor("#e6ecf4"))
            sg.setColorAt(1.0, QColor("#7c8798"))
            painter.setBrush(QBrush(sg))
        else:
            painter.setBrush(QColor("#cbd4df"))
        painter.setPen(QPen(QColor(18, 22, 28, 210), 0.09))
        painter.drawEllipse(sc, screw_r, screw_r)

        if on_screen:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 95), 0.07))
            painter.drawEllipse(sc, screw_r * 0.84, screw_r * 0.84)

        # Diagonal primary slot + perpendicular Phillips cross groove + bright catch-light lip.
        d_main = screw_r * 0.72 * 0.7071
        d_cross = screw_r * 0.48 * 0.7071
        slot_pen = QPen(QColor("#1a1f28"), max(0.24, screw_r * 0.28))
        slot_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(slot_pen)
        painter.drawLine(QPointF(sc.x() - d_main, sc.y() + d_main), QPointF(sc.x() + d_main, sc.y() - d_main))
        cross_pen = QPen(QColor("#1e242e"), max(0.18, screw_r * 0.20))
        cross_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(cross_pen)
        painter.drawLine(QPointF(sc.x() - d_cross, sc.y() - d_cross), QPointF(sc.x() + d_cross, sc.y() + d_cross))
        if on_screen:
            painter.setPen(QPen(QColor(255, 255, 255, 175), 0.09))
            lip_off = screw_r * 0.14
            painter.drawLine(
                QPointF(sc.x() - d_main + lip_off, sc.y() + d_main + lip_off),
                QPointF(sc.x() + d_main + lip_off, sc.y() - d_main + lip_off),
            )

    if on_screen:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(180, 255, 205, 68), 0.12))
        painter.drawPath(outer.translated(0.08, 0.08))
    painter.restore()

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_outline_pen(selected, "#0b3d20", selected_colour, 0.15))
    painter.drawPath(outer)


def _paint_pin_header_or_socket(
    painter: QPainter,
    footprint: Footprint,
    style: BodyStyle,
    selected: bool,
    pitch: float,
    *,
    is_socket: bool,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
) -> None:
    cells: list[QPainterPath] = []
    full = QPainterPath()
    cell_half = min(1.23, pitch * 0.485)
    for pin in footprint.pins:
        px, py = pin.d_col * pitch, pin.d_row * pitch
        cell = _chamfer_rect_path(QRectF(px - cell_half, py - cell_half, 2 * cell_half, 2 * cell_half), 0.36)
        cells.append(cell)
        full = full.united(cell)
    if on_screen:
        contact_shadow(painter, full)

    for pin, cell in zip(footprint.pins, cells, strict=True):
        px, py = pin.d_col * pitch, pin.d_row * pitch
        painter.setBrush(QBrush(QColor("#1c1f26")))
        painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.10))
        painter.drawPath(cell)
        if on_screen:
            painter.save()
            painter.setClipPath(cell)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 42), 0.10))
            painter.drawPath(cell.translated(0.08, 0.08))
            painter.restore()

        if is_socket:
            mouth = QRectF(px - 0.47, py - 0.47, 0.94, 0.94)
            painter.setBrush(QColor("#080a0e"))
            painter.setPen(QPen(QColor(255, 255, 255, 36), 0.07))
            painter.drawRect(mouth)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#e5b93c"))
            painter.drawRect(QRectF(px - 0.28, py - 0.18, 0.14, 0.36))
            painter.drawRect(QRectF(px + 0.14, py - 0.18, 0.14, 0.36))
        else:
            collar = QRectF(px - 0.49, py - 0.49, 0.98, 0.98)
            painter.setBrush(QColor("#0c0e12"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(collar)
            post = QRectF(px - 0.38, py - 0.38, 0.76, 0.76)
            if on_screen:
                pg = QLinearGradient(post.topLeft(), post.bottomRight())
                pg.setColorAt(0.0, QColor("#fef08a"))
                pg.setColorAt(0.45, QColor("#eab308"))
                pg.setColorAt(1.0, QColor("#a16207"))
                painter.setBrush(QBrush(pg))
            else:
                painter.setBrush(QBrush(QColor("#eab308")))
            painter.setPen(QPen(QColor(28, 20, 4, 210), 0.06))
            painter.drawRect(post)
            if on_screen:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#fffbeb"))
                painter.drawRect(QRectF(px - 0.30, py - 0.30, 0.22, 0.22))


def _paint_tactile_switch(
    painter: QPainter,
    footprint: Footprint,
    placement: BodyPlacement,
    style: BodyStyle,
    selected: bool,
    pitch: float,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    centre = rect.center()
    for pin in footprint.pins:
        pt = QPointF(pin.d_col * pitch, pin.d_row * pitch)
        _paint_metallic_lead(painter, pt, QPointF(centre.x(), pt.y()), 0.56, on_screen)
        _paint_pad_lead_cap(painter, pt, 0.34, on_screen)

    outer = _chamfer_rect_path(rect, 0.38)
    if on_screen:
        contact_shadow(painter, outer)
        steel = QLinearGradient(rect.topLeft(), rect.bottomRight())
        steel.setColorAt(0.0, QColor("#d2dae4"))
        steel.setColorAt(0.5, QColor("#c0c9d4"))
        steel.setColorAt(1.0, QColor("#aeb8c6"))
        painter.setBrush(QBrush(steel))
    else:
        painter.setBrush(QBrush(QColor("#c4cdd8")))
    painter.setPen(_outline_pen(selected, "#424a56", selected_colour, 0.13))
    painter.drawPath(outer)

    # 4 delicate dark heat-stake corner dots.
    rivet_r = max(0.24, min(rect.width(), rect.height()) * 0.055)
    inset = max(0.75, min(rect.width(), rect.height()) * 0.16)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(22, 26, 34, 225))
    for sx in (-1, 1):
        for sy in (-1, 1):
            painter.drawEllipse(
                QPointF(centre.x() + sx * (rect.width() / 2 - inset), centre.y() + sy * (rect.height() / 2 - inset)),
                rivet_r,
                rivet_r,
            )

    # Recessed collar + dimensional matte-charcoal push-button cap.
    btn_r = min(rect.width(), rect.height()) * 0.27
    painter.setBrush(QColor(30, 34, 42, 200))
    painter.setPen(QPen(QColor(18, 20, 26, 165), 0.10))
    painter.drawEllipse(centre, btn_r * 1.18, btn_r * 1.18)
    if on_screen:
        bg = QRadialGradient(centre, btn_r, QPointF(centre.x() - btn_r * 0.28, centre.y() - btn_r * 0.28))
        bg.setColorAt(0.0, QColor("#3e4452"))
        bg.setColorAt(0.65, QColor("#282c36"))
        bg.setColorAt(1.0, QColor("#181b22"))
        painter.setBrush(QBrush(bg))
    else:
        painter.setBrush(QBrush(QColor("#282c36")))
    painter.setPen(QPen(QColor(12, 14, 18, 220), 0.10))
    painter.drawEllipse(centre, btn_r, btn_r)
    if on_screen:
        arc = QPainterPath()
        ar = btn_r * 0.66
        arect = QRectF(centre.x() - ar, centre.y() - ar, ar * 2, ar * 2)
        arc.arcMoveTo(arect, 118)
        arc.arcTo(arect, 118, 56)
        hl = QPen(QColor(255, 255, 255, 92), max(0.14, btn_r * 0.13))
        hl.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(hl)
        painter.drawPath(arc)


def _paint_relay(
    painter: QPainter,
    placement: BodyPlacement,
    style: BodyStyle,
    selected: bool,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    body_light: _ContactShadow | None,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    outer = QPainterPath()
    outer.addRoundedRect(rect, 0.45, 0.45)
    if on_screen:
        contact_shadow(painter, outer)

    col = QColor(style.fill)
    if on_screen:
        rg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        rg.setColorAt(0.0, col.lighter(108))
        rg.setColorAt(0.55, col)
        rg.setColorAt(1.0, col.darker(118))
        painter.setBrush(QBrush(rg))
    else:
        painter.setBrush(QBrush(col))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(outer)

    if on_screen and body_light is not None:
        body_light(painter, outer)

    if on_screen:
        lip = rect.adjusted(0.45, 0.45, -0.45, -0.45)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 38), 0.11))
        painter.drawRoundedRect(lip, 0.30, 0.30)

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.14))
    painter.drawPath(outer)


def _paint_potentiometer(
    painter: QPainter,
    placement: BodyPlacement,
    style: BodyStyle,
    selected: bool,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    centre = rect.center()
    radius = min(rect.width(), rect.height()) / 2
    outer = QPainterPath()
    outer.addEllipse(centre, radius, radius)
    if on_screen:
        contact_shadow(painter, outer)

    ring_col = QColor("#24467c")
    if on_screen:
        rg = QRadialGradient(centre, radius, QPointF(centre.x() - radius * 0.25, centre.y() - radius * 0.25))
        rg.setColorAt(0.0, ring_col.lighter(126))
        rg.setColorAt(0.82, ring_col)
        rg.setColorAt(1.0, ring_col.darker(140))
        painter.setBrush(QBrush(rg))
    else:
        painter.setBrush(QBrush(ring_col))
    painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.14))
    painter.drawPath(outer)

    # Refined satin brushed-aluminium flange (not blinding pure white).
    flange = radius * 0.80
    if on_screen:
        fg = QLinearGradient(centre.x() - flange, centre.y() - flange, centre.x() + flange, centre.y() + flange)
        fg.setColorAt(0.0, QColor("#cfd7e2"))
        fg.setColorAt(0.32, QColor("#a4afbe"))
        fg.setColorAt(0.64, QColor("#c8d1dd"))
        fg.setColorAt(1.0, QColor("#8692a2"))
        painter.setBrush(QBrush(fg))
    else:
        painter.setBrush(QBrush(QColor("#c6ced8")))
    painter.setPen(QPen(QColor(18, 28, 44, 190), 0.16))
    painter.drawEllipse(centre, flange, flange)

    bushing = radius * _POT_BUSHING_SHARE
    shaft = radius * _POT_SHAFT_SHARE
    if on_screen:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 62))
        painter.drawEllipse(
            QPointF(centre.x() + radius * 0.06, centre.y() + radius * 0.08),
            bushing * 1.05,
            bushing * 1.05,
        )
        bg = QRadialGradient(centre, bushing, QPointF(centre.x() - bushing * 0.25, centre.y() - bushing * 0.25))
        bg.setColorAt(0.0, QColor("#dce3ec"))
        bg.setColorAt(0.55, QColor("#96a1b2"))
        bg.setColorAt(1.0, QColor("#5d6776"))
        painter.setBrush(QBrush(bg))
    else:
        painter.setBrush(QBrush(QColor("#9ea8b8")))
    painter.setPen(QPen(QColor(22, 28, 38, 190), 0.13))
    painter.drawEllipse(centre, bushing, bushing)

    if on_screen:
        sg = QRadialGradient(centre, shaft, QPointF(centre.x() - shaft * 0.24, centre.y() - shaft * 0.24))
        sg.setColorAt(0.0, QColor("#edf2f7"))
        sg.setColorAt(0.58, QColor("#bcc5d2"))
        sg.setColorAt(1.0, QColor("#798494"))
        painter.setBrush(QBrush(sg))
    else:
        painter.setBrush(QBrush(QColor("#ccd3de")))
    painter.setPen(QPen(QColor(22, 28, 38, 190), 0.12))
    painter.drawEllipse(centre, shaft, shaft)

    painter.setPen(QPen(QColor(42, 48, 58, 190), 0.10))
    for tooth in range(_POT_KNURL_TEETH):
        angle = 2 * math.pi * tooth / _POT_KNURL_TEETH
        dx, dy = math.cos(angle), math.sin(angle)
        painter.drawLine(
            QPointF(centre.x() + shaft * 0.74 * dx, centre.y() + shaft * 0.74 * dy),
            QPointF(centre.x() + shaft * dx, centre.y() + shaft * dy),
        )
    slot = QPen(QColor(24, 28, 36, 232), shaft * 0.28)
    slot.setCapStyle(Qt.PenCapStyle.FlatCap)
    painter.setPen(slot)
    painter.drawLine(QPointF(centre.x() - shaft * 0.72, centre.y()), QPointF(centre.x() + shaft * 0.72, centre.y()))
    if on_screen:
        painter.setPen(QPen(QColor(255, 255, 255, 160), 0.08))
        painter.drawLine(
            QPointF(centre.x() - shaft * 0.70, centre.y() + shaft * 0.16),
            QPointF(centre.x() + shaft * 0.70, centre.y() + shaft * 0.16),
        )


def _paint_crystal(
    painter: QPainter,
    footprint: Footprint,
    placement: BodyPlacement,
    style: BodyStyle,
    selected: bool,
    pitch: float,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    centre = rect.center()
    for pin in footprint.pins:
        pt = QPointF(pin.d_col * pitch, pin.d_row * pitch)
        _paint_metallic_lead(painter, pt, centre, 0.42, on_screen)

    base_path = _stadium_path(rect)
    if on_screen:
        contact_shadow(painter, base_path)
        bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QColor("#b8c2d0"))
        bg.setColorAt(0.5, QColor("#9da7b6"))
        bg.setColorAt(1.0, QColor("#8a95a6"))
        painter.setBrush(QBrush(bg))
    else:
        painter.setBrush(QBrush(QColor("#b8c2d0")))
    painter.setPen(_outline_pen(selected, "#48505c", selected_colour, 0.13))
    painter.drawPath(base_path)

    can_rect = rect.adjusted(0.45, 0.45, -0.45, -0.45)
    can = _stadium_path(can_rect)
    if on_screen:
        cg = QLinearGradient(can_rect.topLeft(), can_rect.bottomRight())
        cg.setColorAt(0.0, QColor("#eef3f8"))
        cg.setColorAt(0.38, QColor("#b4bfce"))
        cg.setColorAt(0.68, QColor("#dce4ee"))
        cg.setColorAt(1.0, QColor("#949faf"))
        painter.setBrush(QBrush(cg))
    else:
        painter.setBrush(QBrush(QColor("#d0d7e2")))
    painter.setPen(QPen(QColor(60, 68, 80, 175), 0.10))
    painter.drawPath(can)


def _paint_box_film(
    painter: QPainter,
    placement: BodyPlacement,
    style: BodyStyle,
    selected: bool,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    selected_colour: QColor,
) -> None:
    rect = _body_rect(placement)
    outer = _chamfer_rect_path(rect, 0.28)
    if on_screen:
        contact_shadow(painter, outer)
    col = QColor(style.fill)
    if on_screen:
        fg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        fg.setColorAt(0.0, col.lighter(118))
        fg.setColorAt(0.55, col)
        fg.setColorAt(1.0, col.darker(120))
        painter.setBrush(QBrush(fg))
    else:
        painter.setBrush(QBrush(col))
    painter.setPen(_outline_pen(selected, style.edge, selected_colour, 0.13))
    painter.drawPath(outer)
    if on_screen:
        lip = rect.adjusted(0.32, 0.32, -0.32, -0.32)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 48), 0.10))
        painter.drawRoundedRect(lip, 0.16, 0.16)


def paint_bespoke_2d(
    painter: QPainter,
    footprint: Footprint,
    placement: BodyPlacement,
    style: BodyStyle,
    keyed: tuple[float, float] | None,
    selected: bool,
    pitch: float,
    *,
    bands: tuple[str, ...] | None,
    on_screen: bool,
    contact_shadow: _ContactShadow,
    screen_offset: _ScreenOffset,
    selected_colour: QColor,
    view: TopView | None = None,
    body_light: _ContactShadow | None = None,
) -> bool:
    """Paint one of :data:`BESPOKE_ARCHETYPES` in local mm; True if drawn."""
    arch = footprint.body.archetype
    if arch not in BESPOKE_ARCHETYPES:
        return False

    if arch == "axial-cylinder":
        if footprint.polarized:
            _paint_axial_diode(
                painter, footprint, placement, style, keyed, selected, pitch,
                on_screen, contact_shadow, selected_colour,
            )
        else:
            _paint_axial_resistor(
                painter, footprint, placement, style, selected, pitch, bands,
                on_screen, contact_shadow, selected_colour,
            )
    elif arch == "led-round":
        _paint_led(
            painter, placement, style, keyed, selected,
            on_screen, contact_shadow, screen_offset, selected_colour,
        )
    elif arch == "radial-electrolytic":
        _paint_electrolytic(
            painter, placement, style, keyed, selected,
            on_screen, contact_shadow, screen_offset, selected_colour,
        )
    elif arch == "disc-ceramic":
        _paint_disc_ceramic(
            painter, footprint, placement, style, selected, pitch,
            on_screen, contact_shadow, screen_offset, selected_colour,
        )
    elif arch == "dip":
        _paint_dip(
            painter, footprint, placement, style, keyed, selected, pitch,
            on_screen, contact_shadow, selected_colour, view, body_light,
        )
    elif arch == "to92":
        _paint_to92(
            painter, footprint, placement, style, selected, pitch,
            on_screen, contact_shadow, selected_colour,
        )
    elif arch == "to220":
        _paint_to220(
            painter, footprint, placement, style, selected, pitch,
            on_screen, contact_shadow, selected_colour,
        )
    elif arch == "screw-terminal":
        _paint_screw_terminal(
            painter, footprint, placement, style, selected, pitch,
            on_screen, contact_shadow, selected_colour,
        )
    elif arch == "pin-header":
        _paint_pin_header_or_socket(
            painter, footprint, style, selected, pitch,
            is_socket=False, on_screen=on_screen,
            contact_shadow=contact_shadow, selected_colour=selected_colour,
        )
    elif arch == "pin-socket":
        _paint_pin_header_or_socket(
            painter, footprint, style, selected, pitch,
            is_socket=True, on_screen=on_screen,
            contact_shadow=contact_shadow, selected_colour=selected_colour,
        )
    elif arch == "tactile-switch":
        _paint_tactile_switch(
            painter, footprint, placement, style, selected, pitch,
            on_screen, contact_shadow, selected_colour,
        )
    elif arch == "relay-box":
        _paint_relay(
            painter, placement, style, selected,
            on_screen, contact_shadow, body_light, selected_colour,
        )
    elif arch == "potentiometer":
        _paint_potentiometer(
            painter, placement, style, selected,
            on_screen, contact_shadow, selected_colour,
        )
    elif arch == "crystal-hc49":
        _paint_crystal(
            painter, footprint, placement, style, selected, pitch,
            on_screen, contact_shadow, selected_colour,
        )
    elif arch == "box-film":
        _paint_box_film(
            painter, placement, style, selected,
            on_screen, contact_shadow, selected_colour,
        )
    return True


__all__ = ["BESPOKE_ARCHETYPES", "paint_bespoke_2d"]
