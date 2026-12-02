"""Tests for using a board's custom printed legend as its hole addresses (Issue #16)."""

from __future__ import annotations

import dataclasses
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from perfboard_studio import guide, persist
from perfboard_studio.command import CommandBus, CommandContext, create_id_generator
from perfboard_studio.commands import (
    PlaceComponentPayload,
    SetBoardPayload,
    create_standard_registry,
)
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import (
    board_labels_problem,
    format_hole,
    parse_hole,
    printed_hole_ref,
)
from perfboard_studio.mcp.session import BoardSession
from perfboard_studio.model import (
    AxisLegend,
    Board,
    BoardLabels,
    DocumentMeta,
    HoleCoord,
    PerfDocument,
)
from perfboard_studio.ui.engine_text import say
from perfboard_studio.ui.i18n import CATALOGUES, language, set_language

LOOKUP = footprint_lookup()


def _swapped_board(*, use_as_addresses: bool = True, every: int = 1) -> Board:
    """Issue #16's board: 46 columns numbered 1..46 across, 12 rows lettered A..L down."""
    return Board(
        type="pad-per-hole",
        cols=46,
        rows=12,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.8,
        drill_diameter=0.9,
        labels=BoardLabels(
            face="both",
            columns=AxisLegend(runs=(("1", "46"),), every=every),
            rows=AxisLegend(runs=(("A", "L"),), every=every),
            use_as_addresses=use_as_addresses,
        ),
    )


def _doubled_board() -> Board:
    """30 columns A..Z then AA, BB, CC, DD across, 10 rows 1..10 down."""
    return Board(
        type="pad-per-hole",
        cols=30,
        rows=10,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.8,
        drill_diameter=0.9,
        labels=BoardLabels(
            face="both",
            columns=AxisLegend(runs=(("A", "DD"),), letters="doubled"),
            rows=AxisLegend(runs=(("1", "10"),)),
            use_as_addresses=True,
        ),
    )


def test_format_and_parse_hole_round_trip_for_swapped_and_doubled_legends() -> None:
    board = _swapped_board()
    assert board_labels_problem(board) is None
    assert format_hole(HoleCoord(0, 0), board) == "A1"
    assert format_hole(HoleCoord(45, 11), board) == "L46"
    assert format_hole(HoleCoord(11, 4), board) == "E12"
    # Edge finger beside L46 on the right edge
    assert format_hole(HoleCoord(46, 11), board) == "L46/R"
    assert parse_hole("L46/R", board) == HoleCoord(46, 11)
    # Zero-padded and lowercase inputs resolve cleanly
    assert parse_hole("e012", board) == HoleCoord(11, 4)
    assert parse_hole("a1", board) == HoleCoord(0, 0)
    assert parse_hole("L46", board) == HoleCoord(45, 11)
    with pytest.raises(ValueError, match="printed numbering"):
        parse_hole("Z1", board)

    doubled = _doubled_board()
    assert board_labels_problem(doubled) is None
    assert printed_hole_ref(HoleCoord(26, 0), doubled) == "AA1"
    assert printed_hole_ref(HoleCoord(27, 4), doubled) == "BB5"
    assert format_hole(HoleCoord(29, 9), doubled) == "DD10"
    assert parse_hole("DD10", doubled) == HoleCoord(29, 9)


def test_repeating_or_short_runs_are_refused_by_board_set_and_persist() -> None:
    repeating = dataclasses.replace(
        _swapped_board(),
        cols=30,
        labels=BoardLabels(
            columns=AxisLegend(runs=(("A", "Z"), ("A", "D"))),
            use_as_addresses=True,
        ),
    )
    assert board_labels_problem(repeating) is not None
    assert "repeats" in (board_labels_problem(repeating) or "")

    short = dataclasses.replace(
        _swapped_board(),
        cols=20,
        labels=BoardLabels(
            columns=AxisLegend(runs=(("1", "10"),)),
            rows=AxisLegend(runs=(("A", "L"),)),
            use_as_addresses=True,
        ),
    )
    assert board_labels_problem(short) is not None
    assert "no printed label" in (board_labels_problem(short) or "")

    base_doc = PerfDocument(
        meta=DocumentMeta(name="Test", created="2026-12-02T00:00:00Z", modified="2026-12-02T00:00:00Z"),
        board=_swapped_board(use_as_addresses=False),
    )
    bus = CommandBus(base_doc, create_standard_registry(), CommandContext(next_id=create_id_generator()))
    assert not bus.dispatch("board.set", SetBoardPayload(board=repeating)).ok
    assert not bus.dispatch("board.set", SetBoardPayload(board=short)).ok

    # Persist round-trip: False omits useAsAddresses; True preserves it; invalid fails to load.
    clean_text = persist.serialize_document(base_doc)
    assert "useAsAddresses" not in clean_text
    enabled_doc = dataclasses.replace(base_doc, board=_swapped_board(use_as_addresses=True))
    enabled_text = persist.serialize_document(enabled_doc)
    assert '"useAsAddresses": true' in enabled_text
    reloaded = persist.deserialize_document(enabled_text)
    assert reloaded.ok and reloaded.document == enabled_doc

    bad_text = persist.serialize_document(dataclasses.replace(base_doc, board=repeating))
    bad_loaded = persist.deserialize_document(bad_text)
    assert not bad_loaded.ok and "repeats" in bad_loaded.message


