"""The parts somebody has, written down once and held against every design.

A tab of BOM and Wires and not a window of its own: what it is for is one word in the bill
of materials beside each part (``OnHand``), and the list behind that word is edited one tab
away. The list is the builder's and not a board's, so it is kept with the settings, as the
circuit blocks they saved are, and nothing of it goes into a ``.perf`` file.

THE TABLE IS A SPREADSHEET'S, because that is where such a list usually is already: a row is
typed where it stands, the empty one at the foot is the next part, and cells copied from
Excel are pasted. Every change is one step back with Ctrl+Z, so nothing here asks first.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..connectivity import FootprintLookup
from ..model import PerfDocument
from ..stock import (
    StockItem,
    StockLine,
    StockReport,
    StockUse,
    compare_stock,
    read_stock,
    write_stock,
)
from . import theme
from .engine_text import say
from .i18n import counted, t
from .partnames import footprint_label
from .valuestyle import said as as_written

#: Where the list is kept, as the JSON ``stock.write_stock`` writes.
STOCK_KEY = "stock/items"

#: How many of the sentences about a list that was read are said on the panel; all are in
#: its tooltip.
SAID = 3


def load_stock(settings: QSettings) -> tuple[StockItem, ...]:
    return read_stock(str(settings.value(STOCK_KEY, "") or "")).items


def store_stock(settings: QSettings, items: Sequence[StockItem]) -> None:
    named = named_rows(items)
    if named:
        settings.setValue(STOCK_KEY, write_stock(named, as_json=True))
    else:
        settings.remove(STOCK_KEY)


def named_rows(items: Sequence[StockItem]) -> list[StockItem]:
    """The rows that say what they are, by a value or by a package. One begun with its
    quantity is not a part yet."""
    return [item for item in items if item.value or item.case]


def read_text(path: Path) -> str:
    """A spreadsheet's file: UTF-8 or UTF-16 as they mark themselves, or else what Excel writes
    a CSV in on a Turkish or a western Windows, which marks nothing."""
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1254", errors="replace")


def together(items: Sequence[StockItem], more: Sequence[StockItem]) -> tuple[StockItem, ...]:
    """``more`` put in the drawer with ``items``: ten of what is there already are ten more of
    it, not a second row of the same part."""
    rows = list(items)
    for item in more:
        same = next(
            (i for i, one in enumerate(rows)
             if (one.value, one.case, one.note) == (item.value, item.case, item.note)),
            None,
        )
        if same is None:
            rows.append(item)
        else:
            rows[same] = replace(rows[same], quantity=rows[same].quantity + item.quantity)
    return tuple(rows)


# -- beside a part in the bill of materials ------------------------------------------------


@dataclass(frozen=True, slots=True)
class OnHand:
    """What the drawer has for one row of the bill of materials."""

    said: str
    role: theme.Role
    #: What to know before the part goes in, a sentence to a line.
    why: str
    missing: int


def by_reference(report: StockReport) -> dict[str, StockUse | None]:
    """Where each part of the design comes from, or ``None`` for one there is not enough of.

    The report counts every 10k together, on whatever span each is drawn, and a bill of
    materials has a row for each span: the first references are given theirs first."""
    found: dict[str, StockUse | None] = {}
    for line in report.lines:
        given = [use for use in line.uses for _ in range(use.quantity)]
        for index, ref in enumerate(line.refs):
            found[ref] = given[index] if index < len(given) else None
    return found


def on_hand(
    refs: Sequence[str], where: dict[str, StockUse | None], written: Callable[[str], str] = str
) -> OnHand:
    """What the drawer has for ``refs``; ``written`` is how the window writes their value."""
    uses = [where.get(ref) for ref in refs]
    missing = sum(use is None for use in uses)
    given = list(dict.fromkeys(use for use in uses if use is not None))
    why = "\n".join(dict.fromkeys(say(sentence) for use in given for sentence in use.why))
    if missing:
        said = t("none") if missing == len(uses) else t("{count} missing").format(count=missing)
        return OnHand(said, "danger", why, missing)
    instead = [written(use.item.value) for use in given if not use.exact]
    if instead:
        return OnHand(t("{value} instead").format(value=", ".join(dict.fromkeys(instead))), "warning", why, 0)
    return OnHand(t("yes, check") if why else t("yes"), "success", why, 0)


def to_buy_csv(lines: Sequence[StockLine], lookup: FootprintLookup) -> str:
    """What is missing, under the headings the bill of materials has."""
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow([t("Qty"), t("Value"), t("Package"), t("References")])
    for line in lines:
        if line.missing:
            footprint = lookup(line.footprint_id)
            package = footprint_label(footprint.name) if footprint is not None else line.footprint_id
            value = as_written(line.value, footprint)
            writer.writerow([line.missing, value, package, ", ".join(line.refs[-line.missing:])])
    return out.getvalue()


# -- the list ------------------------------------------------------------------------------

_QUANTITY, _VALUE, _CASE, _NOTE = range(4)

#: What an empty list shows in its one row: values and packages, which are written alike in
#: every language. Under parts it would read as one more of them.
_SHOWN = {_QUANTITY: "10", _VALUE: "10k, 100nF, NE555…", _CASE: "DIP-8, TO-92…"}


class _Examples(QStyledItemDelegate):
    """The empty row at the foot says what to type in it, as an empty field does."""

    def initStyleOption(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> None:
        super().initStyleOption(option, index)
        if index.row() == index.model().rowCount() - 1 and not index.data():
            if index.row() == 0:
                option.text = _SHOWN.get(index.column(), "")
            elif index.column() == _VALUE:
                option.text = t("New part…")
            option.features |= QStyleOptionViewItem.ViewItemFeature.HasDisplay
            quiet = QColor(theme.colour("tertiary"))
            option.palette.setColor(QPalette.ColorRole.Text, quiet)
            option.palette.setColor(QPalette.ColorRole.HighlightedText, quiet)


class StockPanel(QWidget):
    """The list itself. ``changed`` follows every edit, after it is stored."""

    changed = Signal()

    def __init__(
        self,
        settings: Callable[[], QSettings],
        *,
        on_status: Callable[[str], None],
        on_export_csv: Callable[[str, str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._on_status = on_status
        self._on_export_csv = on_export_csv
        self.items: tuple[StockItem, ...] = load_stock(settings())
        self._before: list[tuple[StockItem, ...]] = []
        self._report: StockReport | None = None
        self._filling = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(10)
        self.hint = QLabel(t(
            "Write down the parts you have once: every design is compared with them. Rows "
            "copied from a spreadsheet can be pasted here with Ctrl+V."
        ))
        self.hint.setWordWrap(True)
        theme.tone(self.hint, "secondary")
        layout.addWidget(self.hint)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([t("Qty"), t("Value"), t("Package"), t("Note")])
        self.table.setAccessibleName(t("Parts on hand"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setItemDelegate(_Examples(self.table))
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(_QUANTITY, QHeaderView.ResizeMode.ResizeToContents)
        for column in (_VALUE, _CASE, _NOTE):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        for column, tip in (
            (_VALUE, t("A value or a part number: 10k, 100nF, NE555. Beside a code such as 104, "
                       "write that it is a capacitor.")),
            (_CASE, t("The package, as the Library calls it or as it is on the bag: TO-92, DIP-8. "
                      "It may stay empty; you are then told to check it.")),
        ):
            if (heading := self.table.horizontalHeaderItem(column)) is not None:
                heading.setToolTip(tip)
        self.table.itemChanged.connect(self._on_edited)
        self.table.itemSelectionChanged.connect(self._refresh_buttons)
        layout.addWidget(self.table, 1)

        self.problems = QLabel()
        self.problems.setWordWrap(True)
        theme.tone(self.problems, "warning")
        self.problems.hide()
        layout.addWidget(self.problems)

        #: The list's buttons, which the dialog stands beside its own Close.
        self.button_row = QWidget()
        row = QHBoxLayout(self.button_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.remove_button = self._button(t("Remove"), self.remove_selected)
        self.build_button = self._button(t("Take Out This Design's Parts"), self.take_out)
        self.build_button.setToolTip(t("When the board is built: what went into it leaves the list."))
        self.import_button = self._button(t("Import…"), self._on_import)
        self.export_button = self._button(t("Export…"), self._on_export)
        row.addWidget(self.remove_button)
        row.addWidget(self.build_button)
        row.addStretch(1)
        row.addWidget(self.import_button)
        row.addWidget(self.export_button)
        layout.addWidget(self.button_row)

        for keys, run in (
            (QKeySequence.StandardKey.Paste, self.paste),
            (QKeySequence.StandardKey.Undo, self.undo),
            (QKeySequence.StandardKey.Delete, self.remove_selected),
        ):
            shortcut = QShortcut(QKeySequence(keys), self.table)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(run)
        self._fill()

    @staticmethod
    def _button(text: str, run: Callable[[], None]) -> QPushButton:
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _checked=False: run())
        return button

    # -- what changes it ------------------------------------------------------------------

    def put(self, items: Sequence[StockItem], problems: Sequence[str] = ()) -> None:
        """The list as it is from now on, one step back from what it was."""
        items = tuple(items)
        if items != self.items:
            self._before.append(self.items)
            self.items = items
            store_stock(self._settings(), items)
        self._say_problems(problems)
        self._fill()
        self.changed.emit()

    def undo(self) -> None:
        if self._before:
            self.items = self._before.pop()
            store_stock(self._settings(), self.items)
            self._say_problems(())
            self._fill()
            self.changed.emit()

    def add_text(self, text: str) -> None:
        """Rows of a spreadsheet, a CSV or a JSON list, put in the drawer with what is there."""
        read = read_stock(text)
        self.put(together(self.items, read.items), read.problems)
        if read.items:
            self._on_status(counted(
                len(read.items), t("Added {count} row. Ctrl+Z takes it back."),
                t("Added {count} rows. Ctrl+Z takes them back."),
            ))

    def paste(self) -> None:
        self.add_text(QApplication.clipboard().text())

    def remove_selected(self) -> None:
        gone = {index.row() for index in self.table.selectionModel().selectedRows()}
        kept = [item for row, item in enumerate(self.items) if row not in gone]
        if len(kept) < len(self.items):
            self.put(kept)

    def take_out(self) -> None:
        if self._report is None:
            return
        used = sum(use.quantity for line in self._report.lines for use in line.uses)
        self.put(self._report.after_building(self.items))
        self._on_status(counted(
            used, t("Took {count} part out of the list. Ctrl+Z puts it back."),
            t("Took {count} parts out of the list. Ctrl+Z puts them back."),
        ))

    def _on_import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, t("Import Parts on Hand"), "", t("Lists (*.csv *.tsv *.txt *.json);;All files (*)")
        )
        if not path:
            return
        try:
            self.add_text(read_text(Path(path)))
        except OSError as err:
            self._say_problems([str(err)])

    def _on_export(self) -> None:
        self._on_export_csv("stock", write_stock(named_rows(self.items)))

    def _on_edited(self, cell: QTableWidgetItem) -> None:
        if self._filling:
            return
        row, column = cell.row(), cell.column()
        typed = cell.text().strip()
        new = row >= len(self.items)
        item = StockItem("", quantity=1) if new else self.items[row]
        if column == _QUANTITY:
            if not typed.isdecimal():
                self._say_problems([t("How many there are is a whole number.")] if typed else [])
                self._fill()
                return
            item = replace(item, quantity=int(typed))
        elif column == _VALUE:
            item = replace(item, value=typed)
        elif column == _CASE:
            item = replace(item, case=typed)
        else:
            item = replace(item, note=typed)
        if new and not typed:
            return
        rows = list(self.items)
        rows[row:row + 1] = [item]
        # What the reader of a file would say of the row is said of it here: a package by a
        # name nobody knows, above all.
        said = read_stock(write_stock(named_rows([item]), as_json=True)).problems
        self.put(rows, [sentence.replace("Row 1:", f"Row {row + 1}:", 1) for sentence in said])

    # -- showing it -----------------------------------------------------------------------

    def show_report(self, report: StockReport | None) -> None:
        self._report = report
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        rows = {index.row() for index in self.table.selectionModel().selectedRows()}
        self.remove_button.setEnabled(any(row < len(self.items) for row in rows))
        self.build_button.setEnabled(
            self._report is not None and any(line.uses for line in self._report.lines)
        )
        self.export_button.setEnabled(bool(named_rows(self.items)))

    def _say_problems(self, problems: Sequence[str]) -> None:
        said = [say(problem) for problem in problems]
        more = len(said) - SAID
        lines = said[:SAID]
        if more > 0:
            lines.append(counted(more, t("…and {count} more row"), t("…and {count} more rows")))
        self.problems.setText("\n".join(lines))
        self.problems.setToolTip("\n".join(said) if more > 0 else "")
        self.problems.setVisible(bool(said))

    def _fill(self) -> None:
        self._filling = True
        try:
            at = self.table.currentRow(), self.table.currentColumn()
            self.table.setRowCount(len(self.items) + 1)
            quiet = QColor(theme.colour("tertiary"))
            for row, item in enumerate(self.items):
                for column, text in enumerate((str(item.quantity), item.value, item.case, item.note)):
                    cell = QTableWidgetItem(text)
                    if not item.quantity:
                        # None left: kept, because it is what to buy again.
                        cell.setForeground(quiet)
                    self.table.setItem(row, column, cell)
            # The next part, typed where it will stand.
            for column in range(4):
                self.table.setItem(len(self.items), column, QTableWidgetItem(""))
            if 0 <= at[0] < self.table.rowCount():
                self.table.setCurrentCell(*at)
        finally:
            self._filling = False
        self._refresh_buttons()


def compared(
    document: PerfDocument, lookup: FootprintLookup, items: Sequence[StockItem]
) -> StockReport | None:
    """The whole design against the list, or ``None`` while nothing is on it."""
    return compare_stock(document, lookup, items) if named_rows(items) else None


__all__ = [
    "STOCK_KEY",
    "OnHand",
    "StockPanel",
    "by_reference",
    "compared",
    "load_stock",
    "on_hand",
    "read_text",
    "store_stock",
    "to_buy_csv",
    "together",
]
