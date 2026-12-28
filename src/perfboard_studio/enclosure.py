"""The case a finished build goes in: which holes to drill in it, and whether it all fits.

A pedal's knobs, jacks and footswitch are parts off the board (``flying-leads``), so nothing
else here knows where they are. This module knows the cases makers sell, how much room each
part on a panel takes behind it, and lays the holes out so that no two parts want the same
room. ``enclosure_export`` draws the result as a page to print at its true size, tape on the
case and drill through.

EVERY SIZE IS READ OFF A MAKER'S DRAWING, named beside it, and is one maker's part: a builder
with another measures it and types the diameter. A part whose size nobody here knows has no
hole until somebody gives it one, rather than a guessed one.

The room is kept as boxes in the case's own frame, seen from the front: ``x`` right and ``y``
down from the middle of the face, ``z`` from the inside of the face towards the lid. The walls
lean out a little towards the lid, about a millimetre, and are taken as upright: the room is
then never overstated.

Pure: a document in, plain data out.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache
from typing import Literal, TypeAlias, get_args

from .geometry import board_size_mm
from .model import (
    BoardId,
    CaseSide,
    ComponentInstance,
    Enclosure,
    Footprint,
    Mm,
    PanelHole,
    PerfDocument,
    SchematicPart,
)
from .phrasebook import GuideLanguage, phrasebook
from .schsymbols import jack_kind
from .system import board_document, board_ids, circuit_parts

SIDES: tuple[CaseSide, ...] = get_args(CaseSide)

FootprintLookup: TypeAlias = Callable[[str], Footprint | None]  # noqa: UP040

CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class Case:
    """A case, in millimetres and with its long side up and down."""

    id: str
    name: str
    #: Outside, at the face that is drilled. The walls lean, so the rim is larger.
    length: Mm
    width: Mm
    rim_length: Mm
    rim_width: Mm
    #: The box without its lid, from the outside of the face to the rim.
    depth: Mm
    #: How thick the drilled face and the walls are.
    face: Mm
    wall: Mm
    #: From the inside of the face to the inside of the lid, in the middle.
    inside_depth: Mm
    #: How far the lid's own rim reaches into the box, along the walls.
    lid_reach: Mm
    #: What a screw post takes of each corner, along the length and the width.
    post_length: Mm = 0.0
    post_width: Mm = 0.0
    #: Whether it is usually held with its long side across.
    wide: bool = False
    source: str = ""


def _hammond(
    number: str, name: str, outside: tuple[Mm, Mm], inside_at_face: tuple[Mm, Mm],
    inside_at_rim: tuple[Mm, Mm], between_posts: tuple[Mm, Mm], depth: Mm, face: Mm,
    inside_depth: Mm, lid_reach: Mm, *, wide: bool = False,
) -> Case:
    """A case from the numbers on Hammond's drawing, each length first. The drawing gives the
    outside at the rim alone; at the face it is the inside there and a wall on each side."""
    wall = (outside[1] - inside_at_rim[1]) / 2
    return Case(
        id=number.lower(), name=name,
        length=round(inside_at_face[0] + 2 * wall, 2), width=round(inside_at_face[1] + 2 * wall, 2),
        rim_length=outside[0], rim_width=outside[1], depth=depth, face=face, wall=round(wall, 3),
        inside_depth=inside_depth, lid_reach=lid_reach,
        post_length=round((inside_at_rim[0] - between_posts[0]) / 2, 2),
        post_width=round((inside_at_rim[1] - between_posts[1]) / 2, 2),
        wide=wide, source=f"Hammond Manufacturing drawing {number}",
    )


#: The die-cast cases a pedal is usually built in, smallest first. 125B is what sellers call
#: a 1590N1; other makers' copies differ from these by a millimetre or two.
CASES: tuple[Case, ...] = (
    _hammond("1590A", "1590A", (92.6, 38.5), (87.8, 33.7), (89.1, 35.0), (76.65, 22.5), 27.0, 1.6, 27.4, 2.0),
    _hammond("1590B", "1590B", (112.4, 60.5), (107.05, 55.45), (107.58, 56.5), (96.1, 44.5), 27.0, 2.0, 27.0, 2.0),
    _hammond("1590N1", "125B (1590N1)", (121.2, 65.5), (115.91, 60.21), (117.7, 62.0), (104.1, 49.0),
             35.8, 1.6, 35.3, 1.5),
    _hammond("1590BB", "1590BB", (119.5, 94.0), (112.66, 87.16), (113.83, 89.5), (103.5, 78.0),
             30.0, 2.25, 29.75, 2.0, wide=True),
)


def case_of(enclosure: Enclosure) -> Case | None:
    """The case an enclosure names, or ``None`` when nobody knows it."""
    if enclosure.case == CUSTOM:
        size = enclosure.size
        if size is None:
            return None
        return Case(
            id=CUSTOM, name="", length=size.length, width=size.width, rim_length=size.length,
            rim_width=size.width, depth=size.depth, face=size.wall, wall=size.wall,
            inside_depth=size.depth - size.wall, lid_reach=0.0,
        )
    return next((case for case in CASES if case.id == enclosure.case), None)


# ---------------------------------------------------------------------------
# What stands in a panel
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PanelShape:
    """The hole a part needs and the room it takes behind it."""

    hole: Mm
    #: Its body seen from outside, about the middle of the hole: left, top, right, bottom.
    body: tuple[Mm, Mm, Mm, Mm]
    #: How far it reaches in from the inside of the panel, its lugs with it.
    depth: Mm
    source: str


#: By what a part is. Its lugs are inside ``depth`` and, where they stand out sideways, in
#: ``body``; a lug that bends out of the way is not.
SHAPES: dict[str, PanelShape] = {
    "pot": PanelShape(7.5, (-8.5, -8.5, 8.5, 13.5), 9.1, "Taiwan Alpha RV16AF-10, 16 mm: M7 bushing, 7.5 mm hole"),
    "footswitch": PanelShape(12.5, (-9.8, -8.5, 9.8, 8.5), 19.9, "Aion FX 3PDT stomp switch: M12 bushing, 12.5 mm hole"),
    "toggle": PanelShape(6.5, (-3.95, -6.5, 3.95, 6.5), 13.9, "NKK M2012SS1W01: 1/4-40 bushing, 6.5 mm hole"),
    "toggle-dpdt": PanelShape(6.5, (-6.35, -6.5, 6.35, 6.5), 13.9, "NKK M2022SS1W01: 1/4-40 bushing, 6.5 mm hole"),
    "jack-6m35": PanelShape(9.2, (-8.25, -8.0, 6.5, 6.6), 22.0, "Lumberg KLB 3: M9 bushing, 9.2 mm hole"),
    "jack-3m5": PanelShape(6.2, (-4.0, -4.0, 4.0, 4.0), 18.2, "Lumberg KLB 4: M6 bushing"),
    "dc-jack": PanelShape(12.8, (-8.0, -8.0, 8.0, 8.0), 16.3, "Lumberg NEB/J 21 C: M12.5 thread, 12.8 mm hole"),
}

#: What stops an LED in its hole is the flange round its foot, so it is let through by its
#: dome's own size and takes little room behind.
_LED_FLANGE: Mm = 0.5
_LED_DEPTH: Mm = 5.0

_NOT_A_TOGGLE = re.compile(r"LIMIT|MICRO|REED|DOOR|FLOAT|WATER|TILT", re.IGNORECASE)
_SMALL_JACK = re.compile(r"3[.,]5\s*MM|MINI", re.IGNORECASE)

AnyPart = ComponentInstance | SchematicPart


def panel_kind(part: AnyPart, footprint: Footprint | None) -> str | None:
    """Which of ``SHAPES`` a part off the board is, "led" for one on it, or ``None``."""
    if footprint is None:
        return None
    if footprint.body.archetype == "led-round":
        return "led"
    if footprint.body.archetype != "flying-leads":
        return None
    symbol, lugs = part.symbol, len(footprint.pins)
    if symbol == "potentiometer":
        return "pot"
    if symbol == "switch" and not _NOT_A_TOGGLE.search(part.value):
        return {9: "footswitch", 6: "toggle-dpdt", 3: "toggle", 2: "toggle"}.get(lugs)
    if symbol == "jack" and "USB" not in part.value.upper():
        return "dc-jack"
    if jack_kind(part.value, "box", [name for _number, name in part.pin_names]) == "audio-jack":
        return "jack-3m5" if _SMALL_JACK.search(part.value) else "jack-6m35"
    return None


def panel_shape(part: AnyPart, footprint: Footprint | None) -> PanelShape | None:
    kind = panel_kind(part, footprint)
    if kind == "led" and footprint is not None:
        size = round(footprint.body.dims.get("diameter", 0.0))
        half = size / 2 + _LED_FLANGE
        return PanelShape(float(size), (-half, -half, half, half), _LED_DEPTH, "") if size else None
    return SHAPES.get(kind) if kind is not None else None


@dataclass(frozen=True, slots=True)
class PanelPart:
    """A part of the build that may stand in the case, and what is known of it."""

    part: AnyPart
    kind: str | None
    shape: PanelShape | None


def _is_inside(part: AnyPart) -> bool:
    """A battery and a motor are on wires too, and are not looked at from outside."""
    return part.symbol in ("battery", "motor")


def panel_parts(doc: PerfDocument, lookup: FootprintLookup) -> tuple[PanelPart, ...]:
    """Every part that may need a hole, in the order of their references: those off the board,
    and the LEDs on it, which are often looked at through the case."""
    found: list[PanelPart] = []
    for part in circuit_parts(doc):
        footprint = lookup(part.footprint_id)
        if footprint is None or footprint.body.archetype not in ("flying-leads", "led-round") or _is_inside(part):
            continue
        found.append(PanelPart(part, panel_kind(part, footprint), panel_shape(part, footprint)))
    return tuple(sorted(found, key=lambda one: _by_reference(one.part.ref)))


def _by_reference(ref: str) -> tuple[str, int, str]:
    told = re.fullmatch(r"(\D*)(\d*)(.*)", ref)
    assert told is not None
    return told[1], int(told[2] or 0), told[3]


# ---------------------------------------------------------------------------
# The room behind a panel
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Room:
    """A box in the case's frame: across, down and in."""

    x0: Mm
    y0: Mm
    z0: Mm
    x1: Mm
    y1: Mm
    z1: Mm

    def meets(self, other: Room, apart: Mm = 0.0) -> bool:
        """Whether the two are nearer than ``apart``: touching is not meeting."""
        slack = apart - 1e-6
        return (
            self.x0 < other.x1 + slack and other.x0 < self.x1 + slack
            and self.y0 < other.y1 + slack and other.y0 < self.y1 + slack
            and self.z0 < other.z1 + slack and other.z0 < self.z1 + slack
        )


