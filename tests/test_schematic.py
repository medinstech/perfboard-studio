"""Tests for the generated schematic (src/perfboard_studio/schematic.py).

THE THREE PROPERTIES THE MODULE IS BUILT ON, AND WHAT WOULD BREAK THEM.

- **No wire crosses a symbol.** Not "usually", and not as something a nudge factor keeps
  true: wires live in the channels between the column/row cells and symbols live in the
  cells, so the property holds by construction. ``test_no_wire_ever_crosses_a_symbol``
  measures it on every fixture in the repository, because the day the layout gains a
  special case for something is the day the construction argument stops being an argument.
- **The same document draws the same sheet.** The layout is a graph-drawing heuristic with
  BFS layering, barycentre sweeps and left-edge track packing in it, and every one of those
  has a tie to break. A tie broken by set iteration order would give a sheet that rearranged
  itself between runs -- and the two golden dumps below would be unblessable.
- **Polarity is read from the pin NAMES.** An LED has pin 1 as its anode and a diode has
  pin 1 as its cathode. A single convention keyed on pin 1 therefore draws one of the two
  backwards, which is a wrong sheet rather than an ugly one; ``guide._polarity_note`` makes
  the same distinction for the same reason and the two must not drift apart.

The two golden dumps (``tests/schematic_golden/``) exist for the reason
``test_guide_golden`` exists: everything else in this file asserts something somebody
thought to name, and a symbol that quietly moved two columns, a net that stopped being
drawn, a rail that turned back into a wire is exactly what nobody names. They are OUR
output -- the TypeScript engine never drew a schematic -- so they live here rather than in
``tools/diffcheck/golden/``. Re-bless with ``PERFBOARD_STUDIO_BLESS_SCHEMATIC=1`` AFTER READING
THE DIFF; coordinates are printed to two decimals, which is finer than anything a person
would call a change and coarse enough to absorb a last-ULP disagreement between platforms.
"""

from __future__ import annotations

import collections
import dataclasses
import difflib
import itertools
import os
from pathlib import Path
from typing import get_args

import pytest

from perfboard_studio import persist, schematic_export
from perfboard_studio.footprints import footprint_lookup, get_footprint, standard_footprints
from perfboard_studio.model import (
    Board,
    BodyArchetype,
    BodySpec,
    ComponentInstance,
    DocumentMeta,
    Footprint,
    FootprintPin,
    HoleCoord,
    Net,
    NetNode,
    PartSymbol,
    PerfDocument,
    Point2,
    Rotation,
    SchematicPart,
    SheetNote,
    SheetWire,
    SymbolPlacement,
)
from perfboard_studio.schematic import (
    DEFAULT_SCHEMATIC_OPTIONS,
    GRID_MM,
    LEAD_MM,
    NET_LABEL_ADVANCE,
    NET_LABEL_CLEARANCE_MM,
    NET_LABEL_MM,
    NO_CONNECT_MM,
    PIN_LABEL_MM,
    PIN_PITCH_MM,
    RAIL_BAR_REACH,
    RAIL_GLYPH_DEPTH_MM,
    RAIL_GLYPH_MM,
    RAIL_STUB_MM,
    RAIL_TURN_MM,
    REF_LABEL_MM,
    TRACK_PITCH_MM,
    VALUE_LABEL_MM,
    Label,
    SchematicDrawing,
    SchematicOptions,
    Symbol,
    SymbolKind,
    _net_name_box,
    _orient_body,
    _part_label_box,
    _rail_at_pin,
    _split_tall_layers,
    _text_width,
    build_schematic,
    drawing_after_move,
    jack_kind,
    pin_at,
    pin_position,
    rail_glyph_bars,
    rail_glyph_box,
    sensor_kind,
    snap_to_grid,
    symbol_at,
    symbol_kind_for,
    wires_as_drawn,
)
from perfboard_studio.schsymbols import (
    _KIND_BY_ARCHETYPE,
    BUILDERS,
    PinSpec,
    SymbolBody,
    _relay_sides,
    _switch_poles,
)
from perfboard_studio.system import circuit_parts

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = ROOT / "tools" / "diffcheck" / "golden"
EXAMPLES_DIR = ROOT / "examples"
EXPECTED_DIR = Path(__file__).resolve().parent / "schematic_golden"
REGISTRY = footprint_lookup()

#: Every board in the repository, both the differential fixtures and the four worked
#: examples. The structural properties below are asserted against all of them rather than
#: against a chosen one, because "holds by construction" is a claim about all inputs.
ALL_BOARDS = sorted(GOLDEN_DIR.glob("*.perf")) + sorted(EXAMPLES_DIR.glob("*.perf"))

#: How many lines of a golden diff to print. Enough to see what moved.
DIFF_LINES = 40


def load(path: Path) -> PerfDocument:
    result = persist.deserialize_document(path.read_text(encoding="utf-8"))
    assert result.ok, result.message
    return result.document


def drawing_for(path: Path) -> SchematicDrawing:
    return build_schematic(load(path), REGISTRY)


def boxes(drawing: SchematicDrawing) -> list[tuple[float, float, float, float, str]]:
    return [
        (symbol.at.x, symbol.at.y, symbol.at.x + symbol.width, symbol.at.y + symbol.height, symbol.ref)
        for symbol in drawing.symbols
    ]


def segments(drawing: SchematicDrawing) -> list[tuple[Point2, Point2, str]]:
    """Every drawn run, wires and rail stubs alike, tagged with what it belongs to."""
    found: list[tuple[Point2, Point2, str]] = []
    for wire in drawing.wires:
        for start, end in zip(wire.path, wire.path[1:], strict=False):
            found.append((start, end, f"wire {wire.net_name}"))
    for rail in drawing.rails:
        for start, end in zip(rail.path, rail.path[1:], strict=False):
            found.append((start, end, f"rail {rail.net_name}"))
    return found


# ---------------------------------------------------------------------------
# The properties that hold by construction
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_every_run_is_orthogonal(path: Path) -> None:
    """No diagonals anywhere. A schematic drawn with sloped wires is a schematic nobody
    can follow a net through, and the channel model has no way to produce one."""
    for start, end, what in segments(drawing_for(path)):
        assert abs(start.x - end.x) < 1e-9 or abs(start.y - end.y) < 1e-9, (
            f"{what} runs diagonally from {start} to {end}"
        )


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_no_wire_ever_crosses_a_symbol(path: Path) -> None:
    """THE property. Touching a symbol at its own pin is fine and is why the test uses a
    strict overlap; passing THROUGH one is what must never happen."""
    drawing = drawing_for(path)
    for start, end, what in segments(drawing):
        low_x, high_x = min(start.x, end.x), max(start.x, end.x)
        low_y, high_y = min(start.y, end.y), max(start.y, end.y)
        for x0, y0, x1, y1, ref in boxes(drawing):
            crossing = high_x > x0 + 1e-9 and low_x < x1 - 1e-9 and high_y > y0 + 1e-9 and low_y < y1 - 1e-9
            assert not crossing, f"{what} passes through {ref}"


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_no_two_nets_are_drawn_along_one_line(path: Path) -> None:
    """Two nets' wires may cross, and never lie along each other: a run shared by two nets
    reads as one wire. Two pins facing across a channel at one height each ran out to a
    lane of its own, the left pin's lane right of the right pin's, and the two stubs drew
    R1's DISCH and R3's OUT on the NE555 as one line from pin to pin -- on five of the seven
    examples (the grid sheet's ``_facing_apart``, gone with it)."""
    drawing = drawing_for(path)
    runs = [
        (wire.net_id, start, end)
        for wire in drawing.wires
        for start, end in itertools.pairwise(wire.path)
    ]
    for (net, a, b), (other, c, d) in itertools.combinations(runs, 2):
        if net == other:
            continue
        if abs(a.y - b.y) < 1e-9 and abs(c.y - d.y) < 1e-9 and abs(a.y - c.y) < 1e-9:
            shared = min(max(a.x, b.x), max(c.x, d.x)) - max(min(a.x, b.x), min(c.x, d.x))
        elif abs(a.x - b.x) < 1e-9 and abs(c.x - d.x) < 1e-9 and abs(a.x - c.x) < 1e-9:
            shared = min(max(a.y, b.y), max(c.y, d.y)) - max(min(a.y, b.y), min(c.y, d.y))
        else:
            continue
        assert shared <= 1e-9, f"{net} and {other} lie along one line from {a} to {b}"


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_no_two_symbols_share_space(path: Path) -> None:
    """One symbol per grid cell, and cells do not overlap -- so this can only fail if the
    cell assignment gave two parts the same (column, row)."""
    placed = boxes(drawing_for(path))
    for first in range(len(placed)):
        for second in range(first + 1, len(placed)):
            a, b = placed[first], placed[second]
            overlapping = (
                a[0] < b[2] - 1e-9 and b[0] < a[2] - 1e-9 and a[1] < b[3] - 1e-9 and b[1] < a[3] - 1e-9
            )
            assert not overlapping, f"{a[4]} and {b[4]} overlap"


def part_label_box(label: Label) -> tuple[float, float, float, float]:
    """The rectangle a reference or a value occupies -- a reference ABOVE its point, a value
    BELOW it, anchored on ``label.anchor`` -- at the sizes the exported sheet draws them.
    Written out again for the reason ``net_label_box`` is."""
    size = REF_LABEL_MM if label.kind == "ref" else VALUE_LABEL_MM
    width = len(label.text) * size * NET_LABEL_ADVANCE
    left = {"left": label.at.x, "centre": label.at.x - width / 2, "right": label.at.x - width}[
        label.anchor
    ]
    if label.kind == "ref":
        return left, label.at.y - size, left + width, label.at.y
    return left, label.at.y, left + width, label.at.y + 1.2 * size


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_no_trunk_runs_through_a_reference_or_a_value(path: Path) -> None:
    """A row used to be exactly as tall as its tallest body, and the first lane of the
    channel beneath it was where that body's value is printed: the 555 drawn from a netlist
    had trunks through "NE555", "10nF" and "J1". ``REF_BAND_MM`` and ``VALUE_BAND_MM`` keep
    the lanes out of both texts, and every HORIZONTAL run is a lane -- which is the reading
    that matters, since a line along a word is the overlap that makes it unreadable."""
    drawing = drawing_for(path)
    for label in drawing.labels:
        if label.kind not in ("ref", "value"):
            continue
        box = part_label_box(label)
        for start, end, what in segments(drawing):
            if abs(start.y - end.y) > 1e-9:
                continue
            assert not box_meets_segment(box, start, end), (
                f"{path.stem}: {what} runs through the {label.kind} {label.text}"
            )


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_no_net_name_is_printed_over_another_piece_of_text(path: Path) -> None:
    """Three names looking for room near the same corner of an IC all used to find the same
    room: a net name was kept off the wires and nothing else, so "VCC", "THRESH" and "OUT"
    came out as one smudge under U1, and a name could land on a value."""
    drawing = drawing_for(path)
    texts = [
        (net_label_box(label) if label.kind in ("net", "rail") else part_label_box(label), label)
        for label in drawing.labels
        if label.kind in ("net", "rail", "ref", "value")
    ]
    for index, (box, label) in enumerate(texts):
        if label.kind not in ("net", "rail"):
            continue
        for other_index, (other, other_label) in enumerate(texts):
            if other_index == index:
                continue
            overlapping = (
                box[0] < other[2] and other[0] < box[2] and box[1] < other[3] and other[1] < box[3]
            )
            assert not overlapping, (
                f"{path.stem}: the net name {label.text} is printed over "
                f"the {other_label.kind} {other_label.text}"
            )


def net_label_box(label: Label) -> tuple[float, float, float, float]:
    """The rectangle a net name occupies. ``Label.at`` IS its baseline, and it sits above.

    The same arithmetic ``schematic._label_box`` uses, written out again rather than
    imported: a test that asks the code under test where it put something can only ever
    agree with it.
    """
    width = len(label.text) * NET_LABEL_MM * NET_LABEL_ADVANCE
    left = {"left": label.at.x, "centre": label.at.x - width / 2, "right": label.at.x - width}[
        label.anchor
    ]
    return left, label.at.y - NET_LABEL_MM, left + width, label.at.y


def box_meets_segment(
    box: tuple[float, float, float, float], start: Point2, end: Point2
) -> bool:
    x0, y0, x1, y1 = box
    if max(start.x, end.x) < x0 or min(start.x, end.x) > x1:
        return False
    return not (max(start.y, end.y) < y0 or min(start.y, end.y) > y1)


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_a_net_name_is_never_drawn_along_a_horizontal_run(path: Path) -> None:
    """THE property, and it holds by construction rather than by search.

    A net name used to be placed AT its own trunk -- ``Label.at`` was the wire's y and the
    wire's left end -- so the line ran through every descender and the branch dropping into
    that end ran up through the first letter. All 41 net names across the boards in this
    repository were drawn on a wire.

    The name now sits in a band above the run, and the band is what cannot overlap. It is
    shorter than ``TRACK_PITCH_MM``, so it cannot reach the lane above; its own trunk is
    below it by ``NET_LABEL_CLEARANCE_MM``. Between them those two facts mean NO horizontal
    run can be in it -- which is the reading that matters, because text and a horizontal
    wire lie along each other rather than crossing, and a line along a word is the one
    overlap that makes it unreadable. What is left is vertical branches, and the search in
    ``_net_label_at`` is about those.
    """
    drawing = drawing_for(path)
    for label in drawing.labels:
        if label.kind != "net":
            continue
        box = net_label_box(label)
        for start, end, what in segments(drawing):
            if abs(start.y - end.y) > 1e-9:
                continue
            assert not box_meets_segment(box, start, end), (
                f"{path.stem}: the name {label.text} is drawn along {what}"
            )


