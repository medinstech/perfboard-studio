"""Design Analytics & Health Summary panel (embedded in BOM & Wire Summary)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.analytics import BoardAnalytics, analytics_to_markdown, analyze_board
from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.guide import conductor_word
from perfboard_studio.model import NetId, PerfDocument
from perfboard_studio.phrasebook import guide_language

from . import theme
from .i18n import language, t


def _rule_row(*, last: bool = False) -> tuple[QFrame, QHBoxLayout]:
    frame = QFrame()
    frame.setObjectName("ruleRow")
    if last:
        frame.setProperty("last", True)
    layout = QHBoxLayout(frame)
    layout.setContentsMargins(0, 10, 0, 10)
    layout.setSpacing(16)
    return frame, layout


def _section_heading(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("sectionHeading")
    return lbl


class AnalyticsPanel(QWidget):
    """Calm Settings-style summary of board health, geometry, wiring, and electrical load."""

    def __init__(
        self,
        lookup: FootprintLookup,
        *,
        on_select_net: Callable[[NetId], None],
        on_status: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._lookup = lookup
        self._on_select_net = on_select_net
        self._on_status = on_status
        self._analytics: BoardAnalytics | None = None
        self._board_name = ""
        self._document: PerfDocument | None = None
        self._system: PerfDocument | None = None

        # The page scrolls, not its tables: at the dialog's own height the nets had room for
        # one row of a dozen, behind a bar of their own.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroller = QScrollArea()
        self.scroller.setWidgetResizable(True)
        self.scroller.setFrameShape(QFrame.Shape.NoFrame)
        self.scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        self.scroller.setWidget(page)
        outer.addWidget(self.scroller)
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 10, 10, 4)
        root.setSpacing(0)

        # Row 1: Design health
        r_health, h_lay = _rule_row()
        h_left = QVBoxLayout()
        h_left.setSpacing(2)
        h_title = QLabel(t("Design health"))
        h_title.setObjectName("sectionHeading")
        h_left.addWidget(h_title)
        self.health_status_label = QLabel()
        h_left.addWidget(self.health_status_label)
        h_lay.addLayout(h_left, 1)
        self.health_label = QLabel()
        self.health_label.setObjectName("dialogHeading")
        self.health_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        h_lay.addWidget(self.health_label)
        root.addWidget(r_health)

        # Row 2: Board
        r_board, b_lay = _rule_row()
        b_left = QVBoxLayout()
        b_left.setSpacing(2)
        b_title = QLabel(t("Board"))
        b_title.setObjectName("sectionHeading")
        b_left.addWidget(b_title)
        self.size_label = QLabel()
        theme.tone(self.size_label, "secondary")
        b_left.addWidget(self.size_label)
        b_lay.addLayout(b_left, 1)
        self.height_label = QLabel()
        self.height_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        b_lay.addWidget(self.height_label)
        root.addWidget(r_board)

        # Row 3: Checks
        r_checks, c_lay = _rule_row()
        c_left = QVBoxLayout()
        c_left.setSpacing(2)
        c_title = QLabel(t("Checks"))
        c_title.setObjectName("sectionHeading")
        c_left.addWidget(c_title)
        self.checks_label = QLabel()
        self.checks_label.setTextFormat(Qt.TextFormat.RichText)
        self.checks_label.setWordWrap(True)
        c_left.addWidget(self.checks_label)
        c_lay.addLayout(c_left, 1)
        root.addWidget(r_checks)

        # Row 4: Wiring
        r_wire, w_lay = _rule_row()
        w_left = QVBoxLayout()
        w_left.setSpacing(2)
        w_title = QLabel(t("Wiring"))
        w_title.setObjectName("sectionHeading")
        w_left.addWidget(w_title)
        self.wiring_label = QLabel()
        theme.tone(self.wiring_label, "secondary")
        w_left.addWidget(self.wiring_label)
        w_lay.addLayout(w_left, 1)
        self.wiring_total_label = QLabel()
        self.wiring_total_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        w_lay.addWidget(self.wiring_total_label)
        root.addWidget(r_wire)

        # Row 5: Hole utilization (slim 6 px bar)
        r_util = QFrame()
        r_util.setObjectName("ruleRow")
        r_util.setProperty("last", True)
        u_lay = QVBoxLayout(r_util)
        u_lay.setContentsMargins(0, 10, 0, 12)
        u_lay.setSpacing(6)
        u_top = QHBoxLayout()
        u_title = QLabel(t("Hole utilization"))
        u_title.setObjectName("sectionHeading")
        u_top.addWidget(u_title)
        u_top.addSpacing(10)
        self.util_label = QLabel()
        theme.tone(self.util_label, "secondary")
        u_top.addWidget(self.util_label)
        u_top.addStretch(1)
        self.util_pct_label = QLabel()
        u_top.addWidget(self.util_pct_label)
        u_lay.addLayout(u_top)

        self.util_bar = QProgressBar()
        self.util_bar.setRange(0, 100)
        self.util_bar.setTextVisible(False)
        self.util_bar.setProperty("slim", True)
        u_lay.addWidget(self.util_bar)
        root.addWidget(r_util)

        root.addSpacing(12)

        # Conductor breakdown
        bd_hdr = QHBoxLayout()
        bd_hdr.addWidget(_section_heading(t("Conductor breakdown")))
        bd_hdr.addStretch(1)
        self.btn_copy_md = QPushButton(t("Copy Markdown Summary"))
        self.btn_copy_md.setProperty("compact", True)
        self.btn_copy_md.setAutoDefault(False)
        self.btn_copy_md.clicked.connect(self._copy_markdown)
        bd_hdr.addWidget(self.btn_copy_md)
        root.addLayout(bd_hdr)
        root.addSpacing(6)

        self.breakdown_table = QTableWidget(0, 3)
        self.breakdown_table.setHorizontalHeaderLabels(
            [t("Type"), t("Count"), t("Total Length (mm)")]
        )
        self._configure_table(self.breakdown_table)
        bh = self.breakdown_table.horizontalHeader()
        bh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        bh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        bh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        bh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self.breakdown_table)

        root.addSpacing(14)

        # Net electrical estimate
        root.addWidget(_section_heading(t("Net electrical estimate")))
        root.addSpacing(6)
        self.elec_table = QTableWidget(0, 7)
        self.elec_table.setHorizontalHeaderLabels(
            [
                t("Net"),
                t("Current (A)"),
                t("R (mΩ)"),
                t("Drop (mV)"),
                t("Loss (mW)"),
                t("Min AWG"),
                t("Status"),
            ]
        )
        self._configure_table(self.elec_table)
        eh = self.elec_table.horizontalHeader()
        eh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        eh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 7):
            eh.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.elec_table.itemSelectionChanged.connect(self._on_net_selected)
        root.addWidget(self.elec_table)

        self.elec_empty_label = QLabel(
            t(
                "Set a net's current (A) in Properties to see resistance, "
                "voltage drop, and minimum AWG estimates."
            )
        )
        self.elec_empty_label.setWordWrap(True)
        theme.tone(self.elec_empty_label, "tertiary")
        root.addWidget(self.elec_empty_label)
        root.addStretch(1)

    @staticmethod
    def _configure_table(table: QTableWidget) -> None:
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(30)
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    @staticmethod
    def _fit_height(table: QTableWidget) -> None:
        """Every row on show: the page is what scrolls."""
        header = max(30, table.horizontalHeader().sizeHint().height())
        table.setFixedHeight(header + max(1, table.rowCount()) * 31 + 14)

    def refresh_theme(self) -> None:
        if self._document is not None:
            self.refresh(self._document, self._system)

    def refresh(self, doc: PerfDocument, system: PerfDocument | None = None) -> None:
        """``doc`` is the board in front; ``system`` the whole document it is a board of."""
        self._document = doc
        self._system = system
        self._board_name = doc.meta.name or "Board"
        analytics = analyze_board(doc, self._lookup, system=system)
        self._analytics = analytics

        score = analytics.health_score
        if score >= 85:
            tone_key: Literal["success", "warning", "danger"] = "success"
            status_text = t("Healthy")
        elif score >= 60:
            tone_key = "warning"
            status_text = t("Needs attention")
        else:
            tone_key = "danger"
            status_text = t("Action needed")

        self.health_label.setText(f"{score} / 100")
        theme.tone(self.health_label, tone_key)
        self.health_status_label.setText(status_text)
        theme.tone(self.health_status_label, tone_key)

        self.size_label.setText(
            f"{analytics.board_size_mm[0]:.1f} × {analytics.board_size_mm[1]:.1f} mm · "
            + t("{placed} placed, {unplaced} unplaced").format(
                placed=analytics.placed_parts,
                unplaced=analytics.unplaced_parts,
            )
        )
        if analytics.height_limit_mm is not None:
            height_txt = t("Max height: {h:.1f} / {limit:.1f} mm").format(
                h=analytics.max_height_mm, limit=analytics.height_limit_mm
            )
        else:
            height_txt = t("Max height: {h:.1f} mm").format(h=analytics.max_height_mm)
        if analytics.tallest_ref:
            height_txt += f" ({analytics.tallest_ref})"
        self.height_label.setText(height_txt)
        theme.tone(self.height_label, "danger" if analytics.height_exceeded else "secondary")

        def _count_span(value: int, word: str, tone: Literal["danger", "warning"]) -> str:
            text = f"{value} {word}"
            return theme.ink(text, tone) if value > 0 else text

        drc_txt = (
            "DRC: "
            + _count_span(analytics.drc_errors, t("errors"), "danger")
            + ", "
            + _count_span(analytics.drc_warnings, t("warnings"), "warning")
        )
        lvs_txt = (
            "LVS: "
            + _count_span(analytics.lvs_opens, t("opens"), "danger")
            + ", "
            + _count_span(analytics.lvs_shorts, t("shorts"), "danger")
        )
        erc_txt = (
            "ERC: "
            + _count_span(analytics.erc_errors, t("errors"), "danger")
            + ", "
            + _count_span(analytics.erc_warnings, t("warnings"), "warning")
        )
        self.checks_label.setText(f"{drc_txt}  ·  {lvs_txt}  ·  {erc_txt}")

        total_mm = analytics.total_solder_mm + analytics.total_wire_mm
        self.wiring_total_label.setText(f"{total_mm:.1f} mm")
        theme.tone(self.wiring_total_label, "secondary")
        self.wiring_label.setText(
            t("Solder {s:.1f} mm · Wire {w:.1f} mm · Max stack {st}").format(
                s=analytics.total_solder_mm,
                w=analytics.total_wire_mm,
                st=analytics.max_wire_stack,
            )
        )

        self.util_label.setText(
            t("{used} / {total} holes").format(
                used=analytics.occupied_holes, total=analytics.usable_holes
            )
        )
        util_token: Literal["success", "warning", "danger"] = (
            "danger"
            if analytics.utilization_pct > 85.0
            else ("warning" if analytics.utilization_pct >= 70.0 else "success")
        )
        self.util_pct_label.setText(f"{analytics.utilization_pct:.1f}%")
        theme.tone(self.util_pct_label, util_token)
        self.util_bar.setValue(min(100, round(analytics.utilization_pct)))
        self.util_bar.setProperty("status", util_token)
        theme.restyle(self.util_bar)

        lang = guide_language(language())
        row_count = len(analytics.breakdown)
        self.breakdown_table.setRowCount(row_count)
        for row_idx, item in enumerate(analytics.breakdown):
            self.breakdown_table.setItem(
                row_idx, 0, QTableWidgetItem(conductor_word(item.kind, lang))
            )
            c_item = QTableWidgetItem(str(item.count))
            c_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.breakdown_table.setItem(row_idx, 1, c_item)
            l_item = QTableWidgetItem(f"{item.total_length_mm:.1f}")
            l_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.breakdown_table.setItem(row_idx, 2, l_item)
        self._fit_height(self.breakdown_table)
        for col in (1, 2):
            hdr_item = self.breakdown_table.horizontalHeaderItem(col)
            if hdr_item is not None:
                hdr_item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )

        has_elec = bool(analytics.electrical_rows)
        self.elec_table.setVisible(has_elec)
        self.elec_empty_label.setVisible(not has_elec)
        self.elec_table.setRowCount(len(analytics.electrical_rows))
        self._fit_height(self.elec_table)
        for row_idx, net in enumerate(analytics.electrical_rows):
            name_item = QTableWidgetItem(net.net_name)
            name_item.setData(Qt.ItemDataRole.UserRole, net.net_id)
            self.elec_table.setItem(row_idx, 0, name_item)
            vals = (
                f"{net.current_a:.2f}" if net.current_a is not None else "—",
                f"{net.resistance_mohm:.2f}",
                f"{net.voltage_drop_mv:.2f}" if net.current_a is not None else "—",
                f"{net.power_loss_mw:.2f}" if net.current_a is not None else "—",
                f"AWG {net.min_awg}" if net.min_awg is not None else "—",
                t("Over limit") if net.over_capacity else t("OK"),
            )
            for col_idx, text in enumerate(vals, start=1):
                cell = QTableWidgetItem(text)
                if col_idx < 6:
                    cell.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if col_idx == 6:
                    cell.setForeground(
                        QColor(
                            theme.ACTIVE.danger if net.over_capacity else theme.ACTIVE.success
                        )
                    )
                self.elec_table.setItem(row_idx, col_idx, cell)

    def _on_net_selected(self) -> None:
        items = self.elec_table.selectedItems()
        if not items:
            return
        net_id = items[0].data(Qt.ItemDataRole.UserRole)
        if isinstance(net_id, str) and net_id:
            self._on_select_net(net_id)

    def _copy_markdown(self) -> None:
        if self._analytics is None:
            return
        md = analytics_to_markdown(self._analytics, self._board_name)
        QApplication.clipboard().setText(md)
        self._on_status(t("Copied design summary as Markdown."))