def face_size(case: Case, turned: bool) -> tuple[Mm, Mm]:
    """The drilled face as it is held: how far it goes across and down."""
    return (case.length, case.width) if turned else (case.width, case.length)


def panel_size(case: Case, turned: bool, side: CaseSide) -> tuple[Mm, Mm]:
    """How long a side is along the edge it shares with the face, and how far down from it;
    of the face, across and down."""
    across, down = face_size(case, turned)
    if side == "face":
        return across, down
    return (across if side in ("top", "bottom") else down), case.depth


@cache
def inside_of(case: Case, turned: bool) -> Room:
    across, down = face_size(case, turned)
    x, y = across / 2 - case.wall, down / 2 - case.wall
    return Room(-x, -y, 0.0, x, y, case.inside_depth)


@cache
def posts_of(case: Case, turned: bool) -> tuple[Room, ...]:
    """The four corners a lid's screws go into, from the face to the lid."""
    if not case.post_length or not case.post_width:
        return ()
    inside = inside_of(case, turned)
    across, down = (
        (case.post_length, case.post_width) if turned else (case.post_width, case.post_length)
    )
    return tuple(
        Room(x, y, 0.0, x + across, y + down, inside.z1)
        for x in (inside.x0, inside.x1 - across)
        for y in (inside.y0, inside.y1 - down)
    )


