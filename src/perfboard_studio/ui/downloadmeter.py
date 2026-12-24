"""How far a download has got, drawn as light running along the traces of a board.

The whole surface it is given is the meter: a bundle of traces laid across the strip, or
across Home's card, behind the words and the buttons. The light fills them from the left as
the bytes come, packets run along the part that is lit, and when the file has landed and its
checksum matched, green comes back along them from the far end and the surface is quiet again.

It is a ``QProgressBar`` still -- ``value``, ``maximum``, hidden and shown -- so whatever asks
how far a download is asks it as before. It is in no layout: it covers its parent, under the
parent's other children, and takes no click.

THE LIGHT IS THE BYTES AND NOTHING ELSE. It eases to each new figure, because the network
hands them over in lumps, and never runs ahead of the last one it was given. The packets say
only that bytes are coming, so ``set_flowing(False)`` takes them away when none are. With no
length given (``maximum`` 0) there is nothing to be a fraction of: the traces stay unlit and
the packets run.

THE TRACES ARE LAID AS TRACES ARE: in lanes, turning by 45 degrees into a lane that is free,
so no two ever cross or touch. Words are read over them, so they are faint under ``quiet_px``.

Every movement goes through ``motion``: reduced, the light stands at the figure, nothing runs
and a finished download is simply put away. No timer runs while it is hidden.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from itertools import pairwise

from PySide6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QEvent,
    QObject,
    QPointF,
    QRectF,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QHideEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QRadialGradient,
    QShowEvent,
)
from PySide6.QtWidgets import QLabel, QProgressBar, QWidget

from . import motion, theme
from .i18n import t

#: Easing to a new figure, and the green coming back and going out.
VALUE_MS = 450
FINISH_MS = 1700
#: How fast the packets run, how far apart, and how long each one is.
PACKET_PX_S = 210.0
PACKET_GAP_PX = 250.0
PACKET_PX = 44.0
FRAME_MS = 24

#: From one lane to the next, and the most traces laid however tall the surface is.
LANE_PX = 5.0
TRACES_MOST = 10
#: The glow round the light's hot end.
HALO_PX = 13.0
#: How strongly the light is drawn under the words.
FAINT = 0.22
#: How far from the edge the traces keep.
EDGE_PX = 5.0
#: The least room between one turn and the next.
TURN_EVERY_PX = 20.0
#: The traces end in a row of vias this far short of what stands at the far end.
END_GAP_PX = 14.0

# Light and not interface: it is the same light over either theme.
_LIGHT = ((0.0, QColor("#22d3ee")), (0.36, QColor("#3b82f6")), (0.7, QColor("#8b5cf6")), (1.0, QColor("#ec4899")))
_DONE = QColor("#10b981")
_WHITE = QColor("#ffffff")
_UNLIT = QColor("#8791a5")

type Trace = tuple[tuple[float, float], ...]


def _faded(colour: QColor, alpha: float) -> QColor:
    made = QColor(colour)
    made.setAlphaF(max(0.0, min(1.0, alpha)))
    return made


def _mixed(a: QColor, b: QColor, share: float) -> QColor:
    k = max(0.0, min(1.0, share))
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * k,
        a.greenF() + (b.greenF() - a.greenF()) * k,
        a.blueF() + (b.blueF() - a.blueF()) * k,
    )


def _smooth(x: float) -> float:
    k = max(0.0, min(1.0, x))
    return k * k * (3 - 2 * k)


def _light(at: float) -> QColor:
    """The light's colour so far along the traces, 0 to 1."""
    k = max(0.0, min(1.0, at))
    for (a, first), (b, then) in pairwise(_LIGHT):
        if k <= b:
            return _mixed(first, then, (k - a) / (b - a))
    return _LIGHT[-1][1]


