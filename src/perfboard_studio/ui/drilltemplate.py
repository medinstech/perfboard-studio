"""The Case window: which holes to drill in the box a build goes in, and the page to drill by.

The case is drawn folded out flat, as it is on the page: a hole is dragged about on its side
or onto another, and what it has no room for is said below at once (``enclosure.fit``). The
window holds a case of its own until OK, which hands it over as one ``enclosure.set``.

Imports nothing of the main window, which opens it and dispatches what was chosen.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPageSize,
    QPainter,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio import enclosure as enc
from perfboard_studio.enclosure_export import (
    SIDE_WORDS,
    drill_template_svg,
    fits_a_page,
    folded_out,
    page_mm,
)
from perfboard_studio.model import CaseSide, CaseSize, Enclosure, PanelHole, PerfDocument
from perfboard_studio.phrasebook import GuideLanguage, phrasebook
from perfboard_studio.system import LARGEST_CASE_MM, PANEL_HOLE_RANGE_MM

from . import theme
from .export_schematic import svg_to_pdf
from .forms import Form
from .i18n import t
from .loadproblem import reason
from .numberbox import NumberBox
from .valuestyle import said as said_value

#: What a dragged hole keeps to, in millimetres.
SNAP_MM = 0.5
_MARGIN_PX = 14.0
#: The column of names beside the case: "Depth without the lid" on two lines at most.
_NAMES_PX = 104
#: What each size of a case of one's own may be: no walls thicker than the case.
_SIZE_RANGES: dict[str, tuple[float, float]] = {
    "length": (25.0, LARGEST_CASE_MM), "width": (25.0, LARGEST_CASE_MM), "depth": (12.0, 300.0), "wall": (0.5, 10.0),
}


class CaseView(QWidget):
    """The case folded out flat, its holes to be dragged."""

    picked = Signal(int)
    moved = Signal(int, object)

    def __init__(self, language: GuideLanguage, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(t("The case folded out flat"))
        self._language = language
        self._enclosure = Enclosure("1590b")
        self._fit = enc.Fit(())
        self._bodies: list[enc.PanelShape | None] = []
        self._names: list[str] = []
        self.selected = -1
        self._grab: QPointF | None = None

    def sizeHint(self) -> QSize:
        return QSize(560, 620)

    def minimumSizeHint(self) -> QSize:
        return QSize(320, 320)

    def show_case(
        self, enclosure: Enclosure, fit: enc.Fit, bodies: list[enc.PanelShape | None], names: list[str], selected: int
    ) -> None:
        self._enclosure, self._fit = enclosure, fit
        self._bodies, self._names = bodies, names
        self.selected = selected
        self.update()

    # -- where things are ---------------------------------------------------------------

    def _case(self) -> enc.Case | None:
        return enc.case_of(self._enclosure)

    def _face(self) -> tuple[float, float]:
        case = self._case()
        return enc.face_size(case, self._enclosure.turned) if case is not None else (60.0, 110.0)

    def _scale(self) -> float:
        case = self._case()
        deep = case.depth if case is not None else 30.0
        across, down = self._face()
        return max(0.1, min(
            (self.width() - 2 * _MARGIN_PX) / (across + 2 * deep), (self.height() - 2 * _MARGIN_PX) / (down + 2 * deep)
        ))

    def to_view(self, side: CaseSide, x: float, y: float) -> QPointF:
        u, v = folded_out(side, x, y, *self._face())
        scale = self._scale()
        return QPointF(self.width() / 2 + u * scale, self.height() / 2 + v * scale)

    def from_view(self, at: QPointF, near: CaseSide) -> tuple[CaseSide, float, float]:
        """The side under a point and where on it; off the sheet, the side it was on."""
        across, down = self._face()
        scale = self._scale()
        u, v = (at.x() - self.width() / 2) / scale, (at.y() - self.height() / 2) / scale
        side = near
        if abs(u) <= across / 2:
            side = "face" if abs(v) <= down / 2 else "top" if v < 0 else "bottom"
        elif abs(v) <= down / 2:
            side = "left" if u < 0 else "right"
        x, y = {
            "face": (u, v), "top": (u, -down / 2 - v), "bottom": (u, v - down / 2),
            "left": (v, -across / 2 - u), "right": (v, u - across / 2),
        }[side]
        return side, x, y

    def side_rect(self, side: CaseSide) -> QRectF:
        case = self._case()
        if case is None:
            return QRectF()
        along, deep = enc.panel_size(case, self._enclosure.turned, side)
        corners = ((-along / 2, -deep / 2), (along / 2, deep / 2)) if side == "face" else ((-along / 2, 0.0), (along / 2, deep))
        first, second = (self.to_view(side, *corner) for corner in corners)
        return QRectF(first, second).normalized()

    def hole_at(self, at: QPointF) -> int:
        """The hole under a point: the chosen one where two lie on each other, so that one
        dropped on another can be taken off it again. A small one's rim is the hole too."""
        scale = self._scale()
        best, nearest = -1, 0.0
        for index, hole in enumerate(self._enclosure.holes):
            apart = at - self.to_view(hole.side, hole.x, hole.y)
            distance = (apart.x() ** 2 + apart.y() ** 2) ** 0.5
            if distance <= max(hole.diameter / 2 * scale, 9.0):
                if index == self.selected:
                    return index
                if best < 0 or distance < nearest:
                    best, nearest = index, distance
        return best

    # -- the hand on it -----------------------------------------------------------------

    def _move(self, index: int, side: CaseSide, x: float, y: float) -> None:
        case = self._case()
        if case is None:
            return
        along, deep = enc.panel_size(case, self._enclosure.turned, side)
        x = min(max(round(x / SNAP_MM) * SNAP_MM, -along / 2), along / 2)
        low, high = (-deep / 2, deep / 2) if side == "face" else (0.0, deep)
        y = min(max(round(y / SNAP_MM) * SNAP_MM, low), high)
        hole = self._enclosure.holes[index]
        if (side, x, y) != (hole.side, hole.x, hole.y):
            self.moved.emit(index, replace(hole, side=side, x=x, y=y))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        index = self.hole_at(event.position())
        self.picked.emit(index)
        if index >= 0:
            hole = self._enclosure.holes[index]
            self._grab = self.to_view(hole.side, hole.x, hole.y) - event.position()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._grab is not None and 0 <= self.selected < len(self._enclosure.holes):
            near = self._enclosure.holes[self.selected].side
            self._move(self.selected, *self.from_view(event.position() + self._grab, near))
            return
        over = self.hole_at(event.position()) >= 0
        self.setCursor(Qt.CursorShape.SizeAllCursor if over else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._grab = None

    def keyPressEvent(self, event: QKeyEvent) -> None:
        steps = {
            Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1),
        }
        step = steps.get(Qt.Key(event.key()))
        if not 0 <= self.selected < len(self._enclosure.holes):
            super().keyPressEvent(event)
            return
        hole = self._enclosure.holes[self.selected]
        if event.key() == Qt.Key.Key_R:
            self.moved.emit(self.selected, replace(hole, turn=(hole.turn + 1) % 4))
        elif step is not None:
            far = SNAP_MM * (10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
            # As it looks on the sheet, whichever way the side is folded.
            dx, dy = step[0] * far, step[1] * far
            x, y = {
                "face": (dx, dy), "top": (dx, -dy), "bottom": (dx, dy), "left": (dy, -dx), "right": (dy, dx),
            }[hole.side]
            self._move(self.selected, hole.side, hole.x + x, hole.y + y)
        else:
            super().keyPressEvent(event)

    # -- the drawing --------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint(painter)
        painter.end()

    def _paint(self, painter: QPainter) -> None:
        case = self._case()
        if case is None:
            return
        text, soft = QColor(theme.colour("text")), QColor(theme.colour("tertiary"))
        accent, danger = QColor(theme.colour("accent")), QColor(theme.colour("danger"))
        say = phrasebook(self._language)
        scale = self._scale()
        small = QFont(self.font())
        small.setPointSizeF(max(7.0, small.pointSizeF() * 0.85))
        painter.setFont(small)
        turned = self._enclosure.turned
        faint = QColor(soft)
        faint.setAlpha(110)
        for side in enc.SIDES:
            box = self.side_rect(side)
            fill = QColor(soft)
            fill.setAlpha(30 if side == "face" else 14)
            painter.setPen(QPen(soft, 1.2))
            painter.setBrush(fill)
            painter.drawRect(box)
            painter.setPen(soft)
            # The face's own is between the screw posts in its corners.
            across = Qt.AlignmentFlag.AlignHCenter if side == "face" else Qt.AlignmentFlag.AlignLeft
            painter.drawText(box.adjusted(5, 3, -5, -3), Qt.AlignmentFlag.AlignBottom | across, say(SIDE_WORDS[side]))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(faint, 1.0, Qt.PenStyle.DashLine))
        for post in enc.posts_of(case, turned):
            painter.drawRect(QRectF(self.to_view("face", post.x0, post.y0), self.to_view("face", post.x1, post.y1)))
        # The boards against the lid, seen through the face.
        for room in (self._fit.boards or {}).values():
            box = QRectF(self.to_view("face", room.x0, room.y0), self.to_view("face", room.x1, room.y1))
            board = QColor(theme.colour("success"))
            board.setAlpha(46)
            painter.setBrush(board)
            painter.setPen(QPen(QColor(theme.colour("success")), 1.2, Qt.PenStyle.DashLine))
            painter.drawRect(box)
        wrong = {index for problem in self._fit.problems if problem.kind != "size" for index in problem.holes}
        for index, hole in enumerate(self._enclosure.holes):
            colour = danger if index in wrong else accent if index == self.selected else text
            middle = self.to_view(hole.side, hole.x, hole.y)
            shape = self._bodies[index] if index < len(self._bodies) else None
            under = hole.diameter / 2 * scale
            if shape is not None:
                left, top, right, bottom = (edge * scale for edge in enc.turned_body(shape, hole.turn))
                under = max(under, bottom)
                body = QColor(colour)
                body.setAlpha(34)
                painter.setBrush(body)
                painter.setPen(QPen(colour, 0.8, Qt.PenStyle.DotLine))
                painter.drawRect(QRectF(middle.x() + left, middle.y() + top, right - left, bottom - top))
            radius = hole.diameter / 2 * scale
            painter.setBrush(self.palette().window())
            painter.setPen(QPen(colour, 2.4 if index == self.selected else 1.6))
            painter.drawEllipse(middle, radius, radius)
            painter.setPen(QPen(colour, 1.0))
            painter.drawLine(middle - QPointF(radius + 3, 0), middle + QPointF(radius + 3, 0))
            painter.drawLine(middle - QPointF(0, radius + 3), middle + QPointF(0, radius + 3))
            if index < len(self._names):
                painter.drawText(
                    QRectF(middle.x() - 60, middle.y() + under + 2, 120, 18),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, self._names[index],
                )


