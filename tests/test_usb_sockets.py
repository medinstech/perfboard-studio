"""A module's USB cable has to go in: what stands in front of the socket.

A module stands on headers, so its cable passes over a resistor and not over a relay. Pinned
here: ``usb-socket-blocked`` fires on exactly what is too tall, on the socket's side and in
front of it; the placer counts the pairs DRC names, over the whole library; the table of
sockets is the drawings' own; and no example ships with one shut in.
"""

from __future__ import annotations

import pathlib

import pytest

from perfboard_studio.catalog import CATALOG
from perfboard_studio.drc import _check_usb_sockets, run_drc
from perfboard_studio.footprints import (
    USB_PLUG_WIDTH_MM,
    footprint_lookup,
    get_footprint,
    plug_room,
    standard_footprints,
)
from perfboard_studio.model import BoardSide, ComponentInstance
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.placer import PlacementWeights, _global_counts, _global_delta, place_design
from perfboard_studio.ui import moduleart
from tests.test_jobs import given
from tests.test_under_module import NANO, NANO_SOLDERED, _doc, _part, _scorer_for

REGISTRY = footprint_lookup()
#: Its USB socket is past row 19, in the middle of columns 10 to 16: at rotation 0 it faces
#: the bottom of the board.
TALL = "c-elec-d8-p3"


def _nano(footprint_id: str = NANO, rotation: int = 0) -> ComponentInstance:
    return _part("U1", footprint_id, 10, 5, rotation)


def test_a_capacitor_in_front_of_the_socket_is_named() -> None:
    [finding] = [
        v for v in run_drc(_doc(_nano(), _part("C1", TALL, 12, 24)), REGISTRY)
        if v.rule == "usb-socket-blocked"
    ]
    assert finding.severity == "warning" and finding.component_ids == ("c-C1", "c-U1")
    assert finding.message == (
        "C1 (11.5 mm tall) stands in front of the USB socket of U1, which faces the bottom: a "
        "cable passes only over what is lower than 7.5 mm there. Turn U1 so that its socket "
        "faces a board edge, or move C1."
    )


@pytest.mark.parametrize(
    ("why", "parts"),
    [
        ("low enough to pass over", (_nano(), _part("R1", "r-axial-3", 11, 24))),
        ("beside the plug", (_nano(), _part("C1", TALL, 20, 24))),
        ("at the other end", (_nano(), _part("C1", TALL, 12, 1))),
        ("further off than the plug reaches", (_nano(), _part("C1", TALL, 12, 34))),
        ("on the other face", (_nano(), _part("C1", TALL, 12, 24, side="bottom"))),
        ("no socket", (_part("U1", "mod-2x8-p5-r1-15.24x20.32x2-s8.5", 10, 5),
                       _part("C1", TALL, 12, 16))),
    ],
)
def test_what_is_not_in_the_way_is_no_finding(
    why: str, parts: tuple[ComponentInstance, ...]
) -> None:
    assert _check_usb_sockets(_doc(*parts), REGISTRY) == [], why


def test_a_module_soldered_straight_in_has_its_socket_lower() -> None:
    """2.5 mm up instead of 8.5: there a resistor is in the way as well."""
    parts = (_part("R1", "r-axial-3", 11, 24),)
    assert _check_usb_sockets(_doc(_nano(), *parts), REGISTRY) == []
    assert len(_check_usb_sockets(_doc(_nano(NANO_SOLDERED), *parts), REGISTRY)) == 1


@pytest.mark.parametrize("side", ("top", "bottom"))
@pytest.mark.parametrize("module_rotation", (0, 90))
def test_the_placer_and_drc_agree_on_every_body_before_the_socket(
    side: BoardSide, module_rotation: int
) -> None:
    """Every footprint of the registry, at every rotation, walked past the end of the Nano."""
    module = _part("U1", NANO, 20, 10, module_rotation)
    walk = [(col, 27) for col in range(14, 32, 3)] + [(23, row) for row in range(22, 38, 3)]
    if module_rotation == 90:
        # A quarter turn takes (across, down) to (-down, across).
        walk = [(20 - (row - 10), 10 + (col - 20)) for col, row in walk]
    named = checked = 0
    for footprint_id in sorted(standard_footprints()):
        for rotation in (0, 90, 180, 270):
            for col, row in walk:
                doc = _doc(module, _part("X1", footprint_id, col, row, rotation, side=side))
                state, scorer = _scorer_for(doc, REGISTRY, PlacementWeights())
                found = len(_check_usb_sockets(doc, REGISTRY))
                assert scorer.full(state).usb_blocked == found, (footprint_id, rotation, col, row)
                named += found
                checked += 1
    assert (named == 0) if side == "bottom" else (0 < named < checked)