def test_a_net_name_is_almost_never_crossed_by_another_net() -> None:
    """Sliding along the trunk clears the vertical branches too, and the number is the point.

    ``_net_label_at`` starts at the left-hand end of the run -- where a reader looks for the
    name -- and only moves right, in half grid squares, if the band there is occupied.
    Across every board in the repository that takes 41 of 41 names off a wire down to
    three, and 29 of them do not move at all.

    Counted against OTHER nets only. A name crossed by a branch of the net it names is not
    ambiguous about anything: it is the same wire, and the reader loses nothing. Two of the
    41 are that, and chasing them would move names away from the end a reader looks at.

    A bound rather than zero, deliberately. The remainder have branches crossing the band
    at every step along the whole trunk, and every alternative is worse: moving the name
    off its own run makes it ambiguous, and widening the channel rearranges a sheet that is
    otherwise fine. What the bound protects is the regression -- a change that puts the
    names back on the wires fails here loudly.

    TWELVE PER CENT RATHER THAN TEN, and the two extra points are one sheet rather than a
    slipped standard. Adding the 24-part ATmega example took the count from 3 of 41 to 7 of
    63, and 4 of those 7 are on that one sheet -- every other board is unchanged, name for
    name. A circuit with 22 net names on it has more chances to be crossed than one with
    five, and the bound was calibrated on boards a third as dense.
    """
    crossed = 0
    total = 0
    for path in ALL_BOARDS:
        drawing = drawing_for(path)
        for label in drawing.labels:
            if label.kind != "net":
                continue
            total += 1
            box = net_label_box(label)
            if any(
                box_meets_segment(box, start, end)
                for start, end, what in segments(drawing)
                if not what.endswith(f" {label.text}")
            ):
                crossed += 1
    assert total >= 20, "the boards stopped producing net names; the measurement is empty"
    assert crossed <= total * 0.12, (
        f"{crossed} of {total} net names are crossed by another net, over the 12% bound"
    )


def _own_run_beside(label: Label, drawing: SchematicDrawing, baseline_to_wire: float) -> bool:
    """Whether a horizontal run of the label's own net lies ``baseline_to_wire`` below its
    baseline (negative: above it) where the text starts. Where it starts, not all along
    it: a name is longer than a short trunk, and ne555's CTRL runs past the end of its own."""
    x0 = label.at.x
    wire_y = label.at.y + baseline_to_wire
    return any(
        what.endswith(f" {label.text}")
        and abs(start.y - wire_y) < 1e-6
        and abs(end.y - wire_y) < 1e-6
        and min(start.x, end.x) <= x0 <= max(start.x, end.x)
        for start, end, what in segments(drawing)
    )


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_a_net_name_below_its_wire_has_room_under_it(path: Path) -> None:
    """A name goes UNDER its run only when the band above is busy all along it, and only
    with a clearance's worth of nothing beneath the text too.

    The left-hand end of a trunk is where its branches drop to the pins, so when no step
    along the run cleared the band above, going back there put a wire through the name --
    eleven names on these boards. Below the run fixes two of them (nano-relay's BASE and
    LED_ON) and the rest have no room either side.

    The clearance is the half of this that is easy to lose. The first version put names
    below the run with nothing but the text box checked, and a name with another net's run
    just beneath it read as THAT run's name, while one sitting on a rail glyph's bar read
    as underlined.
    """
    drawing = drawing_for(path)
    for label in drawing.labels:
        if label.kind != "net":
            continue
        if _own_run_beside(label, drawing, NET_LABEL_CLEARANCE_MM):
            continue
        assert _own_run_beside(label, drawing, -(NET_LABEL_CLEARANCE_MM + NET_LABEL_MM)), (
            f"{path.stem}: {label.text} is neither above nor below a run of its own net"
        )
        x0, y0, x1, y1 = net_label_box(label)
        padded = (x0, y0, x1, y1 + NET_LABEL_CLEARANCE_MM)
        for start, end, what in segments(drawing):
            assert not box_meets_segment(padded, start, end), (
                f"{path.stem}: {label.text}, below its wire, has {what} under it"
            )


def test_a_name_with_no_room_above_its_wire_goes_under_it() -> None:
    """When the band above a horizontal wire is blocked by another wire or body, the net's
    name moves under the wire instead of printing across what is above it."""
    from perfboard_studio.schematic import Wire, _name_nets, _names_in_the_way

    top_net = Net(id="net-top", name="TOP", net_class="signal", nodes=())
    low_net = Net(id="net-low", name="LOW", net_class="signal", nodes=())
    top_wire = Wire(
        net_id="net-top",
        net_name="TOP",
        net_class="signal",
        path=(Point2(x=20.32, y=26.4), Point2(x=60.96, y=26.4)),
    )
    low_wire = Wire(
        net_id="net-low",
        net_name="LOW",
        net_class="signal",
        path=(Point2(x=20.32, y=27.94), Point2(x=60.96, y=27.94)),
    )
    wires = (top_wire, low_wire)
    printed, _quiet = _name_nets(
        [top_net, low_net], wires, _names_in_the_way(wires, (), (), (), ()), lambda _n: True
    )
    low_label = next(label for label in printed if label.text == "LOW")
    # Baseline sits below low_wire.y (27.94) by NET_LABEL_CLEARANCE_MM + NET_LABEL_MM.
    assert low_label.at.y == pytest.approx(27.94 + NET_LABEL_CLEARANCE_MM + NET_LABEL_MM)
    box = net_label_box(low_label)
    for wire in wires:
        for start, end in itertools.pairwise(wire.path):
            assert not box_meets_segment(box, start, end)


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_no_sheet_comes_out_taller_than_it_is_wide(path: Path) -> None:
    """A layer is a hint about distance, not a constraint, and it used to be treated as one.

    Everything one hop from the root went in one column. On `lm317-supply` ten of the
    eleven parts hang directly off U1, so the sheet came out 129 x 239 mm -- nearly twice
    as tall as it was wide, on a circuit that fits across a page with room to spare. There
    was nothing to respect in that arrangement: a schematic has no precedence order, so a
    part moved one column further out only makes its own wire span one more channel.

    `_split_tall_layers` caps a layer at about the side of a square and chunks the rest
    into columns of their own. It fires only where a layer was genuinely over-full: the
    fourteen random fixtures are untouched, and the five real circuits went from a worst
    aspect of 1.84 to 0.92 -- lm317 to 185 x 132, and the NE555 from 4 columns by 7 rows to
    5 by 4, which reads left to right the way a schematic should.

    The bound has headroom on purpose. What it is here to catch is the 1.84, and a sheet
    that is a little taller than square is a fair drawing of a circuit that is genuinely
    deep rather than wide.

    1.15 RATHER THAN 1.1 since every row carries a grid step above it for references and
    one below it for values (``REF_BAND_MM``, ``VALUE_BAND_MM``) -- the room that keeps the
    trunks out of the text. Two of the random fixtures are three short rows of resistors,
    and ten millimetres more of height took them from 1.08 to 1.12. Nowhere near the 1.84.
    """
    drawing = drawing_for(path)
    if not drawing.symbols:
        return
    aspect = drawing.height / drawing.width
    assert aspect <= 1.15, (
        f"{path.stem} is {drawing.width:.0f} x {drawing.height:.0f} mm, "
        f"{aspect:.2f} times taller than wide"
    )


def test_a_layer_is_split_rather_than_drawn_as_one_tall_column() -> None:
    """The cap is what the test above rests on, measured directly rather than through a
    sheet's millimetres.

    A root with nine parts hanging off it is one BFS layer of nine. Nine in a column is the
    shape that made the LM317 sheet unreadable; ``column_cap(10)`` is 3, so it comes out as
    three columns of three instead.
    """
    layers = [["U1"], [f"R{n}" for n in range(1, 10)]]
    split = _split_tall_layers(layers, 10)
    assert [len(column) for column in split] == [1, 3, 3, 3]
    assert [ref for column in split for ref in column] == layers[0] + layers[1], (
        "the reference order inside a layer is kept, so R1 stays beside R2"
    )


def test_a_layer_small_enough_to_read_is_left_alone() -> None:
    """The cap never fires below three, so a small circuit is not spread into a strip."""
    layers = [["U1"], ["R1", "R2", "R3"]]
    assert _split_tall_layers(layers, 4) == layers


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_a_pin_is_marked_unconnected_exactly_when_no_net_reaches_it(path: Path) -> None:
    """A lead ending in space is ambiguous, and the cross is what resolves it.

    Without a marker an unwired pin is drawn as a plain lead stopping in mid-air -- which
    is also exactly what a pin whose wire the sheet failed to draw would look like, and a
    reader cannot tell those two apart. Ten of the eleven parts on `arduino-io-shield` have
    one; the LM317 and the booster have none, because every pin on those is in the netlist.

    Both directions here. A pin a net reaches must NEVER be crossed -- that would be the
    sheet contradicting its own wire -- and a pin no net reaches must always be, or the
    marker is decoration rather than a statement.
    """
    drawing = drawing_for(path)
    marked = {(mark.ref, mark.pin) for mark in drawing.no_connects}
    document = load(path)
    reachable = {(node.component_ref, node.pin) for net in document.nets for node in net.nodes}
    for symbol in drawing.symbols:
        for pin in symbol.pins:
            key = (symbol.ref, pin.number)
            if key in reachable:
                assert key not in marked, f"{key} is in a net and still crossed"
            else:
                assert key in marked, f"{key} is in no net and not crossed"


def test_the_cross_sits_on_the_pin_it_marks() -> None:
    """``NoConnect.at`` is the point a WIRE would attach to, not the body edge, so the mark
    lands where the connection is missing rather than beside it."""
    drawing = drawing_for(EXAMPLES_DIR / "arduino-io-shield.perf")
    assert drawing.no_connects, "this fixture is chosen for having unconnected pins"
    anchors = {
        (symbol.ref, pin.number): (symbol.at.x + pin.at.x, symbol.at.y + pin.at.y)
        for symbol in drawing.symbols
        for pin in symbol.pins
    }
    for mark in drawing.no_connects:
        assert (mark.at.x, mark.at.y) == anchors[(mark.ref, mark.pin)]


def test_an_unconnected_pin_is_not_reported_as_a_defect() -> None:
    """Unused pins on a header are the ordinary case, not a hole in the design.

    ``notes`` is for things that are wrong -- a pin the netlist names and the footprint
    does not have, a part nothing defines, a net with one node. A sheet that added ten
    notes for the ten open pins of a connector would bury the one note that matters, and
    LVS is where a connection that was SUPPOSED to exist gets reported.
    """
    drawing = drawing_for(EXAMPLES_DIR / "arduino-io-shield.perf")
    assert drawing.no_connects
    assert drawing.notes == ()


def test_the_cross_stays_inside_the_lead_it_marks() -> None:
    """Small enough not to touch the body or the pin next door.

    Pins down a DIP are ``PIN_PITCH_MM`` apart and the lead is ``LEAD_MM`` long, so a mark
    reaching half a pitch would meet its neighbour and one reaching the lead's length would
    meet the body. Both would read as part of the symbol rather than as a note about it.
    """
    assert 2 * NO_CONNECT_MM < PIN_PITCH_MM
    assert 2 * NO_CONNECT_MM < LEAD_MM


def test_a_net_name_cannot_reach_the_neighbouring_track() -> None:
    """The band a name occupies has to fit between two runs the allocator separated.

    Same rule as ``RAIL_GLYPH_MM``'s, and cheap for the same reason: two runs given
    different tracks are a whole ``TRACK_PITCH_MM`` apart, so anything shorter than a pitch
    cannot reach out of its own lane. This is what makes the test above a property and not
    a coincidence: a taller band would put names on horizontal wires that no amount of
    searching along the trunk could ever move them off.
    """
    assert NET_LABEL_CLEARANCE_MM + NET_LABEL_MM < TRACK_PITCH_MM


