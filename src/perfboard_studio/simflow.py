"""Which way the current runs through the copper of a board, and how much of it in each piece.

The simulation takes a net's copper for one node, which is what a node is: it knows what goes
in at every pin and nothing of how it gets from one to the next. Here the copper is taken
apart again -- every hop of a solder trace, every wire, every stretch of a strip between two
used holes -- as a small resistor each, and what the pins draw is sent through them. On a
tree, which most hand-soldered nets are, the split is forced and the resistances do not
matter; round a loop the current divides by them.

A question about a BOARD, asked with the currents of the parts on it, so nothing here runs a
circuit and nothing here is asked for unless somebody is looking.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise

from .connectivity import FootprintLookup
from .geometry import all_pin_holes, hole_key, is_inside_board, unusable_holes
from .model import (
    BoardSide,
    ConductorId,
    ConductorKind,
    HoleCoord,
    PerfDocument,
    contacts_every_path_hole,
)
from .stripboard import board_joins_holes, cut_holes, position_along, segment_of

#: Milliohms to a millimetre, near enough to divide a current between two ways round: solder
#: is about nine times copper's resistivity (``wiregauge``), a strip is thin foil.
_WIRE = 0.08
_MILLIOHMS_PER_MM: dict[ConductorKind, float] = {
    "solder-trace": 0.5,
    "solder-trace-wired": 0.08,
}
_STRIP = 0.25
#: Between two pins a part joins inside itself: a module's two grounds.
_BOND = 5.0

type Pin = tuple[str, str]


@dataclass(frozen=True, slots=True)
class Run:
    """A piece of copper with one current in it, from ``path[0]`` to ``path[-1]``."""

    path: tuple[HoleCoord, ...]
    side: BoardSide
    #: The conductor it is part of; None for the board's own strip.
    conductor_id: ConductorId | None
    kind: ConductorKind | None
    #: How far along that conductor it begins, in holes, so that what is drawn moving along
    #: a trace does not start again at every pad.
    begins: float


class Flow:
    """Lines taken apart into small resistors, and what runs in each of them. What the lines
    are is a subclass's: a board's copper here, a drawing's in ``sheetflow``."""

    def __init__(self) -> None:
        #: Pin -> the vertex it is on.
        self._at: dict[Pin, int] = {}
        self._ends: list[tuple[int, int, float]] = []
        self._plan: list[tuple[int, float, tuple[tuple[int, float], ...]]] = []
        self._count = 0

    def _work_out(
        self,
        links: Iterable[tuple[int, int, float]],
        bonds: Iterable[tuple[Pin, Pin]],
        returns: Sequence[Pin],
    ) -> None:
        """Once ``_ends``, ``_at`` and ``_count`` are there. ``links`` join vertices by
        something that is not drawn, in siemens."""
        joined = [(a, b, 1 / ohms) for a, b, ohms in self._ends]
        joined += links
        joined += [
            (self._at[a], self._at[b], 1 / _BOND)
            for a, b in bonds if a in self._at and b in self._at
        ]
        self._order(joined, [self._at[pin] for pin in returns if pin in self._at])

    def _order(self, links: Iterable[tuple[int, int, float]], returns: Sequence[int]) -> None:
        """Work the elimination out once. Each vertex is taken out in turn, the fewest-joined
        first, and what it joined is joined to each other instead (a star made a mesh); one
        vertex of every net is left over, and is where the net's odd current goes."""
        near: list[dict[int, float]] = [{} for _ in range(self._count)]
        for a, b, siemens in links:
            if a != b:
                near[a][b] = near[a].get(b, 0.0) + siemens
                near[b][a] = near[b].get(a, 0.0) + siemens
        kept: set[int] = set()
        seen: set[int] = set()
        for first in [*returns, *self._at.values(), *range(self._count)]:
            if first in seen:
                continue
            kept.add(first)
            reach = [first]
            seen.add(first)
            while reach:
                for other in near[reach.pop()]:
                    if other not in seen:
                        seen.add(other)
                        reach.append(other)
        left = set(range(self._count)) - kept
        while left:
            pivot = min(left, key=lambda n: (len(near[n]), n))
            left.discard(pivot)
            star = tuple(near[pivot].items())
            total = sum(siemens for _, siemens in star)
            self._plan.append((pivot, total, star))
            for k, (a, to_a) in enumerate(star):
                del near[a][pivot]
                for b, to_b in star[k + 1:]:
                    through = to_a * to_b / total
                    near[a][b] = near[a].get(b, 0.0) + through
                    near[b][a] = near[b].get(a, 0.0) + through

    def amps(self, drawn: Mapping[Pin, float]) -> list[float]:
        """What runs through each of ``runs``, for what each part draws out of the copper at
        each of its pins: positive from the run's first hole to its last."""
        into = [0.0] * self._count
        for pin, amps in drawn.items():
            at = self._at.get(pin)
            if at is not None:
                into[at] -= amps
        for pivot, total, star in self._plan:
            share = into[pivot] / total
            for other, siemens in star:
                into[other] += share * siemens
        volts = [0.0] * self._count
        for pivot, total, star in reversed(self._plan):
            volts[pivot] = (into[pivot] + sum(g * volts[n] for n, g in star)) / total
        return [(volts[a] - volts[b]) / ohms for a, b, ohms in self._ends]


