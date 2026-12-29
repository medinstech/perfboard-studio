"""The build guide at the bench: assembly mode, one step at a time.

THE WINDOW BECOMES A WORKBENCH. With the guide in front, the editing panels step aside
(``AssemblyMode``) and the bench takes the window in three columns: every step of the build
down the left, ticked as it is done; the board in the middle, as it stands at the step,
cropped onto it with the hole names at its edges and each pin's hole called out; and on the
right what to do, in numbered sub-steps large enough to read from across the bench, with
which way round, what to look for and the phase's checks under it. Back and Done walk the
build, and so do the keys: Space is done, the arrows step. Chosen 2026-11-26 from three
candidates rendered on the NE555 board (the card put right, this, and a print-like sheet).

The guide was a dense tree first -- every phase, step and check of the build in one list a
few hundred pixels wide -- which is the right shape for seeing the whole build and the
wrong one for doing it. The tree is still there, one click away (Overview), and the rail
on the left is the build at a glance; a narrow panel hides the rail and shows a bar of the
phases instead, and a narrower one stacks the picture over the instruction.

EVERYTHING DONE AT THE BENCH IS AN ITEM, in the order it is done:

- phase 0's jobs (``guide.PhaseTask``): the board cut to size, its mounting holes drilled,
  hole A1 marked -- the summary always said them, and nothing could be ticked;
- a stripboard's track cuts, each with its own picture: the first thing done and the one
  most often forgotten;
- every step of every phase;
- the last phase's checks: its measurements together as one item -- every short test made
  with no power, a row each to tick -- then each look before power its own item, the ICs
  fitted on their pin 1 among them, and the power-up last. "Closing up" has no step, so a
  builder walking the bench never saw the one measurement to make before power goes on.
  Done on a check's own item is the builder saying it is right; a measurement is ticked on
  its row, and nothing else ticks one;
- each cable of a system's harness (``harness.py``), fitted once every board is built --
  to connectors already soldered -- and checked end to end before anything is powered,
  under a phase of its own: "9. Harness". Nine, because the guide's phases stop at eight and
  a check's tick is kept under its phase's number (``check_key``): a harness check numbered
  8 would have shared Closing up's store. A cable is pictured on the finished board, at this
  board's end of it.

THE BUILD HAS AN END. The last item's button says "Done ✓", and pressing it shows what is
left rather than nothing at all. The ending says whether every step is ticked (and goes to
the first one that is not), lists the checks not ticked yet to tick there -- of EVERY phase
-- and offers the export and Save. It ticks nothing on the builder's behalf: a check is a
measurement, and only the person holding the meter knows whether it read what it should.

PRESENTATION ONLY. Every word of a step, its order and its checks are the guide's (the
engine's, in the guide's language); the window adds the frame and the sub-steps it reads off
the step's facts. The ticks are the window's one store of them (``MainWindow._done_steps``),
so ticking here and in the overview cannot disagree. Every colour is read from the theme
when it is used, and ``refresh_theme`` reads them again: the bench follows a live switch.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass, replace
from html import escape
from typing import Literal

from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QGuiApplication,
    QHideEvent,
    QIcon,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QDockWidget,
    QFrame,
    QGraphicsScene,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.breadboard import has_breadboard_pattern, is_breadboard
from perfboard_studio.connectivity import FootprintLookup, PhysicalPinRef
from perfboard_studio.geometry import all_pin_holes, column_label, format_hole, row_label
from perfboard_studio.guide import (
    CONDUCTOR_WORDS,
    Checkpoint,
    ConductorStep,
    Guide,
    GuidePhase,
    GuideStep,
    PartStep,
    PhaseTask,
    TrackCutJob,
    step_focus,
)
from perfboard_studio.guide_export import harness_end
from perfboard_studio.harness import HarnessCable, HarnessWire
from perfboard_studio.model import Board, BoardSide, HoleCoord, PerfDocument, pin_name_of
from perfboard_studio.phrasebook import Phrasebook, phrasebook
from perfboard_studio.rework import Change, Fitted, soldered_at

from . import theme
from .bodies import (
    AXIAL_ARCHETYPES,
    BAND_COLOUR_NAMES,
    BODY_STYLES,
    parse_resistance,
    resistance_bands,
)
from .i18n import t
from .readaloud import Voice, no_voice, spoken
from .view2d import (
    CONDUCTOR_STYLE,
    LEAD,
    RUN_SCREEN_COLOUR,
    SPINE_CORE,
    TRACE_END_COLOUR,
    TRACE_START_COLOUR,
    WIRE_END_TIN,
    explicit_colour,
    hole_to_screen,
    named_insulation,
)

#: The harness's phase number on the bench: after the guide's last, Closing up (8).
HARNESS_PHASE = 9

#: A part with more pins than this has only its pin 1 called out in the picture: a DIP-28's
#: every hole named was a picture of labels.
CALLOUT_PINS = 8


@dataclass(frozen=True, slots=True)
class HarnessPhase:
    """The system's cables, as one more phase on the bench (see the module's note): what a
    phase is to the bench -- a number, a title, its checks -- and no more."""

    number: int
    title: str
    checkpoints: tuple[Checkpoint, ...]


@dataclass(frozen=True, slots=True)
class ReworkPhase:
    """What was soldered and has been changed in the design since, before everything else: a new
    part does not go into a hole with the old one still in it."""

    title: str
    number: int = -1
    checkpoints: tuple[Checkpoint, ...] = ()


type BenchPhase = GuidePhase | HarnessPhase | ReworkPhase


def phase_said(phase: BenchPhase) -> str:
    """A phase by its number and its name. What is to come out is no part of the build, and has
    no number in it."""
    return phase.title if isinstance(phase, ReworkPhase) else f"{phase.number}. {phase.title}"


#: What a thing to take out again is ticked under, before what it is about (``step_focus``).
TAKEN_OUT = "taken:"


def taken_out_key(focus: str) -> str:
    return TAKEN_OUT + focus

type ItemKind = Literal["task", "cut", "part", "conductor", "measure", "check", "cable", "rework"]

#: What a meter reads, ticked as a row under an item rather than walked one by one: the
#: last phase's are one item of them all (see the module's note).
MEASUREMENTS = frozenset({"continuity", "isolation", "resistance"})


@dataclass(frozen=True, slots=True)
class BenchItem:
    """One thing done at the bench: a job of phase 0, a stripboard's track cut, a step of
    the guide, a check of the last phase, or a cable of the harness."""

    #: What the tick is kept under: ``task:<kind>``, ``cut:col,row``, the step's
    #: ``step_focus``, the check's ``check_key`` or ``cable:<id>``.
    key: str
    phase: BenchPhase
    #: The item in one line, as the overview's list says it.
    title: str
    #: The step's index in the guide's flat list -- what the 3D slider and
    #: ``document_at_step`` count in -- or None for anything that is not a step.
    step_index: int | None
    holes: tuple[HoleCoord, ...]
    #: Done from the solder side: a trace, a wire below, a cut. The picture is from there.
    solder_side: bool
    polarity: str | None
    #: What to read off the card besides the instruction: (what, value).
    facts: tuple[tuple[str, str], ...]
    notes: tuple[str, ...]
    #: The component to select in the picture, if the item is about one part.
    component_id: str | None = None
    #: Done on the finished board -- a cable, or a check made once every part is soldered:
    #: pictured as the board stands at the end, not at a step of its build.
    built: bool = False
    kind: ItemKind = "part"
    #: What is to come out again, of a "rework" item: pictured as it was put in.
    change: Change | None = None
    #: The large line at the top of the instruction ("R1  10k"), and the one under it (the
    #: package, in words). An empty headline is the title.
    headline: str = ""
    subline: str = ""
    #: The instruction as a paragraph -- a job's, a check's -- and as numbered sub-steps.
    said: str = ""
    how: tuple[str, ...] = ()
    #: What it should look or read like once done.
    expected: str = ""
    #: A check that must pass before power goes on.
    blocking: bool = False
    #: A part's reference and its pins' holes, which is how a check's probes, named by pin,
    #: are found on the board.
    ref: str = ""
    pin_holes: tuple[tuple[str, HoleCoord], ...] = ()
    board: Board | None = None
    #: Rich visual metadata used by the Build Guide's step visual strip and callouts.
    conductor_id: str | None = None
    wire_color: str = ""
    wire_kind: str = ""
    wire_cut_mm: float | None = None
    wire_strip_mm: float | None = None
    wire_awg: int | None = None
    resistor_bands: tuple[str, ...] = ()
    endpoint_labels: tuple[str, str] = ("", "")
    value: str = ""
    total_pins: int = 0
    #: Practical workbench context for the right pane.
    #: Each entry is (pin, hole, net_name, connected_partner).
    pin_connections: tuple[tuple[str, str, str, str], ...] = ()
    #: (1-based index inside this phase, total items in this phase).
    phase_position: tuple[int, int] = (0, 0)
    next_step_preview: str = ""
    electrical_summary: str = ""
    #: What the voice says in place of ``how``, and which of the notes it reads (``readaloud``).
    how_aloud: tuple[str, ...] = ()
    notes_aloud: tuple[str, ...] = ()

    @property
    def heading(self) -> str:
        return self.headline or self.title


def check_key(phase: BenchPhase, check: Checkpoint) -> str:
    """What a check's tick is kept under, beside the steps' in the same store."""
    return f"check:{phase.number}:{check.title}"


def bench_items(
    guide: Guide,
    steps: list[GuideStep],
    ends_here: Mapping[str, str] | None = None,
    pin_nets: Mapping[HoleCoord, tuple[str, str]] | None = None,
    changed: Sequence[Change] = (),
    soldered: Mapping[str, Fitted] | None = None,
) -> list[BenchItem]:
    """Everything done at the bench, in the guide's order (see the module's note).

    ``ends_here`` is each cable's connector on this board, by cable id: where a cable's
    step is pictured. A cable with no end on this board is pictured as the whole board.
    ``soldered`` is what each ticked step put on the board, and ``changed`` what of it is not
    that way in the design any more (``rework``).
    ``pin_nets`` maps a hole to ``(net_name, connected_partner_summary)`` for the right
    pane's connections table."""
    say = phrasebook(guide.language)
    board = guide.board
    again = ReworkPhase(t("Changed since soldering"))
    items: list[BenchItem] = _rework_items(changed, soldered or {}, again, board)
    index = {id(step): number for number, step in enumerate(steps)}
    parts = {
        step.ref: step
        for phase in guide.phases
        for step in phase.steps
        if isinstance(step, PartStep)
    }
    pin_at: dict[HoleCoord, str] = {}
    for pstep in parts.values():
        for pin, hole in pstep.pin_holes:
            if hole not in pin_at:
                pin_at[hole] = f"{pstep.ref}.{pin}"
    last = guide.phases[-1] if guide.phases else None
    for number, phase in enumerate(guide.phases):
        if number == 0:
            items.extend(_task_item(task, phase, board) for task in phase.tasks)
            items.extend(_cut_item(cut, phase, board, say) for cut in guide.track_cuts)
        for step in phase.steps:
            items.append(
                _step_item(step, phase, index.get(id(step)), board, say, pin_at, pin_nets)
            )
        if phase is last and not phase.steps:
            if any(check.kind in MEASUREMENTS for check in phase.checkpoints):
                items.append(_measure_item(phase, board))
            items.extend(
                _check_item(check, phase, parts, board)
                for check in phase.checkpoints
                if check.kind not in MEASUREMENTS
            )
    if guide.harness:
        harness = HarnessPhase(
            HARNESS_PHASE,
            say("Harness"),
            tuple(check for cable in guide.harness for check in cable.checkpoints),
        )
        by_id = {step.component_id: step for step in parts.values()}
        for cable in guide.harness:
            connector = (ends_here or {}).get(cable.cable_id)
            items.append(_cable_item(cable, harness, by_id.get(connector or ""), say, board))
    return _enrich_bench_sequence(items)


def _enrich_bench_sequence(items: list[BenchItem]) -> list[BenchItem]:
    """Fill phase progress position (k / N) and 'Up next' preview onto every item."""
    if not items:
        return items
    phase_totals: dict[int, int] = {}
    for item in items:
        phase_totals[id(item.phase)] = phase_totals.get(id(item.phase), 0) + 1
    phase_seen: dict[int, int] = {}
    enriched: list[BenchItem] = []
    for idx, item in enumerate(items):
        pid = id(item.phase)
        pos = phase_seen.get(pid, 0) + 1
        phase_seen[pid] = pos
        nxt_item = items[idx + 1] if idx + 1 < len(items) else None
        nxt = (
            (nxt_item.heading if nxt_item.kind == "part" else nxt_item.title)
            if nxt_item is not None
            else ""
        )
        enriched.append(
            replace(item, phase_position=(pos, phase_totals[pid]), next_step_preview=nxt)
        )
    return enriched


def bench_phases(guide: Guide, items: Sequence[BenchItem]) -> list[BenchPhase]:
    """The guide's phases, then the harness's when ``items`` have one -- the very object
    the items carry, since the bench tells a phase by identity."""
    harness = next((item.phase for item in items if isinstance(item.phase, HarnessPhase)), None)
    again = next((item.phase for item in items if isinstance(item.phase, ReworkPhase)), None)
    return [
        *([again] if again is not None else []), *guide.phases, *([harness] if harness is not None else []),
    ]


def pin_names(
    document: PerfDocument, lookup: FootprintLookup, component_id: str
) -> dict[HoleCoord, str]:
    """What each of a part's leads is called, by the hole it goes in: its own name for it
    ("VCC", "K") where it has one, its number where it has not -- the callouts' words."""
    component = next((c for c in document.components if c.id == component_id), None)
    footprint = lookup(component.footprint_id) if component is not None else None
    if component is None or footprint is None:
        return {}
    return {
        hole: pin_name_of(component, pin) or str(pin.number)
        for pin, hole in all_pin_holes(component, footprint)
    }