def test_the_exported_sheet_draws_a_net_name_at_the_size_the_layout_reserved() -> None:
    """One fact, two consumers. The layout keeps a box of ``NET_LABEL_MM`` clear above each
    run; a sheet that drew the name at some other size would be filling a gap that was
    measured for a different piece of text."""
    assert schematic_export.PAPER.net_mm == NET_LABEL_MM


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_nothing_is_drawn_through_a_rail_glyph(path: Path) -> None:
    """A ground symbol is three horizontal bars, and a wire lying across one reads as part
    of it.

    Unlike an ordinary crossing -- which every schematic has, and which the absence of a
    junction dot already settles -- there is no convention that rescues a line drawn
    THROUGH the glyph. A rail is drawn at its pin and every wire is laid round it
    (``schlayout``'s ``rails_at``). This measures the box that leaves clear; the renderer
    draws inside it.
    """
    drawing = drawing_for(path)
    anchors = {(round(rail.at.x, 6), round(rail.at.y, 6)) for rail in drawing.rails}
    assert len(anchors) == len(drawing.rails), "two rail glyphs are drawn on top of each other"

    for rail in drawing.rails:
        box = rail_glyph_box(rail)
        for other in [*drawing.wires, *drawing.rails]:
            if other is rail:
                continue  # its own stem runs into the glyph, which is the stem
            for start, end in zip(other.path, other.path[1:], strict=False):
                low_x, high_x = min(start.x, end.x), max(start.x, end.x)
                low_y, high_y = min(start.y, end.y), max(start.y, end.y)
                through = (
                    high_x > box[0] + 1e-9
                    and low_x < box[2] - 1e-9
                    and high_y > box[1] + 1e-9
                    and low_y < box[3] - 1e-9
                )
                assert not through, (
                    f"{other.net_name} is drawn through the {rail.net_name} glyph "
                    f"at {rail.at.x:.2f},{rail.at.y:.2f}"
                )


def _text_box(label: Label) -> tuple[float, float, float, float]:
    """Where a piece of text is on paper, as both renderers draw it."""
    if label.kind in ("ref", "value"):
        box = _part_label_box(label)
        assert box is not None
        return box
    if label.kind in ("net", "rail"):
        return _net_name_box(label)
    width = _text_width(label.text, PIN_LABEL_MM)
    left = {"left": label.at.x, "centre": label.at.x - width / 2, "right": label.at.x - width}
    return left[label.anchor], label.at.y - PIN_LABEL_MM, left[label.anchor] + width, label.at.y


def _box_gap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return float((dx * dx + dy * dy) ** 0.5)


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_no_rail_glyph_meets_another_or_a_name(path: Path) -> None:
    """Every sheet, as the document has it and as Arrange draws it: no two glyphs' bars
    within half a track of each other, and no text on a glyph but a supply's own name past
    its bar. The densest packing of the old lanes hung one glyph a quarter of a millimetre
    under another -- C2's and LED1's grounds on the NE555 read as one smudge of six bars --
    while a name kept off the BARS could still sit in the box: "OUT" on U1's ground.

    BARS, not boxes, between two glyphs. A rail stands at its pin now, so two supplies on
    neighbouring pins of a connector start one pin apart, as they do on every schematic --
    J1's VCC over its GND on the NE555 -- and a ground under a pin whose own rail turns
    down beside it runs out a pin further first (``_rail_outs``). A box is what a WIRE is
    kept out of and spans the whole of its row; the bars use ``RAIL_BAR_REACH`` of it, and
    that is what two glyphs are held apart by."""
    for drawing in (drawing_for(path), _arranged(path)):
        glyphs = [(rail, rail_glyph_box(rail)) for rail in drawing.rails]
        for (a, _box_a), (b, _box_b) in itertools.combinations(glyphs, 2):
            gap = min(
                _gap(bar_a, bar_b)
                for bar_a in rail_glyph_bars(a)
                for bar_b in rail_glyph_bars(b)
            )
            assert gap >= TRACK_PITCH_MM / 2, (
                f"{a.net_name} at {a.at.x:.2f},{a.at.y:.2f} and {b.net_name} at "
                f"{b.at.x:.2f},{b.at.y:.2f} read as one glyph"
            )
        for rail, box in glyphs:
            for label in drawing.labels:
                if label.kind == "rail" and _own_name(label, rail):
                    continue  # a supply's own name, printed past its bar
                assert _box_gap(box, _text_box(label)) > 0, (
                    f"{label.kind} {label.text!r} prints on the {rail.net_name} glyph at "
                    f"{rail.at.x:.2f},{rail.at.y:.2f}"
                )


def _own_name(label: Label, rail) -> bool:  # type: ignore[no-untyped-def]
    """Whether ``label`` is the name ``_rail_names`` prints past this rail's bar, or beside it
    where the rail turned off a pin at a symbol's side."""
    return label.text == rail.net_name and (
        abs(label.at.x - rail.at.x) + abs(label.at.y - rail.at.y) < 1.5 * GRID_MM
    )


def _glyph_box(rail) -> tuple[float, float, float, float]:  # type: ignore[no-untyped-def]
    return rail_glyph_box(rail)


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_no_two_rail_glyphs_are_drawn_into_each_other(path: Path) -> None:
    """The test above keeps WIRES out of a glyph and says nothing about another glyph.

    A ground in the upper lane of a channel pointing down, and a power rail one lane below
    and one column across pointing up, met in the middle: on five sheets -- `nano-relay`
    among them -- a ground's bars were drawn inside a power symbol. Power takes the upper
    lane now, so the two point away from each other and their boxes cannot meet.
    """
    rails = drawing_for(path).rails
    for first in range(len(rails)):
        for second in range(first + 1, len(rails)):
            a, b = _glyph_box(rails[first]), _glyph_box(rails[second])
            meeting = (
                a[0] < b[2] - 1e-9 and b[0] < a[2] - 1e-9
                and a[1] < b[3] - 1e-9 and b[1] < a[3] - 1e-9
            )
            assert not meeting, (
                f"the {rails[first].net_name} glyph at {rails[first].at} and the "
                f"{rails[second].net_name} glyph at {rails[second].at} are drawn into each other"
            )


def test_the_glyph_can_never_reach_the_lane_beside_it() -> None:
    """The whole guarantee above rests on this, so it is asserted rather than assumed.

    Two runs the left-edge sweep separated are one track pitch apart. A glyph smaller than
    a pitch in both directions therefore cannot reach one; a glyph larger than a pitch
    would make the clearance depend on which lane happened to be free.
    """
    assert RAIL_GLYPH_MM < TRACK_PITCH_MM
    assert RAIL_GLYPH_DEPTH_MM < TRACK_PITCH_MM


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_the_same_document_draws_the_same_sheet(path: Path) -> None:
    """Every tie in the layout is broken by reference or net id, never by iteration order.

    Equality over the whole dataclass, not over a summary: a heuristic that reordered two
    symbols of equal barycentre would keep the same counts and the same bounding box.
    """
    document = load(path)
    assert build_schematic(document, REGISTRY) == build_schematic(document, REGISTRY)


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_everything_drawn_stays_on_the_sheet(path: Path) -> None:
    """``width``/``height`` are the sheet, so a rail that hung off the bottom of it would
    be clipped by any renderer that trusted them -- and both of ours do."""
    drawing = drawing_for(path)
    points = [point for start, end, _ in segments(drawing) for point in (start, end)]
    points += [rail.at for rail in drawing.rails]
    points += [symbol.at for symbol in drawing.symbols]
    points += [
        Point2(x=symbol.at.x + symbol.width, y=symbol.at.y + symbol.height)
        for symbol in drawing.symbols
    ]
    for point in points:
        assert -1e-9 <= point.x <= drawing.width + 1e-9
        assert -1e-9 <= point.y <= drawing.height + 1e-9


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_every_pin_the_netlist_names_is_reached(path: Path) -> None:
    """A node that is resolvable and silently undrawn would be the worst possible failure
    here: the sheet would show a circuit that is missing a connection the board has."""
    document = load(path)
    drawing = build_schematic(document, REGISTRY)
    anchors: dict[tuple[str, str], Point2] = {}
    for symbol in drawing.symbols:
        for pin in symbol.pins:
            anchors[(symbol.ref, pin.number)] = Point2(
                x=symbol.at.x + pin.at.x, y=symbol.at.y + pin.at.y
            )
    touched = {
        (round(point.x, 6), round(point.y, 6))
        for wire in drawing.wires
        for point in (wire.path[0], wire.path[-1])
    } | {(round(rail.path[0].x, 6), round(rail.path[0].y, 6)) for rail in drawing.rails}
    for net in document.nets:
        for node in net.nodes:
            anchor = anchors.get((node.component_ref, node.pin))
            if anchor is None:
                continue  # reported in notes; test_a_pin_that_does_not_exist_is_reported
            assert (round(anchor.x, 6), round(anchor.y, 6)) in touched, (
                f"{net.name}: {node.component_ref} pin {node.pin} has no run leaving it"
            )


# ---------------------------------------------------------------------------
# Rails
# ---------------------------------------------------------------------------


def test_ground_and_power_become_rails_and_signals_do_not() -> None:
    drawing = drawing_for(EXAMPLES_DIR / "ne555-astable.perf")
    assert {rail.net_class for rail in drawing.rails} <= {"ground", "power"}
    assert all(wire.net_class == "signal" for wire in drawing.wires)
    assert drawing.rails, "the fixture has a GND net; something should have railed"


def test_turning_rails_off_puts_the_ground_net_back_on_the_sheet_as_wire() -> None:
    """The option is the escape hatch for a four-part circuit where the glyphs are more
    ceremony than the sheet needs, and it has to actually change the drawing."""
    document = load(EXAMPLES_DIR / "ne555-astable.perf")
    plain = build_schematic(document, REGISTRY, SchematicOptions(rail_classes=frozenset()))
    assert not plain.rails
    assert any(wire.net_class == "ground" for wire in plain.wires)


def test_every_power_glyph_says_which_supply_it_is() -> None:
    """A power glyph is a bar on a stem, so two supplies drew two identical bars and which pin
    was on which could only be found by tracing wires back to the connector. Every power
    glyph now carries its net's name, just past the bar; a ground glyph says GND on its own
    and is left alone."""
    drawing = drawing_for(EXAMPLES_DIR / "ne555-astable.perf")
    names = [label for label in drawing.labels if label.kind == "rail"]
    assert any(rail.net_class == "power" for rail in drawing.rails)
    for rail in drawing.rails:
        over = [label for label in names if _own_name(label, rail)]
        if rail.net_class == "power":
            assert [label.text for label in over] == [rail.net_name], (
                f"the {rail.net_name} glyph at {rail.at} does not say which supply it is"
            )
        else:
            assert not over, "a ground glyph says GND already"


REAL_BOARDS_FOR_RAILS = sorted(EXAMPLES_DIR.glob("*.perf"))


@pytest.mark.parametrize("path", REAL_BOARDS_FOR_RAILS, ids=lambda path: path.stem)
def test_a_rail_stands_at_its_pin_upright(path: Path) -> None:
    """At the pin, on both kinds of sheet, and upright: out of a pin on a symbol's side at
    least a stub's length along its row, then half a pin pitch down for a ground and up for
    a supply, the glyph on the end pointing on. Turned on its side, as it first was, a
    ground did not read as one; turned up or down right at the pin, it stood on the next
    pin's lead."""
    doc = load(path)
    for drawing in (build_schematic(doc, REGISTRY), _arranged(path)):
        ends = {
            (round(symbol.at.x + pin.at.x, 6), round(symbol.at.y + pin.at.y, 6)): pin.side
            for symbol in drawing.symbols
            for pin in symbol.pins
        }
        assert drawing.rails
        for rail in drawing.rails:
            start = rail.path[0]
            side = ends[(round(start.x, 6), round(start.y, 6))]
            down = rail.net_class != "power"
            assert rail.direction == ("down" if down else "up")
            assert rail.at == rail.path[-1]
            if side in ("left", "right"):
                anchor, bend, end = rail.path
                out = bend.x - anchor.x if side == "right" else anchor.x - bend.x
                assert bend.y == anchor.y and out >= RAIL_STUB_MM - 1e-9
                assert out / GRID_MM == pytest.approx(round(out / GRID_MM))
                assert end.x == bend.x
                assert end.y - anchor.y == pytest.approx(RAIL_TURN_MM if down else -RAIL_TURN_MM)
            else:
                assert (side == "bottom") == down
                anchor, end = rail.path
                assert end.x == anchor.x
                assert end.y - anchor.y == pytest.approx(RAIL_STUB_MM if down else -RAIL_STUB_MM)


@pytest.mark.parametrize("side", ["left", "right", "top", "bottom"])
@pytest.mark.parametrize("net_class", ["ground", "power"])
def test_a_rail_on_any_pin_points_the_conventional_way(side: str, net_class: str) -> None:
    """A turned symbol puts a pin on its top or bottom, and a ground on a top pin still
    points down: past the stub, a step across and back, so the glyph hangs beside its own
    stub, never over it, and stays on the pin's own side of the symbol."""
    net = Net(id="n", name="GND" if net_class == "ground" else "+5V", net_class=net_class, nodes=())
    anchor = Point2(x=50.8, y=50.8)
    rail = _rail_at_pin(net, anchor, side)
    down = net_class == "ground"
    assert rail.direction == ("down" if down else "up")
    for p, q in itertools.pairwise(rail.path):
        assert p.x == q.x or p.y == q.y
    outward = {"left": (-1, 0), "right": (1, 0), "top": (0, -1), "bottom": (0, 1)}[side]
    # never back into the symbol: every point is on the pin's side of it
    for point in rail.path[1:]:
        assert (point.x - anchor.x) * outward[0] + (point.y - anchor.y) * outward[1] > 0
    x0, y0, x1, y1 = rail_glyph_box(rail)
    for p, q in itertools.pairwise(rail.path):
        if q == rail.at:
            continue
        assert not (
            min(p.x, q.x) < x1 - 1e-9 and max(p.x, q.x) > x0 + 1e-9
            and min(p.y, q.y) < y1 - 1e-9 and max(p.y, q.y) > y0 + 1e-9
        ), "the stub runs through its own glyph"