def turned_body(shape: PanelShape, turn: int) -> tuple[Mm, Mm, Mm, Mm]:
    """``shape.body`` after ``turn`` quarter turns clockwise, seen from outside."""
    left, top, right, bottom = shape.body
    for _ in range(turn % 4):
        left, top, right, bottom = -bottom, left, -top, right
    return left, top, right, bottom


def room_of(hole: PanelHole, shape: PanelShape, case: Case, turned: bool) -> Room:
    """The room a part in ``hole`` takes inside the case.

    Its body is turned as it is seen on the template, where every side is folded out flat
    round the face: above the face the side's own "down from the face" goes up the page."""
    left, top, right, bottom = turned_body(shape, hole.turn)
    inside = inside_of(case, turned)
    x, y, reach = hole.x, hole.y, shape.depth
    if hole.side == "face":
        return Room(x + left, y + top, 0.0, x + right, y + bottom, reach)
    deep = y - case.face
    if hole.side == "top":
        return Room(x + left, inside.y0, deep - bottom, x + right, inside.y0 + reach, deep - top)
    if hole.side == "bottom":
        return Room(x + left, inside.y1 - reach, deep + top, x + right, inside.y1, deep + bottom)
    if hole.side == "left":
        return Room(inside.x0, x + top, deep - right, inside.x0 + reach, x + bottom, deep - left)
    return Room(inside.x1 - reach, x + top, deep + left, inside.x1, x + bottom, deep + right)


