"""The rows Properties and its dialogs are made of: one column of names, one of fields.

EVERY FIELD STARTS AT THE SAME PLACE. An editor is several ``QFormLayout``s one under the
other -- the part's own rows, its pin names, its note -- and each sizes its name column to
its own longest word, so a panel five rows tall began its fields at four different places.
``Form`` gives the names one width in all of them, and a name longer than that wraps rather
than pushing its field along.

ONE CHOICE OF A FEW IS ONE CONTROL (``segments``). A part's face was two check boxes, of
which only one could ever be ticked, over two more that could both be; and a rotation was
four words with a tint behind one of them. A row of answers inside one frame says there is
one answer.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QIcon, QPaintEvent
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QToolButton,
    QWidget,
)

from . import theme

#: The width of the column of names, in logical pixels: "Yükseklik" and "Reference" with
#: room after them, in the panel ``properties.PANEL_WIDTH`` opens at.
LABEL_WIDTH = 64

#: How tall one row is: a field, or a fact standing where a field would.
ROW_HEIGHT = 26


class Form(QFormLayout):
    """A form whose names are all ``names`` wide, quieter than what they name."""

    def __init__(self, names: int = LABEL_WIDTH) -> None:
        super().__init__()
        self._names = names
        self.setContentsMargins(0, 0, 0, 0)
        self.setHorizontalSpacing(theme.SPACE["md"])
        self.setVerticalSpacing(theme.SPACE["sm"])
        self.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        self.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

    def addRow(self, *args: Any) -> None:
        if len(args) == 2 and isinstance(args[0], str):
            super().addRow(row_label(args[0], self._names), args[1])
            return
        super().addRow(*args)


def row_label(text: str, width: int = LABEL_WIDTH) -> QLabel:
    """A row's name, in the column all of them share."""
    label = QLabel(text)
    label.setFixedWidth(width)
    label.setMinimumHeight(ROW_HEIGHT)
    label.setWordWrap(True)
    theme.tone(label, "secondary")
    return label


def segments() -> tuple[QFrame, QHBoxLayout]:
    """The frame a row of exclusive answers stands in, and the layout to put them in. Each
    answer is a checkable ``QToolButton`` made by ``segment``."""
    frame = QFrame()
    frame.setProperty("segments", True)
    frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    frame.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    row = QHBoxLayout(frame)
    row.setContentsMargins(1, 1, 1, 1)
    row.setSpacing(1)
    return frame, row


class _Segment(QToolButton):
    """One answer, which may be squeezed to its word. Qt keeps two spaces beside a tool button's
    words, and three answers' worth of them made Properties grow, and the board beside it move,
    when a net was picked in a wide font such as DejaVu Sans."""

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        font = self.font()
        font.setWeight(QFont.Weight.DemiBold)  # as the chosen one is drawn
        return QSize(min(hint.width(), QFontMetrics(font).horizontalAdvance(self.text()) + 2), hint.height())


def segment(text: str, tip: str = "", parent: QWidget | None = None) -> QToolButton:
    """One answer of a row of them: the theme marks the chosen one (``segment``)."""
    button = _Segment(parent)
    button.setText(text)
    if tip:
        button.setToolTip(tip)
    button.setCheckable(True)
    button.setProperty("segment", True)
    button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return button


def answers(use: QPushButton, cancel: QPushButton) -> QDialogButtonBox:
    """A dialog's two answers, in the order this computer's own dialogs have them.

    Placed by hand they stood the other way round from every question and every dialog
    that asks Qt for its buttons, so the same corner said "use it" in one window and
    "cancel" in the next. The buttons keep the ``clicked`` they were given."""
    box = QDialogButtonBox()
    box.addButton(use, QDialogButtonBox.ButtonRole.AcceptRole)
    box.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
    return box


class ActionButton(QToolButton):
    """A command as a button as wide as its row, its picture and words in the middle of it.

    A tool button lays its picture at its left edge however wide it is, so a stretched
    "Delete" was a bin in one corner of an empty box."""

    GAP = 6

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(hint.width(), max(hint.height(), ROW_HEIGHT + 2))

    def paintEvent(self, _event: QPaintEvent) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        icon, words = QIcon(option.icon), option.text
        option.icon = QIcon()
        option.text = ""
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
        size = 0 if icon.isNull() else self.iconSize().width() - 4
        gap = self.GAP if size and words else 0
        room = self.width() - 2 * theme.SPACE["md"] - size - gap
        said = self.fontMetrics().elidedText(words, Qt.TextElideMode.ElideRight, max(0, room))
        width = size + gap + self.fontMetrics().horizontalAdvance(said)
        left = (self.width() - width) // 2
        if size:
            mode = icon.Mode.Normal if self.isEnabled() else icon.Mode.Disabled
            icon.paint(
                painter, QRect(left, (self.height() - size) // 2, size, size),
                Qt.AlignmentFlag.AlignCenter, mode,
            )
        ink = self.palette().color(
            self.foregroundRole() if self.isEnabled() else self.palette().ColorRole.PlaceholderText
        )
        painter.setPen(ink)
        painter.drawText(
            QRect(left + size + gap, 0, self.width(), self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, said,
        )
        painter.end()
