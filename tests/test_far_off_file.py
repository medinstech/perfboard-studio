"""One digit too many in a file. What reads a board walks its holes, the holes under its wires
and the ground its sheet covers, so a row of a thousand million froze the window that opened
it, and a symbol a kilometre off took all the memory there was."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from perfboard_studio import persist
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    SetBoardPayload,
    create_document_id_generator,
    create_standard_registry,
)
from perfboard_studio.drc import run_drc
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import LARGEST_GRID, consumed_holes
from perfboard_studio.model import Point2, SheetNote
from perfboard_studio.schematic import build_schematic
from perfboard_studio.ui import i18n
from perfboard_studio.ui.engine_text import say

EXAMPLES = Path(__file__).parent.parent / "examples"
FAR = 1_000_000_000


def _file(name: str = "relay-and-supply") -> dict[str, Any]:
    raw: dict[str, Any] = json.loads((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))
    return raw


def _set(raw: Any, path: tuple[str | int, ...], value: object) -> None:
    for key in path[:-1]:
        raw = raw[key]
    raw[path[-1]] = value


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize(
    "path",
    [
        ("components", 0, "anchor", "col"),
        ("conductors", 0, "path", 0, "row"),
        ("mountingHoles", 0, "at", "row"),
        ("edgeConnectors", 0, "count"),
        ("edgeConnectors", 0, "start"),
    ],
)
def test_a_place_no_board_reaches_is_refused_and_named(path: tuple[str | int, ...], sign: int) -> None:
    raw = _file()
    _set(raw, path, sign * FAR)
    result = persist.deserialize_document(json.dumps(raw))
    assert not result.ok
    assert result.code == "invalid-value"
    assert result.path is not None and result.path.endswith(str(path[-1]))


def test_a_part_off_the_board_but_near_it_still_opens() -> None:
    raw = _file()
    _set(raw, ("components", 0, "anchor", "col"), -5)
    assert persist.deserialize_document(json.dumps(raw)).ok


def test_a_board_is_refused_the_same_size_by_the_file_and_by_the_command() -> None:
    for size, fits in ((LARGEST_GRID, True), (LARGEST_GRID + 1, False), (0, False)):
        raw = _file("ne555-astable")
        doc = persist.parse_document_or_throw(json.dumps(raw))
        _set(raw, ("board", "cols"), size)
        opened = persist.deserialize_document(json.dumps(raw))
        assert opened.ok is fits
        bus = CommandBus(
            doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
        )
        board = dataclasses.replace(doc.board, cols=size)
        done = bus.dispatch("board.set", SetBoardPayload(board=board))
        if fits:
            assert done.ok
        else:
            assert not done.ok and not opened.ok
            assert (done.code, done.message) == (opened.code, opened.message)


def test_a_number_no_board_has_a_use_for_is_refused() -> None:
    raw = _file()
    _set(raw, ("board", "thickness"), 1e300)
    result = persist.deserialize_document(json.dumps(raw))
    assert not result.ok and result.path == "board.thickness"


def test_a_screw_hole_as_wide_as_a_street_is_measured_on_the_board_alone() -> None:
    raw = _file()
    _set(raw, ("mountingHoles", 0, "diameter"), FAR)
    doc = persist.parse_document_or_throw(json.dumps(raw))
    assert len(consumed_holes(doc)) == doc.board.cols * doc.board.rows
    run_drc(doc, footprint_lookup())


@pytest.mark.parametrize("key", ["sheet", "sheetWires", "sheetPorts", "sheetNotes"])
def test_what_is_drawn_too_far_off_is_left_out_and_said(key: str) -> None:
    from perfboard_studio.commands import ArrangeSheetPayload

    doc = persist.parse_document_or_throw(json.dumps(_file()))
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    assert bus.dispatch("sheet.arrange", ArrangeSheetPayload()).ok
    notes = tuple(
        SheetNote(id=f"note-{i}", kind="text", at=Point2(i, 0.0), to=Point2(i, 0.0), text="x")
        for i in (1, 2)
    )
    raw = json.loads(persist.serialize_document(dataclasses.replace(bus.document, sheet_notes=notes)))
    kept = len(raw[key])
    assert kept > 1
    where = ("path", 0, "x") if key == "sheetWires" else ("at", "x")
    _set(raw, (key, 1, *where), FAR)

    result = persist.deserialize_document(json.dumps(raw))
    assert result.ok
    (warning,) = result.warnings
    assert f'"{key}[1]"' in warning
    assert len(json.loads(persist.serialize_document(result.document))[key]) == kept - 1
    assert build_schematic(result.document, footprint_lookup()).symbols

    try:
        i18n.set_language("tr")
        assert "metreden uzakta" in say(warning)
    finally:
        i18n.set_language("en")