# ---------------------------------------------------------------------------
# The boards inside
# ---------------------------------------------------------------------------

#: What lies under a board against the lid: its wires, the solder and something between it
#: and the metal.
UNDER_BOARD_MM: Mm = 4.0


@dataclass(frozen=True, slots=True)
class BoardRoom:
    """A board of the build: its size, and how much height it needs with its parts on."""

    id: BoardId
    across: Mm
    down: Mm
    height: Mm


def board_rooms(doc: PerfDocument, lookup: FootprintLookup, through: Iterable[str] = ()) -> tuple[BoardRoom, ...]:
    """Every board with a part on it. ``through`` are the parts that stand in a hole of the
    case, an LED on long legs, which are then not in the way above the board."""
    aside = set(through)
    rooms: list[BoardRoom] = []
    for board_id in board_ids(doc):
        seen = board_document(doc, board_id)
        if not seen.components:
            continue
        above, below = 0.0, UNDER_BOARD_MM
        for part in seen.components:
            footprint = lookup(part.footprint_id)
            if footprint is None or part.id in aside or footprint.body.archetype == "flying-leads":
                continue
            if part.side == "bottom":
                below = max(below, footprint.body_height)
            else:
                above = max(above, footprint.body_height)
        across, down = board_size_mm(seen.board)
        rooms.append(BoardRoom(board_id, across, down, below + seen.board.thickness + above))
    return tuple(rooms)


def place_boards(
    boards: Sequence[BoardRoom], case: Case, turned: bool, taken: Sequence[Room]
) -> dict[BoardId, Room] | None:
    """Where each board can lie against the lid, or ``None`` when they do not all fit. The
    boards are in the way of one another too, the largest put first: in the middle, where it
    looks at home, or against a wall when that leaves no room for the others."""
    for middle in (True, False):
        found = _place_boards(boards, case, turned, taken, middle)
        if found is not None:
            return found
    return None