def test_a_rail_never_makes_two_parts_neighbours() -> None:
    """Rails are kept out of the layering graph on purpose.

    A ground net touching every part would otherwise make every part adjacent to every
    other, collapse the breadth-first layering into two columns and produce the exact
    hairball the glyphs exist to prevent -- arriving by the back door.
    """
    board = Board(
        type="pad-per-hole",
        cols=40,
        rows=40,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.9,
        drill_diameter=0.8,
    )
    parts = tuple(
        ComponentInstance(
            id=f"c{index}",
            ref=f"R{index}",
            value="1k",
            footprint_id="r-axial-3",
            anchor=HoleCoord(col=index * 4, row=0),
        )
        for index in range(1, 7)
    )
    everything_to_ground = Net(
        id="net-gnd",
        name="GND",
        net_class="ground",
        nodes=tuple(NetNode(component_ref=f"R{index}", pin="2") for index in range(1, 7)),
    )
    document = PerfDocument(
        meta=DocumentMeta(name="rails", created="", modified=""),
        board=board,
        components=parts,
        nets=(everything_to_ground,),
    )
    drawing = build_schematic(document, REGISTRY)
    # Six parts joined by nothing but ground: they get packed into a block, not strung out
    # in one column and not collapsed into one.
    columns = {round(symbol.at.x, 3) for symbol in drawing.symbols}
    rows = {round(symbol.at.y, 3) for symbol in drawing.symbols}
    assert len(columns) > 1 and len(rows) > 1
    assert len(drawing.rails) == 6
    assert not drawing.wires


# ---------------------------------------------------------------------------
# Symbols: what gets a shape, and which way round
# ---------------------------------------------------------------------------


def two_lead(footprint_id: str, *, polarized: bool, names: tuple[str | None, str | None]) -> Footprint:
    return Footprint(
        id=footprint_id,
        name=footprint_id,
        pins=(
            FootprintPin(number="1", d_col=0, d_row=0, name=names[0]),
            FootprintPin(number="2", d_col=2, d_row=0, name=names[1]),
        ),
        body_outline=(),
        body_height=2.0,
        body=BodySpec(archetype="axial-cylinder"),
        lead_diameter=0.6,
        polarized=polarized,
    )


def one_part_document(footprint_id: str) -> PerfDocument:
    board = Board(
        type="pad-per-hole",
        cols=20,
        rows=20,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.9,
        drill_diameter=0.8,
    )
    return PerfDocument(
        meta=DocumentMeta(name="one", created="", modified=""),
        board=board,
        components=(
            ComponentInstance(
                id="c1", ref="D1", value="", footprint_id=footprint_id, anchor=HoleCoord(col=1, row=1)
            ),
        ),
    )


def only_symbol(document: PerfDocument, lookup_footprint: Footprint) -> Symbol:
    drawing = build_schematic(
        document, lambda fp_id: lookup_footprint if fp_id == lookup_footprint.id else None
    )
    assert len(drawing.symbols) == 1
    return drawing.symbols[0]


def test_an_unnamed_polarised_two_lead_part_draws_pin_1_as_the_cathode() -> None:
    """The DO-41 convention, and the same one ``guide._polarity_note`` states in words.

    Pin 1 ends up on the LEFT, which is where the diode symbol puts its bar.
    """
    footprint = two_lead("d-do41", polarized=True, names=(None, None))
    symbol = only_symbol(one_part_document("d-do41"), footprint)
    assert symbol.kind == "diode"
    left = next(pin for pin in symbol.pins if pin.side == "left")
    assert left.number == "1"


def test_an_led_draws_its_cathode_on_the_bar_even_though_pin_1_is_the_anode() -> None:
    """The case a pin-1 convention gets wrong, and the reason the names are read first.

    ``led-5mm`` names its pins ``A`` and ``K``; the K is pin 2, so pin 2 is what has to end
    up on the left where the bar is drawn. A rule that trusted pin 1 would light the LED
    backwards on the bench and look perfectly fine on the screen.
    """
    real = standard_footprints()["led-5mm"]
    assert [pin.name for pin in real.pins] == ["A", "K"]
    symbol = only_symbol(one_part_document("led-5mm"), real)
    assert symbol.kind == "led"
    left = next(pin for pin in symbol.pins if pin.side == "left")
    assert left.number == "2", "the cathode (K) belongs on the barred end"


def test_an_electrolytic_draws_its_positive_lead_against_the_straight_plate() -> None:
    real = standard_footprints()["c-elec-d5-p2"]
    assert [pin.name for pin in real.pins] == ["+", "-"]
    symbol = only_symbol(one_part_document("c-elec-d5-p2"), real)
    assert symbol.kind == "polarised-capacitor"
    left = next(pin for pin in symbol.pins if pin.side == "left")
    assert left.name == "+"


def test_a_named_cathode_on_pin_1_still_lands_on_the_left() -> None:
    """Names beat the convention in both directions, not just the interesting one."""
    footprint = two_lead("d-named", polarized=True, names=("K", "A"))
    symbol = only_symbol(one_part_document("d-named"), footprint)
    left = next(pin for pin in symbol.pins if pin.side == "left")
    assert left.number == "1"


def test_a_to92_is_a_box_and_that_is_the_decision_not_an_omission() -> None:
    """The registry records no E/B/C for a TO-92, so nothing here may draw one.

    This is a regression guard on a deliberate refusal: the transistor symbol is the
    obvious thing to add, and adding it means asserting a lead assignment that no part of
    this codebase holds. If the registry ever gains pin names, this test is the place the
    change gets noticed.
    """
    real = standard_footprints()["to92"]
    assert all(pin.name is None for pin in real.pins)
    assert symbol_kind_for(real, len(real.pins)) == "box"


def test_a_to220_is_a_box_for_the_same_reason_and_the_tab_says_nothing() -> None:
    """The other refusal, and the one most likely to be argued with: a TO-220 is a
    regulator often enough that drawing one looks safe. It is also a transistor, a MOSFET
    and a bridge rectifier, and a 7805 and an LM317 do not even agree on which leg is
    which. The package is a heatsink tab, not a pinout."""
    real = standard_footprints()["to220"]
    assert all(pin.name is None for pin in real.pins)
    assert symbol_kind_for(real, len(real.pins)) == "box"


def test_a_tactile_switch_is_drawn_as_a_switch() -> None:
    """The one lead assignment a package really does make. Four legs in two pairs, the
    pair on each side bonded inside the part -- which is what the part IS rather than what
    a manufacturer chose, and the whole difference from a TO-92's base."""
    real = standard_footprints()["sw-tactile"]

    assert _switch_poles(real) == (("1", "2"), ("3", "4"))
    assert symbol_kind_for(real, len(real.pins)) == "switch"


@pytest.mark.parametrize("size", ["6x6", "12x12"])
def test_a_push_button_as_made_is_drawn_by_the_legs_it_joins(size) -> None:
    """Its strips run ACROSS the body, A on pins 1 and 3 and B on 2 and 4. Drawn by its
    columns it had 1 and 2, the two contacts, as one node on the left: a wire in on the left
    and out on the right was pins 1 and 3, a button pressed for ever."""
    real = get_footprint(f"sw-tactile-{size}")
    assert real is not None
    assert _switch_poles(real) == (("1", "3"), ("2", "4"))

    body = BUILDERS["switch"](
        tuple(PinSpec(number=pin.number, name=pin.name) for pin in real.pins), real
    )
    sides = {(pin.side, pin.name) for pin in body.pins}
    assert sides == {("left", "A"), ("right", "B")}


def test_both_legs_of_a_switch_pole_are_drawn_and_meet() -> None:
    """All four have to be there -- a net can be wired to any of them -- and the two of a
    pair have to arrive at one point, or somebody wires across a pair that is already
    shorted and wonders why the switch does nothing."""
    real = standard_footprints()["sw-tactile"]
    body = BUILDERS["switch"](
        tuple(PinSpec(number=pin.number, name=pin.name) for pin in real.pins), real
    )

    assert [(pin.number, pin.side) for pin in body.pins] == [
        ("1", "left"),
        ("2", "left"),
        ("3", "right"),
        ("4", "right"),
    ]
    # The two leads of a pole share their last vertex, which is the join.
    left_leads = [
        shape.points[-1]
        for shape in body.shapes
        if shape.kind == "polyline" and len(shape.points) == 3 and shape.points[0].x == 0.0
    ]
    assert len(left_leads) == 2 and left_leads[0] == left_leads[1]


def test_a_four_pin_part_that_is_not_two_bonded_pairs_is_a_box() -> None:
    """The helper refuses to guess, and the refusal has to reach the drawing."""
    scattered = dataclasses.replace(
        standard_footprints()["sw-tactile"],
        id="sw-odd",
        pins=tuple(
            FootprintPin(number=str(n + 1), d_col=n, d_row=0) for n in range(4)
        ),
    )

    assert _switch_poles(scattered) is None
    assert symbol_kind_for(scattered, 4) == "box"


def test_a_relay_is_a_coil_and_a_contact_block() -> None:
    """Which side is the winding is the COUNT -- two pins along one side -- and that much
    is true of every relay this tool can hold a footprint for."""
    real = standard_footprints()["relay-spdt"]

    assert _relay_sides(real) == (("1", "2"), ("3", "4", "5"))
    assert symbol_kind_for(real, len(real.pins)) == "relay"


def test_the_relay_symbol_never_says_which_contact_is_the_common_one() -> None:
    """Songle and Omron disagree about it on packages of the same outline, so a sheet that
    named one would be a board built normally-closed when it was meant to be
    normally-open -- and it would look right the whole way. The contacts are numbered leads
    out of a block, and the numbers are drawn, or the refusal is not honest."""
    document = PerfDocument(
        meta=DocumentMeta(name="relay", created="", modified=""),
        board=Board(
            type="pad-per-hole",
            cols=20,
            rows=20,
            pitch=2.54,
            thickness=1.6,
            material="FR4",
            pad_diameter=1.9,
            drill_diameter=0.8,
        ),
        parts=(SchematicPart(id="p1", ref="K1", value="", footprint_id="relay-spdt"),),
    )
    drawing = build_schematic(document, REGISTRY)

    symbol = drawing.symbols[0]
    assert symbol.kind == "relay"
    assert all(pin.name is None for pin in symbol.pins)
    printed = {label.text for label in drawing.labels if label.kind == "pin"}
    assert printed == {"1", "2", "3", "4", "5"}


def test_a_part_with_no_two_pin_side_is_not_a_relay() -> None:
    both_pairs = dataclasses.replace(
        standard_footprints()["relay-spdt"],
        id="relay-dpst",
        pins=(
            FootprintPin(number="1", d_col=0, d_row=0),
            FootprintPin(number="2", d_col=0, d_row=2),
            FootprintPin(number="3", d_col=5, d_row=0),
            FootprintPin(number="4", d_col=5, d_row=2),
        ),
    )

    assert _relay_sides(both_pairs) is None
    assert symbol_kind_for(both_pairs, 4) == "box"


def test_a_two_terminal_archetype_with_the_wrong_pin_count_falls_back_to_a_box() -> None:
    """A resistor shape has exactly two places to attach a wire. A third pin would have
    nowhere to go, and dropping it silently is the failure mode this guard exists for."""
    resistor = standard_footprints()["r-axial-3"]
    assert symbol_kind_for(resistor, 2) == "resistor"
    assert symbol_kind_for(resistor, 3) == "box"
    assert symbol_kind_for(None, 2) == "box"


def test_a_dip_numbers_down_the_left_and_up_the_right() -> None:
    """DIP order is not a style choice: it is how the package is numbered, so it is the
    only ordering that lets a pin read off this sheet be found on the part."""
    real = standard_footprints()["dip-8"]
    symbol = only_symbol(one_part_document("dip-8"), real)
    assert symbol.kind == "ic"
    left = [pin.number for pin in symbol.pins if pin.side == "left"]
    right = [pin.number for pin in symbol.pins if pin.side == "right"]
    assert left == ["1", "2", "3", "4"]
    assert right == ["8", "7", "6", "5"]
    top_right = min((pin for pin in symbol.pins if pin.side == "right"), key=lambda pin: pin.at.y)
    assert top_right.number == "8"


def test_a_header_keeps_all_its_pins_on_one_side() -> None:
    """An eight-way strip split across two sides of a box is drawn as two four-ways."""
    real = standard_footprints()["hdr-1x8"]
    symbol = only_symbol(one_part_document("hdr-1x8"), real)
    assert symbol.kind == "connector"
    assert {pin.side for pin in symbol.pins} == {"left"}


