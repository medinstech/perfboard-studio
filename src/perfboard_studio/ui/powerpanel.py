"""Power Budget: what every supply is asked for, how long the battery lasts and what gets hot.

A tab of the simulation window over ``powerbudget``. The sums take a fraction of a second, so
they are done when the tab comes to the front and not at every command, and again a moment after
a knob or a supply has settled while it is there.

The answers are said first and in sentences, because "will the battery last the night" is the
question and the table is how it was reached. A line picked in the table says under it where its
figure is from, so a reader who doubts one can look it up; in a column of its own that was cut to
two words in a window as wide as this one is. A figure nobody has is said to be missing and not
left out of the count.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping
from typing import Literal

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QHideEvent, QPainter, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.powerbudget import Budgeting, Draw, Heat, Life, PowerBudget, Rail

from . import theme
from .engine_text import say_source
from .i18n import language, t

#: How long after the last turn of a knob the sums are done again.
_SETTLES_MS = 400
#: What is said over the table: a regulator too hot to hold, or half a watt nobody can say the
#: heat of. A cool one is said under the table, on its own line.
_TOO_HOT_TO_HOLD_C = 60
_WORTH_SAYING_W = 0.5
#: The sums are taken on for this long at a time. With a program in the circuit they come to a second
#: and a half, and the window stood still for as long at every turn of a knob.
_SLICE_S = 0.012
_BAR_PX = 90
#: A part's value beside its name, cut where it would push the figures off the panel.
_VALUE_CHARS = 16
PART, NOW, MOST, BAR = range(4)
_ROLE_BAR = Qt.ItemDataRole.UserRole + 1
_ROLE_REF = Qt.ItemDataRole.UserRole + 2
_ROLE_FROM = Qt.ItemDataRole.UserRole + 3

type Tone = Literal["text", "secondary", "danger", "warning"]
type Meter = Callable[[], Budgeting]


def amps(value: float, least: bool = False) -> str:
    """A current as a builder says it: 6.4 mA, 103 mA, 1.5 A. ``least`` marks a sum that is short
    of something nobody knows."""
    size = abs(value)
    if size < 5e-8:
        text = "0 mA"
    elif size < 9.995e-5:
        text = f"{value * 1e6:.0f} µA"
    elif size < 0.9995:
        shown = value * 1e3
        text = f"{shown:.{2 if size < 9.95e-4 else 1 if size < 9.95e-3 else 0}f} mA"
    else:
        text = f"{value:.3g} A"
    return f"≥ {text}" if least else text


_A_YEAR = 24 * 365


def how_long(hours: float) -> str:
    """Hours in the unit they are thought in. Past a year a battery dies of its age and not of
    this circuit, and 20,890 hours is no answer to anybody."""
    if hours < 1:
        return t("{n} minutes").format(n=max(1, round(hours * 60)))
    if hours < 48:
        return t("{n} hours").format(n=f"{hours:.1f}".removesuffix(".0") if hours < 9.95 else round(hours))
    if hours < 24 * 60:
        return t("{n} days").format(n=round(hours / 24))
    if hours < _A_YEAR:
        return t("{n} months").format(n=round(hours / 24 / 30.4))
    return t("{n} years").format(n=round(hours / _A_YEAR))


def giver_of(rail: Rail) -> str:
    """What a rail comes out of, beside its name."""
    if rail.giver_kind == "unfed" or (not rail.giver and rail.giver_kind != "usb"):
        return t("nothing feeds it")
    if rail.giver_kind == "usb" and rail.giver:
        return t("from the USB of {part}").format(part=rail.giver)
    return t("from {part}").format(part=rail.giver or "USB")


def _lasts(life: Life) -> tuple[str, Tone]:
    if life.why == "too-low":
        return t("{part} is too low from the start: {other} stops under {volts} V.").format(
            part=life.ref, other=life.ends_for, volts=f"{life.ends_at or 0.0:.3g}"), "danger"
    if life.why == "no-capacity":
        return t("How long {part} lasts is not known: write its capacity in its value, as in 2000mAh.").format(
            part=life.ref), "secondary"
    if life.hours is None:
        if life.hours_at_peak is None:
            return t("Nothing takes current from {part} as it is now.").format(part=life.ref), "text"
        words = (
            t("Nothing takes current from {part} as it is now. With everything on it lasts {long} at the most.")
            if life.at_most else
            t("Nothing takes current from {part} as it is now. With everything on it lasts about {long}."))
        return words.format(part=life.ref, long=how_long(life.hours_at_peak)), "text"
    long = how_long(life.hours)
    if life.hours >= _A_YEAR and not life.at_most:
        return t("{part} lasts more than a year, with everything as it is now.").format(part=life.ref), "text"
    if life.at_most:
        return t("{part} lasts {long} at the most.").format(part=life.ref, long=long), "text"
    return t("{part} lasts about {long}, with everything as it is now.").format(part=life.ref, long=long), "text"


def _warmth(heat: Heat) -> tuple[str, Tone] | None:
    hot = heat.peak_junction
    if hot is None or heat.limit is None:
        if round(heat.peak_watts, 1) == 0:
            return None
        return t("{part} turns {watts} W into heat with everything on. How hot that makes it is not known.").format(
            part=heat.ref, watts=f"{heat.peak_watts:.1f}"), "secondary"
    fields = {"part": heat.ref, "degrees": round(hot), "limit": round(heat.limit)}
    if heat.too_hot:
        # Not how hot the sum comes to: it shuts itself off at its limit, and 474 °C is no temperature.
        return t("{part} turns {watts} W into heat with everything on and would pass the {limit} °C it may "
                 "get to inside: it needs a heatsink, or less voltage coming in.").format(
            watts=f"{heat.peak_watts:.1f}", **fields), "danger"
    if heat.at_least:
        return t("{part} gets to {degrees} °C inside or more with everything on, and may get to "
                 "{limit} °C.").format(**fields), "text"
    return t("{part} gets to {degrees} °C inside with everything on, and may get to {limit} °C.").format(
        **fields), "text"


def _until(life: Life) -> str:
    """Where its figures are from, and what it is counted down to: an alkaline 9 V with half of its
    hours left is a dead one to a regulator that wants 7 V."""
    source = _capital(say_source(life.source))
    if life.ends_at is None or not life.ends_for or life.why == "too-low":
        return source
    words = (t("Counted down to {volts} V, which is as far as it may be emptied.") if life.ends_for == life.ref
             else t("Counted down to {volts} V, where {part} stops."))
    down = words.format(volts=f"{life.ends_at:.3g}", part=life.ends_for)
    return f"{down} {source}"


def _not_known(rail: Rail, rails: Mapping[str, Rail]) -> Iterator[str]:
    """What is on it, or on a rail it feeds, that nobody has a figure for."""
    for draw in rail.draws:
        if draw.basis == "unknown":
            yield draw.ref
        fed = rails.get(draw.feeds)
        if fed is not None and fed is not rail:
            yield from _not_known(fed, {name: one for name, one in rails.items() if one is not rail})


def answers(budget: PowerBudget) -> Iterator[tuple[str, Tone, str]]:
    """What the sums come to, in sentences, what is wrong first: each with how it is said and
    where it is from."""
    for rail in budget.rails:
        if rail.limit is None or rail.left is None or rail.left >= 0:
            continue
        # What gives it is the port and not the board in it.
        words = (
            t("A USB port gives {limit} and is asked for {peak} with everything on.")
            if rail.limit_by == "usb-port" else
            t("{part} can give {limit} and is asked for {peak} with everything on."))
        yield (words.format(part=rail.giver, limit=amps(rail.limit), peak=amps(rail.peak, rail.at_least)),
               "danger", say_source(rail.limit_source))
    for life in budget.lives:
        if life.why == "too-low":
            yield (*_lasts(life), _until(life))
    still = t("In air at 25 °C, with no heatsink.")
    warmths = [
        (said, heat) for heat in budget.heats
        if (said := _warmth(heat)) is not None and (
            heat.peak_junction >= _TOO_HOT_TO_HOLD_C if heat.peak_junction is not None
            else heat.peak_watts >= _WORTH_SAYING_W)
    ]
    for (sentence, tone), heat in sorted(warmths, key=lambda one: one[0][1] != "danger"):
        yield sentence, tone, f"{still} {say_source(heat.source)}".strip()
    for rail in budget.rails:
        if rail.declared is not None and rail.peak > rail.declared * 1.0005:
            yield (t("{net} is written down as {declared} and may carry {peak}: its wires are chosen for "
                     "the smaller of the two.").format(
                net=rail.net, declared=amps(rail.declared), peak=amps(rail.peak, rail.at_least)), "warning", "")
    for rail in budget.rails:
        if rail.giver_kind == "unfed" and not rail.fed:
            yield (t("Nothing feeds {net}: draw the battery or the connector it comes from.").format(net=rail.net),
                   "warning", "")
    by_name = {rail.net: rail for rail in budget.rails}
    for rail in budget.rails:
        everything = t("With everything on at the same moment.")
        if (rail.giver_kind == "usb" and rail.limit is not None and rail.left is not None and rail.left >= 0
                and amps(rail.peak) != amps(0.0)):  # All it feeds is unknown, and that is said below.
            yield (t("With everything on it takes {peak} of the {limit} a USB port gives.").format(
                peak=amps(rail.peak, rail.at_least), limit=amps(rail.limit)), "text", say_source(rail.limit_source))
        if rail.giver_kind != "connector" or rail.limit is not None or not rail.volts or rail.peak <= 0:
            continue
        beside = list(dict.fromkeys(_not_known(rail, by_name)))
        if rail.volts < 0:
            # Nobody sells an adapter of -15 V.
            words = t("{part} needs {volts} V too, at least {peak} of it: from a supply with a negative output, "
                      "or a second one with its plus on ground.")
        elif beside:
            words = t("{part} needs a supply of {volts} V that can give {peak}, plus what goes through {others}.")
        else:
            words = t("{part} needs a supply of {volts} V that can give at least {peak}.")
        yield (words.format(part=rail.giver, volts=f"{rail.volts:.3g}", peak=amps(rail.peak), others=", ".join(beside)),
               "text", everything)
    for life in budget.lives:
        if life.why != "too-low":
            yield (*_lasts(life), _until(life))
    unknown = list(dict.fromkeys(
        draw.ref for rail in budget.rails for draw in rail.draws if draw.basis == "unknown"))
    if unknown:
        yield (t("What these take is not known: {parts}. A sum marked ≥ may be more.").format(
            parts=", ".join(unknown)), "secondary", "")


class _BarDelegate(QStyledItemDelegate):
    """How much of its rail a part takes: a thick bar for now, a thin one for the most."""

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> None:
        super().paint(painter, option, index)
        shares = index.data(_ROLE_BAR)
        if not isinstance(shares, tuple):
            return
        now, most = shares
        rect = QRectF(option.rect).adjusted(6, 0, -6, 0)
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        thin, bold = QColor(theme.colour("tertiary")), QColor(theme.colour("accent"))
        for share, thick, colour in ((most, 1.5, thin), (now, 7.0, bold)):
            if share > 0:
                painter.setBrush(colour)
                painter.drawRect(QRectF(rect.left(), rect.center().y() - thick / 2,
                                        max(1.0, rect.width() * share), thick))
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> QSize:
        return QSize(_BAR_PX, super().sizeHint(option, index).height())


class PowerPanel(QWidget):
    """The budget of the circuit in front."""

    #: A line was picked: the part it is about, or "".
    pointed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._meter: Meter | None = None
        self._values: Mapping[str, str] = {}
        self.budget: PowerBudget | None = None
        self._stale = True
        self._settles = QTimer(self)
        self._settles.setSingleShot(True)
        self._settles.timeout.connect(self.begin)
        self._sums: Budgeting | None = None
        self._works = QTimer(self)
        self._works.setInterval(0)
        self._works.timeout.connect(self._take_on)
        s = theme.SPACE
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, s["md"], 0, 0)
        rows.setSpacing(s["md"])
        self._told = QVBoxLayout()
        self._told.setSpacing(s["xs"])
        rows.addLayout(self._told)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([t("Supply and part"), t("Now"), t("At most"), t("Share")])
        head = self.tree.headerItem()
        head.setToolTip(NOW, t(
            "As the circuit stands: what is off takes nothing. Chips and modules are counted by their "
            "data sheets, so this may be more than the simulation shows."))
        head.setToolTip(MOST, t("With everything on at the same moment."))
        head.setToolTip(BAR, t("Its share of the supply: the thick bar is now, the thin one the most."))
        self.tree.setRootIsDecorated(False)
        self.tree.setItemsExpandable(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setItemDelegateForColumn(BAR, _BarDelegate(self.tree))
        header = self.tree.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(BAR, QHeaderView.ResizeMode.Stretch)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.itemSelectionChanged.connect(self._on_picked)
        rows.addWidget(self.tree, 1)
        self.source = QLabel()
        self.source.setWordWrap(True)
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        theme.tone(self.source, "secondary")
        rows.addWidget(self.source)
        # Keeps the words at the top while there is no table to fill the panel.
        rows.addStretch(0)
        self._show()

    # -- the circuit ------------------------------------------------------------------------

    def set_meter(self, meter: Meter | None, values: Mapping[str, str]) -> None:
        """Another circuit, or this one changed. ``values`` is what each part is, as shown."""
        self._meter, self._values = meter, values
        self.budget = None
        self._let_go()
        self._show()
        self._again(0)

    def say_values(self, values: Mapping[str, str]) -> None:
        self._values = values
        self._show()

    def changed(self) -> None:
        """A knob, a supply or a pin was set another way. The figures stand until it settles."""
        self._again(_SETTLES_MS)

    def _again(self, after_ms: int) -> None:
        self._stale = True
        self._let_go()
        if self.isVisible():
            self._settles.start(after_ms)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        # The words stand first: the sums take a while.
        self._settles.start(0)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        if self._sums is not None:  # Nobody is waiting for them.
            self._stale = True
            self._let_go()

    def _let_go(self) -> None:
        self._works.stop()
        self._sums = None

    def begin(self) -> None:
        """The sums, if they are not done and there is somebody to read them."""
        if not self._stale or not self.isVisible():
            return
        self._stale = False
        if self._meter is None:
            self.budget = None
            self._show()
            return
        self._sums = self._meter()
        self._works.start()

    def _take_on(self) -> None:
        """A piece of the sums, and the window answers before the next one."""
        if self._sums is None:
            self._works.stop()
            return
        until = time.perf_counter() + _SLICE_S
        if self._sums.advance(lambda: time.perf_counter() < until):
            self.budget = self._sums.budget
            self._let_go()
            self._show()

    # -- what is shown ----------------------------------------------------------------------

    def refresh_theme(self) -> None:
        self._show()

    def said(self) -> list[str]:
        """The sentences over the table."""
        return [label.text() for label in self._labels()]

    def _labels(self) -> list[QLabel]:
        items = (self._told.itemAt(index) for index in range(self._told.count()))
        return [label for item in items if item is not None and isinstance(label := item.widget(), QLabel)]

    def _say(self, sentence: str, tone: Tone, tip: str = "") -> None:
        label = QLabel(sentence)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setToolTip(tip)
        theme.tone(label, tone)
        self._told.addWidget(label)

    def _show(self) -> None:
        while (taken := self._told.takeAt(0)) is not None:
            if (widget := taken.widget()) is not None:
                widget.hide()
                widget.deleteLater()
        budget = self.budget
        rails = budget.rails if budget is not None else ()
        if self._meter is None:
            self._say(t("Nothing here can be added up yet: draw the circuit first."), "secondary")
        elif budget is None:
            self._say(t("Adding up…"), "secondary")
        elif budget.reason == "no-supply":
            self._say(t("Nothing feeds this circuit, so there is nothing to add up. It needs a battery, "
                        "a USB board or a connector its power comes in by."), "secondary")
        elif budget.reason == "switched-off":
            self._say(t("Everything that feeds this circuit is switched off, so nothing runs in it. "
                        "Switch a supply on to add up what it gives."), "secondary")
        elif budget.reason == "unsolved":
            self._say(t("The simulation finds no answer for this circuit, so what runs in it is not known."),
                      "secondary")
        else:
            for sentence, tone, tip in answers(budget):
                self._say(sentence, tone, tip)
        blocked = self.tree.blockSignals(True)
        self.tree.clear()
        for rail in rails:
            self._add_rail(rail)
        self.tree.expandAll()
        self.tree.blockSignals(blocked)
        self.tree.setVisible(bool(rails))
        self.source.setVisible(bool(rails))
        self._say_source()

    def _add_rail(self, rail: Rail) -> None:
        volts = f"{rail.volts:.3g} V" if rail.volts is not None else ""
        limit = t("of {limit}").format(limit=amps(rail.limit)) if rail.limit is not None else ""
        top = QTreeWidgetItem([
            "  ·  ".join(word for word in (rail.net, volts, giver_of(rail)) if word),
            amps(rail.typical, rail.at_least), amps(rail.peak, rail.at_least), limit,
        ])
        gives = _capital(say_source(rail.limit_source)) or (
            t("How much it can give depends on what is plugged in.") if rail.giver_kind == "connector"
            else t("How much it can give is not known.") if rail.giver_kind != "unfed" else "")
        heats = self.budget.heats if self.budget is not None else ()
        warm = [said[0] for heat in heats if heat.ref == rail.giver and (said := _warmth(heat)) is not None]
        top.setData(PART, _ROLE_FROM, "\n".join(words for words in (gives, *warm) if words))
        top.setData(PART, _ROLE_REF, rail.giver)
        bold = self.tree.font()
        bold.setBold(True)
        for column in (PART, NOW, MOST):
            top.setFont(column, bold)
        if rail.left is not None and rail.left < 0:
            top.setForeground(MOST, QBrush(QColor(theme.colour("danger"))))
        self.tree.addTopLevelItem(top)
        for draw in rail.draws:
            top.addChild(self._draw_row(draw, rail))

    def _draw_row(self, draw: Draw, rail: Rail) -> QTreeWidgetItem:
        quiet = QBrush(QColor(theme.colour("secondary")))
        value = self._values.get(draw.ref, "")
        value = value if len(value) <= _VALUE_CHARS else value[: _VALUE_CHARS - 1].rstrip() + "…"
        name = (
            t("{part}, for {net}").format(part=draw.ref, net=draw.feeds) if draw.feeds
            else f"{draw.ref}  {value}".strip()
        )
        most = draw.peak if draw.peak is not None else draw.typical
        row = QTreeWidgetItem([
            name,
            t("off") if draw.off else amps(draw.typical, draw.at_least) if draw.typical is not None else "?",
            amps(most, draw.at_least) if most is not None else "?",
            "",
        ])
        row.setData(PART, _ROLE_REF, draw.ref)
        row.setData(PART, _ROLE_FROM, _capital(say_source(draw.source)))
        if draw.off or draw.typical is None:
            row.setForeground(NOW, quiet)
        if most is None:
            row.setForeground(MOST, quiet)
        elif rail.peak > 0:
            row.setData(BAR, _ROLE_BAR, ((draw.typical or 0.0) / rail.peak, min(1.0, most / rail.peak)))
        return row

    def _say_source(self) -> None:
        picked = self.tree.selectedItems()
        said = str(picked[0].data(PART, _ROLE_FROM) or "") if picked else ""
        self.source.setText(
            f"{picked[0].data(PART, _ROLE_REF) or picked[0].text(PART)}: {said}" if said
            else t("Click a line to see where its figure is from."))

    def _on_picked(self) -> None:
        picked = self.tree.selectedItems()
        self._say_source()
        self.pointed.emit(str(picked[0].data(PART, _ROLE_REF) or "") if picked else "")


def _capital(words: str) -> str:
    """A column of sources reads as one list, whichever of them starts with a name."""
    if not words[:1].islower():
        return words
    return ("İ" if language() == "tr" and words[0] == "i" else words[0].upper()) + words[1:]
