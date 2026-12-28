"""A row of LEDs, each with the resistor it hangs from, laid out as somebody would by hand.

The placer sees parts, not what they are for: eight LEDs on a shift register come out wherever
their wires are shortest, and a running light runs all over the board. This hands it each such group
as ONE part -- the LEDs side by side in the order of their names, every resistor standing behind its
own -- and gives back where that puts every part. The placer itself is not told: to it a row is a
wide part with many pins, turned and moved like any other.

A group is three LEDs or more of one size that share a net, each with a resistor of its own on its
other lead and nothing else there. Where the row finds no room the parts are placed one by one, as
they always were.

A board has no way up, but what stands on it may: where a display came out on its head, or a row counts
backwards, the whole layout is turned half round (``_the_right_way_up``), which leaves every wire as long
as it was.

Pure, like the rest of the engine.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from .command import CommandContext
from .commands import (
    PartPlacement,
    PlacePartsPayload,
    create_document_id_generator,
    place_parts,
)
from .connectivity import FootprintLookup
from .geometry import transform_offset
from .leadwiring import kind_of
from .model import (
    Footprint,
    FootprintPin,
    HoleCoord,
    NetNode,
    PerfDocument,
    Point2,
    Rotation,
    SchematicPart,
)
from .placer import (
    DEFAULT_PLACEMENT_OPTIONS,
    DesignPlacement,
    Mapper,
    PlacementOptions,
    _conflicts_by_part,
    place_design,
)
from .stripboard import board_joins_holes

#: Fewer than this are not a row: a power light and a status light belong where they are used.
LEAST = 3
#: Displays that stand on the board itself, and how each is turned where its figures are upright. A digit
#: has its pins along its top and its bottom, and its footprint, as every ``-ccw`` one, down its two sides:
#: it reads upright where pin 1 is at the bottom left.
_UPRIGHT: dict[str, Rotation] = {
    "ssd1306-i2c-gnd-vcc": 0, "ssd1306-i2c-vcc-gnd": 0, "sh1106-i2c-gnd-vcc": 0, "sh1106-i2c-vcc-gnd": 0, "lcd-1602": 0,
    "sa56-11": 270, "sc56-11": 270, "ca56-12": 270, "cc56-12": 270}
_PITCH = 2.54


@dataclass(frozen=True, slots=True)
class _Member:
    part: SchematicPart
    footprint: Footprint
    #: Where its anchor stands from the first LED's resistor lead, in holes, and how it is turned.
    d_col: int
    d_row: int
    rotation: Rotation


@dataclass(frozen=True, slots=True)
class LightRow:
    ref: str
    members: tuple[_Member, ...]


def light_rows(doc: PerfDocument, lookup: FootprintLookup, most: int = 0) -> tuple[LightRow, ...]:
    """The rows there are in what waits to be placed, none longer than ``most`` where that is given."""
    parts = {part.ref: part for part in doc.parts}
    nets = {node: net for net in doc.nets for node in net.nodes}
    groups: dict[tuple[str, str, str], list[_Light]] = {}
    for part in doc.parts:
        led = lookup(part.footprint_id)
        if led is None or not led.body_outline or led.body.archetype != "led-round" or len(led.pins) != 2:
            continue
        ends = [NetNode(part.ref, pin.number) for pin in led.pins]
        for own, shared in (ends, ends[::-1]):
            net, common = nets.get(own), nets.get(shared)
            if net is None or common is None or len(net.nodes) != 2 or net.id == common.id:
                continue
            end = next((node for node in net.nodes if node != own), own)
            resistor = parts.get(end.component_ref)
            shape = lookup(resistor.footprint_id) if resistor is not None else None
            if resistor is not None and shape is not None and shape.body.archetype == "axial-cylinder" and len(shape.pins) == 2:
                groups.setdefault((common.id, led.id, shape.id), []).append(
                    _Light(part, led, own.pin, resistor, shape, end.pin))
                break
    rows = []
    for found in groups.values():
        found.sort(key=lambda one: _in_order(one.led.ref))
        size = len(found) if not most else -(-len(found) // -(-len(found) // most))
        if size < LEAST:
            continue
        rows += [LightRow(some[0].led.ref, _members(some))
                 for at in range(0, len(found), size) if (some := found[at:at + size])]
    return tuple(rows)


@dataclass(frozen=True, slots=True)
class _Light:
    led: SchematicPart
    led_shape: Footprint
    #: The lead its resistor is on, and the resistor's end there.
    led_pin: str
    resistor: SchematicPart
    resistor_shape: Footprint
    resistor_pin: str


def _in_order(ref: str) -> tuple[str, int]:
    number = re.search(r"\d+$", ref)
    return (ref[: number.start()], int(number[0])) if number else (ref, 0)


def _members(found: list[_Light]) -> tuple[_Member, ...]:
    led, resistor = found[0].led_shape, found[0].resistor_shape
    members = []
    for place, one in enumerate(found):
        # The lead with the resistor on it is on the left of every LED, and the resistor goes down
        # from under it.
        turn = _turn_for(led, one.led_pin, lambda col, row: col < 0 or row < 0)
        stand = _turn_for(resistor, one.resistor_pin, lambda col, row: row < 0 or col != 0)
        own, end = _at(led, one.led_pin, turn), _at(resistor, one.resistor_pin, stand)
        left, right, _top, bottom = _outline(led, turn)
        near = _outline(resistor, stand)[2]
        step = math.ceil((right - left) / _PITCH - 1e-6)
        behind = math.ceil((bottom / _PITCH - own[1]) - (near / _PITCH - end[1]) - 1e-6)
        members += [
            _Member(one.led, led, place * step - own[0], -own[1], turn),
            _Member(one.resistor, resistor, place * step - end[0], behind - end[1], stand)]
    return tuple(members)


def _turn_for(shape: Footprint, pin: str, wrong: Callable[[int, int], bool]) -> Rotation:
    """How a part of two leads is turned for the other one to lie on the side it should of ``pin``."""
    other = next(one.number for one in shape.pins if one.number != pin)
    turns: tuple[Rotation, ...] = (0, 90, 180, 270)
    for turn in turns:
        (col, row), (far, line) = _at(shape, pin, turn), _at(shape, other, turn)
        if not wrong(far - col, line - row):
            return turn
    return 0


def _at(shape: Footprint, pin: str, rotation: Rotation) -> tuple[int, int]:
    return _turned(next(one for one in shape.pins if one.number == pin), rotation)


def _turned(pin: FootprintPin, rotation: Rotation) -> tuple[int, int]:
    col, row = transform_offset(pin.d_col, pin.d_row, rotation, False)
    return int(col), int(row)


def _outline(shape: Footprint, rotation: Rotation) -> tuple[float, float, float, float]:
    """Left, right, top and bottom of its courtyard from its anchor, in mm."""
    points = [transform_offset(point.x, point.y, rotation, False) for point in shape.body_outline]
    xs, ys = [x for x, _ in points], [y for _, y in points]
    return min(xs), max(xs), min(ys), max(ys)


def _as_one(row: LightRow) -> tuple[Footprint, dict[NetNode, NetNode]]:
    """The row as a part of its own, and which of its pins each lead has become. Its first pin is on
    the hole its members are told from."""
    pins, renamed, corners = [], {}, []
    for member in row.members:
        for pin in member.footprint.pins:
            col, line = _turned(pin, member.rotation)
            name = f"{member.part.ref}.{pin.number}"
            pins.append(FootprintPin(name, member.d_col + col, member.d_row + line))
            renamed[NetNode(member.part.ref, pin.number)] = NetNode(row.ref, name)
        left, right, top, bottom = _outline(member.footprint, member.rotation)
        corners += [(member.d_col * _PITCH + x, member.d_row * _PITCH + y) for x in (left, right) for y in (top, bottom)]
    pins.sort(key=lambda pin: (pin.d_col, pin.d_row) != (0, 0))
    x0, x1 = min(x for x, _ in corners), max(x for x, _ in corners)
    y0, y1 = min(y for _, y in corners), max(y for _, y in corners)
    first = row.members[0].footprint
    return replace(
        first, id=f"row-of-leds-{row.ref}", pins=tuple(pins),
        body_outline=(Point2(x0, y0), Point2(x1, y0), Point2(x1, y1), Point2(x0, y1)),
    ), renamed


def place_design_in_rows(
    doc: PerfDocument, lookup: FootprintLookup, options: PlacementOptions = DEFAULT_PLACEMENT_OPTIONS,
    should_stop: Callable[[], bool] | None = None, mapper: Mapper | None = None,
) -> DesignPlacement:
    """``placer.place_design`` with the LEDs of each group in a row, or in two or more where the
    board is too small for one, or as that would have it where there is no room for any."""
    if board_joins_holes(doc.board):
        # Every hole of a strip is one wire: there the strips say where a resistor can lie.
        return place_design(doc, lookup, options, should_stop, mapper)
    longest = max(doc.board.cols, doc.board.rows)
    tried: set[tuple[int, ...]] = set()
    for most in (0, 5, 4):
        rows = light_rows(doc, lookup, most)
        sizes = tuple(len(row.members) for row in rows)
        if not rows or sizes in tried or any(_length(row) > longest for row in rows):
            continue
        tried.add(sizes)
        placed = _placed(doc, rows, lookup, options, should_stop, mapper)
        if placed is not None:
            return _the_right_way_up(doc, placed, rows, lookup)
    return _the_right_way_up(doc, place_design(doc, lookup, options, should_stop, mapper), (), lookup)


def _the_right_way_up(
    doc: PerfDocument, placed: DesignPlacement, rows: tuple[LightRow, ...], lookup: FootprintLookup,
) -> DesignPlacement:
    """The same layout turned half round where more of it is read that way. One with anything on the
    board before it stays as it is, and so does one whose board is not the same both ways round."""
    if doc.components or doc.conductors or not placed.placements:
        return placed
    at = {one.id: one for one in placed.placements}
    # A display counts for more than any row there is room for.
    turned = sum({0: -100, 180: 100}.get(((at[part.id].rotation or 0) - _UPRIGHT[kind]) % 360, 0) for part in doc.parts
                 if part.id in at and (kind := kind_of(part)) in _UPRIGHT)
    for row in rows:
        first, last = (at[row.members[k].part.id].anchor for k in (0, -1))
        turned += 1 if (first.row, first.col) > (last.row, last.col) else -1
    if turned <= 0:
        return placed
    cols, lines = doc.board.cols - 1, doc.board.rows - 1
    placements = tuple(
        replace(one, anchor=HoleCoord(cols - one.anchor.col, lines - one.anchor.row), rotation=_TURNS[((one.rotation or 0) + 180) % 360])
        for one in placed.placements)
    document = place_parts.apply(
        doc, PlacePartsPayload(placements=placements), CommandContext(next_id=create_document_id_generator(doc)))
    if len(_conflicts_by_part(document, lookup)) > len(_conflicts_by_part(placed.document, lookup)):
        return placed
    return replace(placed, placements=placements, document=document, plan=None)


@dataclass(frozen=True, slots=True)
class _WithRows:
    """The footprints there are, and each row as one. A class and not a function inside another:
    the window hands it to the processes that place, and one of those cannot be sent."""

    made: Mapping[str, Footprint]
    lookup: FootprintLookup

    def __call__(self, id_: str) -> Footprint | None:
        return self.made.get(id_) or self.lookup(id_)


def _length(row: LightRow) -> int:
    cols = [member.d_col + _turned(pin, member.rotation)[0] for member in row.members for pin in member.footprint.pins]
    return max(cols) - min(cols) + 1


def _placed(
    doc: PerfDocument, rows: tuple[LightRow, ...], lookup: FootprintLookup, options: PlacementOptions,
    should_stop: Callable[[], bool] | None, mapper: Mapper | None,
) -> DesignPlacement | None:
    """Everything on the board with these rows whole, or None where that leaves a part out."""
    made: dict[str, Footprint] = {}
    renamed: dict[NetNode, NetNode] = {}
    of: dict[str, LightRow] = {}
    inside = {member.part.id for row in rows for member in row.members}
    parts = [part for part in doc.parts if part.id not in inside]
    for row in rows:
        footprint, names = _as_one(row)
        made[footprint.id] = footprint
        renamed |= names
        first = row.members[0].part
        of[first.id] = row
        parts.append(replace(first, footprint_id=footprint.id, pin_names=(), pin_roles=()))
    whole = replace(doc, parts=tuple(parts), nets=tuple(
        replace(net, nodes=tuple(renamed.get(node, node) for node in net.nodes)) for net in doc.nets))
    placed = place_design(whole, _WithRows(made, lookup), options, should_stop, mapper)
    if placed.unplaced:
        return None
    out: list[PartPlacement] = []
    for one in placed.placements:
        if (its := of.get(one.id)) is None:
            out.append(one)
            continue
        turned = one.rotation or 0
        for member in its.members:
            col, line = transform_offset(member.d_col, member.d_row, turned, False)
            out.append(PartPlacement(member.part.id, HoleCoord(one.anchor.col + int(col), one.anchor.row + int(line)),
                                     _TURNS[(member.rotation + turned) % 360]))
    placements = tuple(sorted(out, key=lambda one: one.id))
    document = place_parts.apply(
        doc, PlacePartsPayload(placements=placements), CommandContext(next_id=create_document_id_generator(doc)))
    return DesignPlacement(placements, (), placed.crowded, document, None)


_TURNS: dict[int, Rotation] = {0: 0, 90: 90, 180: 180, 270: 270}
