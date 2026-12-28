"""LEDs of one group put on the board side by side (``lightrow``)."""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise

import pytest

from perfboard_studio.command import CommandBus
from perfboard_studio.drc import run_drc
from perfboard_studio.lightrow import light_rows, place_design_in_rows
from perfboard_studio.model import PerfDocument
from perfboard_studio.placer import PlacementOptions, place_design

from .test_powerup import LOOKUP, bench
from .test_readycircuit import put

FAST = PlacementOptions(restarts=1, route_scored_restarts=1, iterations=2500)


def sized(bus: CommandBus, cols: int, rows: int) -> PerfDocument:
    return replace(bus.document, board=replace(bus.document.board, cols=cols, rows=rows))


def leds(doc: PerfDocument) -> list[tuple[int, int]]:
    return [(one.anchor.col, one.anchor.row) for one in sorted(doc.components, key=lambda c: c.ref) if one.ref.startswith("D")]


def eight() -> CommandBus:
    bus = bench()
    put(bus, "eight-leds")
    return bus


def test_eight_leds_stand_in_one_row_in_order_with_a_resistor_behind_each() -> None:
    placed = place_design_in_rows(sized(eight(), 36, 26), LOOKUP, FAST)
    assert not placed.unplaced and not placed.document.parts
    at = leds(placed.document)
    steps = {(b[0] - a[0], b[1] - a[1]) for a, b in pairwise(at)}
    assert len(steps) == 1 and 0 in next(iter(steps))
    where = {one.ref: one for one in placed.document.components}
    apart = {(where[f"R{n}"].anchor.col - where[f"D{n}"].anchor.col, where[f"R{n}"].anchor.row - where[f"D{n}"].anchor.row)
             for n in range(1, 9)}
    assert len(apart) == 1 and len({where[f"R{n}"].rotation for n in range(1, 9)}) == 1
    assert not [one for one in run_drc(placed.document, LOOKUP) if one.severity == "error"]


def test_on_a_smaller_board_it_is_two_rows_of_four() -> None:
    placed = place_design_in_rows(sized(eight(), 27, 22), LOOKUP, FAST)
    at = leds(placed.document)
    assert not placed.unplaced
    for some in (at[:4], at[4:]):
        steps = {(b[0] - a[0], b[1] - a[1]) for a, b in pairwise(some)}
        assert len(steps) == 1 and 0 in next(iter(steps))
    assert not [one for one in run_drc(placed.document, LOOKUP) if one.severity == "error"]


@pytest.mark.parametrize(("cols", "rows"), [(20, 14), (14, 14)])
def test_where_no_row_fits_it_is_placed_as_it_always_was(cols: int, rows: int) -> None:
    doc = sized(eight(), cols, rows)
    assert place_design_in_rows(doc, LOOKUP, FAST).placements == place_design(doc, LOOKUP, FAST).placements


def test_strips_and_boards_with_no_group_are_the_placer_s_alone() -> None:
    doc = sized(eight(), 40, 30)
    strips = replace(doc, board=replace(doc.board, type="stripboard"))
    assert place_design_in_rows(strips, LOOKUP, FAST).placements == place_design(strips, LOOKUP, FAST).placements
    bus = bench(("U90", "arduino-nano"))
    put(bus, "thermometer")
    assert light_rows(bus.document, LOOKUP) == ()
    assert place_design_in_rows(bus.document, LOOKUP, FAST).placements == place_design(bus.document, LOOKUP, FAST).placements


def test_an_led_lit_by_a_low_and_two_colours_are_a_group_too() -> None:
    doc = eight().document
    # Every LED turned round: its cathode on the resistor and its anode on the supply.
    nets = tuple(replace(net, nodes=tuple(
        replace(node, pin="2" if node.pin == "1" else "1") if node.component_ref.startswith("D") else node
        for node in net.nodes)) for net in doc.nets)
    turned = replace(doc, nets=nets, parts=tuple(
        replace(part, value="Green LED") if part.ref == "D3" else part for part in doc.parts))
    (row,) = light_rows(turned, LOOKUP)
    assert len(row.members) == 16
    placed = place_design_in_rows(replace(turned, board=replace(turned.board, cols=36, rows=26)), LOOKUP, FAST)
    assert not placed.unplaced and not [one for one in run_drc(placed.document, LOOKUP) if one.severity == "error"]


def turned_half_round(doc: PerfDocument, was: PerfDocument) -> bool:
    now = {one.ref: one for one in doc.components}
    cols, rows = doc.board.cols - 1, doc.board.rows - 1
    return all((now[one.ref].anchor.col, now[one.ref].anchor.row, now[one.ref].rotation or 0)
               == (cols - one.anchor.col, rows - one.anchor.row, ((one.rotation or 0) + 180) % 360) for one in was.components)


def test_a_display_does_not_come_out_on_its_head() -> None:
    """The placer has no reason to care, and half a turn of everything costs no wire a hole."""
    seen = set()
    for circuit, display in (("oven-thermometer", "U1"), ("thermometer", "U2"), ("power-meter", "U2"), ("dice", "U1"),
                             ("counting-digit", "DS1"), ("four-digits", "U2")):
        # A digit has its pins along its top and its bottom, and its footprint down its two sides.
        upright = 270 if "digit" in circuit else 0
        for seed in (1, 2, 3):
            bus = bench(("U90", "arduino-nano"))
            put(bus, circuit)
            options = replace(FAST, seed=seed)
            placed, was = (how(bus.document, LOOKUP, options) for how in (place_design_in_rows, place_design))
            stands = {one.ref: one.rotation or 0 for one in placed.document.components}[display]
            assert (stands - upright) % 360 != 180, (circuit, seed)
            on_its_head = {one.ref: one.rotation or 0 for one in was.document.components}[display] == (upright + 180) % 360
            assert turned_half_round(placed.document, was.document) if on_its_head else placed.placements == was.placements
            assert not [one for one in run_drc(placed.document, LOOKUP) if one.severity == "error" and one.rule != "unrouted"]
            seen.add(on_its_head)
    assert seen == {True, False}, "it has to be tried on one of each"


def test_a_row_of_leds_counts_from_the_left_or_from_the_top() -> None:
    for seed in (1, 2, 3):
        at = leds(place_design_in_rows(sized(eight(), 36, 26), LOOKUP, replace(FAST, seed=seed)).document)
        assert at == sorted(at), seed


def test_a_board_with_something_on_it_is_not_turned() -> None:
    bus = bench(("U90", "arduino-nano"))
    put(bus, "oven-thermometer")
    first = place_design(bus.document, LOOKUP, FAST).document
    kept = next(one for one in first.components if one.ref == "U90")
    rest = replace(bus.document, components=(kept,), parts=tuple(one for one in bus.document.parts if one.ref != "U90"))
    assert place_design_in_rows(rest, LOOKUP, FAST).placements == place_design(rest, LOOKUP, FAST).placements