def test_moving_a_part_changes_the_cost_by_what_the_whole_board_does() -> None:
    doc = _doc(_nano(), _part("C1", TALL, 12, 24), _part("C2", TALL, 25, 30))
    state, scorer = _scorer_for(doc, REGISTRY, PlacementWeights())
    weights = PlacementWeights()
    seen = set()
    for position, col, row, turned in (
        (1, 30, 30, 0), (2, 12, 24, 0), (0, 25, 12, 0), (1, 27, 31, 0), (0, 25, 8, 2), (2, 27, 4, 0),
    ):
        was, counts = scorer.full(state).total(weights), _global_counts(state)
        local = scorer.local(state, (position,))
        state.set_placement(position, col, row, turned)
        change = scorer.local(state, (position,)) - local
        change += _global_delta(state, counts, weights)
        now = scorer.full(state)
        assert now.total(weights) - was == pytest.approx(change, abs=1e-9)
        seen.add(now.usb_blocked)
    assert seen >= {0, 1}


def test_the_sockets_are_where_the_modules_are_drawn_with_them() -> None:
    """The table is what the drawings say, for every module of the catalog that is drawn with a
    socket on top, and there is nothing in it for any other."""
    drawn = 0
    for part in CATALOG:
        footprint = get_footprint(part.footprint_id)
        if footprint is None or footprint.body.archetype != "module-board":
            continue
        component = _part("U1", part.footprint_id, 5, 5)
        art = moduleart.recognise_module(part.placed_value)
        sockets = [
            piece
            for piece in moduleart.fit_module_art(
                footprint,
                ComponentInstance(
                    id="c-U1", ref="U1", value=part.placed_value, footprint_id=part.footprint_id,
                    anchor=component.anchor, rotation=0, pin_names=part.pin_names,
                ),
                2.54,
            ) or ()
            if piece.kind == "usb"
        ]
        room = plug_room(footprint, 2.54)
        if art is None or not sockets:
            assert room is None, part.id
            continue
        drawn += 1
        assert room is not None, part.id
        assert room.box[0] == pytest.approx(min(s.x for s in sockets) - USB_PLUG_WIDTH_MM / 2, abs=0.02)
        assert room.box[1] == pytest.approx(max(s.x for s in sockets) + USB_PLUG_WIDTH_MM / 2, abs=0.02)
        ahead = room.box[2] + room.box[3] > 2 * sockets[0].y
        assert ahead is (sockets[0].facing > 0), part.id
    assert drawn == 11


def test_no_example_ships_with_its_socket_shut_in() -> None:
    examples = pathlib.Path(__file__).resolve().parents[1] / "examples"
    for path in sorted(examples.glob("*.perf")):
        document = parse_document_or_throw(path.read_text(encoding="utf-8"))
        assert _check_usb_sockets(document, REGISTRY) == [], path.stem


def test_the_finding_is_said_in_every_language() -> None:
    from perfboard_studio.ui.engine_text import say_finding
    from perfboard_studio.ui.i18n import language, set_language

    [finding] = _check_usb_sockets(_doc(_nano(), _part("C1", TALL, 12, 24)), REGISTRY)
    before = language()
    try:
        set_language("tr")
        assert say_finding(finding.message).startswith(
            "C1 (11.5 mm boyunda), U1 modülünün alt tarafa bakan USB girişinin önünde duruyor"
        )
        set_language("zh")
        assert "USB 插口" in say_finding(finding.message)
    finally:
        set_language(before)


def test_a_socket_facing_across_the_board_costs_what_its_cable_crosses() -> None:
    """At rotation 0 a Nano's socket is past its row 19 and faces the bottom."""
    weights = PlacementWeights()
    crossed = []
    for rotation, col, row in ((0, 10, 5), (180, 16, 19)):  # the same holes, the other way round
        state, scorer = _scorer_for(_doc(_part("U1", NANO, col, row, rotation)), REGISTRY, weights)
        crossed.append(scorer.full(state).plug_mm)
        assert scorer.local(state, (0,)) == pytest.approx(scorer.full(state).total(weights))
    down, up = crossed
    assert 0 < up < down
    state, scorer = _scorer_for(_doc(_part("R1", "r-axial-3", 5, 5)), REGISTRY, weights)
    assert scorer.full(state).plug_mm == 0


@pytest.mark.parametrize("chip", ["arduino-nano", "raspberry-pi-pico"])
@pytest.mark.parametrize("circuit", ["knob-servo", "thermometer"])
def test_a_circuit_is_laid_out_with_its_controller_s_cable_off_the_board(circuit: str, chip: str) -> None:
    """The two have their sockets at opposite ends from pin 1. Every one of these four had the
    whole plug over the board, and the cable after it."""
    placed = place_design(given(circuit, chip).document, REGISTRY)
    assert not placed.unplaced and placed.plan is not None
    assert placed.plan.after.plug_mm < 10