def test_a_potentiometer_puts_the_wiper_on_pin_2() -> None:
    """The one assumption in the module the registry does not back, pinned so that it is a
    decision on the record rather than something a reader has to infer from the geometry."""
    real = standard_footprints()["pot-3"]
    symbol = only_symbol(one_part_document("pot-3"), real)
    assert symbol.kind == "potentiometer"
    wiper = next(pin for pin in symbol.pins if pin.number == "2")
    ends = [pin for pin in symbol.pins if pin.number != "2"]
    assert wiper.at.y < min(pin.at.y for pin in ends), "the wiper enters above the body"


# ---------------------------------------------------------------------------
# Completeness
# ---------------------------------------------------------------------------


def test_every_body_archetype_maps_to_a_symbol() -> None:
    """Adding a body to the registry must fail here rather than quietly drawing the new
    part as a box -- which is what a ``dict.get`` with a default would have done."""
    assert set(get_args(BodyArchetype)) == set(_KIND_BY_ARCHETYPE)


def test_every_symbol_kind_has_a_builder() -> None:
    assert set(get_args(SymbolKind)) == set(BUILDERS)


def test_every_symbol_kind_is_reachable_from_the_registry_or_deliberately_is_not() -> None:
    """Every kind either something in the 61 footprints asks for, or is the fallback.

    Catches a kind that was written, given a builder, and then never wired to an
    archetype -- code that looks tested because the builder has a test and is dead.
    """
    reachable = {symbol_kind_for(fp, len(fp.pins)) for fp in standard_footprints().values()}
    # ...or a part can DECLARE it. Those kinds are out of the registry's reach on purpose
    # -- no package knows which of its legs is the gate -- and every one of them is drawn
    # from a part declaring it in ``test_part_pinout.py``, which is the other way in.
    reachable |= set(get_args(PartSymbol))
    # ...or its value says so, which is all a light sensor and a thermistor have.
    reachable |= {sensor_kind(value, "box", 2) for value in ("GL5528", "NTC", "Speaker 8R", "Piezo disc", "Electret microphone")}
    # ...or its lugs carry a plug's names.
    reachable.add(jack_kind("", "box", ["T", "S"]))
    unreachable = set(get_args(SymbolKind)) - reachable
    assert unreachable == set(), f"no footprint in the registry ever draws {sorted(unreachable)}"


# ---------------------------------------------------------------------------
# What cannot be drawn is said, not dropped
# ---------------------------------------------------------------------------


def test_a_part_nothing_defines_is_drawn_and_reported() -> None:
    board = Board(
        type="pad-per-hole",
        cols=20,
        rows=20,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.9,
        drill_diameter=0.8,
    )
    document = PerfDocument(
        meta=DocumentMeta(name="missing", created="", modified=""),
        board=board,
        nets=(
            Net(
                id="net-1",
                name="OUT",
                nodes=(NetNode(component_ref="U9", pin="1"), NetNode(component_ref="R4", pin="2")),
            ),
        ),
    )
    drawing = build_schematic(document, REGISTRY)
    assert {symbol.ref for symbol in drawing.symbols} == {"U9", "R4"}
    assert all(symbol.unplaced and symbol.undefined for symbol in drawing.symbols)
    assert any("neither on the board nor in the design" in note for note in drawing.notes)


def test_a_part_in_the_design_is_drawn_as_itself_and_is_not_a_complaint() -> None:
    """The schematic-first case, and the state every circuit is in while it is drawn.

    A part in ``doc.parts`` has a footprint, so it gets its own symbol and its own pins
    rather than a two-pin box built out of whatever the netlist mentioned. And it produces
    NO note: on a sheet being captured every part is unplaced, and a note apiece would
    bury the ones that mean something.
    """
    board = Board(
        type="pad-per-hole",
        cols=20,
        rows=20,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.9,
        drill_diameter=0.8,
    )
    document = PerfDocument(
        meta=DocumentMeta(name="design", created="", modified=""),
        board=board,
        parts=(
            SchematicPart(id="part-1", ref="C4", value="100nF", footprint_id="c-disc-p2"),
            SchematicPart(id="part-2", ref="U2", value="NE555", footprint_id="dip-8"),
        ),
        nets=(
            Net(
                id="net-1",
                name="TRIG",
                nodes=(NetNode(component_ref="C4", pin="1"), NetNode(component_ref="U2", pin="2")),
            ),
        ),
    )
    drawing = build_schematic(document, REGISTRY)
    by_ref = {symbol.ref: symbol for symbol in drawing.symbols}

    assert by_ref["C4"].kind == "capacitor"
    assert by_ref["C4"].value == "100nF"
    assert by_ref["U2"].kind == "ic"
    # Eight, from the footprint -- not the one pin the net happens to name.
    assert len(by_ref["U2"].pins) == 8
    assert all(symbol.unplaced and not symbol.undefined for symbol in drawing.symbols)
    assert drawing.notes == ()
    assert drawing.wires, "the two parts are wired to each other"


def test_placing_a_part_changes_nothing_about_the_circuit_it_draws() -> None:
    """The sheet is a picture of the DESIGN, so moving a part onto the board must not
    change which symbol it is, what it is called or what it is wired to -- only the flag
    that says where it lives."""
    board = Board(
        type="pad-per-hole",
        cols=20,
        rows=20,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.9,
        drill_diameter=0.8,
    )
    part = SchematicPart(id="part-1", ref="R5", value="220", footprint_id="r-axial-3")
    design = PerfDocument(
        meta=DocumentMeta(name="either way", created="", modified=""),
        board=board,
        parts=(part,),
    )
    laid_out = PerfDocument(
        meta=design.meta,
        board=board,
        components=(
            ComponentInstance(
                id=part.id,
                ref=part.ref,
                value=part.value,
                footprint_id=part.footprint_id,
                anchor=HoleCoord(col=3, row=3),
            ),
        ),
    )
    before = build_schematic(design, REGISTRY).symbols[0]
    after = build_schematic(laid_out, REGISTRY).symbols[0]

    assert (before.ref, before.value, before.kind) == (after.ref, after.value, after.kind)
    assert before.pins == after.pins
    assert before.unplaced and not after.unplaced


def test_a_pin_that_the_footprint_does_not_have_is_reported() -> None:
    board = Board(
        type="pad-per-hole",
        cols=20,
        rows=20,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.9,
        drill_diameter=0.8,
    )
    document = PerfDocument(
        meta=DocumentMeta(name="extra", created="", modified=""),
        board=board,
        components=(
            ComponentInstance(
                id="c1", ref="R1", value="", footprint_id="r-axial-3", anchor=HoleCoord(col=1, row=1)
            ),
        ),
        nets=(
            Net(id="net-1", name="OUT", nodes=(NetNode(component_ref="R1", pin="7"),)),
        ),
    )
    drawing = build_schematic(document, REGISTRY)
    assert any("does not have" in note for note in drawing.notes)
    assert any("is not on the sheet" in note for note in drawing.notes)


def test_an_empty_document_draws_nothing_and_says_so() -> None:
    board = Board(
        type="pad-per-hole",
        cols=10,
        rows=10,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.9,
        drill_diameter=0.8,
    )
    drawing = build_schematic(
        PerfDocument(meta=DocumentMeta(name="", created="", modified=""), board=board), REGISTRY
    )
    assert drawing.symbols == ()
    assert drawing.notes and "Nothing to draw" in drawing.notes[0]


def _ways_out(drawing: SchematicDrawing, net_id: str, x: float, y: float) -> set[str]:
    """Which ways one net's drawn wires leave the point (x, y): "+x", "-y" and so on. A
    wire passing through leaves two ways, one ending there one, and two wires laid along
    the same line leave the same way -- the count is of what a reader sees."""
    ways: set[str] = set()
    for wire in drawing.wires:
        if wire.net_id != net_id:
            continue
        for a, b in itertools.pairwise(wire.path):
            for there in (a, b):
                on = (
                    min(a.x, b.x) - 1e-6 <= x <= max(a.x, b.x) + 1e-6
                    and min(a.y, b.y) - 1e-6 <= y <= max(a.y, b.y) + 1e-6
                )
                if not on or (abs(there.x - x) < 1e-6 and abs(there.y - y) < 1e-6):
                    continue
                if abs(a.x - b.x) < 1e-6:
                    ways.add("+y" if there.y > y else "-y")
                elif abs(a.y - b.y) < 1e-6:
                    ways.add("+x" if there.x > x else "-x")
    return ways


@pytest.mark.parametrize(
    ("name", "count"),
    [("ne555-astable", 3), ("lm317-supply", 10), ("atmega328-relay", 6), ("relay-and-supply", 5)],
)
def test_a_dot_is_where_three_ways_of_one_net_meet(name: str, count: int) -> None:
    """The sheet drawn for you lays each connection pin to pin, and one net's wires share a
    line; where one leaves it is a T that no three wire ENDS meet at, and every one of them
    went without a dot (A7) -- a reader could not tell the join from a crossing. The counts
    were taken by eye on each sheet before the fix, by somebody else. A dot where a wire
    only turns a corner would claim a join that is a bend, so every dot has three ways out."""
    drawing = drawing_for(EXAMPLES_DIR / f"{name}.perf")
    assert len(drawing.junctions) == count
    for junction in drawing.junctions:
        ways = _ways_out(drawing, junction.net_id, junction.at.x, junction.at.y)
        assert len(ways) >= 3, (junction, ways)


def test_two_wires_of_one_net_crossing_in_the_middle_carry_no_dot() -> None:
    """A crossing is not a join, even within one net: the dot is the only way a reader
    tells the two apart."""
    from perfboard_studio.schematic import Wire, _junctions_of

    across = Wire(net_id="n", net_name="N", net_class="signal",
                  path=(Point2(x=0.0, y=5.0), Point2(x=10.0, y=5.0)))
    down = Wire(net_id="n", net_name="N", net_class="signal",
                path=(Point2(x=5.0, y=0.0), Point2(x=5.0, y=10.0)))
    assert _junctions_of([across, down]) == ()
    # Ending on the other's middle, it is a T, and that is a dot.
    onto = Wire(net_id="n", net_name="N", net_class="signal",
                path=(Point2(x=5.0, y=0.0), Point2(x=5.0, y=5.0)))
    assert [j.at for j in _junctions_of([across, onto])] == [Point2(x=5.0, y=5.0)]
    # Two laid along one line and parting: one dot, where they part, none where they start.
    bend = Wire(net_id="n", net_name="N", net_class="signal",
                path=(Point2(x=0.0, y=5.0), Point2(x=6.0, y=5.0), Point2(x=6.0, y=9.0)))
    assert [j.at for j in _junctions_of([across, bend])] == [Point2(x=6.0, y=5.0)]


# ---------------------------------------------------------------------------
# The whole sheet, frozen
# ---------------------------------------------------------------------------

#: Two boards, chosen to cover between them nine of the ten symbol kinds and all three net
#: classes: the NE555 brings the DIP and a power rail, the LM317 supply brings the diode,
#: the electrolytic, the potentiometer and a part drawn as a box.
FROZEN = ("ne555-astable", "lm317-supply")


def dump(drawing: SchematicDrawing) -> str:
    """The sheet as readable text: what is on it, where, in the order it was built.

    Two decimals is finer than a change anybody would make on purpose and coarse enough
    that a platform whose libm rounds the last bit differently still agrees.
    """
    lines = [f"sheet {drawing.width:.2f} x {drawing.height:.2f}"]
    for symbol in drawing.symbols:
        flag = " UNDEFINED" if symbol.undefined else (" UNPLACED" if symbol.unplaced else "")
        lines.append(
            f"symbol {symbol.ref} {symbol.kind} {symbol.footprint_id} "
            f"at {symbol.at.x:.2f},{symbol.at.y:.2f} "
            f"size {symbol.width:.2f}x{symbol.height:.2f} value={symbol.value!r}{flag}"
        )
        for pin in symbol.pins:
            lines.append(
                f"    pin {pin.number} name={pin.name!r} {pin.side} "
                f"{pin.at.x:.2f},{pin.at.y:.2f}"
            )
    for wire in drawing.wires:
        path = " -> ".join(f"{point.x:.2f},{point.y:.2f}" for point in wire.path)
        lines.append(f"wire {wire.net_name} [{wire.net_class}] {path}")
    for rail in drawing.rails:
        path = " -> ".join(f"{point.x:.2f},{point.y:.2f}" for point in rail.path)
        lines.append(f"rail {rail.net_name} [{rail.net_class}] {rail.direction} {path}")
    for junction in drawing.junctions:
        lines.append(f"junction {junction.net_id} {junction.at.x:.2f},{junction.at.y:.2f}")
    for mark in drawing.no_connects:
        lines.append(f"no-connect {mark.ref}.{mark.pin} {mark.at.x:.2f},{mark.at.y:.2f}")
    for label in drawing.labels:
        lines.append(
            f"label [{label.kind}/{label.anchor}] {label.at.x:.2f},{label.at.y:.2f} {label.text}"
        )
    for net_id, label in drawing.quiet_names:
        lines.append(f"quiet {net_id} {label.at.x:.2f},{label.at.y:.2f} {label.text}")
    for note in drawing.notes:
        lines.append(f"note {note}")
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("stem", FROZEN)
def test_the_sheet_is_the_sheet_that_was_blessed(stem: str) -> None:
    produced = dump(drawing_for(EXAMPLES_DIR / f"{stem}.perf"))
    expected_path = EXPECTED_DIR / f"{stem}.txt"

    if os.environ.get("PERFBOARD_STUDIO_BLESS_SCHEMATIC"):
        EXPECTED_DIR.mkdir(exist_ok=True)
        # An explicit LF, the way `test_guide_golden` already writes its own. The
        # repository is LF everywhere, and a bless run on Windows would otherwise put
        # CRLF into a file every other platform leaves alone.
        expected_path.write_text(produced, encoding="utf-8", newline="\n")
        pytest.skip(f"blessed {expected_path.name}")

    assert expected_path.exists(), (
        f"{expected_path} is missing. Run with PERFBOARD_STUDIO_BLESS_SCHEMATIC=1 to create it."
    )
    expected = expected_path.read_text(encoding="utf-8")
    if produced != expected:
        diff = list(
            difflib.unified_diff(
                expected.splitlines(), produced.splitlines(), "blessed", "produced", lineterm=""
            )
        )
        shown = "\n".join(diff[:DIFF_LINES])
        more = f"\n... and {len(diff) - DIFF_LINES} more lines" if len(diff) > DIFF_LINES else ""
        pytest.fail(f"{expected_path.name} changed:\n{shown}{more}")


