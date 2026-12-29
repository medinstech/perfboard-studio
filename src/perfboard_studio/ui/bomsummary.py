"""Interactive Bill of Materials and Wire Cut List dialog.

Lets the builder inspect the whole board's BOM and wire cut list without leaving the editor,
click any row to highlight the matching parts or wires on the board, spot bent/zigzag wires
at a glance, straighten selected or all bent wires in one Undo step, and copy or save CSVs
using the exact same format the Build Guide exports.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Literal

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.geometry import format_hole
from perfboard_studio.guide import Guide, GuideOptions, build_guide
from perfboard_studio.guide_export import bom_to_csv, cut_list_to_csv
from perfboard_studio.model import ConductorId, PerfDocument, WireConductor
from perfboard_studio.phrasebook import guide_language, phrasebook
from perfboard_studio.stock import StockReport
from perfboard_studio.wiringstats import wiring_stats

from . import theme
from .analyticsdialog import AnalyticsPanel
from .i18n import counted, language, t
from .stockpanel import StockPanel, by_reference, compared, on_hand, to_buy_csv
from .valuestyle import said as as_written
from .valuestyle import spellings, value_style
from .view2d import explicit_colour, named_insulation

type BomTab = Literal["bom", "stock", "wires", "summary"]

#: The tabs in the order they stand, by the name ``open_tab`` is asked for one.
TABS: tuple[BomTab, ...] = ("bom", "stock", "wires", "summary")

#: The bill of materials' last column.
_ON_HAND = 4
#: Every way a row's value may be typed into the search (``valuestyle.spellings``).
_LOOKED_FOR = Qt.ItemDataRole.UserRole + 2


class _NumericItem(QTableWidgetItem):
    """Table item that sorts by an explicit numeric key instead of lexicographic text."""

    def __init__(self, text: str, sort_value: float) -> None:
        super().__init__(text)
        self._sort_value = sort_value
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _NumericItem):
            return self._sort_value < other._sort_value
        return super().__lt__(other)


@dataclass(frozen=True, slots=True)
class _WireRow:
    conductor_id: ConductorId
    net_name: str
    kind_label: str
    route_label: str
    cut_mm: float
    awg: int
    colour: str
    bends: int


def _colour_swatch(colour_name: str, size: int = 10) -> QIcon:
    color = explicit_colour(colour_name) or named_insulation(colour_name)
    if color is None:
        return QIcon()
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(color)
    painter.setPen(QColor(0, 0, 0, 90))
    painter.drawEllipse(1, 1, size - 2, size - 2)
    painter.end()
    return QIcon(pix)


def _wire_kind_label(conductor: WireConductor | None, insulated: bool) -> str:
    if conductor is not None and conductor.kind == "top-jumper":
        return t("Top jumper")
    return t("Insulated") if insulated else t("Bare")


def _bends_label(bends: int) -> str:
    if bends <= 0:
        return t("Straight")
    if bends == 1:
        return t("1 bend (L)")
    return t("{count} (Zigzag)").format(count=bends)


def _action_row() -> tuple[QWidget, QHBoxLayout]:
    """A tab's own buttons, for the row Close is on."""
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    return row, layout


