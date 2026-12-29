"""Reusable circuit blocks (snippets) browser with native schematic preview and editing."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, QSettings, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPen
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
    QStyleOptionGraphicsItem,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.catalog import catalog_part
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    InsertSnippetPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.jobs import find_job
from perfboard_studio.model import DocumentMeta, Net, NetNode, Point2, SchematicPart
from perfboard_studio.schematic import SchematicDrawing, Symbol, Wire, build_schematic
from perfboard_studio.snippets import (
    BUILTIN_SNIPPETS,
    SNIPPET_CATEGORY_ORDER,
    CircuitSnippet,
    block_found,
    block_rank,
    called_and_made_of,
    snippet_from_json,
    snippet_to_json,
)

from . import theme, viewsch
from .forms import answers
from .i18n import counted, language, t
from .partnames import footprint_label
from .scenetext import draw_flag_label
from .valuestyle import said

USER_SNIPPETS_KEY = "snippets/user"
_ROLE_SNIPPET = Qt.ItemDataRole.UserRole


def _package_display_name(footprint_id: str) -> str:
    fp = footprint_lookup()(footprint_id)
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


def _runs_at_once(steps: Sequence[tuple[str, InsertSnippetPayload]]) -> bool:
    """Whether a circuit has a program of its own once a controller is in it (``jobs``)."""
    if not steps:
        return False
    empty = create_empty_document(DocumentMeta(name="", created="", modified=""))
    bus = CommandBus(empty, create_standard_registry(), CommandContext(create_document_id_generator(empty)))
    if not bus.dispatch("snippet.insert", steps[0][1]).ok:
        return False
    return any(find_job(bus.document, report) for report in detect_mcus(bus.document, footprint_lookup()))


def category_label(category: str) -> str:
    return {
        "light": t("Light"),
        "motor": t("Motors"),
        "measuring": t("Measurement"),
        "house": t("Around the House"),
        "display": t("Display and Sound"),
        "guitar": t("Guitar Pedals"),
        "power": t("Power"),
        "piece": t("Building Blocks"),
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
        name, made_of = called_and_made_of(block_name(snippet))
        title_font = QFont(option.font)
        title_font.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Normal)
        painter.setFont(title_font)
        painter.setPen(QColor(tok.text if selected else tok.text_secondary))
        title_elided = painter.fontMetrics().elidedText(
            name, Qt.TextElideMode.ElideRight, avail_w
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
        meta = f"{saved_prefix}{made_of or category_label(snippet.category)} · " + counted(
            len(snippet.parts), t("{count} part"), t("{count} parts"))
        meta_elided = painter.fontMetrics().elidedText(
            meta, Qt.TextElideMode.ElideRight, avail_w
        )
        painter.drawText(
            QRectF(title_x, rect.top() + 26.0, avail_w, 17.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            meta_elided,
        )
        painter.restore()


def block_sheet(snippet: CircuitSnippet) -> SchematicDrawing | None:
    """The block on a sheet of its own, laid out as the window lays out any circuit, under
    the block's own references -- the ones the table beside it lists. None for a block with
    no part."""
    if not snippet.parts:
        return None
    empty = create_empty_document(DocumentMeta(name=snippet.name, created="", modified=""))
    circuit = replace(
        empty,
        parts=tuple(
            SchematicPart(
                id=part.local_ref,
                ref=part.local_ref,
                footprint_id=part.footprint_id,
                value=part.value,
                pin_names=part.pin_names,
                pin_roles=part.pin_roles,
                symbol=part.symbol,
            )
            for part in snippet.parts
        ),
        nets=tuple(
            Net(
                id=f"net-{number}",
                name=net.name,
                net_class=net.net_class,
                nodes=tuple(NetNode(component_ref=ref, pin=pin) for ref, pin in net.nodes),
            )
            for number, net in enumerate(snippet.nets)
        ),
    )
    return build_schematic(circuit, footprint_lookup())


def block_ends(drawing: SchematicDrawing) -> list[Wire]:
    """The stubs of the nets with one pin in the block: what it is wired in by. The sheet
    leaves them unnamed, because there a lone pin is joined to nothing; in a block they are
    its inputs and outputs, and their names are how it is used."""
    pins = Counter(wire.net_id for wire in drawing.wires)
    pins.update(rail.net_id for rail in drawing.rails)
    inside = {point for symbol in drawing.symbols for point in _pin_ends(symbol)}
    return [
        wire for wire in drawing.wires
        if pins[wire.net_id] == 1 and wire.path[0] in inside and wire.path[-1] not in inside
    ]


def _pin_ends(symbol: Symbol) -> list[Point2]:
    return [Point2(x=symbol.at.x + pin.at.x, y=symbol.at.y + pin.at.y) for pin in symbol.pins]


class SnippetPreviewWidget(QWidget):
    """The block's circuit, painted by the sheet's own item on the sheet's own paper: what
    Insert Block puts on the sheet is what is seen before it. It used to be a drawing of its
    own, every part a box of one size, where a diode and a regulator looked the same."""

    #: The most a small block is blown up, in pixels to a sheet millimetre: past this two
    #: resistors fill the panel and read as a different drawing from the sheet's.
    MAX_SCALE = 6.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._drawing: SchematicDrawing | None = None
        self.setMinimumHeight(230)
        self.setMaximumHeight(300)

    def set_snippet(self, snippet: CircuitSnippet | None) -> None:
        self._drawing = block_sheet(snippet) if snippet is not None else None
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tok = theme.ACTIVE
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(tok.sheet_paper))
        painter.setPen(QPen(QColor(tok.border), 1.0))
        painter.drawRoundedRect(rect, 6.0, 6.0)
        drawing = self._drawing
        if drawing is None:
            painter.setPen(QColor(tok.text_tertiary))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, t("No preview"))
            painter.end()
            return
        # Room beside the sheet for the names of the ends, which run out from its edge.
        ends = block_ends(drawing)
        names = 2 * 48.0 if ends else 0.0
        scale = min(
            (rect.width() - names) / drawing.width,
            rect.height() / drawing.height,
            self.MAX_SCALE,
        )
        painter.translate(
            rect.center().x() - drawing.width * scale / 2,
            rect.center().y() - drawing.height * scale / 2,
        )
        painter.scale(scale, scale)
        viewsch.SheetItem(drawing).paint(painter, QStyleOptionGraphicsItem(), None)
        beside, across = Qt.AlignmentFlag.AlignVCenter, Qt.AlignmentFlag.AlignHCenter
        for wire in ends:
            start, end = wire.path[-2], wire.path[-1]
            # ``draw_label``'s own words: AlignRight puts the text right of its point.
            if end.x != start.x:
                side = Qt.AlignmentFlag.AlignRight if end.x > start.x else Qt.AlignmentFlag.AlignLeft
                alignment, offset = side | beside, QPointF(4 if end.x > start.x else -4, 0)
            else:
                side = Qt.AlignmentFlag.AlignBottom if end.y > start.y else Qt.AlignmentFlag.AlignTop
                alignment, offset = side | across, QPointF(0, 2 if end.y > start.y else -2)
            # On a flag, as the sheet names a net: a wire of the block may pass behind it.
            draw_flag_label(
                painter,
                QPointF(end.x + offset.x() / scale, end.y + offset.y() / scale),
                wire.net_name, viewsch.NET_PX, alignment,
                colour=QColor(theme.NET_COLOURS[wire.net_class]), fill=QColor(tok.sheet_body),
            )
        painter.end()


class SnippetsDialog(QDialog):
    """Browse built-in and user-saved circuit blocks in the window's Settings layout."""

    def __init__(
        self,
        parent: QWidget | None,
        user_snippets: list[CircuitSnippet],
        *,
        on_delete_user: None | object = None,
        controllers: Callable[[CircuitSnippet], Sequence[tuple[str, InsertSnippetPayload]]] | None = None,
        starting: bool = False,
    ) -> None:
        """``controllers`` answers which controllers a block can come with, each with the step
        that adds both (``readycircuit.with_each_controller``). ``starting`` a circuit from one,
        the ones that then do something by themselves come first, and bring a controller."""
        super().__init__(parent)
        self._controllers = controllers
        self._starting = starting
        #: What each block was answered with, which the document behind the window does not change.
        self._offers: dict[CircuitSnippet, tuple[tuple[str, InsertSnippetPayload], ...]] = {}
        self._ranks: dict[CircuitSnippet, int] = {}
        self._user_snippets = list(user_snippets)
        self._chosen: CircuitSnippet | None = None
        self._deleted_ids: list[str] = []
        self._modified_user = False
        del on_delete_user

        self.setWindowTitle(t("Ready Circuits") if starting else t("Circuit Blocks"))
        self.resize(900, 700)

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

        side_title = QLabel(t("Ready Circuits") if starting else t("Circuit Blocks"))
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
        # All the row the pill leaves: a wrapped label asks for a narrow, tall box, and
        # "7805 5V Linear Regulator" broke in two beside an empty half of the page.
        title_row.addWidget(self.title_label, 1)
        self.category_pill = QLabel()
        self.category_pill.setObjectName("quietChip")
        title_row.addWidget(self.category_pill, 0, Qt.AlignmentFlag.AlignVCenter)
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

        self.controller_row = QWidget()
        with_row = QHBoxLayout(self.controller_row)
        with_row.setContentsMargins(0, 0, 0, 0)
        with_row.setSpacing(10)
        label = QLabel(t("Controller"))
        self.controller_combo = QComboBox()
        self.controller_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.controller_combo.setToolTip(t(
            "Adds the controller with the circuit and wires the two to each other, in one step."
        ))
        self.controller_combo.activated.connect(self._controller_picked)
        label.setBuddy(self.controller_combo)
        with_row.addWidget(label)
        with_row.addWidget(self.controller_combo)
        with_row.addStretch(1)
        self.controller_row.hide()
        #: The last one picked, or "" for none: kept from one block to the next.
        self._controller_wanted: str | None = None
        preview_layout.addWidget(self.controller_row)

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

        self.btn_insert = QPushButton(t("Start with This Circuit") if starting else t("Insert Block"))
        theme.variant(self.btn_insert, "primary")
        self.btn_insert.setDefault(True)
        self.btn_insert.clicked.connect(self._accept_current)
        footer.addWidget(answers(self.btn_insert, self.btn_cancel))
        preview_layout.addLayout(footer)

        body.addWidget(preview, 1)
        self._populate_list()

    def chosen(self) -> CircuitSnippet | None:
        return self._chosen

    def chosen_step(self) -> InsertSnippetPayload | None:
        """The step that adds the chosen block and the controller picked with it; None without one."""
        step = self.controller_combo.currentData() if self._chosen is not None else None
        return step[1] if isinstance(step, tuple) else None

    def _controller_picked(self, _index: int) -> None:
        step = self.controller_combo.currentData()
        self._controller_wanted = step[0] if isinstance(step, tuple) else ""

    def _start_rank(self, snippet: CircuitSnippet) -> int:
        """Whoever starts from a circuit wants to see it do something."""
        if snippet not in self._ranks:
            offered = self._offered(snippet)
            self._ranks[snippet] = 0 if _runs_at_once(offered) else 1 if offered else 2
        return self._ranks[snippet]

    def _offered(self, snippet: CircuitSnippet) -> tuple[tuple[str, InsertSnippetPayload], ...]:
        if self._controllers is None:
            return ()
        if snippet not in self._offers:
            self._offers[snippet] = tuple(self._controllers(snippet))
        return self._offers[snippet]

    def _offer_controllers(self, snippet: CircuitSnippet | None) -> None:
        offered = self._offered(snippet) if snippet is not None else ()
        self.controller_combo.clear()
        self.controller_row.setVisible(bool(offered))
        if not offered:
            return
        self.controller_combo.addItem(t("None, I will add it later"), None)
        for step in offered:
            part = catalog_part(step[0])
            self.controller_combo.addItem(part.placed_value if part is not None else step[0], step)
        wanted = self._controller_wanted
        if wanted is None:
            wanted = offered[0][0] if self._starting else ""
        self.controller_combo.setCurrentIndex(
            next((row for row, (id_, _step) in enumerate(offered, 1) if id_ == wanted), 0))

    def user_snippets(self) -> list[CircuitSnippet]:
        return list(self._user_snippets)

    def deleted_ids(self) -> list[str]:
        return list(self._deleted_ids)

    def user_snippets_modified(self) -> bool:
        return self._modified_user or bool(self._deleted_ids)

    def _all_snippets(self) -> list[CircuitSnippet]:
        every = [*self._user_snippets, *BUILTIN_SNIPPETS]
        if self._starting:
            every.sort(key=self._start_rank)
        return every

    def _populate_list(self, select_id: str | None = None) -> None:
        needle = self.search.text().strip()
        cat = str(self.category_combo.currentData() or "")
        self.list_widget.clear()
        select_row = 0
        found = self._all_snippets()
        if needle:
            found.sort(key=lambda snippet: block_rank(snippet, needle, block_name(snippet)))
        for snippet in found:
            if cat and snippet.category != cat:
                continue
            if not block_found(snippet, needle, (
                    block_name(snippet), block_summary(snippet), category_label(snippet.category))):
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
            self._offer_controllers(None)
            self.btn_insert.setEnabled(False)
            self.btn_edit.setEnabled(False)
            self.btn_delete.setEnabled(False)
            return

        self.title_label.setText(block_name(snippet))
        self.category_pill.setText(category_label(snippet.category))
        self.category_pill.show()
        self.summary_label.setText(block_summary(snippet) or category_label(snippet.category))
        # The app's own blocks carry English words to be found by: found by them in any
        # language, but shown only where they are the reader's. A block's own tags always.
        if snippet.tags and (language() == "en" or snippet not in BUILTIN_SNIPPETS):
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
            value = said(part.value, footprint_lookup()(part.footprint_id))
            self.parts_table.setItem(row, 1, QTableWidgetItem(value))
            self.parts_table.setItem(
                row, 2, QTableWidgetItem(_package_display_name(part.footprint_id))
            )
        hdr_h = max(28, self.parts_table.horizontalHeader().sizeHint().height())
        self.parts_table.setFixedHeight(min(210, hdr_h + max(1, row_count) * 29 + 10))

        nets_text = "  ·  ".join(
            f"{net.name}: {', '.join(f'{r}.{p}' for r, p in net.nodes)}"
            for net in snippet.nets
        )
        self.nets_label.setText(f"{t('Nets')}: {nets_text}" if nets_text else "")
        self._offer_controllers(snippet)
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