class DrillTemplateDialog(QDialog):
    """Choose the case, put the holes where they go, print the page."""

    def __init__(
        self,
        doc: PerfDocument,
        lookup: enc.FootprintLookup,
        language: GuideLanguage,
        folder: Path | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("Case and Drill Template"))
        self._doc, self._lookup, self._language, self._folder = doc, lookup, language, folder
        self._parts = enc.panel_parts(doc, lookup)
        self._by_id = {one.part.id: one for one in self._parts}
        self._filling = False
        self.enclosure = self._without_the_gone(doc.enclosure) if doc.enclosure is not None else enc.arrange(doc, lookup)
        # Opened on the first hole, or the fields below stand grey with nothing said about why.
        self._selected = 0 if self.enclosure.holes else -1

        self.view = CaseView(language, self)
        self.case = QComboBox(self)
        for case in enc.CASES:
            self.case.addItem(
                f"{case.name}: {case.rim_length:g} × {case.rim_width:g} × {case.depth:g} mm", case.id,
            )
        self.case.addItem(t("My own size"), enc.CUSTOM)
        self.turned = QCheckBox(t("Long side across"), self)
        self.sizes = {name: self._number(*limits) for name, limits in _SIZE_RANGES.items()}
        self.own = QWidget(self)
        own = Form(_NAMES_PX)
        self.own.setLayout(own)
        for name, said in (("length", t("Length")), ("width", t("Width")), ("depth", t("Depth without the lid")),
                           ("wall", t("Wall thickness"))):
            own.addRow(said, self.sizes[name])

        self.parts = QListWidget(self)
        self.parts.setAccessibleName(t("Parts that get a hole"))
        self.parts.setToolTip(t("Tick a part to give it a hole in the case."))
        self.side = QComboBox(self)
        say = phrasebook(language)
        for side in enc.SIDES:
            self.side.addItem(say(SIDE_WORDS[side]), side)
        self.across, self.down = self._number(-500.0, 500.0), self._number(-500.0, 500.0)
        self.diameter = self._number(*PANEL_HOLE_RANGE_MM)
        self.turn = QPushButton(t("Turn the Part"), self)
        self.turn.setToolTip(t("Turns the part a quarter in its hole, so its lugs point another way (R)."))
        self.turn.setAutoDefault(False)
        self.hole = QWidget(self)
        place = Form(_NAMES_PX)
        self.hole.setLayout(place)
        place.addRow(t("On"), self.side)
        place.addRow(t("Across"), self.across)
        place.addRow(t("Down"), self.down)
        place.addRow(t("Hole diameter"), self.diameter)
        place.addRow("", self.turn)

        self.again = QPushButton(t("Lay Out Again"), self)
        self.again.setToolTip(t("Puts every ticked part's hole where it fits best in this case."))
        self.again.setAutoDefault(False)
        self.verdict = QLabel(self)
        self.verdict.setWordWrap(True)
        self.verdict.setTextFormat(Qt.TextFormat.PlainText)
        self.verdict.setMinimumHeight(self.fontMetrics().height() * 5)
        self.verdict.setAlignment(Qt.AlignmentFlag.AlignTop)

        side_panel = QVBoxLayout()
        side_panel.setContentsMargins(0, 0, 0, 0)
        side_panel.setSpacing(theme.SPACE["md"])
        form = Form(_NAMES_PX)
        form.addRow(t("Case"), self.case)
        form.addRow("", self.turned)
        side_panel.addLayout(form)
        side_panel.addWidget(self.own)
        side_panel.addSpacing(theme.SPACE["sm"])
        side_panel.addWidget(QLabel(f"<b>{t('Parts that get a hole')}</b>"))
        side_panel.addWidget(self.parts, 1)
        side_panel.addWidget(self.again)
        side_panel.addSpacing(theme.SPACE["sm"])
        side_panel.addWidget(self.hole)
        side_panel.addWidget(self.verdict)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=self
        )
        keep = buttons.button(QDialogButtonBox.StandardButton.Ok)
        keep.setText(t("Keep the Case"))
        theme.variant(keep, "primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("Cancel"))
        self.save = QPushButton(t("Save the Template…"), self)
        self.save.setToolTip(t("Saves a PDF at true size, to tape on the case and drill through."))
        self.save.setAutoDefault(False)
        buttons.addButton(self.save, QDialogButtonBox.ButtonRole.ActionRole)
        body = QHBoxLayout()
        body.setSpacing(theme.SPACE["lg"])
        body.addWidget(self.view, 1)
        holder = QWidget(self)
        holder.setLayout(side_panel)
        holder.setFixedWidth(max(300, self.fontMetrics().averageCharWidth() * 46))
        body.addWidget(holder)
        layout = QVBoxLayout(self)
        edge = theme.SPACE["lg"]
        layout.setContentsMargins(edge, edge, edge, edge)
        layout.setSpacing(edge)
        layout.addLayout(body, 1)
        layout.addWidget(buttons)

        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.save.clicked.connect(self._on_save_clicked)
        self.case.currentIndexChanged.connect(self._on_case)
        self.turned.toggled.connect(self._on_turned)
        for box in self.sizes.values():
            box.valueChanged.connect(self._on_size)
        self.again.clicked.connect(self._on_again)
        self.parts.itemChanged.connect(self._on_ticked)
        self.parts.currentRowChanged.connect(self._on_row)
        self.side.currentIndexChanged.connect(self._on_hole)
        for box in (self.across, self.down, self.diameter):
            box.valueChanged.connect(self._on_hole)
        self.turn.clicked.connect(self._on_turn)
        self.view.picked.connect(self._pick)
        self.view.moved.connect(self._on_moved)
        self.resize(960, 700)
        self._show()

    def _number(self, least: float, most: float) -> NumberBox:
        box = NumberBox(self)
        box.setRange(least, most)
        box.setDecimals(1)
        box.setSingleStep(0.5)
        box.setSuffix(" mm")
        return box

    def _without_the_gone(self, enclosure: Enclosure) -> Enclosure:
        """A hole whose part was deleted since is gone with it: OK would be refused."""
        return replace(enclosure, holes=tuple(hole for hole in enclosure.holes if not hole.part or hole.part in self._by_id))

    # -- what changes it ----------------------------------------------------------------

    def _set(self, enclosure: Enclosure) -> None:
        self.enclosure = enclosure
        self._show()

    def _left_out(self) -> list[str]:
        """The parts with no hole, but not the ones that never found room for one."""
        rows = (self.parts.item(row) for row in range(self.parts.count()))
        return [
            item.data(Qt.ItemDataRole.UserRole) for item in rows if item.checkState() != Qt.CheckState.Checked
        ]

    def _on_again(self) -> None:
        self._set(enc.arrange_in(self._doc, self._lookup, self.enclosure, self._left_out()))

    def _on_case(self) -> None:
        if self._filling:
            return
        chosen = self.case.currentData()
        out = self._left_out()
        if chosen == enc.CUSTOM:
            known = enc.case_of(self.enclosure) or enc.CASES[1]
            size = CaseSize(known.length, known.width, known.depth, known.face)
            # The holes stay where they are: it is the same case until a size is changed.
            self._set(replace(self.enclosure, case=enc.CUSTOM, size=size))
            return
        listed = next(case for case in enc.CASES if case.id == chosen)
        self._set(enc.arrange_in(
            self._doc, self._lookup, replace(self.enclosure, case=chosen, size=None, turned=listed.wide), out))

    def _on_turned(self, turned: bool) -> None:
        if not self._filling:
            self.enclosure = replace(self.enclosure, turned=turned)
            self._on_again()

    def _on_size(self) -> None:
        if not self._filling:
            size = CaseSize(*(self.sizes[name].value() for name in _SIZE_RANGES))
            self._set(replace(self.enclosure, size=size))

    def _on_ticked(self, item: QListWidgetItem) -> None:
        if self._filling:
            return
        part = item.data(Qt.ItemDataRole.UserRole)
        holes = self.enclosure.holes
        has = any(hole.part == part for hole in holes)
        wants = item.checkState() == Qt.CheckState.Checked
        if wants and not has:
            self._selected = len(holes)
            self._set(replace(self.enclosure, holes=(*holes, enc.hole_for(self._doc, self._lookup, self.enclosure, part))))
        elif has and not wants:
            self._selected = -1
            self._set(replace(self.enclosure, holes=tuple(hole for hole in holes if hole.part != part)))

    def _on_row(self, row: int) -> None:
        if self._filling or row < 0:
            return
        part = self.parts.item(row).data(Qt.ItemDataRole.UserRole)
        self._pick(next((i for i, hole in enumerate(self.enclosure.holes) if hole.part == part), -1))

    def _pick(self, index: int) -> None:
        self._selected = index
        self._show()

    def _on_moved(self, index: int, hole: PanelHole) -> None:
        holes = list(self.enclosure.holes)
        holes[index] = hole
        self._set(replace(self.enclosure, holes=tuple(holes)))

    def _on_hole(self) -> None:
        if self._filling or not 0 <= self._selected < len(self.enclosure.holes):
            return
        hole = self.enclosure.holes[self._selected]
        side: CaseSide = self.side.currentData()
        x, y = self.across.value(), self.down.value()
        if side != hole.side:
            # Another side has other middles: down from the face, or from the face's middle.
            case = enc.case_of(self.enclosure)
            x, y = 0.0, 0.0 if side == "face" or case is None else round(case.depth) / 2
        self._on_moved(self._selected, replace(hole, side=side, x=x, y=y, diameter=self.diameter.value()))

    def _on_turn(self) -> None:
        if 0 <= self._selected < len(self.enclosure.holes):
            hole = self.enclosure.holes[self._selected]
            self._on_moved(self._selected, replace(hole, turn=(hole.turn + 1) % 4))

    # -- showing it ---------------------------------------------------------------------

    def _show(self) -> None:
        enclosure = self.enclosure
        found = enc.fit(self._doc, self._lookup, enclosure)
        holes = enclosure.holes
        if not 0 <= self._selected < len(holes):
            self._selected = -1
        self._filling = True
        self.case.setCurrentIndex(self.case.findData(enclosure.case))
        self.turned.setChecked(enclosure.turned)
        self.own.setVisible(enclosure.size is not None)
        if enclosure.size is not None:
            for name, box in self.sizes.items():
                if box.value() != getattr(enclosure.size, name):
                    box.setValue(getattr(enclosure.size, name))
        having = {hole.part for hole in holes}
        if self.parts.count() != len(self._parts):
            self.parts.clear()
            for one in self._parts:
                spelt = said_value(one.part.value, self._lookup(one.part.footprint_id), one.part.symbol)
                item = QListWidgetItem(f"{one.part.ref}  {spelt}".strip(), self.parts)
                item.setData(Qt.ItemDataRole.UserRole, one.part.id)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        chosen = holes[self._selected].part if self._selected >= 0 else ""
        for row, one in enumerate(self._parts):
            self.parts.item(row).setCheckState(
                Qt.CheckState.Checked if one.part.id in having else Qt.CheckState.Unchecked
            )
            if one.part.id == chosen:
                self.parts.setCurrentRow(row)
        self.hole.setEnabled(self._selected >= 0)
        if self._selected >= 0:
            hole = holes[self._selected]
            self.side.setCurrentIndex(self.side.findData(hole.side))
            for box, value in ((self.across, hole.x), (self.down, hole.y), (self.diameter, hole.diameter)):
                box.setValue(value)
        self._filling = False
        standing = [self._by_id.get(hole.part) for hole in holes]
        bodies = [part.shape if part is not None else None for part in standing]
        names = [
            part.part.ref if part is not None else hole.label for part, hole in zip(standing, holes, strict=True)
        ]
        self.view.show_case(enclosure, found, bodies, names, self._selected)
        self.save.setEnabled(enc.case_of(enclosure) is not None)
        waiting = [one.part.ref for one in self._parts if one.part.id not in having]
        if not self._parts:
            self.verdict.setText(t(
                "No part of this circuit goes through a panel yet. Right-click a knob, a jack or a "
                "switch on the schematic and choose Mount on the Panel."
            ))
        elif found.problems:
            self.verdict.setText("\n".join(dict.fromkeys(problem.text(self._language) for problem in found.problems)))
        elif waiting:
            self.verdict.setText(
                t("Everything with a hole fits. Without one: {parts}").format(parts=", ".join(waiting)))
        else:
            self.verdict.setText(t("Everything fits, the board too."))
        bad = any(problem.kind != "size" for problem in found.problems)
        theme.tone(self.verdict, "danger" if bad else "warning" if found.problems else "secondary")

    # -- the page -----------------------------------------------------------------------

    def default_path(self) -> Path:
        called = re.sub(r'[\\/:*?"<>|\s]+', "-", self._doc.meta.name).strip("-.") or "board"
        name = f"{called}-drill-template.{'pdf' if fits_a_page(self.enclosure) else 'svg'}"
        return self._folder / name if self._folder is not None else Path(name)

    def _on_save_clicked(self) -> None:
        self.on_save()

    def on_save(self, path: Path | None = None) -> bool:
        # Larger than A3, a PDF would come out scaled down to its page: only the SVG is true.
        on_paper = fits_a_page(self.enclosure)
        if path is None:
            kinds = t("PDF or SVG (*.pdf *.svg)") if on_paper else t("SVG pictures (*.svg)")
            chosen, _selected = QFileDialog.getSaveFileName(
                self, t("Save the Template…"), str(self.default_path()), kinds
            )
            if not chosen:
                return False
            path = Path(chosen)
        if not on_paper and path.suffix.lower() != ".svg":
            path = path.with_name(path.name + ".svg")
        elif path.suffix.lower() not in (".pdf", ".svg"):
            path = path.with_name(path.name + ".pdf")
        svg = drill_template_svg(self._doc, self._lookup, enclosure=self.enclosure, language=self._language)
        try:
            if path.suffix.lower() == ".svg":
                path.write_text(svg, encoding="utf-8", newline="\n")
            else:
                a3 = max(page_mm(self.enclosure)) > 300
                svg_to_pdf(
                    svg, path, self._doc.meta.name, QPageSize.PageSizeId.A3 if a3 else QPageSize.PageSizeId.A4)
        except OSError as err:
            QMessageBox.critical(
                self, t("Could not save the template"),
                t("Could not write {path}: {reason}").format(path=path, reason=reason(err)),
            )
            return False
        return True
