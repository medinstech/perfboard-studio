"""The six steps a board is built in, where this document stands on each, and the next one.

THE WINDOW HAD EVERY TOOL AND NO ORDER. Thirty-three buttons across two toolbars, a board and
a sheet stacked on each other, and nothing anywhere saying what comes after what: that the
circuit is drawn first, that a board is chosen before the parts go on it, that routing is
what joins them, that DRC is what says the result can be built, and that the guide and the
3D view are what it is built from. Every one of those steps existed. None of them was
findable from the one before it -- the answer to "what do I do now?" lived in a paragraph of
text over an empty board, and it stopped being shown the moment the board had a part on it.

So this is the order, measured off the document every time it changes, and one button that
does whichever step is next. It decides nothing about the document -- every step's action is
an existing command reached from where it already was -- which is why it can be pure: the
facts go in, the steps come out, and a test can hand it facts.

Six steps and not five, because choosing the board is a decision of its own. A perfboard is
bought before it is populated, and the moment between drawing the circuit and placing it is
the last one at which the size is still free (``boardfit.choose_board``).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Literal

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLayout,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from . import motion, theme
from .i18n import t

type StepKey = Literal["circuit", "board", "place", "route", "check", "build"]

#: ``done``: nothing left to do here. ``current``: the step to do next. ``problem``: done
#: enough to go on from, and something in it is wrong (DRC errors, an open net). ``todo``:
#: after the current one.
type StepStatus = Literal["done", "current", "todo", "problem"]

#: In the order a board is built.
STEP_ORDER: tuple[StepKey, ...] = ("circuit", "board", "place", "route", "check", "build")


@dataclass(frozen=True, slots=True)
class WorkflowFacts:
    """What the steps are measured against. Everything is a count the window already has."""

    #: Parts in the design and not yet on the board (``doc.parts``).
    parts_off_board: int
    #: Parts on the board (``doc.components``).
    parts_on_board: int
    #: Nets that join at least two pins -- a net of one pin connects nothing.
    nets: int
    #: What the board is, for the step to say ("5 x 7 cm", "18 × 24").
    board_label: str
    #: Whether somebody has chosen this board, rather than it being the one a new document
    #: opens on. A board with parts on it has been chosen by definition.
    board_chosen: bool
    #: Connections the ratsnest still draws between placed pins.
    unrouted: int
    drc_errors: int
    drc_warnings: int
    #: LVS opens and shorts: the board is not the circuit.
    lvs_problems: int
    #: Islands of copper joined to no pin (``main.stray_copper``): a warning on the Checks
    #: step, never holding it back. Copper nobody meant is still solder on the board.
    stray_copper: int = 0
    #: ERC errors: the circuit itself cannot work as drawn (``erc.py``). Warnings are
    #: counted for the step's line and never hold it back.
    erc_errors: int = 0
    erc_warnings: int = 0
    #: Of ``lvs_problems``, the shorts. A short is wrong however much is left to route; an
    #: open is only the wiring not being finished until the wiring is.
    lvs_shorts: int = 0
    #: Of ``drc_warnings``, pins that touch nothing yet (``pin-not-connected``) -- every pin of
    #: every net on a board just placed. The wiring's news until the wiring is done, as an
    #: open is: counted, they put seventeen warnings under Verify on a six-part board that
    #: nobody had done anything wrong to yet.
    drc_unwired: int = 0
    #: A stripboard: its strips join every net along them until the wiring cuts them, so a
    #: short there is also the wiring's news until the wiring is done.
    shorts_wait_for_wiring: bool = False
    #: Whether the build guide is in front of the user -- once it is, opening it again is
    #: not a next step (``build_action``).
    guide_showing: bool = False
    #: Whether the build guide has been opened on this document at all. Once it has, and
    #: everything before it is done, the board is ready to build: the walk ends there,
    #: rather than the last step staying "current" for ever.
    guide_opened: bool = False
    #: Whether somebody cancelled the Save the last step offered. Saving is then theirs to
    #: do from the File menu and Ctrl+S; Next stops asking.
    save_declined: bool = False
    #: Whether the board has no file yet.
    untitled: bool = False
    #: A solderless breadboard, which is tried out before it is soldered on something else.
    solderless_breadboard: bool = False
    #: Whether the Problems drawer is open to its list -- then Check's Next goes to the
    #: next problem in it, rather than opening what is already open.
    problems_showing: bool = False
    #: The name of a board of a system that has nothing on it, or "". Every part of the
    #: circuit can be placed with a board still empty -- one added and not yet filled -- and
    #: the bar said "25/25 on the board · ready to build" over a board nobody can build.
    empty_board: str = ""
    #: Wires worth a look before building (``wiringreview``): never a problem and never
    #: holding a step back, but not "ready to build" without a word either -- Auto-wire
    #: finished there over wires lying across pins 44 times.
    wiring_to_review: int = 0
    #: Parts whose value is the part and that have none (ERC's ``value-missing``), by
    #: reference. The circuit is not drawn until each says which one to fit: every check
    #: passed over an empty resistor and the guide's first step read "R1 -- I6 -> L6"
    #: (the newcomer walk).
    valueless: tuple[str, ...] = ()
    #: Parts with a pin connected to nothing (ERC's ``part-unconnected``,
    #: ``supply-unconnected`` and ``supply-pin-open``), by reference. While the circuit is
    #: being drawn they are what is left to join, and the step stays current naming them:
    #: Next went on to "Choose a Board" with three parts of a blinker on no net at all.
    to_join: tuple[str, ...] = ()
    #: Whether somebody went on from the Circuit step with ``to_join`` or ``valueless``
    #: still there. Until then an unwired pin is work left, said in a neutral voice; after
    #: it, it is a problem, red -- a pin left open on the way to a board is a mistake, and
    #: halfway through drawing one is not.
    circuit_left: bool = False


#: How many references a step names before it says how many more.
NAMED_REFS = 5


def refs_said(refs: tuple[str, ...]) -> str:
    """"R1", "R1 and C2", "R1, R2, R3, C1, C2 and 3 more": the parts a step is waiting on."""
    if len(refs) > NAMED_REFS:
        more = len(refs) - NAMED_REFS
        return t("{refs} and {count} more").format(refs=", ".join(refs[:NAMED_REFS]), count=more)
    if len(refs) == 1:
        return refs[0]
    return f"{', '.join(refs[:-1])} {t('and')} {refs[-1]}"


#: What the Next button does once everything before Build is done.
type BuildAction = Literal["open-guide", "save", "to-perfboard", "export-guide"]


def build_action(facts: WorkflowFacts) -> BuildAction:
    """What comes after the build guide, which is the last step and never "done".

    THE BUTTON USED TO END IN A LOOP. "Open the Build Guide" was the next step for ever, and
    pressing it with the guide open raised the guide it was looking at -- while the board
    the whole walk produced sat untitled, and a breadboard that had just been checked had
    its way on to perfboard in the File menu only. So once the guide is in front: a board
    with no file is saved first, a checked breadboard goes on to a board to solder (File >
    New Board from This Design), and anything else exports the guide to take to the bench.
    """
    if not facts.guide_showing:
        return "open-guide"
    # Before Save: a built breadboard offered only Save, and the way on was found by nobody
    # in the walkthrough. Taking it on asks to save the breadboard on the way out
    # (``on_board_from_design`` -> ``_offer_to_save``), so nothing is lost by it.
    if facts.solderless_breadboard:
        return "to-perfboard"
    if facts.untitled and not facts.save_declined:
        return "save"
    return "export-guide"


@dataclass(frozen=True, slots=True)
class StepState:
    key: StepKey
    status: StepStatus
    #: One short line under the step's name: what this document has for it.
    summary: str
    #: What the Next button says when this is the step it does: a verb, not the step.
    action: str


def step_title(key: StepKey) -> str:
    """The step's name, in the window's language."""
    return {
        "circuit": t("Circuit"),
        "board": t("Board"),
        "place": t("Placement"),
        "route": t("Wiring"),
        "check": t("Checks"),
        "build": t("Build"),
    }[key]


def step_action(key: StepKey, facts: WorkflowFacts | None = None) -> str:
    """What the Next button says when this step is the next one: a verb, not the step.

    The circuit's depends on what it has: with no parts the next thing is a part, and with
    parts and nothing joining them it is joining them -- "Add a Part" over eight parts and
    no nets sent people back to the one thing they had already done. And with an error in
    it, the next thing is reading what is wrong.
    """
    if key == "circuit" and facts is not None and (
        facts.erc_errors or (facts.circuit_left and facts.to_join)
    ):
        return t("Show Problems")
    if key == "circuit" and facts is not None and facts.to_join:
        return t("Connect the Pins")
    if key == "circuit" and facts is not None and facts.nets and facts.valueless:
        return t("Set the Values")
    if key == "circuit" and facts is not None and facts.parts_off_board + facts.parts_on_board:
        return t("Connect the Pins")
    if key == "check" and facts is not None and facts.problems_showing:
        return t("Next Problem")
    if key == "place" and facts is not None and facts.empty_board and not facts.parts_off_board:
        return t("Show the Empty Board")
    return {
        "circuit": t("Add a Part…"),
        "board": t("Choose a Board…"),
        "place": t("Place on the Board"),
        "route": t("Auto-wire"),
        "check": t("Show Problems"),
        "build": _build_label(build_action(facts) if facts is not None else "open-guide"),
    }[key]


def _build_label(action: BuildAction) -> str:
    return {
        "open-guide": t("Open the Build Guide"),
        "save": t("Save the Board…"),
        "to-perfboard": t("Take It to Perfboard…"),
        "export-guide": t("Export the Guide…"),
    }[action]


def step_tooltip(key: StepKey) -> str:
    return {
        "circuit": t(
            "What the board is: its parts and what joins them. Drawn on the sheet, or by "
            "placing parts on the board and connecting their pins. The circuit check (ERC) "
            "runs as it is drawn: a chip with no supply is an error before any board is "
            "chosen."
        ),
        "board": t(
            "Which perfboard it goes on. Chosen before the parts go down, while the size is "
            "still free: every stock size is tried with your circuit laid out on it."
        ),
        "place": t(
            "Where each part goes. Arranged for you, then yours to move. Once every part "
            "is on the board, click here to compare other arrangements."
        ),
        "route": t(
            "What joins the pins on the board: solder traces, wires and jumpers. Auto-wire "
            "lays them; the board's tools lay them by hand."
        ),
        "check": t(
            "Whether it can be built as drawn (the board check, DRC) and whether the board "
            "matches the circuit (LVS)."
        ),
        "build": t("The soldering guide, step by step, with the board in 3D beside it."),
    }[key]


def step_hint(key: StepKey, facts: WorkflowFacts) -> str:
    """What to do now, said in Properties when nothing is selected (``inspector._StepCard``).

    Not the tooltip, which says what a step IS and names the checks by their initials:
    this is the one sentence somebody who has never soldered a board reads to know what
    their next click is, so it names no check, no rule and no data-model word.
    """
    parts = facts.parts_off_board + facts.parts_on_board
    # Every part on the board and none waiting in the design: somebody working board first,
    # told to join pins there rather than on a sheet they never opened.
    on_board = facts.parts_on_board > 0 and facts.parts_off_board == 0
    if key == "circuit" and parts and facts.erc_errors:
        return t("The circuit has a mistake to put right first. Show Problems says what and where.")
    if key == "circuit" and parts and facts.to_join and facts.circuit_left:
        return t(
            "Still connected to nothing: {parts}. Show Problems says which pins; join them "
            "on the sheet before the board."
        ).format(parts=refs_said(facts.to_join))
    if key == "circuit" and facts.to_join and on_board:
        return t(
            "Still to join: {parts}. Press C, then click a pin on the board and the pin it "
            "connects to."
        ).format(parts=refs_said(facts.to_join))
    if key == "circuit" and parts and facts.to_join:
        return t(
            "Still to join: {parts}. Press C, then click a pin and the pin it connects to."
        ).format(parts=refs_said(facts.to_join))
    if key == "circuit" and parts and facts.nets and facts.valueless:
        return t(
            "Still without a value: {parts}. Select each and type its value in Properties: "
            "470, 10k, 100nF."
        ).format(parts=refs_said(facts.valueless))
    if key == "circuit" and on_board:
        return t(
            "Join the parts on the board: press C, then click a pin and the pin it connects "
            "to. Every pin that should be joined needs a connection."
        )
    if key == "circuit" and parts:
        return t(
            "Join the parts on the sheet: press C, then click a pin and the pin it connects "
            "to. "
            "Every pin that should be joined needs a line."
        )
    if key == "circuit":
        return t(
            "Start with the parts. Type a part's name in the Library and press Enter: it "
            "goes on the sheet, ready to be joined to the others."
        )
    if key == "board":
        return t(
            "Pick the perfboard it goes on. Every stock size is tried with your circuit on "
            "it, and the smallest that fits is suggested."
        )
    if key == "place" and facts.empty_board and not facts.parts_off_board:
        return t(
            "{board} has nothing on it. Move parts to it: right-click a part on another "
            "board, Move to Board. Or remove it in its Properties."
        ).format(board=facts.empty_board)
    if key == "place":
        return t("Put the parts on the board. They are arranged for you; drag any of them afterwards.")
    if key == "route":
        return t(
            "Join the pins on the board. Auto-wire lays the wires on the solder side, under "
            "the board; Ctrl+F turns the board over to see them."
        )
    if key == "check":
        return t("Something on the board needs a look. Show Problems lists each one and where it is.")
    if facts.wiring_to_review:
        # Ready first, and the look offered after: "can be built ... worth a look first"
        # over an orange bar read as a board that was not fine (the newcomer walk).
        return _counted(
            facts.wiring_to_review,
            t("Ready to build. {count} wire is worth a look if you like: Worth a look, "
              "below, shows it."),
            t("Ready to build. {count} wires are worth a look if you like: Worth a look, "
              "below, lists them."),
        )
    return t("The board is ready to build. The build guide takes you through it one part at a time.")


def resume_hint(key: StepKey, facts: WorkflowFacts, *, behind: bool = False) -> str:
    """``step_hint`` for a board not open yet -- Home's, over the board opened last. The
    one hint that points at the window ("Worth a look, below") says what is there once it
    is open instead; every other already reads the same before as after. ``behind`` is
    the board open in the window behind Home (File ▸ Home), which is not opened again but
    gone back to."""
    if key == "build" and facts.wiring_to_review and behind:
        return _counted(
            facts.wiring_to_review,
            t("Ready to build. {count} wire is worth a look if you like, back on the board."),
            t("Ready to build. {count} wires are worth a look if you like, back on the board."),
        )
    if key == "build" and facts.wiring_to_review:
        return _counted(
            facts.wiring_to_review,
            t("Ready to build. {count} wire is worth a look if you like, once it is open."),
            t("Ready to build. {count} wires are worth a look if you like, once it is open."),
        )
    return step_hint(key, facts)


def _counted(count: int, one: str, many: str) -> str:
    """``one`` or ``many`` -- each already through ``t()`` -- with the count in it."""
    return (one if count == 1 else many).format(count=count)


def workflow_steps(facts: WorkflowFacts) -> tuple[StepState, ...]:
    """Every step's status and one line about it. The first step not done is ``current``."""
    parts = facts.parts_off_board + facts.parts_on_board
    # A circuit with an error in it is not drawn yet, whatever else is: an unpowered chip is
    # still unpowered on the finest board, and nothing downstream will say so.
    # A pin connected to nothing is the drawing not being finished -- until somebody goes
    # on without it (``circuit_left``), when it is a part left off the circuit.
    circuit_todo = bool(facts.to_join or facts.valueless)
    circuit_bad = parts > 0 and (
        facts.erc_errors > 0 or (facts.circuit_left and bool(facts.to_join))
    )
    circuit_done = parts > 0 and facts.nets > 0 and not circuit_bad and not circuit_todo
    board_done = facts.board_chosen or facts.parts_on_board > 0
    place_done = (
        facts.parts_on_board > 0 and facts.parts_off_board == 0 and not facts.empty_board
    )
    route_done = place_done and facts.unrouted == 0 and facts.nets > 0
    # Between placing the parts and routing them every net is open, and that is the Wiring
    # step's news: counted as a fault it turned Check red the moment a placement landed and
    # sent Next to the findings instead of to Autoroute. An open once nothing is left to
    # route is a board whose copper does not join what the ratsnest says it does.
    if route_done:
        lvs_errors = facts.lvs_problems
    else:
        lvs_errors = 0 if facts.shorts_wait_for_wiring else facts.lvs_shorts
    check_bad = facts.parts_on_board > 0 and (facts.drc_errors > 0 or lvs_errors > 0)
    check_done = route_done and not check_bad
    build_done = check_done and facts.guide_opened

    # Counted in words -- "1 part", "10 parts" -- where it said "10 part(s)": the bar is
    # on screen the whole time, and nobody writes "(s)". Two keys rather than one with a
    # bracket, so a language that does not inflect after a number says one word for both.
    part_count = _counted(parts, t("{count} part"), t("{count} parts"))
    if parts == 0:
        circuit = t("no parts yet")
    elif circuit_bad and facts.erc_errors:
        errors = _counted(facts.erc_errors, t("{count} error"), t("{count} errors"))
        circuit = f"{part_count} · {errors}"
    elif facts.to_join:
        circuit = f"{part_count} · " + _counted(
            len(facts.to_join), t("{count} still to join"), t("{count} still to join")
        )
    elif facts.nets and facts.valueless:
        circuit = f"{part_count} · " + _counted(
            len(facts.valueless), t("{count} without a value"), t("{count} without a value")
        )
    else:
        circuit = f"{part_count} · {_counted(facts.nets, t('{count} net'), t('{count} nets'))}"
    if parts == 0:
        placed = t("nothing to place")
    elif facts.empty_board and not facts.parts_off_board:
        placed = t("{board} is empty").format(board=facts.empty_board)
    else:
        placed = t("{placed}/{total} on the board").format(
            placed=facts.parts_on_board, total=parts
        )
    if facts.parts_on_board == 0 or facts.nets == 0:
        wired = t("nothing to wire yet")
    elif facts.unrouted:
        wired = _counted(
            facts.unrouted, t("{count} connection to wire"), t("{count} connections to wire")
        )
    else:
        wired = t("all wired")
    if facts.parts_on_board == 0:
        checked = t("nothing to check yet")
    else:
        warnings = (
            facts.drc_warnings - (0 if route_done else facts.drc_unwired) + facts.stray_copper
        )
        errors = _counted(
            facts.drc_errors + lvs_errors, t("{count} error"), t("{count} errors")
        )
        checked = f"{errors} · {_counted(warnings, t('{count} warning'), t('{count} warnings'))}"

    done = {
        "circuit": circuit_done,
        "board": board_done,
        "place": place_done,
        "route": route_done,
        "check": check_done,
        "build": build_done,
    }
    summaries: dict[StepKey, str] = {
        "circuit": circuit,
        "board": facts.board_label,
        "place": placed,
        "route": wired,
        "check": checked,
        "build": t("ready to build") if build_done else t("guide ready"),
    }
    current = next((key for key in STEP_ORDER if not done[key]), "build")
    steps: list[StepState] = []
    for key in STEP_ORDER:
        status: StepStatus
        if (key == "check" and check_bad) or (key == "circuit" and circuit_bad):
            status = "problem"
        elif done[key]:
            status = "done"
        elif key == current:
            status = "current"
        else:
            status = "todo"
        steps.append(
            StepState(
                key=key, status=status, summary=summaries[key], action=step_action(key, facts)
            )
        )
    return tuple(steps)


