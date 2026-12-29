"""Stripboard: the board that arrives with its copper already joined up.

A pad-per-hole board is a grid of isolated islands and every connection is something you
ADD. Stripboard (Veroboard) is the opposite: whole rows of holes are already one strip of
copper, so the connections are already there and the design problem is deciding **where
to break them**. Everything else in this project is about adding copper; this module is
about copper that is subtracted.

THE PHYSICAL MODEL, and the one decision everything here rests on:

  **A cut destroys the copper AT a hole.** On a real board a track is broken with a spot
  face cutter or a drill bit twisted by hand in a hole, which takes the pad with it. So a
  cut is addressed by the hole it is made in (``TrackCut.at``), that hole has no copper
  afterwards, and the strip it was part of becomes two strips -- one either side.

  The alternative model, a cut BETWEEN two holes, describes a knife scored across the
  track. It is a real technique and it is not the one people use, because it is much
  harder to do reliably at 2.54 mm and much harder to inspect. Modelling it would also
  give a cut an ambiguous address, and every message in this application is addressed.

  A pin in a cut hole is therefore soldered to nothing -- which is a physical
  impossibility DRC reports, exactly as it reports a pin in a mounting bore.

  A SCREW HOLE CUTS A TRACK TOO, when its bore is wider than the track and takes all of it:
  an M3 hole on a strip leaves two strips, and nobody made a cut there. A bore that only
  nicks the track leaves it whole. Unlike a cut, a bore need not be on a hole
  (``MountingHole.offset_x_mm``), and it may take several with it.

WHAT A SEGMENT IS. One run of copper: the holes of one strip between two cuts, or between
a cut and the edge of the board. Two pins on the same segment are connected, and the
board did it, not the user. That is the whole of stripboard connectivity, and
``connectivity.py`` is where it is applied.

WHICH WAY THE STRIPS RUN is ``board.strip_axis``, and ``None`` means horizontal: the
stock is sold with the strips along the long side, and a board that declares nothing has
to behave like the board people actually buy rather than raising.

A BREADBOARD IS ASKED HERE TOO. Its clips are segments nobody can cut, so
:func:`segment_of` answers for it from ``breadboard.clip_of`` and :func:`cut_between`
never offers a cut on it -- which is how ``connectivity``, ``striproute`` and the placer,
all written against segments, take a breadboard without a line about plastic.

Pure and deterministic, like everything above ``ui/``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from .breadboard import clip_holes, clip_of, has_breadboard_pattern, is_solderable_breadboard
from .geometry import hole_key, is_inside_board, mounting_hole_centre_mm, pad_extent_mm
from .model import Board, HoleCoord, MountingHole, PerfDocument, TrackCut


@dataclass(frozen=True, slots=True)
class StripSegment:
    """One unbroken run of the board's own copper.

    ``index`` is the strip (the row for horizontal strips, the column for vertical ones)
    and ``ordinal`` counts segments along it from the top-left, so the pair identifies a
    segment without holding its holes -- which is what connectivity compares.
    """

    index: int
    ordinal: int
    holes: tuple[HoleCoord, ...]

    @property
    def id(self) -> tuple[int, int]:
        return (self.index, self.ordinal)

    @property
    def is_empty(self) -> bool:
        return not self.holes


#: How far apart along one strip two pins of different nets have to sit before the board
#: can be separated at all, in holes.
#:
#: It is 2 because a cut destroys the copper AT a hole: to break the track between two
#: pins there has to BE a hole between them to put the drill in. Two pins in neighbouring
#: holes are joined by the board and no amount of routing changes that -- the fix is to
#: move a part, which is why ``placer.py`` reads this number as well as ``cut_between``
#: below. One fact, two consumers: an optimiser that packs parts into an arrangement its
#: own planner then refuses to wire is worse than no optimiser.
MIN_SEPARABLE_GAP = 2


def is_stripboard(board: Board) -> bool:
    return board.type == "stripboard"


def board_joins_holes(board: Board) -> bool:
    """Whether the board itself joins holes before anything is fitted: stripboard's strips
    and a breadboard's clips. On every other board each hole is an island."""
    return is_stripboard(board) or has_breadboard_pattern(board)


def strip_axis(board: Board) -> Literal["horizontal", "vertical"]:
    """Which way the strips run. ``None`` is horizontal -- see the module docstring."""
    return board.strip_axis or "horizontal"


def cut_holes(doc: PerfDocument) -> frozenset[str]:
    """Holes whose copper has been drilled away, as ``geometry.hole_key`` strings.

    Empty on any board that is not stripboard, so a caller does not have to ask first: a
    pad-per-hole board with a stray cut in its file (hand-edited, or converted from a
    stripboard) has no tracks for a cut to mean anything to.
    """
    if not is_stripboard(doc.board):
        return frozenset()
    return frozenset(hole_key(cut.at) for cut in doc.cuts if is_inside_board(cut.at, doc.board))


def strip_index(board: Board, hole: HoleCoord) -> int:
    """Which strip a hole is on: its row for horizontal strips, its column for vertical."""
    return hole.row if strip_axis(board) == "horizontal" else hole.col