def test_the_frozen_boards_still_cover_what_they_were_chosen_for() -> None:
    """The two dumps were picked to exercise nine kinds between them. A footprint change
    that quietly reduced that would leave the goldens passing and covering less."""
    kinds: set[SymbolKind] = set()
    classes: set[str] = set()
    for stem in FROZEN:
        drawing = drawing_for(EXAMPLES_DIR / f"{stem}.perf")
        kinds |= {symbol.kind for symbol in drawing.symbols}
        classes |= {rail.net_class for rail in drawing.rails}
        classes |= {wire.net_class for wire in drawing.wires}
    assert len(kinds) >= 9, sorted(kinds)
    assert classes == {"ground", "power", "signal"}


# ---------------------------------------------------------------------------
# Symbols somebody positioned
# ---------------------------------------------------------------------------
#
# The sheet is still DERIVED. What doc.sheet carries is a CELL per part, which is what
# lets the layout keep every millimetre -- and therefore keep the guarantee that wires run
# only in the channels between symbols, so no wire can cross one. A position in millimetres
# would have handed that away.


def _at(document, ref: str, x: float, y: float, rotation: int = 0, mirrored: bool = False):
    """The document with one symbol pinned to a place on the sheet.

    ONE PLACEMENT IS ENOUGH TO MAKE THE SHEET HAND-DRAWN, which is the rule these tests are
    mostly about: with anything in ``doc.sheet`` nothing is laid out, so every other symbol
    is parked at the right-hand edge until it is given a place of its own.
    """
    target = next((p for p in document.parts if p.ref == ref), None) or next(
        (c for c in document.components if c.ref == ref), None
    )
    assert target is not None, ref
    return dataclasses.replace(
        document,
        sheet=(
            *document.sheet,
            SymbolPlacement(
                id=target.id, at=Point2(x=x, y=y), rotation=rotation, mirrored=mirrored
            ),
        ),
    )


def test_a_sheet_nobody_has_drawn_on_is_still_laid_out() -> None:
    """The half that must not change. Every imported netlist and every fresh document gets
    the derived sheet, which is what keeps "open it and look at it" free."""
    drawing = build_schematic(load(GOLDEN_DIR / "ne555.perf"), REGISTRY)

    assert drawing.symbols
    assert not any(symbol.positioned for symbol in drawing.symbols)
    assert drawing.wires, "the layout routed nothing"


def test_a_symbol_goes_exactly_where_it_was_put() -> None:
    document = load(GOLDEN_DIR / "ne555.perf")
    moved = _at(document, "U1", 50.8, 25.4)

    symbol = next(s for s in build_schematic(moved, REGISTRY).symbols if s.ref == "U1")

    assert (symbol.at.x, symbol.at.y) == (50.8, 25.4)
    assert symbol.positioned


def test_one_position_makes_the_whole_sheet_hand_drawn() -> None:
    """There is no half-arranged sheet. A layout that arranged twenty symbols around one
    somebody had placed would move the twenty every time the one moved."""
    document = load(GOLDEN_DIR / "ne555.perf")

    drawing = build_schematic(_at(document, "U1", 50.8, 25.4), REGISTRY)

    placed = [s for s in drawing.symbols if s.positioned]
    parked = [s for s in drawing.symbols if not s.positioned]
    assert [s.ref for s in placed] == ["U1"]
    assert parked, "everything else should be parked at the edge"
    # ...and parked past the right-hand edge of what IS placed, not on top of it.
    assert all(s.at.x > 50.8 for s in parked)


def test_a_turned_symbol_swaps_its_box_and_carries_its_pins_round() -> None:
    """Nothing in the transform knows what the symbol IS: a resistor, a relay and a 40-pin
    box all turn by the same arithmetic."""
    document = load(GOLDEN_DIR / "ne555.perf")
    upright = next(
        s for s in build_schematic(_at(document, "U1", 25.4, 25.4), REGISTRY).symbols
        if s.ref == "U1"
    )
    turned = next(
        s
        for s in build_schematic(_at(document, "U1", 25.4, 25.4, rotation=90), REGISTRY).symbols
        if s.ref == "U1"
    )

    assert (turned.width, turned.height) == (upright.height, upright.width)
    assert turned.rotation == 90
    # Every pin is still inside the box it belongs to, which is the property that breaks
    # first when a transform is wrong.
    for pin in turned.pins:
        assert -0.01 <= pin.at.x <= turned.width + 0.01
        assert -0.01 <= pin.at.y <= turned.height + 0.01
    # ...and a pin that pointed left now points up.
    sides = {pin.number: pin.side for pin in turned.pins}
    upright_sides = {pin.number: pin.side for pin in upright.pins}
    left = next(number for number, side in upright_sides.items() if side == "left")
    assert sides[left] == "top"


def test_a_mirrored_symbol_swaps_its_pins_left_for_right() -> None:
    document = load(GOLDEN_DIR / "ne555.perf")
    plain = next(
        s for s in build_schematic(_at(document, "U1", 25.4, 25.4), REGISTRY).symbols
        if s.ref == "U1"
    )
    flipped = next(
        s
        for s in build_schematic(
            _at(document, "U1", 25.4, 25.4, mirrored=True), REGISTRY
        ).symbols
        if s.ref == "U1"
    )

    assert (flipped.width, flipped.height) == (plain.width, plain.height)
    swapped = {"left": "right", "right": "left"}
    for pin in plain.pins:
        other = next(p for p in flipped.pins if p.number == pin.number)
        assert other.side == swapped[pin.side]


def test_a_pin_nobody_drew_a_wire_to_is_joined_by_name() -> None:
    """The second way of connecting, and the sheet needs it to be usable: a reset line
    reaching six parts drawn as six wires crosses the whole page."""
    document = load(GOLDEN_DIR / "ne555.perf")

    drawing = build_schematic(_at(document, "U1", 25.4, 25.4), REGISTRY)

    names = {label.text for label in drawing.labels if label.kind == "net"}
    signal_nets = {
        net.name
        for net in document.nets
        if net.net_class == "signal" and len(net.nodes) > 1
    }
    assert signal_nets <= names, "a net nobody drew is not named anywhere on the sheet"


def test_ground_and_power_stay_rail_glyphs_on_a_hand_drawn_sheet() -> None:
    """A label saying GND eleven times is the hairball the glyphs exist to prevent."""
    document = load(GOLDEN_DIR / "ne555.perf")

    drawing = build_schematic(_at(document, "U1", 25.4, 25.4), REGISTRY)

    assert drawing.rails
    assert all(rail.net_class in ("ground", "power") for rail in drawing.rails)


def test_a_drawn_wire_is_used_and_its_pins_are_not_named() -> None:
    """A wire carries no net id: which net it belongs to is whichever net holds both of its
    ends, looked up every time."""
    document = load(GOLDEN_DIR / "ne555.perf")
    net = next(n for n in document.nets if n.net_class == "signal" and len(n.nodes) >= 2)
    a, b = net.nodes[0], net.nodes[1]
    drawn = dataclasses.replace(
        _at(document, "U1", 25.4, 25.4),
        sheet_wires=(
            SheetWire(a=a, b=b, path=(Point2(x=0.0, y=0.0), Point2(x=10.0, y=0.0))),
        ),
    )

    drawing = build_schematic(drawn, REGISTRY)

    on_that_net = [w for w in drawing.wires if w.net_id == net.id]
    assert any(len(w.path) >= 2 for w in on_that_net)
    # Both ends were moved onto the pins they belong to -- a symbol that moves takes its
    # wires with it.
    ends = {(w.path[0].x, w.path[0].y) for w in on_that_net}
    anchor = pin_position(drawing, a.component_ref, a.pin)
    assert anchor is not None
    assert (anchor.x, anchor.y) in ends


def test_a_wire_whose_pins_are_no_longer_on_one_net_is_not_drawn() -> None:
    """What is connected is doc.nets. A wire left over from a connection somebody removed
    stops being drawn rather than quietly asserting a join that no longer exists."""
    document = load(GOLDEN_DIR / "ne555.perf")
    stale = dataclasses.replace(
        _at(document, "U1", 25.4, 25.4),
        sheet_wires=(
            SheetWire(
                a=NetNode(component_ref="U1", pin="1"),
                b=NetNode(component_ref="U1", pin="8"),
                path=(Point2(x=0.0, y=0.0), Point2(x=10.0, y=0.0)),
            ),
        ),
    )
    joined = {
        frozenset((n.component_ref, n.pin) for n in net.nodes) for net in document.nets
    }
    assert not any({("U1", "1"), ("U1", "8")} <= pair for pair in joined)

    drawing = build_schematic(stale, REGISTRY)

    assert not any(
        w.path[0] == Point2(x=0.0, y=0.0) and w.path[-1] == Point2(x=10.0, y=0.0)
        for w in drawing.wires
    )


def test_a_note_reaches_the_drawing_untouched() -> None:
    document = load(GOLDEN_DIR / "ne555.perf")
    noted = dataclasses.replace(
        document,
        sheet_notes=(
            SheetNote(
                id="n1",
                kind="text",
                at=Point2(x=5.0, y=5.0),
                to=Point2(x=5.0, y=5.0),
                text="oscillator",
            ),
        ),
    )

    drawing = build_schematic(noted, REGISTRY)

    assert [(n.kind, n.text) for n in drawing.annotations] == [("text", "oscillator")]


def test_the_same_document_draws_the_same_sheet_however_it_was_arranged() -> None:
    """Every tie is broken by reference. A sheet that rearranged itself between runs would
    be unblessable, and worse, unrecognisable."""
    moved = _at(_at(load(GOLDEN_DIR / "ne555.perf"), "U1", 25.4, 25.4), "R1", 76.2, 50.8)
    assert build_schematic(moved, REGISTRY) == build_schematic(moved, REGISTRY)


def test_a_symbol_is_found_for_a_point_on_the_sheet() -> None:
    """``symbol_at`` is answered from the drawing's OUTPUT -- a second implementation of
    the column arithmetic in the view would be a second thing to keep in step."""
    drawing = build_schematic(load(GOLDEN_DIR / "ne555.perf"), REGISTRY)
    for symbol in drawing.symbols:
        centre = Point2(x=symbol.at.x + symbol.width / 2, y=symbol.at.y + symbol.height / 2)
        found = symbol_at(drawing, centre)
        assert found is not None and found.ref == symbol.ref


def test_a_pin_is_found_by_where_it_is() -> None:
    drawing = build_schematic(load(GOLDEN_DIR / "ne555.perf"), REGISTRY)
    symbol = next(s for s in drawing.symbols if s.ref == "U1")
    pin = symbol.pins[0]
    where = Point2(x=symbol.at.x + pin.at.x, y=symbol.at.y + pin.at.y)

    assert pin_at(drawing, where, 1.2) == ("U1", pin.number)
    assert pin_position(drawing, "U1", pin.number) == where


def test_everything_a_user_puts_on_the_sheet_lands_on_the_grid() -> None:
    """One place rounds a sheet position, so a symbol dropped by the panel and a wire drawn
    by it land on the same lattice."""
    assert snap_to_grid(Point2(x=1.0, y=1.0)) == Point2(x=0.0, y=0.0)
    assert snap_to_grid(Point2(x=2.0, y=-2.0)) == Point2(x=2.54, y=-2.54)




# ---------------------------------------------------------------------------
# Freezing a sheet keeps its drawing
# ---------------------------------------------------------------------------

REAL_BOARDS = [*sorted(EXAMPLES_DIR.glob("*.perf")), GOLDEN_DIR / "ne555.perf"]


def _frozen(doc: PerfDocument, drawing: SchematicDrawing) -> PerfDocument:
    """``doc`` as the window freezes it on the first edit: every symbol where the drawing
    has it, snapped to the grid as ``MainWindow._sheet_placements`` snaps it, and the
    drawing's wires as drawn wires."""
    ids = {part.ref: part.id for part in circuit_parts(doc)}  # every board's, as the window freezes
    return dataclasses.replace(
        doc,
        sheet=tuple(
            SymbolPlacement(
                id=ids[s.ref], at=snap_to_grid(s.at), rotation=s.rotation, mirrored=s.mirrored
            )
            for s in drawing.symbols
            if s.ref in ids
        ),
        sheet_wires=wires_as_drawn(drawing, doc),
    )