def next_step(steps: tuple[StepState, ...]) -> StepKey:
    """The step the Next button does: the first, in the order the work is done, that is
    wrong or is the one to do.

    A problem in a step BEFORE the current one comes first -- a circuit error is put right
    before any board is wired. One in a step AFTER it waits: a part moved off its copper
    left connections to wire and a short where its pin landed, and Next said "Show
    Problems" over Wiring, opened a drawer that could not wire anything, and said it again
    (reach's walkthrough, twice in one session). The copper is the wiring's to redo first;
    what is still wrong once it is done is Check's.
    """
    return next(
        (step.key for step in steps if step.status in ("problem", "current")), "build"
    )


# ---------------------------------------------------------------------------
# The widget
# ---------------------------------------------------------------------------

#: How much the step bar says, fullest first (``WorkflowBar._fit``).
type FitMode = Literal["full", "compact", "names", "current", "tiny"]
FIT_MODES: tuple[FitMode, ...] = ("full", "compact", "names", "current", "tiny")


def step_dot(number: int, status: StepStatus) -> QIcon:
    """The round mark in front of a step's name: a tick when it is done, its number --
    filled in the accent when it is the one to do, outlined when it comes later -- and an
    exclamation mark on a problem. Drawn, so it is the same in every font and stays crisp
    on a 200% screen, which a circled digit in the text was not."""
    size = DOT_SIZE
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    ring = QRectF(1, 1, size - 2, size - 2)
    tokens = theme.ACTIVE
    if status == "todo":
        ink = theme.colour("tertiary")
        painter.setPen(QPen(QColor(ink), 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
    else:
        painter.setPen(Qt.PenStyle.NoPen)
        fill = {"done": tokens.bg_hover, "current": tokens.accent, "problem": tokens.danger}
        painter.setBrush(QColor(fill[status]))
        ink = theme.colour("success") if status == "done" else tokens.text_on_accent
    painter.drawEllipse(ring)
    if status == "done":
        tick = QPen(QColor(ink), 1.8)
        tick.setCapStyle(Qt.PenCapStyle.RoundCap)
        tick.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(tick)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(
            [QPointF(size * 0.3, size * 0.52), QPointF(size * 0.45, size * 0.67),
             QPointF(size * 0.72, size * 0.36)]
        )
    else:
        font = QFont()
        font.setPixelSize(round(size * 0.55))
        font.setBold(status != "todo")
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(ring, Qt.AlignmentFlag.AlignCenter, "!" if status == "problem" else str(number))
    painter.end()
    return QIcon(pixmap)


#: The step dots' size, in logical pixels.
DOT_SIZE = 20

#: Motion timings for the step bar (ms), scaled to 0 under Reduce Motion.
_CONNECTOR_MS = 240
_PILL_MS = 220
_HALO_MS = 260


class _StepConnector(QWidget):
    """The short progress track joining two adjacent steps in ``WorkflowBar``.

    Draws a muted track and fills left-to-right in ``theme.ACTIVE.success`` as the preceding
    step completes. Under Reduce Motion (or before the bar is visible) it snaps immediately.

    A step by name has room round its words and the one in the pill has none, so a dash
    halfway between two buttons touched the pill: beside it, it stands ``LEAN`` px away.
    """

    WIDTH, DASH, LEAN = 14, 8, 3

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(self.WIDTH, 12)
        self._progress: float = 0.0
        self._lean = 0
        self._anim: QPropertyAnimation | None = None

    def lean(self, towards: int) -> None:
        """Stand off the pill: -1 where it follows, 1 where it comes before, 0 elsewhere."""
        if self._lean != towards:
            self._lean = towards
            self.update()

    def dash(self) -> tuple[float, float]:
        """Where the track begins and ends, across the connector."""
        start = (self.width() - self.DASH) / 2.0 + self._lean * self.LEAN
        return start, start + self.DASH

    def _get_progress(self) -> float:
        return self._progress

    def _set_progress(self, value: float) -> None:
        clamped = max(0.0, min(1.0, float(value)))
        if clamped != self._progress:
            self._progress = clamped
            self.update()

    progress = Property(float, _get_progress, _set_progress)

    def set_filled(self, filled: bool, *, animate: bool) -> None:
        target = 1.0 if filled else 0.0
        if self._anim is not None:
            self._anim.stop()
            self._anim = None
        dur = motion.duration(_CONNECTOR_MS) if animate else 0
        if dur <= 0 or abs(target - self._progress) < 1e-3:
            self._progress = target
            self.update()
            return
        anim = QPropertyAnimation(self, b"progress", self)
        anim.setDuration(dur)
        anim.setStartValue(self._progress)
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _done() -> None:
            self._progress = target
            self._anim = None
            self.update()

        anim.finished.connect(_done)
        anim.start()
        self._anim = anim

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tokens = theme.ACTIVE
        y = self.height() / 2.0
        x0, x1 = self.dash()
        track_pen = QPen(QColor(tokens.border_strong), 2.0)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawLine(QPointF(x0, y), QPointF(x1, y))
        if self._progress > 1e-3:
            fill_pen = QPen(QColor(tokens.success), 2.2)
            fill_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(fill_pen)
            painter.drawLine(QPointF(x0, y), QPointF(x0 + (x1 - x0) * self._progress, y))
        painter.end()


class WorkflowBar(QWidget):
    """The steps across the header, one line: a dot and a name each, and the step to do
    saying where it stands ("Wiring · 4 connections left").

    A step is a button because it is a place to go: pressing Circuit brings the sheet
    forward, Placement and Wiring the board, Check the findings, Build the guide and the 3D
    view. What it SHOWS is where the document stands on it -- the step to do in full, the
    rest by name, every one's line in its tooltip. It was two lines under a toolbar of its
    own, and the window had three rows of chrome before the board; it is one row now, the
    header's (``ui/header.py``), which also holds the button that does the next step:
    ``next_button`` is made here, because it is this bar's answer, and laid out there.
    """

    stepClicked = Signal(str)
    nextClicked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("workflowBar")
        # As wide as the header can spare: the bar decides how much it says from the width
        # it is given (``_fit``), and centres what it says in it.
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        # The connectors carry the room between two steps.
        layout.setSpacing(0)
        # The bar decides how much it says from the width it is GIVEN (``_fit``), so the
        # layout must not turn the width of its fullest wording into a minimum for the
        # whole window: with it, a 1100 px window could not be made.
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.addStretch(1)
        #: How much each step says: the step to do with its line, every step by name, those
        #: with no dash between them, the step to do by name and the others as dots, or only
        #: the dots.
        self._mode: FitMode = "full"
        self._fitting = False
        self.buttons: dict[StepKey, QToolButton] = {}
        self._connectors: list[_StepConnector] = []
        for index, key in enumerate(STEP_ORDER):
            if index:
                connector = _StepConnector(self)
                layout.addWidget(connector, 0, Qt.AlignmentFlag.AlignVCenter)
                self._connectors.append(connector)
            button = QToolButton()
            button.setObjectName(f"workflowStep_{key}")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setIconSize(QSize(DOT_SIZE, DOT_SIZE))
            button.setAutoRaise(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, k=key: self.stepClicked.emit(k))
            layout.addWidget(button)
            self.buttons[key] = button
        layout.addStretch(1)
        self.next_button = QPushButton()
        self.next_button.setObjectName("workflowNext")
        self.next_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_button.setDefault(False)
        self.next_button.setAutoDefault(False)
        self.next_button.clicked.connect(lambda: self.nextClicked.emit(self._next))
        self._next: StepKey = "circuit"
        self.steps: tuple[StepState, ...] = ()
        self._pill_rect: QRectF = QRectF()
        self._pill_key: StepKey | None = None
        self._pill_status: StepStatus = "current"
        self._pill_anim: QVariantAnimation | None = None
        self._prev_statuses: dict[StepKey, StepStatus] = {}
        self._done_halos: dict[StepKey, float] = {}
        self._halo_anims: dict[StepKey, QVariantAnimation] = {}
        # The one accent button in the window: what the next step is, done when pressed.
        # Warning-filled while a problem outranks the next step (``[problem="true"]``).
        theme.variant(self.next_button, "primary")

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def _label(self, step: StepState, mode: str) -> str:
        if mode == "tiny":
            return ""
        # The step Next does is said in full even when it is done: the last one, once the
        # guide has been opened, is where the walk ends, and "Build · ready to build" is
        # the one place that says so.
        doing = step.status in ("current", "problem") or step.key == self._next
        if mode == "current" and not doing:
            return ""
        if mode == "full" and doing:
            return f"{step_title(step.key)} · {step.summary}"
        return step_title(step.key)

    def _write_labels(self, mode: str) -> None:
        for step in self.steps:
            self.buttons[step.key].setText(self._label(step, mode))
        # The dashes between the steps go before any name does: a name says where a click
        # goes, and five bare ticks in a row said nothing.
        for connector in self._connectors:
            connector.setVisible(mode != "names")

    def _fit(self) -> None:
        """Say as much as the width allows: the step to do in full, then names only, then
        the names without the dashes between them, then the step to do's name alone, then
        the dots alone.

        The fourth is for a 1280 x 720 laptop, where every name did not fit and the bar went
        straight to six numbered dots (the release walkthrough): which step you are on is
        the one word the bar is for.

        Measured by writing each wording and asking the layout, fullest first, because the
        widths are the font's and the language's -- "Kablolama" is not "Wiring". What a
        step stops saying is still in its tooltip.
        """
        if self._fitting or not self.steps:
            return
        layout = self.layout()
        if layout is None:
            return
        self._fitting = True
        try:
            chosen: FitMode = "tiny"
            for mode in FIT_MODES:
                self._write_labels(mode)
                if layout.sizeHint().width() <= self.width():
                    chosen = mode
                    break
            self._write_labels(chosen)
            self._mode = chosen
        finally:
            self._fitting = False

    def _active_pill_target(self) -> tuple[StepKey | None, StepStatus, QRectF]:
        if not self.steps:
            return None, "current", QRectF()
        active = next((s for s in self.steps if s.key == self._next), self.steps[0])
        button = self.buttons[active.key]
        return active.key, active.status, QRectF(button.geometry())

    def _update_pill(self, *, animate: bool) -> None:
        layout = self.layout()
        if layout is not None:
            layout.activate()
        key, status, target = self._active_pill_target()
        prev_key = self._pill_key
        self._pill_key = key
        self._pill_status = status
        for (before, after), connector in zip(
            itertools.pairwise(STEP_ORDER), self._connectors, strict=True
        ):
            connector.lean(-1 if after == key else 1 if before == key else 0)
        if target.isEmpty():
            if self._pill_anim is not None:
                self._pill_anim.stop()
                self._pill_anim = None
            self._pill_rect = QRectF()
            self.update()
            return
        dur = motion.duration(_PILL_MS) if animate else 0
        if (
            dur <= 0
            or self._pill_rect.isEmpty()
            or not self.isVisible()
            or prev_key is None
            or prev_key == key
        ):
            if self._pill_anim is not None:
                self._pill_anim.stop()
                self._pill_anim = None
            self._pill_rect = target
            self.update()
            return
        if self._pill_anim is not None:
            self._pill_anim.stop()
        anim = QVariantAnimation(self)
        anim.setDuration(dur)
        anim.setStartValue(QRectF(self._pill_rect))
        anim.setEndValue(QRectF(target))
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _on_value(val: object) -> None:
            if isinstance(val, QRectF):
                self._pill_rect = val
                self.update()

        def _on_finished() -> None:
            _, _, final_rect = self._active_pill_target()
            if not final_rect.isEmpty():
                self._pill_rect = final_rect
            self._pill_anim = None
            self.update()

        anim.valueChanged.connect(_on_value)
        anim.finished.connect(_on_finished)
        anim.start()
        self._pill_anim = anim

    def _trigger_done_halo(self, key: StepKey) -> None:
        dur = motion.duration(_HALO_MS)
        if dur <= 0 or not self.isVisible():
            return
        existing = self._halo_anims.pop(key, None)
        if existing is not None:
            existing.stop()
        anim = QVariantAnimation(self)
        anim.setDuration(dur)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _on_value(val: object, k: StepKey = key) -> None:
            self._done_halos[k] = float(val) if isinstance(val, (int, float)) else 1.0
            self.update()

        def _on_finished(k: StepKey = key) -> None:
            self._done_halos.pop(k, None)
            self._halo_anims.pop(k, None)
            self.update()

        anim.valueChanged.connect(_on_value)
        anim.finished.connect(_on_finished)
        self._done_halos[key] = 0.0
        self._halo_anims[key] = anim
        anim.start()

    def paintEvent(self, event: QPaintEvent) -> None:
        if self._pill_rect.isEmpty() and not self._done_halos:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tokens = theme.ACTIVE
        if not self._pill_rect.isEmpty():
            if self._pill_status == "problem":
                fill_hex, stroke_hex = tokens.danger_subtle, tokens.danger
            elif self._pill_status == "done":
                fill_hex, stroke_hex = tokens.success_subtle, tokens.success
            else:
                fill_hex, stroke_hex = tokens.accent_subtle, tokens.accent
            rect = self._pill_rect.adjusted(0.5, 0.5, -0.5, -0.5)
            radius = min(rect.height() / 2.0, 14.0)
            stroke = QColor(stroke_hex)
            stroke.setAlphaF(0.32)
            painter.setBrush(QColor(fill_hex))
            painter.setPen(QPen(stroke, 1.0))
            painter.drawRoundedRect(rect, radius, radius)
        for key, progress in list(self._done_halos.items()):
            button = self.buttons.get(key)
            if button is None:
                continue
            geom = button.geometry()
            if geom.isEmpty():
                continue
            cx = geom.left() + 8.0 + DOT_SIZE / 2.0 if button.text() else geom.center().x()
            cy = geom.center().y()
            radius = DOT_SIZE * (0.46 + 0.42 * progress)
            halo = QColor(tokens.success)
            halo.setAlphaF(max(0.0, (1.0 - progress) * 0.65))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(halo, 1.8))
            painter.drawEllipse(QPointF(cx, cy), radius, radius)
        painter.end()

    def refresh_theme(self) -> None:
        """Redraw the step dots, connectors and highlight pill in the active theme."""
        for number, step in enumerate(self.steps, start=1):
            button = self.buttons.get(step.key)
            if button is not None:
                button.setIcon(step_dot(number, step.status))
        for connector in self._connectors:
            connector.update()
        self.update()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._fit()
        self._update_pill(animate=False)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()
        self._update_pill(animate=False)

    def set_steps(self, steps: tuple[StepState, ...]) -> None:
        had_steps = bool(self.steps)
        prev_statuses = dict(self._prev_statuses)
        self.steps = steps
        self._next = next_step(steps)
        for number, step in enumerate(steps, start=1):
            button = self.buttons[step.key]
            button.setIcon(step_dot(number, step.status))
            button.setText(self._label(step, self._mode))
            button.setToolTip(
                f"<b>{number}. {step_title(step.key)}</b> — {step.summary}"
                f"<br>{step_tooltip(step.key)}"
            )
            # Its look is the sheet's, by status (``#workflowBar QToolButton[status=...]``).
            button.setProperty("status", step.status)
            theme.restyle(button)
            if had_steps and prev_statuses.get(step.key) != "done" and step.status == "done":
                self._trigger_done_halo(step.key)
            self._prev_statuses[step.key] = step.status
        animate = had_steps and self.isVisible()
        for index, connector in enumerate(self._connectors):
            connector.set_filled(steps[index].status == "done", animate=animate)
        label = next(step.action for step in steps if step.key == self._next)
        problem = any(step.status == "problem" for step in steps)
        self.next_button.setText(("⚠ " if problem else "") + label)
        self.next_button.setProperty("problem", problem)
        theme.restyle(self.next_button)
        self._fit()
        self._update_pill(animate=animate)

    @property
    def next_key(self) -> StepKey:
        return self._next

    @property
    def fit_mode(self) -> FitMode:
        """How much the bar says at its width now (``_fit``)."""
        return self._mode

    @property
    def pill_rect(self) -> QRectF:
        """Current painted rect of the active-step highlight pill."""
        return QRectF(self._pill_rect)

    @property
    def connector_progress(self) -> tuple[float, ...]:
        """Fill progress (0..1) of each connector between adjacent steps."""
        return tuple(c._get_progress() for c in self._connectors)