def test_guide_and_mcp_speak_printed_addresses_when_enabled() -> None:
    doc = PerfDocument(
        meta=DocumentMeta(name="Swapped", created="2026-12-02T00:00:00Z", modified="2026-12-02T00:00:00Z"),
        board=_swapped_board(use_as_addresses=True),
    )
    bus = CommandBus(doc, create_standard_registry(), CommandContext(next_id=create_id_generator()))
    res = bus.dispatch(
        "component.place",
        PlaceComponentPayload(ref="R1", footprint_id="r-axial-3", value="10k", anchor=HoleCoord(11, 4)),
    )
    assert res.ok
    g = guide.build_guide(bus.document, LOOKUP)
    part_steps = [step for phase in g.phases for step in phase.steps if getattr(step, "ref", None) == "R1"]
    assert part_steps and "E12" in part_steps[0].span and "E15" in part_steps[0].span

    # MCP session speaks printed addresses too.
    session = BoardSession(document=doc)
    info = session.get_board_info()
    assert info["top_left_hole"] == "A1"
    assert info["bottom_right_hole"] == "L46"
    placed = session.place_component(ref="R1", footprint_id="r-axial-3", hole="E12", value="10k")
    assert placed["ok"], placed
    got = session.get_component("R1")
    assert got["pins"][0]["hole"] == "E12"


def test_window_hover_rulers_and_designer_support_printed_addresses() -> None:
    from PySide6.QtWidgets import QApplication

    from perfboard_studio.ui.designer import BoardDesigner
    from perfboard_studio.ui.main import MainWindow

    QApplication.instance() or QApplication([])
    doc = PerfDocument(
        meta=DocumentMeta(name="Swapped", created="2026-12-02T00:00:00Z", modified="2026-12-02T00:00:00Z"),
        board=_swapped_board(use_as_addresses=True, every=5),
    )
    window = MainWindow(doc)
    try:
        # With every=5, legend_is_readable is False so HoleRulerItem draws the printed numbering.
        assert not window.scene.legend_is_readable()
        window._on_hovered_hole(11, 4)
        # Hover shows E12 directly, without a redundant ", printed 12·E" suffix.
        assert "E12" in window.label_hole.text()
        assert "printed" not in window.label_hole.text()

        # With every=1 on both faces, the board itself prints every address so legend_is_readable is True.
        full_doc = dataclasses.replace(doc, board=_swapped_board(use_as_addresses=True, every=1))
        window2 = MainWindow(full_doc)
        try:
            assert window2.scene.legend_is_readable()
        finally:
            window2._mark_saved()
            window2.close()

        # Designer dialog loads and round-trips use_as_addresses.
        dlg = BoardDesigner(
            window, base=doc.board, lookup=LOOKUP, saved=[], apply=lambda _d: None
        )
        try:
            assert dlg.legend_as_addresses.isChecked()
            built = dlg._current_family()
            assert built.legend is not None and built.legend.use_as_addresses is True
        finally:
            dlg.close()
    finally:
        window._mark_saved()
        window.close()


def test_printed_address_errors_translate_in_all_languages() -> None:
    prev = language()
    try:
        for code in sorted(CATALOGUES):
            set_language(code)
            for sentence in (
                "Cannot use the printed numbering as hole addresses: some holes have no printed label.",
                "Cannot use the printed numbering as hole addresses: a label repeats on the same axis.",
            ):
                assert say(sentence) != sentence, f"{code} did not translate {sentence!r}"
    finally:
        set_language(prev)
