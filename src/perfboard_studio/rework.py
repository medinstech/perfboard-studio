"""What is already soldered and is no longer what the design says: what has to come out, and
what goes in instead.

The build guide's ticks say WHICH steps are done and not what was done: a resistor ticked at
10k and since made 1M was still a finished step. So the window keeps, beside each tick, what
stood on the board when it was made (:class:`Fitted`), and :func:`changes` holds that against
the guide as it is now.

A FALSE ALARM COSTS A JOINT. Taking a good part out lifts pads, so everything here asks what is
different ON THE BOARD and not in the file. A part that was only renamed, a value written another
way, a resistor turned round in its own two holes, a wire of another colour, two equal parts that
changed places: none of them is a change. Neither is a wire that was laid again by auto-wire in
the same holes, which has a new id: :func:`carried` says which step it is now.

THE WHOLE DESIGN MAY MOVE. A column added on the left renames every hole and moves nothing on the
bench. ``Fitted.layout`` is where everything in the design was at the time, built or not, and only
where more than half of it has gone the same way and NOTHING has stayed is that a move of the
design. Eight of ten parts dragged aside are eight parts in the wrong holes for the other two.

A tick with nothing kept beside it, from before there was any of this, is unknown and is never
in the list.

Pure, like the rest of the engine. It hangs off ``guide``, which imports nothing from here.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal, cast, get_args

from .footprints import (
    REACHES_PAST_EDGE_BY_ARCHETYPE,
    SUPERSEDED_FOOTPRINTS,
    get_footprint,
    wire_entry,
)
from .geometry import format_hole, is_inside_board, transform_pin_offset
from .guide import (
    WIRE_INK,
    ConductorStep,
    Guide,
    GuideStep,
    PartStep,
    all_steps,
    conductor_word,
    step_focus,
)
from .model import (
    BoardSide,
    ComponentInstance,
    Conductor,
    ConductorKind,
    HoleCoord,
    LeadBendConductor,
    PartSymbol,
    PerfDocument,
    Rotation,
    SolderTraceConductor,
    SpineSpec,
    StripConductor,
    WireConductor,
    contacts_every_path_hole,
)
from .phrasebook import Phrasebook, phrasebook
from .stripboard import strip_axis
from .valueform import shown, value_kind

type FittedKind = Literal["part", "conductor", "cut"]
type Why = Literal["gone", "moved", "value", "package", "turned", "side", "kind", "route", "gauge"]

_TURNS: tuple[Rotation, ...] = (0, 90, 180, 270)
#: How thick the wire along a trace is drawn where its record does not say.
_SPINE_MM = 0.6

#: Where each thing of the design was, by what its step is about.
type Layout = tuple[tuple[str, HoleCoord], ...]


@dataclass(frozen=True, slots=True)
class Fitted:
    """One thing on the board, as it was when its step was ticked off."""

    focus: str
    kind: FittedKind
    #: What the part was called; "" for a wire and for a cut.
    name: str
    #: The part's value, or the kind of conductor (``model.ConductorKind``).
    what: str
    #: A part's pins in the order of ``pins``, or every hole on a conductor's path.
    holes: tuple[HoleCoord, ...]
    side: BoardSide = "top"
    pins: tuple[str, ...] = ()
    package: str = ""
    symbol: PartSymbol | None = None
    #: A wire's gauge, and how thick the wire along a reinforced trace is.
    awg: int | None = None
    spine_mm: float | None = None
    #: How far into the build it was: what went on last comes off first.
    order: int = 0
    layout: Layout = ()
    #: How a part stood. Its pins do not say: a row of them is in the same holes with the module
    #: on either side. None in a record from before these were kept.
    rotation: Rotation | None = None
    mirrored: bool | None = None
    #: A wire's insulation, by the name the cut list has for it, and the net it was on.
    colour: str | None = None
    net: str | None = None


@dataclass(frozen=True, slots=True)
class Change:
    """Something on the board that is not what the design has there now."""

    #: What it is kept under in ``built``.
    focus: str
    was: Fitted
    #: What the design has instead, or None where it has nothing.
    now: Fitted | None
    why: Why
    #: In the guide's language. "" where nothing has to come off: a trace that only goes on
    #: further, or gets a wire along it.
    take_out: str
    #: "" where nothing goes in instead.
    put_in: str


# ---------------------------------------------------------------------------
# What there is now
# ---------------------------------------------------------------------------


def cut_focus(at: HoleCoord) -> str:
    """What a track cut's tick is kept under."""
    return f"cut:{at.col},{at.row}"