# -- what each kind of item says --------------------------------------------------------------


def _bold(text: str) -> str:
    return f"<b>{text}</b>"


def _holes_said(holes: Sequence[HoleCoord], board: Board, most: int = 4) -> str:
    shown = "  ".join(_bold(format_hole(hole, board)) for hole in holes[:most])
    return shown + (" …" if len(holes) > most else "")


def task_key(task: PhaseTask) -> str:
    """What a Preparation job is ticked under, on the bench and in the Overview alike."""
    return f"task:{task.kind}"


def _task_item(task: PhaseTask, phase: GuidePhase, board: Board) -> BenchItem:
    return BenchItem(
        key=task_key(task), phase=phase, title=task.title, step_index=None,
        holes=task.holes, solder_side=False, polarity=None, facts=(), notes=(),
        kind="task", said=task.instruction, board=board,
    )


def _rework_items(
    changed: Sequence[Change], soldered: Mapping[str, Fitted], phase: ReworkPhase, board: Board
) -> list[BenchItem]:
    coming_out = {change.focus for change in changed}
    staying = {hole for focus, was in soldered.items() if focus not in coming_out for hole in soldered_at(was)}
    notes: tuple[str, ...] = ()
    if len(changed) >= _MANY and 2 * len(changed) > len(soldered):
        notes = (t("{count} of the {total} things soldered come out: a new board may be less work.").format(
            count=len(changed), total=len(soldered)),)
    # A trace that only goes on further has nothing to take off: its own step is to do again.
    items = [_rework_item(change, phase, board, staying) for change in changed if change.take_out]
    return [replace(items[0], notes=(*notes, *items[0].notes)), *items[1:]] if items else []


def _rework_item(
    change: Change, phase: ReworkPhase, board: Board, staying: Set[HoleCoord]
) -> BenchItem:
    """Something to take out again, and what goes in its place."""
    was, joints = change.was, soldered_at(change.was)
    shared = [hole for hole in joints if hole in staying]
    notes: tuple[str, ...] = ()
    if shared:
        notes = (t("Something else is soldered at {holes} too: look at that joint again afterwards.").format(
            holes=", ".join(format_hole(hole, board) for hole in shared[:_HOLES_NAMED])),)
    where = ", ".join(_bold(format_hole(hole, board)) for hole in joints[:_HOLES_NAMED])
    if len(joints) > _HOLES_NAMED:
        where += " …"
    if was.kind == "part":
        how: tuple[str, ...] = (t("Heat each joint and draw the lead out: {holes}.").format(holes=where),)
        if change.put_in:
            how += (t("Clear the holes with a solder pump or wick, or nothing new goes in."),)
    elif was.kind == "conductor":
        how = (
            t("Take it off where it is soldered: {holes}.").format(holes=where),
            t("Look for solder left between two pads."),
        )
    else:
        how = ()
    return BenchItem(
        key=taken_out_key(change.focus), phase=phase, title=change.take_out, step_index=None,
        holes=joints or was.holes, solder_side=was.side == "bottom", polarity=None, facts=(), notes=notes,
        component_id=change.focus if was.kind == "part" else None,
        conductor_id=change.focus if was.kind == "conductor" else None,
        built=True, kind="rework", change=change,
        said=change.put_in or (t("The design no longer has it.") if was.kind != "cut" else ""),
        how=how, board=board,
    )


#: More holes than this are not a sentence, and the picture rings every one of them.
_HOLES_NAMED = 6

#: Fewer things than this to take out are less work than a new board, whatever share they are.
_MANY = 6


def _cut_item(cut: TrackCutJob, phase: GuidePhase, board: Board, say: Phrasebook) -> BenchItem:
    hole = format_hole(cut.at, board)
    return BenchItem(
        key=f"cut:{cut.at.col},{cut.at.row}", phase=phase, title=f"{hole} · {cut.strip}",
        step_index=None, holes=(cut.at, *(cut.separates or ())), solder_side=True,
        polarity=None, facts=(), notes=(say("Cut these tracks first"),), kind="cut",
        how=(
            t("Drill out the copper at {hole}, turning the bit by hand.").format(hole=_bold(hole)),
            t("Check with the meter that the strip is open across it."),
        ),
        board=board,
    )


def _measure_item(phase: GuidePhase, board: Board) -> BenchItem:
    """The last phase's measurements as one item, each a row to tick under it."""
    return BenchItem(
        key=f"measure:{phase.number}", phase=phase, title=t("Measure before power"),
        step_index=None, holes=(), solder_side=False, polarity=None, facts=(), notes=(),
        built=True, kind="measure",
        said=t("With no power on the board, measure each pair on the list and tick it when it reads "
               "what it should."),
        blocking=True, board=board,
    )


def _check_item(
    check: Checkpoint, phase: GuidePhase, parts: Mapping[str, PartStep], board: Board
) -> BenchItem:
    """One of the last phase's checks as an item of its own: where to put the probes is its
    picture, and the part it is about -- an IC fitted on its pin 1 -- is selected in it."""
    holes = check.holes or _pin_holes(check.pins, parts)
    refs = {pin.component_ref for pin in check.pins}
    part = parts.get(next(iter(refs))) if len(refs) == 1 else None
    return BenchItem(
        key=check_key(phase, check), phase=phase, title=check.title, step_index=None,
        holes=holes, solder_side=False, polarity=None, facts=(), notes=(),
        component_id=part.component_id if part is not None else None, built=True,
        kind="check", said=check.instruction, expected=check.expected,
        blocking=check.blocking, board=board,
    )


def _pin_holes(
    pins: Sequence[PhysicalPinRef], parts: Mapping[str, PartStep]
) -> tuple[HoleCoord, ...]:
    holes: list[HoleCoord] = []
    for ref in pins:
        part = parts.get(ref.component_ref)
        hole = next((at for pin, at in part.pin_holes if pin == ref.pin), None) if part else None
        if hole is not None:
            holes.append(hole)
    return tuple(holes)


def _cut_said(wire: HarnessWire, say: Phrasebook) -> str:
    length = say("cut to fit") if wire.cut_mm is None else f"{wire.cut_mm:.0f} mm"
    return f"{length} · AWG {wire.awg}"


def _cable_item(
    cable: HarnessCable, phase: HarnessPhase, here: PartStep | None, say: Phrasebook,
    board: Board,
) -> BenchItem:
    """One cable: which connector goes to which, each wire by its colour from end to end,
    what to cut, and its steps -- the guide's own words, as the export gives them."""
    title = cable.ref
    if cable.wires:
        a, b = cable.wires[0].a, cable.wires[0].b
        title = f"{cable.ref} — {a.board} {a.ref} → {b.board} {b.ref}"
    facts = [
        (say(wire.colour), f"{harness_end(wire.a, say)} → {harness_end(wire.b, say)}")
        for wire in cable.wires
    ]
    cuts = list(dict.fromkeys(_cut_said(wire, say) for wire in cable.wires))
    if cuts:
        facts.append((t("Wire to cut"), ", ".join(cuts)))
    return BenchItem(
        key=f"cable:{cable.cable_id}",
        phase=phase,
        title=title,
        step_index=None,
        holes=tuple(hole for _pin, hole in here.pin_holes) if here is not None else (),
        solder_side=False,
        polarity=None,
        facts=tuple(facts),
        notes=(),
        component_id=here.component_id if here is not None else None,
        built=True,
        kind="cable",
        # Shown as rich text, as every sub-step is: the guide's words, escaped.
        how=tuple(escape(line) for line in (*cable.steps, *((cable.note,) if cable.note else ()))),
        board=board,
    )


def _notes_aloud(step: PartStep, say: Phrasebook) -> tuple[str, ...]:
    """A part's notes, all but how tall it is: that a socket goes in here and not the chip, which
    way a terminal's mouth looks, which wire is which. A step read without them had the module
    itself soldered to the board."""
    tall = {say(template, height=step.height_mm) for template in (
        "{height:.0f} mm tall — check it clears anything meant to go over the board "
        "before you push it in.",
        "{height:.0f} mm tall — check it clears anything meant to go over the board "
        "before you solder it down.",
    )}
    return tuple(note for note in step.notes if note not in tall)


def _step_item(
    step: GuideStep,
    phase: GuidePhase,
    index: int | None,
    board: Board,
    say: Phrasebook,
    pin_at: Mapping[HoleCoord, str] | None = None,
    pin_nets: Mapping[HoleCoord, tuple[str, str]] | None = None,
) -> BenchItem:
    net_map = pin_nets or {}
    if isinstance(step, PartStep):
        holes = tuple(hole for _pin, hole in step.pin_holes)
        facts: tuple[tuple[str, str], ...] = (
            (t("Holes"), "  ".join(f"{pin}: {format_hole(hole, board)}" for pin, hole in step.pin_holes)),
            (t("Height"), f"{step.height_mm:.1f} mm"),
        )
        if step.cabled:
            # Its notes give each lead by name and hole ("VCC in C4"); pin numbers beside
            # them said the same holes a second time in a language the module does not use.
            facts = facts[1:]
        bands: tuple[str, ...] = ()
        if step.archetype in AXIAL_ARCHETYPES and not step.polarity:
            ohms = parse_resistance(step.value)
            if ohms is not None:
                found_bands = resistance_bands(ohms)
                if found_bands is not None:
                    bands = found_bands
        conns: list[tuple[str, str, str, str]] = []
        for pin, hole in step.pin_holes:
            addr = format_hole(hole, board)
            net_name, partner = net_map.get(hole, ("", ""))
            # Drop self-reference from partner summary when present.
            self_tok = f"{step.ref}.{pin}"
            clean_parts = [
                tok.strip() for tok in partner.split(",") if tok.strip() and tok.strip() != self_tok
            ]
            conns.append((str(pin), addr, net_name, ", ".join(clean_parts[:2])))
        return BenchItem(
            key=step_focus(step), phase=phase, title=step.title, step_index=index,
            # A part on the solder side is fitted from there, and pictured from there.
            holes=holes, solder_side=step.side == "bottom", polarity=step.polarity, facts=facts,
            notes=step.notes, component_id=step.component_id, kind="part",
            headline=f"{step.ref}  {step.value}".strip(), subline=step.footprint_name,
            how=_part_how(step, board), ref=step.ref, pin_holes=step.pin_holes, board=board,
            resistor_bands=bands, value=step.value, total_pins=len(step.pin_holes),
            pin_connections=tuple(conns), how_aloud=_part_how(step, board, aloud=True),
            notes_aloud=_notes_aloud(step, say),
        )
    assert isinstance(step, ConductorStep)
    facts = ((t("Holes"), step.span),)
    if step.cut is not None:
        facts = (*facts, (t("Wire to cut"), f"{step.cut.cut_mm:.0f} mm · AWG {step.cut.awg}"))
    endpoints = ("", "")
    conns = []
    if step.path:
        p_map = pin_at or {}
        a_hole, b_hole = step.path[0], step.path[-1]
        a_addr = format_hole(a_hole, board)
        b_addr = format_hole(b_hole, board)
        a_pin = p_map.get(a_hole)
        b_pin = p_map.get(b_hole)
        endpoints = (
            f"{a_addr} · {a_pin}" if a_pin else a_addr,
            f"{b_addr} · {b_pin}" if b_pin else b_addr,
        )
        conns = [
            ("1", a_addr, step.net_name, a_pin or "—"),
            ("2", b_addr, step.net_name, b_pin or "—"),
        ]
    elec_bits: list[str] = [f"{step.length_mm:.1f} mm"]
    if step.resistance_ohm is not None:
        elec_bits.append(f"≈ {step.resistance_ohm * 1000:.1f} mΩ")
    if step.drop_mv is not None:
        elec_bits.append(f"{step.drop_mv:.0f} mV")
    return BenchItem(
        key=step_focus(step), phase=phase, title=step.title, step_index=index,
        holes=step.path, solder_side=step.side == "bottom", polarity=None, facts=facts,
        notes=step.notes, kind="conductor", headline=step.net_name,
        subline=f"{_conductor_word(step, say)} · {step.span}",
        how=_conductor_how(step, board, say), board=board,
        conductor_id=step.conductor_id,
        wire_color=step.cut.colour if step.cut is not None else "",
        wire_kind=step.conductor_kind,
        wire_cut_mm=step.cut.cut_mm if step.cut is not None else (step.spine.length_mm if step.spine is not None else None),
        wire_strip_mm=step.cut.strip_mm if step.cut is not None and step.cut.insulated else None,
        wire_awg=step.cut.awg if step.cut is not None else None,
        endpoint_labels=endpoints,
        pin_connections=tuple(conns),
        electrical_summary="  ·  ".join(elec_bits),
    )


def _conductor_word(step: ConductorStep, say: Phrasebook) -> str:
    return say(CONDUCTOR_WORDS[step.conductor_kind])


#: A part's holes are shown as far as this many, and said as far: past it, where pin 1 goes.
_HOLES_NAMED = 4


