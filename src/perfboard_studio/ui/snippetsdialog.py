"""Reusable circuit blocks (snippets) browser with native schematic preview and editing."""

from __future__ import annotations

import math
from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, QSettings, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.footprints import standard_footprints
from perfboard_studio.snippets import (
    BUILTIN_SNIPPETS,
    SNIPPET_CATEGORY_ORDER,
    CircuitSnippet,
    snippet_from_json,
    snippet_to_json,
)

from . import theme
from .i18n import t
from .partnames import footprint_label

USER_SNIPPETS_KEY = "snippets/user"
_ROLE_SNIPPET = Qt.ItemDataRole.UserRole


def _package_display_name(footprint_id: str) -> str:
    fp = standard_footprints().get(footprint_id)
    if fp is not None:
        return footprint_label(fp.name)
    return footprint_label(footprint_id)


def load_user_snippets(settings: QSettings) -> list[CircuitSnippet]:
    stored = settings.value(USER_SNIPPETS_KEY, [])
    if isinstance(stored, str):
        raw_list = [stored]
    elif isinstance(stored, (list, tuple)):
        raw_list = [str(item) for item in stored]
    else:
        raw_list = []
    out: list[CircuitSnippet] = []
    for text in raw_list:
        try:
            out.append(snippet_from_json(text))
        except (ValueError, KeyError, TypeError):
            continue
    return out


def store_user_snippets(settings: QSettings, snippets: list[CircuitSnippet]) -> None:
    if snippets:
        settings.setValue(USER_SNIPPETS_KEY, [snippet_to_json(s) for s in snippets])
    else:
        settings.remove(USER_SNIPPETS_KEY)


def block_name(snippet: CircuitSnippet) -> str:
    """The block's name: a built-in one's in the window's language, and one somebody saved
    as they typed it."""
    return snippet.name if snippet.user else t(snippet.name)


def block_summary(snippet: CircuitSnippet) -> str:
    return snippet.summary if snippet.user or not snippet.summary else t(snippet.summary)


def category_label(category: str) -> str:
    return {
        "power": t("Power"),
        "driver": t("Drivers"),
        "timing": t("Timing"),
        "interface": t("Interface"),
        "input": t("Input"),
        "indicator": t("Indicators"),
        "custom": t("Saved Blocks"),
    }.get(category, category)