def _place(step: GuideStep) -> HoleCoord:
    return step.anchor if isinstance(step, PartStep) else min(step.path, key=lambda at: (at.col, at.row))


def _layout(guide: Guide) -> Layout:
    return tuple((step_focus(step), _place(step)) for step in all_steps(guide)
                 if isinstance(step, PartStep) or step.path)


def _of_step(doc: PerfDocument, step: GuideStep, order: int, layout: Layout) -> Fitted:
    if isinstance(step, ConductorStep):
        laid = next((one for one in doc.conductors if one.id == step.conductor_id), None)
        return Fitted(
            step.conductor_id, "conductor", "", step.conductor_kind, step.path, step.side,
            awg=step.cut.awg if step.cut is not None else None,
            spine_mm=step.spine.gauge_mm if step.spine is not None else None,
            order=order, layout=layout,
            colour=step.cut.colour if step.cut is not None and step.cut.insulated else None,
            net=laid.net_id if laid is not None else None)
    component = next((one for one in doc.components if one.id == step.component_id), None)
    return Fitted(
        step.component_id, "part", step.ref, step.value, tuple(at for _, at in step.pin_holes), step.side,
        pins=tuple(number for number, _ in step.pin_holes),
        package=component.footprint_id if component is not None else "",
        symbol=component.symbol if component is not None else None, order=order, layout=layout,
        rotation=step.rotation, mirrored=step.mirrored)


def _everything(doc: PerfDocument, guide: Guide) -> dict[str, tuple[Fitted, GuideStep | None]]:
    """Everything the guide has now, by its focus."""
    layout = _layout(guide)
    found: dict[str, tuple[Fitted, GuideStep | None]] = {
        focus: (Fitted(focus, "cut", "", "", (cut.at,), "bottom", order=-1, layout=layout), None)
        for cut in guide.track_cuts for focus in (cut_focus(cut.at),)}
    for order, step in enumerate(all_steps(guide)):
        found[step_focus(step)] = (_of_step(doc, step, order, layout), step)
    return found


def fitted(doc: PerfDocument, guide: Guide, focus: str) -> Fitted | None:
    """What is on the board once the step about ``focus`` is done. None for what is not one: a
    check, a measurement, a cable. ``doc`` is the board the guide was built from."""
    found = _everything(doc, guide).get(focus)
    return None if found is None else found[0]


# ---------------------------------------------------------------------------
# What is different on the board
# ---------------------------------------------------------------------------


def _package(footprint_id: str) -> str:
    """One name for a package and the one that replaced it in the library: the same part."""
    return SUPERSEDED_FOOTPRINTS.get(footprint_id, (footprint_id,))[0]


def _says(value: str, package: str, symbol: PartSymbol | None) -> str:
    """A value in one spelling: 4K7, 4.7k and 4700 are one resistor."""
    text = " ".join(value.split())
    kind = value_kind(text, get_footprint(package), symbol)
    if kind == "electrolytic" and text.isdecimal():
        text += "uF"
    said = shown(text, kind, "letter")
    if kind != "other":
        return said.replace(" ", "")
    words = said.casefold().split()
    # The address behind a module's name is a jumper on its back, and not another module.
    return " ".join(word for word in words if not word.startswith("0x"))