def _part_how(step: PartStep, board: Board, aloud: bool = False) -> tuple[str, ...]:
    """A part's step, in the order the hands do it: bend, fit, solder. ``aloud`` is for the
    voice, which cannot say "…"."""
    holes = _holes_said([hole for _pin, hole in step.pin_holes], board, _HOLES_NAMED)
    if step.archetype == "flying-leads" and not is_breadboard(board):
        # Nothing is fitted: the part is on the panel, and these are the ends of its wires.
        return (
            t("Put its wires into {holes}, each in its own.").format(holes=holes),
            t("Solder each wire on the other side and trim it."),
        )
    if aloud and len(step.pin_holes) > _HOLES_NAMED:
        pin, first = step.pin_holes[0]
        fields = {"pin": pin, "hole": _bold(format_hole(first, board)), "count": len(step.pin_holes)}
        if is_breadboard(board):
            return (t("Press it in with pin {pin} in {hole}, {count} pins in all.").format(**fields),)
        turned = step.side == "bottom"
        return (
            (t("Fit it from the solder side with pin {pin} in {hole}, {count} pins in all.") if turned
             else t("Fit it from the component side with pin {pin} in {hole}, {count} pins in all.")).format(**fields),
            t("Solder each leg on the component side and trim it.") if turned
            else t("Turn the board over, solder each leg and trim it."),
        )
    if is_breadboard(board):
        return (t("Press it into {holes}.").format(holes=holes),)
    how: list[str] = []
    if step.bend_template_mm:
        how.append(t("Bend the legs to {mm} mm apart.").format(mm=f"{step.bend_template_mm:.1f}"))
    if step.side == "bottom":
        how.append(t("Fit it from the solder side into {holes}.").format(holes=holes))
    else:
        how.append(t("Fit it from the component side into {holes}.").format(holes=holes))
    if step.side == "bottom":
        how.append(t("Solder each leg on the component side and trim it."))
    else:
        how.append(t("Turn the board over, solder each leg and trim it."))
    return tuple(how)


def _conductor_how(step: ConductorStep, board: Board, say: Phrasebook) -> tuple[str, ...]:
    """A connection, in the order the hands do it -- which depends on what it is made of."""
    if not step.path:
        return ()
    a, b = _bold(format_hole(step.path[0], board)), _bold(format_hole(step.path[-1], board))
    kind = step.conductor_kind
    if kind == "solder-trace":
        return (
            t("Tin the pads from {a} to {b}.").format(a=a, b=b),
            t("Run solder along them into one unbroken line."),
        )
    if kind == "solder-trace-wired":
        return (
            t("Lay a bare wire along the pads from {a} to {b}.").format(a=a, b=b),
            t("Solder it down at every pad it crosses."),
        )
    if kind == "lead-bend":
        return (
            t("Bend the leg along the pads from {a} to {b}.").format(a=a, b=b),
            t("Solder it down at every pad it crosses."),
        )
    how: list[str] = []
    cut = step.cut
    if cut is not None and cut.insulated:
        how.append(t("Cut {length} mm of AWG {awg} wire, {colour}, and strip {strip} mm off "
                     "each end.").format(length=f"{cut.cut_mm:.0f}", awg=cut.awg,
                                         colour=say(cut.colour), strip=f"{cut.strip_mm:g}"))
    elif cut is not None:
        how.append(t("Cut {length} mm of bare AWG {awg} wire.").format(
            length=f"{cut.cut_mm:.0f}", awg=cut.awg))
    how.append(t("Lay it from {a} to {b}, along the path in the picture.").format(a=a, b=b))
    how.append(t("Press both ends in.") if is_breadboard(board) else t("Solder both ends."))
    return tuple(how)


# -- the picture ------------------------------------------------------------------------------


def crop_around(
    holes: tuple[HoleCoord, ...], board: Board, side: str, size: QSize,
    to_scene: Callable[[HoleCoord], QPointF], margin: float = 3.5,
) -> QRectF:
    """The part of the board to show for a step: its holes with ``margin`` pitches round
    them, in the picture's proportions, slid back onto the board where it fits -- bare
    canvas beside a step at the edge was room the board could have had."""
    # No holes -- a cable with no end on this board -- is the whole board.
    corners = (HoleCoord(0, 0), HoleCoord(board.cols - 1, board.rows - 1))
    points = [to_scene(hole) for hole in holes or corners]
    xs, ys = [p.x() for p in points], [p.y() for p in points]
    pad = board.pitch * margin
    area = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(
        -pad, -pad, pad, pad
    )
    # Never closer than a few parts' worth of board: one hole -- pin 1, A1 -- cropped to
    # its margin was a hole the size of the picture, and nothing round it to find it by.
    least = board.pitch * 12
    if area.width() < least:
        area.adjust(-(least - area.width()) / 2, 0, (least - area.width()) / 2, 0)
    aspect = size.width() / max(1, size.height())
    if area.width() / max(1e-6, area.height()) < aspect:
        grow = area.height() * aspect - area.width()
        area.adjust(-grow / 2, 0, grow / 2, 0)
    else:
        grow = area.width() / aspect - area.height()
        area.adjust(0, -grow / 2, 0, grow / 2)
    ends = [to_scene(hole) for hole in corners]
    edge = board.pitch * 1.5 if board.labels is not None else board.pitch * 0.8
    left, right = min(p.x() for p in ends) - edge, max(p.x() for p in ends) + edge
    top, bottom = min(p.y() for p in ends) - edge, max(p.y() for p in ends) + edge
    # Larger than the board one way: the board in the middle of it that way, so the bare
    # canvas is shared out on both sides rather than all left under the board.
    if area.width() <= right - left:
        if area.left() < left:
            area.moveLeft(left)
        if area.right() > right:
            area.moveRight(right)
    else:
        area.moveLeft((left + right - area.width()) / 2)
    if area.height() <= bottom - top:
        if area.top() < top:
            area.moveTop(top)
        if area.bottom() > bottom:
            area.moveBottom(bottom)
    else:
        area.moveTop((top + bottom - area.height()) / 2)
    return area


def _has_rulers(board: Board) -> bool:
    """A board that prints its own addresses (and every breadboard) is read off the board,
    not off a ruler that would say the grid's."""
    return board.labels is None and not has_breadboard_pattern(board)


def _target(size: QSize, rulers: bool) -> QRectF:
    """Where the board goes in a picture of ``size``: all of it but the rulers' gutters."""
    left, top = (32, 24) if rulers else (0, 0)
    return QRectF(left, top, size.width() - left, size.height() - top)


@dataclass(frozen=True, slots=True)
class StepView:
    """What a step's picture shows of the board."""

    #: Every corner hole is in it.
    whole: bool
    #: Where the step's holes are in it, in its pixels.
    spots: tuple[QPointF, ...]


def step_view(item: BenchItem, board: Board, side: BoardSide, size: QSize) -> StepView:
    def to_scene(hole: HoleCoord) -> QPointF:
        return hole_to_screen(hole, board, side)

    target = _target(size, _has_rulers(board))
    area = crop_around(item.holes, board, side, target.size().toSize(), to_scene)
    scale = target.width() / max(1e-6, area.width())
    return StepView(
        whole=all(
            area.contains(to_scene(HoleCoord(col, row)))
            for col in (0, board.cols - 1) for row in (0, board.rows - 1)
        ),
        spots=tuple(
            QPointF(target.x() + (at.x() - area.x()) * scale,
                    target.y() + (at.y() - area.y()) * scale)
            for at in map(to_scene, item.holes)
        ),
    )


def minimap_corner(stage: QSize, mini: QSize, spots: Sequence[QPointF], margin: int = 12) -> QPoint:
    """Where the small board goes on the large one: the corner it covers least of the step's
    holes in, the bottom right where that is as good as any."""
    right = max(margin, stage.width() - mini.width() - margin)
    bottom = max(margin, stage.height() - mini.height() - margin)
    # A hole's name stands beside it, so a hole just clear of the small board is not clear.
    near = 28

    def covered(at: QPoint) -> int:
        box = QRectF(at, mini).adjusted(-near, -near, near, near)
        return sum(box.contains(spot) for spot in spots)

    corners = (
        QPoint(right, bottom), QPoint(margin, bottom), QPoint(right, margin), QPoint(margin, margin)
    )
    return min(corners, key=covered)


def step_pictures(
    scene: QGraphicsScene, board: Board, item: BenchItem, side: BoardSide, size: QSize,
    mini: QSize, ratio: float = 1.0, names: Mapping[HoleCoord, str] | None = None,
    said: list[tuple[str, QRectF]] | None = None,
) -> tuple[QPixmap, QPixmap]:
    """The step's picture and the whole board beside it, from one scene.

    The picture is cropped onto the step, everything round it dimmed, the step's holes
    ringed with their names called out ("VCC · C4") and the hole names at its edges, the
    step's columns and rows lit -- a builder counting holes from A1 counts from the edge of
    the picture, not from a corner it does not show. The small one is the whole board with
    the step's place ringed: where on the board this is. A picture that shows the whole
    board already has none: it said the same again, over a corner of the first."""
    rulers = _has_rulers(board)
    picture = _render(scene, board, item, side, size, ratio, rulers=rulers, whole=False,
                      names=names or {}, said=said)
    if step_view(item, board, side, size).whole:
        return picture, QPixmap()
    wide = round(mini.height() * (board.cols + 1) / max(1, board.rows + 1))
    small = QSize(max(48, min(mini.width(), wide)), mini.height())
    minimap = _render(scene, board, item, side, small, ratio, rulers=False, whole=True, names={})
    return picture, minimap


