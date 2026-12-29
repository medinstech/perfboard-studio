"""The inspector: what the Properties panel shows for each kind of selection.

ONE EDITOR PER KIND, AND NO OK. A part's reference, value, package, where pin 1 sits, which
way it turns and what its leads are called were a modal dialog -- open it, change one thing,
press OK, see what happened -- and the board's name was another. Here each field is the
fact itself: it commits as ONE command when Enter is pressed or the field is left, Esc puts
back what the document says, and Undo is the cancel. A refusal is said under the field in
the bus's own words, never in a message box, and the field keeps what was typed so it can be
put right.

THE INSPECTOR HOLDS NO STATE. Every field is read back from the document the panel hands
over after every command (``refresh``), as the board and the sheet are redrawn -- so an undo,
an edit on the canvas or an agent's command shows here the moment it happens. The one
exception is a field somebody is typing in: it keeps what is typed until it is committed or
abandoned.

It never holds the window's bus, because the window replaces the bus when a file is opened:
it is handed a ``dispatch`` that goes through whichever bus the window has now, the footprint
lookup, and the few things that are not one command (``InspectorHooks``) -- choosing another
package and the board's own setup, which keep their dialogs for now.

The kinds without an editor yet are said in one line, as the panel's stand-in did.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from html import escape
from typing import Literal, TypeVar, cast

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import (
    QAction,
    QColor,
    QContextMenuEvent,
    QIcon,
    QKeyEvent,
    QKeySequence,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionComboBox,
    QStyleOptionToolButton,
    QStylePainter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.breadboard import is_breadboard
from perfboard_studio.command import DispatchResult
from perfboard_studio.commands import (
    DeleteBoardPayload,
    DeleteCablePayload,
    LockComponentsPayload,
    MirrorComponentPayload,
    MoveComponentPayload,
    NewConductor,
    NewSolderTraceConductor,
    NewWireConductor,
    RenameBoardPayload,
    RenameDocumentPayload,
    ReplaceConductorsPayload,
    RotateComponentPayload,
    SetBodyClearancePayload,
    SetComponentSidePayload,
    SetHeightLimitPayload,
    UpdateBoardNotePayload,
    UpdateCablePayload,
    UpdateComponentPayload,
    UpdateComponentsPayload,
    UpdateNetPayload,
    UpdatePartPayload,
    UpdateSheetNotePayload,
    rename_net_payload,
    wire_side,
)
from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.footprints import (
    AXIAL_RESISTOR_BODIES,
    AXIAL_RESISTOR_WATTS,
    SUPERSEDED_FOOTPRINTS,
    AxialResistorBody,
    axial_resistor_body,
    axial_resistor_id,
    axial_resistor_spans,
    axial_standing_state,
    toggle_axial_standing,
)
from perfboard_studio.geometry import format_hole, parse_hole
from perfboard_studio.guide import CABLED_MODULE, plugs_in_on_a_cable
from perfboard_studio.model import (
    UNTITLED_NAME,
    BoardId,
    BoardNote,
    BoardSide,
    Cable,
    CableEnd,
    ComponentInstance,
    Conductor,
    Net,
    NetClass,
    PerfDocument,
    Rotation,
    SchematicPart,
    SheetNote,
    WireConductor,
    has_component_side_copper,
)
from perfboard_studio.phrasebook import guide_language, phrasebook
from perfboard_studio.pinout import PinoutCard
from perfboard_studio.system import (
    FIRST_BOARD,
    board_document,
    board_ids,
    board_title,
    connector_of,
    extra_board,
)
from perfboard_studio.wirecolour import COLOR_BY_NET_CLASS, SIGNAL_COLORS, net_colours
from perfboard_studio.wiringstats import plan_straighten_wires

from . import hover, theme
from .boardfeatures import FeatureEditor, FeaturesGroup
from .engine_text import say
from .forms import ROW_HEIGHT, ActionButton, Form, segment, segments
from .i18n import bare, counted, hole_grid, language, t
from .numberbox import NumberBox
from .partfields import PinoutEditor, note_editor, pinout_for_retyped_value
from .partnames import footprint_label
from .properties import describe
from .selection import NOTHING, Selection

#: The kinds read off the whole system rather than the board in front.
SYSTEM_KINDS = ("system", "system-board", "cable")

#: Sends one command through the window's bus, whichever that is now.
Dispatch = Callable[[str, object], DispatchResult]


@dataclass(frozen=True, slots=True)
class InspectorHooks:
    """What the inspector asks the window for that is not one command."""

    #: Another package for a placed part: the library, in a dialog, for now.
    change_part: Callable[[str], object]
    #: The board's grid, type and material: its own dialog, because a new size can strand
    #: the parts on it.
    design_board: Callable[[], object]
    #: Another package for a part still only in the design: the library, in a dialog.
    change_design_part: Callable[[str], object]
    #: Whether the board's holes and connectors open as they did last time, and where to
    #: say they were opened or closed: asked when the board's editor is first built.
    features_open: Callable[[], bool] = lambda: False
    features_opened: Callable[[bool], object] = lambda _on: None
    #: The whole system and the id of the board in front, for what is the system's rather
    #: than one board's: a board's own name among several, and System's editors. Left out,
    #: the document handed over is the only board there is.
    system: Callable[[], tuple[PerfDocument, BoardId]] | None = None
    #: A board of the system in front, as a double-click on it in System does.
    open_board: Callable[[BoardId], object] = lambda _board: None
    #: Add Board and Add Cable, as the Board menu has them.
    add_board: Callable[[], object] = lambda: None
    add_cable: Callable[[], object] = lambda: None
    #: The step bar's Next, as the step card's button does it.
    next_step: Callable[[], object] = lambda: None
    #: Something done to a whole net's copper from one piece of it -- "select", "redo" or
    #: "remove" -- as the piece's right-click menu does it.
    net_wiring: Callable[[str, str], object] = lambda _what, _net: None
    #: What a conductor lies across on its way, in a sentence ("" when nothing): the
    #: holes a wire passes over between its ends, and what is in them.
    lies_across: Callable[[str], str] = lambda _conductor: ""
    #: What a net's Face row says under its buttons -- what the last Auto-wire did with
    #: the face, or that its copper is on the other one -- and whether to offer Redo
    #: Wiring of the net there.
    face_said: Callable[[str], tuple[str, bool]] = lambda _net: ("", False)
    #: Where this copper joins the other face through a via ("" where it does not).
    joins_other_face: Callable[[str], str] = lambda _conductor: ""
    #: Whether this wire's net can be wired again without it (Redo Wiring Without This Wire).
    can_redo_without: Callable[[str], bool] = lambda _conductor: False
    #: The styles one net's wiring can be redone in, (id, name), and the window's own.
    wiring_styles: Callable[[], tuple[tuple[str, str], ...]] = lambda: ()
    current_style: Callable[[], str] = lambda: ""
    #: One of the step card's wiring counts clicked, by its key: select what it counts.
    select_wiring: Callable[[str], object] = lambda _key: None
    #: The step card's "Try every wiring style" clicked.
    try_every_style: Callable[[], object] = lambda: None
    #: The pinout card of the catalogue part with this package and value, or None, and
    #: the window that shows one (``pinoutview``): the link under a part's package.
    pinout_card: Callable[[str, str], PinoutCard | None] = lambda _footprint, _value: None
    show_pinout: Callable[[PinoutCard], object] = lambda _card: None
    #: Whether the window says where the work stands (``Inspector.set_step``): nothing
    #: selected is then the step, and the board's editor waits for Board Settings. Left out,
    #: nothing selected is the board, as it always was.
    shows_steps: bool = False
    #: Quick repeatable actions and live wiring preferences shown right on the Step Card.
    quick_autoplace: Callable[[], object] = lambda: None
    quick_autowire: Callable[[], object] = lambda: None
    open_settings: Callable[[], object] = lambda: None
    open_bom_summary: Callable[[], object] = lambda: None
    set_routing_style: Callable[[str], object] = lambda _style: None
    set_crossing_policy: Callable[[str], object] = lambda _policy: None
    set_wire_path: Callable[[str], object] = lambda _path: None
    set_both_faces: Callable[[bool], object] = lambda _on: None


def _pinout_link() -> QLabel:
    """The link under a part's package to its pinout card: shown on a part that has one."""
    link = QLabel(f'<a href="pinout">{escape(t("Pinout card…"))}</a>')
    link.setTextFormat(Qt.TextFormat.RichText)
    link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
    link.setToolTip(t("Every pin of this part where its pad is, with what it can do."))
    link.hide()
    return link


@dataclass(frozen=True, slots=True)
class WiringPrefs:
    """Live soldering/wiring preferences and repeatable quick-action states for ``_StepCard``."""

    style: str
    styles: tuple[tuple[str, str], ...]
    crossing: str
    crossings: tuple[tuple[str, str], ...]
    wire_path: str
    wire_paths: tuple[tuple[str, str], ...]
    both_faces: bool
    style_enabled: bool = True
    wire_path_enabled: bool = True
    both_faces_enabled: bool = False
    can_autoplace: bool = True
    can_autowire: bool = True
    has_wiring: bool = False


@dataclass(frozen=True, slots=True)
class StepNote:
    """Where the work stands, as the window's step bar says it: what Properties shows with
    nothing selected (``_StepCard``). Plain words, so the inspector needs nothing from the
    step bar's module."""

    #: 1 to 6, in the order the steps are done.
    number: int
    title: str
    #: The step bar's line under the step's name: "3 connections to wire".
    summary: str
    #: What to do now, in a sentence (``workflow.step_hint``).
    hint: str
    #: What the Next button says.
    action: str
    #: The wiring as it stands, once there is some: "53 wires, 1.2 m, 77 bends". "" before.
    wiring: str = ""
    #: What is worth a look in it, (key, said): each a link selecting the wires it counts.
    wiring_notes: tuple[tuple[str, str], ...] = ()
    #: Offer to wire the board in every style and keep the best, under the counts.
    try_styles: bool = False
    #: The board is ready to build: the counts and the offer are folded under a "Worth a
    #: look" link rather than listed, so the card leads with ready and the rest is optional.
    notes_optional: bool = False
    #: Live wiring & layout preferences + repeatable Auto-Place / Auto-Wire buttons.
    wiring_prefs: WiringPrefs | None = None


@dataclass(frozen=True, slots=True)
class InspectorActions:
    """The window's own actions the inspector puts buttons on, so a button, a menu entry
    and a key cannot disagree about what they do or when they can."""

    route_selected: QAction
    delete: QAction
    rotate: QAction
    mirror: QAction
    add_pins: QAction
    delete_net: QAction
    place_design: QAction
    remove_design: QAction
    align_menu: QMenu | None = None


#: A net's classes: the value, the label a form shows with the reason attached, and the
#: accelerated one a menu shows. ONE table for the net editor and the sheet's Net Class
#: menu: a class only one of them knew would be one you could set and never see, or reach
#: without being told what it costs.
NET_CLASSES: tuple[tuple[NetClass, str, str], ...] = (
    ("signal", "Signal", "&Signal"),
    ("ground", "Ground — wired first, and wants a rail", "&Ground"),
    ("power", "Power — wired after ground, same reason", "&Power"),
)

#: The faces a net's copper may prefer (``Net.preferred_side``): the value, the label a form
#: shows, the accelerated one a menu shows, and what it does. One table for the net editor
#: and every Net Face menu, like :data:`NET_CLASSES`. A preference, not a rule: where the
#: face is blocked the router takes the other one, and a net preferring the component side
#: is wired on both faces without Wire on Both Faces (``router.RouterFaces``).
NET_FACES: tuple[tuple[BoardSide | None, str, str, str], ...] = (
    (
        None,
        "Either",
        "&Either",
        "Auto-wire decides: the solder side, or either face when Wiring ▸ Wire on Both "
        "Faces is on.",
    ),
    (
        "top",
        "Component Side",
        "&Component Side",
        "Auto-wire lays this net on the component side where it can, changing face through "
        "a pad with no pin where it must. It does not need Wire on Both Faces.",
    ),
    (
        "bottom",
        "Solder Side",
        "&Solder Side",
        "Auto-wire keeps this net underneath where it can, even with Wire on Both Faces on.",
    ),
)


# -- fields ---------------------------------------------------------------------------------


class _Problem(QLabel):
    """Why the field above was refused, in red; nothing while there is nothing to say."""

    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        theme.tone(self, "danger")
        self.hide()

    def show_problem(self, text: str) -> None:
        self.setText(text)
        self.setVisible(bool(text))


class CommitLine(QLineEdit):
    """A line that commits once: on Enter or on leaving it, and only if it changed.

    ``commit`` gets what was typed, stripped, and answers why it was refused or None. Esc
    puts back the document's value. While it holds a refused edit, a refresh does not
    overwrite it: what somebody typed is theirs to correct or abandon.
    """

    def __init__(self, commit: Callable[[str], str | None]) -> None:
        super().__init__()
        self._commit = commit
        self._shown = ""
        self.problem = _Problem()
        self.editingFinished.connect(self._finish)

    def show_value(self, value: str) -> None:
        self._shown = value
        if self.isModified():
            return
        if self.text() != value:
            self.setText(value)
            if not self.hasFocus():
                # setText leaves the cursor at the end, and a name longer than the panel
                # then showed its tail: "lay Driver and Its Supply". The start is what
                # names it. Not while it is being typed in.
                self.setCursorPosition(0)
        self.problem.show_problem("")

    def _finish(self) -> None:
        typed = self.text().strip()
        if typed == self._shown:
            self.setModified(False)
            self.problem.show_problem("")
            return
        # Not modified while the command runs, so the refresh it causes writes the
        # document's own spelling of what was typed back into the field.
        self.setModified(False)
        problem = self._commit(typed)
        if problem:
            self.setText(typed)
            self.setModified(True)
        self.problem.show_problem(problem or "")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and (self.isModified() or self.problem.isVisible()):
            self.setModified(False)
            self.setText(self._shown)
            self.problem.show_problem("")
            return
        super().keyPressEvent(event)


def _form() -> Form:
    return Form()


def _faces() -> tuple[tuple[BoardSide, str], ...]:
    """The two faces something can stand on, in one word each: they are the two halves of
    one control, under a name that says "Face"."""
    return (("top", t("Component")), ("bottom", t("Solder")))


def value_placeholder(ref: str) -> str:
    """What an empty value field shows, by the reference's letters.

    A new resistor's value was a blank box whose one example named a chip; "e.g. 470,
    10k" says what a resistor's value looks like, as the guide's parts list prints it.
    """
    letters = ref.rstrip("0123456789?").upper()
    if letters == "R":
        return t("e.g. 470, 10k")
    if letters in ("RV", "VR"):
        return t("e.g. 10k")
    if letters == "C":
        return t("e.g. 100nF, 10µF")
    if letters == "L":
        return t("e.g. 10µH, 100µH")
    return "10k, 100nF, NE555…"


def _add_field(form: QFormLayout, label: str, field: QWidget, problem: _Problem) -> QWidget:
    """A field and, under it, the line that says why it was refused."""
    holder = QWidget()
    column = QVBoxLayout(holder)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(2)
    column.addWidget(field)
    column.addWidget(problem)
    form.addRow(label, holder)
    return holder


class _Fact(QLabel):
    """A row's fact, which can be selected and copied: without the zero-width spaces a long
    name is given to break at, which nobody sees and no filter finds."""

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.selectedText().replace("\u200b", ""))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.matches(QKeySequence.StandardKey.Copy) and self.hasSelectedText():
            self._copy()
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        copy = menu.addAction(t("Copy"))
        copy.setEnabled(self.hasSelectedText())
        copy.triggered.connect(self._copy)
        menu.popup(event.globalPos())


def _fact(text: str = "") -> QLabel:
    shown = _Fact(text)
    shown.setWordWrap(True)
    shown.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    theme.tone(shown, "secondary")
    return shown


def _package_id(footprint_id: str, name: str) -> str:
    """What the Package row says: the id, or the name where the two are one word, which is
    then not said again under the title ("DIP-8" and "dip-8", "TO-92" and "to92")."""
    if footprint_id.casefold().replace("-", "") == name.casefold().replace("-", ""):
        return name
    # A long id may break after a hyphen: it is one word to the layout.
    return footprint_id.replace("-", "-\u200b")


def _row_fact() -> QLabel:
    """A fact standing in a form's row, level with the name beside it."""
    shown = _fact()
    shown.setMinimumHeight(ROW_HEIGHT)
    theme.tone(shown, "text")
    return shown