def _faces_somewhere(footprint_id: str) -> bool:
    """Whether a part with two equal pins has a front: the mouth of a terminal, or pins that lie."""
    footprint = get_footprint(footprint_id)
    return footprint is None or wire_entry(footprint) is not None or (
        footprint.body.archetype in REACHES_PAST_EDGE_BY_ARCHETYPE)


def _part_differs(was: Fitted, now: Fitted, step: PartStep) -> Why | None:
    if was.side != now.side:
        return "side"
    if _package(was.package) != _package(now.package):
        return "package"
    if set(was.holes) != set(now.holes):
        return "moved"
    if was.package == now.package and dict(zip(was.holes, was.pins, strict=True)) != dict(
            zip(now.holes, now.pins, strict=True)):
        either_way = len(now.pins) == 2 and step.polarity is None and not step.cabled
        if not either_way or _faces_somewhere(now.package):
            return "turned"
    # A value nobody had written then, or that nobody writes now, asks for no other part.
    if was.what.strip() and now.what.strip() and _says(was.what, was.package, was.symbol) != _says(
            now.what, now.package, now.symbol):
        return "value"
    return None


def _corners(path: tuple[HoleCoord, ...]) -> tuple[HoleCoord, ...]:
    """A path by its ends and where it bends, from whichever end comes first."""
    kept: list[HoleCoord] = []
    for at in path:
        if len(kept) > 1:
            (a, b) = kept[-2:]
            one, two = (b.col - a.col, b.row - a.row), (at.col - b.col, at.row - b.row)
            if one[0] * two[1] == one[1] * two[0] and one[0] * two[0] + one[1] * two[1] >= 0:
                kept[-1] = at
                continue
        kept.append(at)
    if kept and (kept[-1].col, kept[-1].row) < (kept[0].col, kept[0].row):
        kept.reverse()
    return tuple(kept)


def _is_solder(kind: str) -> bool:
    return kind in ("solder-trace", "solder-trace-wired")


def _conductor_differs(was: Fitted, now: Fitted, step: ConductorStep) -> Why | None:
    if was.what != now.what:
        return "kind"
    if was.side != now.side:
        return "side"
    ends = {was.holes[0], was.holes[-1]}, {now.holes[0], now.holes[-1]}
    if ends[0] != ends[1]:
        return "moved"
    if _is_solder(now.what) or now.what == "lead-bend":
        if set(was.holes) != set(now.holes):
            return "route"
    elif step.cut is not None and not step.cut.insulated and _corners(was.holes) != _corners(now.holes):
        # One with insulation on is pushed aside; a bare one may lie over what it must not touch.
        return "route"
    # Only where what is there is too thin: a thicker wire than is asked for stays.
    if was.awg is not None and now.awg is not None and now.awg < was.awg:
        return "gauge"
    if was.spine_mm is not None and now.spine_mm is not None and now.spine_mm > was.spine_mm + 1e-6:
        return "gauge"
    return None


def _differs(was: Fitted, now: Fitted, step: GuideStep | None) -> Why | None:
    """Why the one is not the other, as things on a board; None where they are the same."""
    if isinstance(step, PartStep):
        return _part_differs(was, now, step)
    if isinstance(step, ConductorStep):
        return _conductor_differs(was, now, step) if was.holes and now.holes else None
    return None if was.holes == now.holes else "moved"


def _gone(was: Layout, now: Mapping[str, HoleCoord]) -> tuple[int, int]:
    """How far the whole design has gone since, in columns and rows."""
    ways = Counter((now[focus].col - at.col, now[focus].row - at.row) for focus, at in was if focus in now)
    if (0, 0) in ways or ways.total() < 2:
        return 0, 0
    way, times = ways.most_common(1)[0]
    return way if 2 * times > ways.total() else (0, 0)