def _render(
    scene: QGraphicsScene, board: Board, item: BenchItem, side: BoardSide, size: QSize,
    ratio: float, *, rulers: bool, whole: bool, names: Mapping[HoleCoord, str],
    said: list[tuple[str, QRectF]] | None = None,
) -> QPixmap:
    tokens = theme.ACTIVE
    pixmap = QPixmap(QSize(max(1, round(size.width() * ratio)), max(1, round(size.height() * ratio))))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    target = _target(size, rulers)
    gutter_left, gutter_top = round(target.x()), round(target.y())
    if target.width() < 8 or target.height() < 8:
        return pixmap

    def to_scene(hole: HoleCoord) -> QPointF:
        return hole_to_screen(hole, board, side)

    corners = tuple(
        HoleCoord(c, r) for c in (0, board.cols - 1) for r in (0, board.rows - 1)
    )
    holes = item.holes
    area = crop_around(corners if whole else holes, board, side, target.size().toSize(),
                       to_scene, margin=1.0 if whole else 3.5)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    frame = QPainterPath()
    frame.addRoundedRect(target, 8, 8)
    painter.setClipPath(frame)
    painter.fillRect(target, QColor(tokens.canvas))
    scene.render(painter, target, area)
    scale = target.width() / max(1e-6, area.width())

    def to_px(hole: HoleCoord) -> QPointF:
        at = to_scene(hole)
        return QPointF(target.x() + (at.x() - area.x()) * scale,
                       target.y() + (at.y() - area.y()) * scale)

    accent = QColor(tokens.accent)
    pitch_px = board.pitch * scale
    if holes:
        points = [to_px(hole) for hole in holes]
        pad = max(pitch_px * 1.1, 6.0)
        focus = QRectF(
            min(p.x() for p in points), min(p.y() for p in points),
            max(p.x() for p in points) - min(p.x() for p in points),
            max(p.y() for p in points) - min(p.y() for p in points),
        ).adjusted(-pad, -pad, pad, pad)
        # The board itself is what a job on the whole of it is about: dimmed round its holes,
        # its screw holes and edge pads were cut through the middle by the edge of the light.
        ends = {HoleCoord(0, 0), HoleCoord(board.cols - 1, board.rows - 1)}
        about_the_board = item.kind == "task" and ends <= set(item.holes)
        if not focus.contains(target) and not about_the_board:
            everything = QPainterPath()
            everything.addRect(target)
            hole_ = QPainterPath()
            hole_.addRoundedRect(focus, 10, 10)
            shade = QColor(tokens.bg_app)
            shade.setAlpha(150 if tokens.name == "dark" else 120)
            painter.fillPath(everything.subtracted(hole_), shade)
        # Sleek 4-corner technical reticle brackets around the step focus area.
        if not about_the_board:
            arm = max(8.0, min(18.0, min(focus.width(), focus.height()) * 0.22))
            painter.setPen(QPen(accent, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for cx, sx in ((focus.left(), 1.0), (focus.right(), -1.0)):
                for cy, sy in ((focus.top(), 1.0), (focus.bottom(), -1.0)):
                    painter.drawLine(QPointF(cx, cy), QPointF(cx + sx * arm, cy))
                    painter.drawLine(QPointF(cx, cy), QPointF(cx, cy + sy * arm))
        # Subtle directional flow cue along conductor steps.
        if item.kind == "conductor" and len(points) >= 2 and not whole:
            _draw_step_direction(painter, points, accent)
    if holes and not whole:
        laid = _callouts(painter, item, board, to_px, pitch_px, names, target)
        if said is not None:
            said.extend(laid)
    painter.setClipping(False)
    if rulers:
        _rulers(painter, board, holes, to_px, target, gutter_left, gutter_top)
    painter.setClipping(False)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(tokens.border_strong), 1.0))
    painter.drawRoundedRect(target.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
    painter.end()
    return pixmap


def _draw_step_direction(painter: QPainter, points: Sequence[QPointF], accent: QColor) -> None:
    """Subtle directional chevron at the midpoint of a conductor step."""
    best_len = 0.0
    best_seg: tuple[QPointF, QPointF] | None = None
    for a, b in itertools.pairwise(points):
        d = (b.x() - a.x()) ** 2 + (b.y() - a.y()) ** 2
        if d > best_len:
            best_len = d
            best_seg = (a, b)
    if best_seg is None or best_len < 900.0:
        return
    a, b = best_seg
    dist = best_len**0.5
    ux, uy = (b.x() - a.x()) / dist, (b.y() - a.y()) / dist
    nx, ny = -uy, ux
    cx, cy = (a.x() + b.x()) / 2, (a.y() + b.y()) / 2
    sz = 6.0
    tip = QPointF(cx + ux * sz * 0.6, cy + uy * sz * 0.6)
    left = QPointF(cx - ux * sz * 0.5 + nx * sz * 0.7, cy - uy * sz * 0.5 + ny * sz * 0.7)
    right = QPointF(cx - ux * sz * 0.5 - nx * sz * 0.7, cy - uy * sz * 0.5 - ny * sz * 0.7)
    painter.setPen(QPen(QColor(accent), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(left, tip)
    painter.drawLine(right, tip)


def _callouts(
    painter: QPainter, item: BenchItem, board: Board, to_px: Callable[[HoleCoord], QPointF],
    pitch_px: float, names: Mapping[HoleCoord, str], target: QRectF,
) -> list[tuple[str, QRectF]]:
    """Each of the step's holes ringed and named: every pin of a small part, pin 1 of a
    large one, the two ends of anything else. What each label says and where it went.

    No label is drawn over another. A label wider than the pitch -- "GND · Q7" over a
    TO-220's 2.54 mm -- ran into its neighbour's, and a regulator's IN and GND were cut to
    "II GN" under OUT. Each goes to its own side of the pins, else the other, and says its
    name alone (the rulers light its column and row) where neither has room for the
    address too; a pin with no room at all keeps its ring and says nothing."""
    holes = list(item.holes)
    if item.component_id is not None:
        ends = holes if len(holes) <= CALLOUT_PINS else holes[:1]
    else:
        ends = list(dict.fromkeys([holes[0], holes[-1]]))
    tokens = theme.ACTIVE
    face = QFont(QGuiApplication.font())
    face.setPixelSize(13)
    face.setBold(True)
    painter.setFont(face)
    metrics = painter.fontMetrics()
    points = [to_px(hole) for hole in ends]
    cx = sum(p.x() for p in points) / len(points)
    cy = sum(p.y() for p in points) / len(points)
    # A column of pins is labelled to its sides; a row, or anything else, above and below.
    column = len(ends) > 2 and len({round(p.x()) for p in points}) <= 2
    ring = max(pitch_px * 0.33, 4.0)

    def placed(at: QPointF, text: str, out: int, align: int = 0, tier: int = 0) -> QRectF:
        width = metrics.horizontalAdvance(text) + 14
        offset = ring + 10 + tier * 24
        if column:
            x = at.x() + out * offset - (width if out < 0 else 0)
            y = at.y() - 10 if align == 0 else (at.y() - ring if align > 0 else at.y() + ring - 20)
            box = QRectF(x, y, width, 20)
        else:
            y = at.y() + out * offset - (20 if out < 0 else 0)
            x = at.x() - width / 2 if align == 0 else (at.x() - ring if align > 0 else at.x() + ring - width)
            box = QRectF(x, y, width, 20)
        box.moveLeft(max(target.left() + 2, min(box.left(), target.right() - width - 2)))
        box.moveTop(max(target.top() + 2, min(box.top(), target.bottom() - 22)))
        return box

    laid: list[tuple[str, QRectF]] = []
    conductor_ends = item.kind == "conductor" and len(ends) >= 2
    for end_idx, (hole, at) in enumerate(zip(ends, points, strict=True)):
        address = format_hole(hole, board)
        name = names.get(hole)
        texts = [f"{name} · {address}", name] if name else [address]
        before = at.x() < cx if column else at.y() <= cy
        natural = -1 if before else 1
        away = (-1 if at.y() < cy else 1) if column else (-1 if at.x() < cx else 1)
        if conductor_ends:
            ring_colour = TRACE_START_COLOUR if end_idx == 0 else TRACE_END_COLOUR
        else:
            ring_colour = QColor(tokens.accent)
        clear = next(
            (
                (text, box, tier)
                for tier in (0, 1)
                for text in texts
                for align in (0, away, -away)
                for out in (natural, -natural)
                for box in [placed(at, text, out, align, tier)]
                if not any(box.adjusted(-3, -3, 3, 3).intersects(other) for _, other in laid)
            ),
            None,
        )
        if clear is not None:
            text, box, tier = clear
            laid.append((text, box))
            if tier > 0:
                painter.setPen(QPen(ring_colour, 1.4))
                painter.drawLine(at, box.center())
            # Frosted technical callout tag instead of heavy solid blue pills.
            tag_bg = QColor(tokens.bg_surface)
            tag_bg.setAlpha(232)
            painter.setPen(QPen(ring_colour, 1.5))
            painter.setBrush(tag_bg)
            painter.drawRoundedRect(box, 6, 6)
            painter.setPen(QColor(tokens.text))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(tokens.text_on_accent), 2.2))
        painter.drawEllipse(at, ring, ring)
        painter.setPen(QPen(ring_colour, 1.8))
        painter.drawEllipse(at, ring + 2, ring + 2)
    return laid


def _rulers(
    painter: QPainter, board: Board, holes: Sequence[HoleCoord],
    to_px: Callable[[HoleCoord], QPointF], target: QRectF, gutter_left: int, gutter_top: int,
) -> None:
    """The columns' letters along the top and the rows' numbers down the side, the step's
    own lit."""
    tokens = theme.ACTIVE
    face = QFont(QGuiApplication.font())
    face.setPixelSize(12)
    painter.setFont(face)
    columns = {hole.col for hole in holes}
    rows = {hole.row for hole in holes}

    def label(box: QRectF, text: str, lit: bool) -> None:
        if lit:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tokens.accent_subtle))
            painter.drawRoundedRect(box, 5, 5)
            painter.setPen(QColor(tokens.accent_text))
        else:
            painter.setPen(QColor(tokens.text_tertiary))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    for col in range(board.cols):
        x = to_px(HoleCoord(col, 0)).x()
        if target.left() + 4 <= x <= target.right() - 4:
            label(QRectF(x - 14, 1, 28, gutter_top - 5), column_label(col), col in columns)
    for row in range(board.rows):
        y = to_px(HoleCoord(0, row)).y()
        if target.top() + 4 <= y <= target.bottom() - 4:
            label(QRectF(1, y - 10, gutter_left - 6, 20), row_label(row), row in rows)


# -- the phases, along the top of a narrow bench ----------------------------------------------


class PhaseBar(QWidget):
    """The build's phases as segments, as wide as each phase is long: the current one named
    in full, the others a bar filled as far as they are ticked, their name on hover. Shown
    where the rail is not: a narrow bench."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(30)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        #: (name, items, items ticked) for each phase.
        self._phases: list[tuple[str, int, int]] = []
        self._current = -1

    def set_phases(self, phases: list[tuple[str, int, int]], current: int) -> None:
        self._phases, self._current = phases, current
        self.update()

    def _segments(self) -> list[QRectF]:
        if not self._phases:
            return []
        gap = 4.0
        name = self.fontMetrics().horizontalAdvance(self._phases[self._current][0]) + 24 if (
            0 <= self._current < len(self._phases)) else 0
        rest = sum(max(1, n) for i, (_t, n, _d) in enumerate(self._phases) if i != self._current)
        free = max(0.0, self.width() - name - gap * (len(self._phases) - 1))
        x, out = 0.0, []
        for i, (_title, count, _done) in enumerate(self._phases):
            width = float(name) if i == self._current else free * max(1, count) / max(1, rest)
            out.append(QRectF(x, 0, width, self.height()))
            x += width + gap
        return out

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tokens = theme.ACTIVE
        for i, box in enumerate(self._segments()):
            name, count, done = self._phases[i]
            painter.setPen(Qt.PenStyle.NoPen)
            if i == self._current:
                painter.setBrush(QColor(tokens.accent_subtle))
                painter.drawRoundedRect(box, 6, 6)
                painter.setPen(QColor(tokens.accent_text))
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, name)
                continue
            bar = QRectF(box.x(), box.center().y() - 3, box.width(), 6)
            painter.setBrush(QColor(tokens.bg_pressed))
            painter.drawRoundedRect(bar, 3, 3)
            if count and done:
                filled = QRectF(bar.x(), bar.y(), bar.width() * min(1.0, done / count), bar.height())
                painter.setBrush(QColor(tokens.success))
                painter.drawRoundedRect(filled, 3, 3)
        painter.end()

    def phase_at(self, x: float) -> int:
        for i, box in enumerate(self._segments()):
            if box.left() <= x <= box.right():
                return i
        return -1

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        i = self.phase_at(event.position().x())
        if 0 <= i < len(self._phases):
            name, count, done = self._phases[i]
            self.setToolTip(f"{name}  ·  {done}/{count}")
        else:
            self.setToolTip("")
        super().mouseMoveEvent(event)


class ProgressStrip(QWidget):
    """How much of the build is ticked, as a filled bar."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(8)
        self.fraction = 0.0

    def set_fraction(self, fraction: float) -> None:
        self.fraction = max(0.0, min(1.0, fraction))
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        tokens = theme.ACTIVE
        whole = QRectF(self.rect())
        painter.setBrush(QColor(tokens.bg_pressed))
        painter.drawRoundedRect(whole, 4, 4)
        if self.fraction > 0:
            painter.setBrush(QColor(tokens.success))
            painter.drawRoundedRect(
                QRectF(0, 0, max(8.0, whole.width() * self.fraction), whole.height()), 4, 4
            )
        painter.end()


def _band_colour_name(hex_col: str) -> str:
    """Translate a resistor colour-band hex value at runtime so live switches apply."""
    name = BAND_COLOUR_NAMES.get(hex_col.lower())
    if name == "Black":
        return t("Black")
    if name == "Brown":
        return t("Brown")
    if name == "Red":
        return t("Red")
    if name == "Orange":
        return t("Orange")
    if name == "Yellow":
        return t("Yellow")
    if name == "Green":
        return t("Green")
    if name == "Blue":
        return t("Blue")
    if name == "Violet":
        return t("Violet")
    if name == "Grey":
        return t("Grey")
    if name == "White":
        return t("White")
    if name == "Gold":
        return t("Gold")
    if name == "Silver":
        return t("Silver")
    return hex_col