def _narrow(combo: QComboBox) -> None:
    """A combo as wide as the panel lets it be, not as wide as its longest entry: "Potentiometer
    (three leads, the middle one the wiper)" made every part's editor wider than the panel."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(8)


class _Combo(QComboBox):
    """A combo that ends in an ellipsis where its choice is wider than it is: under a style
    sheet Qt cuts it mid word, and "Izgara boyunca" read "Izgara boy"."""

    def shown(self) -> str:
        """The choice as there is room for it."""
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        room = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option,
            QStyle.SubControl.SC_ComboBoxEditField, self,
        ).width()
        # The style keeps a few pixels of the field to itself.
        return self.fontMetrics().elidedText(
            self.currentText(), Qt.TextElideMode.ElideRight, room - 6
        )

    def paintEvent(self, _event: QPaintEvent) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentText = self.shown()
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        painter.end()


def _action_button(action: QAction, short: str = "") -> QToolButton:
    """A button for one of the window's actions. ``short`` is what the button says where the
    menu's words are too long for the panel; the menu, the tooltip and the key keep theirs."""
    if short:
        # The action's and not the button's: a tool button takes its text from here again
        # every time the action changes.
        action.setIconText(short)
    elif (said := bare(action.text())) != action.iconText():
        # Qt takes the "&" of an access key out, and leaves Chinese its letter: "删除(D)".
        action.setIconText(said)
    button = ActionButton()
    button.setDefaultAction(action)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    button.setProperty("boxed", True)
    button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return button


class _NetButton(QToolButton):
    """A button that says a net's name, cut short in the middle where the name is longer
    than the panel -- the verb is at one end or the other, by language -- and whole in the
    tooltip. A net is called what somebody called it, and
    one long name widened the panel and moved the board."""

    def __init__(self) -> None:
        super().__init__()
        self.setAutoRaise(True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        return QSize(min(hint.width(), 120), hint.height())

    def paintEvent(self, _event: QPaintEvent) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        room = self.width() - (self.sizeHint().width() - self._text_width())
        option.text = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideMiddle, max(0, room)
        )
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
        painter.end()

    def _text_width(self) -> int:
        return self.fontMetrics().horizontalAdvance(self.text())

    def say(self, text: str) -> None:
        self.setText(text)
        self.setToolTip(text)


def _wire_selection(actions: InspectorActions) -> QToolButton:
    return _action_button(actions.route_selected, t("Wire Selected"))


class _ButtonPair(QWidget):
    """Two buttons side by side, or one over the other where the panel is too narrow for the
    words of both: they were cut at both ends, "tomatik Di" beside "niden Kablo"."""

    def __init__(self, first: QPushButton, second: QPushButton) -> None:
        super().__init__()
        self._buttons = (first, second)
        self._row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(theme.SPACE["xs"])
        for button in self._buttons:
            # Ignored: the words must not hold the panel at a width.
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self._row.addWidget(button)
        self.share()

    def share(self) -> None:
        """Lay them out for the words they have now. Beside each other, each is as wide as
        its words ask, not half the row: in Turkish the longer one lost the first letter of
        "Otomatik Kablola" beside room the other did not use."""
        wide = [button.sizeHint().width() for button in self._buttons]
        fits = sum(wide) + self._row.spacing() <= self.width()
        across, down = QBoxLayout.Direction.LeftToRight, QBoxLayout.Direction.TopToBottom
        self._row.setDirection(across if fits else down)
        for button, share in zip(self._buttons, wide, strict=True):
            self._row.setStretchFactor(button, share if fits else 0)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.share()