def _moved(one: Fitted, way: tuple[int, int]) -> Fitted:
    if way == (0, 0):
        return one
    holes = tuple(HoleCoord(at.col + way[0], at.row + way[1]) for at in one.holes)
    return replace(one, holes=holes)


@dataclass(frozen=True, slots=True)
class _Held:
    """What is on the board against what the guide has now."""

    here: dict[str, tuple[Fitted, GuideStep | None]]
    #: What is on the board, in the holes as they are called now.
    built: dict[str, Fitted]
    #: Of what is as it should be: the step it is, by what it is kept under.
    same: dict[str, str]


def _held(doc: PerfDocument, guide: Guide, built: Mapping[str, Fitted]) -> _Held:
    here = _everything(doc, guide)
    places = dict(_layout(guide))
    ways: dict[Layout, tuple[int, int]] = {}
    for one in built.values():
        if one.layout not in ways:
            ways[one.layout] = _gone(one.layout, places)
    stands = {focus: _moved(one, ways[one.layout]) for focus, one in built.items()}

    same: dict[str, str] = {}
    for focus, was in stands.items():
        if focus in here and here[focus][0].kind == was.kind and _differs(was, *here[focus]) is None:
            same[focus] = focus
    taken = set(same.values())
    for focus, was in stands.items():
        if focus in same:
            continue
        twin = next((other for other, (now, step) in here.items() if other not in taken and now.kind == was.kind
                     and _differs(was, now, step) is None), None)
        if twin is not None:
            same[focus] = twin
            taken.add(twin)
    return _Held(here, stands, same)


# ---------------------------------------------------------------------------
# In words
# ---------------------------------------------------------------------------


def _where(one: Fitted, guide: Guide) -> str:
    holes = one.holes
    if one.kind == "conductor":
        holes = _corners(holes)
    elif len(holes) > 2:
        holes = (HoleCoord(min(at.col for at in holes), min(at.row for at in holes)),
                 HoleCoord(max(at.col for at in holes), max(at.row for at in holes)))
    else:
        # In one order whichever way round it is in: which lead is where is said apart.
        holes = tuple(sorted(holes, key=lambda at: (at.col, at.row)))
    return " – ".join(format_hole(at, guide.board) for at in holes)


def _what(one: Fitted, name: str, guide: Guide, why: Why, say: Phrasebook) -> str:
    if one.kind == "conductor":
        what = conductor_word(cast(ConductorKind, one.what), guide.language)
        if why == "gauge" and one.awg is not None:
            return say("{what}, AWG {awg}", what=what, awg=one.awg)
        if why == "gauge" and one.spine_mm is not None:
            return say("{what}, {gauge:g} mm wire", what=what, gauge=one.spine_mm)
        return what
    value = shown(one.what, value_kind(one.what, get_footprint(one.package), one.symbol), guide.value_style)
    what = f"{name} {value}".strip()
    footprint = get_footprint(one.package)
    if why == "package" and footprint is not None:
        return say.clauses([what, say.footprint(footprint.name)])
    return what


def _take_out(was: Fitted, now: Fitted | None, why: Why, guide: Guide, say: Phrasebook) -> str:
    where = _where(was, guide)
    if was.kind == "cut":
        at, board = was.holes[0], guide.board
        across = strip_axis(board) != "vertical"
        beside = [HoleCoord(at.col + by, at.row) if across else HoleCoord(at.col, at.row + by) for by in (-1, 1)]
        one, two = (format_hole(hole if is_inside_board(hole, board) else at, board) for hole in beside)
        return say("The cut at {hole} is not wanted any more. The copper does not come back: bridge {a} to {b} "
                   "with a piece of wire.", hole=where, a=one, b=two)
    if was.kind == "conductor" and now is not None and _is_solder(was.what) and _is_solder(now.what):
        thicker = why == "kind" and now.what == "solder-trace-wired"
        if was.side == now.side and set(was.holes) <= set(now.holes) and (thicker or why in ("moved", "route")):
            return ""  # All of it stays, and more goes on.
    if was.what == "solder-trace" and was.kind == "conductor":
        return say("Take the solder off: {where}", where=where)
    return say("Take out: {what}, {where}", what=_what(was, now.name if now else was.name, guide, why, say),
               where=where)