class CopperFlow(Flow):
    """A board's copper, taken apart once; ``amps`` is then cheap enough to ask every frame."""

    def __init__(
        self,
        board: PerfDocument,
        lookup: FootprintLookup,
        bonds: Iterable[tuple[Pin, Pin]] = (),
        returns: Sequence[Pin] = (),
    ) -> None:
        """``bonds`` are the pins each part joins inside itself. ``returns`` are the pins that
        may carry what the others do not account for, the likeliest first: where power comes
        in, or where a cable leaves for another board."""
        super().__init__()
        self.runs: tuple[Run, ...] = ()
        self._take_apart(board, lookup)
        self._work_out((), bonds, returns)

    def _take_apart(self, doc: PerfDocument, lookup: FootprintLookup) -> None:
        vertices: dict[tuple[str, str], int] = {}
        pinned: set[str] = set()
        pins: list[tuple[Pin, HoleCoord]] = []
        for component in doc.components:
            footprint = lookup(component.footprint_id)
            if footprint is not None:
                for pin, hole in all_pin_holes(component, footprint):
                    pins.append(((component.ref, pin.number), hole))
                    pinned.add(hole_key(hole))
        bare = unusable_holes(doc) | cut_holes(doc)
        holes: dict[int, HoleCoord] = {}

        def vertex(hole: HoleCoord, side: BoardSide) -> int:
            # A hole's two pads are one piece where a pin or its plating joins them, by
            # ``connectivity``'s rules a and a'.
            key = hole_key(hole)
            joined = key in pinned or (key not in bare and is_inside_board(hole, doc.board))
            at = vertices.setdefault((key, "" if joined else side), len(vertices))
            holes[at] = hole
            return at

        for name, hole in pins:
            self._at[name] = vertex(hole, "bottom")
        runs: list[Run] = []

        def lay(path: tuple[HoleCoord, ...], side: BoardSide, per_mm: float, begins: float,
                conductor: ConductorId | None, kind: ConductorKind | None) -> float:
            length = sum(math.hypot(b.col - a.col, b.row - a.row) for a, b in pairwise(path))
            a, b = vertex(path[0], side), vertex(path[-1], side)
            if a != b:
                runs.append(Run(path, side, conductor, kind, begins))
                self._ends.append((a, b, max(length * doc.board.pitch * per_mm, 1e-3)))
            return begins + length

        for conductor in doc.conductors:
            per_mm = _MILLIOHMS_PER_MM.get(conductor.kind, _WIRE)
            path = tuple(conductor.path)
            if len(path) < 2:
                continue
            if contacts_every_path_hole(conductor):
                gone = 0.0
                for hop in pairwise(path):
                    gone = lay(hop, conductor.side, per_mm, gone, conductor.id, conductor.kind)
            else:
                lay(path, conductor.side, per_mm, 0.0, conductor.id, conductor.kind)
        if board_joins_holes(doc.board):
            along: dict[tuple[int, int], dict[str, HoleCoord]] = {}
            for hole in list(holes.values()):
                segment = segment_of(doc, hole)
                if segment is not None:
                    along.setdefault(segment, {})[hole_key(hole)] = hole
            for used in along.values():
                row = sorted(
                    used.values(), key=lambda h: (position_along(doc.board, h), h.col, h.row)
                )
                for hop in pairwise(row):
                    lay(hop, "bottom", _STRIP, 0.0, None, None)
        self.runs = tuple(runs)
        self._count = len(vertices)


__all__ = ["CopperFlow", "Flow", "Pin", "Run"]
