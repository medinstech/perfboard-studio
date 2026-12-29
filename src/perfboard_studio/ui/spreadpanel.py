"""Tolerance: how far the circuit goes with the parts that are really in the drawer.

A tab of the simulation window over ``simspread``. The runs are many and are asked for with a
button: a third of a second on a small circuit, most of a minute on two flashers side by side.
They go to the planner's worker processes where there are any (``planner_pool``), and the window
waits for them as the fault finder does -- asked between runs whether to go on, which is when
the bar moves and Cancel is heard.

A net's range is told twice: in figures, and as a mark on one scale all the rows share, so the
net that goes furthest is the one with the widest mark. The usual range is the thick part and
the worst case the thin line: the worst takes every part being off together, and shown as one
range it would pass for the usual.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from time import perf_counter

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.simspread import Spread, SpreadReport

from . import theme
from .i18n import t

#: Runs shorter than this show no bar: it would only flash.
_BAR_AFTER_S = 0.4
#: What the parts most people buy are: a metal film resistor is 1%, a carbon one 5%, a ceramic
#: 10% and an electrolytic 20%.
RESISTOR_TOLERANCES = (0.01, 0.05, 0.10)
CAPACITOR_TOLERANCES = (0.05, 0.10, 0.20)
#: The narrowest the shared scale gets: on a circuit nothing moves, a hundredth of a volt drawn
#: across the whole column would look like a fault.
_LEAST_SCALE = 0.05
_MARK_PX = 110
#: How many nets that swing together one line names; the rest are counted, and in its tip.
_NETS_NAMED = 3
_ROLE_MARK = Qt.ItemDataRole.UserRole + 1

type Run = Callable[[float, float, Callable[[int, int], bool]], SpreadReport | None]


@dataclass(frozen=True, slots=True)
class Drawer:
    """What the panel is told about the circuit in front of it."""

    #: The highest supply, which a voltage is large or small beside.
    rail: float
    #: Runs it with resistors and capacitors this far off, telling its last argument how many
    #: runs are done and how many there will be.
    run: Run


@dataclass(frozen=True, slots=True)
class Mark:
    """One row's range, as shares of the size it is measured against, nought being what the
    drawing says."""

    usual: tuple[float, float]
    worst: tuple[float, float]


def mark_of(spread: Spread, rail: float) -> Mark:
    middle = spread.nominal if spread.nominal is not None else (spread.low + spread.high) / 2
    size = (rail if spread.kind == "volts" else abs(middle)) or 1.0
    return Mark(
        ((spread.low - middle) / size, (spread.high - middle) / size),
        ((spread.worst_low - middle) / size, (spread.worst_high - middle) / size),
    )


_SCALES = ((1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"))


def said(spread: Spread, *values: float) -> str:
    """The values in one unit, the last of them carrying it: ``0.56 – 0.83 Hz``. One figure
    where they come out the same."""
    unit = "Hz" if spread.kind == "hertz" else "V"
    largest = max(map(abs, values))
    # A slow flasher is 0.69 Hz to whoever built it, never 690 mHz.
    scale, prefix = next(
        ((s, p) for s, p in _SCALES if largest >= s * 0.9995 or (unit == "Hz" and s == 1.0)), _SCALES[-1]
    )
    top = largest / scale
    figures = 3 if top < 0.0995 else 2 if top < 9.995 else 1 if top < 99.95 else 0
    # An average of nothing comes out a hair below nought.
    words = [f"{value / scale:.{figures}f}".replace("-0.00", "0.00") for value in values]
    return " – ".join(dict.fromkeys(words)) + f" {prefix}{unit}"


@dataclass(frozen=True, slots=True)
class Row:
    """One line of the table: a net, or all those that swing with it. Every net of a 555 goes
    at the 555's own frequency, and four lines said one thing."""

    spread: Spread
    nets: tuple[str, ...]

    @property
    def named(self) -> str:
        shown = self.nets if len(self.nets) <= _NETS_NAMED else self.nets[: _NETS_NAMED - 1]
        rest = len(self.nets) - len(shown)
        return ", ".join(shown) + (f" +{rest}" if rest else "")