class BomSummaryDialog(QDialog):
    """Modeless BOM and Wire Cut List viewer synced with the board canvas."""

    def __init__(
        self,
        parent: QWidget | None,
        lookup: FootprintLookup,
        *,
        on_select_refs: Callable[[tuple[str, ...]], None],
        on_select_conductors: Callable[[tuple[ConductorId, ...]], None],
        on_straighten: Callable[[Sequence[ConductorId] | None], int],
        on_export_csv: Callable[[str, str], None],
        on_status: Callable[[str], None],
        settings: Callable[[], QSettings],
        on_select_net: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._lookup = lookup
        self._on_select_refs = on_select_refs
        self._on_select_conductors = on_select_conductors
        self._on_straighten = on_straighten
        self._on_export_csv = on_export_csv
        self._on_status = on_status

        self._document: PerfDocument | None = None
        self._system: PerfDocument | None = None
        self._guide: Guide | None = None
        self._wire_rows: list[_WireRow] = []
        self._report: StockReport | None = None
        self._said: list[str] = []
        self._populating = False

        self.setWindowTitle(t("BOM and Wires"))
        self.resize(840, 600)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        theme.tone(self.summary_label, "secondary")
        top.addWidget(self.summary_label, 1)

        self.search = QLineEdit()
        self.search.setPlaceholderText(t("Filter parts or wires…"))
        self.search.setClearButtonEnabled(True)
        # As wide as what it says to type.
        asks = self.search.fontMetrics().horizontalAdvance(self.search.placeholderText())
        self.search.setMinimumWidth(asks + 32)
        self.search.setMaximumWidth(max(260, asks + 32))
        self.search.textChanged.connect(self._apply_filters)
        # Its room stays with it gone: the tabs moved up under the pointer on the two
        # tabs that have nothing to filter.
        room = self.search.sizePolicy()
        room.setRetainSizeWhenHidden(True)
        self.search.setSizePolicy(room)
        top.addWidget(self.search)
        root.addLayout(top)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # -- Tab 1: Bill of Materials -------------------------------------------------
        bom_page = QWidget()
        bom_layout = QVBoxLayout(bom_page)
        bom_layout.setContentsMargins(0, 12, 0, 0)
        bom_layout.setSpacing(10)

        self.bom_table = QTableWidget(0, 5)
        self.bom_table.setHorizontalHeaderLabels(
            [t("Qty"), t("Value"), t("Package"), t("References"), t("On Hand")]
        )
        self._configure_table(self.bom_table)
        self.bom_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        bom_header = self.bom_table.horizontalHeader()
        bom_header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        bom_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        bom_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        bom_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        bom_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        bom_header.setSectionResizeMode(_ON_HAND, QHeaderView.ResizeMode.ResizeToContents)
        self.bom_table.itemSelectionChanged.connect(self._on_bom_selected)
        bom_layout.addWidget(self.bom_table, 1)

        bom_actions, bom_buttons = _action_row()
        bom_buttons.addStretch(1)
        self.btn_copy_missing = QPushButton(t("Copy What to Buy"))
        self.btn_copy_missing.setAutoDefault(False)
        self.btn_copy_missing.setToolTip(t("What the design needs and your list does not have, as CSV."))
        self.btn_copy_missing.clicked.connect(self._on_copy_missing)
        self.btn_copy_missing.hide()
        bom_buttons.addWidget(self.btn_copy_missing)
        self.btn_copy_bom = QPushButton(t("Copy BOM CSV"))
        self.btn_copy_bom.setAutoDefault(False)
        self.btn_copy_bom.clicked.connect(self._on_copy_bom)
        bom_buttons.addWidget(self.btn_copy_bom)
        self.btn_export_bom = QPushButton(t("Export BOM CSV…"))
        self.btn_export_bom.setAutoDefault(False)
        self.btn_export_bom.clicked.connect(self._on_export_bom)
        bom_buttons.addWidget(self.btn_export_bom)

        self.tabs.addTab(bom_page, t("Bill of Materials"))

        # -- Tab 2: what is in the drawer ---------------------------------------------
        self.stock_panel = StockPanel(
            settings, on_status=self._on_status, on_export_csv=self._on_export_csv, parent=self
        )
        self.stock_panel.changed.connect(self._show_stock)
        self.tabs.addTab(self.stock_panel, t("Parts on Hand"))

        # -- Tab 3: Wires & Cut List --------------------------------------------------
        wire_page = QWidget()
        wire_layout = QVBoxLayout(wire_page)
        wire_layout.setContentsMargins(0, 12, 0, 0)
        wire_layout.setSpacing(10)

        wire_filter_row = QHBoxLayout()
        self.bent_only = QCheckBox(t("Show bent wires only"))
        self.bent_only.toggled.connect(self._apply_filters)
        wire_filter_row.addWidget(self.bent_only)
        wire_filter_row.addStretch(1)
        self.wire_hint = QLabel(
            t("Click a row to highlight on the board; straighten bent wires for stiff wire.")
        )
        theme.tone(self.wire_hint, "secondary")
        wire_filter_row.addWidget(self.wire_hint)
        wire_layout.addLayout(wire_filter_row)

        self.wire_table = QTableWidget(0, 7)
        self.wire_table.setHorizontalHeaderLabels(
            [
                t("Net"),
                t("Type"),
                t("From → To"),
                t("Cut (mm)"),
                t("Gauge (AWG)"),
                t("Colour"),
                t("Bends"),
            ]
        )
        self._configure_table(self.wire_table)
        self.wire_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        wire_header = self.wire_table.horizontalHeader()
        wire_header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        wire_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        wire_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        wire_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        wire_header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        wire_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        wire_header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        wire_header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        self.wire_table.itemSelectionChanged.connect(self._on_wire_selected)
        wire_layout.addWidget(self.wire_table, 1)

        wire_actions, wire_buttons = _action_row()
        self.btn_straighten_selected = QPushButton(t("Straighten Selected"))
        self.btn_straighten_selected.setAutoDefault(False)
        self.btn_straighten_selected.clicked.connect(self._on_straighten_selected)
        wire_buttons.addWidget(self.btn_straighten_selected)
        self.btn_straighten_all = QPushButton(t("Straighten All Bent"))
        self.btn_straighten_all.setAutoDefault(False)
        self.btn_straighten_all.clicked.connect(self._on_straighten_all)
        wire_buttons.addWidget(self.btn_straighten_all)
        wire_buttons.addStretch(1)
        self.btn_copy_wires = QPushButton(t("Copy Cut List CSV"))
        self.btn_copy_wires.setAutoDefault(False)
        self.btn_copy_wires.clicked.connect(self._on_copy_wires)
        wire_buttons.addWidget(self.btn_copy_wires)
        self.btn_export_wires = QPushButton(t("Export Cut List CSV…"))
        self.btn_export_wires.setAutoDefault(False)
        self.btn_export_wires.clicked.connect(self._on_export_wires)
        wire_buttons.addWidget(self.btn_export_wires)

        self.tabs.addTab(wire_page, t("Wires and Cut List"))

        # -- Tab 4: Design Summary & Analytics ---------------------------------------
        self.analytics_panel = AnalyticsPanel(
            self._lookup,
            on_select_net=on_select_net or (lambda _net_id: None),
            on_status=self._on_status,
            parent=self,
        )
        self.tabs.addTab(self.analytics_panel, t("Design Summary"))
        self.tabs.currentChanged.connect(
            lambda idx: self.search.setVisible(self.tabs.widget(idx) in (bom_page, wire_page))
        )

        # The tab's own buttons and Close on one row: Close had a row to itself under them.
        self.button_rows = QStackedWidget()
        for page in (bom_actions, self.stock_panel.button_row, wire_actions, QWidget()):
            self.button_rows.addWidget(page)
        self.button_rows.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.tabs.currentChanged.connect(self.button_rows.setCurrentIndex)
        footer = QHBoxLayout()
        footer.setSpacing(theme.SPACE["sm"])
        footer.addWidget(self.button_rows, 1)
        self.btn_close = QPushButton(t("Close"))
        self.btn_close.setAutoDefault(False)
        self.btn_close.clicked.connect(self.close)
        footer.addWidget(self.btn_close)
        root.addLayout(footer)

    @staticmethod
    def _configure_table(table: QTableWidget) -> None:
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(32)
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def refresh(self, doc: PerfDocument, system: PerfDocument | None = None) -> None:
        """Rebuild both tables from ``doc`` while preserving active tab and search text.
        ``system`` is the whole document when ``doc`` is one board of several."""
        self._document = doc
        self._system = system
        lang = guide_language(language())
        guide = build_guide(doc, self._lookup, GuideOptions(language=lang, value_style=value_style()))
        stats = wiring_stats(doc, self._lookup)
        self._guide = guide

        cond_by_id = {
            c.id: c for c in doc.conductors if isinstance(c, WireConductor)
        }
        stats_by_id = {entry.conductor_id: entry for entry in stats.conductors}

        rows: list[_WireRow] = []
        for cut in guide.cut_list:
            cond = cond_by_id.get(cut.conductor_id)
            st = stats_by_id.get(cut.conductor_id)
            bends = st.bends if st is not None else (max(0, len(cond.path) - 2) if cond else 0)
            route = f"{format_hole(cut.from_hole, doc.board)} → {format_hole(cut.to_hole, doc.board)}"
            rows.append(
                _WireRow(
                    conductor_id=cut.conductor_id,
                    net_name=cut.net_name,
                    kind_label=_wire_kind_label(cond, cut.insulated),
                    route_label=route,
                    cut_mm=cut.cut_mm,
                    awg=cut.awg,
                    colour=cut.colour,
                    bends=bends,
                )
            )
        self._wire_rows = rows

        total_parts = sum(line.quantity for line in guide.bom)
        total_wires = len(rows)
        total_cut_mm = sum(r.cut_mm for r in rows)
        bent_count = sum(1 for r in rows if r.bends > 0)
        zigzag_count = sum(1 for r in rows if r.bends >= 2)

        parts_text = counted(total_parts, t("{count} part"), t("{count} parts"))
        wires_text = counted(total_wires, t("{count} wire"), t("{count} wires"))
        if bent_count == 0:
            bends_text = t("all straight")
        elif zigzag_count > 0:
            bends_text = t("{bent} bent ({zigzags} zigzag)").format(
                bent=bent_count, zigzags=zigzag_count
            )
        else:
            bends_text = t("{bent} L-bend").format(bent=bent_count)

        said = [parts_text]
        if len(guide.bom) < total_parts:
            said[0] += " (" + t("{count} different").format(count=len(guide.bom)) + ")"
        if total_wires:
            # What there is to cut, the turns down the holes and the stripped ends with it:
            # more than the board's own figure, which is the way the wires go.
            said.append(wires_text + ", " + t("{length} mm to cut").format(
                length=f"{total_cut_mm:.0f}"))
            said.append(bends_text)
        self._said = said

        self._populating = True
        try:
            self._populate_bom(guide, {
                c.ref: spellings(c.value, self._lookup(c.footprint_id), c.symbol)
                for c in doc.components
            })
            self._populate_wires(rows)
        finally:
            self._populating = False
        self._show_stock()

        self._apply_filters()
        self.btn_copy_bom.setEnabled(bool(guide.bom))
        self.btn_export_bom.setEnabled(bool(guide.bom))
        self.btn_copy_wires.setEnabled(bool(rows))
        self.btn_export_wires.setEnabled(bool(rows))
        self.btn_straighten_all.setEnabled(bent_count > 0)
        self._update_straighten_selected_button()
        self.analytics_panel.refresh(doc, system)

    def open_tab(self, tab: BomTab) -> None:
        self.tabs.setCurrentIndex(TABS.index(tab))

    def _show_stock(self) -> None:
        """Beside each part, whether it is in the drawer. The whole design is compared and not
        the board in front: a 10k given to the first board is not there for the second."""
        document = self._system or self._document
        if document is None:
            return
        report = compared(document, self._lookup, self.stock_panel.items)
        self._report = report
        self.stock_panel.show_report(report)
        table = self.bom_table
        where = by_reference(report) if report is not None else {}
        made_as = {part.ref: self._lookup(part.footprint_id) for part in document.components}
        table.setSortingEnabled(False)
        for row in range(table.rowCount()):
            first = table.item(row, 0)
            refs = first.data(Qt.ItemDataRole.UserRole) if first is not None else ()
            if report is None:
                table.setItem(row, _ON_HAND, QTableWidgetItem(""))
                continue
            package = made_as.get(refs[0]) if refs else None
            has = on_hand(refs, where, partial(as_written, footprint=package))
            cell = _NumericItem(has.said, float(has.missing))
            cell.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            cell.setForeground(QColor(theme.colour(has.role)))
            cell.setToolTip(has.why)
            table.setItem(row, _ON_HAND, cell)
        table.setSortingEnabled(True)
        table.setColumnHidden(_ON_HAND, report is None)
        missing = report.missing if report is not None else 0
        self.btn_copy_missing.setVisible(bool(missing))
        said = list(self._said)
        if report is not None:
            # The rest of the line is about the board in front.
            if document.boards:
                buy = t("{count} part to buy for all the boards"), t("{count} parts to buy for all the boards")
                have = t("every board's parts are on hand")
            else:
                buy = t("{count} part to buy"), t("{count} parts to buy")
                have = t("every part is on hand")
            said.append(counted(missing, *buy) if missing else have)
        self.summary_label.setText("  ·  ".join(said))

    def refresh_theme(self) -> None:
        self.analytics_panel.refresh_theme()
        if self._document is not None:
            self.refresh(self._document, self._system)

    def _populate_bom(self, guide: Guide, looked_for: Mapping[str, str]) -> None:
        table = self.bom_table
        table.setSortingEnabled(False)
        table.setRowCount(len(guide.bom))
        for row, line in enumerate(guide.bom):
            qty_item = _NumericItem(str(line.quantity), float(line.quantity))
            qty_item.setData(Qt.ItemDataRole.UserRole, line.ref_designators)
            qty_item.setData(_LOOKED_FOR, " ".join(looked_for.get(ref, "") for ref in line.ref_designators[:1]))
            table.setItem(row, 0, qty_item)
            table.setItem(row, 1, QTableWidgetItem(line.value or "—"))
            table.setItem(row, 2, QTableWidgetItem(line.footprint_name))
            table.setItem(row, 3, QTableWidgetItem(line.refs))
        table.setSortingEnabled(True)

    def _populate_wires(self, rows: list[_WireRow]) -> None:
        table = self.wire_table
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        colour_word = phrasebook(guide_language(language()))  # As the guide says it.
        warn_tint = QColor(235, 160, 40, 45)
        for row, item in enumerate(rows):
            net_item = QTableWidgetItem(item.net_name or "—")
            net_item.setData(Qt.ItemDataRole.UserRole, item.conductor_id)
            net_item.setData(Qt.ItemDataRole.UserRole + 1, item.bends)
            table.setItem(row, 0, net_item)
            table.setItem(row, 1, QTableWidgetItem(item.kind_label))
            table.setItem(row, 2, QTableWidgetItem(item.route_label))
            table.setItem(row, 3, _NumericItem(f"{item.cut_mm:.1f}", item.cut_mm))
            table.setItem(row, 4, _NumericItem(str(item.awg), float(item.awg)))
            colour_item = QTableWidgetItem(colour_word(item.colour))
            icon = _colour_swatch(item.colour)
            if not icon.isNull():
                colour_item.setIcon(icon)
            table.setItem(row, 5, colour_item)
            bends_item = _NumericItem(_bends_label(item.bends), float(item.bends))
            if item.bends >= 2:
                bends_item.setBackground(warn_tint)
            table.setItem(row, 6, bends_item)
        table.setSortingEnabled(True)

    @staticmethod
    def _row_text(table: QTableWidget, row: int, cols: int) -> str:
        parts: list[str] = []
        for col in range(cols):
            cell = table.item(row, col)
            if cell is not None:
                parts.append(cell.text())
        return " ".join(parts).casefold()

    def _apply_filters(self) -> None:
        needle = self.search.text().strip().casefold()
        for row in range(self.bom_table.rowCount()):
            if not needle:
                self.bom_table.setRowHidden(row, False)
                continue
            first = self.bom_table.item(row, 0)
            other = str(first.data(_LOOKED_FOR) or "").casefold() if first is not None else ""
            haystack = f"{self._row_text(self.bom_table, row, 5)} {other}"
            self.bom_table.setRowHidden(row, needle not in haystack)

        bent_only = self.bent_only.isChecked()
        for row in range(self.wire_table.rowCount()):
            item0 = self.wire_table.item(row, 0)
            bends = int(item0.data(Qt.ItemDataRole.UserRole + 1) or 0) if item0 else 0
            if bent_only and bends <= 0:
                self.wire_table.setRowHidden(row, True)
                continue
            if not needle:
                self.wire_table.setRowHidden(row, False)
                continue
            haystack = self._row_text(self.wire_table, row, 7)
            self.wire_table.setRowHidden(row, needle not in haystack)

    def _selected_wire_ids(self, *, bent_only: bool = False) -> tuple[ConductorId, ...]:
        ids: list[ConductorId] = []
        seen: set[int] = set()
        for item in self.wire_table.selectedItems():
            row = item.row()
            if row in seen or self.wire_table.isRowHidden(row):
                continue
            seen.add(row)
            first = self.wire_table.item(row, 0)
            if first is None:
                continue
            cid = first.data(Qt.ItemDataRole.UserRole)
            bends = int(first.data(Qt.ItemDataRole.UserRole + 1) or 0)
            if isinstance(cid, str) and (not bent_only or bends > 0):
                ids.append(cid)
        return tuple(ids)

    def _update_straighten_selected_button(self) -> None:
        self.btn_straighten_selected.setEnabled(bool(self._selected_wire_ids(bent_only=True)))

    def _on_bom_selected(self) -> None:
        if self._populating:
            return
        rows = {item.row() for item in self.bom_table.selectedItems()}
        if not rows:
            return
        row = min(rows)
        first = self.bom_table.item(row, 0)
        if first is None:
            return
        refs = first.data(Qt.ItemDataRole.UserRole)
        if isinstance(refs, tuple):
            self._on_select_refs(tuple(str(r) for r in refs))

    def _on_wire_selected(self) -> None:
        self._update_straighten_selected_button()
        if self._populating:
            return
        ids = self._selected_wire_ids()
        if ids:
            self._on_select_conductors(ids)

    def _on_straighten_selected(self) -> None:
        ids = self._selected_wire_ids(bent_only=True)
        if ids:
            self._on_straighten(ids)

    def _on_straighten_all(self) -> None:
        self._on_straighten(None)

    def _on_copy_bom(self) -> None:
        if self._guide is None:
            return
        QApplication.clipboard().setText(bom_to_csv(self._guide))
        self._on_status(t("Copied BOM CSV to clipboard."))

    def _on_copy_missing(self) -> None:
        if self._report is not None:
            QApplication.clipboard().setText(to_buy_csv(self._report.lines, self._lookup))
            self._on_status(t("Copied what to buy to the clipboard."))

    def _on_copy_wires(self) -> None:
        if self._guide is None:
            return
        QApplication.clipboard().setText(cut_list_to_csv(self._guide))
        self._on_status(t("Copied wire cut list CSV to clipboard."))

    def _on_export_bom(self) -> None:
        if self._guide is None:
            return
        self._on_export_csv("bom", bom_to_csv(self._guide))

    def _on_export_wires(self) -> None:
        if self._guide is None:
            return
        self._on_export_csv("wires", cut_list_to_csv(self._guide))


__all__ = ["TABS", "BomSummaryDialog", "BomTab"]
