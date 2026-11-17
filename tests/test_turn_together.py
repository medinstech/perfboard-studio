"""Several parts turned AS ONE PIECE (``commands.turned_together``): R over a selection
turns the block, keeping each part where it is relative to the others, rather than turning
each part about its own pin 1.

What is pinned: every pin of the group lands where a quarter turn of the whole group puts
it; a turn and its opposite cancel, and four turns come back; a group turned off the edge
is slid back on in one piece; one larger than the board turned is refused; and it is one
``component.moveMany``, so one undo step that a locked part refuses whole.
"""

from __future__ import annotations

import dataclasses
import pathlib

import pytest

from perfboard_studio import persist
from perfboard_studio.command import CommandBus, CommandContext, CommandError, create_id_generator
from perfboard_studio.commands import (
    UpdateComponentPayload,
    create_standard_registry,
    turned_together,
)
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.model import HoleCoord, PerfDocument

GOLDEN = pathlib.Path(__file__).resolve().parent.parent / "tools" / "diffcheck" / "golden" / "dense.perf"
LOOKUP = footprint_lookup()


def _bus(document: PerfDocument | None = None) -> CommandBus:
    if document is None:
        document = persist.deserialize_document(GOLDEN.read_text(encoding="utf-8")).document
    return CommandBus(document, create_standard_registry(), CommandContext(next_id=create_id_generator()))


def _group(document: PerfDocument, count: int) -> list[str]:
    ids = [
        c.id for c in document.components if not c.locked and LOOKUP(c.footprint_id) is not None
    ][:count]
    assert len(ids) == count
    return ids


def _pins(document: PerfDocument, ids: list[str]) -> dict[tuple[str, str], HoleCoord]:
    pins: dict[tuple[str, str], HoleCoord] = {}
    for c in document.components:
        if c.id in ids:
            footprint = LOOKUP(c.footprint_id)
            assert footprint is not None
            for pin, hole in all_pin_holes(c, footprint):
                pins[(c.id, pin.number)] = hole
    return pins


def _turn(bus: CommandBus, ids: list[str], delta: int) -> None:
    result = bus.dispatch("component.moveMany", turned_together(bus.document, ids, delta, LOOKUP))  # type: ignore[arg-type]
    assert result.ok, result


@pytest.mark.parametrize("delta", [90, -90])
def test_the_group_keeps_its_shape(delta: int) -> None:
    """Every pin moves by the same quarter turn: the offset between any two pins is the
    old offset turned, clockwise being (x, y) -> (-y, x) on a y-down board."""
    bus = _bus()
    ids = _group(bus.document, 4)
    before = _pins(bus.document, ids)
    _turn(bus, ids, delta)
    after = _pins(bus.document, ids)
    assert after.keys() == before.keys()
    first = next(iter(before))
    for key in before:
        dx = before[key].col - before[first].col
        dy = before[key].row - before[first].row
        expected = (-dy, dx) if delta == 90 else (dy, -dx)
        assert (after[key].col - after[first].col, after[key].row - after[first].row) == expected


def _in_open_board() -> PerfDocument:
    """The fixture moved into the middle of a board with room all round, so no turn is
    slid back on: one that is cannot come back by the opposite turn, only by undo."""
    document = _bus().document
    board = dataclasses.replace(document.board, cols=document.board.cols + 40, rows=document.board.rows + 40)
    parts = tuple(
        dataclasses.replace(c, anchor=HoleCoord(c.anchor.col + 20, c.anchor.row + 20))
        for c in document.components
    )
    return dataclasses.replace(document, board=board, components=parts)


def test_a_turn_and_its_opposite_cancel_and_four_come_back() -> None:
    for count in (2, 3, 5):
        bus = _bus(_in_open_board())
        ids = _group(bus.document, count)
        start = bus.document.components
        _turn(bus, ids, 90)
        _turn(bus, ids, -90)
        assert bus.document.components == start
        for _ in range(4):
            _turn(bus, ids, 90)
        assert bus.document.components == start
        for _ in range(4):
            _turn(bus, ids, -90)
        assert bus.document.components == start


def test_each_part_turns_with_the_group() -> None:
    bus = _bus()
    ids = _group(bus.document, 3)
    rotations = {c.id: c.rotation for c in bus.document.components if c.id in ids}
    _turn(bus, ids, 90)
    assert {c.id: c.rotation for c in bus.document.components if c.id in ids} == {
        i: (r + 90) % 360 for i, r in rotations.items()
    }


def test_it_is_one_undo_step_and_a_locked_part_refuses_all_of_it() -> None:
    bus = _bus()
    ids = _group(bus.document, 3)
    before = bus.document
    _turn(bus, ids, 90)
    assert bus.history()[-1] == "Turn 3 parts together"
    bus.undo()
    assert bus.document == before

    assert bus.dispatch("component.update", UpdateComponentPayload(id=ids[1], locked=True)).ok
    locked = bus.document
    result = bus.dispatch("component.moveMany", turned_together(locked, ids, 90, LOOKUP))
    assert not result.ok
    assert bus.document == locked


def test_a_group_turned_off_the_edge_is_slid_back_on_whole() -> None:
    """A wide, flat group along the top edge would turn half off the board."""
    bus = _bus()
    ids = _group(bus.document, 2)
    board = bus.document.board
    # Two parts in the top row, far apart: the turned group is tall where it was wide.
    parts = tuple(
        dataclasses.replace(c, anchor=HoleCoord(2 if c.id == ids[0] else board.rows - 4, 0), rotation=0)
        if c.id in ids
        else c
        for c in bus.document.components
    )
    bus = _bus(dataclasses.replace(bus.document, components=parts))
    before = _pins(bus.document, ids)
    _turn(bus, ids, 90)
    after = _pins(bus.document, ids)
    assert all(0 <= h.col < board.cols and 0 <= h.row < board.rows for h in after.values())
    first = next(iter(before))
    for key in before:
        dx, dy = before[key].col - before[first].col, before[key].row - before[first].row
        assert (after[key].col - after[first].col, after[key].row - after[first].row) == (-dy, dx)


def test_a_group_too_big_for_the_board_turned_is_refused() -> None:
    bus = _bus()
    ids = _group(bus.document, 2)
    board = bus.document.board
    wide = dataclasses.replace(bus.document.board, rows=max(4, board.cols // 4))
    parts = tuple(
        dataclasses.replace(c, anchor=HoleCoord(0 if c.id == ids[0] else board.cols - 4, 0), rotation=0)
        if c.id in ids
        else c
        for c in bus.document.components
    )
    document = dataclasses.replace(bus.document, board=wide, components=parts)
    with pytest.raises(CommandError, match="would not fit"):
        turned_together(document, ids, 90, LOOKUP)