def _place_boards(
    boards: Sequence[BoardRoom], case: Case, turned: bool, taken: Sequence[Room], middle: bool
) -> dict[BoardId, Room] | None:
    inside = inside_of(case, turned)
    filled = [*taken, *posts_of(case, turned)]
    found: dict[BoardId, Room] = {}
    for board in sorted(boards, key=lambda one: -one.across * one.down):
        z0 = inside.z1 - board.height
        room = None
        for across, down in ((board.across, board.down), (board.down, board.across)):
            if z0 < 0 or across > inside.x1 - inside.x0 or down > inside.y1 - inside.y0:
                continue
            # Pushed as far as it goes it touches a wall or another part, so only those
            # places have to be looked at.
            xs = [-across / 2, inside.x0, inside.x1 - across]
            ys = [*([-down / 2] if middle else []), inside.y0, inside.y1 - down]
            for other in filled:
                xs += [other.x1, other.x0 - across]
                ys += [other.y1, other.y0 - down]
            places = (
                Room(x, y, z0, x + across, y + down, inside.z1)
                for y in ys if inside.y0 - 1e-6 <= y <= inside.y1 - down + 1e-6
                for x in xs if inside.x0 - 1e-6 <= x <= inside.x1 - across + 1e-6
            )
            room = next((at for at in places if not any(at.meets(other) for other in filled)), None)
            if room is not None:
                break
        if room is None:
            return None
        found[board.id] = room
        filled.append(room)
    return found


# ---------------------------------------------------------------------------
# What is wrong with a layout
# ---------------------------------------------------------------------------

#: The least metal between two holes, and between a hole and the end of its side.
BETWEEN_HOLES_MM: Mm = 3.0

ProblemKind: TypeAlias = Literal[  # noqa: UP040
    "case", "gone", "edge", "wall", "lid", "holes", "room", "size", "board"
]

#: What each problem says, in the guide's phrasebook.
PROBLEM_WORDS: dict[ProblemKind, str] = {
    "case": "This version does not know the case. Choose one from the list.",
    "gone": "A hole is for a part that is no longer in the circuit.",
    "edge": "{hole} is too close to the edge of its side, or past it.",
    "wall": "{hole} has no room behind it: a wall or a screw post is in the way.",
    "lid": "{hole} reaches further in than the lid lets it.",
    "holes": "{hole} and {other} are too close to each other to drill.",
    "room": "{hole} and {other} need the same room inside.",
    "size": "{hole}: nobody here knows its size. Measure it: only its hole is checked.",
    "board": "The board with its parts does not fit beside what is on the panel.",
}


@dataclass(frozen=True, slots=True)
class PanelProblem:
    kind: ProblemKind
    #: Which of the enclosure's holes it is about.
    holes: tuple[int, ...] = ()
    #: What the first and the second of them are called.
    names: tuple[str, ...] = ()

    def text(self, language: GuideLanguage = "en") -> str:
        say = phrasebook(language)
        return say(PROBLEM_WORDS[self.kind], **dict(zip(("hole", "other"), self.names, strict=False)))


def hole_name(hole: PanelHole, doc: PerfDocument, language: GuideLanguage = "en") -> str:
    """What a hole is called: its part's reference and value, or its own label."""
    part = next((one for one in circuit_parts(doc) if one.id == hole.part), None) if hole.part else None
    if part is not None:
        return f"{part.ref} {part.value}".strip()
    return hole.label or _a_hole(language)


def _a_hole(language: GuideLanguage) -> str:
    say = phrasebook(language)
    return say("A hole")


def _on_the_side(hole: PanelHole, case: Case, turned: bool) -> bool:
    along, down = panel_size(case, turned, hole.side)
    keep = hole.diameter / 2 + BETWEEN_HOLES_MM - 1e-6
    if hole.side == "face":
        return abs(hole.x) <= along / 2 - keep and abs(hole.y) <= down / 2 - keep
    return abs(hole.x) <= along / 2 - keep and keep <= hole.y <= down - keep


def _hole_faults(hole: PanelHole, room: Room | None, case: Case, turned: bool) -> Iterator[ProblemKind]:
    if not _on_the_side(hole, case, turned):
        yield "edge"
        return
    if room is None:
        return
    inside = inside_of(case, turned)
    deepest = inside.z1 - (case.lid_reach if hole.side != "face" else 0.0)
    if room.z1 > deepest + 1e-6:
        yield "lid"
    if (
        room.x0 < inside.x0 - 1e-6 or room.x1 > inside.x1 + 1e-6 or room.y0 < inside.y0 - 1e-6
        or room.y1 > inside.y1 + 1e-6 or room.z0 < -1e-6
        or any(room.meets(post) for post in posts_of(case, turned))
    ):
        yield "wall"