class _StepVisualStrip(QFrame):
    """Compact contextual graphic inside the Build Guide right pane.

    Shows:
    - Resistor colour-code diagram with named bands for resistor steps.
    - Wire cut/strip visual + FROM → TO endpoint route bar for conductor steps.
    - Quick pin-to-hole chips for other components.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("benchVisualCard")
        self._item: BenchItem | None = None
        self._part_icon: QIcon | None = None
        self.setMinimumHeight(0)
        self.setVisible(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_item(self, item: BenchItem | None, *, icon: QIcon | None = None) -> None:
        self._item = item
        self._part_icon = icon
        if item is None:
            self.setVisible(False)
            return
        if item.resistor_bands:
            self.setFixedHeight(78)
            self.setVisible(True)
        elif item.kind == "conductor" and item.holes:
            self.setFixedHeight(86)
            self.setVisible(True)
        elif item.kind == "part" and (item.pin_holes or icon is not None):
            has_icon = icon is not None and not icon.isNull()
            if len(item.pin_holes) <= 8 and item.pin_holes:
                rows = (len(item.pin_holes) + 1) // 2
                self.setFixedHeight(max(60 if has_icon else 44, 16 + rows * 22))
            else:
                self.setFixedHeight(60 if has_icon else 42)
            self.setVisible(True)
        else:
            self.setVisible(False)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        item = self._item
        if item is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if item.resistor_bands:
            self._paint_resistor(painter, item)
        elif item.kind == "conductor":
            self._paint_wire(painter, item)
        elif item.kind == "part" and item.pin_holes:
            self._paint_pins(painter, item)
        painter.end()

    def _paint_resistor(self, painter: QPainter, item: BenchItem) -> None:
        tokens = theme.ACTIVE
        w = float(self.width())
        cy = 28.0
        body_w = min(170.0, max(110.0, w * 0.56))
        body_h = 26.0
        bx = (w - body_w) / 2
        by = cy - body_h / 2

        # Tinned axial leads (from view2d's shared physical lead colour).
        painter.setPen(QPen(LEAD, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(max(14.0, bx - 36.0), cy), QPointF(min(w - 14.0, bx + body_w + 36.0), cy))

        # Rounded resistor body from bodies.BODY_STYLES with cylindrical sheen.
        res_style = BODY_STYLES["axial-cylinder"]
        body_rect = QRectF(bx, by, body_w, body_h)
        body_path = QPainterPath()
        body_path.addRoundedRect(body_rect, 8.0, 8.0)
        painter.setPen(QPen(QColor(res_style.edge), 1.2))
        painter.setBrush(QColor(res_style.fill))
        painter.drawPath(body_path)

        painter.save()
        painter.setClipPath(body_path)
        bands = item.resistor_bands
        bw = body_w * 0.088
        for idx, hex_col in enumerate(bands):
            frac = 0.14 + idx * 0.145 if idx < len(bands) - 1 else 0.78
            band_rect = QRectF(bx + body_w * frac, by, bw, body_h)
            painter.fillRect(band_rect, QColor(hex_col))
        sheen = QLinearGradient(bx, by, bx, by + body_h)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 35))
        sheen.setColorAt(0.25, QColor(255, 255, 255, 110))
        sheen.setColorAt(0.55, QColor(255, 255, 255, 0))
        sheen.setColorAt(1.0, QColor(0, 0, 0, 80))
        painter.fillRect(body_rect, QBrush(sheen))
        painter.restore()
        painter.setPen(QPen(QColor(res_style.edge), 1.1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(body_path)

        # Readable band colour names below.
        names = [_band_colour_name(c) for c in bands]
        label_font = QFont(self.font())
        label_font.setPixelSize(11)
        painter.setFont(label_font)
        painter.setPen(QColor(tokens.text_secondary))
        painter.drawText(
            QRectF(10, 50, w - 20, 22),
            Qt.AlignmentFlag.AlignCenter,
            "  ·  ".join(names),
        )

    def _paint_wire(self, painter: QPainter, item: BenchItem) -> None:
        tokens = theme.ACTIVE
        w = float(self.width())
        cy = 24.0
        left_x, right_x = 18.0, w - 18.0
        span = max(60.0, right_x - left_x)
        sleeved = item.wire_kind in ("insulated-wire", "top-jumper")
        colour = (
            explicit_colour(item.wire_color)
            or (named_insulation(item.wire_color) if item.wire_color else None)
            or CONDUCTOR_STYLE["insulated-wire"][0]
        )
        if sleeved:
            strip_px = min(28.0, span * 0.14)
            painter.setPen(QPen(WIRE_END_TIN, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(left_x, cy), QPointF(right_x, cy))
            painter.setPen(QPen(QColor(15, 20, 28, 170), 11.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            painter.drawLine(QPointF(left_x + strip_px, cy), QPointF(right_x - strip_px, cy))
            painter.setPen(QPen(colour, 8.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            painter.drawLine(QPointF(left_x + strip_px, cy), QPointF(right_x - strip_px, cy))
            painter.setPen(QPen(QColor(255, 255, 255, 95), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            painter.drawLine(QPointF(left_x + strip_px + 2, cy - 2.0), QPointF(right_x - strip_px - 2, cy - 2.0))
        elif item.wire_kind in ("solder-trace", "solder-trace-wired"):
            painter.setPen(QPen(RUN_SCREEN_COLOUR.darker(145), 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(left_x, cy), QPointF(right_x, cy))
            painter.setPen(QPen(WIRE_END_TIN, 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(left_x, cy - 0.8), QPointF(right_x, cy - 0.8))
            if item.wire_kind == "solder-trace-wired":
                painter.setPen(QPen(SPINE_CORE, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(left_x - 3, cy), QPointF(right_x + 3, cy))
        else:
            painter.setPen(QPen(WIRE_END_TIN, 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(left_x, cy), QPointF(right_x, cy))
            painter.setPen(QPen(QColor(255, 255, 255, 160), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(left_x + 2, cy - 1.0), QPointF(right_x - 2, cy - 1.0))

        specs: list[str] = []
        if item.wire_cut_mm is not None:
            specs.append(f"{item.wire_cut_mm:.0f} mm")
        if item.wire_strip_mm is not None:
            specs.append(t("strip {mm:g} mm").format(mm=item.wire_strip_mm))
        if item.wire_awg is not None:
            specs.append(f"AWG {item.wire_awg}")
        spec_font = QFont(self.font())
        spec_font.setPixelSize(11)
        painter.setFont(spec_font)
        if specs:
            painter.setPen(QColor(tokens.text_tertiary))
            painter.drawText(QRectF(10, 34, w - 20, 18), Qt.AlignmentFlag.AlignCenter, "  ·  ".join(specs))

        a_lbl, b_lbl = item.endpoint_labels
        y_end = 65.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(TRACE_START_COLOUR)
        painter.drawEllipse(QPointF(16.0, y_end), 4.5, 4.5)
        painter.setBrush(TRACE_END_COLOUR)
        painter.drawEllipse(QPointF(w - 16.0, y_end), 4.5, 4.5)

        bold_font = QFont(self.font())
        bold_font.setPixelSize(11)
        bold_font.setBold(True)
        painter.setFont(bold_font)
        painter.setPen(QColor(tokens.text))
        painter.drawText(QRectF(26.0, y_end - 9, (w - 60) / 2, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, a_lbl)
        painter.drawText(QRectF(w / 2 + 4, y_end - 9, (w - 60) / 2, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, b_lbl)
        painter.setPen(QColor(tokens.text_tertiary))
        painter.drawText(QRectF(w / 2 - 12, y_end - 9, 24, 18), Qt.AlignmentFlag.AlignCenter, "→")

    def _paint_pins(self, painter: QPainter, item: BenchItem) -> None:
        tokens = theme.ACTIVE
        board = item.board
        if board is None:
            return
        w = float(self.width())
        h = float(self.height())
        text_left = 10.0
        if self._part_icon is not None and not self._part_icon.isNull():
            icon_sz = 42
            ix = 10
            iy = round((h - icon_sz) / 2)
            tile = QRectF(ix, iy, icon_sz, icon_sz)
            painter.setPen(QPen(QColor(tokens.border), 1.0))
            painter.setBrush(QColor(tokens.bg_surface))
            painter.drawRoundedRect(tile, 8.0, 8.0)
            pm = self._part_icon.pixmap(QSize(icon_sz - 6, icon_sz - 6))
            if not pm.isNull():
                painter.drawPixmap(ix + 3, iy + 3, pm)
            text_left = float(ix + icon_sz + 10)
        font = QFont(self.font())
        font.setPixelSize(11)
        painter.setFont(font)
        if not item.pin_holes:
            painter.setPen(QColor(tokens.text_secondary))
            painter.drawText(
                QRectF(text_left, 0, max(40.0, w - text_left - 10.0), h),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                item.subline or item.heading,
            )
            return
        if len(item.pin_holes) > 8:
            first_pin, first_hole = item.pin_holes[0]
            msg = t("Pin {pin} → {hole}  ·  {count} pins total").format(
                pin=first_pin, hole=format_hole(first_hole, board), count=len(item.pin_holes)
            )
            painter.setPen(QColor(tokens.text_secondary))
            painter.drawText(
                QRectF(text_left, 0, max(40.0, w - text_left - 10.0), h),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                msg,
            )
            return
        cols = 2
        pad_y = max(8.0, (h - ((len(item.pin_holes) + 1) // 2) * 22.0 + 4.0) / 2)
        cell_w = max(68.0, (w - text_left - 10.0 - 8.0) / cols)
        for idx, (pin, hole) in enumerate(item.pin_holes):
            r, c = divmod(idx, cols)
            x = text_left + c * (cell_w + 8.0)
            y = pad_y + r * 22.0
            rect = QRectF(x, y, cell_w, 19.0)
            painter.setPen(QPen(QColor(tokens.border), 0.8))
            painter.setBrush(QColor(tokens.bg_surface))
            painter.drawRoundedRect(rect, 5.0, 5.0)
            inner = rect.adjusted(7.0, 0.0, -7.0, 0.0)
            painter.setPen(QColor(tokens.accent_text))
            painter.drawText(inner, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(pin))
            painter.setPen(QColor(tokens.text_secondary))
            addr = format_hole(hole, board)
            painter.drawText(inner, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"→ {addr}")


class _Picture(QLabel):
    """The step's picture: as large as its column, drawn again when the column is resized."""

    resized = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(QSize(200, 150))
        # Ignored: a pixmap as large as the label would otherwise hold the label at it, and
        # the bench could never be made smaller again.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.resized.emit()