def _action_row(*buttons: QToolButton) -> QHBoxLayout:
    """Buttons across the panel, edge to edge. They stood as loose words with a gap in the
    middle, and nothing said they were buttons until the pointer was on one."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(theme.SPACE["sm"])
    for button in buttons:
        row.addWidget(button)
    return row


# -- nothing selected: the step, and the board a click away -------------------------------


class _StepCard(QWidget):
    """Nothing selected: where the work stands and what to do now, with the step's own
    action on a button and the board's settings one click away.

    THE BOARD'S EDITOR USED TO BE WHAT "NOTHING SELECTED" SHOWED, and on the first screen --
    a person about to draw their first circuit -- the right-hand panel opened on a height
    limit, the clearance between bodies, pads per hole and mounting holes (the newcomer
    walkthrough's third stall). The board is still the selection when nothing else is; its
    editor is what Board Settings opens, and what Rename Board and a mounting hole picked on
    the board open straight away.
    """

    def __init__(self, inspector: Inspector) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["md"])

        status_card = QFrame()
        status_card.setObjectName("stepStatusCard")
        status_layout = QVBoxLayout(status_card)
        status_layout.setContentsMargins(12, 10, 12, 12)
        status_layout.setSpacing(theme.SPACE["sm"])

        self.step = _fact()
        self.step.setObjectName("stepBadge")
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.summary = _fact()
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        # The wiring as Auto-wire left it, and what is worth a look in it, each count a
        # link to the wires it counts: said where it stays, not in one status line.
        self._inspector = inspector
        self.wiring = _fact()
        # On a board ready to build the counts fold under this, opened by a click and
        # kept open across refreshes until it is clicked again.
        self.notes_toggle = QLabel()
        self.notes_toggle.setTextFormat(Qt.TextFormat.RichText)
        self.notes_toggle.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.notes_toggle.setToolTip(t("Not needed to build the board; each count selects its wires."))
        self.notes_toggle.linkActivated.connect(self._toggle_notes)
        self._notes_open = False
        self._has_links = False
        self.wiring_links = QWidget()
        # The card's own ground shows through: it was a patch of the window's in the light
        # theme, white behind three links and nothing else.
        self.wiring_links.setProperty("clear", True)
        self._links = QVBoxLayout(self.wiring_links)
        self._links.setContentsMargins(0, 0, 0, 0)
        self._links.setSpacing(0)
        self.next = QPushButton()
        self.next.setObjectName("stepCardNext")
        self.next.clicked.connect(lambda: inspector.hooks.next_step())
        # A quiet button rather than an underlined link: on a card, a link read as a note.
        self.board_settings = QPushButton(t("Board Settings…"))
        self.board_settings.setToolTip(
            t("The board's name, its size and type, and what a case asks of it.")
        )
        self.board_settings.clicked.connect(inspector.open_board_settings)
        status_layout.addWidget(self.step, 0, Qt.AlignmentFlag.AlignLeft)
        for widget in (
            self.title,
            self.summary,
            self.hint,
            self.wiring,
            self.notes_toggle,
            self.wiring_links,
            self.next,
            self.board_settings,
        ):
            status_layout.addWidget(widget)
        layout.addWidget(status_card)

        # Quick repeatable layout/wiring actions and live preferences right in Properties,
        # so builders never have to hunt through menus to tweak style/shape and re-run.
        self._loading_prefs = False
        self.controls_box = QFrame()
        self.controls_box.setObjectName("stepControlsCard")
        controls_layout = QVBoxLayout(self.controls_box)
        controls_layout.setContentsMargins(12, 10, 12, 12)
        controls_layout.setSpacing(theme.SPACE["sm"])

        self.controls_heading = QLabel(theme.heading(t("Layout and Wiring")))
        self.controls_heading.setTextFormat(Qt.TextFormat.RichText)
        self.controls_heading.setWordWrap(True)
        controls_layout.addWidget(self.controls_heading)

        self.autoplace_btn = QPushButton(t("Auto-Place"))
        self.autoplace_btn.setToolTip(
            t("Place unplaced parts or rearrange parts on the board (can be run repeatedly).")
        )
        self.autoplace_btn.clicked.connect(lambda: inspector.hooks.quick_autoplace())
        self.autowire_btn = QPushButton(t("Auto-Wire"))
        self.autowire_btn.setToolTip(
            t("Wire missing connections, or redo all wiring with the preferences below.")
        )
        self.autowire_btn.clicked.connect(lambda: inspector.hooks.quick_autowire())
        for btn in (self.autoplace_btn, self.autowire_btn):
            btn.setProperty("compact", True)
        self._run_row = _ButtonPair(self.autoplace_btn, self.autowire_btn)
        controls_layout.addWidget(self._run_row)

        prefs_form = _form()
        self.style_combo = _Combo()
        _narrow(self.style_combo)
        self.style_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.style_combo.setToolTip(t("Which kind of connection Auto-wire prefers first."))
        self.style_combo.currentIndexChanged.connect(self._on_style_changed)
        prefs_form.addRow(t("Style"), self.style_combo)

        self.crossing_combo = _Combo()
        _narrow(self.crossing_combo)
        self.crossing_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.crossing_combo.setToolTip(t("What a solder trace does when it must cross another net."))
        self.crossing_combo.currentIndexChanged.connect(self._on_crossing_changed)
        prefs_form.addRow(t("Crossings"), self.crossing_combo)

        self.wire_shape_combo = _Combo()
        _narrow(self.wire_shape_combo)
        self.wire_shape_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.wire_shape_combo.setToolTip(
            t("Straight (0 bends), single L-bend (max 1 bend, no zigzags), or multi-bend grid.")
        )
        self.wire_shape_combo.currentIndexChanged.connect(self._on_wire_shape_changed)
        prefs_form.addRow(t("Wire shape"), self.wire_shape_combo)
        controls_layout.addLayout(prefs_form)

        self.both_faces_check = QCheckBox(t("Wire on both faces"))
        self.both_faces_check.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.both_faces_check.setToolTip(
            t("Allow Auto-wire to route on the component side on double-sided boards.")
        )
        self.both_faces_check.toggled.connect(self._on_both_faces_toggled)
        controls_layout.addWidget(self.both_faces_check)

        self.bom_btn = QPushButton(t("BOM and Wires…"))
        self.bom_btn.setToolTip(t("Open the interactive Bill of Materials and Wire Cut List."))
        self.bom_btn.clicked.connect(lambda: inspector.hooks.open_bom_summary())
        self.settings_btn = QPushButton(t("Settings…"))
        self.settings_btn.setToolTip(t("Open all application preferences (Ctrl+,)."))
        self.settings_btn.clicked.connect(lambda: inspector.hooks.open_settings())
        for btn in (self.bom_btn, self.settings_btn):
            btn.setProperty("compact", True)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            controls_layout.addWidget(btn)

        self.controls_box.hide()
        layout.addWidget(self.controls_box)

    def load(self, note: StepNote) -> None:
        self.step.setText(t("Step {number} of 6").format(number=note.number))
        # A step's name is the interface's own word, never something typed.
        self.title.setText(theme.heading(note.title))
        self.summary.setText(note.summary)
        self.hint.setText(note.hint)
        self.next.setText(note.action)
        self.wiring.setText(note.wiring)
        self.wiring.setVisible(bool(note.wiring))
        while self._links.count():
            item = self._links.takeAt(0)
            gone = item.widget() if item is not None else None
            if gone is not None:
                # Hidden now: out of the layout it is still drawn, at the width it was
                # last given, until the event loop gets round to deleting it.
                gone.hide()
                gone.deleteLater()
        for key, said in note.wiring_notes:
            # A label, not a link-styled button: a button does not wrap, and the longest
            # count ("14 places a wire lies over where other copper ends") widened the
            # whole panel, and the board beside it shifted.
            link = QLabel(f'<a href="{escape(key)}">{escape(said)}</a>')
            link.setTextFormat(Qt.TextFormat.RichText)
            link.setWordWrap(True)
            link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
            link.setToolTip(t("Select these wires on the board."))
            link.linkActivated.connect(self._inspector.hooks.select_wiring)
            self._links.addWidget(link)
        if note.try_styles:
            # The other way at a bad wire, beside the counts that say there is one: the
            # board's style is one answer of four, and the sweep that tries them all is
            # not the default because on most boards it costs seconds and finds the same.
            offer = QLabel(f'<a href="try">{escape(t("Try every wiring style…"))}</a>')
            offer.setTextFormat(Qt.TextFormat.RichText)
            offer.setWordWrap(True)
            offer.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
            # Set apart from the counts above it: it is not one of them.
            offer.setContentsMargins(0, 6, 0, 0)
            offer.setToolTip(
                t(
                    "Wires the board once in each style and offers the one easiest to "
                    "build. It takes several times as long as Auto-wire; Cancel keeps the "
                    "best found so far."
                )
            )
            offer.linkActivated.connect(lambda _href: self._inspector.hooks.try_every_style())
            self._links.addWidget(offer)
        self._has_links = bool(note.wiring_notes) or note.try_styles
        optional = note.notes_optional and self._has_links
        self.notes_toggle.setVisible(optional)
        if not optional:
            self.wiring_links.setVisible(self._has_links)
        else:
            self._show_notes()
        self._load_wiring_prefs(note.wiring_prefs)

    def _load_wiring_prefs(self, prefs: WiringPrefs | None) -> None:
        self.controls_box.setVisible(prefs is not None)
        if prefs is None:
            return
        self._loading_prefs = True
        try:
            self._fill_combo(self.style_combo, prefs.styles, prefs.style)
            self.style_combo.setEnabled(prefs.style_enabled)
            self._fill_combo(self.crossing_combo, prefs.crossings, prefs.crossing)
            self.crossing_combo.setEnabled(prefs.style_enabled)
            self._fill_combo(self.wire_shape_combo, prefs.wire_paths, prefs.wire_path)
            self.wire_shape_combo.setEnabled(prefs.wire_path_enabled)
            self.both_faces_check.setChecked(prefs.both_faces)
            self.both_faces_check.setEnabled(prefs.both_faces_enabled)
            self.autoplace_btn.setEnabled(prefs.can_autoplace)
            self.autowire_btn.setEnabled(prefs.can_autowire)
            self.autowire_btn.setText(t("Redo Wiring") if prefs.has_wiring else t("Auto-Wire"))
            self._run_row.share()
        finally:
            self._loading_prefs = False

    @staticmethod
    def _fill_combo(
        combo: QComboBox, items: tuple[tuple[str, str], ...], selected: str
    ) -> None:
        existing = [(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())]
        if existing != list(items):
            combo.clear()
            for key, label in items:
                combo.addItem(label, key)
        idx = combo.findData(selected)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _on_style_changed(self, index: int) -> None:
        if self._loading_prefs or index < 0:
            return
        value = self.style_combo.itemData(index)
        if isinstance(value, str):
            self._inspector.hooks.set_routing_style(value)

    def _on_crossing_changed(self, index: int) -> None:
        if self._loading_prefs or index < 0:
            return
        value = self.crossing_combo.itemData(index)
        if isinstance(value, str):
            self._inspector.hooks.set_crossing_policy(value)

    def _on_wire_shape_changed(self, index: int) -> None:
        if self._loading_prefs or index < 0:
            return
        value = self.wire_shape_combo.itemData(index)
        if isinstance(value, str):
            self._inspector.hooks.set_wire_path(value)

    def _on_both_faces_toggled(self, checked: bool) -> None:
        if self._loading_prefs:
            return
        self._inspector.hooks.set_both_faces(checked)

    def _toggle_notes(self, _href: str = "") -> None:
        self._notes_open = not self._notes_open
        self._show_notes()

    def _show_notes(self) -> None:
        """The folded counts, open or shut, and the link saying which."""
        arrow = "▾" if self._notes_open else "▸"
        # No count here: the hint counts wires and this would count kinds of note, and
        # "16 wires" over "(3)" read as two answers to one question.
        said = t("Worth a look, if you like")
        self.notes_toggle.setText(f'<a href="toggle">{escape(said)} {arrow}</a>')
        self.wiring_links.setVisible(self._has_links and self._notes_open)


# -- nothing selected: the board ----------------------------------------------------------


class _BoardEditor(QWidget):
    """The board itself: its name, what it is, and the two limits a case puts on it."""

    @staticmethod
    def kind_name(kind: str) -> str | None:
        """What a kind of board is called, in the words the board designer says it in.

        Literals in ``t()``, where Board Setup's table of whole lines used to be read: that
        table retired with it, and the catalogue scan took the four lines for unused --
        and the Turkish window said the board's kind in English.
        """
        return {
            "pad-per-hole": t("Pad per hole"),
            "stripboard": t("Stripboard"),
            "breadboard": t("Solderless breadboard"),
            "solderable-breadboard": t("Solderable breadboard"),
        }.get(kind)

    def __init__(self, inspector: Inspector) -> None:
        super().__init__()
        self._inspector = inspector
        self._document: PerfDocument | None = None
        self._loading = False
        #: The board this editor names, when the document has several; None on one board,
        #: whose Name is the document's.
        self._board_id: BoardId | None = None
        form = _form()

        self.name = CommitLine(self._commit_name)
        self._document_tip = t(
            "The board's title, printed on the build guide, on the schematic and on "
            "the project folder. A board is named after its file when first saved."
        )
        self._board_tip = t(
            "This board's name among the others: on the strip, in System, on the harness "
            "and on its build guide. Left empty, it is called by its place."
        )
        self.name.setToolTip(self._document_tip)
        # A board nobody has named is stored as "untitled", which is data and stays
        # English; the field shows it empty with the word in the window's language, as the
        # header says it. In a Turkish window the header said "adsız" and this "untitled".
        self.name.setPlaceholderText(t("untitled"))
        _add_field(form, t("Name"), self.name, self.name.problem)

        board = QWidget()
        row = QHBoxLayout(board)
        row.setContentsMargins(0, 0, 0, 0)
        self.summary = _fact()
        self.change = QPushButton(t("Change…"))
        self.change.setToolTip(
            t(
                "Grid size and substrate. The material is not cosmetic: it decides the iron "
                "temperature the build guide gives and whether the pad-lifting rule applies."
            )
        )
        self.change.clicked.connect(lambda: inspector.hooks.design_board())
        row.addWidget(self.summary, 1)
        row.addWidget(self.change, 0, Qt.AlignmentFlag.AlignTop)
        form.addRow(t("Board"), board)

        # 0 is "no limit", as in Board Features: with no case chosen there is no height
        # to be too tall for, and a spin box cannot be empty.
        self.height_limit = NumberBox()
        self.height_limit.setRange(0.0, 200.0)
        self.height_limit.setSingleStep(1.0)
        self.height_limit.setDecimals(1)
        self.height_limit.setSpecialValueText(t("No limit"))
        self.height_limit.setSuffix(" mm")
        self.height_limit.setToolTip(
            t("Clear height inside the case, above the board. Taller parts are reported by DRC.")
        )
        self.height_problem = _Problem()
        self.height_limit.editingFinished.connect(self._commit_height)
        _add_field(form, t("Height limit"), self.height_limit, self.height_problem)

        # A box and a spin box, because 0 mm is a real clearance here.
        self.body_measure = QCheckBox(t("Measure between bodies"))
        self.body_measure.setToolTip(
            t(
                "Off, parts are kept apart by their courtyards (a half-pitch margin round "
                "each). On, by their real bodies plus this clearance — tighter, for a board "
                "where every hole counts."
            )
        )
        self.body_clearance = NumberBox()
        self.body_clearance.setRange(0.0, 2.5)
        self.body_clearance.setSingleStep(0.1)
        self.body_clearance.setDecimals(2)
        self.body_clearance.setSuffix(" mm")
        self.body_clearance.setToolTip(
            t(
                "How far apart two parts' bodies must stand. A pin under another part's "
                "body is still in its way."
            )
        )
        self.clearance_problem = _Problem()
        self.body_measure.toggled.connect(self._commit_clearance)
        self.body_clearance.editingFinished.connect(self._commit_clearance)
        form.addRow(self.body_measure)  # the whole row: in the field column it was too wide
        _add_field(form, t("Body clearance"), self.body_clearance, self.clearance_problem)

        # What the board has besides its grid, where Board Features was a dialog
        # (``ui/boardfeatures.py``): its holes and connectors, Remove, and adding them.
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(theme.SPACE["xl"])
        column.addLayout(form)
        self.features = FeaturesGroup(inspector.dispatch)
        column.addWidget(self.features)

    def load(self, document: PerfDocument) -> None:
        self._document = document
        self._loading = True
        try:
            system = self._inspector.system_and_board()
            if system is not None and len(board_ids(system[0])) > 1:
                # One of several: the board's own name, and its place when it has none --
                # what the strip and System call it (``system.board_title``).
                whole, board_id = system
                self._board_id = board_id
                self.name.show_value(own_board_name(whole, board_id))
                self.name.setPlaceholderText(place_name(whole, board_id))
                self.name.setToolTip(self._board_tip)
            else:
                self._board_id = None
                named = document.meta.name
                self.name.show_value("" if named == UNTITLED_NAME else named)
                self.name.setPlaceholderText(t("untitled"))
                self.name.setToolTip(self._document_tip)
            board = document.board
            kind = self.kind_name(board.type)
            words = [kind] if kind is not None else []
            # The size is one thing to read, so it wraps whole after the board's kind:
            # the narrow panel broke it as "28 ×" over "6 holes".
            size = hole_grid(board.cols, board.rows)
            words.append(size.replace(" ", "\u00a0"))
            self.summary.setText(",  ".join(words))
            if not self.height_limit.hasFocus():
                self.height_limit.setValue(document.height_limit_mm or 0.0)
            clearance = document.body_clearance_mm
            self.body_measure.setChecked(clearance is not None)
            self.body_clearance.setEnabled(clearance is not None)
            if clearance is not None and not self.body_clearance.hasFocus():
                self.body_clearance.setValue(clearance)
            self.features.load(document)
        finally:
            self._loading = False

    def _commit_name(self, typed: str) -> str | None:
        if self._board_id is not None:
            # Empty is allowed: the board is called by its place again.
            return self._inspector.dispatch(
                "board.rename", RenameBoardPayload(board=self._board_id, name=typed)
            )
        if not typed:
            return None
        return self._inspector.dispatch("document.rename", RenameDocumentPayload(name=typed))

    def _commit_height(self) -> None:
        document = self._document
        if self._loading or document is None:
            return
        value = self.height_limit.value()
        wanted = None if value <= 0 else value
        if wanted == document.height_limit_mm:
            return
        self.height_problem.show_problem(
            self._inspector.dispatch(
                "height-limit.set", SetHeightLimitPayload(height_limit_mm=wanted)
            )
            or ""
        )

    def _commit_clearance(self) -> None:
        document = self._document
        if self._loading or document is None:
            return
        measured = self.body_measure.isChecked()
        self.body_clearance.setEnabled(measured)
        wanted = self.body_clearance.value() if measured else None
        if wanted == document.body_clearance_mm:
            return
        self.clearance_problem.show_problem(
            self._inspector.dispatch(
                "body-clearance.set", SetBodyClearancePayload(body_clearance_mm=wanted)
            )
            or ""
        )


# -- the system: several boards and the cables between them ----------------------------------


def own_board_name(doc: PerfDocument, board_id: BoardId) -> str:
    """The name somebody gave a board, or "" when nobody did."""
    return doc.board_name if board_id == FIRST_BOARD else extra_board(doc, board_id).name


def place_name(doc: PerfDocument, board_id: BoardId) -> str:
    """What a board of several is called when nobody named it: "Board 2", by its place."""
    say = phrasebook(guide_language(language()))
    return say("Board {n}", n=board_ids(doc).index(board_id) + 1)


def _buttons(*buttons: QPushButton) -> QWidget:
    row = QWidget()
    line = QHBoxLayout(row)
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(theme.SPACE["sm"])
    for button in buttons:
        line.addWidget(button)
    line.addStretch(1)
    return row


class _SystemEditor(QWidget):
    """The system itself -- System in front, nothing picked on it: the document's name, what
    is in it, and the two ways to add to it."""

    def __init__(self, inspector: Inspector) -> None:
        super().__init__()
        self._inspector = inspector
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel(theme.heading(t("System")))
        self.title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.title)
        form = _form()
        self.name = CommitLine(self._commit_name)
        self.name.setPlaceholderText(t("untitled"))
        self.name.setToolTip(
            t("The name of the whole document: its file, its project and every board's guide.")
        )
        _add_field(form, t("Name"), self.name, self.name.problem)
        self.contents = _fact()
        form.addRow(t("Contents"), self.contents)
        layout.addLayout(form)
        self.add_board = QPushButton(t("Add Board"))
        self.add_board.clicked.connect(lambda: inspector.hooks.add_board())
        self.add_cable = QPushButton(t("Add Cable…"))
        self.add_cable.clicked.connect(lambda: inspector.hooks.add_cable())
        layout.addWidget(_buttons(self.add_board, self.add_cable))
        self.hint = _fact(t("Click a board or a cable to see it here."))
        layout.addWidget(self.hint)

    def load(self, system: PerfDocument) -> None:
        named = system.meta.name
        self.name.show_value("" if named == UNTITLED_NAME else named)
        boards = counted(len(board_ids(system)), t("{count} board"), t("{count} boards"))
        cables = counted(len(system.cables), t("{count} cable"), t("{count} cables"))
        self.contents.setText(f"{boards},  {cables}")

    def _commit_name(self, typed: str) -> str | None:
        if not typed:
            return None
        return self._inspector.dispatch("document.rename", RenameDocumentPayload(name=typed))


class _SystemBoardEditor(QWidget):
    """A board picked in System: its name, what it is, what is on it; open it, or take it
    out of the system (its parts back into the design, as ``board.delete`` does)."""

    def __init__(self, inspector: Inspector) -> None:
        super().__init__()
        self._inspector = inspector
        self._board_id: BoardId | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.title)
        form = _form()
        self.name = CommitLine(self._commit_name)
        self.name.setToolTip(
            t(
                "This board's name among the others: on the strip, in System, on the harness "
                "and on its build guide. Left empty, it is called by its place."
            )
        )
        _add_field(form, t("Name"), self.name, self.name.problem)
        self.summary = _fact()
        form.addRow(t("Board"), self.summary)
        self.contents = _fact()
        form.addRow(t("Contents"), self.contents)
        layout.addLayout(form)
        self.open = QPushButton(t("Open"))
        self.open.setToolTip(t("This board in front, to place and wire it."))
        self.open.clicked.connect(self._open)
        self.remove = QPushButton(t("Remove Board"))
        self.remove.setToolTip(
            t(
                "Take this board out of the document. Its parts go back to the design, wired "
                "as they were. A cable that reaches it has to be removed first."
            )
        )
        self.remove.clicked.connect(self._remove)
        layout.addWidget(_buttons(self.open, self.remove))
        self.problem = _Problem()
        layout.addWidget(self.problem)

    def load(self, system: PerfDocument, board_id: BoardId) -> None:
        if board_id != self._board_id:
            self.problem.show_problem("")
        self._board_id = board_id
        self.title.setText(theme.heading(board_title(system, board_id, language())))
        self.name.show_value(own_board_name(system, board_id))
        self.name.setPlaceholderText(place_name(system, board_id))
        view = board_document(system, board_id)
        board = view.board
        kind = _BoardEditor.kind_name(board.type)
        size = hole_grid(board.cols, board.rows)
        words = [kind] if kind is not None else []
        words.append(size.replace(" ", "\u00a0"))
        self.summary.setText(",  ".join(words))
        reaching = sum(1 for c in system.cables if board_id in (c.a.board, c.b.board))
        parts = counted(len(view.components), t("{count} part"), t("{count} parts"))
        cables = counted(reaching, t("{count} cable"), t("{count} cables"))
        self.contents.setText(f"{parts},  {cables}")
        # The first board is the document itself: board.delete refuses it, so it is not
        # offered.
        self.remove.setVisible(board_id != FIRST_BOARD)

    def _commit_name(self, typed: str) -> str | None:
        if self._board_id is None:
            return None
        return self._inspector.dispatch(
            "board.rename", RenameBoardPayload(board=self._board_id, name=typed)
        )

    def _open(self) -> None:
        if self._board_id is not None:
            self._inspector.hooks.open_board(self._board_id)

    def _remove(self) -> None:
        if self._board_id is not None:
            self.problem.show_problem(
                self._inspector.dispatch("board.delete", DeleteBoardPayload(board=self._board_id))
                or ""
            )


class _WireList(QWidget):
    """A cable's wires, a row each: a swatch painted in the insulation's colour -- the
    wire as on the bench, not the chrome, so it is a picture rather than a styled span --
    then pin to pin and the net."""

    SWATCH_PX = 10

    def __init__(self) -> None:
        super().__init__()
        self._rows = QVBoxLayout(self)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(theme.SPACE["xs"])
        self._said: list[str] = []

    def show_wires(self, lines: list[tuple[QColor, str]]) -> None:
        while self._rows.count():
            item = self._rows.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        self._said = [said for _colour, said in lines] or [t("No wires")]
        if not lines:
            self._rows.addWidget(_fact(t("No wires")))
            return
        for colour, said in lines:
            row = QWidget()
            across = QHBoxLayout(row)
            across.setContentsMargins(0, 0, 0, 0)
            across.setSpacing(theme.SPACE["sm"])
            chip = QPixmap(self.SWATCH_PX, self.SWATCH_PX)
            chip.fill(colour)
            swatch = QLabel()
            swatch.setPixmap(chip)
            across.addWidget(swatch)
            words = _fact(said)
            words.setTextFormat(Qt.TextFormat.PlainText)
            across.addWidget(words, 1)
            self._rows.addWidget(row)

    def text(self) -> str:
        """What the rows say, a line each -- for a test, and for anyone reading it out."""
        return "\n".join(self._said)


class _CableEditor(QWidget):
    """A cable picked in System: its reference, its two ends, its wires pin to pin in the
    colours the harness cuts them in, its length and note; and Remove."""

    def __init__(self, inspector: Inspector) -> None:
        super().__init__()
        self._inspector = inspector
        self._cable: Cable | None = None
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.title)
        form = _form()
        self.ref = CommitLine(self._commit_ref)
        self.ref.setPlaceholderText("W1, W2…")
        self.ref.setToolTip(t("What the harness and the cut list call this cable."))
        _add_field(form, t("Reference"), self.ref, self.ref.problem)
        self.a_end = _fact()
        form.addRow(t("From"), self.a_end)
        self.b_end = _fact()
        form.addRow(t("To"), self.b_end)
        self.wires = _WireList()
        form.addRow(t("Pin to pin"), self.wires)
        # 0 is "not given", as the height limit's 0 is "no limit": a spin box cannot be
        # empty, and no cable is 0 mm long.
        self.length = NumberBox()
        self.length.setRange(0.0, 10000.0)
        self.length.setDecimals(0)
        self.length.setSingleStep(10.0)
        self.length.setSuffix(" mm")
        self.length.setSpecialValueText(t("Not given"))
        self.length.setToolTip(
            t("How long to cut it, end to end; the guide adds what is stripped. Not given, the "
              "guide leaves the length to you.")
        )
        self.length_problem = _Problem()
        self.length.editingFinished.connect(self._commit_length)
        _add_field(form, t("Length"), self.length, self.length_problem)
        self.note = CommitLine(self._commit_note)
        self.note.setToolTip(t("Anything the builder should know about this cable."))
        _add_field(form, t("Note"), self.note, self.note.problem)
        layout.addLayout(form)
        self.remove = QPushButton(t("Remove Cable"))
        self.remove.clicked.connect(self._remove)
        layout.addWidget(_buttons(self.remove))
        self.problem = _Problem()
        layout.addWidget(self.problem)

    def load(self, system: PerfDocument, cable: Cable) -> None:
        if self._cable is None or cable.id != self._cable.id:
            self.problem.show_problem("")
        self._cable = cable
        self._loading = True
        try:
            self.title.setText(theme.heading(cable.ref))
            self.ref.show_value(cable.ref)
            self.a_end.setText(self._end(system, cable.a))
            self.b_end.setText(self._end(system, cable.b))
            self.wires.show_wires(self._wire_lines(system, cable))
            if not self.length.hasFocus():
                self.length.setValue(cable.length_mm or 0.0)
            self.note.show_value(cable.note)
        finally:
            self._loading = False

    @staticmethod
    def _end(system: PerfDocument, end: CableEnd) -> str:
        part = connector_of(system, end)
        board = board_title(system, end.board, language()) if end.board in board_ids(system) else end.board
        return f"{board}  ·  {part.ref if part is not None else end.connector}"

    @staticmethod
    def _wire_lines(system: PerfDocument, cable: Cable) -> list[tuple[QColor, str]]:
        """One line a wire: its insulation's colour, pin to pin, and its net."""
        from .view2d import named_insulation

        a_part, b_part = connector_of(system, cable.a), connector_of(system, cable.b)
        net_of = {(n.component_ref, n.pin): net for net in system.nets for n in net.nodes}
        colours = net_colours(system)
        lines = []
        for wire in cable.wires:
            net = (net_of.get((a_part.ref, wire.a_pin)) if a_part is not None else None) or (
                net_of.get((b_part.ref, wire.b_pin)) if b_part is not None else None
            )
            colour = wire.colour or (colours.get(net.id, "grey") if net is not None else "grey")
            said = f"{wire.a_pin} → {wire.b_pin}"
            if net is not None:
                said += f"  ·  {net.name}"
            lines.append((named_insulation(colour), said))
        return lines

    def _update(self, **changes: object) -> str | None:
        if self._cable is None:
            return None
        changed = dataclasses.replace(self._cable, **changes)  # type: ignore[arg-type]
        return self._inspector.dispatch("cable.update", UpdateCablePayload(cable=changed))

    def _commit_ref(self, typed: str) -> str | None:
        if not typed:
            return None
        return self._update(ref=typed)

    def _commit_note(self, typed: str) -> str | None:
        return self._update(note=typed)

    def _commit_length(self) -> None:
        if self._loading or self._cable is None:
            return
        value = self.length.value()
        wanted = None if value <= 0 else value
        if wanted == self._cable.length_mm:
            return
        self.length_problem.show_problem(self._update(length_mm=wanted) or "")

    def _remove(self) -> None:
        if self._cable is not None:
            self.problem.show_problem(
                self._inspector.dispatch("cable.delete", DeleteCablePayload(id=self._cable.id)) or ""
            )


# -- one part on the board ------------------------------------------------------------------


class _ResistorSizeControls:
    """Body rating (1/8 W, 1/4 W, 1/2 W) and lead span controls for axial resistors.

    Collapsed by default behind ``toggle`` (a quiet link sitting on the editor's title row,
    showing the current wattage and hole span, e.g. ``1/4 W · 3 holes ▸``) so an axial
    resistor's Properties editor adds zero height on any platform and keeps its bottom
    action row inside a 720 px window. Clicking ``toggle`` reveals the Body and Span row
    directly under Package; editing the same resistor keeps it open until another part is
    selected.
    """

    BODIES: tuple[AxialResistorBody, ...] = ("0204", "0207", "0309")

    def __init__(
        self,
        parent: QWidget,
        form: QFormLayout,
        commit: Callable[[str], str | None],
    ) -> None:
        self._form = form
        self._commit = commit
        self._loading = False
        self._available = False
        self._expanded = False
        self._footprint_id = ""
        self._current_body: AxialResistorBody = "0207"
        self._current_span = 3

        self.toggle = QPushButton(parent)
        theme.variant(self.toggle, "link")
        self.toggle.setCheckable(True)
        self.toggle.setAutoDefault(False)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.setAccessibleName(t("Body"))
        self.toggle.setToolTip(t("Body wattage and lead span — click to change."))
        self.toggle.toggled.connect(self._on_toggled)

        self.body_widget, body_row = segments()
        self.body_widget.setParent(parent)
        self.body_group = QButtonGroup(parent)
        self.body_group.setExclusive(True)
        self.body_buttons: dict[AxialResistorBody, QToolButton] = {}
        for index, code in enumerate(self.BODIES):
            # The fraction alone, so the row fits beside its label: "1/4" on a resistor's
            # body is read as watts, and the tooltip says so in full.
            watts = AXIAL_RESISTOR_WATTS[code]
            length, diameter = AXIAL_RESISTOR_BODIES[code]
            button = segment(
                watts.removesuffix(" W"),
                f"{watts} · DIN {code} · {length:g} × {diameter:g} mm",
                self.body_widget,
            )
            self.body_group.addButton(button, index)
            body_row.addWidget(button)
            self.body_buttons[code] = button
        self.body_group.idClicked.connect(self._on_body_id_clicked)

        self.span_combo = QComboBox(self.body_widget)
        _narrow(self.span_combo)
        self.span_combo.setMinimumContentsLength(3)
        self.span_combo.setAccessibleName(t("Span"))
        self.span_combo.setToolTip(t("The lead span: how many holes apart the two leads go in."))
        self.span_combo.currentIndexChanged.connect(self._on_span_changed)
        body_row.addSpacing(theme.SPACE["sm"])
        body_row.addWidget(self.span_combo, 1)
        self.problem = _Problem()

        self._row = _add_field(form, t("Body"), self.body_widget, self.problem)
        self._sync_visibility()

    def _update_toggle_text(self) -> None:
        watts = AXIAL_RESISTOR_WATTS[self._current_body]
        holes = t("{count} holes").format(count=self._current_span)
        chevron = "▾" if self._expanded else "▸"
        self.toggle.setText(f"{watts} · {holes} {chevron}")

    def _sync_visibility(self) -> None:
        self.toggle.setVisible(self._available)
        shown = self._available and self._expanded
        self._form.setRowVisible(self._row, shown)
        self.body_widget.setVisible(shown)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded) and self._available
        self.toggle.blockSignals(True)
        self.toggle.setChecked(self._expanded)
        self.toggle.blockSignals(False)
        if self._available:
            self._update_toggle_text()
        self._sync_visibility()

    def _on_toggled(self, checked: bool) -> None:
        if self._loading:
            return
        self.set_expanded(checked)

    def load(self, footprint_id: str, *, enabled: bool = True, clear_problem: bool = False) -> bool:
        parsed = axial_resistor_body(footprint_id)
        if clear_problem:
            self.problem.show_problem("")
        if parsed is None:
            self._footprint_id = ""
            self._available = False
            self._expanded = False
            self.toggle.blockSignals(True)
            self.toggle.setChecked(False)
            self.toggle.blockSignals(False)
            self._sync_visibility()
            return False
        span, body = parsed
        self._footprint_id = footprint_id
        self._current_span = span
        self._current_body = body
        self._available = True
        if clear_problem:
            self._expanded = False
        self._loading = True
        try:
            self.body_buttons[body].setChecked(True)
            for btn in self.body_buttons.values():
                btn.setEnabled(enabled)
            spans = axial_resistor_spans(body)
            if span not in spans:
                spans = tuple(sorted((*spans, span)))
            self.span_combo.clear()
            for holes in spans:
                self.span_combo.addItem(t("{count} holes").format(count=holes), holes)
            idx = self.span_combo.findData(span)
            if idx >= 0:
                self.span_combo.setCurrentIndex(idx)
            self.span_combo.setEnabled(enabled)
            self.toggle.blockSignals(True)
            self.toggle.setChecked(self._expanded)
            self.toggle.blockSignals(False)
            self._update_toggle_text()
        finally:
            self._loading = False
        self._sync_visibility()
        return True

    def _apply(self, span: int, body: AxialResistorBody) -> None:
        target = axial_resistor_id(span, body)
        if target == self._footprint_id:
            return
        problem = self._commit(target)
        self.problem.show_problem(problem or "")
        if problem:
            self.load(self._footprint_id, enabled=self.span_combo.isEnabled())

    def _on_body_id_clicked(self, index: int) -> None:
        if 0 <= index < len(self.BODIES):
            self._on_body_clicked(self.BODIES[index])

    def _on_body_clicked(self, body: AxialResistorBody) -> None:
        if self._loading or not self._footprint_id:
            return
        min_span = axial_resistor_spans(body)[0]
        self._apply(max(self._current_span, min_span), body)

    def _on_span_changed(self, index: int) -> None:
        if self._loading or not self._footprint_id or index < 0:
            return
        holes = self.span_combo.itemData(index)
        if isinstance(holes, int):
            self._apply(holes, self._current_body)