class _SnippetItemDelegate(QStyledItemDelegate):
    """Quiet Settings-style two-line row: plain title and muted metadata."""

    def sizeHint(self, option: QStyleOptionViewItem, index: object) -> QSize:
        return QSize(0, 50)

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: object
    ) -> None:
        snippet = index.data(_ROLE_SNIPPET)  # type: ignore[attr-defined]
        if not isinstance(snippet, CircuitSnippet):
            super().paint(painter, option, index)  # type: ignore[arg-type]
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tok = theme.ACTIVE
        rect = QRectF(option.rect).adjusted(2.0, 1.0, -2.0, -1.0)

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            painter.setBrush(QColor(tok.accent_subtle))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 6.0, 6.0)
        elif hovered:
            painter.setBrush(QColor(tok.bg_hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 6.0, 6.0)

        title_x = rect.left() + 10.0
        avail_w = int(max(40.0, rect.right() - title_x - 10.0))
        title_font = QFont(option.font)
        title_font.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Normal)
        painter.setFont(title_font)
        painter.setPen(QColor(tok.text if selected else tok.text_secondary))
        title_elided = painter.fontMetrics().elidedText(
            block_name(snippet), Qt.TextElideMode.ElideRight, avail_w
        )
        painter.drawText(
            QRectF(title_x, rect.top() + 6.0, avail_w, 20.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            title_elided,
        )

        meta_font = QFont(option.font)
        meta_font.setPointSizeF(max(7.5, meta_font.pointSizeF() - 1.0))
        painter.setFont(meta_font)
        painter.setPen(QColor(tok.text_tertiary))
        saved_prefix = f"{t('Saved')} · " if snippet.user else ""
        meta = f"{saved_prefix}{category_label(snippet.category)} · " + t(
            "{parts} parts · {nets} nets"
        ).format(parts=len(snippet.parts), nets=len(snippet.nets))
        meta_elided = painter.fontMetrics().elidedText(
            meta, Qt.TextElideMode.ElideRight, avail_w
        )
        painter.drawText(
            QRectF(title_x, rect.top() + 26.0, avail_w, 17.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            meta_elided,
        )
        painter.restore()


class SnippetPreviewWidget(QWidget):
    """Native schematic-paper mini-preview matching ``viewsch.py`` line weights and ink."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._snippet: CircuitSnippet | None = None
        self.setMinimumHeight(192)
        self.setMaximumHeight(225)

    def set_snippet(self, snippet: CircuitSnippet | None) -> None:
        self._snippet = snippet
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tok = theme.ACTIVE
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        painter.setBrush(QColor(tok.sheet_paper))
        painter.setPen(QPen(QColor(tok.border), 1.0))
        painter.drawRoundedRect(rect, 6.0, 6.0)

        clip = QPainterPath()
        clip.addRoundedRect(rect.adjusted(1.0, 1.0, -1.0, -1.0), 5.0, 5.0)
        painter.save()
        painter.setClipPath(clip)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tok.sheet_grid_major))
        step = 16
        for gx in range(int(rect.left()) + 12, int(rect.right()), step):
            for gy in range(int(rect.top()) + 12, int(rect.bottom()), step):
                painter.drawEllipse(QPointF(gx, gy), 0.75, 0.75)

        snippet = self._snippet
        if snippet is None or not snippet.parts:
            painter.restore()
            painter.setPen(QColor(tok.text_tertiary))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, t("No preview"))
            painter.end()
            return

        parts = snippet.parts
        n = len(parts)
        power_nets = [net for net in snippet.nets if net.net_class == "power"]
        gnd_nets = [net for net in snippet.nets if net.net_class == "ground"]
        sig_nets = [net for net in snippet.nets if net.net_class not in ("power", "ground")]

        top_rail_y = rect.top() + (22.0 + max(0, len(power_nets) - 1) * 14.0 if power_nets else 14.0)
        bot_rail_y = rect.bottom() - (26.0 if gnd_nets else 14.0)

        sig_lanes = max(1, min(4, len(sig_nets)))
        sig_band_h = 9.5 * sig_lanes + 8.0 if sig_nets else 0.0

        if n <= 4:
            rows, cols = 1, n
        else:
            rows, cols = 2, math.ceil(n / 2)

        body_top = top_rail_y + 18.0
        body_bot = bot_rail_y - 14.0 - sig_band_h
        if body_bot - body_top < 46.0:
            body_bot = bot_rail_y - 18.0
            sig_band_h = 0.0

        pad_x = 28.0
        usable_w = max(100.0, rect.width() - 2 * pad_x)
        cell_w = usable_w / max(1, cols)
        cell_h = (body_bot - body_top) / rows
        box_w = min(92.0, max(56.0, cell_w * 0.62))
        box_h = min(46.0, max(34.0, cell_h * 0.66))

        power_pins = {node for net in power_nets for node in net.nodes}
        gnd_pins = {node for net in gnd_nets for node in net.nodes}
        pins_by_ref: dict[str, list[str]] = {p.local_ref: [] for p in parts}
        for net in snippet.nets:
            for ref, pin in net.nodes:
                bucket = pins_by_ref.get(ref)
                if bucket is not None and pin not in bucket:
                    bucket.append(pin)

        boxes: dict[str, QRectF] = {}
        pin_pos: dict[tuple[str, str], QPointF] = {}
        pin_edge: dict[tuple[str, str], tuple[QPointF, str]] = {}
        stub = 7.0

        for idx, part in enumerate(parts):
            r, c = divmod(idx, cols)
            row_count = min(cols, n - r * cols)
            row_offset = (cols - row_count) * cell_w / 2.0
            cx = rect.left() + pad_x + row_offset + (c + 0.5) * cell_w
            cy = body_top + (r + 0.5) * cell_h
            box = QRectF(cx - box_w / 2.0, cy - box_h / 2.0, box_w, box_h)
            boxes[part.local_ref] = box

            pnums = sorted(
                pins_by_ref[part.local_ref],
                key=lambda s: (int(s) if s.isdigit() else 999999, s),
            )
            p_top = [p for p in pnums if (part.local_ref, p) in power_pins]
            p_bot = [p for p in pnums if (part.local_ref, p) in gnd_pins and p not in p_top]
            p_sig = [p for p in pnums if p not in p_top and p not in p_bot]
            half = (len(p_sig) + 1) // 2
            p_left = p_sig[:half]
            p_right = p_sig[half:]

            for k, pin in enumerate(p_top):
                px = box.left() + box.width() * ((k + 1) / (len(p_top) + 1))
                pin_edge[(part.local_ref, pin)] = (QPointF(px, box.top()), "top")
                pin_pos[(part.local_ref, pin)] = QPointF(px, box.top() - stub)
            for k, pin in enumerate(p_bot):
                px = box.left() + box.width() * ((k + 1) / (len(p_bot) + 1))
                pin_edge[(part.local_ref, pin)] = (QPointF(px, box.bottom()), "bot")
                pin_pos[(part.local_ref, pin)] = QPointF(px, box.bottom() + stub)
            for k, pin in enumerate(p_left):
                py = box.top() + box.height() * ((k + 1) / (len(p_left) + 1))
                pin_edge[(part.local_ref, pin)] = (QPointF(box.left(), py), "left")
                pin_pos[(part.local_ref, pin)] = QPointF(box.left() - stub, py)
            for k, pin in enumerate(p_right):
                py = box.top() + box.height() * ((k + 1) / (len(p_right) + 1))
                pin_edge[(part.local_ref, pin)] = (QPointF(box.right(), py), "right")
                pin_pos[(part.local_ref, pin)] = QPointF(box.right() + stub, py)

        pwr_color = QColor(theme.NET_COLOURS["power"])
        gnd_color = QColor(theme.NET_COLOURS["ground"])
        sig_color = QColor(theme.NET_COLOURS["signal"])

        label_font = QFont(painter.font())
        label_font.setPointSizeF(max(7.0, label_font.pointSizeF() - 1.5))
        label_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(label_font)

        # Plain-text power rails (no filled pill spam)
        placed_labels: list[QRectF] = []
        for p_idx, net in enumerate(power_nets):
            pts = [pin_pos[node] for node in net.nodes if node in pin_pos]
            if not pts:
                continue
            rail_y = top_rail_y - p_idx * 13.0
            xs = [p.x() for p in pts]
            min_x, max_x = min(xs), max(xs)
            if max_x - min_x < 24.0:
                mid = (min_x + max_x) / 2.0
                min_x, max_x = mid - 12.0, mid + 12.0
            painter.setPen(QPen(pwr_color, 1.35))
            painter.drawLine(QPointF(min_x, rail_y), QPointF(max_x, rail_y))
            for pt in pts:
                painter.drawLine(pt, QPointF(pt.x(), rail_y))
                painter.setBrush(pwr_color)
                painter.drawEllipse(QPointF(pt.x(), rail_y), 1.9, 1.9)
            tw = painter.fontMetrics().horizontalAdvance(net.name) + 6.0
            cand_x = (min_x + max_x) / 2.0 - tw / 2.0 if p_idx > 0 else min_x
            px = max(rect.left() + 8.0, min(rect.right() - tw - 8.0, cand_x))
            lbl_rect = QRectF(px, rail_y - 14.0, tw, 13.0)
            for prev in placed_labels:
                if lbl_rect.intersects(prev.adjusted(-6, -2, 6, 2)):
                    lbl_rect.moveLeft(min(rect.right() - tw - 8.0, prev.right() + 8.0))
            placed_labels.append(lbl_rect)
            painter.setPen(pwr_color)
            painter.drawText(lbl_rect, Qt.AlignmentFlag.AlignCenter, net.name)

        # Ground rail with subtle earth symbol
        for g_idx, net in enumerate(gnd_nets):
            pts = [pin_pos[node] for node in net.nodes if node in pin_pos]
            if not pts:
                continue
            rail_y = bot_rail_y - g_idx * 6.0
            xs = [p.x() for p in pts]
            min_x, max_x = min(xs), max(xs)
            painter.setPen(QPen(gnd_color, 1.35))
            if max_x - min_x > 2.0:
                painter.drawLine(QPointF(min_x, rail_y), QPointF(max_x, rail_y))
            for pt in pts:
                painter.drawLine(pt, QPointF(pt.x(), rail_y))
                painter.setBrush(gnd_color)
                painter.drawEllipse(QPointF(pt.x(), rail_y), 1.9, 1.9)
            gnd_x = (min_x + max_x) / 2.0
            painter.drawLine(QPointF(gnd_x, rail_y), QPointF(gnd_x, rail_y + 5.0))
            painter.drawLine(QPointF(gnd_x - 7.0, rail_y + 5.0), QPointF(gnd_x + 7.0, rail_y + 5.0))
            painter.drawLine(QPointF(gnd_x - 4.5, rail_y + 8.5), QPointF(gnd_x + 4.5, rail_y + 8.5))
            painter.drawLine(QPointF(gnd_x - 2.0, rail_y + 12.0), QPointF(gnd_x + 2.0, rail_y + 12.0))
            painter.drawText(
                QRectF(gnd_x + 10.0, rail_y + 1.0, 44.0, 13.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                net.name,
            )

        # Signal nets in clean horizontal channels
        channel_base = body_bot + 6.0
        for s_idx, net in enumerate(sig_nets):
            pts = [pin_pos[node] for node in net.nodes if node in pin_pos]
            if not pts:
                continue
            painter.setPen(QPen(sig_color, 1.25))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if len(pts) >= 2:
                chan_y = channel_base + (s_idx % max(1, sig_lanes)) * 9.5
                min_x = min(p.x() for p in pts)
                max_x = max(p.x() for p in pts)
                painter.drawLine(QPointF(min_x, chan_y), QPointF(max_x, chan_y))
                for pt in pts:
                    painter.drawLine(pt, QPointF(pt.x(), chan_y))
                    painter.setBrush(sig_color)
                    painter.drawEllipse(QPointF(pt.x(), chan_y), 1.8, 1.8)
            else:
                p0 = pts[0]
                is_left = any(
                    node in pin_edge and pin_edge[node][1] == "left"
                    for node in net.nodes
                    if node in pin_pos and pin_pos[node] == p0
                )
                ext_x = p0.x() - 10.0 if is_left else p0.x() + 10.0
                painter.drawLine(p0, QPointF(ext_x, p0.y()))
                tw = painter.fontMetrics().horizontalAdvance(net.name) + 6.0
                lbl_x = ext_x - tw if is_left else ext_x + 2.0
                painter.drawText(
                    QRectF(lbl_x, p0.y() - 7.0, tw, 13.0),
                    Qt.AlignmentFlag.AlignCenter,
                    net.name,
                )

        # Component bodies matching viewsch.py ink
        ref_font = QFont(painter.font())
        ref_font.setWeight(QFont.Weight.DemiBold)
        ref_font.setPointSizeF(max(8.5, ref_font.pointSizeF() + 0.5))
        val_font = QFont(painter.font())
        val_font.setWeight(QFont.Weight.Normal)
        val_font.setPointSizeF(max(7.5, val_font.pointSizeF() - 0.5))

        for part in parts:
            box = boxes[part.local_ref]
            painter.setPen(QPen(QColor(tok.sheet_ink_dim), 1.15))
            for pin in pins_by_ref[part.local_ref]:
                edge_pt, _side = pin_edge[(part.local_ref, pin)]
                tip = pin_pos[(part.local_ref, pin)]
                painter.drawLine(edge_pt, tip)

            painter.setBrush(QColor(tok.sheet_body))
            painter.setPen(QPen(QColor(tok.sheet_ink), 1.15))
            painter.drawRoundedRect(box, 3.0, 3.0)

            painter.setPen(QColor(tok.sheet_ink))
            painter.setFont(ref_font)
            painter.drawText(
                QRectF(box.left() + 4, box.top() + 4, box.width() - 8, box.height() * 0.48),
                Qt.AlignmentFlag.AlignCenter,
                part.local_ref,
            )
            painter.setPen(QColor(tok.sheet_ink_dim))
            painter.setFont(val_font)
            val_text = painter.fontMetrics().elidedText(
                part.value, Qt.TextElideMode.ElideRight, int(box.width() - 10)
            )
            painter.drawText(
                QRectF(box.left() + 4, box.center().y() - 1, box.width() - 8, box.height() * 0.44),
                Qt.AlignmentFlag.AlignCenter,
                val_text,
            )

        painter.restore()
        painter.end()


class SnippetsDialog(QDialog):
    """Browse built-in and user-saved circuit blocks in the window's Settings layout."""

    def __init__(
        self,
        parent: QWidget | None,
        user_snippets: list[CircuitSnippet],
        *,
        on_delete_user: None | object = None,
    ) -> None:
        super().__init__(parent)
        self._user_snippets = list(user_snippets)
        self._chosen: CircuitSnippet | None = None
        self._deleted_ids: list[str] = []
        self._modified_user = False
        del on_delete_user

        self.setWindowTitle(t("Circuit Blocks"))
        self.resize(880, 620)

        body = QHBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # Left sidebar matching SettingsDialog
        sidebar = QFrame()
        sidebar.setObjectName("dialogSidebar")
        sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sidebar.setFixedWidth(256)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(12, 16, 12, 12)
        side_lay.setSpacing(8)

        side_title = QLabel(t("Circuit Blocks"))
        side_title.setObjectName("sectionHeading")
        side_lay.addWidget(side_title)

        self.search = QLineEdit()
        self.search.setPlaceholderText(t("Filter circuit blocks…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _text: self._populate_list())
        side_lay.addWidget(self.search)

        self.category_combo = QComboBox()
        self.category_combo.addItem(t("All categories"), "")
        for cat in SNIPPET_CATEGORY_ORDER:
            self.category_combo.addItem(category_label(cat), cat)
        self.category_combo.currentIndexChanged.connect(lambda _i: self._populate_list())
        side_lay.addWidget(self.category_combo)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName("snippetList")
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setItemDelegate(_SnippetItemDelegate(self.list_widget))
        self.list_widget.currentItemChanged.connect(self._on_current_changed)
        self.list_widget.itemDoubleClicked.connect(lambda _item: self._accept_current())
        side_lay.addWidget(self.list_widget, 1)
        body.addWidget(sidebar)

        # Right open pane directly on bg_surface
        preview = QWidget()
        preview_layout = QVBoxLayout(preview)
        preview_layout.setContentsMargins(24, 20, 24, 16)
        preview_layout.setSpacing(8)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        self.title_label = QLabel()
        self.title_label.setObjectName("dialogHeading")
        self.title_label.setWordWrap(True)
        title_row.addWidget(self.title_label)
        self.category_pill = QLabel()
        self.category_pill.setObjectName("quietChip")
        title_row.addWidget(self.category_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        preview_layout.addLayout(title_row)

        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        theme.tone(self.summary_label, "secondary")
        preview_layout.addWidget(self.summary_label)

        self.tags_label = QLabel()
        self.tags_label.setWordWrap(True)
        theme.tone(self.tags_label, "tertiary")
        preview_layout.addWidget(self.tags_label)

        preview_layout.addSpacing(4)
        self.preview_widget = SnippetPreviewWidget()
        preview_layout.addWidget(self.preview_widget)

        preview_layout.addSpacing(8)
        parts_hdr = QLabel(t("Parts"))
        parts_hdr.setObjectName("sectionHeading")
        preview_layout.addWidget(parts_hdr)

        self.parts_table = QTableWidget(0, 3)
        self.parts_table.setHorizontalHeaderLabels([t("Ref"), t("Value"), t("Package")])
        self.parts_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.parts_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.parts_table.setShowGrid(False)
        self.parts_table.setAlternatingRowColors(True)
        self.parts_table.verticalHeader().hide()
        self.parts_table.verticalHeader().setDefaultSectionSize(29)
        hdr = self.parts_table.horizontalHeader()
        hdr.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        preview_layout.addWidget(self.parts_table)

        self.nets_label = QLabel()
        self.nets_label.setWordWrap(True)
        theme.tone(self.nets_label, "secondary")
        preview_layout.addWidget(self.nets_label)
        preview_layout.addStretch(1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.btn_edit = QPushButton(t("Edit Block…"))
        self.btn_edit.setAutoDefault(False)
        self.btn_edit.setEnabled(False)
        self.btn_edit.clicked.connect(self._edit_current)
        footer.addWidget(self.btn_edit)

        self.btn_delete = QPushButton(t("Delete Block"))
        self.btn_delete.setAutoDefault(False)
        self.btn_delete.setEnabled(False)
        self.btn_delete.clicked.connect(self._delete_current)
        footer.addWidget(self.btn_delete)
        footer.addStretch(1)

        self.btn_cancel = QPushButton(t("Cancel"))
        self.btn_cancel.setAutoDefault(False)
        self.btn_cancel.clicked.connect(self.reject)
        footer.addWidget(self.btn_cancel)

        self.btn_insert = QPushButton(t("Insert Block"))
        theme.variant(self.btn_insert, "primary")
        self.btn_insert.setDefault(True)
        self.btn_insert.clicked.connect(self._accept_current)
        footer.addWidget(self.btn_insert)
        preview_layout.addLayout(footer)

        body.addWidget(preview, 1)
        self._populate_list()

    def chosen(self) -> CircuitSnippet | None:
        return self._chosen

    def user_snippets(self) -> list[CircuitSnippet]:
        return list(self._user_snippets)

    def deleted_ids(self) -> list[str]:
        return list(self._deleted_ids)

    def user_snippets_modified(self) -> bool:
        return self._modified_user or bool(self._deleted_ids)

    def _all_snippets(self) -> list[CircuitSnippet]:
        return [*self._user_snippets, *BUILTIN_SNIPPETS]

    def _populate_list(self, select_id: str | None = None) -> None:
        needle = self.search.text().strip().casefold()
        cat = str(self.category_combo.currentData() or "")
        self.list_widget.clear()
        select_row = 0
        for snippet in self._all_snippets():
            if cat and snippet.category != cat:
                continue
            if needle:
                haystack = " ".join(
                    (
                        snippet.name,
                        snippet.summary,
                        block_name(snippet),
                        block_summary(snippet),
                        snippet.category,
                        category_label(snippet.category),
                        " ".join(snippet.tags),
                    )
                ).casefold()
                if needle not in haystack:
                    continue
            name, summary = block_name(snippet), block_summary(snippet)
            item = QListWidgetItem(name)
            item.setToolTip(f"{name}\n{summary}" if summary else name)
            item.setData(_ROLE_SNIPPET, snippet)
            self.list_widget.addItem(item)
            if select_id and snippet.id == select_id:
                select_row = self.list_widget.count() - 1
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(select_row)
        else:
            self._on_current_changed(None, None)

    def _current_snippet(self) -> CircuitSnippet | None:
        item = self.list_widget.currentItem()
        if item is None:
            return None
        data = item.data(_ROLE_SNIPPET)
        return data if isinstance(data, CircuitSnippet) else None

    def _on_current_changed(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None
    ) -> None:
        snippet = current.data(_ROLE_SNIPPET) if current is not None else None
        if not isinstance(snippet, CircuitSnippet):
            self.title_label.setText("")
            self.category_pill.hide()
            self.summary_label.setText(t("No circuit block matches this filter."))
            self.tags_label.setText("")
            self.tags_label.hide()
            self.preview_widget.set_snippet(None)
            self.parts_table.setRowCount(0)
            self.parts_table.setFixedHeight(40)
            self.nets_label.setText("")
            self.btn_insert.setEnabled(False)
            self.btn_edit.setEnabled(False)
            self.btn_delete.setEnabled(False)
            return

        self.title_label.setText(block_name(snippet))
        self.category_pill.setText(category_label(snippet.category))
        self.category_pill.show()
        self.summary_label.setText(block_summary(snippet) or category_label(snippet.category))
        if snippet.tags:
            self.tags_label.setText(t("Tags: {tags}").format(tags=", ".join(snippet.tags)))
            self.tags_label.show()
        else:
            self.tags_label.setText("")
            self.tags_label.hide()

        self.preview_widget.set_snippet(snippet)
        row_count = len(snippet.parts)
        self.parts_table.setRowCount(row_count)
        for row, part in enumerate(snippet.parts):
            ref_it = QTableWidgetItem(part.local_ref)
            self.parts_table.setItem(row, 0, ref_it)
            self.parts_table.setItem(row, 1, QTableWidgetItem(part.value))
            self.parts_table.setItem(
                row, 2, QTableWidgetItem(_package_display_name(part.footprint_id))
            )
        hdr_h = max(28, self.parts_table.horizontalHeader().sizeHint().height())
        self.parts_table.setFixedHeight(min(176, hdr_h + max(1, row_count) * 29 + 10))

        nets_text = "  ·  ".join(
            f"{net.name}: {', '.join(f'{r}.{p}' for r, p in net.nodes)}"
            for net in snippet.nets
        )
        self.nets_label.setText(f"{t('Nets')}: {nets_text}" if nets_text else "")
        self.btn_insert.setEnabled(True)
        self.btn_edit.setEnabled(snippet.user)
        self.btn_delete.setEnabled(snippet.user)
        theme.variant(self.btn_delete, "danger" if snippet.user else None)

    def _edit_current(self) -> None:
        snippet = self._current_snippet()
        if snippet is None or not snippet.user:
            return
        dlg = SaveSnippetDialog(len(snippet.parts), self, editing=snippet)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        updated = replace(
            snippet,
            name=dlg.block_name(),
            summary=dlg.block_summary(),
            category=dlg.block_category(),
            tags=dlg.block_tags(),
        )
        self._user_snippets = [
            updated if s.id == snippet.id else s for s in self._user_snippets
        ]
        self._modified_user = True
        self._populate_list(select_id=updated.id)

    def _delete_current(self) -> None:
        snippet = self._current_snippet()
        if snippet is None or not snippet.user:
            return
        self._user_snippets = [s for s in self._user_snippets if s.id != snippet.id]
        self._deleted_ids.append(snippet.id)
        self._modified_user = True
        self._populate_list()

    def _accept_current(self) -> None:
        snippet = self._current_snippet()
        if snippet is None:
            return
        self._chosen = snippet
        self.accept()


class SaveSnippetDialog(QDialog):
    """Create a new saved circuit block or edit metadata of an existing user block."""

    def __init__(
        self,
        part_count: int,
        parent: QWidget | None = None,
        *,
        editing: CircuitSnippet | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            t("Edit Circuit Block") if editing is not None else t("Save as Circuit Block")
        )
        self.resize(440, 250)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        form = QFormLayout()
        form.setSpacing(10)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(t("e.g. 5V Relay Stage"))
        self.category_combo = QComboBox()
        for cat in SNIPPET_CATEGORY_ORDER:
            self.category_combo.addItem(category_label(cat), cat)
        default_cat = editing.category if editing is not None else "custom"
        cat_idx = self.category_combo.findData(default_cat)
        if cat_idx >= 0:
            self.category_combo.setCurrentIndex(cat_idx)

        self.summary_edit = QLineEdit()
        self.summary_edit.setPlaceholderText(t("Short note about what this block does…"))
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText(t("Comma-separated tags (e.g. 5v, relay, driver)"))

        if editing is not None:
            self.name_edit.setText(editing.name)
            self.summary_edit.setText(editing.summary)
            self.tags_edit.setText(", ".join(editing.tags))

        form.addRow(t("Block name"), self.name_edit)
        form.addRow(t("Category"), self.category_combo)
        form.addRow(t("Description"), self.summary_edit)
        form.addRow(t("Tags"), self.tags_edit)
        layout.addLayout(form)

        info_text = (
            t("Updates metadata for this saved block ({count} parts).").format(count=part_count)
            if editing is not None
            else t("Saves {count} selected parts and their shared nets.").format(count=part_count)
        )
        info = QLabel(info_text)
        theme.tone(info, "secondary")
        layout.addWidget(info)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _validate(self) -> None:
        if not self.name_edit.text().strip():
            self.name_edit.setFocus()
            return
        self.accept()

    def block_name(self) -> str:
        return self.name_edit.text().strip()

    def block_summary(self) -> str:
        return self.summary_edit.text().strip()

    def block_category(self) -> str:
        return str(self.category_combo.currentData() or "custom")

    def block_tags(self) -> tuple[str, ...]:
        raw = self.tags_edit.text().split(",")
        return tuple(dict.fromkeys(tag.strip().lower() for tag in raw if tag.strip()))
