"""Modeless Undo/Redo History timeline dialog."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from . import icons, theme
from .engine_text import say
from .i18n import t

_ROLE_DEPTH = Qt.ItemDataRole.UserRole
_ROLE_IS_CURRENT = Qt.ItemDataRole.UserRole + 1
_ROLE_IS_REDO = Qt.ItemDataRole.UserRole + 2
_ROLE_LABEL = Qt.ItemDataRole.UserRole + 3


class _TimelineDelegate(QStyledItemDelegate):
    """Quiet vertical history rail with subtle current-row highlight."""

    def sizeHint(self, option: QStyleOptionViewItem, index: object) -> QSize:
        return QSize(0, 34)

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: object
    ) -> None:
        label = str(index.data(_ROLE_LABEL) or "")  # type: ignore[attr-defined]
        depth = index.data(_ROLE_DEPTH)  # type: ignore[attr-defined]
        is_current = bool(index.data(_ROLE_IS_CURRENT))  # type: ignore[attr-defined]
        is_redo = bool(index.data(_ROLE_IS_REDO))  # type: ignore[attr-defined]

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tok = theme.ACTIVE
        rect = QRectF(option.rect).adjusted(2.0, 1.0, -2.0, -1.0)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if is_current:
            painter.setBrush(QColor(tok.accent_subtle))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 6.0, 6.0)
        elif hovered:
            painter.setBrush(QColor(tok.bg_hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 6.0, 6.0)

        rail_x = rect.left() + 14.0
        mid_y = rect.center().y()
        painter.setPen(QPen(QColor(tok.border_strong), 1.0))
        painter.drawLine(QPointF(rail_x, option.rect.top()), QPointF(rail_x, option.rect.bottom()))

        if is_current:
            painter.setBrush(QColor(tok.accent))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(rail_x, mid_y), 4.0, 4.0)
        elif is_redo:
            painter.setBrush(QColor(tok.bg_surface))
            painter.setPen(QPen(QColor(tok.text_tertiary), 1.25))
            painter.drawEllipse(QPointF(rail_x, mid_y), 3.2, 3.2)
        else:
            painter.setBrush(QColor(tok.text_tertiary))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(rail_x, mid_y), 3.0, 3.0)

        text_x = rail_x + 14.0
        if isinstance(depth, int):
            num_font = QFont(option.font)
            num_font.setPointSizeF(max(7.5, num_font.pointSizeF() - 1.0))
            painter.setFont(num_font)
            painter.setPen(QColor(tok.accent_text if is_current else tok.text_tertiary))
            painter.drawText(
                QRectF(text_x, rect.top(), 26.0, rect.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                f"#{depth}",
            )
            text_x += 28.0

        desc_font = QFont(option.font)
        desc_font.setWeight(QFont.Weight.DemiBold if is_current else QFont.Weight.Normal)
        painter.setFont(desc_font)
        painter.setPen(QColor(tok.text_tertiary if is_redo else tok.text))
        avail_w = int(max(40.0, rect.right() - text_x - 10.0))
        elided = painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, avail_w)
        painter.drawText(
            QRectF(text_x, rect.top(), avail_w, rect.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided,
        )
        painter.restore()


class HistoryDialog(QDialog):
    """Visual command history allowing one-click jump to any undo/redo state."""

    def __init__(
        self,
        parent: QWidget | None,
        *,
        on_jump_to: Callable[[int], None],
    ) -> None:
        super().__init__(parent)
        self._on_jump_to = on_jump_to
        self._undo_labels: tuple[str, ...] = ()
        self._redo_labels: tuple[str, ...] = ()

        self.setWindowTitle(t("History"))
        self.resize(420, 500)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        heading = QLabel(t("History"))
        heading.setObjectName("dialogHeading")
        title_box.addWidget(heading)
        self.count_label = QLabel()
        theme.tone(self.count_label, "secondary")
        title_box.addWidget(self.count_label)
        top.addLayout(title_box, 1)

        self.btn_undo = QPushButton(t("Undo"))
        self.btn_undo.setIcon(icons.icon("undo"))
        self.btn_undo.setProperty("compact", True)
        self.btn_undo.setAutoDefault(False)
        self.btn_undo.setDefault(False)
        self.btn_undo.clicked.connect(self._step_back)
        top.addWidget(self.btn_undo, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_redo = QPushButton(t("Redo"))
        self.btn_redo.setIcon(icons.icon("redo"))
        self.btn_redo.setProperty("compact", True)
        self.btn_redo.setAutoDefault(False)
        self.btn_redo.setDefault(False)
        self.btn_redo.clicked.connect(self._step_forward)
        top.addWidget(self.btn_redo, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)

        self.search = QLineEdit()
        self.search.setPlaceholderText(t("Filter history…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._populate)
        root.addWidget(self.search)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName("historyList")
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setItemDelegate(_TimelineDelegate(self.list_widget))
        self.list_widget.itemClicked.connect(self._on_item_activated)
        self.list_widget.itemActivated.connect(self._on_item_activated)
        root.addWidget(self.list_widget, 1)

        footer = QHBoxLayout()
        hint = QLabel(t("Click any step to jump directly to that state."))
        theme.tone(hint, "tertiary")
        footer.addWidget(hint, 1)
        btn_close = QPushButton(t("Close"))
        btn_close.setAutoDefault(False)
        btn_close.setDefault(False)
        btn_close.clicked.connect(self.close)
        footer.addWidget(btn_close)
        root.addLayout(footer)

    def refresh_theme(self) -> None:
        self._populate()

    def refresh(self, undo_labels: Sequence[str], redo_labels: Sequence[str]) -> None:
        self._undo_labels = tuple(undo_labels)
        self._redo_labels = tuple(redo_labels)
        self._populate()

    def _step_back(self) -> None:
        if self._undo_labels:
            self._on_jump_to(len(self._undo_labels) - 1)

    def _step_forward(self) -> None:
        if self._redo_labels:
            self._on_jump_to(len(self._undo_labels) + 1)

    def _populate(self) -> None:
        needle = self.search.text().strip().casefold()
        current_depth = len(self._undo_labels)
        redo_chrono = list(reversed(self._redo_labels))
        total_steps = current_depth + len(redo_chrono)

        self.btn_undo.setEnabled(current_depth > 0)
        self.btn_redo.setEnabled(len(redo_chrono) > 0)
        self.count_label.setText(
            t("Step {current} of {total}").format(current=current_depth, total=total_steps)
        )

        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        current_item: QListWidgetItem | None = None

        def _add_row(depth: int, label: str, *, is_current: bool, is_redo: bool) -> None:
            nonlocal current_item
            if needle and needle not in label.casefold():
                return
            item = QListWidgetItem(label)
            item.setData(_ROLE_DEPTH, depth)
            item.setData(_ROLE_IS_CURRENT, is_current)
            item.setData(_ROLE_IS_REDO, is_redo)
            item.setData(_ROLE_LABEL, label)
            delta = depth - current_depth
            if delta == 0:
                item.setToolTip(t("Current state"))
            elif delta == -1:
                item.setToolTip(t("Click to undo 1 step"))
            elif delta < -1:
                item.setToolTip(t("Click to undo {count} steps").format(count=-delta))
            elif delta == 1:
                item.setToolTip(t("Click to redo 1 step"))
            else:
                item.setToolTip(t("Click to redo {count} steps").format(count=delta))
            if is_current:
                current_item = item
            self.list_widget.addItem(item)
            if is_current:
                self.list_widget.setCurrentItem(item)

        _add_row(0, t("Initial state"), is_current=(current_depth == 0), is_redo=False)
        for idx, desc in enumerate(self._undo_labels, start=1):
            _add_row(idx, say(desc), is_current=(idx == current_depth), is_redo=False)
        for offset, desc in enumerate(redo_chrono, start=1):
            _add_row(current_depth + offset, say(desc), is_current=False, is_redo=True)

        if current_item is not None:
            self.list_widget.scrollToItem(
                current_item, QListWidget.ScrollHint.PositionAtCenter
            )
        self.list_widget.blockSignals(False)

    def _on_item_activated(self, item: QListWidgetItem) -> None:
        depth = item.data(_ROLE_DEPTH)
        if isinstance(depth, int):
            self._on_jump_to(depth)