class _SegmentedPackageToggle:
    """Two-button segmented switch in Properties for switching a package variant in one step
    (e.g. TO-92 Inline/Staggered, or axial Flat/Standing). Hidden for every other part."""

    def __init__(
        self,
        parent: QWidget,
        form: QFormLayout,
        label: str,
        first_text: str,
        second_text: str,
        tooltip: str,
        resolve: Callable[[str], bool | None],
        target_for: Callable[[str, bool], str | None],
        commit: Callable[[str], str | None],
    ) -> None:
        self._form = form
        self._resolve = resolve
        self._target_for = target_for
        self._commit = commit
        self._footprint_id = ""
        self._loading = False

        self.widget, row = segments()
        self.widget.setParent(parent)
        self.group = QButtonGroup(parent)
        self.group.setExclusive(True)
        self.buttons: dict[bool, QToolButton] = {}
        for value, text, btn_id in ((False, first_text, 0), (True, second_text, 1)):
            button = segment(text, tooltip, self.widget)
            self.group.addButton(button, btn_id)
            row.addWidget(button)
            self.buttons[value] = button
        self.group.idClicked.connect(self._on_clicked)
        self.problem = _Problem()
        self._row = _add_field(form, label, self.widget, self.problem)
        self._set_visible(False)

    def _set_visible(self, shown: bool) -> None:
        self._form.setRowVisible(self._row, shown)
        self.widget.setVisible(shown)

    def load(self, footprint_id: str, *, enabled: bool = True, clear_problem: bool = False) -> bool:
        if clear_problem:
            self.problem.show_problem("")
        state = self._resolve(footprint_id)
        if state is None:
            self._footprint_id = ""
            self._set_visible(False)
            return False
        self._footprint_id = footprint_id
        self._loading = True
        try:
            self.buttons[state].setChecked(True)
            for btn in self.buttons.values():
                btn.setEnabled(enabled)
        finally:
            self._loading = False
        self._set_visible(True)
        return True

    def _on_clicked(self, btn_id: int) -> None:
        if self._loading or not self._footprint_id:
            return
        wanted = btn_id == 1
        target = self._target_for(self._footprint_id, wanted)
        if not target or target == self._footprint_id:
            return
        problem = self._commit(target)
        self.problem.show_problem(problem or "")
        if problem:
            self.load(self._footprint_id, enabled=self.buttons[False].isEnabled())


def _to92_staggered_state(footprint_id: str) -> bool | None:
    if footprint_id == "to92":
        return False
    if footprint_id == "to92-s":
        return True
    return None


def _to92_target(footprint_id: str, staggered: bool) -> str | None:
    if footprint_id not in ("to92", "to92-s"):
        return None
    return "to92-s" if staggered else "to92"


