"""Tests for 2D board group operations: mirroring several parts as one piece
(``commands.mirrored_together``) and aligning/distributing parts on the hole grid
(``commands.aligned_on_board``).
"""

from __future__ import annotations

import dataclasses
import os
import pathlib

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from perfboard_studio import persist
from perfboard_studio.command import CommandBus, CommandContext, CommandError, create_id_generator
from perfboard_studio.commands import (
    UpdateComponentPayload,
    aligned_on_board,
    create_standard_registry,
    mirrored_together,
)
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.model import HoleCoord, PerfDocument, Rotation
from perfboard_studio.ui.engine_text import say
from perfboard_studio.ui.i18n import CATALOGUES, language, set_language

GOLDEN = pathlib.Path(__file__).resolve().parent.parent / "tools" / "diffcheck" / "golden" / "dense.perf"
LOOKUP = footprint_lookup()


def _bus(document: PerfDocument | None = None) -> CommandBus:
    if document is None:
        document = persist.deserialize_document(GOLDEN.read_text(encoding="utf-8")).document
    return CommandBus(document, create_standard_registry(), CommandContext(next_id=create_id_generator()))


def _group(document: PerfDocument, count: int) -> list[str]:
    ids = [
        c.id
        for c in document.components
        if not c.locked and c.side == "top" and LOOKUP(c.footprint_id) is not None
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


def test_mirror_together_reflects_every_pin_across_all_rotations() -> None:
    """Every pin of every part in the group reflects horizontally around the group's
    pin-box midpoint, regardless of each part's initial rotation (0/90/180/270) or
    mirrored state, and mirroring twice comes back to the exact start."""
    bus = _bus()
    ids = _group(bus.document, 4)
    rotations: tuple[Rotation, ...] = (0, 90, 180, 270)
    parts = tuple(
        dataclasses.replace(
            c,
            rotation=rotations[ids.index(c.id)],
            mirrored=(ids.index(c.id) % 2 == 1),
        )
        if c.id in ids
        else c
        for c in bus.document.components
    )
    bus = _bus(dataclasses.replace(bus.document, components=parts))
    start = bus.document.components
    before = _pins(bus.document, ids)
    x_sum = min(h.col for h in before.values()) + max(h.col for h in before.values())

    res = bus.dispatch("component.moveMany", mirrored_together(bus.document, ids, LOOKUP))
    assert res.ok, res
    after = _pins(bus.document, ids)
    assert after.keys() == before.keys()
    for key, hole in before.items():
        assert after[key] == HoleCoord(x_sum - hole.col, hole.row)

    assert bus.history()[-1] == "Mirror 4 parts together"

    # Mirroring a second time restores every component identically.
    res2 = bus.dispatch("component.moveMany", mirrored_together(bus.document, ids, LOOKUP))
    assert res2.ok, res2
    assert bus.document.components == start


def test_mirror_together_is_one_undo_step_and_locked_refuses_all() -> None:
    bus = _bus()
    ids = _group(bus.document, 3)
    before = bus.document
    res = bus.dispatch("component.moveMany", mirrored_together(bus.document, ids, LOOKUP))
    assert res.ok
    bus.undo()
    assert bus.document == before

    assert bus.dispatch("component.update", UpdateComponentPayload(id=ids[1], locked=True)).ok
    locked = bus.document
    res_locked = bus.dispatch("component.moveMany", mirrored_together(locked, ids, LOOKUP))
    assert not res_locked.ok
    assert bus.document == locked


@pytest.mark.parametrize("mode", ["left", "right", "top", "bottom"])
def test_align_on_board_lines_up_outer_edges_in_one_undo_step(mode: str) -> None:
    bus = _bus()
    ids = _group(bus.document, 3)
    # Spread the three parts to distinct coordinates so alignment definitely moves them.
    anchors = {ids[0]: HoleCoord(2, 2), ids[1]: HoleCoord(9, 6), ids[2]: HoleCoord(16, 11)}
    parts = tuple(
        dataclasses.replace(c, anchor=anchors[c.id], rotation=0) if c.id in anchors else c
        for c in bus.document.components
    )
    bus = _bus(dataclasses.replace(bus.document, components=parts))
    before = bus.document

    res = bus.dispatch("component.moveMany", aligned_on_board(bus.document, ids, mode, LOOKUP))  # type: ignore[arg-type]
    assert res.ok, res
    boxes = {}
    for cid in ids:
        holes = [h for (c, _p), h in _pins(bus.document, [cid]).items() if c == cid]
        boxes[cid] = (
            min(h.col for h in holes),
            max(h.col for h in holes),
            min(h.row for h in holes),
            max(h.row for h in holes),
        )
    if mode == "left":
        assert len({b[0] for b in boxes.values()}) == 1
    elif mode == "right":
        assert len({b[1] for b in boxes.values()}) == 1
    elif mode == "top":
        assert len({b[2] for b in boxes.values()}) == 1
    else:
        assert len({b[3] for b in boxes.values()}) == 1

    bus.undo()
    assert bus.document == before


def test_distribute_horizontally_and_vertically_spaces_middle_part_evenly() -> None:
    bus = _bus()
    ids = _group(bus.document, 3)
    # Give all 3 parts identical single-span axial footprints at uneven positions.
    parts = tuple(
        dataclasses.replace(
            c,
            footprint_id="r-axial-3",
            anchor={ids[0]: HoleCoord(2, 2), ids[1]: HoleCoord(4, 3), ids[2]: HoleCoord(14, 12)}[c.id],
            rotation=0,
        )
        if c.id in ids
        else c
        for c in bus.document.components
    )
    bus = _bus(dataclasses.replace(bus.document, components=parts))

    res_h = bus.dispatch("component.moveMany", aligned_on_board(bus.document, ids, "distribute-h", LOOKUP))
    assert res_h.ok, res_h
    cols = {c.id: c.anchor.col for c in bus.document.components if c.id in ids}
    assert cols == {ids[0]: 2, ids[1]: 8, ids[2]: 14}

    res_v = bus.dispatch("component.moveMany", aligned_on_board(bus.document, ids, "distribute-v", LOOKUP))
    assert res_v.ok, res_v
    rows = {c.id: c.anchor.row for c in bus.document.components if c.id in ids}
    assert rows == {ids[0]: 2, ids[1]: 7, ids[2]: 12}

    # Already aligned/distributed raises nothing-to-do instead of pushing a no-op.
    with pytest.raises(CommandError, match="already lined up"):
        aligned_on_board(bus.document, ids, "distribute-v", LOOKUP)


def test_align_requires_minimum_parts_and_translates_in_all_languages() -> None:
    bus = _bus()
    ids = _group(bus.document, 2)
    with pytest.raises(CommandError, match="at least 3"):
        aligned_on_board(bus.document, ids, "distribute-h", LOOKUP)

    prev = language()
    try:
        for code in sorted(CATALOGUES):
            set_language(code)
            for sentence in (
                "Mirror 3 parts together",
                "Align left on the board",
                "Distribute horizontally on the board",
                "Select at least 3 parts on the board to align or distribute them.",
                "Those parts are already lined up.",
            ):
                assert say(sentence) != sentence, f"{code} did not translate {sentence!r}"
    finally:
        set_language(prev)


def test_solder_side_align_left_aligns_to_visual_left_in_window() -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication

    from perfboard_studio.ui.main import MainWindow

    QApplication.instance() or QApplication([])
    doc = persist.deserialize_document(GOLDEN.read_text(encoding="utf-8")).document
    ids = _group(doc, 2)
    parts = tuple(
        dataclasses.replace(
            c,
            footprint_id="r-axial-3",
            anchor={ids[0]: HoleCoord(2, 4), ids[1]: HoleCoord(12, 8)}[c.id],
            rotation=0,
        )
        if c.id in ids
        else c
        for c in doc.components
    )
    window = MainWindow(dataclasses.replace(doc, components=parts))
    try:
        window.on_flip_board()
        window.scene.select_components(ids)
        # Context menu offers the Align on Board submenu for >= 2 selected parts.
        menu = window.board_menu(QPoint(0, 0))
        submenus = [a.menu() for a in menu.actions() if a.menu() is not None]
        assert window.menu_board_align in submenus

        # On the solder side, higher document columns are on the visual left.
        window.on_board_align("left")
        anchors = {c.id: c.anchor.col for c in window.bus.document.components if c.id in ids}
        assert anchors[ids[0]] == anchors[ids[1]] == 12
    finally:
        window._mark_saved()
        window.close()