def _put_in(now: Fitted, step: GuideStep | None, why: Why, guide: Guide, say: Phrasebook) -> str:
    what, where = _what(now, now.name, guide, why, say), _where(now, guide)
    if not isinstance(step, PartStep):
        return say("Make: {what}, {where}", what=what, where=where)
    if why != "side":
        text = say("Fit: {what}, {where}", what=what, where=where)
    elif now.side == "bottom":
        text = say("Fit on the solder side: {what}, {where}", what=what, where=where)
    else:
        text = say("Fit on the component side: {what}, {where}", what=what, where=where)
    how = step.polarity
    if how is None and why in ("turned", "side") and now.holes:
        how = say("Pin {number} in {hole}", number=now.pins[0], hole=format_hole(now.holes[0], guide.board))
    return say("{said}. {how}.", said=text, how=how) if how else text


def carried(doc: PerfDocument, guide: Guide, built: Mapping[str, Fitted]) -> dict[str, str]:
    """What is to be kept under another focus now, from the one it is under: the same wire laid
    again, or two equal parts that changed places. Rename them all at once, ticks and all.

    A focus may be wanted by something that has come to stand for it while its own is still to
    be taken out. That one goes to a name no step has, and stays in :func:`changes` under it."""
    held = _held(doc, guide, built)
    moves = {old: new for old, new in held.same.items() if old != new}
    for focus in set(moves.values()):
        if focus in built and focus not in held.same:
            aside = f"out:{focus}"
            while aside in built or aside in moves.values():
                aside = f"out:{aside}"
            moves[focus] = aside
    return moves


def changes(doc: PerfDocument, guide: Guide, built: Mapping[str, Fitted]) -> tuple[Change, ...]:
    """What is on the board and is not what the design has now, in the order it comes out: what
    was fitted last first. ``built`` is what :func:`fitted` gave for each step ticked off."""
    say = phrasebook(guide.language)
    held = _held(doc, guide, built)
    known = {one.id for one in doc.components} | {one.id for one in doc.conductors}
    stands_for = set(held.same.values())
    found: list[tuple[int, Change]] = []
    for focus, was in held.built.items():
        if focus in held.same:
            continue
        entry = held.here.get(focus)
        if entry is None and focus in known:
            continue  # It is there, and the guide cannot say where: nothing is known against it.
        now, step = entry if entry is not None and focus not in stands_for and entry[0].kind == was.kind else (None, None)
        why: Why = "gone" if now is None else _differs(was, now, step) or "moved"
        found.append((now.order if now is not None else was.order, Change(
            focus, was, now, why, _take_out(was, now, why, guide, say),
            "" if now is None else _put_in(now, step, why, guide, say))))
    return tuple(change for _, change in sorted(found, key=lambda one: -one[0]))


# ---------------------------------------------------------------------------
# To look at
# ---------------------------------------------------------------------------


def soldered_at(one: Fitted) -> tuple[HoleCoord, ...]:
    """The holes a thing is soldered in: every one a trace crosses, and only the two ends of a
    wire, which lies over the holes it bends at. None for a cut."""
    if one.kind == "part":
        return one.holes
    if one.kind == "cut":
        return ()
    if contacts_every_path_hole(_laid(one, None)):
        return one.holes
    return tuple(dict.fromkeys((*one.holes[:1], *one.holes[-1:])))