def position_along(board: Board, hole: HoleCoord) -> int:
    """How far along its own strip a hole sits: its column for horizontal strips, its row
    for vertical ones. The other half of ``strip_index``, and what orders the pins on a
    strip when the planner walks them looking for two nets sharing one."""
    return hole.col if strip_axis(board) == "horizontal" else hole.row


def _strip_length(board: Board) -> int:
    return board.cols if strip_axis(board) == "horizontal" else board.rows


def _strip_count(board: Board) -> int:
    return board.rows if strip_axis(board) == "horizontal" else board.cols


def _hole_at(board: Board, index: int, position: int) -> HoleCoord:
    if strip_axis(board) == "horizontal":
        return HoleCoord(position, index)
    return HoleCoord(index, position)


@dataclass(frozen=True, slots=True)
class _Bored:
    """A line of copper that a mounting bore has gone right through, in holes along it."""

    at: float
    #: How far to either side of that the bore reaches: a hole nearer than this has no copper.
    reach: float


@lru_cache(maxsize=64)
def _bored(
    board: Board, mounts: tuple[MountingHole, ...], axis: Literal["horizontal", "vertical"]
) -> dict[int, tuple[_Bored, ...]]:
    """Where bores part the lines of copper running along ``axis``, by row (or column), in
    order along each. A line is as wide as the pads on it, which is what both views draw."""
    across_x = axis == "vertical"
    half_width = pad_extent_mm(board)[0 if across_x else 1] / 2
    lines = board.cols if across_x else board.rows
    found: dict[int, list[_Bored]] = {}
    for mount in mounts:
        centre = mounting_hole_centre_mm(mount, board)
        across, along = (centre.x, centre.y) if across_x else (centre.y, centre.x)
        radius = mount.diameter / 2
        for line in range(lines):
            if abs(line * board.pitch - across) + half_width <= radius + 1e-9:
                found.setdefault(line, []).append(_Bored(along / board.pitch, radius / board.pitch))
    return {line: tuple(sorted(bores, key=lambda bore: bore.at)) for line, bores in found.items()}


def _piece(bores: tuple[_Bored, ...], position: int) -> int | None:
    """Which piece of a bored line a hole is on, counted from its start; None in a bore."""
    if any(abs(position - bore.at) < bore.reach for bore in bores):
        return None
    return sum(bore.at < position for bore in bores)


#: What a further piece of one bored clip adds to its id, to stay clear of every clip's own.
_NEXT_PIECE = 1000


def _clip_piece(doc: PerfDocument, hole: HoleCoord) -> tuple[int, int] | None:
    """The clip a hole is over on a board of a breadboard's pattern, and which piece of it
    where a bore has parted the copper of one that is soldered."""
    clip = clip_of(doc.board, hole)
    if clip is None or not doc.mounting_holes or not is_solderable_breadboard(doc.board):
        return clip
    rail = clip[1] == -1
    line, position = (hole.row, hole.col) if rail else (hole.col, hole.row)
    bores = _bored(doc.board, doc.mounting_holes, "horizontal" if rail else "vertical").get(line)
    if not bores:
        return clip
    if not rail:
        # A column is two clips, and a bore in one of them is not on the way in the other.
        first = min(other.row for other in clip_holes(doc.board, hole))
        bores = tuple(bore for bore in bores if bore.at + bore.reach > first)
    piece = _piece(bores, position)
    return None if piece is None else (clip[0], clip[1] + piece * _NEXT_PIECE)


def segment_of(doc: PerfDocument, hole: HoleCoord) -> tuple[int, int] | None:
    """The segment a hole belongs to, or None if it belongs to none.

    None means one of three things and they are all "this hole is not joined to anything
    by the board": the board is not stripboard, the hole is off it, or the copper there
    has been cut away -- by a cut, or by a screw hole.

    The ordinal is the number of those before this hole along its own strip, which makes
    it stable under adding a cut somewhere else on the board -- and cheap, since it never
    walks the strip.

    On a breadboard it is the clip under the hole, and None where there is no hole.
    """
    if has_breadboard_pattern(doc.board):
        return _clip_piece(doc, hole)
    if not is_stripboard(doc.board) or not is_inside_board(hole, doc.board):
        return None
    index = strip_index(doc.board, hole)
    ordinal = _parted(doc, index)(position_along(doc.board, hole))
    return None if ordinal is None else (index, ordinal)


@lru_cache(maxsize=64)
def _cuts_along(board: Board, cuts: tuple[TrackCut, ...]) -> dict[int, tuple[int, ...]]:
    """How far along each strip it is cut, in order."""
    found: dict[int, set[int]] = {}
    for cut in cuts:
        if is_inside_board(cut.at, board):
            found.setdefault(strip_index(board, cut.at), set()).add(position_along(board, cut.at))
    return {index: tuple(sorted(places)) for index, places in found.items()}


