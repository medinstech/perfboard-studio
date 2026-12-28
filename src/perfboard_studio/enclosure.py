"""The case a finished build goes in: which holes to drill in it, and whether it all fits.

A pedal's knobs, jacks and footswitch are parts off the board (``flying-leads``), so nothing
else here knows where they are. This module knows the cases makers sell, how much room each
part on a panel takes behind it, and lays the holes out so that no two parts want the same
room. ``enclosure_export`` draws the result as a page to print at its true size, tape on the
case and drill through.

EVERY SIZE IS READ OFF A MAKER'S DRAWING, named beside it, and is one maker's part: a builder
with another measures it and types the diameter. A part whose size nobody here knows has no
hole until somebody gives it one, rather than a guessed one.

The room is kept as boxes in the case's own frame, seen from the front: ``x`` right and ``y``
down from the middle of the face, ``z`` from the inside of the face towards the lid. The walls
lean out a little towards the lid, about a millimetre, and are taken as upright: the room is
then never overstated.

Pure: a document in, plain data out.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal, get_args

from .geometry import board_outline_mm
from .model import (
    CaseSide,
    CaseSize,
    ComponentInstance,
    Enclosure,
    Footprint,
    Mm,
    PanelHole,
    PerfDocument,
    SchematicPart,
)
from .schsymbols import jack_kind
from .system import board_document, board_ids, circuit_parts

SIDES: tuple[CaseSide, ...] = get_args(CaseSide)

CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class Case:
    """A case, in millimetres and with its long side up and down."""

    id: str
    name: str
    #: Outside, at the face that is drilled. The walls lean, so the rim is larger.
    length: Mm
    width: Mm
    rim_length: Mm
    rim_width: Mm
    #: The box without its lid, from the outside of the face to the rim.
    depth: Mm
    #: How thick the drilled face and the walls are.
    face: Mm
    wall: Mm
    #: From the inside of the face to the inside of the lid, in the middle.
    inside_depth: Mm
    #: How far the lid's own rim reaches into the box, along the walls.
    lid_reach: Mm
    #: What a screw post takes of each corner, along the length and the width.
    post_length: Mm = 0.0
    post_width: Mm = 0.0
    #: Whether it is usually held with its long side across.
    wide: bool = False
    source: str = ""


def _hammond(
    number: str, name: str, outside: tuple[Mm, Mm], inside_at_face: tuple[Mm, Mm],
    inside_at_rim: tuple[Mm, Mm], between_posts: tuple[Mm, Mm], depth: Mm, face: Mm,
    inside_depth: Mm, lid_reach: Mm, *, wide: bool = False,
) -> Case:
    """A case from the numbers on Hammond's drawing, each length first. The drawing gives the
    outside at the rim alone; at the face it is the inside there and a wall on each side."""
    wall = (outside[1] - inside_at_rim[1]) / 2
    return Case(
        id=number.lower(), name=name,
        length=round(inside_at_face[0] + 2 * wall, 2), width=round(inside_at_face[1] + 2 * wall, 2),
        rim_length=outside[0], rim_width=outside[1], depth=depth, face=face, wall=round(wall, 3),
        inside_depth=inside_depth, lid_reach=lid_reach,
        post_length=round((inside_at_rim[0] - between_posts[0]) / 2, 2),
        post_width=round((inside_at_rim[1] - between_posts[1]) / 2, 2),
        wide=wide, source=f"Hammond Manufacturing drawing {number}",
    )


#: The die-cast cases a pedal is usually built in, smallest first. 125B is what sellers call
#: a 1590N1; other makers' copies differ from these by a millimetre or two.
CASES: tuple[Case, ...] = (
    _hammond("1590A", "1590A", (92.6, 38.5), (87.8, 33.7), (89.1, 35.0), (76.65, 22.5), 27.0, 1.6, 27.4, 2.0),
    _hammond("1590B", "1590B", (112.4, 60.5), (107.05, 55.45), (107.58, 56.5), (96.1, 44.5), 27.0, 2.0, 27.0, 2.0),
    _hammond("1590N1", "125B (1590N1)", (121.2, 65.5), (115.91, 60.21), (117.7, 62.0), (104.1, 49.0),
             35.8, 1.6, 35.3, 1.5),
    _hammond("1590BB", "1590BB", (119.5, 94.0), (112.66, 87.16), (113.83, 89.5), (103.5, 78.0),
             30.0, 2.25, 29.75, 2.0, wide=True),
)


def case_of(enclosure: Enclosure) -> Case | None:
    """The case an enclosure names, or ``None`` when nobody knows it."""
    if enclosure.case == CUSTOM:
        size = enclosure.size
        if size is None:
            return None
        return Case(
            id=CUSTOM, name="", length=size.length, width=size.width, rim_length=size.length,
            rim_width=size.width, depth=size.depth, face=size.wall, wall=size.wall,
            inside_depth=size.depth - size.wall, lid_reach=0.0,
        )
    return next((case for case in CASES if case.id == enclosure.case), None)


# ---------------------------------------------------------------------------
# What stands in a panel
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PanelShape:
    """The hole a part needs and the room it takes behind it."""

    hole: Mm
    #: Its body seen from outside, about the middle of the hole: left, top, right, bottom.
    body: tuple[Mm, Mm, Mm, Mm]
    #: How far it reaches in from the inside of the panel, its lugs with it.
    depth: Mm
    source: str


#: By what a part is. Its lugs are inside ``depth`` and, where they stand out sideways, in
#: ``body``; a lug that bends out of the way is not.
SHAPES: dict[str, PanelShape] = {
    "pot": PanelShape(7.5, (-8.5, -8.5, 8.5, 13.5), 9.1, "Taiwan Alpha RV16AF-10, 16 mm: M7 bushing, 7.5 mm hole"),
    "footswitch": PanelShape(12.5, (-9.8, -8.5, 9.8, 8.5), 19.9, "Aion FX 3PDT stomp switch: M12 bushing, 12.5 mm hole"),
    "toggle": PanelShape(6.5, (-3.95, -6.5, 3.95, 6.5), 13.9, "NKK M2012SS1W01: 1/4-40 bushing, 6.5 mm hole"),
    "toggle-dpdt": PanelShape(6.5, (-6.35, -6.5, 6.35, 6.5), 13.9, "NKK M2022SS1W01: 1/4-40 bushing, 6.5 mm hole"),
    "jack-6m35": PanelShape(9.2, (-8.25, -8.0, 6.5, 6.6), 22.0, "Lumberg KLB 3: M9 bushing, 9.2 mm hole"),
    "jack-3m5": PanelShape(6.2, (-4.0, -4.0, 4.0, 4.0), 18.2, "Lumberg KLB 4: M6 bushing"),
    "dc-jack": PanelShape(12.8, (-8.0, -8.0, 8.0, 8.0), 16.3, "Lumberg NEB/J 21 C: M12.5 thread, 12.8 mm hole"),
}

#: What stops an LED in its hole is the flange round its foot, so it is let through by its
#: dome's own size and takes little room behind.
_LED_FLANGE: Mm = 0.5
_LED_DEPTH: Mm = 5.0

_NOT_A_TOGGLE = re.compile(r"LIMIT|MICRO|REED|DOOR|FLOAT|WATER|TILT", re.IGNORECASE)
_SMALL_JACK = re.compile(r"3[.,]5\s*MM|MINI", re.IGNORECASE)

AnyPart = ComponentInstance | SchematicPart


def panel_kind(part: AnyPart, footprint: Footprint | None) -> str | None:
    """Which of ``SHAPES`` a part off the board is, "led" for one on it, or ``None``."""
    if footprint is None:
        return None
    if footprint.body.archetype == "led-round":
        return "led"
    if footprint.body.archetype != "flying-leads":
        return None
    symbol, lugs = part.symbol, len(footprint.pins)
    if symbol == "potentiometer":
        return "pot"
    if symbol == "switch" and not _NOT_A_TOGGLE.search(part.value):
        return {9: "footswitch", 6: "toggle-dpdt", 3: "toggle", 2: "toggle"}.get(lugs)
    if symbol == "jack" and "USB" not in part.value.upper():
        return "dc-jack"
    if jack_kind(part.value, "box", [name for _number, name in part.pin_names]) == "audio-jack":
        return "jack-3m5" if _SMALL_JACK.search(part.value) else "jack-6m35"
    return None


def panel_shape(part: AnyPart, footprint: Footprint | None) -> PanelShape | None:
    kind = panel_kind(part, footprint)
    if kind == "led" and footprint is not None:
        size = round(footprint.body.dims.get("diameter", 0.0))
        half = size / 2 + _LED_FLANGE
        return PanelShape(float(size), (-half, -half, half, half), _LED_DEPTH, "") if size else None
    return SHAPES.get(kind) if kind is not None else None


@dataclass(frozen=True, slots=True)
class PanelPart:
    """A part of the build that may stand in the case, and what is known of it."""

    part: AnyPart
    kind: str | None
    shape: PanelShape | None


def _is_inside(part: AnyPart) -> bool:
    """A battery and a motor are on wires too, and are not looked at from outside."""
    return part.symbol in ("battery", "motor")


def panel_parts(doc: PerfDocument, lookup: Mapping[str, Footprint] | _Lookup) -> tuple[PanelPart, ...]:
    """Every part that may need a hole, in the order of their references: those off the board,
    and the LEDs on it, which are often looked at through the case."""
    find = lookup.get if isinstance(lookup, Mapping) else lookup
    found: list[PanelPart] = []
    for part in circuit_parts(doc):
        footprint = find(part.footprint_id)
        if footprint is None or footprint.body.archetype not in ("flying-leads", "led-round") or _is_inside(part):
            continue
        found.append(PanelPart(part, panel_kind(part, footprint), panel_shape(part, footprint)))
    return tuple(sorted(found, key=lambda one: _by_reference(one.part.ref)))


def _by_reference(ref: str) -> tuple[str, int, str]:
    told = re.fullmatch(r"(\D*)(\d*)(.*)", ref)
    assert told is not None
    return told[1], int(told[2] or 0), told[3]