def rows_of(report: SpreadReport) -> tuple[Row, ...]:
    """The nets that move, the one that goes furthest first."""
    together: dict[object, list[Spread]] = {}
    for one in report.spreads:
        if one.part is None:
            continue
        same = (
            said(one, *(v for v in (one.nominal, one.low, one.high) if v is not None)),
            said(one, one.worst_low, one.worst_high), one.part, one.stopped, one.worst_stopped,
        ) if one.kind == "hertz" else one.node
        together.setdefault(same, []).append(one)
    return tuple(
        Row(some[0], tuple(f"{one.net} ?" if one.uncertain else one.net for one in some))
        for some in together.values()
    )


class _MarkDelegate(QStyledItemDelegate):
    """Draws a row's :class:`Mark`, on the scale its table was given."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.scale = _LEAST_SCALE

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> None:
        super().paint(painter, option, index)
        mark = index.data(_ROLE_MARK)
        if not isinstance(mark, Mark):
            return
        rect = QRectF(option.rect).adjusted(6, 0, -6, 0)
        middle, reach = rect.center(), rect.width() / 2

        def span(ends: tuple[float, float], thick: float) -> QRectF:
            left, right = (middle.x() + reach * end / self.scale for end in ends)
            return QRectF(left, middle.y() - thick / 2, max(1.0, right - left), thick)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        quiet, usual = QColor(theme.colour("tertiary")), QColor(theme.colour("accent"))
        painter.setBrush(quiet)
        painter.drawRect(span(mark.worst, 1.5))
        painter.setBrush(usual)
        painter.drawRoundedRect(span(mark.usual, 7.0), 2, 2)
        painter.setBrush(QColor(theme.colour("text")))
        painter.drawRect(QRectF(middle.x() - 0.75, middle.y() - 7, 1.5, 14))
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> QSize:
        return QSize(_MARK_PX, super().sizeHint(option, index).height())


class SpreadPanel(QWidget):
    """Tolerances in, ranges out."""

    #: A net was picked: the part that moves it most, or "".
    pointed = Signal(str)
    #: The runs began, or ended.
    looking = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._drawer: Drawer | None = None
        self.report: SpreadReport | None = None
        self._busy = self._stopped = False
        s = theme.SPACE
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, s["md"], 0, 0)
        rows.setSpacing(s["md"])
        about = QLabel(t(
            "No resistor or capacitor is exactly what is printed on it. This runs the circuit many "
            "times, each part somewhere inside its tolerance, and shows how far every net goes."
        ))
        about.setWordWrap(True)
        theme.tone(about, "secondary")
        rows.addWidget(about)

        ask = QHBoxLayout()
        ask.setSpacing(s["md"])
        own = t("A part with its own written in its value, like 10k 1%, keeps that.")
        self.resistors = self._choice(ask, t("Resistors"), RESISTOR_TOLERANCES, 0.05, own)
        self.capacitors = self._choice(ask, t("Capacitors"), CAPACITOR_TOLERANCES, 0.20, own)
        ask.addStretch(1)
        self.start = QPushButton(t("Try Tolerances"))
        self.start.setAutoDefault(False)
        self.start.clicked.connect(self.look)
        ask.addWidget(self.start)
        rows.addLayout(ask)

        self.verdict = QLabel()
        self.verdict.setWordWrap(True)
        rows.addWidget(self.verdict)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [t("Net"), t("As drawn"), t("Usually"), "", t("Mostly from")]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(40)
        self._marks = _MarkDelegate(self.table)
        self.table.setItemDelegateForColumn(3, self._marks)
        self.table.itemSelectionChanged.connect(self._on_picked)
        rows.addWidget(self.table, 1)
        # Keeps the rows at the top while there is no table to fill the panel.
        rows.addStretch(0)

        below = QHBoxLayout()
        below.setSpacing(s["md"])
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        below.addWidget(self.bar, 1)
        self.cancel = QPushButton(t("Cancel"))
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.stop)
        self.cancel.hide()
        below.addWidget(self.cancel)
        rows.addLayout(below)
        self._show()

    def _choice(
        self, row: QHBoxLayout, name: str, shares: Sequence[float], usual: float, tip: str
    ) -> QComboBox:
        box = QComboBox()
        for share in shares:
            box.addItem("±" + t("{percent}%").format(percent=round(share * 100)), share)
        box.setCurrentIndex(shares.index(usual))
        box.setAccessibleName(name)
        box.setToolTip(tip)
        box.currentIndexChanged.connect(self._forget)
        row.addWidget(QLabel(name))
        row.addWidget(box)
        return box

    # -- the circuit ------------------------------------------------------------------------

    def set_drawer(self, drawer: Drawer | None) -> None:
        """Another circuit, or this one changed: what was found is about the old one."""
        self._drawer = drawer
        self._forget()

    def _forget(self, *_: object) -> None:
        self._stopped = True
        self.report = None
        self._show()

    # -- the runs ---------------------------------------------------------------------------

    def look(self) -> None:
        drawer = self._drawer
        if drawer is None or self._busy:
            return
        self._busy, self._stopped = True, False
        self.looking.emit(True)
        self.report = None
        self._show()
        began = perf_counter()

        def going(done: int, total: int) -> bool:
            if perf_counter() - began > _BAR_AFTER_S:
                self.bar.setVisible(True)
                self.cancel.setVisible(True)
                self.bar.setRange(0, total)
                self.bar.setValue(done)
            QApplication.processEvents()
            return not self._stopped

        try:
            found = drawer.run(self.resistors.currentData(), self.capacitors.currentData(), going)
        finally:
            self._busy = False
            self.bar.hide()
            self.cancel.hide()
            self.looking.emit(False)
        # A circuit or a tolerance changed under the runs makes them about something else.
        self.report = None if self._stopped else found
        self._show()

    def stop(self) -> None:
        self._stopped = True

    # -- what is shown ----------------------------------------------------------------------

    def _moving(self) -> tuple[Row, ...]:
        return rows_of(self.report) if self.report is not None else ()

    def _show(self) -> None:
        drawer, moving = self._drawer, self._moving()
        for widget in (self.resistors, self.capacitors, self.start):
            widget.setEnabled(drawer is not None and not self._busy)
        self.table.clearSelection()
        self.table.setVisible(bool(moving))
        self.table.setRowCount(len(moving))
        marks = [mark_of(row.spread, drawer.rail) for row in moving] if drawer is not None else []
        self._marks.scale = max([_LEAST_SCALE, *(abs(end) for mark in marks for end in mark.worst)])
        for row, (line, mark) in enumerate(zip(moving, marks, strict=False)):
            one = line.spread
            drawn = said(one, one.nominal) if one.nominal is not None else t("at rest")
            words = (
                line.named, drawn, said(one, one.low, one.high), "",
                f"{one.part}  {round(one.share * 100)}%",
            )
            tip = t("At worst, with every part off the way that hurts: {range}.").format(
                range=said(one, one.worst_low, one.worst_high)
            )
            if len(line.nets) > _NETS_NAMED:
                tip = ", ".join(line.nets) + "\n" + tip
            for column, text in enumerate(words):
                item = QTableWidgetItem(text)
                item.setToolTip(tip)
                if column == 3:
                    item.setData(_ROLE_MARK, mark)
                self.table.setItem(row, column, item)
        self.verdict.setText(self._said())
        self.verdict.setVisible(bool(self.verdict.text()))

    def _said(self) -> str:
        """What the runs come to: the net that goes furthest, and an oscillator that stops."""
        report = self.report
        if self._drawer is None:
            return t("Nothing here can be tried yet: draw the circuit first.")
        if self._busy:
            return t("Trying…")
        if report is None:
            return ""
        if report.reason == "program":
            return t("A program runs on this circuit, and its pins go where the program puts them: "
                     "tolerance cannot be tried on it.")
        if report.reason == "nothing-to-vary":
            return t("There is no resistor or capacitor here whose value can be read.")
        if report.reason is not None:
            return t("The simulation finds no answer for this circuit, so there is nothing to compare with.")
        moving = self._moving()
        if not moving:
            return t("Nothing moves: every net stays where the drawing says.")
        first = moving[0].spread
        told = [t("{net} goes furthest: {range} at worst. {part} moves it most.").format(
            net=moving[0].named, range=said(first, first.worst_low, first.worst_high), part=first.part
        )]
        for row in moving:
            one = row.spread
            if one.stopped:
                told.append(t("In {count} of {samples} tries {net} did not start at all.").format(
                    count=one.stopped, samples=report.samples, net=row.named))
            elif one.worst_stopped:
                told.append(t("At worst {net} does not start at all.").format(net=row.named))
        return " ".join(told)

    def _on_picked(self) -> None:
        row, moving = self.table.currentRow(), self._moving()
        picked = bool(self.table.selectedItems()) and 0 <= row < len(moving)
        self.pointed.emit((moving[row].spread.part or "") if picked else "")