def as_it_was(doc: PerfDocument, change: Change) -> PerfDocument:
    """The board with the thing that comes out drawn as it is there, under ``change.focus``: a part
    with the value, package and place it was soldered in with, and back again where the design has
    none. For a picture and nothing else: it may stand in the same holes as what the design has
    there now, or be called what another part is called. A cut leaves the board as it is."""
    was, focus = change.was, change.focus
    if was.kind == "cut":
        return doc
    if was.kind == "conductor":
        there = next((one for one in doc.conductors if one.id == focus), None)
        wire = _laid(replace(was, focus=focus), there)
        if was.net not in {net.id for net in doc.nets}:
            wire = replace(wire, net_id=there.net_id if there is not None else None)
        if (isinstance(there, WireConductor) and isinstance(wire, WireConductor)
                and (was.colour is None or (change.now is not None and change.now.colour == was.colour))):
            wire = replace(wire, color=there.color)
        return replace(doc, conductors=tuple(wire if one is there else one for one in doc.conductors)
                       if there is not None else (*doc.conductors, wire))
    now = next((one for one in doc.components if one.id == focus), None)
    part = _stood(was, now, focus)
    return replace(
        doc, parts=tuple(one for one in doc.parts if one.id != focus),
        components=tuple(part if one is now else one for one in doc.components)
        if now is not None else (*doc.components, part))


def _laid(was: Fitted, there: Conductor | None) -> Conductor:
    """The conductor a record is of. What the record has not got is as on the one there now, if
    that is of the same kind."""
    kind, layer = cast(ConductorKind, was.what), there.layer_z if there is not None else 0
    if kind == "solder-trace" or kind == "solder-trace-wired":
        spine = None
        if kind == "solder-trace-wired":
            made_of = there.spine.material if isinstance(there, SolderTraceConductor) and there.spine else "tinned-copper"
            spine = SpineSpec(material=made_of, gauge=was.spine_mm or _SPINE_MM)
        return SolderTraceConductor(
            was.focus, was.holes, there.buildup if isinstance(there, SolderTraceConductor) else "normal", spine,
            was.net, layer, kind, was.side)
    if kind == "bare-wire" or kind == "insulated-wire" or kind == "top-jumper":
        return WireConductor(was.focus, was.holes, kind, was.side, was.awg,
                             WIRE_INK.get(was.colour, was.colour) if was.colour is not None else None, was.net, layer)
    if kind == "lead-bend":
        lead = there if isinstance(there, LeadBendConductor) else None
        return LeadBendConductor(was.focus, was.holes, lead.component_id if lead is not None else "",
                                 lead.pin_number if lead is not None else "", was.net, layer)
    return StripConductor(was.focus, was.holes, was.net, layer, side=was.side)


def _stood(was: Fitted, now: ComponentInstance | None, focus: str) -> ComponentInstance:
    """The part a record is of, as it stood."""
    anchor, rotation, mirrored = _placed(was, now)
    like = now if now is not None and now.footprint_id == was.package else None
    return ComponentInstance(
        focus, now.ref if now is not None else was.name, was.what, was.package, anchor, rotation, mirrored,
        pin_names=like.pin_names if like is not None else (), symbol=was.symbol, side=was.side,
        pin_roles=like.pin_roles if like is not None else (),
        off_board_at=like.off_board_at if like is not None else None)


def _placed(was: Fitted, now: ComponentInstance | None) -> tuple[HoleCoord, Rotation, bool]:
    """Where a part's anchor was and which way it stood. A record that does not say is asked which
    ways put its pins in its holes, and where there are several, the way it stands now is the
    likeliest."""
    pins = {pin.number: pin for pin in footprint.pins} if (footprint := get_footprint(was.package)) else {}
    ways: list[tuple[Rotation, bool]] = [
        (turn, over) for over in ((True, False) if was.side == "bottom" else (False, True)) for turn in _TURNS]
    if now is not None and now.side == was.side:
        ways.insert(0, (now.rotation, now.mirrored))
    if was.rotation is not None and was.mirrored is not None:
        ways.insert(0, (was.rotation, was.mirrored))
    for rotation, mirrored in ways:
        anchors = set()
        for number, at in zip(was.pins, was.holes, strict=True):
            if (pin := pins.get(number)) is None:
                break
            col, row = transform_pin_offset(pin.d_col, pin.d_row, rotation, mirrored)
            anchors.add(HoleCoord(at.col - col, at.row - row))
        else:
            if len(anchors) == 1:
                return anchors.pop(), rotation, mirrored
    rotation, mirrored = ways[0]
    return was.holes[0] if was.holes else HoleCoord(0, 0), rotation, mirrored


