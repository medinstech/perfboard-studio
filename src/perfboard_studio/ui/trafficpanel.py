"""What a program says on its I2C and SPI wires, in the simulation window's tab of that name.

Over it who was called and what became of it, because that is what a blank display is mostly about;
under it the messages themselves, in words where the part is known and as bytes where it is not.
With no program running it says which addresses a program will have to call. The record and its
words are ``simtraffic``'s, and this only shows them.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from itertools import groupby
from time import perf_counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.i2caddress import Wired
from perfboard_studio.simtraffic import Called, Selected, Transfer
from perfboard_studio.simulation import Simulation

from . import theme
from .engine_text import say_traffic
from .i18n import t

#: How often the lists are written again while the circuit runs, and how many messages are in them:
#: more than anybody scrolls through, and few enough to be written twice a second.
_EVERY_S = 0.5
MOST_SHOWN = 300
#: Of a program that calls every address there is, how many are named before the rest are counted.
_NAMED = 3
_BYTES_SHOWN = 12
_ROWS_OF_PEOPLE = 5
_ROLE_REF = Qt.ItemDataRole.UserRole + 1

#: A line of either list: its three cells, the part it is about, and whether it is trouble.
type Line = tuple[tuple[str, str, str], str, bool]


def address_of(address: int | None) -> str:
    return "SPI" if address is None else f"0x{address:02X}"


def became(called: Sequence[Called]) -> Iterator[Line]:
    """A line for each address called, the unanswered ones first, and one for all of those with
    nothing else to be said about them: a program that looks for everybody calls 127."""
    several = len({one.chip for one in called}) > 1

    def line(ones: Sequence[Called]) -> Line:
        first = ones[0]
        where = ", ".join(address_of(one.address) for one in ones[:_NAMED])
        if len(ones) > _NAMED:
            where = t("{addresses} and {n} more").format(addresses=where, n=len(ones) - _NAMED)
        if several:
            where = f"{first.chip} → {where}"
        times = sum(one.times for one in ones)
        about = first.who or (first.nearby[0][0] if len(first.nearby) == 1 else "")
        return (where, t("{n} times").format(n=times) if times > 1 else t("once"), say_traffic(first.text)), \
            about, not first.acked

    unanswered = [one for one in called if not one.acked]
    for _key, group in groupby(sorted(unanswered, key=lambda one: (one.chip, one.text)),
                               key=lambda one: (one.chip, one.text)):
        ones = list(group)
        if len(ones) > _NAMED:
            yield line(ones)
        else:
            yield from (line([one]) for one in ones)
    yield from (line([one]) for one in called if one.acked)


def heard(selected: Sequence[Selected]) -> Iterator[Line]:
    """A line for each part on SPI, where nobody has an address or says that they are there. The
    ones that hear nothing first."""
    several = len({one.chip for one in selected}) > 1
    for one in sorted(selected, key=lambda one: not one.why):
        times = t("{n} times").format(n=one.times) if one.times > 1 else t("once") if one.times else ""
        yield ((f"{one.chip} → SPI" if several else "SPI", times, f"{one.who} {say_traffic(one.text)}"),
               one.who, bool(one.why))


def waiting(wired: Sequence[Wired]) -> Iterator[Line]:
    """What the wiring says before any program: where each part is, and what it is joined to."""
    for one in wired:
        joined = (
            t("wrong way round: SDA is on {data} and SCL on {clock} of {chip}").format(
                data=one.data_pin, clock=one.clock_pin, chip=one.controller)
            if one.swapped else
            t("SDA is on {data} and SCL on {clock} of {chip}").format(
                data=one.data_pin, clock=one.clock_pin, chip=one.controller)
            if one.controller else t("its two wires do not both go to a chip"))
        yield (address_of(one.address), one.ref, joined), one.ref, one.swapped or not one.controller


def in_bytes(one: Transfer) -> str:
    """A message as it went by."""
    if one.bus == "i2c" and not one.acked:
        return t("nobody answers")
    told = one.data[:_BYTES_SHOWN].hex(" ").upper()
    if one.count > min(len(one.data), _BYTES_SHOWN):
        told = t("{bytes} … {count} bytes").format(bytes=told, count=one.count)
    if not one.count:
        return t("is called, and told nothing")
    if any(one.back):
        return t("is sent {bytes}, and sends {back}").format(
            bytes=told, back=one.back[:_BYTES_SHOWN].hex(" ").upper())
    return (t("is read: {bytes}") if one.reading else t("is sent {bytes}")).format(bytes=told)


def _to(one: Transfer) -> str:
    return "  ".join(word for word in (one.who, address_of(one.address)) if word)


def messages(run: Simulation, whole: bool) -> list[Line]:
    """The messages, the oldest first: in words, or each as it went by."""
    traffic = run.traffic
    found: list[tuple[int, Line]] = []

    def often(times: int) -> str:
        return f"  ×{times}" if times > 1 else ""

    said = () if whole else run.traffic_said
    in_words = {one.who for one in said}
    for one in said[-MOST_SHOWN:]:
        first = traffic[one.first]
        found.append((one.first, ((f"{first.at:.4f} s", _to(first), say_traffic(one.text)), one.who, False)))
    rest = [(k, one) for k, one in enumerate(traffic) if whole or not one.who or one.who not in in_words]
    for lost, group in groupby(rest, key=lambda each: not whole and each[1].bus == "i2c" and not each[1].acked):
        ones = list(group)
        k, first = ones[0]
        addresses = sorted({one.address for _k, one in ones if one.address is not None})
        if lost and len(addresses) > 1:
            # Two far apart are two, and only a scanner's are from the one to the other.
            where = (", ".join(map(address_of, addresses)) if len(addresses) <= _NAMED
                     else f"{address_of(addresses[0])} … {address_of(addresses[-1])}")
            found.append((k, ((f"{first.at:.4f} s", where,
                               t("nobody answers at any of these {n} addresses").format(n=len(addresses))), "", True)))
        elif lost:
            found.append((k, ((f"{first.at:.4f} s", _to(first),
                               in_bytes(first) + often(sum(one.times for _k, one in ones))), "", True)))
        else:
            found += [(at, ((f"{one.at:.4f} s", _to(one), in_bytes(one) + often(one.times)), one.who,
                            one.bus == "i2c" and not one.acked)) for at, one in ones[-MOST_SHOWN:]]
    return [line for _k, line in sorted(found, key=lambda one: one[0])[-MOST_SHOWN:]]


def _list(headers: Sequence[str]) -> QTreeWidget:
    tree = QTreeWidget()
    tree.setHeaderLabels(list(headers))
    tree.setRootIsDecorated(False)
    tree.setUniformRowHeights(True)
    tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    header = tree.header()
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
    return tree


class TrafficPanel(QWidget):
    """The I2C and SPI of the run in front."""

    #: A line was picked: the part it is about.
    pointed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._run: Simulation | None = None
        self._wired: tuple[Wired, ...] = ()
        self._written = 0.0
        s = theme.SPACE
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, s["md"], 0, 0)
        rows.setSpacing(s["sm"])
        self.told = QLabel()
        self.told.setWordWrap(True)
        self.told.setTextFormat(Qt.TextFormat.PlainText)
        theme.tone(self.told, "secondary")
        rows.addWidget(self.told)
        self.people = _list(["", "", ""])
        self.people.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        rows.addWidget(self.people)
        line = QHBoxLayout()
        self.missing = QLabel()
        self.missing.setWordWrap(True)
        self.missing.setTextFormat(Qt.TextFormat.PlainText)
        theme.tone(self.missing, "secondary")
        line.addWidget(self.missing, 1)
        self.whole = QCheckBox(t("Every message, in bytes"))
        self.whole.setToolTip(t("Each message as it went by, instead of what it meant to the part."))
        self.whole.toggled.connect(self._on_whole)
        line.addWidget(self.whole, 0, Qt.AlignmentFlag.AlignTop)
        rows.addLayout(line)
        self.list = _list([t("Time"), t("To whom"), t("What it is told")])
        rows.addWidget(self.list, 1)
        rows.addStretch(0)
        for tree in (self.people, self.list):
            tree.itemClicked.connect(self._on_clicked)

    def set_run(self, run: Simulation | None, wired: Sequence[Wired]) -> None:
        """Another run. It is written down from its first moment: what a program says to a display
        before anything else is what goes wrong with it."""
        self._run, self._wired = run, tuple(wired)
        if run is not None and run.chips:
            run.record_traffic = True
        self.write()

    @property
    def has_any(self) -> bool:
        """Whether there is, or will be, something to say here: a circuit with no such part and a
        program that calls nobody has no use for the tab."""
        run = self._run
        return bool(self._wired) or (run is not None and bool(run.called or run.selected or run.traffic or run.unseen_spi))

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.write()

    def follow(self) -> None:
        """The circuit has run on. Not while somebody has scrolled up to read."""
        bar = self.list.verticalScrollBar()
        if self.isVisible() and perf_counter() - self._written >= _EVERY_S and bar.value() == bar.maximum():
            self.write()

    def write(self) -> None:
        run = self._run
        if not self.isVisible() or run is None:
            return
        self._written = perf_counter()
        running = bool(run.chips)
        called, selected = run.called, run.selected
        if called or selected:
            headers = [t("Address"), t("Called"), t("What became of it")]
            # What is wrong first, on whichever of the two it is.
            people = sorted([*became(called), *heard(selected)], key=lambda line: not line[2])
        else:
            headers, people = [t("Address"), t("Part"), t("Where it is joined")], list(waiting(self._wired))
        self.people.setHeaderLabels(headers)
        _fill(self.people, people)
        self.people.setVisible(bool(people))
        row = self.people.sizeHintForRow(0) if people else 0
        self.people.setFixedHeight(
            self.people.header().sizeHint().height() + row * min(len(people), _ROWS_OF_PEOPLE)
            + 2 * self.people.frameWidth() + theme.SPACE["xs"])
        spoken = messages(run, self.whole.isChecked())
        if not running:
            self.told.setText(t("No program runs in this circuit, so nothing is said on these wires. "
                                "A program for it has to call these addresses."))
        elif not called and not selected and not spoken:
            self.told.setText(t("The program has called nobody on I2C yet, and sent nothing on SPI."))
        else:
            self.told.clear()
        self.told.setVisible(bool(self.told.text()))
        missing = []
        if run.unseen_spi:
            missing.append(t("The SPI of {chips} goes through the circuit bit by bit and is not listed: "
                             "tick its nets to see it on the traces.").format(chips=", ".join(run.unseen_spi)))
        if run.traffic_dropped or len(spoken) == MOST_SHOWN:
            missing.append(t("Only the last messages are kept."))
        self.missing.setText(" ".join(missing))
        self.whole.setVisible(bool(run.traffic))
        _fill(self.list, spoken)
        self.list.setVisible(bool(spoken))
        self.list.scrollToBottom()

    def refresh_theme(self) -> None:
        self.write()

    def _on_whole(self, _on: bool) -> None:
        """The other way of writing the same messages: whoever was reading in the middle of them
        is left at the same moment."""
        bar, top = self.list.verticalScrollBar(), self.list.itemAt(0, 0)
        moment = None if top is None or bar.value() == bar.maximum() else _moment(top)
        self.write()
        if moment is not None:
            rows = (self.list.topLevelItem(row) for row in range(self.list.topLevelItemCount()))
            there = next((item for item in rows if item is not None and _moment(item) >= moment), None)
            if there is not None:
                self.list.scrollToItem(there, QAbstractItemView.ScrollHint.PositionAtTop)

    def _on_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        ref = item.data(0, _ROLE_REF)
        if ref:
            self.pointed.emit(str(ref))


def _moment(item: QTreeWidgetItem) -> float:
    return float(item.text(0).split()[0])


def _fill(tree: QTreeWidget, lines: Sequence[Line]) -> None:
    """Written over what is there: the line that is picked stays the same one."""
    while tree.topLevelItemCount() > len(lines):
        tree.takeTopLevelItem(tree.topLevelItemCount() - 1)
    if (more := len(lines) - tree.topLevelItemCount()) > 0:
        tree.addTopLevelItems([QTreeWidgetItem() for _ in range(more)])
    trouble, plain = QBrush(QColor(theme.colour("warning"))), QBrush(QColor(theme.colour("text")))
    for row, (cells, ref, wrong) in enumerate(lines):
        item = tree.topLevelItem(row)
        assert item is not None
        for column, text in enumerate(cells):
            if item.text(column) != text:
                item.setText(column, text)
        item.setToolTip(2, cells[2])
        item.setData(0, _ROLE_REF, ref)
        item.setForeground(2, trouble if wrong else plain)
