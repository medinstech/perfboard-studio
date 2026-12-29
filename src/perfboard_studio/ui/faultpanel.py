"""Find a Fault: a board that is built and does not work, and what a meter reads on it.

A tab of the simulation window. It says where to put the red probe, takes what the meter shows,
and lists what would make the board read so, the likeliest first (``faultfinder``). A row
picked is shown on the board: the part, or the holes to look between.

The first place to measure is a supply, which needs no looking. The looking runs here, in the window's own thread: the engine asks after each fault it has
tried whether to go on, and that is when the bar moves and Cancel is heard. It is a second or
two on a small board and twenty on a big one.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from time import perf_counter

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.faultfinder import Fault, Findings, Measured, Point
from perfboard_studio.model import HoleCoord
from perfboard_studio.valueform import shown as spelt

from . import theme
from .i18n import t
from .numberbox import NumberBox
from .valuestyle import value_style

type Pin = tuple[str, str]
#: Looks for the faults under some readings, telling its second argument how far it is.
type Look = Callable[[Sequence[Measured], Callable[[float], bool]], Findings | None]

#: A search shorter than this shows no bar: it would only flash.
_BAR_AFTER_S = 0.4
#: How many of what is found are listed. Past these the readings do not tell enough yet.
MOST_LISTED = 12


@dataclass(frozen=True, slots=True)
class Bench:
    """What the panel is told about the board in front of it."""

    #: Where a meter can be put, supplies first.
    points: tuple[Point, ...]
    #: How a pin and a hole are said on this board.
    say_pin: Callable[[Pin], str]
    say_hole: Callable[[HoleCoord], str]
    #: Each part's value as it is drawn.
    values: Mapping[str, str]
    look: Look


def fault_said(fault: Fault, bench: Bench) -> str:
    """What to do about a fault, in one sentence."""
    holes = [bench.say_hole(hole) for hole in fault.holes]
    if fault.kind == "open-joint":
        return t("A joint of {ref} does not hold: solder {pins} again.").format(
            ref=fault.refs[0], pins=", ".join(bench.say_pin(pin) for pin in fault.pins)
        )
    if fault.kind == "broken-run":
        return t("A run of {net} does not reach: check it from {a} to {b}.").format(
            net=fault.nets[0], a=holes[0], b=holes[-1]
        )
    if fault.kind == "bridge":
        places = ", ".join(f"{a}-{b}" for a, b in zip(holes[:6:2], holes[1:6:2], strict=False))
        return t("Solder joins {a} and {b}: look between {holes}.").format(
            a=fault.nets[0], b=fault.nets[1], holes=places + (" …" if len(holes) > 6 else "")
        )
    if fault.kind == "turned-round":
        return t("{ref} is in the wrong way round.").format(ref=fault.refs[0])
    if fault.kind == "wrong-value":
        return t("{ref} is {value} where {meant} belongs: read its bands again.").format(
            ref=fault.refs[0], value=spelt(fault.value, "resistor", value_style()),
            meant=bench.values.get(fault.refs[0], "?")
        )
    return t("{a} and {b} are in each other's places.").format(a=fault.refs[0], b=fault.refs[1])


def volts_said(shown: tuple[float, float]) -> str:
    low, high = shown
    if high - low < 0.05:
        return f"{low:.2f} V"
    return f"{low:.2f} … {high:.2f} V"


def _table(headers: Sequence[str], stretch: int) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(list(headers))
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setShowGrid(False)
    table.verticalHeader().hide()
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return table


class FaultPanel(QWidget):
    """Readings in, faults out. Holds the readings; the window holds the board."""

    #: A fault was picked: the parts it is about and the holes to look at.
    pointed = Signal(list, list)
    #: Where the red probe goes next: a pin, or None.
    probe_at = Signal(object)
    #: A search began, or ended.
    looking = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bench: Bench | None = None
        self.readings: list[Measured] = []
        self.findings: Findings | None = None
        self._busy = self._stopped = False
        s = theme.SPACE
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, s["md"], 0, 0)
        rows.setSpacing(s["md"])
        said = QLabel(t(
            "For a board that is soldered and does not work. Switch the real board on, hold the "
            "meter's black probe on ground, and type what the red one reads."
        ))
        said.setWordWrap(True)
        theme.tone(said, "secondary")
        rows.addWidget(said)

        ask = QHBoxLayout()
        ask.setSpacing(s["md"])
        ask.addWidget(QLabel(t("Measure at")))
        self.where = QComboBox()
        self.where.setAccessibleName(t("Measure at"))
        self.where.currentIndexChanged.connect(lambda _row: self.probe_at.emit(self.where.currentData()))
        ask.addWidget(self.where, 1)
        self.volts = NumberBox()
        self.volts.setAccessibleName(t("What the meter shows"))
        self.volts.setRange(-999.0, 999.0)
        self.volts.setDecimals(2)
        self.volts.setSingleStep(0.1)
        self.volts.setSuffix(" V")
        self.volts.installEventFilter(self)
        ask.addWidget(self.volts)
        self.add = QPushButton(t("Add Reading"))
        self.add.setAutoDefault(False)
        self.add.clicked.connect(self._on_add)
        ask.addWidget(self.add)
        rows.addLayout(ask)

        self.read_table = _table([t("Measured at"), t("Meter")], 0)
        self.read_table.setMaximumHeight(120)
        self.read_table.setToolTip(t("Delete takes the picked reading out."))
        self.read_table.installEventFilter(self)
        rows.addWidget(self.read_table)

        self.verdict = QLabel()
        self.verdict.setWordWrap(True)
        rows.addWidget(self.verdict)
        self.fault_table = _table([t("What it may be"), t("Would read")], 0)
        self.fault_table.setWordWrap(True)
        self.fault_table.itemSelectionChanged.connect(self._on_fault_picked)
        rows.addWidget(self.fault_table, 1)
        # Keeps the rows at the top while there is no table to fill the panel.
        rows.addStretch(0)

        below = QHBoxLayout()
        below.setSpacing(s["md"])
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.hide()
        below.addWidget(self.bar, 1)
        self.cancel = QPushButton(t("Cancel"))
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.stop)
        self.cancel.hide()
        below.addWidget(self.cancel)
        below.addStretch(0)
        self.start_over = QPushButton(t("Start Over"))
        self.start_over.setAutoDefault(False)
        self.start_over.setToolTip(t("Forget the readings, for another board."))
        self.start_over.clicked.connect(self._on_start_over)
        below.addWidget(self.start_over)
        rows.addLayout(below)
        self._show()

    # -- the board --------------------------------------------------------------------------

    def set_bench(self, bench: Bench | None) -> None:
        """Another board, or this one changed: what was found is about the old one. The
        readings stay where their pins are still there to be measured."""
        self._stopped = True
        self._bench = bench
        self.findings = None
        there = {point.pin for point in bench.points} if bench is not None else set()
        self.readings = [reading for reading in self.readings if reading.pin in there]
        self.where.clear()
        if bench is not None:
            for point in bench.points:
                self.where.addItem(f"{point.net}  ·  {bench.say_pin(point.pin)}", point.pin)
        self._show()
        if self.isVisible():
            QTimer.singleShot(0, self, self.begin)

    def say_values(self, values: Mapping[str, str]) -> None:
        """The same board with its values written another way: what was found stands."""
        if self._bench is not None:
            self._bench = replace(self._bench, values=values)
            self._show()

    def begin(self) -> None:
        """The tab came to the front, or the board under it changed: what the readings that
        are there come to on it, if that is not known."""
        if self.readings and self.findings is None:
            self.look()

    # -- looking ----------------------------------------------------------------------------

    def look(self) -> None:
        """Find what the readings allow, and where to measure next."""
        bench = self._bench
        if bench is None or self._busy:
            return
        self._busy, self._stopped = True, False
        self.looking.emit(True)
        self._enable()
        began = perf_counter()

        def going(share: float) -> bool:
            if perf_counter() - began > _BAR_AFTER_S:
                self.bar.setVisible(True)
                self.cancel.setVisible(True)
                self.bar.setValue(round(share * 100))
            QApplication.processEvents()
            return not self._stopped

        try:
            found = bench.look(tuple(self.readings), going)
        finally:
            self._busy = False
            self.bar.hide()
            self.cancel.hide()
            self.looking.emit(False)
        if bench is self._bench:
            self.findings = found
        elif self.isVisible():
            # The board was changed while it was looked at.
            QTimer.singleShot(0, self, self.begin)
        self._show()

    def stop(self) -> None:
        self._stopped = True

    # -- what was typed ---------------------------------------------------------------------

    def _on_add(self) -> None:
        pin = self.where.currentData()
        if pin is None or self._busy:
            return
        self.volts.interpretText()
        reading = Measured((str(pin[0]), str(pin[1])), self.volts.value())
        # A net read again is a better reading of it, not a second one.
        self.readings = [r for r in self.readings if r.pin != reading.pin] + [reading]
        self.look()
        self.volts.setFocus()
        self.volts.selectAll()

    def _on_start_over(self) -> None:
        if self._busy:
            return
        self.readings.clear()
        self.findings = None
        self._show()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress:
            if watched is self.volts and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._on_add()
                return True
            if watched is self.read_table and event.key() == Qt.Key.Key_Delete:
                row = self.read_table.currentRow()
                if 0 <= row < len(self.readings) and not self._busy:
                    del self.readings[row]
                    self.findings = None
                    self.begin()
                    self._show()
                return True
        return False

    # -- what is shown ----------------------------------------------------------------------

    def _enable(self) -> None:
        for widget in (self.where, self.volts, self.add, self.start_over):
            widget.setEnabled(not self._busy and self._bench is not None)

    def _show(self) -> None:
        bench, found = self._bench, self.findings
        self._enable()
        self.read_table.setRowCount(len(self.readings))
        self.read_table.setVisible(bool(self.readings))
        self.start_over.setVisible(bool(self.readings))
        for row, reading in enumerate(self.readings):
            net = next((p.net for p in bench.points if p.pin == reading.pin), "") if bench else ""
            where = f"{net}  ·  {bench.say_pin(reading.pin)}" if bench else reading.pin[0]
            self.read_table.setItem(row, 0, QTableWidgetItem(where))
            self.read_table.setItem(row, 1, QTableWidgetItem(f"{reading.volts:.2f} V"))
        self.fault_table.clearSelection()
        # While everything reads as it should, thirty faults that would too are no news.
        telling = found is not None and bool(self.readings) and not (
            found.healthy and found.measure_next is not None
        )
        listed = found.suspects[:MOST_LISTED] if found is not None and telling else ()
        self.fault_table.setVisible(bool(listed))
        self.fault_table.setRowCount(len(listed))
        for row, suspect in enumerate(listed):
            assert bench is not None
            self.fault_table.setItem(row, 0, QTableWidgetItem(fault_said(suspect.fault, bench)))
            self.fault_table.setItem(
                row, 1, QTableWidgetItem("  ·  ".join(volts_said(shown) for shown in suspect.shows))
            )
        self.fault_table.resizeRowsToContents()
        if found is not None and found.measure_next is not None:
            at = next(
                (i for i, point in enumerate(bench.points) if point.pin == found.measure_next.pin), 0
            ) if bench is not None else 0
            self.where.setCurrentIndex(at)
        self.verdict.setText(self._said())

    def _said(self) -> str:
        """One line: what the readings come to, and what to measure next."""
        bench, found = self._bench, self.findings
        if bench is None:
            return t("Nothing here can be measured yet: draw the circuit first.")
        if not self.readings:
            first = bench.points[0]
            return t("Measure {net} first, at {pin}.").format(
                net=first.net, pin=bench.say_pin(first.pin)
            )
        if found is None:
            return t("Stopped. Add a reading to look again.") if self._stopped else t("Looking…")
        after = found.measure_next
        next_one = (
            t("Measure {net} next, at {pin}.").format(net=after.net, pin=bench.say_pin(after.pin))
            if after is not None else ""
        )
        if not found.suspects and not found.healthy:
            return t("No single fault reads like this. Measure again, or look for two at once.")
        if found.healthy:
            told = t("So far the board reads as it should.")
        elif len(found.suspects) == 1:
            told = t("One fault reads like this:")
        else:
            told = t("{count} faults read like this, the likeliest first.").format(
                count=len(found.suspects))
        return f"{told} {next_one}".strip()

    def _on_fault_picked(self) -> None:
        row = self.fault_table.currentRow()
        found = self.findings
        if found is None or not 0 <= row < len(found.suspects) or not self.fault_table.selectedItems():
            self.pointed.emit([], [])
            return
        fault = found.suspects[row].fault
        self.pointed.emit(list(fault.refs), list(fault.holes))