# ---------------------------------------------------------------------------
# To keep
# ---------------------------------------------------------------------------

_FORMAT = 1
#: How long a row was before it said how a part stood and what colour a wire was.
_FIRST_ROW = 13


def dump(built: Mapping[str, Fitted]) -> str:
    """As text, for whoever keeps the ticks. Things ticked off with the design as it was share
    one layout, which is written once."""
    layouts: dict[Layout, int] = {}
    kept = {}
    for focus, one in built.items():
        where = layouts.setdefault(one.layout, len(layouts))
        kept[focus] = [one.focus, one.kind, one.name, one.what, [[at.col, at.row] for at in one.holes], one.side,
                       list(one.pins), one.package, one.symbol, one.awg, one.spine_mm, one.order, where,
                       one.rotation, one.mirrored, one.colour, one.net]
    return json.dumps({
        "format": _FORMAT, "built": kept,
        "layouts": [[[focus, at.col, at.row] for focus, at in layout] for layout in layouts],
    }, ensure_ascii=False, separators=(",", ":"))


def load(text: str) -> dict[str, Fitted]:
    """What :func:`dump` wrote, or nothing where that cannot be read: those ticks are then ones
    nothing is known about."""
    try:
        data = json.loads(text)
        if data["format"] != _FORMAT:
            return {}
        layouts = [tuple((_text(focus), _hole(col, row)) for focus, col, row in layout) for layout in data["layouts"]]
        return {_text(key): _read(row, layouts) for key, row in data["built"].items()}
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, StopIteration, RecursionError):
        return {}


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError(value)
    return value


def _whole(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(value)
    return value


def _hole(col: object, row: object) -> HoleCoord:
    return HoleCoord(_whole(col), _whole(row))


def _read(row: list[object], layouts: list[Layout]) -> Fitted:
    if len(row) == _FIRST_ROW:
        row = [*row, None, None, None, None]
    focus, kind, name, what, holes, side, pins, package, symbol, awg, spine, order, layout, *how = row
    rotation, mirrored, colour, net = how
    turn = None if rotation is None else next(one for one in _TURNS if one == _whole(rotation))
    if not isinstance(mirrored, bool | None):
        raise TypeError(row)
    if kind not in get_args(FittedKind.__value__) or side not in ("top", "bottom"):
        raise ValueError(kind)
    if not isinstance(holes, list) or not isinstance(pins, list) or not isinstance(spine, int | float | None):
        raise TypeError(row)
    where = tuple(_hole(*at) for at in holes)
    if kind == "part" and len(where) != len(pins):
        raise ValueError(row)
    if kind == "conductor":
        if what not in get_args(ConductorKind):
            raise ValueError(what)
    elif kind == "cut" and len(where) != 1:
        raise ValueError(row)
    return Fitted(
        _text(focus), cast(FittedKind, kind), _text(name), _text(what), where, side,
        tuple(_text(pin) for pin in pins), _text(package),
        None if symbol is None else cast(PartSymbol, _text(symbol)),
        None if awg is None else _whole(awg), None if spine is None else float(spine), _whole(order),
        layouts[_whole(layout)], turn, mirrored,
        None if colour is None else _text(colour), None if net is None else _text(net))


__all__ = ["Change", "Fitted", "FittedKind", "Layout", "Why", "as_it_was", "carried", "changes",
           "cut_focus", "dump", "fitted", "load", "soldered_at"]