def _too_close(one: PanelHole, other: PanelHole) -> bool:
    return one.side == other.side and math.dist((one.x, one.y), (other.x, other.y)) < (
        (one.diameter + other.diameter) / 2 + BETWEEN_HOLES_MM - 1e-6
    )


@dataclass(frozen=True, slots=True)
class Fit:
    """Whether a build fits its case: what is wrong, and where everything is."""

    problems: tuple[PanelProblem, ...]
    #: The room behind each hole, ``None`` where the part's size is not known.
    rooms: tuple[Room | None, ...] = ()
    boards: Mapping[BoardId, Room] | None = None


def fit(doc: PerfDocument, lookup: FootprintLookup, enclosure: Enclosure | None = None) -> Fit:
    """How the build sits in ``enclosure``, the document's own when none is given."""
    enclosure = enclosure if enclosure is not None else doc.enclosure
    if enclosure is None:
        return Fit(())
    case, turned = case_of(enclosure), enclosure.turned
    if case is None:
        return Fit((PanelProblem("case"),), tuple(None for _ in enclosure.holes))
    parts = {one.part.id: one for one in panel_parts(doc, lookup)}
    known = {one.id for one in circuit_parts(doc)}
    names = [hole_name(hole, doc) for hole in enclosure.holes]
    problems: list[PanelProblem] = []
    rooms: list[Room | None] = []
    for index, hole in enumerate(enclosure.holes):
        one = parts.get(hole.part)
        shape = one.shape if one is not None else None
        room = room_of(hole, shape, case, turned) if shape is not None else None
        rooms.append(room)
        if hole.part and hole.part not in known:
            problems.append(PanelProblem("gone", (index,)))
            continue
        problems += [PanelProblem(kind, (index,), (names[index],)) for kind in _hole_faults(hole, room, case, turned)]
        if hole.part and shape is None:
            problems.append(PanelProblem("size", (index,), (names[index],)))
    for index, hole in enumerate(enclosure.holes):
        for before in range(index):
            pair, called = (before, index), (names[before], names[index])
            first, second = rooms[before], rooms[index]
            if _too_close(enclosure.holes[before], hole):
                problems.append(PanelProblem("holes", pair, called))
            elif first is not None and second is not None and first.meets(second):
                problems.append(PanelProblem("room", pair, called))
    boards = place_boards(
        board_rooms(doc, lookup, (hole.part for hole in enclosure.holes)), case, turned,
        [room for room in rooms if room is not None],
    )
    if boards is None:
        problems.append(PanelProblem("board"))
    return Fit(tuple(problems), tuple(rooms), boards)


# ---------------------------------------------------------------------------
# Laying the holes out
# ---------------------------------------------------------------------------

#: How far apart two parts are put where there is room for it: for the hand on a knob.
_COMFORT_MM: Mm = 3.0
_STEP_MM: Mm = 1.0
_IS_OUTPUT = re.compile(r"\bOUT|OUTPUT|AMP\b|ÇIKI", re.IGNORECASE)

#: Who chooses first: what has the fewest places it can be.
_ORDER = ("footswitch", "dc-jack", "jack-6m35", "jack-3m5", "pot", "toggle-dpdt", "toggle", "led")


@dataclass(frozen=True, slots=True)
class _Wish:
    """Where a part would like to be: the sides it may go on, and the spot on each."""

    side: CaseSide
    x: Mm
    y: Mm