def _runs(drawing: SchematicDrawing) -> set[tuple[str, tuple[float, float], tuple[float, float]]]:
    runs = set()
    for wire in drawing.wires:
        for start, end in zip(wire.path, wire.path[1:], strict=False):
            a, b = (round(start.x, 6), round(start.y, 6)), (round(end.x, 6), round(end.y, 6))
            if a != b:
                runs.add((wire.net_name, min(a, b), max(a, b)))
    return runs


@pytest.mark.parametrize("path", REAL_BOARDS, ids=lambda path: path.stem)
def test_freezing_a_sheet_keeps_every_wire_and_every_name(path: Path) -> None:
    """Moving one symbol freezes the sheet, and a frozen sheet draws only the wires
    somebody drew -- so the first nudge used to turn every connection on the page into a
    label, and read as all of them having been cut. The freeze now keeps the drawing: the
    same runs, line for line, the same dots and one name per net as before.

    Twice: as the sheet is drawn, where a chip's nets are said by name at its pins and must
    come through the freeze as they were; and with every net wired (``name_nets_at=0``),
    where nothing at all may turn into a label."""
    doc = dataclasses.replace(load(path), sheet=(), sheet_wires=())
    for options in (DEFAULT_SCHEMATIC_OPTIONS, dataclasses.replace(DEFAULT_SCHEMATIC_OPTIONS, name_nets_at=0)):
        derived = build_schematic(doc, REGISTRY, options)
        drawn = build_schematic(_frozen(doc, derived), REGISTRY, options)

        assert _runs(drawn) == _runs(derived)
        assert len(drawn.junctions) == len(derived.junctions)
        assert sorted(label.text for label in drawn.labels if label.kind == "net") == sorted(
            label.text for label in derived.labels if label.kind == "net"
        )
        if not options.name_nets_at:
            assert all(wire.ends is not None for wire in drawn.wires), "nothing turned into a label"


@pytest.mark.parametrize("path", REAL_BOARDS, ids=lambda path: path.stem)
def test_a_turned_symbol_has_its_rails_and_names_at_its_turned_pins(path: Path) -> None:
    """Every rail and every name said at a pin starts at a pin as the symbol is DRAWN. The
    hand-drawn sheet turned each body and then read the pins the netlist was resolved
    against, which were the unturned ones: on the NE555 with R1 stood upright, VCC's rail
    started where R1's pin 1 would be lying down, beside the body (``_hand_drawn_sheet``)."""
    doc = dataclasses.replace(load(path), sheet=(), sheet_wires=())
    frozen = _frozen(doc, build_schematic(doc, REGISTRY))
    for turn in (90, 180, 270):
        turned = dataclasses.replace(
            frozen,
            sheet=tuple(
                dataclasses.replace(p, rotation=turn, mirrored=index % 2 == 1)
                for index, p in enumerate(frozen.sheet)
            ),
        )
        drawing = build_schematic(turned, REGISTRY)
        pins = {
            (round(s.at.x + pin.at.x, 6), round(s.at.y + pin.at.y, 6))
            for s in drawing.symbols
            for pin in s.pins
        }
        for rail in drawing.rails:
            start = (round(rail.path[0].x, 6), round(rail.path[0].y, 6))
            assert start in pins, f"{rail.net_name}'s rail starts off every pin, turned {turn}"
        for wire in drawing.wires:
            start = (round(wire.path[0].x, 6), round(wire.path[0].y, 6))
            assert start in pins, f"{wire.net_name} starts off every pin, turned {turn}"


@pytest.mark.parametrize("path", REAL_BOARDS, ids=lambda path: path.stem)
def test_dragging_the_first_symbol_moves_no_other(path: Path) -> None:
    """The report: on a sheet drawn for you, dragging the first symbol made every symbol
    move. The drag is drawn live by ``drawing_after_move`` with only the symbol being
    dragged, and on a sheet nobody had frozen yet that one placement was the whole sheet:
    every other symbol had no place of its own and was parked past the right-hand edge
    until the drop froze them back. A sheet not frozen yet now starts from where it is
    drawn, so while the drag is going every other symbol stays where it was."""
    doc = dataclasses.replace(load(path), sheet=(), sheet_wires=())
    derived = build_schematic(doc, REGISTRY)
    ids = {part.ref: part.id for part in circuit_parts(doc)}
    first = next(s for s in derived.symbols if s.ref in ids)
    dragged = SymbolPlacement(
        id=ids[first.ref],
        at=snap_to_grid(Point2(x=first.at.x + 3 * GRID_MM, y=first.at.y + 2 * GRID_MM)),
        rotation=first.rotation,
        mirrored=first.mirrored,
    )

    live = drawing_after_move(doc, REGISTRY, [dragged], wires_as_drawn(derived, doc))

    was = {s.ref: (s.at, s.rotation, s.mirrored) for s in derived.symbols if s.ref != first.ref}
    now = {s.ref: (s.at, s.rotation, s.mirrored) for s in live.symbols if s.ref != first.ref}
    assert now == was
    assert next(s.at for s in live.symbols if s.ref == first.ref) == dragged.at


@pytest.mark.parametrize("path", REAL_BOARDS, ids=lambda path: path.stem)
def test_a_freeze_moves_no_rail(path: Path) -> None:
    """The sheet drawn for you ran every rail to a lane of its own between two rows, and
    the first edit froze it into the hand-drawn kind, which draws a rail at its pin: every
    +5V and GND on the page changed shape under the user's first click. Both kinds draw it
    at the pin now (``_rail_at_pin``), and the freeze keeps every rail, its name and every
    wire -- the test above -- exactly where they were."""
    doc = dataclasses.replace(load(path), sheet=(), sheet_wires=())
    derived = build_schematic(doc, REGISTRY)
    drawn = build_schematic(_frozen(doc, derived), REGISTRY)
    assert derived.rails
    assert sorted(drawn.rails, key=repr) == sorted(derived.rails, key=repr)
    assert sorted(
        (label for label in drawn.labels if label.kind == "rail"), key=repr
    ) == sorted((label for label in derived.labels if label.kind == "rail"), key=repr)
    assert {s.ref: s.at for s in drawn.symbols} == {s.ref: s.at for s in derived.symbols}


@pytest.mark.parametrize("path", REAL_BOARDS, ids=lambda path: path.stem)
def test_a_freeze_moves_no_name(path: Path) -> None:
    """The sheet drawn for you named a net over its trunk and the hand-drawn kind over the
    longest wire somebody drew, each with different things kept out of its way, so the
    first click on a sheet moved 13 names on four of the examples that nobody had touched.
    Both name every net by one rule now (``_name_nets``): every net's name, and every name
    said at a pin, is where it was -- the printed ones and the ones held back for a lit net
    alike."""
    doc = dataclasses.replace(load(path), sheet=(), sheet_wires=())
    derived = build_schematic(doc, REGISTRY)
    drawn = build_schematic(_frozen(doc, derived), REGISTRY)

    def names(drawing: SchematicDrawing) -> list[Label]:
        return sorted((label for label in drawing.labels if label.kind == "net"), key=repr)

    def quiet(drawing: SchematicDrawing) -> list[tuple[str, Label]]:
        return sorted(drawing.quiet_names, key=repr)

    assert names(derived) or quiet(derived)
    assert names(drawn) == names(derived)
    assert quiet(drawn) == quiet(derived)


@pytest.mark.parametrize("path", REAL_BOARDS, ids=lambda path: path.stem)
@pytest.mark.parametrize("frozen", [False, True], ids=["derived", "frozen"])
def test_a_wire_is_named_only_where_the_board_ends(path: Path, frozen: bool) -> None:
    """Every wired net was named over its longest run, so atmega328-relay printed 39 names
    and a wire's name said nothing the wire did not. A net drawn as a wire has its name
    printed only where it reaches a connector, a jack, a cell or a part off the board, and
    every other wired net's name is held back for the panel to show while the net is lit.
    Names said at a pin are untouched: there the name is the connection."""
    doc = dataclasses.replace(load(path), sheet=(), sheet_wires=())
    drawing = build_schematic(doc, REGISTRY)
    if frozen:
        drawing = build_schematic(_frozen(doc, drawing), REGISTRY)
    kinds = {symbol.ref: symbol for symbol in drawing.symbols}

    def leaves(net: Net) -> bool:
        return any(
            kinds[node.component_ref].kind in ("connector", "jack", "battery")
            or (kinds[node.component_ref].footprint_id or "").startswith("wire-")
            for node in net.nodes
            if node.component_ref in kinds
        )

    by_name = {net.name: net for net in doc.nets}
    held = {by_name[label.text].id for _, label in drawing.quiet_names}
    assert all(not leaves(by_name[label.text]) for _, label in drawing.quiet_names)
    assert all(net_id == by_name[label.text].id for net_id, label in drawing.quiet_names)
    said = collections.Counter(label.text for label in drawing.labels if label.kind == "net")
    for name, count in said.items():
        # Printed once over a wire where the board ends, or said at two pins or more.
        assert leaves(by_name[name]) or count > 1, name
        assert by_name[name].id not in held, name


def test_a_name_held_back_is_not_printed() -> None:
    """The exports read ``labels`` alone: a name held for a lit net never reaches paper."""
    drawing = build_schematic(load(EXAMPLES_DIR / "atmega328-relay.perf"), REGISTRY)
    held = {label.text for _, label in drawing.quiet_names}
    assert {"Q1_BASE", "COIL", "VRAW", "AIN0", "RESET"} <= held
    assert not held & {label.text for label in drawing.labels if label.kind == "net"}


@pytest.mark.parametrize("path", REAL_BOARDS, ids=lambda path: path.stem)
def test_a_freeze_moves_no_symbol(path: Path) -> None:
    """The first edit snaps every symbol to the grid, and the sheet drawn for you put them
    a fraction of a step off it -- a column as wide as its text, a narrow body centred in
    a wide one, a switch half a step shorter than its row -- so on atmega328-relay all 24
    symbols moved by up to a millimetre on the first click and 51 of its 79 runs were laid
    again. The layout now keeps to whole steps, to the very float the snap makes."""
    doc = dataclasses.replace(load(path), sheet=(), sheet_wires=())
    for symbol in build_schematic(doc, REGISTRY).symbols:
        assert snap_to_grid(symbol.at) == symbol.at, symbol.ref


def test_a_frozen_symbol_that_moves_takes_its_wires_with_it() -> None:
    """The point of keeping them as DRAWN wires: after the freeze a symbol moved away
    drags the ends of its wires along instead of leaving its pins to be joined by name."""
    doc = dataclasses.replace(load(EXAMPLES_DIR / "lm317-supply.perf"), sheet=(), sheet_wires=())
    frozen = _frozen(doc, build_schematic(doc, REGISTRY))
    moved_id = frozen.sheet[0].id
    shifted = tuple(
        dataclasses.replace(p, at=Point2(x=p.at.x + 4 * GRID_MM, y=p.at.y + 2 * GRID_MM))
        if p.id == moved_id
        else p
        for p in frozen.sheet
    )
    drawing = build_schematic(dataclasses.replace(frozen, sheet=shifted), REGISTRY)

    symbol = next(s for s in drawing.symbols if s.at == shifted[0].at)
    pins = {Point2(x=symbol.at.x + pin.at.x, y=symbol.at.y + pin.at.y) for pin in symbol.pins}
    ends = {point for wire in drawing.wires for point in (wire.path[0], wire.path[-1])}
    wired = {pin for pin in pins if pin in ends}
    assert wired, "the moved symbol's pins still have their wires"
    assert all(wire.ends is not None for wire in drawing.wires)
    for wire in drawing.wires:
        for start, end in zip(wire.path, wire.path[1:], strict=False):
            assert start.x == end.x or start.y == end.y, "and every run is still square"


