"""Which way the current runs along the wires of a SCHEMATIC, as ``simflow`` says it of copper.

A circuit run as it is drawn does not go by any board, and often there is no board yet. Its
sheet is what there is to show, so the sheet's lines are taken apart the same way: every
stretch between two places where lines or pins meet is a small resistor, by its length.

A net is often drawn in pieces -- ground is a symbol at every pin that reaches it -- and the
pieces are one node all the same. They are joined here at a point nobody draws, so what goes
in at one ground symbol comes out at another.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise

from .model import Net, NetId, Point2
from .schematic import SchematicDrawing
from .simflow import Flow, Pin

#: Ohms to a millimetre of drawn line. Only the shares between two ways round depend on it.
_LINE = 1e-3
#: Between a piece of a net and the point its pieces meet in.
_MEETING = 1e-3

type _Spot = tuple[NetId, int, int]


@dataclass(frozen=True, slots=True)
class SheetRun:
    """A stretch of a drawn line with one current in it, from ``path[0]`` to ``path[-1]``."""

    path: tuple[Point2, Point2]
    net_id: NetId
    #: How far along its line it begins, in millimetres.
    begins: float


def _spot(net_id: NetId, at: Point2) -> _Spot:
    return net_id, round(at.x * 100), round(at.y * 100)


def _cut(path: Sequence[Point2], places: Iterable[Point2]) -> list[tuple[Point2, Point2]]:
    """``path`` in straight stretches, cut at its corners and wherever one of ``places`` lies
    on it."""
    places = list(places)
    stretches: list[tuple[Point2, Point2]] = []
    for a, b in pairwise(path):
        length = math.hypot(b.x - a.x, b.y - a.y)
        if length < 0.005:
            continue
        dx, dy = (b.x - a.x) / length, (b.y - a.y) / length
        on = sorted({
            round(along, 3) for at in places
            if abs((at.x - a.x) * dy - (at.y - a.y) * dx) < 0.01
            and 0.005 < (along := (at.x - a.x) * dx + (at.y - a.y) * dy) < length - 0.005
        })
        stretches += pairwise([a, *(Point2(a.x + dx * k, a.y + dy * k) for k in on), b])
    return stretches


class SheetFlow(Flow):
    """A sheet's lines, taken apart once; ``amps`` is then cheap enough to ask every frame."""

    def __init__(
        self,
        drawing: SchematicDrawing,
        nets: Iterable[Net],
        bonds: Iterable[tuple[Pin, Pin]] = (),
        returns: Sequence[Pin] = (),
    ) -> None:
        super().__init__()
        lines: dict[NetId, list[tuple[Point2, ...]]] = {}
        #: Where a net leaves for its other pieces.
        leaves: dict[NetId, list[Point2]] = {}
        for wire in drawing.wires:
            lines.setdefault(wire.net_id, []).append(tuple(wire.path))
        for rail in drawing.rails:
            leaves.setdefault(rail.net_id, []).append(rail.at)
            if len(rail.path) > 1:
                lines.setdefault(rail.net_id, []).append(tuple(rail.path))
        at_pin = {
            (symbol.ref, pin.number): Point2(symbol.at.x + pin.at.x, symbol.at.y + pin.at.y)
            for symbol in drawing.symbols for pin in symbol.pins
        }
        vertices: dict[_Spot | NetId, int] = {}

        def vertex(key: _Spot | NetId) -> int:
            return vertices.setdefault(key, len(vertices))

        runs: list[SheetRun] = []
        meeting: list[tuple[int, int, float]] = []
        for net in nets:
            pins = {(node.component_ref, node.pin): at_pin.get((node.component_ref, node.pin))
                    for node in net.nodes}
            paths = [path for path in lines.get(net.id, []) if len(path) > 1]
            places = [*(at for at in pins.values() if at is not None), *leaves.get(net.id, []),
                      *(corner for path in paths for corner in path)]
            #: Two wires drawn along one line are one line, with all the current in it.
            drawn: set[frozenset[int]] = set()
            near: dict[int, set[int]] = {}
            for path in paths:
                gone = 0.0
                for start, end in _cut(path, places):
                    length = math.hypot(end.x - start.x, end.y - start.y)
                    a, b = vertex(_spot(net.id, start)), vertex(_spot(net.id, end))
                    if a != b and frozenset((a, b)) not in drawn:
                        drawn.add(frozenset((a, b)))
                        runs.append(SheetRun((start, end), net.id, gone))
                        self._ends.append((a, b, length * _LINE))
                        near.setdefault(a, set()).add(b)
                        near.setdefault(b, set()).add(a)
                    gone += length
            hub = vertex(net.id)
            for pin, at in pins.items():
                here = None if at is None else vertices.get(_spot(net.id, at))
                self._at[pin] = hub if here is None else here
            # Each piece to the meeting point: at its symbols, or where it has none, anywhere.
            left = set(near)
            out = {
                here for at in leaves.get(net.id, [])
                if (here := vertices.get(_spot(net.id, at))) is not None
            }
            while left:
                reach, piece = [left.pop()], set[int]()
                while reach:
                    here = reach.pop()
                    piece.add(here)
                    fresh = near[here] & left
                    left -= fresh
                    reach += fresh
                for here in sorted(piece & out) or [min(piece)]:
                    meeting.append((here, hub, 1 / _MEETING))
        self.runs = tuple(runs)
        self._count = len(vertices)
        self._work_out(meeting, bonds, returns)


__all__ = ["SheetFlow", "SheetRun"]