def _parted(doc: PerfDocument, index: int) -> Callable[[int], int | None]:
    """What tells a hole's position along a strip its piece of it: how many cuts and bores
    are before it, or None in one."""
    cuts = _cuts_along(doc.board, doc.cuts).get(index, ())
    bores = (
        _bored(doc.board, doc.mounting_holes, strip_axis(doc.board)).get(index, ())
        if doc.mounting_holes
        else ()
    )

    def ordinal(position: int) -> int | None:
        piece = _piece(bores, position) if bores else 0
        if piece is None or position in cuts:
            return None
        return piece + sum(cut < position for cut in cuts)

    return ordinal


def segments(doc: PerfDocument) -> tuple[StripSegment, ...]:
    """Every run of copper on the board, in reading order.

    For rendering and for the build guide. Connectivity does not use this -- it asks
    ``segment_of`` about the holes that actually carry something, because a 30 x 20 board
    has 600 holes and only a few dozen of them are soldered into.

    Empty on a solderless breadboard, whose clips are under the plastic and drawn as its
    print. On a SOLDERABLE one the clips are copper you can see, so each is a run: a column's
    five holes, or a whole rail. ``index`` and ``ordinal`` are the clip's own id there
    (``breadboard.clip_of``), which is unique on the board as a segment id has to be.
    """
    if is_solderable_breadboard(doc.board):
        runs: dict[tuple[int, int], list[HoleCoord]] = {}
        for col in range(doc.board.cols):
            for row in range(doc.board.rows):
                clip = _clip_piece(doc, HoleCoord(col, row))
                if clip is not None:
                    runs.setdefault(clip, []).append(HoleCoord(col, row))
        return tuple(
            StripSegment(index, ordinal, tuple(sorted(holes, key=lambda h: (h.row, h.col))))
            for (index, ordinal), holes in sorted(runs.items())
        )
    if not is_stripboard(doc.board):
        return ()

    out: list[StripSegment] = []
    for index in range(_strip_count(doc.board)):
        ordinal_at = _parted(doc, index)
        runs_of: dict[int, list[HoleCoord]] = {}
        for position in range(_strip_length(doc.board)):
            ordinal = ordinal_at(position)
            if ordinal is not None:
                runs_of.setdefault(ordinal, []).append(_hole_at(doc.board, index, position))
        out.extend(StripSegment(index, ordinal, tuple(run)) for ordinal, run in runs_of.items())
    return tuple(out)


def segment_holes(doc: PerfDocument, hole: HoleCoord) -> tuple[HoleCoord, ...]:
    """Every hole joined to this one by the board's own copper, including itself.

    Empty when the hole is cut, off the board, or the board has no strips.
    """
    id_ = segment_of(doc, hole)
    if id_ is None:
        return ()
    if has_breadboard_pattern(doc.board):
        return tuple(h for h in clip_holes(doc.board, hole) if segment_of(doc, h) == id_)
    board = doc.board
    index = strip_index(board, hole)
    ordinal_at = _parted(doc, index)
    return tuple(
        _hole_at(board, index, position)
        for position in range(_strip_length(board))
        if ordinal_at(position) == id_[1]
    )


def joined_by_board(doc: PerfDocument, a: HoleCoord, b: HoleCoord) -> bool:
    """Whether the BOARD joins these two holes, before anything was soldered."""
    id_a = segment_of(doc, a)
    return id_a is not None and id_a == segment_of(doc, b)


def cut_between(
    doc: PerfDocument,
    a: HoleCoord,
    b: HoleCoord,
    occupied: frozenset[str] = frozenset(),
) -> HoleCoord | None:
    """A free hole on the strip between two holes, to break the copper joining them.

    The answer to "these two pins are on the same track and belong to different nets".
    Returns None when they are not on one segment (nothing to cut), or when every hole
    between them is occupied -- which is a real dead end on stripboard and the reason
    placement matters more here than on a pad-per-hole board.

    ``occupied`` is hole keys a drill may not go through, which the caller has already:
    ``occupancy.build_occupancy(...).occupied_holes()`` is the usual source. Passing
    nothing means "the board is empty", which is true of a board with nothing on it and
    the caller's problem otherwise -- this module deliberately knows nothing about
    footprints.

    The hole nearest the MIDDLE is preferred: a cut hard against a pin is the one most
    likely to lift the neighbouring pad when it is drilled, and the middle of the run is
    also where a later part is least likely to want to sit.
    """
    if not is_stripboard(doc.board) or not joined_by_board(doc, a, b) or a == b:
        return None  # Nothing to cut, or -- on a breadboard -- nothing that CAN be cut.

    board = doc.board
    index = strip_index(board, a)
    lo, hi = sorted((position_along(board, a), position_along(board, b)))
    if hi - lo < MIN_SEPARABLE_GAP:
        return None  # Adjacent pins: there is no hole between them to drill out.

    middle = (lo + hi) / 2
    candidates = [
        _hole_at(board, index, position)
        for position in range(lo + 1, hi)
        if hole_key(_hole_at(board, index, position)) not in occupied
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda h: (abs(position_along(board, h) - middle), position_along(board, h)))