def _wishes(parts: Sequence[PanelPart], case: Case, turned: bool, jacks_at: float) -> list[tuple[PanelPart, list[_Wish]]]:
    """Each part with its wishes, first choice first. A pedal's customs: the footswitch at
    the foot of the face with its light above it, the knobs at the top, the power on the top
    side, the guitar in at the right and out at the left."""
    across, down = face_size(case, turned)
    by_kind: dict[str, list[PanelPart]] = {}
    for one in parts:
        if one.shape is not None and one.kind is not None:
            by_kind.setdefault(one.kind, []).append(one)
    deep = (case.depth + case.face) / 2
    wishes: list[tuple[PanelPart, list[_Wish]]] = []
    feet = by_kind.get("footswitch", [])
    foot_y = down / 2 - 20.0
    knobs = [*by_kind.get("pot", ()), *by_kind.get("toggle-dpdt", ()), *by_kind.get("toggle", ())]
    in_a_row = max(1, int((across - 2 * case.wall + 2.0) // 22.0))
    jacks = sum(kind in by_kind for kind in ("jack-6m35", "jack-3m5"))
    outputs = 0
    for kind in _ORDER:
        group = by_kind.get(kind, [])
        for index, one in enumerate(group):
            spread = across * ((index + 0.5) / len(group) - 0.5)
            if kind == "footswitch":
                wish = [_Wish("face", spread, foot_y)]
            elif kind == "led":
                over = across * ((index + 0.5) / max(len(feet), len(group)) - 0.5)
                wish = [_Wish("face", over, foot_y - 20.0 if feet else -down / 2 + 12.0)]
            elif kind == "dc-jack":
                wish = [_Wish("top", spread, deep), _Wish("right", -down / 4, deep), _Wish("left", -down / 4, deep)]
            elif kind.startswith("jack"):
                out = _IS_OUTPUT.search(f"{one.part.value} {one.part.ref}") is not None or (
                    jacks > 0 and index % 2 == 1 and outputs == 0
                )
                outputs += out
                first: CaseSide = "left" if out else "right"
                second: CaseSide = "right" if out else "left"
                wish = [_Wish(first, down * jacks_at, deep), _Wish(second, down * jacks_at, deep), _Wish("top", spread, deep)]
            else:
                place = knobs.index(one)
                row, column = divmod(place, in_a_row)
                last = len(knobs) - row * in_a_row
                width = min(in_a_row, last)
                wish = [_Wish("face", across * ((column + 0.5) / width - 0.5), -down / 2 + 21.0 + row * 24.0)]
            wishes.append((one, wish))
    return wishes


def _near(wish: _Wish, along: Mm, down: Mm) -> list[tuple[Mm, Mm]]:
    """The spots of a side, the nearest to the wish first, straight lines before slants."""
    top = 0.0 if wish.side != "face" else -down / 2
    x0, y0 = round(wish.x * 2) / 2, round(wish.y * 2) / 2
    xs = [x0 + step * _STEP_MM for step in range(-int(along), int(along) + 1)]
    ys = [y0 + step * _STEP_MM for step in range(-int(down), int(down) + 1)]
    spots = [(x, y) for x in xs if abs(x) < along / 2 for y in ys if top < y < top + down]
    return sorted(spots, key=lambda at: (abs(at[0] - x0) + abs(at[1] - y0), abs(at[0] - x0), at))


def _lay_out(
    parts: Sequence[PanelPart], case: Case, turned: bool, jacks_at: float, apart: Mm,
    around: Sequence[PanelHole] = (), taken: Sequence[Room] = (),
) -> tuple[tuple[PanelHole, ...], list[Room], int]:
    """The holes found room for, the rooms behind them, and how many parts found none.
    ``around`` and ``taken`` are the holes and rooms already there, first in the answer."""
    holes = list(around)
    rooms = list(taken)
    without = 0
    for one, wishes in _wishes(parts, case, turned, jacks_at):
        shape = one.shape
        assert shape is not None
        # A knob's lugs may point any way; what is round or square has one way to stand.
        turns = (0, 2, 1, 3) if len({round(abs(edge), 2) for edge in shape.body}) > 1 else (0,)
        found: tuple[PanelHole, Room] | None = None
        for wish in wishes:
            along, down = panel_size(case, turned, wish.side)
            for x, y in _near(wish, along, down):
                spot = PanelHole(wish.side, x, y, shape.hole, one.part.id)
                if not _on_the_side(spot, case, turned) or any(_too_close(spot, other) for other in holes):
                    continue
                for turn in turns:
                    hole = replace(spot, turn=turn) if turn else spot
                    room = room_of(hole, shape, case, turned)
                    if any(_hole_faults(hole, room, case, turned)) or any(room.meets(other, apart) for other in rooms):
                        continue
                    found = hole, room
                    break
                if found is not None:
                    break
            if found is not None:
                break
        if found is None:
            without += 1
            continue
        holes.append(found[0])
        rooms.append(found[1])
    return tuple(holes), rooms, without


def arrange(
    doc: PerfDocument, lookup: FootprintLookup, case_id: str | None = None, turned: bool | None = None,
    leave_out: Iterable[str] = (),
) -> Enclosure:
    """A case for the build with its holes laid out: the smallest listed one everything fits,
    or ``case_id``. Where nothing fits, the largest with what found room, and ``fit`` says
    what is wrong with it. ``leave_out`` are the ids of the parts that get no hole."""
    out = set(leave_out)
    parts = [one for one in panel_parts(doc, lookup) if one.shape is not None and one.part.id not in out]
    boards = board_rooms(doc, lookup, (one.part.id for one in parts))
    cases = [case for case in CASES if case.id == case_id] if case_id is not None else sorted(
        CASES, key=lambda case: case.length * case.width * case.depth
    )
    if not cases:
        raise KeyError(case_id)
    laid = Enclosure(cases[0].id)
    for case in cases:
        across = case.wide if turned is None else turned
        if case is not cases[-1] and place_boards(boards, case, across, ()) is None:
            continue
        holes, wrong = _best_layout(parts, boards, case, across)
        laid = Enclosure(case.id, turned=across, holes=holes)
        if not wrong:
            break
    return laid


def _best_layout(
    parts: Sequence[PanelPart], boards: Sequence[BoardRoom], case: Case, turned: bool
) -> tuple[tuple[PanelHole, ...], int]:
    """The layout with the least left out, and how much that is: nothing when it is 0."""
    best: tuple[PanelHole, ...] = ()
    least: int | None = None
    for apart in (_COMFORT_MM, 0.5):
        for jacks_at in (-0.1, 0.0, -0.2, 0.1, -0.3):
            holes, rooms, without = _lay_out(parts, case, turned, jacks_at, apart)
            wrong = without * 2 + (place_boards(boards, case, turned, rooms) is None)
            if least is None or wrong < least:
                best, least = holes, wrong
            if not wrong:
                return best, 0
    return best, least or 0


def arrange_in(
    doc: PerfDocument, lookup: FootprintLookup, enclosure: Enclosure, leave_out: Iterable[str] = ()
) -> Enclosure:
    """``enclosure`` with its holes laid out afresh, a listed case or one of its own size.
    A hole of its own, and one for a part whose size nobody knows, stay as they are."""
    case = case_of(enclosure)
    if case is None:
        return enclosure
    out = set(leave_out)
    parts = [one for one in panel_parts(doc, lookup) if one.shape is not None]
    known = {one.part.id for one in parts}
    parts = [one for one in parts if one.part.id not in out]
    boards = board_rooms(doc, lookup, (one.part.id for one in parts))
    holes, _wrong = _best_layout(parts, boards, case, enclosure.turned)
    return replace(enclosure, holes=(*holes, *(hole for hole in enclosure.holes if hole.part not in known)))


#: What a part of no known size is given until somebody measures it.
UNKNOWN_HOLE_MM: Mm = 8.0


def hole_for(doc: PerfDocument, lookup: FootprintLookup, enclosure: Enclosure, part_id: str) -> PanelHole:
    """A hole for one more part where there is room for it, the others left where they are;
    in the middle of the face where there is none, or where its size is not known."""
    one = next(part for part in panel_parts(doc, lookup) if part.part.id == part_id)
    case = case_of(enclosure)
    if one.shape is None or case is None:
        return PanelHole("face", 0.0, 0.0, one.shape.hole if one.shape is not None else UNKNOWN_HOLE_MM, part_id)
    rooms = [room for room in fit(doc, lookup, enclosure).rooms if room is not None]
    for apart in (_COMFORT_MM, 0.5):
        holes, _rooms, without = _lay_out(
            [one], case, enclosure.turned, -0.1, apart, enclosure.holes, rooms)
        if not without:
            return holes[-1]
    return PanelHole("face", 0.0, 0.0, one.shape.hole, part_id)