def test_a_freeze_draws_only_connections_the_netlist_already_has() -> None:
    """``symbol.move`` carries the wires of a freeze, and drawing is all it may do with them:
    a wire between two pins no net joins is refused rather than made into a connection."""
    from perfboard_studio.command import CommandBus, CommandContext
    from perfboard_studio.commands import (
        MoveSymbolsPayload,
        create_document_id_generator,
        create_standard_registry,
    )

    doc = dataclasses.replace(load(EXAMPLES_DIR / "lm317-supply.perf"), sheet=(), sheet_wires=())
    drawing = build_schematic(doc, REGISTRY)
    frozen = _frozen(doc, drawing)
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    kept = bus.dispatch(
        "symbol.move", MoveSymbolsPayload(placements=frozen.sheet, wires=frozen.sheet_wires)
    )
    assert kept.ok, kept.message
    assert bus.document.nets == doc.nets
    assert bus.document.sheet_wires == frozen.sheet_wires

    stray = SheetWire(
        a=NetNode(component_ref="R1", pin="1"),
        b=NetNode(component_ref="LED1", pin="1"),
        path=(Point2(x=0.0, y=0.0), Point2(x=10.0, y=0.0)),
    )
    if not any(stray.a in n.nodes and stray.b in n.nodes for n in doc.nets):
        refused = bus.dispatch(
            "symbol.move", MoveSymbolsPayload(placements=frozen.sheet[:1], wires=(stray,))
        )
        assert not refused.ok and refused.code == "not-one-net"


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_no_two_labels_overlap_at_their_size_on_the_sheet(path: Path) -> None:
    """Every pair, not only a net name against the rest: references and values too.

    At their size on the sheet -- the size the exports draw them at. Zoomed out the panel
    draws text larger than this so it can be read, and leaves out what would then collide
    (``viewsch.visible_labels``); that is the panel's to do, and this is what makes it
    only ever a question of zoom."""
    drawing = drawing_for(path)
    texts = [
        (net_label_box(label) if label.kind in ("net", "rail") else part_label_box(label), label)
        for label in drawing.labels
        if label.kind != "pin"
    ]
    for index, (box, label) in enumerate(texts):
        for other, other_label in texts[index + 1 :]:
            overlapping = (
                box[0] < other[2] and other[0] < box[2] and box[1] < other[3] and other[1] < box[3]
            )
            assert not overlapping, (
                f"{path.stem}: the {label.kind} {label.text} and the "
                f"{other_label.kind} {other_label.text} overlap"
            )


#: The example boards with a symbol big enough for its nets to be said by name, and that
#: symbol: an ATmega328 and an Arduino Nano.
NAMED_AT_PINS = {"atmega328-relay": "U1", "nano-relay": "A1"}


@pytest.mark.parametrize("stem, chip", NAMED_AT_PINS.items())
def test_a_chips_nets_are_said_by_name_at_its_pins(stem: str, chip: str) -> None:
    """Block layout wires a chip's local clusters directly instead of turning every pin into
    a stub label; any net that is named stays clear of every other wire."""
    drawing = drawing_for(EXAMPLES_DIR / f"{stem}.perf")
    symbol = next(s for s in drawing.symbols if s.ref == chip)
    assert len(symbol.pins) >= DEFAULT_SCHEMATIC_OPTIONS.name_nets_at
    anchors = {Point2(x=symbol.at.x + pin.at.x, y=symbol.at.y + pin.at.y) for pin in symbol.pins}
    chip_wires = [
        wire for wire in drawing.wires if wire.path[0] in anchors or wire.path[-1] in anchors
    ]
    assert chip_wires
    assert any(wire.ends is not None for wire in chip_wires)
    chip_nets = {wire.net_name for wire in chip_wires}
    for name in [label for label in drawing.labels if label.kind == "net" and label.text in chip_nets]:
        box = net_label_box(name)
        for start, end, what in segments(drawing):
            if what == f"wire {name.text}":
                continue
            assert not box_meets_segment(box, start, end), f"{name.text}'s name meets {what}"


def test_with_no_threshold_every_net_is_wired() -> None:
    """``name_nets_at=0`` wires even cross-hub nets that default auto-layout leaves to
    names between blocks."""
    board = load(EXAMPLES_DIR / "ne555-astable.perf").board
    doc = PerfDocument(
        meta=DocumentMeta(name="two-hubs", created="", modified=""),
        board=board,
        components=(
            ComponentInstance(id="c-u1", ref="U1", value="IC1", footprint_id="dip-8", anchor=HoleCoord(2, 2)),
            ComponentInstance(id="c-u2", ref="U2", value="IC2", footprint_id="dip-8", anchor=HoleCoord(12, 2)),
        ),
        nets=(
            Net(
                id="net-bus",
                name="BUS",
                net_class="signal",
                nodes=(NetNode("U1", "3"), NetNode("U2", "6")),
            ),
        ),
    )
    named = build_schematic(doc, REGISTRY)
    wired = build_schematic(doc, REGISTRY, dataclasses.replace(DEFAULT_SCHEMATIC_OPTIONS, name_nets_at=0))
    assert all(wire.ends is None for wire in named.wires)
    assert all(wire.ends is not None for wire in wired.wires)
    assert len(wired.wires) == 1


def _arranged(path: Path) -> SchematicDrawing:
    """The sheet as Arrange the Sheet draws it: whatever was placed or drawn, forgotten."""
    return build_schematic(dataclasses.replace(load(path), sheet=(), sheet_wires=()), REGISTRY)


def _lines_of(drawing: SchematicDrawing) -> list[tuple[str, tuple[Point2, ...]]]:
    """Every line on a sheet with its net: wires, and each rail's stub and bars."""
    lines = [(wire.net_id, wire.path) for wire in drawing.wires]
    for rail in drawing.rails:
        lines.append((rail.net_id, rail.path))
        lines.extend((rail.net_id, bar) for bar in rail_glyph_bars(rail))
    return lines


def _gap(a: tuple[Point2, Point2], b: tuple[Point2, Point2]) -> float:
    """How far apart two axis-aligned segments are, 0 where they meet."""
    (p, q), (r, s) = a, b
    dx = max(0.0, max(min(p.x, q.x), min(r.x, s.x)) - min(max(p.x, q.x), max(r.x, s.x)))
    dy = max(0.0, max(min(p.y, q.y), min(r.y, s.y)) - min(max(p.y, q.y), max(r.y, s.y)))
    return float((dx * dx + dy * dy) ** 0.5)


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_a_rail_glyph_keeps_clear_of_every_other_nets_line(path: Path) -> None:
    """Nothing is drawn THROUGH a glyph (the test above); this is how close one may come.

    The bars reached the whole width of the box the layout clears, so the wire in the next
    vertical track passed a tenth of a grid from a bar's end -- on every sheet with a rail,
    and J1's +V on the NE555 arranged read as joined to N4 beside it. They reach
    ``RAIL_BAR_REACH`` of the box across now, as they always did along it, which leaves a
    pitch less that much of the box between a bar and any other net's line.
    """
    drawing = _arranged(path)
    least = TRACK_PITCH_MM - RAIL_BAR_REACH * max(RAIL_GLYPH_MM, RAIL_GLYPH_DEPTH_MM)
    lines = _lines_of(drawing)
    for rail in drawing.rails:
        for bar in rail_glyph_bars(rail):
            for net, line in lines:
                if net == rail.net_id:
                    continue
                for segment in itertools.pairwise(line):
                    assert _gap(bar, segment) >= least - 1e-6, (
                        f"the {rail.net_name} glyph at {rail.at.x:.2f},{rail.at.y:.2f} is "
                        f"{_gap(bar, segment) / GRID_MM:.2f} grid from a line of another net"
                    )


@pytest.mark.parametrize("path", ALL_BOARDS, ids=lambda path: path.stem)
def test_a_supplys_name_prints_on_no_line(path: Path) -> None:
    """On paper, at the size the layout reserved: a power rail's name over its bar meets no
    line of any net. (On screen, where text is held at a readable size, the panel leaves a
    name out while it would -- ``tests/test_sheet_look.py``.)"""
    drawing = _arranged(path)
    lines = _lines_of(drawing)
    for label in drawing.labels:
        if label.kind != "rail":
            continue
        x0, y0, x1, y1 = _net_name_box(label)
        for _net, line in lines:
            for p, q in itertools.pairwise(line):
                meets = (
                    min(p.x, q.x) <= x1 and max(p.x, q.x) >= x0
                    and min(p.y, q.y) <= y1 and max(p.y, q.y) >= y0
                )
                assert not meets, f"{label.text} at {label.at} prints on a line"


def test_a_value_moves_off_a_lead_that_leaves_the_bottom_of_its_body() -> None:
    """A regulator's ground or adjust lead leaves the bottom of its body straight through
    the line its value is printed on, so the value moves right, clear of the lead; turned
    upside down, that lead leaves the top centre, so the reference moves to top-right.
    A turned two-pin part puts both its reference and its value beside its body instead."""
    from perfboard_studio.schematic import VALUE_LEAD_GAP_MM

    reg_doc = load(EXAMPLES_DIR / "lm317-supply.perf")
    reg_doc = dataclasses.replace(
        reg_doc,
        components=tuple(
            dataclasses.replace(c, symbol="regulator") if c.ref == "U1" else c
            for c in reg_doc.components
        ),
    )
    upright_reg = build_schematic(_at(reg_doc, "U1", 25.4, 25.4, rotation=0), REGISTRY)
    u1 = next(s for s in upright_reg.symbols if s.ref == "U1")
    u1_val = next(
        label for label in upright_reg.labels
        if label.kind == "value" and label.text == u1.value
        and abs(label.at.y - (u1.at.y + u1.height + 0.4 * GRID_MM)) < 1e-6
    )
    bottom = [u1.at.x + p.at.x for p in u1.pins if p.side == "bottom"]
    assert len(bottom) == 1
    # It STARTS there: the panel holds the text larger than this, and centred on the room
    # the layout gave it, it grew back over the lead and the ground on the end of it.
    assert u1_val.anchor == "left"
    assert u1_val.at.x == pytest.approx(bottom[0] + VALUE_LEAD_GAP_MM)

    inverted_reg = build_schematic(_at(reg_doc, "U1", 25.4, 25.4, rotation=180), REGISTRY)
    u1_inv = next(s for s in inverted_reg.symbols if s.ref == "U1")
    u1_ref = next(label for label in inverted_reg.labels if label.kind == "ref" and label.text == "U1")
    assert u1_ref.anchor == "left"
    assert u1_ref.at.x > u1_inv.at.x + u1_inv.width

    document = load(GOLDEN_DIR / "ne555.perf")
    for rotation in (0, 90):
        drawing = build_schematic(_at(document, "R1", 25.4, 25.4, rotation=rotation), REGISTRY)
        symbol = next(s for s in drawing.symbols if s.ref == "R1")
        ref = next(label for label in drawing.labels if label.kind == "ref" and label.text == "R1")
        value = next(
            label for label in drawing.labels
            if label.kind == "value" and label.text == symbol.value
            and abs(label.at.x - ref.at.x) < 1e-6
        )
        if rotation == 0:
            assert ref.anchor == "centre"
            assert value.anchor == "centre"
            assert value.at.x == pytest.approx(symbol.at.x + symbol.width / 2)
        else:
            assert ref.anchor == "left"
            assert value.anchor == "left"
            assert ref.at.x == pytest.approx(symbol.at.x + symbol.width + 0.75 * GRID_MM)
            assert value.at.x == pytest.approx(symbol.at.x + symbol.width + 0.75 * GRID_MM)


@pytest.mark.parametrize("path", REAL_BOARDS, ids=lambda path: path.stem)
@pytest.mark.parametrize("rotation", [90, 270])
def test_a_turned_two_pin_parts_labels_cross_no_wire_or_rail_glyph(
    path: Path, rotation: int
) -> None:
    """When two-pin parts are stood vertically on a sheet, their references and values sit
    beside their bodies rather than over their top and bottom leads, so no reference or
    value box crosses a drawn wire or a rail glyph."""
    doc = dataclasses.replace(load(path), sheet=(), sheet_wires=())
    base = build_schematic(doc, REGISTRY)
    ids = {part.ref: part.id for part in circuit_parts(doc)}
    two_pin = {
        s.ref
        for s in base.symbols
        if len(s.pins) == 2 and s.kind not in ("ic", "connector", "box", "relay")
    }
    assert two_pin
    sheet = tuple(
        SymbolPlacement(
            id=ids[s.ref],
            at=snap_to_grid(s.at),
            rotation=rotation if s.ref in two_pin else 0,
            mirrored=False,
        )
        for s in base.symbols
        if s.ref in ids
    )
    drawing = build_schematic(dataclasses.replace(doc, sheet=sheet, sheet_wires=()), REGISTRY)
    lines = _lines_of(drawing)
    for label in drawing.labels:
        if label.kind not in ("ref", "value"):
            continue
        box = part_label_box(label)
        for _net, line in lines:
            for start, end in itertools.pairwise(line):
                assert not box_meets_segment(box, start, end), (
                    f"{path.stem} ({rotation} deg): {label.kind} {label.text} at {label.at} "
                    f"crosses a wire or rail glyph"
                )


@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize("rotation", [90, 180, 270])
@pytest.mark.parametrize(("kind", "upright"), [("motor", 1), ("battery", 1), ("jack", 1)])
def test_a_letter_and_a_minus_are_not_turned_with_their_symbol(
    kind: SymbolKind, upright: int, rotation: Rotation, mirrored: bool
) -> None:
    """A motor under a supply had an M lying on its side, and a battery's minus stood up as a one."""
    names = ("A", "B") if kind == "motor" else ("+", "-")
    pins = tuple(PinSpec(number=str(at + 1), name=name) for at, name in enumerate(names))
    body = BUILDERS[kind](pins, None)
    turned = _orient_body(body, rotation, mirrored)

    def drawn(one: SymbolBody) -> list[list[tuple[float, float]]]:
        return [[(round(p.x - shape.points[0].x, 6), round(p.y - shape.points[0].y, 6)) for p in shape.points]
                for shape in one.shapes if shape.upright]

    assert drawn(turned) == drawn(body) and len(drawn(body)) == upright