class _PartEditor(QWidget):
    """One placed part: what it is called, what it is, where it sits, what its leads are
    called and why it is there. Replaces Part Properties and Rename Part."""

    ROTATIONS: tuple[Rotation, ...] = (0, 90, 180, 270)

    def __init__(self, inspector: Inspector, actions: InspectorActions) -> None:
        super().__init__()
        self._inspector = inspector
        self._component: ComponentInstance | None = None
        self._document: PerfDocument | None = None
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])

        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        part_title_row = QHBoxLayout()
        part_title_row.setContentsMargins(0, 0, 0, 0)
        part_title_row.setSpacing(theme.SPACE["sm"])
        part_title_row.addWidget(self.title)
        part_title_row.addStretch(1)
        layout.addLayout(part_title_row)
        # What the part is, under what it is called and across the whole panel: beside its
        # own button it had two thirds of a column, and "Electrolytic capacitor, 5 mm" took
        # four lines of the tallest editor.
        self.package = _fact()
        layout.addWidget(self.package)

        form = _form()
        # Closer than the other forms: this is the tallest editor, and in a 720 px window it
        # has to end above the status bar in any system's font (one pixel over on macOS).
        form.setVerticalSpacing(theme.SPACE["xs"])
        self.ref = CommitLine(self._commit_ref)
        self.ref.setPlaceholderText("R1, C3, U2…")
        self.ref.setToolTip(
            t(
                "The designator the schematic uses. Every net this part is wired into "
                "follows the new name, so a rename is safe at any point."
            )
        )
        _add_field(form, t("Reference"), self.ref, self.ref.problem)
        self.value = CommitLine(self._commit_value)
        self.value.setPlaceholderText("10k, 100nF, NE555…")
        self.value.setToolTip(
            t(
                "What the part actually is. This is the column the build guide's bill of "
                "materials groups on, so a blank one becomes a line you cannot order."
            )
        )
        _add_field(form, t("Value"), self.value, self.value.problem)

        # The package, and Change beside it: another package or another part on the same
        # holes and the same nets. Greyed on a locked part, with the reason under it.
        package = QWidget()
        package_column = QVBoxLayout(package)
        package_column.setContentsMargins(0, 0, 0, 0)
        package_column.setSpacing(2)
        package_row = QHBoxLayout()
        package_row.setContentsMargins(0, 0, 0, 0)
        self.package_id = _row_fact()
        self.package_id.setFont(theme.mono_font(self.package_id.font()))
        self.change_part = QPushButton(t("Change…"))
        self.change_part.setProperty("compact", True)
        self.change_part.setToolTip(
            t("Another package or another part from the library, on the same holes and the "
              "same nets.")
        )
        self.change_part.clicked.connect(self._on_change_part)
        package_row.addWidget(self.package_id, 1)
        package_row.addWidget(self.change_part, 0, Qt.AlignmentFlag.AlignTop)
        package_column.addLayout(package_row)
        self.locked_note = QLabel(t("Locked: a new package would move its pins. Unlock it first."))
        self.locked_note.setWordWrap(True)
        theme.tone(self.locked_note, "warning")
        package_column.addWidget(self.locked_note)
        # A package the catalog has replaced (``footprints.SUPERSEDED_FOOTPRINTS``): said
        # here, and one press from the current one -- the same pins on the same holes, the
        # body where the real part's is. DRC says it too (``superseded-footprint``).
        self.older = QWidget()
        older_row = QHBoxLayout(self.older)
        older_row.setContentsMargins(0, 0, 0, 0)
        self.older_note = QLabel(t("An older package of this part."))
        self.older_note.setWordWrap(True)
        theme.tone(self.older_note, "warning")
        self.use_current = QPushButton(t("Use the Current Package"))
        self.use_current.setAutoDefault(False)
        self.use_current.clicked.connect(self._on_use_current)
        older_row.addWidget(self.older_note, 1)
        older_row.addWidget(self.use_current, 0, Qt.AlignmentFlag.AlignTop)
        package_column.addWidget(self.older)
        self.older_problem = _Problem()
        package_column.addWidget(self.older_problem)
        form.addRow(t("Package"), package)
        self._form = form
        self.pinout_card = _pinout_link()
        self.pinout_card.linkActivated.connect(lambda _href: self._on_pinout())
        form.addRow("", self.pinout_card)
        self.resistor_size = _ResistorSizeControls(self, form, self._commit_resistor_footprint)
        part_title_row.addWidget(self.resistor_size.toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        self.axial_mount = _SegmentedPackageToggle(
            self,
            form,
            t("Mount"),
            t("Flat"),
            t("Standing"),
            t("Lie the body flat across its holes, or stand it upright over one hole to save board space."),
            axial_standing_state,
            toggle_axial_standing,
            self._commit_resistor_footprint,
        )
        self.to92_leads = _SegmentedPackageToggle(
            self,
            form,
            t("Leads"),
            t("Inline"),
            t("Staggered"),
            t("TO-92 lead layout: all three legs in one row, or middle leg one row back."),
            _to92_staggered_state,
            _to92_target,
            self._commit_resistor_footprint,
        )

        self.pin1 = CommitLine(self._commit_pin1)
        self.pin1.setToolTip(t("The hole pin 1 is in. Type another to move the part there."))
        _add_field(form, t("Pin 1 at"), self.pin1, self.pin1.problem)

        turns, turn_row = segments()
        self.rotation = QButtonGroup(self)
        self.rotation.setExclusive(True)
        for degrees in self.ROTATIONS:
            button = segment(f"{degrees}°")
            self.rotation.addButton(button, degrees)
            turn_row.addWidget(button)
        self.rotation_problem = _Problem()
        self.rotation.idClicked.connect(self._commit_rotation)
        _add_field(form, t("Rotation"), turns, self.rotation_problem)

        # Which face it stands on, in the words a label's face is chosen in: a part under
        # the board is put in from underneath, turned over (Shift+M does the same).
        faces, face_row = segments()
        self.face = QButtonGroup(self)
        self.face.setExclusive(True)
        self.face_buttons: dict[BoardSide, QToolButton] = {}
        for value, label in _faces():
            face_button = segment(label)
            self.face.addButton(face_button)
            self.face_buttons[value] = face_button
            face_button.clicked.connect(lambda _checked=False, v=value: self._commit_face(v))
            face_row.addWidget(face_button)
        faces.setToolTip(
            t("A part on the solder side is put in from underneath, turned over, so it is "
              "mirrored; its leads are soldered on the component side.")
        )
        self.face_problem = _Problem()
        _add_field(form, t("Face"), faces, self.face_problem)

        self.mirrored = QCheckBox(t("Mirrored"))
        self.mirrored.toggled.connect(self._commit_mirrored)
        self.locked = QCheckBox(t("Locked"))
        self.locked.setToolTip(t("locked — Rearrange leaves it where it is"))
        self.locked.toggled.connect(self._commit_locked)
        self.flags_problem = _Problem()
        flags = QWidget()
        flag_column = QVBoxLayout(flags)
        flag_column.setContentsMargins(0, 0, 0, 0)
        flag_column.setSpacing(2)
        flag_row = QHBoxLayout()
        flag_row.setContentsMargins(0, 0, 0, 0)
        flag_row.setSpacing(theme.SPACE["lg"])
        flag_row.addWidget(self.mirrored)
        flag_row.addWidget(self.locked)
        flag_row.addStretch(1)
        flag_column.addLayout(flag_row)
        flag_column.addWidget(self.flags_problem)
        form.addRow("", flags)

        self.facts = _row_fact()
        form.addRow(t("Height"), self.facts)
        layout.addLayout(form)

        # A header something plugs into on its cable says so, in the build guide's words
        # (``guide.CABLED_MODULE``): the module is not on the board, and the names below
        # are its leads.
        self.cabled = QLabel()
        self.cabled.setWordWrap(True)
        theme.tone(self.cabled, "secondary")
        self.cabled.hide()
        layout.addWidget(self.cabled)

        # What its leads are called and what it is, when its package cannot say: committed
        # as they are changed, each change one step.
        self.pinout = PinoutEditor()
        _narrow(self.pinout.symbol)
        self.pinout.symbol.currentIndexChanged.connect(self._commit_pinout)
        self.pinout.table.itemChanged.connect(self._commit_pinout)
        self.pinout_problem = _Problem()
        layout.addWidget(self.pinout)
        layout.addWidget(self.pinout_problem)

        notes = _form()
        self.note = note_editor("")
        self.note.installEventFilter(self)
        self.note_problem = _Problem()
        _add_field(notes, t("Note"), self.note, self.note_problem)
        layout.addLayout(notes)

        layout.addLayout(_action_row(_wire_selection(actions), _action_button(actions.delete)))

    # -- reading the document --

    def _on_use_current(self) -> None:
        component = self._component
        superseded = SUPERSEDED_FOOTPRINTS.get(component.footprint_id) if component else None
        if component is None or superseded is None:
            return
        self.older_problem.show_problem(
            self._inspector.dispatch(
                "component.update",
                UpdateComponentPayload(id=component.id, footprint_id=superseded[0]),
            )
            or ""
        )

    def _on_pinout(self) -> None:
        component = self._component
        if component is None:
            return
        card = self._inspector.hooks.pinout_card(component.footprint_id, component.value)
        if card is not None:
            self._inspector.hooks.show_pinout(card)

    def load(self, document: PerfDocument, component: ComponentInstance) -> None:
        another = self._component is None or self._component.id != component.id
        self._document = document
        self._component = component
        footprint = self._inspector.lookup(component.footprint_id)
        self._loading = True
        try:
            self.title.setText(theme.heading(component.ref))
            self.ref.show_value(component.ref)
            self.value.setPlaceholderText(value_placeholder(component.ref))
            self.value.show_value(component.value)
            name = footprint_label(footprint.name) if footprint is not None else component.footprint_id
            self.package.setText(name)
            self.package.setVisible(name.casefold() != component.footprint_id.casefold())
            self.package_id.setText(_package_id(component.footprint_id, name))
            self.resistor_size.load(
                component.footprint_id, enabled=not component.locked, clear_problem=another
            )
            self.axial_mount.load(
                component.footprint_id, enabled=not component.locked, clear_problem=another
            )
            self.to92_leads.load(
                component.footprint_id, enabled=not component.locked, clear_problem=another
            )
            self.change_part.setEnabled(not component.locked)
            self.locked_note.setVisible(component.locked)
            has_pinout = (
                self._inspector.hooks.pinout_card(component.footprint_id, component.value)
                is not None
            )
            self._form.setRowVisible(self.pinout_card, has_pinout)
            self.pinout_card.setVisible(has_pinout)
            superseded = SUPERSEDED_FOOTPRINTS.get(component.footprint_id)
            self.older.setVisible(superseded is not None)
            self.use_current.setEnabled(not component.locked)
            if superseded is not None:
                # Why, in the engine's words: what was wrong with the package it is on.
                self.older_note.setToolTip(say(superseded[1]))
            if another:
                self.older_problem.show_problem("")
            self.pin1.show_value(format_hole(component.anchor, document.board))
            button = self.rotation.button(component.rotation)
            if button is not None:
                button.setChecked(True)
            self.mirrored.setChecked(component.mirrored)
            # Under the board it is mirrored by being turned over; unmirrored there it is a
            # part nobody can put in, which the engine refuses.
            self.mirrored.setEnabled(component.side == "top")
            self.face_buttons[component.side].setChecked(True)
            self.face_buttons["bottom"].setEnabled(
                component.side == "bottom" or not is_breadboard(document.board)
            )
            self.locked.setChecked(component.locked)
            self.facts.setText(
                f"{footprint.body_height:.1f} mm" if footprint is not None else "?"
            )
            cabled = footprint is not None and plugs_in_on_a_cable(component, footprint)
            self.cabled.setVisible(cabled)
            if cabled:
                say_it = phrasebook(guide_language(language()))
                self.cabled.setText(say_it(CABLED_MODULE, module=component.value.strip()))
            if another:
                self.pinout.say("")
                for problem in (self.rotation_problem, self.flags_problem, self.pinout_problem,
                                self.note_problem, self.face_problem):
                    problem.show_problem("")
            editing_names = self.pinout.table.hasFocus() or self.pinout.symbol.hasFocus()
            if another or not editing_names:
                self.pinout.set_part(footprint, component.pin_names, component.symbol)
            if not self.note.hasFocus() or another:
                self.note.setPlainText(component.note)
        finally:
            self._loading = False

    # -- committing --

    def _update(self, payload: UpdateComponentPayload) -> str | None:
        return self._inspector.dispatch("component.update", payload)

    def _commit_resistor_footprint(self, footprint_id: str) -> str | None:
        component = self._component
        if component is None:
            return None
        return self._update(UpdateComponentPayload(id=component.id, footprint_id=footprint_id))

    def _commit_ref(self, typed: str) -> str | None:
        component = self._component
        if component is None:
            return None
        if not typed:
            return t("Every part is identified by its reference, so it cannot be blank.")
        return self._update(UpdateComponentPayload(id=component.id, ref=typed))

    def _commit_value(self, typed: str) -> str | None:
        """The value, and the pinout a value brings, in ONE step: BC547 typed over 2N3904
        on a TO-92 is the same transistor soldered the other way round otherwise."""
        component = self._component
        if component is None:
            return None
        footprint = self._inspector.lookup(component.footprint_id)
        self._loading = True
        try:
            self.pinout.follow_value(footprint, component.value, typed)
        finally:
            self._loading = False
        names, symbol = self.pinout.values()
        payload = UpdateComponentPayload(id=component.id, value=typed)
        if names != component.pin_names:
            payload = dataclasses.replace(payload, pin_names=names)
        if symbol != component.symbol:
            payload = dataclasses.replace(payload, symbol=symbol)
        return self._update(payload)

    def _commit_pin1(self, typed: str) -> str | None:
        component, document = self._component, self._document
        if component is None or document is None:
            return None
        try:
            hole = parse_hole(typed, document.board)
        except ValueError:
            return t("{hole} is not a hole on this board.").format(hole=typed)
        if hole == component.anchor:
            return None
        return self._inspector.dispatch(
            "component.move", MoveComponentPayload(id=component.id, anchor=hole)
        )

    def _commit_rotation(self, degrees: int) -> None:
        component = self._component
        if self._loading or component is None or degrees == component.rotation:
            return
        problem = self._inspector.dispatch(
            "component.rotate",
            RotateComponentPayload(id=component.id, rotation=_rotation(degrees)),
        )
        self.rotation_problem.show_problem(problem or "")
        if problem:
            self._put_back()

    def _commit_face(self, side: BoardSide) -> None:
        component = self._component
        if self._loading or component is None or side == component.side:
            return
        problem = self._inspector.dispatch(
            "component.setSide", SetComponentSidePayload(id=component.id, side=side)
        )
        self.face_problem.show_problem(problem or "")
        if problem:
            self._put_back()

    def _commit_mirrored(self, mirrored: bool) -> None:
        component = self._component
        if self._loading or component is None or mirrored == component.mirrored:
            return
        problem = self._inspector.dispatch(
            "component.mirror", MirrorComponentPayload(id=component.id, mirrored=mirrored)
        )
        self.flags_problem.show_problem(problem or "")
        if problem:
            self._put_back()

    def _commit_locked(self, locked: bool) -> None:
        component = self._component
        if self._loading or component is None or locked == component.locked:
            return
        problem = self._update(UpdateComponentPayload(id=component.id, locked=locked))
        self.flags_problem.show_problem(problem or "")
        if problem:
            self._put_back()

    def _commit_pinout(self, *_args: object) -> None:
        component = self._component
        if self._loading or component is None:
            return
        names, symbol = self.pinout.values()
        if (names, symbol) == (component.pin_names, component.symbol):
            return
        payload = UpdateComponentPayload(id=component.id)
        if names != component.pin_names:
            payload = dataclasses.replace(payload, pin_names=names)
        if symbol != component.symbol:
            payload = dataclasses.replace(payload, symbol=symbol)
        self.pinout_problem.show_problem(self._update(payload) or "")

    def _commit_note(self) -> None:
        component = self._component
        if self._loading or component is None:
            return
        typed = self.note.toPlainText().strip()
        if typed == component.note:
            return
        problem = self._update(UpdateComponentPayload(id=component.id, note=typed))
        self.note_problem.show_problem(problem or "")

    def _put_back(self) -> None:
        """A refused toggle shows the document's state again, not the one refused."""
        if self._document is not None and self._component is not None:
            self.load(self._document, self._component)

    def _on_change_part(self) -> None:
        if self._component is not None:
            self._inspector.hooks.change_part(self._component.id)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.note and event.type() == QEvent.Type.FocusOut:
            self._commit_note()
        return super().eventFilter(watched, event)


# -- one part still only in the design ------------------------------------------------------


class _DesignPartEditor(QWidget):
    """A part drawn on the sheet and not on the board yet: the same reference, value,
    package, pin names and note as a placed part, through ``part.update``, and where a
    placed part has its hole, "not on the board yet" and Place on the Board. Replaces the
    sheet's Edit a Part and Rename; Change... beside the package is the library still."""

    def __init__(self, inspector: Inspector, actions: InspectorActions) -> None:
        super().__init__()
        self._inspector = inspector
        self._part: SchematicPart | None = None
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.package = _fact()
        self.where = _fact(t("In the design, not on the board yet."))
        theme.tone(self.where, "tertiary")
        heading = QVBoxLayout()
        heading.setSpacing(2)
        design_title_row = QHBoxLayout()
        design_title_row.setContentsMargins(0, 0, 0, 0)
        design_title_row.setSpacing(theme.SPACE["sm"])
        design_title_row.addWidget(self.title)
        design_title_row.addStretch(1)
        heading.addLayout(design_title_row)
        heading.addWidget(self.package)
        heading.addWidget(self.where)
        layout.addLayout(heading)

        form = _form()
        self.ref = CommitLine(self._commit_ref)
        self.ref.setPlaceholderText("R1, C3, U2…")
        _add_field(form, t("Reference"), self.ref, self.ref.problem)
        self.value = CommitLine(self._commit_value)
        self.value.setPlaceholderText("10k, 100nF, NE555…")
        _add_field(form, t("Value"), self.value, self.value.problem)
        package = QWidget()
        package_row = QHBoxLayout(package)
        package_row.setContentsMargins(0, 0, 0, 0)
        self.package_id = _row_fact()
        self.package_id.setFont(theme.mono_font(self.package_id.font()))
        self.change_part = QPushButton(t("Change…"))
        self.change_part.setProperty("compact", True)
        self.change_part.setToolTip(
            t("Another package or another part from the library, on the same holes and the "
              "same nets.")
        )
        self.change_part.clicked.connect(self._on_change_part)
        package_row.addWidget(self.package_id, 1)
        package_row.addWidget(self.change_part, 0, Qt.AlignmentFlag.AlignTop)
        form.addRow(t("Package"), package)
        self._form = form
        self.pinout_card = _pinout_link()
        self.pinout_card.linkActivated.connect(lambda _href: self._on_pinout())
        form.addRow("", self.pinout_card)
        self.resistor_size = _ResistorSizeControls(self, form, self._commit_resistor_footprint)
        design_title_row.addWidget(self.resistor_size.toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        self.axial_mount = _SegmentedPackageToggle(
            self,
            form,
            t("Mount"),
            t("Flat"),
            t("Standing"),
            t("Lie the body flat across its holes, or stand it upright over one hole to save board space."),
            axial_standing_state,
            toggle_axial_standing,
            self._commit_resistor_footprint,
        )
        self.to92_leads = _SegmentedPackageToggle(
            self,
            form,
            t("Leads"),
            t("Inline"),
            t("Staggered"),
            t("TO-92 lead layout: all three legs in one row, or middle leg one row back."),
            _to92_staggered_state,
            _to92_target,
            self._commit_resistor_footprint,
        )
        layout.addLayout(form)

        self.pinout = PinoutEditor()
        _narrow(self.pinout.symbol)
        self.pinout.symbol.currentIndexChanged.connect(self._commit_pinout)
        self.pinout.table.itemChanged.connect(self._commit_pinout)
        self.pinout_problem = _Problem()
        layout.addWidget(self.pinout)
        layout.addWidget(self.pinout_problem)

        notes = _form()
        self.note = note_editor("")
        self.note.installEventFilter(self)
        self.note_problem = _Problem()
        _add_field(notes, t("Note"), self.note, self.note_problem)
        layout.addLayout(notes)

        layout.addLayout(_action_row(_action_button(actions.place_design), _action_button(actions.remove_design)))

    def _on_pinout(self) -> None:
        part = self._part
        if part is None:
            return
        card = self._inspector.hooks.pinout_card(part.footprint_id, part.value)
        if card is not None:
            self._inspector.hooks.show_pinout(card)

    def load(self, part: SchematicPart) -> None:
        another = self._part is None or self._part.id != part.id
        self._part = part
        footprint = self._inspector.lookup(part.footprint_id)
        self._loading = True
        try:
            self.title.setText(theme.heading(part.ref))
            self.ref.show_value(part.ref)
            self.value.setPlaceholderText(value_placeholder(part.ref))
            self.value.show_value(part.value)
            name = footprint_label(footprint.name) if footprint is not None else part.footprint_id
            self.package.setText(name)
            self.package.setVisible(name.casefold() != part.footprint_id.casefold())
            self.package_id.setText(_package_id(part.footprint_id, name))
            self.resistor_size.load(part.footprint_id, enabled=True, clear_problem=another)
            self.axial_mount.load(part.footprint_id, enabled=True, clear_problem=another)
            self.to92_leads.load(part.footprint_id, enabled=True, clear_problem=another)
            self.pinout_card.setVisible(
                self._inspector.hooks.pinout_card(part.footprint_id, part.value) is not None
            )
            if another:
                self.pinout.say("")
                for problem in (self.pinout_problem, self.note_problem):
                    problem.show_problem("")
            editing_names = self.pinout.table.hasFocus() or self.pinout.symbol.hasFocus()
            if another or not editing_names:
                self.pinout.set_part(footprint, part.pin_names, part.symbol)
            if another or not self.note.hasFocus():
                self.note.setPlainText(part.note)
        finally:
            self._loading = False

    def _update(self, payload: UpdatePartPayload) -> str | None:
        return self._inspector.dispatch("part.update", payload)

    def _commit_resistor_footprint(self, footprint_id: str) -> str | None:
        part = self._part
        if part is None:
            return None
        return self._update(UpdatePartPayload(id=part.id, footprint_id=footprint_id))

    def _commit_ref(self, typed: str) -> str | None:
        part = self._part
        if part is None:
            return None
        if not typed:
            return t("Every part is identified by its reference, so it cannot be blank.")
        return self._update(UpdatePartPayload(id=part.id, ref=typed))

    def _commit_value(self, typed: str) -> str | None:
        """The value and the pinout it brings, in one step, as on a placed part."""
        part = self._part
        if part is None:
            return None
        footprint = self._inspector.lookup(part.footprint_id)
        self._loading = True
        try:
            self.pinout.follow_value(footprint, part.value, typed)
        finally:
            self._loading = False
        names, symbol = self.pinout.values()
        payload = UpdatePartPayload(id=part.id, value=typed)
        if names != part.pin_names:
            payload = dataclasses.replace(payload, pin_names=names)
        if symbol != part.symbol:
            payload = dataclasses.replace(payload, symbol=symbol)
        return self._update(payload)

    def _commit_pinout(self, *_args: object) -> None:
        part = self._part
        if self._loading or part is None:
            return
        names, symbol = self.pinout.values()
        if (names, symbol) == (part.pin_names, part.symbol):
            return
        payload = UpdatePartPayload(id=part.id)
        if names != part.pin_names:
            payload = dataclasses.replace(payload, pin_names=names)
        if symbol != part.symbol:
            payload = dataclasses.replace(payload, symbol=symbol)
        self.pinout_problem.show_problem(self._update(payload) or "")

    def _commit_note(self) -> None:
        part = self._part
        if self._loading or part is None:
            return
        typed = self.note.toPlainText().strip()
        if typed == part.note:
            return
        self.note_problem.show_problem(
            self._update(UpdatePartPayload(id=part.id, note=typed)) or ""
        )

    def _on_change_part(self) -> None:
        if self._part is not None:
            self._inspector.hooks.change_design_part(self._part.id)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.note and event.type() == QEvent.Type.FocusOut:
            self._commit_note()
        return super().eventFilter(watched, event)


# -- several parts on the board --------------------------------------------------------------


class _PartsEditor(QWidget):
    """Several placed parts: one value typed once for all of them -- five resistors placed,
    then "10k" -- their lock, and what turns or removes them together. Each is ONE command
    (``component.updateMany``, ``component.lockMany`` and the window's own group Rotate,
    Mirror and Delete), so one undo step puts the whole edit back."""

    def __init__(self, inspector: Inspector, actions: InspectorActions) -> None:
        super().__init__()
        self._inspector = inspector
        self._components: tuple[ComponentInstance, ...] = ()
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.refs = _fact()
        heading = QVBoxLayout()
        heading.setSpacing(2)
        heading.addWidget(self.title)
        heading.addWidget(self.refs)
        layout.addLayout(heading)

        form = _form()
        self.value = CommitLine(self._commit_value)
        self.value.setToolTip(
            t("Typed once, given to every part selected, as one step to undo.")
        )
        _add_field(form, t("Value"), self.value, self.value.problem)
        self.package = _fact()
        form.addRow(t("Package"), self.package)
        self._form = form
        # Three states: all locked, none, or some -- and a click locks them all, or, when
        # they all are, unlocks them all, which is what "lock these" means.
        self.locked = QCheckBox(t("Locked"))
        self.locked.setToolTip(t("locked — Rearrange leaves it where it is"))
        self.locked.setTristate(True)
        self.locked.clicked.connect(self._commit_locked)
        self.locked_problem = _Problem()
        flags = QWidget()
        flag_column = QVBoxLayout(flags)
        flag_column.setContentsMargins(0, 0, 0, 0)
        flag_column.setSpacing(2)
        flag_column.addWidget(self.locked)
        flag_column.addWidget(self.locked_problem)
        form.addRow("", flags)
        layout.addLayout(form)

        layout.addLayout(
            _action_row(
                _action_button(actions.rotate, t("Rotate")), _action_button(actions.mirror)
            )
        )
        wiring = _action_row(_wire_selection(actions))
        if actions.align_menu is not None:
            align_btn = QToolButton()
            align_btn.setObjectName("alignMenuBtn")
            align_btn.setProperty("boxed", True)
            align_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            align_btn.setText(t("Align"))
            align_btn.setToolTip(t("Align or evenly distribute the selected parts on the board."))
            align_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            align_btn.setMenu(actions.align_menu)
            wiring.addWidget(align_btn)
        layout.addLayout(wiring)
        layout.addLayout(_action_row(_action_button(actions.delete)))

    def load(self, document: PerfDocument, components: tuple[ComponentInstance, ...]) -> None:
        another = {c.id for c in components} != {c.id for c in self._components}
        self._components = components
        self._loading = True
        try:
            self.title.setText(theme.heading(t("{count} selected").format(count=len(components))))
            self.refs.setText(", ".join(c.ref for c in components))
            values = {c.value for c in components}
            # "Mixed" where the values differ: typing sets all of them.
            self.value.setPlaceholderText(t("Mixed") if len(values) > 1 else "")
            self.value.show_value(next(iter(values)) if len(values) == 1 else "")
            if another and not self.value.isModified():
                self.value.problem.show_problem("")
            footprints = {c.footprint_id for c in components}
            footprint = (
                self._inspector.lookup(next(iter(footprints))) if len(footprints) == 1 else None
            )
            self.package.setText(
                f"{footprint_label(footprint.name)}  ({footprint.id})" if footprint else ""
            )
            self._form.setRowVisible(self.package, footprint is not None)
            locked = [c.locked for c in components]
            self.locked.setCheckState(
                Qt.CheckState.Checked
                if all(locked)
                else Qt.CheckState.Unchecked
                if not any(locked)
                else Qt.CheckState.PartiallyChecked
            )
            if another:
                self.locked_problem.show_problem("")
        finally:
            self._loading = False

    def _commit_value(self, typed: str) -> str | None:
        """One value for every part, and each part the pinout that value brings to ITS
        package, as typing it on that part alone would."""
        if not self._components or not typed:
            return None
        updates = []
        for component in self._components:
            update = UpdateComponentPayload(id=component.id, value=typed)
            part = pinout_for_retyped_value(
                component.footprint_id, component.value, typed, dict(component.pin_names)
            )
            if part is not None:
                if part.pin_names != component.pin_names:
                    update = dataclasses.replace(update, pin_names=part.pin_names)
                if part.symbol != component.symbol:
                    update = dataclasses.replace(update, symbol=part.symbol)
            updates.append(update)
        return self._inspector.dispatch(
            "component.updateMany", UpdateComponentsPayload(updates=tuple(updates))
        )

    def _commit_locked(self) -> None:
        if self._loading or not self._components:
            return
        locking = not all(c.locked for c in self._components)
        problem = self._inspector.dispatch(
            "component.lockMany",
            LockComponentsPayload(ids=tuple(c.id for c in self._components), locked=locking),
        )
        self.locked_problem.show_problem(problem or "")


# -- the part about to be placed --------------------------------------------------------------


class _PlacingEditor(QWidget):
    """A library part armed for placing: what it is, and the value each part placed from it
    gets. Typed once and kept, because a board is placed in runs -- five 10k resistors, then
    three 100nF -- and it is typed where every other value is. It was a field of its own
    under the library's filter, the most misread control in the window: it looked like a
    second search box. Not a command: it is the value the NEXT part is placed with."""

    def __init__(self, inspector: Inspector) -> None:
        super().__init__()
        self._inspector = inspector
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.line = _fact(t("Click the board where pin 1 goes. Esc cancels."))
        heading = QVBoxLayout()
        heading.setSpacing(2)
        heading.addWidget(self.title)
        heading.addWidget(self.line)
        layout.addLayout(heading)
        form = _form()
        self.value = QLineEdit()
        self.value.setPlaceholderText("10k, 100nF, NE555…")
        self.value.setClearButtonEnabled(True)
        self.value.setToolTip(
            t(
                "Given to each part as it is placed. Leave it blank and the part is placed "
                "without one; F2 sets it afterwards either way."
            )
        )
        form.addRow(t("Value"), self.value)
        layout.addLayout(form)

    def load(self, footprint_id: str) -> None:
        footprint = self._inspector.lookup(footprint_id)
        name = footprint_label(footprint.name) if footprint is not None else footprint_id
        self.title.setText(theme.heading(name))


# -- a net ---------------------------------------------------------------------------------------


class _NetEditor(QWidget):
    """One net: its name, its class, and what it carries -- the only place a board can be
    told it is carrying two amps, which wakes DRC's current-capacity rule and picks the
    wire gauge on the build guide's cut list. Replaces NetDialog and Rename Net."""

    def __init__(self, inspector: Inspector, actions: InspectorActions) -> None:
        super().__init__()
        self._inspector = inspector
        self._net: Net | None = None
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.title.setWordWrap(True)
        layout.addWidget(self.title)

        form = _form()
        self.name = CommitLine(self._commit_name)
        self.name.setPlaceholderText("GND, +5V, OUT…")
        _add_field(form, t("Name"), self.name, self.name.problem)

        classes, class_row = segments()
        self.net_class = QButtonGroup(self)
        self.net_class.setExclusive(True)
        self._class_buttons: dict[NetClass, QToolButton] = {}
        for value, description, label in NET_CLASSES:
            button = segment(bare(t(label)), t(description))
            button.clicked.connect(lambda _checked=False, v=value: self._commit_class(v))
            self.net_class.addButton(button)
            self._class_buttons[value] = button
            class_row.addWidget(button)
        self.class_problem = _Problem()
        _add_field(form, t("Class"), classes, self.class_problem)

        # Which face Auto-wire lays the net on: shown only on a board with pads on the
        # component side, since anywhere else there is one face and nothing to choose.
        faces = QWidget()
        face_column = QVBoxLayout(faces)
        face_column.setContentsMargins(0, 0, 0, 0)
        face_column.setSpacing(4)
        face_frame, face_row = segments()
        face_column.addWidget(face_frame)
        self.net_face = QButtonGroup(self)
        self.net_face.setExclusive(True)
        self._face_buttons: dict[BoardSide | None, QToolButton] = {}
        # The part's own words for a face (``_faces``): the menu's "Component Side" and
        # "Solder Side" were wider than the panel, which grew by them and moved the board.
        short = dict(_faces())
        for side, label, _accelerated, description in NET_FACES:
            button = segment(t(label) if side is None else short[side], t(description))
            button.clicked.connect(lambda _checked=False, v=side: self._commit_face(v))
            self.net_face.addButton(button)
            self._face_buttons[side] = button
            face_row.addWidget(button)
        # Under the buttons, what the face came to: a Face set and nothing said about
        # it looked ignored (#14), above all when the copper was already laid.
        self.face_said = _fact()
        face_column.addWidget(self.face_said)
        self.redo_face = _NetButton()
        self.redo_face.setToolTip(
            t("Takes up this net's copper and wires it again with its Face as it is "
              "set. Asked first; one Ctrl+Z puts it back.")
        )
        self.redo_face.clicked.connect(self._redo_for_face)
        face_column.addWidget(self.redo_face, 0, Qt.AlignmentFlag.AlignLeft)
        self.face_problem = _Problem()
        self._form = form
        self._face_row = form.rowCount()
        _add_field(form, t("Face"), faces, self.face_problem)

        # Blank is "not stated", which is a different thing from zero.
        self.current = NumberBox()
        self.current.setRange(0.0, 100.0)
        self.current.setDecimals(2)
        self.current.setSingleStep(0.1)
        self.current.setSuffix(" A")
        self.current.setSpecialValueText(t("not stated"))
        self.current.setToolTip(
            t(
                "Wakes DRC's current-capacity rule and picks the wire gauge on the build "
                "guide's cut list. Nothing else in the application can set it."
            )
        )
        self.current.editingFinished.connect(self._commit_current)
        self.current_problem = _Problem()
        _add_field(form, t("Current"), self.current, self.current_problem)

        # A -12 V rail is an ordinary value, which is why a voltage needs its own tick.
        voltage = QWidget()
        # The value under its tick, and only once it is ticked: beside it the two were wider
        # than the panel.
        voltage_column = QVBoxLayout(voltage)
        voltage_column.setContentsMargins(0, 0, 0, 0)
        voltage_column.setSpacing(theme.SPACE["sm"])
        self.voltage_stated = QCheckBox(t("state a voltage"))
        self.voltage = NumberBox()
        self.voltage.setRange(-1000.0, 1000.0)
        self.voltage.setDecimals(1)
        self.voltage.setSuffix(" V")
        self.voltage.setToolTip(
            t(
                "Wakes DRC's creepage rule above the mains threshold. A -12 V rail is an "
                "ordinary value here, which is why it needs its own tick rather than a zero."
            )
        )
        self.voltage_stated.toggled.connect(self._commit_voltage)
        self.voltage.editingFinished.connect(self._commit_voltage)
        self.voltage_stated.setMinimumHeight(ROW_HEIGHT)
        voltage_column.addWidget(self.voltage_stated)
        voltage_column.addWidget(self.voltage)
        self.voltage_problem = _Problem()
        _add_field(form, t("Voltage"), voltage, self.voltage_problem)

        self.pins = _fact()
        form.addRow(t("Pins"), self.pins)
        layout.addLayout(form)

        layout.addLayout(_action_row(_action_button(actions.add_pins), _action_button(actions.delete_net)))

    def load(self, document: PerfDocument, net: Net) -> None:
        another = self._net is None or self._net.id != net.id
        self._net = net
        self._loading = True
        try:
            # A long name may break after an underscore: a net's name has no spaces.
            self.title.setText(theme.heading(net.name.replace("_", "_\u200b")))
            self.name.show_value(net.name)
            self._class_buttons[net.net_class].setChecked(True)
            self._face_buttons[net.preferred_side].setChecked(True)
            self._form.setRowVisible(
                self._face_row, has_component_side_copper(document.board)
            )
            said, redo = self._inspector.hooks.face_said(net.id)
            self.face_said.setText(said)
            self.face_said.setVisible(bool(said))
            self.redo_face.setText(t("Redo Wiring of {net}").format(net=net.name))
            self.redo_face.setVisible(redo)
            if not self.current.hasFocus():
                self.current.setValue(net.current_a if net.current_a is not None else 0.0)
            self.voltage_stated.setChecked(net.voltage_v is not None)
            self.voltage.setVisible(net.voltage_v is not None)
            if net.voltage_v is not None and not self.voltage.hasFocus():
                self.voltage.setValue(net.voltage_v)
            self.pins.setText(
                ", ".join(f"{node.component_ref}.{node.pin}" for node in net.nodes) or "—"
            )
            if another:
                for problem in (self.class_problem, self.face_problem, self.current_problem,
                                self.voltage_problem):
                    problem.show_problem("")
        finally:
            self._loading = False

    def _update(self, payload: UpdateNetPayload) -> str | None:
        return self._inspector.dispatch("net.update", payload)

    def _commit_name(self, typed: str) -> str | None:
        """The name, and the class with it by the rule a label on the sheet keeps too
        (``commands.rename_net_payload``)."""
        net = self._net
        if net is None:
            return None
        return self._update(rename_net_payload(net, typed))

    def _commit_class(self, value: NetClass) -> None:
        net = self._net
        if self._loading or net is None or value == net.net_class:
            return
        self.class_problem.show_problem(
            self._update(UpdateNetPayload(id=net.id, net_class=value)) or ""
        )

    def _commit_face(self, side: BoardSide | None) -> None:
        net = self._net
        if self._loading or net is None or side == net.preferred_side:
            return
        self.face_problem.show_problem(
            self._update(UpdateNetPayload(id=net.id, preferred_side=side)) or ""
        )

    def _redo_for_face(self) -> None:
        if self._net is not None:
            self._inspector.hooks.net_wiring("redo", self._net.id)

    def _commit_current(self) -> None:
        net = self._net
        if self._loading or net is None:
            return
        value = self.current.value()
        wanted = value if value > 0 else None
        if wanted == net.current_a:
            return
        self.current_problem.show_problem(
            self._update(UpdateNetPayload(id=net.id, current_a=wanted)) or ""
        )

    def _commit_voltage(self, *_args: object) -> None:
        net = self._net
        if self._loading or net is None:
            return
        stated = self.voltage_stated.isChecked()
        self.voltage.setVisible(stated)
        wanted = self.voltage.value() if stated else None
        if wanted == net.voltage_v:
            return
        self.voltage_problem.show_problem(
            self._update(UpdateNetPayload(id=net.id, voltage_v=wanted)) or ""
        )


# -- a label written on the board -----------------------------------------------------------


def _rotation(degrees: int) -> Rotation:
    return 90 if degrees == 90 else 180 if degrees == 180 else 270 if degrees == 270 else 0


class _BoardNoteEditor(QWidget):
    """A label written on the board: what it says, how tall, which way and on which face.
    Replaces the Board Label dialog, and Add Label Here writes one and puts the keyboard in
    its text."""

    def __init__(self, inspector: Inspector, actions: InspectorActions) -> None:
        super().__init__()
        self._inspector = inspector
        self._note: BoardNote | None = None
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel(theme.heading(t("Board Label")))
        self.title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.title)

        form = _form()
        self.text = CommitLine(self._commit_text)
        self.text.setPlaceholderText(t("What to write on the board: MOTOR 24V, CAN →…"))
        _add_field(form, t("Text"), self.text, self.text.problem)
        self.text_height = NumberBox()
        self.text_height.setRange(0.5, 10.0)
        self.text_height.setSingleStep(0.25)
        self.text_height.setDecimals(2)
        self.text_height.setSuffix(" mm")
        self.text_height.editingFinished.connect(self._commit_size)
        self.size_problem = _Problem()
        _add_field(form, t("Height"), self.text_height, self.size_problem)

        turns, turn_row = segments()
        self.rotation = QButtonGroup(self)
        self.rotation.setExclusive(True)
        for degrees in (0, 90, 180, 270):
            button = segment(f"{degrees}°")
            self.rotation.addButton(button, degrees)
            turn_row.addWidget(button)
        self.rotation.idClicked.connect(self._commit_rotation)
        self.rotation_problem = _Problem()
        _add_field(form, t("Rotation"), turns, self.rotation_problem)

        faces, face_row = segments()
        self.face = QButtonGroup(self)
        self.face.setExclusive(True)
        self._face_buttons: dict[BoardSide, QToolButton] = {}
        for value, label in _faces():
            face_button = segment(label)
            self.face.addButton(face_button)
            self._face_buttons[value] = face_button
            face_button.clicked.connect(lambda _checked=False, v=value: self._commit_face(v))
            face_row.addWidget(face_button)
        faces.setToolTip(
            t("A label on the solder side is written where the wiring is checked, and reads "
              "the right way round from underneath.")
        )
        self.face_problem = _Problem()
        _add_field(form, t("Face"), faces, self.face_problem)
        layout.addLayout(form)

        layout.addLayout(_action_row(_action_button(actions.delete)))

    def load(self, note: BoardNote) -> None:
        another = self._note is None or self._note.id != note.id
        self._note = note
        self._loading = True
        try:
            self.text.show_value(note.text)
            if not self.text_height.hasFocus():
                self.text_height.setValue(note.size_mm)
            button = self.rotation.button(note.rotation)
            if button is not None:
                button.setChecked(True)
            self._face_buttons[note.side].setChecked(True)
            if another:
                for problem in (self.size_problem, self.rotation_problem, self.face_problem):
                    problem.show_problem("")
        finally:
            self._loading = False

    def _update(self, payload: UpdateBoardNotePayload) -> str | None:
        return self._inspector.dispatch("board.note.update", payload)

    def _commit_text(self, typed: str) -> str | None:
        note = self._note
        if note is None:
            return None
        return self._update(UpdateBoardNotePayload(id=note.id, text=typed))

    def _commit_size(self) -> None:
        note = self._note
        if self._loading or note is None or self.text_height.value() == note.size_mm:
            return
        self.size_problem.show_problem(
            self._update(UpdateBoardNotePayload(id=note.id, size_mm=self.text_height.value())) or ""
        )

    def _commit_rotation(self, degrees: int) -> None:
        note = self._note
        if self._loading or note is None or degrees == note.rotation:
            return
        self.rotation_problem.show_problem(
            self._update(UpdateBoardNotePayload(id=note.id, rotation=_rotation(degrees))) or ""
        )

    def _commit_face(self, side: BoardSide) -> None:
        note = self._note
        if self._loading or note is None or side == note.side:
            return
        self.face_problem.show_problem(
            self._update(UpdateBoardNotePayload(id=note.id, side=side)) or ""
        )


# -- something written or drawn on the sheet -------------------------------------------------


class _SheetNoteEditor(QWidget):
    """A note on the sheet: what a caption says and how tall it is written; a box, a line or
    a circle is said by name. The Text tool writes one saying "Text" and puts the keyboard
    here, in place of the dialog that asked first."""

    def __init__(self, inspector: Inspector) -> None:
        super().__init__()
        self._inspector = inspector
        self._note: SheetNote | None = None
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.title)
        form = _form()
        self.text = CommitLine(self._commit_text)
        _add_field(form, t("Text"), self.text, self.text.problem)
        self.text_height = NumberBox()
        self.text_height.setRange(0.5, 20.0)
        self.text_height.setSingleStep(0.5)
        self.text_height.setDecimals(1)
        self.text_height.setSuffix(" mm")
        self.text_height.editingFinished.connect(self._commit_size)
        self.size_problem = _Problem()
        _add_field(form, t("Size"), self.text_height, self.size_problem)
        self._form = form
        layout.addLayout(form)

    def load(self, note: SheetNote) -> None:
        another = self._note is None or self._note.id != note.id
        self._note = note
        self._loading = True
        try:
            # Each said in the tool's own word, as the sheet's tools name them.
            kinds = {"text": t("Text"), "rectangle": t("Box"), "line": t("Line"),
                     "circle": t("Circle")}
            self.title.setText(theme.heading(kinds.get(note.kind, note.kind)))
            writing = note.kind == "text"
            for row in (0, 1):  # the text and its size: a box has neither
                self._form.setRowVisible(row, writing)
            self.text.show_value(note.text)
            if not self.text_height.hasFocus():
                self.text_height.setValue(note.size_mm)
            if another:
                self.size_problem.show_problem("")
        finally:
            self._loading = False

    def _commit_text(self, typed: str) -> str | None:
        note = self._note
        if note is None:
            return None
        return self._inspector.dispatch(
            "sheet.note.update", UpdateSheetNotePayload(id=note.id, text=typed)
        )

    def _commit_size(self) -> None:
        note = self._note
        if self._loading or note is None or self.text_height.value() == note.size_mm:
            return
        self.size_problem.show_problem(
            self._inspector.dispatch(
                "sheet.note.update",
                UpdateSheetNotePayload(id=note.id, size_mm=self.text_height.value()),
            )
            or ""
        )