def lay_traces(width: float, height: float, end: float) -> tuple[Trace, ...]:
    """Traces from the left edge to ``end``, on a surface ``width`` by ``height``: always the
    same ones for the same surface."""
    lanes = int((height - 2 * EDGE_PX) // LANE_PX) + 1
    count = min(TRACES_MOST, max(2, round(lanes * 0.72)))
    if lanes < count or end < 80:
        return ()
    top = (height - (lanes - 1) * LANE_PX) / 2
    chance = random.Random(7)
    # Spread over the lanes to begin with, and gathered in the middle ones at the end.
    lane = [round(k * (lanes - 1) / (count - 1)) for k in range(count)]
    first = (lanes - count) // 2
    gather = end - (lanes + 3) * LANE_PX - 12
    points: list[list[tuple[float, float]]] = [[(0.0, top + n * LANE_PX)] for n in lane]
    busy = [0.0] * count

    def turn(k: int, to: int, x: float) -> None:
        here, there = top + lane[k] * LANE_PX, top + to * LANE_PX
        reach = abs(there - here)
        points[k] += [(x, here), (x + reach, there)]
        busy[k] = x + reach + TURN_EVERY_PX
        lane[k] = to

    x = 36.0
    while x < gather - 60:
        free = [
            (k, lane[k] + step)
            for k in range(count)
            for step in (-2, -1, 1, 2)
            if busy[k] <= x
            and 0 <= lane[k] + step < lanes
            and (k == 0 or lane[k] + step > lane[k - 1])
            and (k == count - 1 or lane[k] + step < lane[k + 1])
        ]
        if free:
            turn(*chance.choice(free), x)
        x += chance.uniform(0.6, 1.5) * TURN_EVERY_PX
    # The outermost turn first, each into a lane its neighbour has already left.
    for k in sorted(range(count), key=lambda k: abs(k - (count - 1) / 2)):
        if lane[k] != first + k:
            turn(k, first + k, gather)
    for k, trace in enumerate(points):
        trace.append((end, top + lane[k] * LANE_PX))
    return tuple(tuple(trace) for trace in points)


def _upto(trace: Trace, x: float) -> list[tuple[float, float]]:
    """The trace from its start as far as ``x``."""
    out = [trace[0]]
    for a, b in pairwise(trace):
        if b[0] <= x:
            out.append(b)
            continue
        if x > a[0]:
            k = (x - a[0]) / (b[0] - a[0])
            out.append((x, a[1] + (b[1] - a[1]) * k))
        break
    return out


def percent_label() -> QLabel:
    """How far the download has got, as the one figure large enough to read across a room.
    As wide as its widest, so nothing beside it moves as it counts."""
    label = QLabel()
    theme.size(label, theme.TITLE_PX)
    face = label.font()
    face.setWeight(QFont.Weight.DemiBold)
    label.setFont(face)
    label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    label.setFixedWidth(label.fontMetrics().horizontalAdvance(t("{percent}%").format(percent=100)) + 6)
    label.hide()
    return label


def percent_text(received: int, total: int) -> str:
    """"49%", never 100 before it is; nothing where the length was not given."""
    if total <= 0:
        return ""
    return t("{percent}%").format(percent=min(100, max(0, received * 100 // total)))


def _runs(animation: QVariantAnimation) -> bool:
    return animation.state() == QVariantAnimation.State.Running


class DownloadMeter(QProgressBar):
    """The surface behind ``parent``'s other children; see the module's docstring."""

    #: The green has come and gone, or motion is reduced: put it away.
    finished = Signal()

    def __init__(
        self,
        parent: QWidget,
        *,
        words: tuple[QLabel, ...] = (),
        end: QWidget | None = None,
        inset: float = 0.0,
        radius: float = 0.0,
    ) -> None:
        """``words`` are the labels read over it, ``end`` what the traces run up to; ``inset``
        is the parent's own border, and ``radius`` its corners inside it."""
        super().__init__(parent)
        self.setTextVisible(False)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._inset = inset
        self._radius = radius
        self._words = words
        self._end = end
        #: How far from the left there are words to be read, as last painted.
        self.quiet_px = 0.0
        #: The light as drawn, 0 to 1, easing towards ``value()``.
        self.shown = 0.0
        #: How far the green has come back and gone out, 0 to 1.
        self.done = 0.0
        #: The packets' clock, in seconds.
        self.seconds = 0.0
        self.flowing = True
        self._clock = QElapsedTimer()
        self._laid: tuple[tuple[float, float, float], tuple[Trace, ...]] | None = None
        self._drawn: tuple[object, tuple[QPixmap, QPixmap, QPixmap]] | None = None
        # Made once and started again, never made anew: an animation dropped from inside its
        # own ``finished`` was deleted under the event that had just run it, and took the
        # process with it.
        self._from = self._to = 0.0
        self._ease = self._runner(self._on_ease)
        self._ease.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._packets = self._runner(self._on_packets)
        self._packets.setLoopCount(-1)
        self._finish = self._runner(self._on_finish)
        self._finish.finished.connect(self._on_finished)
        self.valueChanged.connect(self._on_value)
        parent.installEventFilter(self)
        self._cover()

    def _runner(self, step: Callable[[object], None]) -> QVariantAnimation:
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.valueChanged.connect(step)
        return animation

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize and watched is self.parent():
            self._cover()
        return super().eventFilter(watched, event)

    def _cover(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        self.lower()

    # -- what it is told -------------------------------------------------------------

    def fraction(self) -> float:
        span = self.maximum() - self.minimum()
        return min(1.0, max(0.0, (self.value() - self.minimum()) / span)) if span > 0 else 0.0

    def begin(self) -> None:
        """A new download: every trace unlit."""
        self._stop()
        self.setRange(0, 0)
        self.setValue(0)
        self.shown = self.done = 0.0
        self.flowing = True
        self._start_packets()
        self.update()

    def set_flowing(self, on: bool) -> None:
        """Whether bytes are coming in at all."""
        self.flowing = on
        if on:
            self._start_packets()
        else:
            self._packets.stop()
        self.update()

    def finish(self) -> None:
        """The file landed and is what was published: light it all, then the green."""
        self._stop()
        # A download that never said its length is still a whole one now it is here.
        self.blockSignals(True)
        self.setRange(0, 1)
        self.setValue(1)
        self.blockSignals(False)
        if not motion.enabled() or not self.isVisible():
            self._on_finished()
            return
        self._from = self.shown
        self._finish.setDuration(motion.duration(FINISH_MS))
        self._finish.start()

    def finishing(self) -> bool:
        return _runs(self._finish)

    def running(self) -> bool:
        """Whether anything here is moving."""
        return any(_runs(a) for a in (self._ease, self._packets, self._finish))

    # -- moving ----------------------------------------------------------------------

    def _stop(self) -> None:
        for animation in (self._ease, self._packets, self._finish):
            animation.stop()

    def _start_packets(self) -> None:
        if _runs(self._packets) or not motion.enabled() or not self.isVisible() or not self.flowing:
            return
        self._clock.start()
        self._packets.setDuration(motion.duration(1000))
        self._packets.start()

    def _on_packets(self, _value: object) -> None:
        # Forty frames a second is as smooth to look at here as sixty, and half as dear.
        if self._clock.elapsed() >= FRAME_MS:
            self.seconds += self._clock.restart() / 1000
            self.update()

    def _on_value(self, _value: int) -> None:
        if self.finishing():
            return
        if _runs(self._packets) and motion.reduced():
            self._packets.stop()
        self._ease.stop()
        target = self.fraction()
        ms = motion.duration(VALUE_MS)
        if ms == 0 or not self.isVisible() or target <= self.shown:
            self.shown = target
            self.update()
            return
        self._from, self._to = self.shown, target
        self._ease.setDuration(ms)
        self._ease.start()

    def _on_ease(self, value: object) -> None:
        if _runs(self._ease):
            self.shown = self._from + (self._to - self._from) * float(value)  # type: ignore[arg-type]
            self.update()

    def _on_finish(self, value: object) -> None:
        if self.finishing():
            at = float(value)  # type: ignore[arg-type]
            self.shown = self._from + (1.0 - self._from) * min(1.0, at / 0.15)
            self.done = max(0.0, (at - 0.12) / 0.88)
            self.update()

    def _on_finished(self) -> None:
        self._stop()
        self._drawn = None
        self.shown = self.done = 1.0
        self.update()
        self.finished.emit()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._cover()
        if not self.finishing() and self.done == 0.0:
            self._start_packets()

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        if self.finishing():
            # Taken off the screen half way: there is nobody to show the rest to, and
            # whoever is waiting for the end still has to hear of it.
            self._on_finished()
        else:
            self._stop()

    # -- drawing ---------------------------------------------------------------------

    def traces(self) -> tuple[Trace, ...]:
        width, height = float(self.width()), float(self.height())
        # Put away, it is still where it was: the traces do not move for the green.
        end = (self._end.x() if self._end is not None else width) - END_GAP_PX
        key = (width, height, end)
        if self._laid is None or self._laid[0] != key:
            self._laid = (key, lay_traces(width, height, end))
        return self._laid[1]

    def _reach(self) -> float:
        """How far from the left the words go."""
        return max(
            (
                word.x()
                + min(
                    word.width(),
                    word.fontMetrics().horizontalAdvance(word.text())
                    if word.wordWrap() else word.sizeHint().width(),
                )
                for word in self._words
                if not word.isHidden()
            ),
            default=0.0,
        )

    def _strength(self, x: float, faint: float = FAINT) -> float:
        """How strongly anything is drawn at ``x``: faint under the words, full past them."""
        if self.quiet_px <= 0:
            return 1.0
        return faint + (1 - faint) * _smooth((x - self.quiet_px + 20) / 90)

    def _along(
        self, end: float, alpha: float, light: Callable[[float], QColor], faint: float = FAINT
    ) -> QBrush:
        """A brush that is ``light`` along the traces, as strong as the words let it be."""
        ramp = QLinearGradient(0, 0, end, 0)
        for step in range(17):
            at = step / 16
            ramp.setColorAt(at, _faded(light(at), alpha * self._strength(at * end, faint)))
        return QBrush(ramp)

    def _layers(self, traces: tuple[Trace, ...], dark: bool) -> tuple[QPixmap, QPixmap, QPixmap]:
        """The traces unlit, lit and green, each drawn once: stroking them anew was 4 to 8 ms
        a frame, a quarter of a processor for as long as a download takes."""
        key = (traces, self.quiet_px, dark, self.devicePixelRatioF(), self.height())
        if self._drawn is not None and self._drawn[0] == key:
            return self._drawn[1]
        end = traces[0][-1][0]

        def layer(
            strokes: tuple[tuple[QBrush, float], ...], via: QBrush, lit: bool
        ) -> QPixmap:
            made = QPixmap(self.size() * self.devicePixelRatioF())
            made.setDevicePixelRatio(self.devicePixelRatioF())
            made.fill(Qt.GlobalColor.transparent)
            painter = QPainter(made)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            for brush, width in strokes:
                for trace in traces:
                    self._line(painter, trace, brush, width)
            for trace in traces:
                self._via(painter, trace[-1], via, lit=lit)
            painter.end()
            return made

        def lit(light: Callable[[float], QColor], faint: float) -> QPixmap:
            glow = self._along(end, 0.30 if dark else 0.20, light, faint)
            core = self._along(end, 0.95, light, faint)
            return layer(((glow, 6.0), (core, 1.8)), core, True)

        unlit = self._along(end, 0.42 if dark else 0.5, lambda _at: _UNLIT)
        # The green is one pass and gone, and most of it runs under the words.
        layers = (
            layer(((unlit, 1.1),), unlit, False), lit(_light, FAINT), lit(lambda _at: _DONE, 0.38)
        )
        self._drawn = (key, layers)
        return layers

    def paintEvent(self, _event: QPaintEvent) -> None:
        traces = self.traces()
        if not traces or self.done >= 1.0:
            return
        # In steps, so that a figure one digit longer does not draw the layers again.
        self.quiet_px = 24.0 * math.ceil(self._reach() / 24)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(self._inset, self._inset, -self._inset, -self._inset)
        shape = QPainterPath()
        shape.addRoundedRect(frame, self._radius, self._radius)
        painter.setClipPath(shape)
        # Everything goes out together over the last of the green.
        painter.setOpacity(1.0 - _smooth((self.done - 0.6) / 0.4))
        self._paint(painter, traces)
        painter.end()

    def _paint(self, painter: QPainter, traces: tuple[Trace, ...]) -> None:
        end = traces[0][-1][0]
        dark = QColor(theme.ACTIVE.bg_subtle).lightness() < 128
        unlit, lit, green = self._layers(traces, dark)
        height = float(self.height())

        def show(layer: QPixmap, left: float, right: float) -> None:
            if right <= left:
                return
            painter.save()
            painter.setClipRect(QRectF(left, 0, right - left, height), Qt.ClipOperation.IntersectClip)
            painter.drawPixmap(0, 0, layer)
            painter.restore()

        if self.shown >= 1.0:
            # Green from the far end back to the words, behind a bright edge.
            back = (1 - self.done * 1.7) * end if self.done > 0 else float(self.width())
            show(lit, 0, back)
            show(green, max(0.0, back), float(self.width()))
            if 0 < back < end:
                for trace in traces:
                    self._head(painter, _upto(trace, back)[-1], _DONE, dark)
        else:
            # Neighbours a little ahead of and behind the figure, which is where they are on
            # average. As far as the last of them the layers do, and the rest is drawn.
            apart = 16 * min(1.0, 8 * self.shown * (1 - self.shown))
            fronts = [self.shown * end + apart * math.sin(k * 2.4 + 0.6) for k in range(len(traces))]
            all_lit = max(0.0, min(fronts))
            show(lit, 0, all_lit)
            show(unlit, all_lit, float(self.width()))
            for trace, front in zip(traces, fronts, strict=True):
                if front <= 1:
                    continue
                ahead = [_upto(trace, all_lit)[-1], *(q for q in _upto(trace, front) if q[0] > all_lit)]
                if len(ahead) > 1:
                    colour = _light(front / end)
                    strength = self._strength(front)
                    self._line(painter, ahead, QBrush(_faded(colour, 0.95 * strength)), 1.8)
                self._head(painter, _upto(trace, front)[-1], _light(front / end), dark)
        if self.done == 0.0 and self.flowing and motion.enabled():
            for k, trace in enumerate(traces):
                known = self.maximum() > self.minimum()
                # Never past the light on its own trace, the hindmost of which is 16 px back.
                reach = max(0.0, self.shown * end - 16) if known else end
                self._run_packets(painter, trace, k, reach, end, dark)

    def _line(
        self, painter: QPainter, points: Trace | list[tuple[float, float]], brush: QBrush, width: float
    ) -> None:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(
            QPen(
                brush, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.drawPolyline([QPointF(x, y) for x, y in points])

    def _via(self, painter: QPainter, at: tuple[float, float], brush: QBrush, *, lit: bool) -> None:
        painter.setPen(QPen(brush, 1.2))
        painter.setBrush(brush if lit else QColor(theme.ACTIVE.bg_subtle))
        painter.drawEllipse(QPointF(at[0] + 1.9, at[1]), 1.9, 1.9)

    def _head(
        self, painter: QPainter, at: tuple[float, float], colour: QColor, dark: bool
    ) -> None:
        """The hot end of the light on one trace."""
        strength = self._strength(at[0])
        centre = QPointF(*at)
        halo = QRadialGradient(centre, HALO_PX)
        halo.setColorAt(0.0, _faded(colour, 0.7 * strength))
        halo.setColorAt(1.0, _faded(colour, 0.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(centre, HALO_PX, HALO_PX)
        painter.setBrush(_faded(_WHITE if dark else colour, strength))
        painter.drawEllipse(centre, 1.8, 1.8)

    def _run_packets(
        self,
        painter: QPainter,
        trace: Trace,
        k: int,
        reach: float,
        end: float,
        dark: bool,
    ) -> None:
        x = (self.seconds * PACKET_PX_S + k * 0.618 * PACKET_GAP_PX) % PACKET_GAP_PX
        while x < reach + PACKET_PX:
            tail, tip = max(0.0, x - PACKET_PX), min(x, reach)
            if tip > tail:
                strength = self._strength(tip)
                bright = _mixed(_light(tip / end), _WHITE, 0.85)
                ramp = QLinearGradient(tail, 0, x, 0)
                ramp.setColorAt(0.0, _faded(bright, 0.0))
                ramp.setColorAt(1.0, _faded(bright, strength))
                start = _upto(trace, tail)[-1]
                self._line(
                    painter,
                    [start, *(p for p in _upto(trace, tip) if p[0] > tail)],
                    QBrush(ramp), 2.0 if dark else 2.4,
                )
            x += PACKET_GAP_PX