class _WrapRow(QLayout):
    """A row of small widgets: the first group at the left, the second at the right, and
    where they do not fit side by side the second starts a line of its own, each group
    going on to as many lines as it needs. One line each was seven lines in a narrow panel,
    over a picture with no height left."""

    def __init__(self, spacing: int) -> None:
        super().__init__()
        self._items: list[QLayoutItem] = []
        #: Where the second group starts.
        self._right = 0
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def start_right(self) -> None:
        """What is added from here on is the group at the right."""
        self._right = len(self._items)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if not 0 <= index < len(self._items):
            return None
        if index < self._right:
            self._right -= 1
        return self._items.pop(index)

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        lines = self._lines(width)
        return sum(_tallest(line) for line in lines) + self.spacing() * max(0, len(lines) - 1)

    def minimumSize(self) -> QSize:
        shown = [item for item in self._items if not item.isEmpty()]
        return QSize(max((item.minimumSize().width() for item in shown), default=0), _tallest(shown))

    def sizeHint(self) -> QSize:
        shown = [item for item in self._items if not item.isEmpty()]
        return QSize(self._across(shown), _tallest(shown))

    def _across(self, line: Sequence[QLayoutItem]) -> int:
        gaps = self.spacing() * max(0, len(line) - 1)
        return sum(item.sizeHint().width() for item in line) + gaps

    def _groups(self) -> list[list[QLayoutItem]]:
        halves = self._items[: self._right], self._items[self._right :]
        return [[item for item in half if not item.isEmpty()] for half in halves]

    def _lines(self, width: int) -> list[list[QLayoutItem]]:
        left, right = self._groups()
        if self._across([*left, *right]) <= width:
            return [[*left, *right]]
        lines: list[list[QLayoutItem]] = []
        for group in (left, right):
            line: list[QLayoutItem] = []
            for item in group:
                if line and self._across([*line, item]) > width:
                    lines.append(line)
                    line = []
                line.append(item)
            if line:
                lines.append(line)
        return lines

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        lines = self._lines(rect.width())
        _left, right = self._groups()
        y = rect.y()
        for line in lines:
            tall = _tallest(line)
            x = rect.x()
            for item in line:
                size = item.sizeHint()
                if len(lines) == 1 and right and item is right[0]:
                    x = rect.right() + 1 - self._across(right)
                wide = min(size.width(), rect.width())
                item.setGeometry(QRect(x, y + (tall - size.height()) // 2, wide, size.height()))
                x += size.width() + self.spacing()
            y += tall + self.spacing()


def _tallest(line: Sequence[QLayoutItem]) -> int:
    return max((item.sizeHint().height() for item in line), default=0)


# -- the bench ---------------------------------------------------------------------------------


#: What a step row in the rail keeps: its index into the items.
ROLE_ITEM = Qt.ItemDataRole.UserRole + 1


class KeepsItsKeys(QObject):
    """A key pressed in the guide is the guide's, whichever of its pages or buttons has it.

    The board's tools have keys of one letter, and the step in front has its part selected on
    the board behind: R turned it, M mirrored it and L locked it with nobody looking, and C, J, T
    or W left the guide for a tool. Escape, the F keys and whatever is held with Ctrl or Alt stay
    the window's."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() != QEvent.Type.ShortcutOverride or not isinstance(event, QKeyEvent):
            return False
        held = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
        letter = bool(event.text()) and event.text().isprintable()
        if held or not (letter or event.key() == Qt.Key.Key_Delete):
            return False
        event.accept()
        return True


class BenchView(QWidget):
    """The bench: the steps, the board, the instruction, and Back and Done.

    The window hands it the items (``set_items``), the ticks (``set_done``), and a
    ``picture`` callback that draws an item's picture and the whole board at the sizes
    asked; it says when the item shown changes (``moved``), when a tick changes
    (``ticked``), and when a chip is pressed."""

    moved = Signal(int)
    ticked = Signal(str, bool)
    overview_wanted = Signal()
    cut_list_wanted = Signal()
    track_cuts_wanted = Signal()
    export_wanted = Signal()
    save_wanted = Signal()
    firmware_wanted = Signal()
    open_on_board_wanted = Signal(int)
    #: It was asked to read aloud and there is no voice for it: why, and where to get one.
    silent = Signal(str)

    #: The picture's size before the bench has been laid out, and the whole board's.
    PICTURE = QSize(560, 400)
    MINIMAP = QSize(180, 76)
    #: At least this wide for the rail of steps, and for the picture beside the instruction.
    WIDE = 1100
    NARROW = 760
    PANE = 370

    def __init__(
        self,
        picture: Callable[[BenchItem, QSize, QSize], tuple[QPixmap, QPixmap]],
        *,
        picture_3d: Callable[[BenchItem, QSize, bool], QPixmap | None] | None = None,
        mount_3d: Callable[[BenchItem, bool], QWidget | None] | None = None,
        part_icon: Callable[[BenchItem], QIcon | None] | None = None,
    ) -> None:
        super().__init__()
        self._picture = picture
        self._picture_3d = picture_3d
        self._mount_3d = mount_3d
        self._part_icon_cb = part_icon
        self._live_3d_widget: QWidget | None = None
        self.items: list[BenchItem] = []
        self.done: set[str] = set()
        self.current = 0
        self._phases: list[BenchPhase] = []
        self._drawn: tuple[str, int, int, str, str, bool] | None = None
        self.view_mode: Literal["2d", "3d"] = "2d"
        self.flip_override = False
        self.voice = Voice(self)
        # Its look is the theme's rules for these names (``theme.stylesheet``, "the build
        # guide's bench"), so a live switch of the theme recolours it with the rest.
        self.setObjectName("bench")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        root = QHBoxLayout(self)
        root.setContentsMargins(theme.SPACE["md"], theme.SPACE["md"], theme.SPACE["md"], theme.SPACE["md"])
        root.setSpacing(theme.SPACE["md"])
        self.rail = self._build_rail()
        root.addWidget(self.rail)

        # The step -- the board beside the instruction -- or the ending (``show_ending``).
        self.card = QWidget()
        card = QBoxLayout(QBoxLayout.Direction.LeftToRight, self.card)
        self._body = card
        card.setContentsMargins(0, 0, 0, 0)
        card.setSpacing(theme.SPACE["md"])
        card.addWidget(self._build_stage(), 1)
        self.pane = self._build_pane()
        card.addWidget(self.pane)
        self.ending = self._build_ending()
        self.pages = QStackedWidget()
        self.pages.addWidget(self.card)
        self.pages.addWidget(self.ending)
        root.addWidget(self.pages, 1)

        self._redraw = QTimer(self)
        self._redraw.setSingleShot(True)
        self._redraw.setInterval(60)
        self._redraw.timeout.connect(self._draw_picture)
        self._fill_rail()

    # -- building --

    def _build_rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("benchRail")
        rail.setFixedWidth(268)
        column = QVBoxLayout(rail)
        column.setContentsMargins(theme.SPACE["md"], theme.SPACE["md"], theme.SPACE["md"], theme.SPACE["md"])
        column.setSpacing(theme.SPACE["sm"])
        top_row = QHBoxLayout()
        name = QLabel(t("Build"))
        name.setObjectName("benchRailTitle")
        top_row.addWidget(name)
        top_row.addStretch(1)
        self.remaining_only = QToolButton()
        self.remaining_only.setObjectName("benchRemaining")
        self.remaining_only.setText(t("Remaining"))
        self.remaining_only.setCheckable(True)
        self.remaining_only.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.remaining_only.toggled.connect(lambda _on: self._fill_rail())
        top_row.addWidget(self.remaining_only)
        column.addLayout(top_row)
        self.progress = ProgressStrip()
        column.addWidget(self.progress)
        self.progress_said = QLabel()
        theme.tone(self.progress_said, "secondary")
        column.addWidget(self.progress_said)
        self.step_filter = QLineEdit()
        self.step_filter.setObjectName("benchFilter")
        self.step_filter.setPlaceholderText(t("Filter steps…"))
        self.step_filter.setClearButtonEnabled(True)
        self.step_filter.textChanged.connect(lambda _txt: self._fill_rail())
        column.addWidget(self.step_filter)
        self.steps = QListWidget()
        self.steps.setObjectName("benchSteps")
        # The keys walk the build, not the list (``keyPressEvent``).
        self.steps.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.steps.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.steps.itemClicked.connect(self._on_rail_clicked)
        column.addWidget(self.steps, 1)
        return rail

    def _build_stage(self) -> QFrame:
        stage = QFrame()
        stage.setObjectName("benchStage")
        column = QVBoxLayout(stage)
        column.setContentsMargins(theme.SPACE["md"], theme.SPACE["md"], theme.SPACE["md"], theme.SPACE["md"])
        column.setSpacing(theme.SPACE["sm"])
        # Which face is up, view toggles, counter and chips.
        top = _WrapRow(theme.SPACE["sm"])
        self.side = QLabel()
        self.side.setObjectName("benchSide")
        self.side.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        top.addWidget(self.side)
        self.view_2d_btn = QToolButton()
        self.view_2d_btn.setObjectName("benchViewToggle")
        self.view_2d_btn.setText("2D")
        self.view_2d_btn.setCheckable(True)
        self.view_2d_btn.setChecked(True)
        self.view_2d_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.view_2d_btn.clicked.connect(lambda: self.set_view_mode("2d"))
        top.addWidget(self.view_2d_btn)
        self.view_3d_btn = QToolButton()
        self.view_3d_btn.setObjectName("benchViewToggle")
        self.view_3d_btn.setText("3D")
        self.view_3d_btn.setCheckable(True)
        self.view_3d_btn.setEnabled(self._picture_3d is not None or self._mount_3d is not None)
        self.view_3d_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.view_3d_btn.clicked.connect(lambda: self.set_view_mode("3d"))
        top.addWidget(self.view_3d_btn)
        self.flip_btn = QToolButton()
        self.flip_btn.setObjectName("benchViewToggle")
        self.flip_btn.setText(t("Flip"))
        self.flip_btn.setCheckable(True)
        self.flip_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.flip_btn.toggled.connect(self._on_flip_toggled)
        top.addWidget(self.flip_btn)
        self.reset_3d_btn = QToolButton()
        self.reset_3d_btn.setObjectName("benchViewToggle")
        self.reset_3d_btn.setText(t("Reset view"))
        self.reset_3d_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.reset_3d_btn.setVisible(False)
        self.reset_3d_btn.clicked.connect(self._reset_live_3d_view)
        top.addWidget(self.reset_3d_btn)
        top.start_right()
        self.counter = QLabel()
        theme.tone(self.counter, "secondary")
        top.addWidget(self.counter)
        self.on_board_btn = QToolButton()
        self.on_board_btn.setText(t("On board"))
        self.on_board_btn.setAutoRaise(True)
        self.on_board_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.on_board_btn.clicked.connect(lambda: self.open_on_board_wanted.emit(self.current))
        top.addWidget(self.on_board_btn)
        self.chips: dict[str, QToolButton] = {}
        for name, wanted, label in (
            ("cuts", self.cut_list_wanted, t("Cut list")),
            ("tracks", self.track_cuts_wanted, t("Track cuts")),
            ("overview", self.overview_wanted, t("Overview")),
        ):
            chip = QToolButton()
            chip.setText(label)
            chip.setAutoRaise(True)
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            chip.clicked.connect(wanted.emit)
            top.addWidget(chip)
            self.chips[name] = chip
        column.addLayout(top)
        self.phase_bar = PhaseBar()
        column.addWidget(self.phase_bar)
        self.stage_stack = QStackedWidget()
        self.picture = _Picture()
        self.picture.resized.connect(self._place_minimap)
        self.picture.resized.connect(self._redraw_soon)
        self.stage_stack.addWidget(self.picture)
        self._live_3d_host = QWidget()
        self._live_3d_layout = QVBoxLayout(self._live_3d_host)
        self._live_3d_layout.setContentsMargins(0, 0, 0, 0)
        self.stage_stack.addWidget(self._live_3d_host)
        column.addWidget(self.stage_stack, 1)
        # Floating corner minimap over the step diagram so the whole stage stays tall.
        self.minimap = QLabel(self.picture)
        self.minimap.setObjectName("benchMinimap")
        self.minimap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.minimap.setVisible(False)
        return stage

    def _place_minimap(self) -> None:
        if not hasattr(self, "minimap"):
            return
        pm = self.minimap.pixmap()
        if pm.isNull():
            self.minimap.setVisible(False)
            return
        self.minimap.adjustSize()
        spots: tuple[QPointF, ...] = ()
        if 0 <= self.current < len(self.items) and self.view_mode == "2d":
            item = self.items[self.current]
            if item.board is not None:
                side: BoardSide = "bottom" if self._effective_solder_side(item) else "top"
                spots = step_view(item, item.board, side, self.picture.size()).spots
        self.minimap.move(minimap_corner(self.picture.size(), self.minimap.size(), spots))
        self.minimap.raise_()
        self.minimap.setVisible(True)

    def set_view_mode(self, mode: Literal["2d", "3d"]) -> None:
        if mode == "3d" and self._picture_3d is None and self._mount_3d is None:
            mode = "2d"
        self.view_mode = mode
        self.view_2d_btn.setChecked(mode == "2d")
        self.view_3d_btn.setChecked(mode == "3d")
        self._drawn = None
        self._draw_picture()

    def _reset_live_3d_view(self) -> None:
        if self._live_3d_widget is not None:
            reset_fn = getattr(self._live_3d_widget, "reset_step_camera", None)
            if callable(reset_fn):
                reset_fn()

    def read_aloud(self) -> None:
        """Say the step in front, from its beginning."""
        if not self.items or self.pages.currentWidget() is not self.card:
            return
        if not self.voice.say(spoken(self.items[self.current], _band_colour_name)):
            self.aloud_btn.setChecked(False)
            self.silent.emit(no_voice())

    def _on_aloud_toggled(self, on: bool) -> None:
        if on:
            self.voice.look_again()
            self.read_aloud()
        else:
            self.voice.stop()

    def _on_flip_toggled(self, on: bool) -> None:
        self.flip_override = on
        self._drawn = None
        self._update_side_badge()
        self._draw_picture()

    def _effective_solder_side(self, item: BenchItem) -> bool:
        return (not item.solder_side) if self.flip_override else item.solder_side

    def _update_side_badge(self) -> None:
        if not self.items or not 0 <= self.current < len(self.items):
            return
        solder = self._effective_solder_side(self.items[self.current])
        self.side.setText(t("Solder side — turn the board over") if solder else t("Component side"))
        self.side.setProperty("flipped", solder)
        theme.restyle(self.side)

    def _build_pane(self) -> QFrame:
        pane = QFrame()
        pane.setObjectName("benchPane")
        pane.setFixedWidth(self.PANE)
        outer = QVBoxLayout(pane)
        outer.setContentsMargins(theme.SPACE["lg"], theme.SPACE["lg"], theme.SPACE["lg"], theme.SPACE["md"])
        outer.setSpacing(theme.SPACE["md"])
        holder = QWidget()
        holder.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, theme.SPACE["sm"], 0)
        column.setSpacing(theme.SPACE["md"])
        eyebrow_row = QHBoxLayout()
        eyebrow_row.setContentsMargins(0, 0, 0, 0)
        eyebrow_row.setSpacing(theme.SPACE["sm"])
        self.eyebrow = QLabel()
        self.eyebrow.setObjectName("benchEyebrow")
        self.eyebrow.setWordWrap(True)
        eyebrow_row.addWidget(self.eyebrow, 1)
        self.phase_badge = QLabel()
        self.phase_badge.setObjectName("benchPhaseBadge")
        self.phase_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        eyebrow_row.addWidget(self.phase_badge, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        column.addLayout(eyebrow_row)
        heading = QVBoxLayout()
        heading.setSpacing(2)
        self.title = QLabel()
        self.title.setObjectName("benchTitle")
        self.title.setWordWrap(True)
        heading.addWidget(self.title)
        self.subline = QLabel()
        self.subline.setObjectName("benchSubline")
        self.subline.setWordWrap(True)
        heading.addWidget(self.subline)
        column.addLayout(heading)

        self.visual_strip = _StepVisualStrip()
        column.addWidget(self.visual_strip)

        self.electrical_label = QLabel()
        self.electrical_label.setObjectName("benchElectrical")
        self.electrical_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.electrical_label.setVisible(False)
        column.addWidget(self.electrical_label)

        self.polarity_box = QFrame()
        self.polarity_box.setObjectName("benchPolarity")
        row = QHBoxLayout(self.polarity_box)
        row.setContentsMargins(theme.SPACE["md"], theme.SPACE["sm"], theme.SPACE["md"], theme.SPACE["sm"])
        row.setSpacing(theme.SPACE["md"])
        icon = QLabel("⚠")
        icon.setObjectName("benchPolarityIcon")
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(2)
        caption = QLabel(t("Which way round"))
        caption.setObjectName("benchPolarityCaption")
        words.addWidget(caption)
        self.polarity = QLabel()
        self.polarity.setObjectName("benchPolarityText")
        self.polarity.setWordWrap(True)
        words.addWidget(self.polarity)
        row.addLayout(words, 1)
        column.addWidget(self.polarity_box)

        self.gate = QLabel(t("Do not power the board until this is right."))
        self.gate.setObjectName("benchGate")
        self.gate.setWordWrap(True)
        column.addWidget(self.gate)
        self.said = QLabel()
        self.said.setObjectName("benchSaid")
        self.said.setWordWrap(True)
        column.addWidget(self.said)
        self.how = QVBoxLayout()
        self.how.setSpacing(theme.SPACE["sm"])
        column.addLayout(self.how)
        self.expected_caption = QLabel(t("What you should see"))
        self.expected_caption.setObjectName("benchCaption")
        column.addWidget(self.expected_caption)
        self.expected = QLabel()
        self.expected.setObjectName("benchExpected")
        self.expected.setWordWrap(True)
        column.addWidget(self.expected)
        self.notes = QLabel()
        self.notes.setObjectName("benchNotes")
        self.notes.setWordWrap(True)
        column.addWidget(self.notes)
        self.facts = QGridLayout()
        self.facts.setHorizontalSpacing(theme.SPACE["md"])
        self.facts.setColumnStretch(1, 1)
        column.addLayout(self.facts)
        self.connections_title = QLabel(t("Connections"))
        self.connections_title.setObjectName("benchCaption")
        self.connections_title.setVisible(False)
        column.addWidget(self.connections_title)
        self.connections_box = QFrame()
        self.connections_box.setObjectName("benchConnections")
        self.connections_grid = QGridLayout(self.connections_box)
        self.connections_grid.setContentsMargins(theme.SPACE["sm"], theme.SPACE["xs"], theme.SPACE["sm"], theme.SPACE["xs"])
        self.connections_grid.setHorizontalSpacing(theme.SPACE["sm"])
        self.connections_grid.setVerticalSpacing(3)
        self.connections_box.setVisible(False)
        column.addWidget(self.connections_box)
        self.checks_title = QLabel(t("Checks for this phase"))
        self.checks_title.setObjectName("benchCaption")
        self.checks_title.setContentsMargins(0, 6, 0, 0)
        column.addWidget(self.checks_title)
        self.checks = QVBoxLayout()
        self.checks.setSpacing(2)
        column.addLayout(self.checks)
        column.addStretch(1)
        # The whole instruction scrolls, the buttons under it stay.
        self.checks_scroll = QScrollArea()
        self.checks_scroll.setWidgetResizable(True)
        self.checks_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.checks_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.checks_scroll.setWidget(holder)
        self.checks_scroll.viewport().setAutoFillBackground(False)
        holder.setAutoFillBackground(False)
        outer.addWidget(self.checks_scroll, 1)

        self.up_next_bar = QFrame()
        self.up_next_bar.setObjectName("benchUpNext")
        up_row = QHBoxLayout(self.up_next_bar)
        up_row.setContentsMargins(theme.SPACE["sm"], theme.SPACE["xs"], theme.SPACE["sm"], theme.SPACE["xs"])
        up_row.setSpacing(theme.SPACE["sm"])
        up_lbl = QLabel(t("Up next"))
        up_lbl.setObjectName("benchUpNextLabel")
        up_row.addWidget(up_lbl)
        self.up_next_text = QLabel()
        self.up_next_text.setObjectName("benchUpNextText")
        self.up_next_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        up_row.addWidget(self.up_next_text, 1)
        self.up_next_bar.setVisible(False)
        outer.addWidget(self.up_next_bar)

        buttons = QHBoxLayout()
        self.back = QPushButton(t("◀  Back"))
        self.next = QPushButton(t("Done, next  ▶"))
        theme.variant(self.next, "primary")
        for button in (self.back, self.next):
            button.setMinimumHeight(40)
            button.setProperty("bench", True)
            theme.restyle(button)
            button.setAutoDefault(False)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.back.clicked.connect(self.go_back)
        self.next.clicked.connect(self.done_and_next)
        buttons.addWidget(self.back, 1)
        buttons.addWidget(self.next, 2)
        outer.addLayout(buttons)
        # Under the buttons and not over the picture: on a 1280 px screen one more button up
        # there broke that row in two.
        foot = QHBoxLayout()
        self.hint = QLabel(t("Space: done  ·  ← →: steps"))
        self.hint.setObjectName("benchHint")
        foot.addWidget(self.hint, 1)
        self.aloud_btn = QToolButton()
        self.aloud_btn.setObjectName("benchViewToggle")
        self.aloud_btn.setText(t("Read aloud"))
        self.aloud_btn.setToolTip(t("Read every step out loud as it comes. R reads this one again."))
        self.aloud_btn.setCheckable(True)
        self.aloud_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.aloud_btn.toggled.connect(self._on_aloud_toggled)
        foot.addWidget(self.aloud_btn)
        outer.addLayout(foot)
        return pane

    def _build_ending(self) -> QWidget:
        ending = QFrame()
        ending.setObjectName("benchStage")
        column = QVBoxLayout(ending)
        column.setContentsMargins(theme.SPACE["2xl"], theme.SPACE["xl"], theme.SPACE["2xl"], theme.SPACE["xl"])
        column.setSpacing(theme.SPACE["lg"])
        self.ending_title = QLabel()
        self.ending_title.setObjectName("benchTitle")
        self.ending_title.setWordWrap(True)
        column.addWidget(self.ending_title)
        self.go_to_first = QPushButton()
        self.go_to_first.setAutoDefault(False)
        self.go_to_first.clicked.connect(self._go_to_first_not_done)
        column.addWidget(self.go_to_first, 0, Qt.AlignmentFlag.AlignLeft)
        self.ending_said = QLabel()
        self.ending_said.setWordWrap(True)
        column.addWidget(self.ending_said)
        # A phase's checks under its name, scrolling: a small circuit has forty of them.
        self.ending_checks, self.ending_scroll = _scrolling()
        column.addWidget(self.ending_scroll, 1)
        # Back, Save, optional Firmware and the export side by side, as Back and Done are.
        row = QHBoxLayout()
        self.ending_back = QPushButton(t("◀  Back"))
        self.save_button = QPushButton(t("Save"))
        self.firmware_button = QPushButton(t("Firmware and Pin Map…"))
        self.firmware_button.setVisible(False)
        self.export_button = QPushButton(t("Export the Guide…"))
        theme.variant(self.export_button, "primary")
        self.ending_back.clicked.connect(self.go_back)
        for button, wanted, stretch in (
            (self.ending_back, None, 1),
            (self.save_button, self.save_wanted, 1),
            (self.firmware_button, self.firmware_wanted, 1),
            (self.export_button, self.export_wanted, 2),
        ):
            button.setMinimumHeight(44)
            button.setAutoDefault(False)
            if wanted is not None:
                button.clicked.connect(wanted.emit)
            row.addWidget(button, stretch)
        column.addLayout(row)
        return ending

    # -- the shape of the bench --

    def resizeEvent(self, event: QResizeEvent) -> None:
        self._arrange(event.size().width())
        super().resizeEvent(event)

    def _arrange(self, width: int) -> None:
        """The rail where there is room for it, the phase bar where there is not; the
        instruction under the picture in a narrow bench."""
        wide, narrow = width >= self.WIDE, width < self.NARROW
        self.rail.setVisible(wide)
        self.phase_bar.setVisible(not wide)
        self._body.setDirection(
            QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
        )
        if narrow:
            self.pane.setMinimumWidth(0)
            self.pane.setMaximumWidth(16777215)
        else:
            self.pane.setFixedWidth(self.PANE if wide else 340)

    def minimumSizeHint(self) -> QSize:
        """As narrow as the stacked arrangement needs, which is what it turns into when it
        is narrow: the side-by-side one would hold the panel wide (``resizeEvent``)."""
        return QSize(280, 360)

    # -- what it shows --

    def set_items(self, items: list[BenchItem], phases: Sequence[BenchPhase], done: set[str],
                  cut_count: int, track_count: int, *, has_mcu: bool = False) -> None:
        """A new build: start on the first item not ticked off -- where somebody coming back
        to the bench left off."""
        self.items, self._phases, self.done = items, list(phases), set(done)
        self._drawn = None
        self.chips["cuts"].setVisible(cut_count > 0)
        self.chips["cuts"].setText(f"{t('Cut list')}  {cut_count}")
        self.chips["tracks"].setVisible(track_count > 0)
        self.chips["tracks"].setText(f"{t('Track cuts')}  {track_count}")
        self.firmware_button.setVisible(has_mcu)
        first = next((i for i, item in enumerate(items) if item.key not in self.done), None)
        if first is None and items:
            # Every step ticked: somebody coming back to a finished board is at its end.
            self.current = len(items) - 1
            self.show_ending()
            return
        self.show_item(first or 0)

    def set_done(self, done: set[str]) -> None:
        self.done = set(done)
        self._fill_checks()
        self._fill_rail()
        if self.pages.currentWidget() is self.ending:
            self.show_ending()

    def show_item(self, index: int) -> None:
        if not self.items:
            self.title.setText("")
            self.picture.clear()
            self.minimap.clear()
            self.steps.clear()
            self.back.setEnabled(False)
            self.next.setEnabled(False)
            return
        index = max(0, min(index, len(self.items) - 1))
        self.current = index
        item = self.items[index]
        self.flip_override = False
        self.flip_btn.blockSignals(True)
        self.flip_btn.setChecked(False)
        self.flip_btn.blockSignals(False)
        self.pages.setCurrentWidget(self.card)
        self.counter.setText(t("Step {n} of {total}").format(n=index + 1, total=len(self.items)))
        self._show_phase(item.phase)
        self._update_side_badge()
        self.eyebrow.setText(phase_said(item.phase))
        pos, total_in_phase = item.phase_position
        if total_in_phase > 0:
            self.phase_badge.setText(f"{pos} / {total_in_phase}")
            self.phase_badge.setVisible(True)
        else:
            self.phase_badge.setVisible(False)
        # A size wraps as a whole: "(24 ×" over "18 holes)" read as two numbers.
        self.title.setText(item.heading.replace(" × ", " × "))
        self.subline.setText(item.subline)
        self.subline.setVisible(bool(item.subline))
        part_icon: QIcon | None = None
        if item.kind == "part" and not item.resistor_bands and self._part_icon_cb is not None:
            part_icon = self._part_icon_cb(item)
        self.visual_strip.set_item(item, icon=part_icon)
        self.electrical_label.setText(item.electrical_summary)
        self.electrical_label.setVisible(bool(item.electrical_summary))
        self.polarity.setText(item.polarity or "")
        self.polarity_box.setVisible(bool(item.polarity))
        self.gate.setVisible(item.blocking)
        self.said.setText(item.said)
        self.said.setVisible(bool(item.said))
        _empty(self.how)
        for number, text in enumerate(item.how, 1):
            self.how.addWidget(_numbered(number, text))
        self.expected.setText(item.expected)
        self.expected.setVisible(bool(item.expected))
        self.expected_caption.setVisible(bool(item.expected))
        self.notes.setText("\n".join(f"ⓘ  {note}" for note in item.notes))
        self.notes.setVisible(bool(item.notes))
        _empty(self.facts)
        for row, (what, value) in enumerate(item.facts):
            name = QLabel(what)
            theme.tone(name, "secondary")
            shown_value = QLabel(value)
            shown_value.setWordWrap(True)
            self.facts.addWidget(name, row, 0, Qt.AlignmentFlag.AlignTop)
            self.facts.addWidget(shown_value, row, 1)
        self._fill_connections(item)
        after = self._after(index)
        if item.next_step_preview and after < len(self.items):
            following = self.items[after]
            self.up_next_text.setText(following.heading if following.kind == "part" else following.title)
            self.up_next_bar.setVisible(True)
        else:
            self.up_next_bar.setVisible(False)
        self._draw_picture()
        self._fill_checks()
        self._fill_rail()
        self.checks_scroll.verticalScrollBar().setValue(0)
        self.back.setEnabled(index > 0)
        self.next.setEnabled(True)
        self.next.setVisible(True)
        last = index == len(self.items) - 1
        self.next.setText(t("Done  ✓") if last else t("Done, next  ▶"))
        if self.aloud_btn.isChecked() and self.isVisible():
            self.read_aloud()
        self.moved.emit(index)

    def refresh_theme(self) -> None:
        """Everything the bench paints itself, in the active theme: the rail's colours, the
        bars and the picture. Its rules are the theme's stylesheet's, which a switch
        replaces."""
        self.phase_bar.update()
        self.progress.update()
        self._fill_rail()
        if self.items and self.pages.currentWidget() is self.card and 0 <= self.current < len(self.items):
            self._drawn = None
            self._draw_picture()
        self.update()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self.items and self.pages.currentWidget() is self.card:
            self._redraw.stop()
            QTimer.singleShot(0, self, self._draw_picture)

    def hideEvent(self, event: QHideEvent) -> None:
        self._redraw.stop()
        self.voice.stop()
        super().hideEvent(event)

    def _redraw_soon(self) -> None:
        if self.isVisible() and self.items and self.pages.currentWidget() is self.card:
            self._redraw.start()

    def _fill_connections(self, item: BenchItem) -> None:
        """Render compact pin → hole · net → partner table in the right workbench pane."""
        _empty(self.connections_grid)
        rows = item.pin_connections[:10]
        if not rows:
            self.connections_title.setVisible(False)
            self.connections_box.setVisible(False)
            return
        self.connections_title.setVisible(True)
        self.connections_box.setVisible(True)
        headers = (t("Pin"), t("Hole"), t("Net"), t("Connects to"))
        for col, text in enumerate(headers):
            lbl = QLabel(text)
            lbl.setObjectName("benchConnHead")
            self.connections_grid.addWidget(lbl, 0, col)
        for r_idx, (pin, hole, net_name, partner) in enumerate(rows, 1):
            pin_lbl = QLabel(pin)
            pin_lbl.setObjectName("benchConnCell")
            hole_lbl = QLabel(hole)
            hole_lbl.setObjectName("benchConnCell")
            net_lbl = QLabel(net_name or "—")
            net_lbl.setObjectName("benchConnNet")
            part_lbl = QLabel(partner or "—")
            part_lbl.setObjectName("benchConnCell")
            part_lbl.setWordWrap(True)
            self.connections_grid.addWidget(pin_lbl, r_idx, 0)
            self.connections_grid.addWidget(hole_lbl, r_idx, 1)
            self.connections_grid.addWidget(net_lbl, r_idx, 2)
            self.connections_grid.addWidget(part_lbl, r_idx, 3)
        self.connections_grid.setColumnStretch(3, 1)

    def _draw_picture(self) -> None:
        """The current item's picture at the size of its column, unless it is drawn at that
        size already."""
        if not self.items or not 0 <= self.current < len(self.items):
            return
        item = self.items[self.current]
        size = self.picture.size()
        if size.width() < 200 or size.height() < 150:
            size = self.PICTURE
        solder = self._effective_solder_side(item)
        key = (item.key, size.width(), size.height(), theme.ACTIVE.name, self.view_mode, solder)
        if key == self._drawn:
            return
        shown_item = item if solder == item.solder_side else replace(item, solder_side=solder)
        # In 3D mode, prefer a live rotatable QVTK widget when available.
        if self.view_mode == "3d" and self._mount_3d is not None:
            mounted = self._mount_3d(shown_item, solder)
            if mounted is not None:
                if self._live_3d_widget is not mounted:
                    while self._live_3d_layout.count():
                        taken = self._live_3d_layout.takeAt(0)
                        w = taken.widget() if taken is not None else None
                        if w is not None:
                            w.setParent(None)
                    self._live_3d_layout.addWidget(mounted)
                    self._live_3d_widget = mounted
                self.stage_stack.setCurrentWidget(self._live_3d_host)
                self.reset_3d_btn.setVisible(True)
                self._drawn = key
                return
        self.reset_3d_btn.setVisible(False)
        self.stage_stack.setCurrentWidget(self.picture)
        # Build 2D picture + minimap first (always gives us a fallback & minimap).
        picture, minimap = self._picture(shown_item, size, self.MINIMAP)
        if self.view_mode == "3d" and self._picture_3d is not None:
            pic_3d = self._picture_3d(shown_item, size, solder)
            if pic_3d is not None and not pic_3d.isNull():
                picture = pic_3d
            else:
                self.view_mode = "2d"
                self.view_2d_btn.setChecked(True)
                self.view_3d_btn.setChecked(False)
        self._drawn = key
        self.picture.setPixmap(picture)
        self.minimap.setPixmap(minimap)
        self._place_minimap()

    def _shown_phases(self) -> list[BenchPhase]:
        return [p for p in self._phases if any(i.phase is p for i in self.items)]

    def _show_phase(self, phase: BenchPhase) -> None:
        shown = self._shown_phases()
        self.phase_bar.set_phases(
            [
                (
                    phase_said(p),
                    sum(1 for i in self.items if i.phase is p),
                    sum(1 for i in self.items if i.phase is p and i.key in self.done),
                )
                for p in shown
            ],
            next((n for n, p in enumerate(shown) if p is phase), -1),
        )

    def _fill_rail(self) -> None:
        """Every phase with its items under it, each marked done, here, or to do."""
        if not hasattr(self, "steps"):
            return
        tokens = theme.ACTIVE
        query = self.step_filter.text().strip().lower() if hasattr(self, "step_filter") else ""
        only_left = self.remaining_only.isChecked() if hasattr(self, "remaining_only") else False
        quiet = self.steps.blockSignals(True)
        self.steps.clear()
        total = len(self.items)
        ticked = sum(1 for item in self.items if item.key in self.done)
        pct = round(100 * ticked / total) if total else 0
        self.progress.set_fraction(ticked / total if total else 0.0)
        self.progress_said.setText(
            f"{pct}%  ·  " + t("{done} of {total} steps done").format(done=ticked, total=total)
        )
        here: QListWidgetItem | None = None
        heading_font = QFont(self.steps.font())
        heading_font.setBold(True)
        for phase in self._shown_phases():
            members = [(n, item) for n, item in enumerate(self.items) if item.phase is phase]
            finished = sum(1 for _n, item in members if item.key in self.done)
            visible_members = [
                (n, item)
                for n, item in members
                if (not only_left or item.key not in self.done or n == self.current)
                and (
                    not query
                    or query in item.heading.lower()
                    or query in item.title.lower()
                    or query in item.subline.lower()
                    or query in phase.title.lower()
                )
            ]
            if not visible_members:
                continue
            complete = finished == len(members)
            head = QListWidgetItem(
                f"{'✓' if complete else '!' if isinstance(phase, ReworkPhase) else phase.number}"
                f"  {phase.title}   {finished}/{len(members)}"
            )
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            head.setFont(heading_font)
            head.setForeground(QBrush(QColor(
                tokens.success if complete else tokens.text if any(
                    n == self.current for n, _i in members) else tokens.text_secondary
            )))
            self.steps.addItem(head)
            for n, item in visible_members:
                is_done = item.key in self.done
                mark = "✓" if is_done else "●" if n == self.current else "○"
                # A connection by its net and holes: a phase of them by net alone was a
                # column of "GND", "GND", "GND".
                shown = item.heading if item.kind == "part" else item.title
                row = QListWidgetItem(f"   {mark}   {shown}")
                row.setData(ROLE_ITEM, n)
                row.setToolTip(item.title)
                row.setForeground(QBrush(QColor(
                    tokens.text if n == self.current
                    else tokens.text_tertiary if is_done else tokens.text_secondary
                )))
                self.steps.addItem(row)
                if n == self.current:
                    here = row
        if here is not None and self.pages.currentWidget() is self.card:
            self.steps.setCurrentItem(here)
            self.steps.scrollToItem(here, QListWidget.ScrollHint.PositionAtCenter)
        else:
            self.steps.clearSelection()
        self.steps.blockSignals(quiet)

    def _on_rail_clicked(self, row: QListWidgetItem) -> None:
        index = row.data(ROLE_ITEM)
        if isinstance(index, int):
            self.show_item(index)

    def show_ending(self) -> None:
        """After the last step: what is left, and the export and Save. Nothing is ticked
        here that the builder did not tick."""
        if not self.items:
            return
        total = len(self.items)
        missing = [i for i, item in enumerate(self.items) if item.key not in self.done]
        self.counter.setText(t("{done} of {total} steps done").format(done=total - len(missing), total=total))
        self._show_phase(self.items[-1].phase)
        if not missing:
            self.ending_title.setText(t("Every step is done."))
        elif len(missing) == 1:
            self.ending_title.setText(t("1 step is not ticked yet"))
        else:
            self.ending_title.setText(t("{n} steps are not ticked yet").format(n=len(missing)))
        self.go_to_first.setVisible(bool(missing))
        if missing:
            self.go_to_first.setText(t("Go to Step {n}").format(n=missing[0] + 1))
        _empty(self.ending_checks)
        # Every phase's, including one with no step: see the module's note.
        checks = {check_key(phase, check): (phase, check) for phase in self._phases for check in phase.checkpoints}
        open_checks = [(key, phase, check) for key, (phase, check) in checks.items() if key not in self.done]
        if not checks:
            self.ending_said.setText("")
        elif not open_checks:
            self.ending_said.setText(t("Every check is ticked too."))
        else:
            self.ending_said.setText(
                t("Checks not ticked yet. Measure each with the board in front of you, and "
                  "tick it when it reads what it should.")
            )
            heading: BenchPhase | None = None
            probes = self._probe_holes()
            for key, phase, check in open_checks:
                if phase is not heading:
                    heading = phase
                    name = QLabel(phase_said(phase))
                    name.setWordWrap(True)
                    bold = name.font()
                    bold.setBold(True)
                    name.setFont(bold)
                    self.ending_checks.addWidget(name)
                self.ending_checks.addWidget(self._check_row(key, check, probes))
            self.ending_checks.addStretch(1)
        self.ending_said.setVisible(bool(checks))
        self.ending_scroll.setVisible(bool(open_checks))
        self.pages.setCurrentWidget(self.ending)
        self._fill_rail()
        self.back.setEnabled(True)
        self.next.setVisible(False)

    def _go_to_first_not_done(self) -> None:
        first = next((i for i, item in enumerate(self.items) if item.key not in self.done), None)
        if first is not None:
            self.show_item(first)

    def _probe_holes(self) -> dict[tuple[str, str], HoleCoord]:
        return {
            (item.ref, pin): hole
            for item in self.items
            if item.ref
            for pin, hole in item.pin_holes
        }

    def _check_row(
        self, key: str, check: Checkpoint, probes: Mapping[tuple[str, str], HoleCoord]
    ) -> QFrame:
        """One measurement to tick: where the probes go and what it should read, on the page
        and not in a tooltip -- under its step, and again after the last one."""
        row = QFrame()
        row.setObjectName("benchCheck")
        row.setProperty("blocking", check.blocking)
        grid = QVBoxLayout(row)
        grid.setContentsMargins(theme.SPACE["md"], theme.SPACE["sm"], theme.SPACE["md"], theme.SPACE["sm"])
        grid.setSpacing(2)
        box = QCheckBox(f"Ω  {check.title}")
        box.setToolTip(f"{check.instruction}\n{check.expected}")
        box.setChecked(key in self.done)
        box.toggled.connect(lambda on, k=key: self._tick(k, on))
        grid.addWidget(box)
        holes = check.holes or tuple(
            probes[(pin.component_ref, pin.pin)]
            for pin in check.pins
            if (pin.component_ref, pin.pin) in probes
        )
        board = self.items[0].board
        where = " ↔ ".join(format_hole(hole, board) for hole in holes)
        detail = QLabel(f"{where}  ·  {check.expected}" if where else check.expected)
        detail.setObjectName("benchProbe")
        detail.setWordWrap(True)
        grid.addWidget(detail)
        return row

    def _fill_checks(self) -> None:
        """The phase's checks under the step, each with where the probes go and what it
        should read -- on the card, not in a tooltip. Not those that are items of their
        own, and none under such an item: it is the check."""
        _empty(self.checks)
        if not self.items:
            return
        item = self.items[self.current]
        phase = item.phase
        walked = {i.key for i in self.items}
        shown = [] if item.kind == "check" else [
            check for check in phase.checkpoints if check_key(phase, check) not in walked
        ]
        self.checks_title.setVisible(bool(shown))
        probes = self._probe_holes() if shown else {}
        for check in shown:
            key = check_key(phase, check)
            self.checks.addWidget(self._check_row(key, check, probes))

    # -- walking the build --

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Space (or Enter) is Done; the arrows step without ticking; R reads the step."""
        key = event.key()
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.pages.currentWidget() is self.card:
                self.done_and_next()
        elif key == Qt.Key.Key_Left:
            self.go_back()
        elif key == Qt.Key.Key_Right:
            if self.pages.currentWidget() is self.card and self.current + 1 < len(self.items):
                self.show_item(self.current + 1)
        elif key == Qt.Key.Key_R and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self.read_aloud()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def _tick(self, key: str, on: bool) -> None:
        if on:
            self.done.add(key)
        else:
            self.done.discard(key)
        self.ticked.emit(key, on)
        self._fill_rail()

    def _after(self, index: int) -> int:
        """What comes after an item, or the number of them all after the last."""
        after = index + 1
        if self.items[index].kind == "rework" and after < len(self.items) and self.items[after].kind != "rework":
            # Everything is out. What comes next is what goes in, not the first thing ever done.
            return next((i for i, one in enumerate(self.items) if i != index and one.key not in self.done),
                        len(self.items))
        return after

    def done_and_next(self) -> None:
        """The item in front of you is done: ticked, and the next one shown -- or, after
        the last, the ending."""
        if not self.items:
            return
        item = self.items[self.current]
        if item.key not in self.done:
            self._tick(item.key, True)
        after = self._after(self.current)
        if after < len(self.items):
            self.show_item(after)
        else:
            self.show_ending()

    def go_back(self) -> None:
        if self.pages.currentWidget() is self.ending:
            self.show_item(self.current)  # the last step, where the ending was reached from
        elif self.current > 0:
            self.show_item(self.current - 1)


def _numbered(number: int, text: str) -> QWidget:
    """One sub-step: its number in a disc, and the words beside it."""
    row = QWidget()
    line = QHBoxLayout(row)
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(theme.SPACE["md"])
    disc = QLabel(str(number))
    disc.setObjectName("benchNumber")
    disc.setFixedSize(24, 24)
    disc.setAlignment(Qt.AlignmentFlag.AlignCenter)
    line.addWidget(disc, 0, Qt.AlignmentFlag.AlignTop)
    words = QLabel(text)
    words.setObjectName("benchHow")
    words.setTextFormat(Qt.TextFormat.RichText)
    words.setWordWrap(True)
    line.addWidget(words, 1)
    return row


def _empty(layout: QLayout) -> None:
    """Take every row out of ``layout``, and out of sight now.

    ``deleteLater`` alone left the old rows painted under the new ones until the event loop
    came round to deleting them -- the previous step's Holes and Height over a cable's
    wires, in a walkthrough that pumped events without going back to the loop."""
    while layout.count():
        taken = layout.takeAt(0)
        widget = taken.widget() if taken is not None else None
        if widget is not None:
            widget.hide()
            widget.deleteLater()


def _scrolling() -> tuple[QVBoxLayout, QScrollArea]:
    """A column of rows in a frameless scroll area: the layout to fill, and the area."""
    holder = QWidget()
    rows = QVBoxLayout(holder)
    rows.setContentsMargins(0, 0, 0, 0)
    rows.setSpacing(4)
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(holder)
    return rows, area


# -- assembly mode ----------------------------------------------------------------------------


class AssemblyMode:
    """The editing panels step aside while the guide is in front, and come back as they
    were when it is not.

    Only when the guide is a tab among the views -- where it opens -- and not floating: a
    guide somebody dragged beside the board is a layout they chose, and hiding everything
    round it would take the board away. The panels hidden are those that were open; which
    of a tab group was in front is remembered too, because a group shown again puts its
    first tab in front, not the one that was.

    The window's layout is PHOTOGRAPHED before anything is hidden, and while the bench has
    the window that photograph is the layout (``photograph``): a session saved, or Home
    shown, in assembly mode keeps the panels somebody arranged, never a window of one
    panel. Home takes the photograph over (``hand_over``), because it hides every panel
    and puts the window back from it itself. The panels' visibility is decided after the
    event loop comes round, from where the guide actually is: a tab switch reports the old
    tab hidden before the new one shown.

    It keeps the window, never a function of it: a lambda holding the window outlived
    QApplication and crashed the interpreter at exit on CI's PySide6.

    ``keep`` are docks that are no panel and never step aside -- the update strip, which
    is up exactly when its bar is (``MainWindow._sync_update_strip``). Put aside with the
    panels, it came back with them even when the release had been dismissed meanwhile.
    """

    def __init__(
        self,
        window: QMainWindow,
        guide: QDockWidget,
        board: QDockWidget,
        state_version: int,
        *,
        keep: tuple[QDockWidget, ...] = (),
    ) -> None:
        self._window = window
        self._guide = guide
        #: The views' group is the one the board stands in: the guide put in any other is a
        #: layout somebody chose, beside the board, and nothing steps aside for it.
        self._board = board
        self._version = state_version
        self._keep = keep
        self._photo: QByteArray | None = None
        self._hidden: list[QDockWidget] = []
        self._fronts: list[QDockWidget] = []
        self._pending = False

    @property
    def active(self) -> bool:
        return self._photo is not None

    def follow(self, _visible: bool = True) -> None:
        """The guide's visibility changed: settle once the event loop comes round.

        Queued on the guide, not as a bare method: this object is not Qt's, and a turn
        after its window was deleted the settle asked the deleted guide whether it was
        visible -- an access violation. With the guide as its receiver, Qt drops it."""
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._guide, self.settle)

    def settle(self) -> None:
        self._pending = False
        guide = self._guide
        if guide.isVisible() and not guide.visibleRegion().isEmpty():
            self._enter()
        else:
            self._leave()

    def photograph(self) -> QByteArray:
        """The window's layout as somebody arranged it: the photograph while the panels are
        aside, the window as it is otherwise."""
        if self._photo is not None:
            return self._photo
        return self._window.saveState(self._version)

    def hand_over(self) -> QByteArray:
        """The photograph, for Home to put the window back from: assembly mode lets the
        panels go, and comes back when the guide is in front again."""
        photo = self.photograph()
        self._photo, self._hidden, self._fronts = None, [], []
        return photo

    def _enter(self) -> None:
        guide, window = self._guide, self._window
        if self.active or guide.isFloating():
            return
        group = [guide, *window.tabifiedDockWidgets(guide)]
        if self._board not in group:
            return
        others = [
            dock for dock in window.findChildren(QDockWidget)
            if dock not in group and dock not in self._keep
            and not dock.isHidden() and not dock.isFloating()
        ]
        if not others:
            return
        self._photo = self._window.saveState(self._version)
        self._fronts = [dock for dock in others if not dock.visibleRegion().isEmpty()]
        self._hidden = others
        for dock in others:
            dock.hide()

    def _leave(self) -> None:
        if not self.active:
            return
        hidden, fronts = self._hidden, self._fronts
        self._photo, self._hidden, self._fronts = None, [], []
        for dock in hidden:
            dock.show()
        for dock in fronts:
            dock.raise_()