# -- one conductor ---------------------------------------------------------------------------


#: The stocked wire colours offered as swatches: power, ground, and every signal colour.
STOCKED_WIRE_COLOURS: tuple[str, ...] = (
    *COLOR_BY_NET_CLASS.values(),
    *SIGNAL_COLORS,
)


def _wire_colour_labels() -> dict[str, str]:
    """Each stocked wire colour's tooltip in the window's language."""
    return {
        "red": t("Red"),
        "black": t("Black"),
        "yellow": t("Yellow"),
        "green": t("Green"),
        "blue": t("Blue"),
        "white": t("White"),
        "orange": t("Orange"),
        "violet": t("Violet"),
        "grey": t("Grey"),
        "brown": t("Brown"),
    }


def _swatch_icon(colour: QColor, size: int = 14) -> QIcon:
    """A crisp rounded colour chip on HiDPI, outlined so white reads on light and black on dark."""
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(colour)
    painter.setPen(QPen(QColor(theme.ACTIVE.border_strong), 1.0))
    painter.drawRoundedRect(1, 1, size - 2, size - 2, 3, 3)
    painter.end()
    return QIcon(pixmap)


def _replace_wire_colours(
    inspector: Inspector, wires: Sequence[WireConductor], color: str | None
) -> str | None:
    """Set or clear ``WireConductor.color`` on ``wires`` in ONE ``conductor.replace`` keeping
    every id, path, kind and net intact."""
    if not wires:
        return None
    if all((wire.color or None) == color for wire in wires):
        return None
    specs = tuple(
        NewWireConductor(
            path=wire.path,
            kind=wire.kind,
            side=wire.side,
            gauge_awg=wire.gauge_awg,
            color=color,
            net_id=wire.net_id,
            layer_z=wire.layer_z,
        )
        for wire in wires
    )
    ids = tuple(wire.id for wire in wires)
    return inspector.dispatch(
        "conductor.replace",
        ReplaceConductorsPayload(remove_ids=ids, conductors=specs, ids=ids),
    )


class _WireColourRow(QWidget):
    """Stocked wire swatches, Custom… and By net, shared by single- and multi-wire editors."""

    def __init__(self, on_choose: Callable[[str | None], None]) -> None:
        super().__init__()
        from .view2d import named_insulation

        self._on_choose = on_choose
        self._current: str | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(theme.SPACE["xs"])

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(theme.SPACE["xs"])
        labels = _wire_colour_labels()
        self.swatches: dict[str, QToolButton] = {}
        for index, name in enumerate(STOCKED_WIRE_COLOURS):
            button = QToolButton()
            button.setCheckable(True)
            button.setAutoRaise(True)
            button.setProperty("segment", True)
            button.setFixedSize(24, 24)
            button.setIcon(_swatch_icon(named_insulation(name)))
            button.setIconSize(QSize(14, 14))
            button.setToolTip(labels.get(name, name))
            button.setAccessibleName(labels.get(name, name))
            button.clicked.connect(lambda _checked=False, n=name: self._on_choose(n))
            grid.addWidget(button, index // 5, index % 5)
            hover.fade(button)
            self.swatches[name] = button
        grid.setColumnStretch(5, 1)
        outer.addLayout(grid)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(theme.SPACE["xs"])
        self.custom = QToolButton()
        self.custom.setText(t("Custom…"))
        self.custom.setToolTip(t("Pick any wire colour"))
        self.custom.setCheckable(True)
        self.custom.setAutoRaise(True)
        self.custom.setProperty("segment", True)
        self.custom.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.custom.setIconSize(QSize(12, 12))
        self.custom.clicked.connect(self._on_custom)
        actions.addWidget(self.custom)

        self.by_net = QToolButton()
        self.by_net.setText(t("By net"))
        self.by_net.setToolTip(t("Use the net's own wire colour"))
        self.by_net.setCheckable(True)
        self.by_net.setAutoRaise(True)
        self.by_net.setProperty("segment", True)
        self.by_net.clicked.connect(lambda _checked=False: self._on_choose(None))
        actions.addWidget(self.by_net)
        hover.fade(self.custom)
        hover.fade(self.by_net)
        actions.addStretch(1)
        outer.addLayout(actions)

    def choose_custom(self, initial: QColor) -> str | None:
        """Open the platform colour picker; separated so offscreen tests can stand in for it."""
        picked = QColorDialog.getColor(initial, self, t("Choose a wire colour"))
        return picked.name().lower() if picked.isValid() else None

    def _on_custom(self) -> None:
        from .view2d import explicit_colour, named_insulation

        initial = (
            explicit_colour(self._current)
            or named_insulation(self._current)
        )
        chosen = self.choose_custom(initial)
        if chosen is not None:
            self._on_choose(chosen)
        else:
            # Cancelled: put the checked mark back as it was.
            self.show_colours((self._current,))

    def show_colours(self, colours: Sequence[str | None]) -> None:
        from .view2d import explicit_colour

        normalised = {(c.strip().lower() if isinstance(c, str) and c.strip() else None) for c in colours}
        shared = next(iter(normalised)) if len(normalised) == 1 else ...
        self._current = shared if isinstance(shared, str) else None
        for name, button in self.swatches.items():
            button.setChecked(shared == name)
        self.by_net.setChecked(shared is None)
        if isinstance(shared, str) and shared not in self.swatches:
            self.custom.setChecked(True)
            chip = explicit_colour(shared)
            self.custom.setIcon(_swatch_icon(chip, 12) if chip is not None else QIcon())
        else:
            self.custom.setChecked(False)
            self.custom.setIcon(QIcon())


class _ConductorEditor(QWidget):
    """One run of copper or wire: what it is, from where to where, over how many holes, and
    on which net. What the status bar said about a selected conductor, and more of it --
    it said only that one was selected, and Delete looked as if it acted on nothing.

    WHAT IT IS CAN CHANGE, among the kinds legal on its path: a solder trace and a
    reinforced one are the same run of pads, and a bare wire, an insulated one and a jumper
    over the parts the same two holes. One ``conductor.replace`` keeping the id, the path
    and the net -- so it stays selected and undoes in one step -- where it took deleting the
    run and drawing it again with another tool."""

    #: The kinds one run can be made into, by family.
    SOLDER: tuple[str, ...] = ("solder-trace", "solder-trace-wired")
    WIRE: tuple[str, ...] = ("bare-wire", "insulated-wire", "top-jumper")

    def __init__(self, inspector: Inspector, actions: InspectorActions) -> None:
        super().__init__()
        self._inspector = inspector
        self._document: PerfDocument | None = None
        self._conductor: Conductor | None = None
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.title)
        form = _form()
        # A combo, not a row of buttons: "Jumper Over the Parts" beside two more wire kinds
        # was wider than the panel.
        self.kind = _Combo()
        self.kind.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.kind.setMinimumContentsLength(8)
        self._kind_words = {
            "solder-trace": t("&Solder Trace"),
            "solder-trace-wired": t("&Reinforced Solder Trace"),
            "bare-wire": t("&Bare Wire"),
            "insulated-wire": t("&Insulated Wire"),
            "top-jumper": t("&Jumper Over the Parts"),
        }
        self.kind.activated.connect(self._on_kind_chosen)
        self.kind_problem = _Problem()
        self._kind_row = _add_field(form, t("Kind"), self.kind, self.kind_problem)
        self.colour = _WireColourRow(self._commit_colour)
        self.colour_problem = _Problem()
        self._colour_row = _add_field(form, t("Colour"), self.colour, self.colour_problem)
        self.ends = _fact()
        form.addRow(t("Holes"), self.ends)
        self.net = _fact()
        form.addRow(t("Net"), self.net)
        # What a wire passes over between its ends. "N1 → D1, 2 holes" was all a selected
        # wire said, about a wire lying over ten holes with pins in them.
        self.lies_across = _fact()
        form.addRow(t("Lies across"), self.lies_across)
        self.joins_other_face = _fact()
        form.addRow(t("Via"), self.joins_other_face)
        self._form = form
        layout.addLayout(form)
        self.straighten = QPushButton(t("Straighten Wire"))
        self.straighten.setAutoDefault(False)
        self.straighten.setToolTip(
            t(
                "Remove all bends and run this wire straight from end to end (upgrades bare "
                "wire to insulated if it would cross another net)."
            )
        )
        self.straighten.clicked.connect(self._on_straighten)
        self.straighten.hide()
        layout.addWidget(self.straighten)
        layout.addLayout(_action_row(_wire_selection(actions), _action_button(actions.delete)))
        # The piece's net, which is usually why a piece of copper was picked: the rest of
        # it, laid again, or taken up. Only the right-click menu offered these.
        self._net_id: str | None = None
        self.net_buttons = QWidget()
        column = QVBoxLayout(self.net_buttons)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.select_net = _NetButton()
        self.redo_net = _NetButton()
        # The one wire a redo in any style lays back, kept off: the bad wire, found.
        self.redo_without = _NetButton()
        self.redo_without.setText(t("Redo Wiring Without This Wire"))
        self.redo_without.setToolTip(
                    t(
                        "Wires this net again, keeping clear of the holes this wire lies "
                        "across, so the same wire cannot come back."
                    )
                    )
        self.remove_net = _NetButton()
        for what, button in (
            ("select", self.select_net),
            ("redo", self.redo_net),
            ("without", self.redo_without),
            ("remove", self.remove_net),
        ):
            button.clicked.connect(lambda _checked=False, w=what: self._on_net_action(w))
            column.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.net_buttons)
        # Redo in the window's style on a click, or in another from its arrow, for this
        # net only: the same choice its right-click menu offers.
        self.redo_styles = QMenu(self.redo_net)
        self.redo_styles.setToolTipsVisible(True)
        self.redo_styles.aboutToShow.connect(self._fill_redo_styles)
        self.redo_net.setMenu(self.redo_styles)
        self.redo_net.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)

    @staticmethod
    def kind_of(conductor: Conductor) -> str:
        kind = str(getattr(conductor, "kind", "solder-trace"))
        if kind == "solder-trace" and getattr(conductor, "spine", None) is not None:
            return "solder-trace-wired"
        return kind

    def load(self, document: PerfDocument, conductor: Conductor) -> None:
        another = self._conductor is None or self._conductor.id != conductor.id
        self._document = document
        self._conductor = conductor
        kind = self.kind_of(conductor)
        family = self.SOLDER if kind in self.SOLDER else self.WIRE if kind in self.WIRE else ()
        self._loading = True
        try:
            self._form.setRowVisible(self._kind_row, bool(family))
            self.kind.clear()
            for each in family:
                self.kind.addItem(bare(self._kind_words[each]), each)
            self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
            if isinstance(conductor, WireConductor):
                self._form.setRowVisible(self._colour_row, True)
                self.colour.show_colours((conductor.color,))
            else:
                self._form.setRowVisible(self._colour_row, False)
            if another:
                self.kind_problem.show_problem("")
                self.colour_problem.show_problem("")
        finally:
            self._loading = False
        # Each kind in the words its drawing tool has; asked here, in the window's language.
        words = {
            "solder-trace": t("&Solder Trace"),
            "solder-trace-wired": t("&Reinforced Solder Trace"),
            "bare-wire": t("&Bare Wire"),
            "insulated-wire": t("&Insulated Wire"),
            "top-jumper": t("&Jumper Over the Parts"),
            "lead-bend": t("Bent lead"),
            "strip": t("Copper strip"),
        }.get(kind, kind)
        self.title.setText(theme.heading(bare(words)))
        board = document.board
        path = conductor.path
        self.ends.setText(
            t("{start} → {end}, {count} holes").format(
                start=format_hole(path[0], board), end=format_hole(path[-1], board),
                count=len(path),
            )
            if path
            else "—"
        )
        net = next((n for n in document.nets if n.id == conductor.net_id), None)
        self.net.setText(net.name.replace("_", "_\u200b") if net is not None else "—")
        self._net_id = net.id if net is not None else None
        self.net_buttons.setVisible(net is not None)
        if net is not None:
            self.select_net.say(t("Select All of {net}").format(net=net.name))
            self.redo_net.say(t("Redo Wiring of {net}").format(net=net.name))
            self.remove_net.say(t("Remove Wiring of {net}").format(net=net.name))
        self.redo_without.setVisible(
            net is not None and self._inspector.hooks.can_redo_without(conductor.id)
        )
        across = self._inspector.hooks.lies_across(conductor.id)
        self.lies_across.setText(across)
        self._form.setRowVisible(self.lies_across, bool(across))
        via = self._inspector.hooks.joins_other_face(conductor.id)
        self.joins_other_face.setText(via)
        self._form.setRowVisible(self.joins_other_face, bool(via))
        self.straighten.setVisible(isinstance(conductor, WireConductor) and len(conductor.path) > 2)

    def _on_net_action(self, what: str) -> None:
        if self._net_id is None:
            return
        if what == "without":
            if self._conductor is None:
                return
            what = f"without:{self._conductor.id}"
        self._inspector.hooks.net_wiring(what, self._net_id)

    def _fill_redo_styles(self) -> None:
        self.redo_styles.clear()
        current = self._inspector.hooks.current_style()
        for style, label in self._inspector.hooks.wiring_styles():
            action = self.redo_styles.addAction(label)
            action.setCheckable(True)
            action.setChecked(style == current)
            action.triggered.connect(
                lambda _checked=False, s=style: self._on_net_action(f"redo:{s}")
            )

    def _on_kind_chosen(self, index: int) -> None:
        chosen = self.kind.itemData(index)
        if isinstance(chosen, str):
            self._commit_kind(chosen)

    def _commit_kind(self, kind: str) -> None:
        conductor, document = self._conductor, self._document
        if self._loading or conductor is None or document is None:
            return
        if kind == self.kind_of(conductor):
            return
        spec: NewConductor
        if kind in self.SOLDER:
            spec = NewSolderTraceConductor(
                path=conductor.path,
                kind="solder-trace-wired" if kind == "solder-trace-wired" else "solder-trace",
                net_id=conductor.net_id,
                layer_z=conductor.layer_z,
                # On the face it was on: a run on the component side made a reinforced one
                # stays there, and so does a jumper made solder where there are pads on top.
                side=(
                    conductor.side
                    if has_component_side_copper(document.board)
                    else "bottom"
                ),
            )
        else:
            wire_kind: Literal["bare-wire", "insulated-wire", "top-jumper"] = (
                "insulated-wire" if kind == "insulated-wire"
                else "top-jumper" if kind == "top-jumper" else "bare-wire"
            )
            spec = NewWireConductor(
                path=conductor.path,
                kind=wire_kind,
                side=wire_side(wire_kind, document.board),
                gauge_awg=getattr(conductor, "gauge_awg", None),
                color=getattr(conductor, "color", None),
                net_id=conductor.net_id,
                layer_z=conductor.layer_z,
            )
        problem = self._inspector.dispatch(
            "conductor.replace",
            ReplaceConductorsPayload(
                remove_ids=(conductor.id,), conductors=(spec,), ids=(conductor.id,)
            ),
        )
        self.kind_problem.show_problem(problem or "")
        if problem:
            self.load(document, conductor)

    def _commit_colour(self, color: str | None) -> None:
        conductor, document = self._conductor, self._document
        if self._loading or not isinstance(conductor, WireConductor) or document is None:
            return
        problem = _replace_wire_colours(self._inspector, (conductor,), color)
        self.colour_problem.show_problem(problem or "")
        if problem:
            self.load(document, conductor)

    def _on_straighten(self) -> None:
        conductor, document = self._conductor, self._document
        if conductor is None or document is None:
            return
        plan = plan_straighten_wires(document, self._inspector.lookup, (conductor.id,))
        if plan.is_empty:
            return
        problem = self._inspector.dispatch("conductor.replace", plan.payload)
        self.kind_problem.show_problem(problem or "")
        if problem:
            self.load(document, conductor)


class _ConductorsEditor(QWidget):
    """Several conductors selected together: wire colour in one command, plus Delete / Auto-wire."""

    def __init__(self, inspector: Inspector, actions: InspectorActions) -> None:
        super().__init__()
        self._inspector = inspector
        self._document: PerfDocument | None = None
        self._conductors: tuple[Conductor, ...] = ()
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACE["sm"])
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.title)
        form = _form()
        self.colour = _WireColourRow(self._commit_colour)
        self.colour_note = _fact()
        self.colour_note.hide()
        self.colour_problem = _Problem()
        colour_box = QWidget()
        colour_col = QVBoxLayout(colour_box)
        colour_col.setContentsMargins(0, 0, 0, 0)
        colour_col.setSpacing(theme.SPACE["xs"])
        colour_col.addWidget(self.colour)
        colour_col.addWidget(self.colour_note)
        colour_col.addWidget(self.colour_problem)
        self._colour_row = _add_field(form, t("Colour"), colour_box, _Problem())
        self._form = form
        layout.addLayout(form)
        self.straighten = QPushButton()
        self.straighten.setAutoDefault(False)
        self.straighten.setToolTip(
            t(
                "Remove all bends and run each selected wire straight from end to end "
                "(upgrades bare wire to insulated if it would cross another net)."
            )
        )
        self.straighten.clicked.connect(self._on_straighten)
        self.straighten.hide()
        layout.addWidget(self.straighten)
        layout.addLayout(_action_row(_wire_selection(actions), _action_button(actions.delete)))

    def load(self, document: PerfDocument, conductors: tuple[Conductor, ...]) -> None:
        another = tuple(c.id for c in self._conductors) != tuple(c.id for c in conductors)
        self._document = document
        self._conductors = conductors
        self.title.setText(theme.heading(t("{count} selected").format(count=len(conductors))))
        wires = tuple(c for c in conductors if isinstance(c, WireConductor))
        mixed = bool(wires) and len(wires) < len(conductors)
        self._loading = True
        try:
            self._form.setRowVisible(self._colour_row, bool(wires))
            if wires:
                self.colour.show_colours(tuple(w.color for w in wires))
            self.colour_note.setVisible(mixed)
            if mixed:
                self.colour_note.setText(
                    counted(
                        len(wires),
                        t("Applies to {count} wire; solder traces keep their copper colour."),
                        t("Applies to {count} wires; solder traces keep their copper colour."),
                    )
                )
            if another:
                self.colour_problem.show_problem("")
            bent = [w for w in wires if len(w.path) > 2]
            self.straighten.setVisible(bool(bent))
            if bent:
                self.straighten.setText(
                    counted(
                        len(bent),
                        t("Straighten {count} Wire"),
                        t("Straighten {count} Wires"),
                    )
                )
        finally:
            self._loading = False

    def _commit_colour(self, color: str | None) -> None:
        document = self._document
        if self._loading or document is None:
            return
        wires = tuple(c for c in self._conductors if isinstance(c, WireConductor))
        if not wires:
            return
        problem = _replace_wire_colours(self._inspector, wires, color)
        self.colour_problem.show_problem(problem or "")
        if problem:
            self.load(document, self._conductors)

    def _on_straighten(self) -> None:
        document = self._document
        if document is None:
            return
        ids = tuple(c.id for c in self._conductors if isinstance(c, WireConductor) and len(c.path) > 2)
        plan = plan_straighten_wires(document, self._inspector.lookup, ids)
        if plan.is_empty:
            return
        problem = self._inspector.dispatch("conductor.replace", plan.payload)
        self.colour_problem.show_problem(problem or "")
        if problem:
            self.load(document, self._conductors)


# -- everything else, said in one line until it has an editor ----------------------------


class _Summary(QWidget):
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.line = _fact()
        layout.addWidget(self.title)
        layout.addWidget(self.line)

    def load(self, selection: Selection, document: PerfDocument) -> None:
        title, line = describe(selection, document)
        self.title.setText(theme.heading(title))
        self.line.setText(line)


# -- the inspector ----------------------------------------------------------------------------


_Page = TypeVar("_Page", bound=QWidget)


class Inspector(QWidget):
    """The editors, one shown at a time, for whatever the panel says is selected.

    EACH EDITOR IS BUILT THE FIRST TIME IT IS ASKED FOR. Built together, the eleven of them
    were 120 ms of every start -- the part editor alone 40 -- for editors most sessions
    never open, and the start was 800 ms where 0.22.0's was 580 (ship's frozen-build
    measurement). Each is a property that builds its page into the column on first use."""

    def __init__(
        self,
        dispatch: Dispatch,
        lookup: FootprintLookup,
        hooks: InspectorHooks,
        actions: InspectorActions,
    ) -> None:
        super().__init__()
        self._dispatch = dispatch
        self.lookup = lookup
        self.hooks = hooks
        self._document: PerfDocument | None = None
        self.selection = NOTHING
        self._actions = actions
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # Stacked by hand rather than in a QStackedWidget, which is as tall as its tallest
        # page: the board's three fields would sit over the part editor's empty height.
        self._column = layout
        self._built: dict[str, QWidget] = {}
        self.summary = _Summary()
        layout.addWidget(self.summary)
        self.summary.hide()
        layout.addStretch(1)
        self.shown: QWidget = self.summary
        #: Where the work stands, from the window (``set_step``); None until it first says.
        self._step: StepNote | None = None
        #: The board's editor asked for with nothing selected (``open_board_settings``),
        #: until something else is selected.
        self._board_settings = False

    def _page(self, key: str, make: Callable[[], _Page]) -> _Page:
        """The editor ``key``, built and put in the column, hidden, the first time."""
        page = self._built.get(key)
        if page is None:
            page = make()
            self._column.insertWidget(self._column.count() - 1, page)
            page.hide()
            self._built[key] = page
        return cast(_Page, page)

    def _board_editor(self) -> _BoardEditor:
        editor = _BoardEditor(self)
        editor.features.set_open(self.hooks.features_open())
        editor.features.opened.connect(self.hooks.features_opened)
        return editor

    @property
    def board_editor(self) -> _BoardEditor:
        return self._page("board", self._board_editor)

    @property
    def step_card(self) -> _StepCard:
        return self._page("step", lambda: _StepCard(self))

    def set_step(self, note: StepNote) -> None:
        """Where the work stands now; said again if the card is what is showing."""
        if note == self._step:
            return
        self._step = note
        if self.shown is self._built.get("step"):
            self.step_card.load(note)
        elif self._document is not None and self.selection.kind == "board":
            self._show()

    def open_board_settings(self) -> None:
        """The board's editor, with nothing selected: Board Settings on the step card."""
        self._board_settings = True
        self._show()

    @property
    def part_editor(self) -> _PartEditor:
        return self._page("part", lambda: _PartEditor(self, self._actions))

    @property
    def system_editor(self) -> _SystemEditor:
        return self._page("system", lambda: _SystemEditor(self))

    @property
    def system_board_editor(self) -> _SystemBoardEditor:
        return self._page("system-board", lambda: _SystemBoardEditor(self))

    @property
    def cable_editor(self) -> _CableEditor:
        return self._page("cable", lambda: _CableEditor(self))

    def system_and_board(self) -> tuple[PerfDocument, BoardId] | None:
        """The whole system and the board in front, when the window says; None otherwise."""
        system = self.hooks.system
        return system() if system is not None else None

    @property
    def design_part_editor(self) -> _DesignPartEditor:
        return self._page("design-part", lambda: _DesignPartEditor(self, self._actions))

    @property
    def parts_editor(self) -> _PartsEditor:
        return self._page("parts", lambda: _PartsEditor(self, self._actions))

    @property
    def placing_editor(self) -> _PlacingEditor:
        return self._page("placing", lambda: _PlacingEditor(self))

    @property
    def net_editor(self) -> _NetEditor:
        return self._page("net", lambda: _NetEditor(self, self._actions))

    @property
    def board_note_editor(self) -> _BoardNoteEditor:
        return self._page("board-note", lambda: _BoardNoteEditor(self, self._actions))

    @property
    def sheet_note_editor(self) -> _SheetNoteEditor:
        return self._page("sheet-note", lambda: _SheetNoteEditor(self))

    @property
    def conductor_editor(self) -> _ConductorEditor:
        return self._page("conductor", lambda: _ConductorEditor(self, self._actions))

    @property
    def conductors_editor(self) -> _ConductorsEditor:
        return self._page("conductors", lambda: _ConductorsEditor(self, self._actions))

    @property
    def feature_editor(self) -> FeatureEditor:
        return self._page("feature", lambda: FeatureEditor(self.dispatch))

    def dispatch(self, name: str, payload: object) -> str | None:
        """One command; why it was refused, in the window's language, or None."""
        result = self._dispatch(name, payload)
        return None if result.ok else say(result.message)

    def set_selection(self, selection: Selection) -> None:
        if selection.kind in ("mounting-hole", "edge-connector"):
            # The board's own features: the board's editor is where they are listed, so it
            # is what nothing selected shows after one.
            self._board_settings = True
        elif selection.kind != "board":
            self._board_settings = False
        self.selection = selection
        self._show()

    def refresh(self, document: PerfDocument) -> None:
        self._document = document
        self._show()

    def _show(self) -> None:
        document = self._document
        if document is None:
            return
        selection = self.selection
        page: QWidget = self.summary
        if selection.kind in ("mounting-hole", "edge-connector"):
            # Chosen on the board: the board's list of them opens, for when it is shown next.
            self.board_editor.features.set_open(True, emit=True)
        system = self.system_and_board() if selection.kind in SYSTEM_KINDS else None
        if selection.kind == "board" and self.hooks.shows_steps and not self._board_settings:
            # Until the window first says where the work stands -- the first repaint, a
            # moment into a start -- the one-line summary stands in, rather than building
            # the board's editor for an instant nobody sees.
            if self._step is not None:
                self.step_card.load(self._step)
                page = self.step_card
        elif selection.kind == "board":
            self.board_editor.load(document)
            page = self.board_editor
        elif system is not None and selection.kind == "system":
            self.system_editor.load(system[0])
            page = self.system_editor
        elif system is not None and selection.kind == "system-board" and selection.ids:
            if selection.ids[0] in board_ids(system[0]):
                self.system_board_editor.load(system[0], selection.ids[0])
                page = self.system_board_editor
        elif system is not None and selection.kind == "cable" and selection.ids:
            cable = next((c for c in system[0].cables if c.id == selection.ids[0]), None)
            if cable is not None:
                self.cable_editor.load(system[0], cable)
                page = self.cable_editor
        elif selection.kind == "part" and selection.ids:
            component = next((c for c in document.components if c.id == selection.ids[0]), None)
            if component is not None:
                self.part_editor.load(document, component)
                page = self.part_editor
        elif selection.kind == "design-part" and selection.ids:
            design = next((p for p in document.parts if p.id == selection.ids[0]), None)
            if design is not None:
                self.design_part_editor.load(design)
                page = self.design_part_editor
        elif selection.kind == "parts":
            chosen = set(selection.ids)
            components = tuple(c for c in document.components if c.id in chosen)
            if len(components) > 1:
                self.parts_editor.load(document, components)
                page = self.parts_editor
        elif selection.kind == "net" and selection.ids:
            net = next((n for n in document.nets if n.id == selection.ids[0]), None)
            if net is not None:
                self.net_editor.load(document, net)
                page = self.net_editor
        elif selection.kind == "board-note" and len(selection.ids) == 1:
            note = next((n for n in document.board_notes if n.id == selection.ids[0]), None)
            if note is not None:
                self.board_note_editor.load(note)
                page = self.board_note_editor
        elif selection.kind == "sheet-note" and len(selection.ids) == 1:
            written = next((n for n in document.sheet_notes if n.id == selection.ids[0]), None)
            if written is not None:
                self.sheet_note_editor.load(written)
                page = self.sheet_note_editor
        elif selection.kind == "conductor" and selection.ids:
            conductor = next((c for c in document.conductors if c.id == selection.ids[0]), None)
            if conductor is not None:
                self.conductor_editor.load(document, conductor)
                page = self.conductor_editor
        elif selection.kind == "conductors" and selection.ids:
            chosen = set(selection.ids)
            conductors = tuple(c for c in document.conductors if c.id in chosen)
            if len(conductors) > 1:
                self.conductors_editor.load(document, conductors)
                page = self.conductors_editor
        elif selection.kind == "mounting-hole" and selection.ids:
            mount = next((m for m in document.mounting_holes if m.id == selection.ids[0]), None)
            if mount is not None:
                self.feature_editor.load_hole(document, mount)
                page = self.feature_editor
        elif selection.kind == "edge-connector" and selection.ids:
            connector = next(
                (c for c in document.edge_connectors if c.id == selection.ids[0]), None
            )
            if connector is not None:
                self.feature_editor.load_connector(document, connector)
                page = self.feature_editor
        elif selection.kind == "placing" and selection.ids:
            self.placing_editor.load(selection.ids[0])
            page = self.placing_editor
        if page is self.summary:
            self.summary.load(selection, document)
        if page is not self.shown:
            self.shown.hide()
            page.show()
            self.shown = page

    def focus_field(self, name: str) -> bool:
        """Put the keyboard in one field of the editor showing, its text selected: F2 is
        the part's Reference, a double-click its Value, Rename Board the board's Name.
        False when the editor showing has no such field."""
        fields: dict[str, QLineEdit] = {}
        if name == "name" and self.shown is self._built.get("step"):
            # Rename Board with nothing selected: the board's name is in its settings.
            self.open_board_settings()
        shown = self.shown
        # Matched on its type, so asking builds no editor that is not showing.
        if isinstance(shown, (_PartEditor, _DesignPartEditor)):
            fields = {"ref": shown.ref, "value": shown.value}
        elif isinstance(shown, (_PartsEditor, _PlacingEditor)):
            fields = {"value": shown.value}
        elif isinstance(shown, _NetEditor):
            fields = {"name": shown.name}
        elif isinstance(shown, (_BoardNoteEditor, _SheetNoteEditor)):
            fields = {"text": shown.text}
        elif isinstance(shown, (_BoardEditor, _SystemEditor, _SystemBoardEditor)):
            fields = {"name": shown.name}
        elif isinstance(shown, _CableEditor):
            fields = {"ref": shown.ref}
        field = fields.get(name)
        if field is None:
            return False
        field.setFocus(Qt.FocusReason.ShortcutFocusReason)
        field.selectAll()
        return True
