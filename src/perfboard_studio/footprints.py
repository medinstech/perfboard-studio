"""Parametric through-hole footprint library.

Ported line-for-line from the original TypeScript engine
(packages/core/src/footprints.ts). Perfboard Studio deliberately generates
footprints (and, from the same BodySpec, the matching 3D body) from a handful
of numeric parameters rather than shipping a mesh/footprint library: zero
assets, guaranteed agreement between the 2D footprint and the 3D body, and no
share-alike asset licence to inherit.

Why this file exists as a straight port rather than a redesign: the
acceptance criterion for this port is bit-for-bit reproduction of the
TypeScript registry (tools/diffcheck/golden/footprints.expected.json), field
by field, down to the last IEEE-754 double. That means preserving the exact
arithmetic and generation order of the original, not just its intent.

Conventions used throughout this file (carried over from the TS source):
 - Every pin offset (d_col/d_row) is an integer grid step on the standard
   2.54 mm perfboard pitch (model.STANDARD_PITCH_MM), regardless of the pitch
   of whatever board a component eventually lands on. body_outline and
   body_height are always millimetres.
 - ANCHOR CONVENTION: pin "1" always sits at grid offset (0, 0) - for
   two-lead parts, inline parts (TO-92, TO-220, headers, ...) and DIP
   packages alike. This keeps the anchor a real, physical pin in every case
   rather than an arbitrary geometric centre.
 - body_outline is a closed polygon (vertices only, no repeated closing
   point) in mm relative to the anchor. It doubles as the courtyard for
   overlap DRC, so every generator guarantees its bounding box contains every
   pin position plus a clearance margin (COURTYARD_MARGIN_MM, half a grid
   step) - even when the physical package is narrower than the pins fanned
   out to reach the grid (see to92_footprint).
 - Physical dimensions (body length/diameter/height, DIP row spacing, etc.)
   are realistic, commonly-seen values for each part family, not a
   transcription of any single manufacturer's datasheet: this library trades
   datasheet-exact dimensions for parts that always land cleanly on the
   2.54 mm grid.
 - `polarized` means "swapping the leads changes the circuit's behaviour":
   true for diodes, electrolytics and LEDs; false for everything else,
   including parts (DIPs, transistors, pots) whose pins are
   non-interchangeable for other reasons (a fixed pinout, not electrical
   polarity).
 - BodySpec.dims keys are the flexible, archetype-specific labels used
   verbatim by the TypeScript source ("rowSpacing", "tabHeight", ...), not
   snake_case: dims is a free-form dict, not a model field, so there is
   nothing here for persist.py to rename.
 - Pure and deterministic: no I/O, no clock, no randomness. Every function
   here computes its result solely from its arguments.
"""

from __future__ import annotations

import functools
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from .model import (
    STANDARD_PITCH_MM,
    BodyArchetype,
    BodySpec,
    ComponentInstance,
    Footprint,
    FootprintPin,
    Mm,
    PartSymbol,
    PinNames,
    Point2,
    Rotation,
    SchematicPart,
    normalized_pin_names,
    pin_name_of,
)

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

#: Default courtyard clearance beyond a footprint's pins/body: half a grid step.
COURTYARD_MARGIN_MM: Mm = STANDARD_PITCH_MM / 2

#: Ceilings for a footprint asked for by id rather than chosen from the registry. Nothing
#: here is a physical limit -- they exist because an id is TEXT, and text arrives from a
#: hand-edited file, a pasted string or an agent. ``box-999x999`` is a million pins built
#: before anything gets a chance to refuse it, so the refusal happens at the grammar.
_MAX_BOX_PINS = 256
_MAX_GRID_SPAN = 64
_MAX_STEP_HOLES = 20
_MAX_BODY_MM: Mm = 200.0


def _make_pin(number: str, d_col: int, d_row: int, name: str | None = None) -> FootprintPin:
    """Builds a FootprintPin. `name` stays None when not supplied."""
    return FootprintPin(number=number, d_col=d_col, d_row=d_row, name=name)


def _pin_mm(d_col: int, d_row: int) -> Point2:
    """Millimetre position of a grid offset, on the standard (not board-specific) pitch."""
    return Point2(d_col * STANDARD_PITCH_MM, d_row * STANDARD_PITCH_MM)


def _to_mm(pins: tuple[FootprintPin, ...]) -> list[Point2]:
    """Millimetre positions of every pin, in the same order."""
    return [_pin_mm(p.d_col, p.d_row) for p in pins]


@dataclass(frozen=True, slots=True)
class _BBox:
    min_x: Mm
    max_x: Mm
    min_y: Mm
    max_y: Mm


def _pins_bounding_box(pins_mm: list[Point2]) -> _BBox:
    """Axis-aligned bounding box of a set of mm points. Empty input yields a degenerate box at the origin."""
    if not pins_mm:
        return _BBox(0, 0, 0, 0)
    first = pins_mm[0]
    min_x = max_x = first.x
    min_y = max_y = first.y
    for p in pins_mm:
        if p.x < min_x:
            min_x = p.x
        if p.x > max_x:
            max_x = p.x
        if p.y < min_y:
            min_y = p.y
        if p.y > max_y:
            max_y = p.y
    return _BBox(min_x, max_x, min_y, max_y)


def _rect_outline(
    pins_mm: list[Point2],
    min_width_mm: Mm,
    min_height_mm: Mm,
    margin_mm: Mm,
) -> tuple[Point2, ...]:
    """Rectangular courtyard outline (4 vertices, closed implicitly), centred on the
    pins' bounding box. Never smaller than `min_width_mm` x `min_height_mm`, so it
    always covers both the physical body and the full pin span (relevant when
    leads are fanned out wider than the body to reach the grid), then adds
    `margin_mm` clearance on every side.
    """
    bbox = _pins_bounding_box(pins_mm)
    cx = (bbox.min_x + bbox.max_x) / 2
    cy = (bbox.min_y + bbox.max_y) / 2
    half_w = max(bbox.max_x - bbox.min_x, min_width_mm) / 2 + margin_mm
    half_h = max(bbox.max_y - bbox.min_y, min_height_mm) / 2 + margin_mm
    return (
        Point2(cx - half_w, cy - half_h),
        Point2(cx + half_w, cy - half_h),
        Point2(cx + half_w, cy + half_h),
        Point2(cx - half_w, cy + half_h),
    )


def _offset_rect_outline(
    pins_mm: list[Point2],
    width_mm: Mm,
    depth_mm: Mm,
    offset_x_mm: Mm,
    offset_y_mm: Mm,
    margin_mm: Mm,
) -> tuple[Point2, ...]:
    """A courtyard for a body that is NOT centred on its pins.

    The union of the pins' bounding box and a ``width_mm`` x ``depth_mm`` body centred
    ``(offset_x_mm, offset_y_mm)`` from the pins' centre, padded by ``margin_mm``. With a
    zero offset this is exactly :func:`_rect_outline` -- the same box, and the same floats,
    which is what keeps every existing ``box-`` id drawing the courtyard it always did.
    """
    if offset_x_mm == 0 and offset_y_mm == 0:
        return _rect_outline(pins_mm, width_mm, depth_mm, margin_mm)
    bbox = _pins_bounding_box(pins_mm)
    cx = (bbox.min_x + bbox.max_x) / 2 + offset_x_mm
    cy = (bbox.min_y + bbox.max_y) / 2 + offset_y_mm
    min_x = min(bbox.min_x, cx - width_mm / 2) - margin_mm
    max_x = max(bbox.max_x, cx + width_mm / 2) + margin_mm
    min_y = min(bbox.min_y, cy - depth_mm / 2) - margin_mm
    max_y = max(bbox.max_y, cy + depth_mm / 2) + margin_mm
    return (
        Point2(min_x, min_y),
        Point2(max_x, min_y),
        Point2(max_x, max_y),
        Point2(min_x, max_y),
    )


def _circle_outline(
    pins_mm: list[Point2],
    min_diameter_mm: Mm,
    margin_mm: Mm,
    sides: int = 24,
) -> tuple[Point2, ...]:
    """Circular courtyard outline approximated with `sides` vertices (default 24,
    divisible by 4, so the cardinal points land exactly on the bounding box edges).
    Centred on the pins' bounding box, radius large enough to cover both
    `min_diameter_mm` and the farthest pin, plus `margin_mm` clearance.
    """
    bbox = _pins_bounding_box(pins_mm)
    cx = (bbox.min_x + bbox.max_x) / 2
    cy = (bbox.min_y + bbox.max_y) / 2
    max_dist = min_diameter_mm / 2
    for p in pins_mm:
        d = math.hypot(p.x - cx, p.y - cy)
        if d > max_dist:
            max_dist = d
    r = max_dist + margin_mm
    pts: list[Point2] = []
    for i in range(sides):
        theta = (2 * math.pi * i) / sides
        pts.append(Point2(cx + r * math.cos(theta), cy + r * math.sin(theta)))
    return tuple(pts)


def _format_mm_token(value: Mm) -> str:
    """Compact, deterministic token for a value in an auto-generated id/name: "5", "6.3"."""
    if value == int(value):
        return str(int(value))
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text


# ---------------------------------------------------------------------------
# How high a part with a borrowed model reaches
# ---------------------------------------------------------------------------
#
# The 3D view draws the model, the STEP export writes it, and DRC measures ``body_height`` --
# so DRC must not measure a LOWER part than the one on screen, the same rule the bodies'
# footprints already keep (``_LED_FLANGE_MAX_MM``, ``SCREW_TERMINAL_BODY_OFFSET_MM``). These
# registry parts reached above the height they were given, and by more than a rounding: a
# Phoenix MKDS 1,5 is 13.8 mm tall where the original said 10, KiCad stands a TO-92 and an
# LED on 2.5 and 3 mm of lead and a horizontal DO-35 / DO-41 half a millimetre off the board,
# and the 5 mm boxed film the index draws ``c-film-p2`` with is 10 mm tall.
#
# Each value is the top of the model as the index measures it (``ui/models/index.json``,
# every piece's box), rounded UP to a hundredth: a tessellation lies on the surface it was
# cut from, so a dome's B-rep top can be a few hundredths above its mesh's, and the rounding
# is the room for that. ``tests/test_model_heights.py`` holds every borrowed piece under its
# footprint's height and each of these at the model's top.
MODEL_TOP_MM: dict[str, Mm] = {
    "d-do35": 2.51,
    "d-do41": 3.21,
    "c-disc-p2": 5.1,
    "c-disc-p3": 7.6,
    "c-film-p2": 10.0,
    "c-film-p3": 9.0,
    "to92": 7.3,
    "led-3mm": 8.3,
    "led-5mm": 11.6,
    "led-10mm": 16.5,
}


# ---------------------------------------------------------------------------
# Axial two-lead parts: resistors, DO-41 / DO-35 diodes
# ---------------------------------------------------------------------------


def axial_footprint(
    *,
    span_holes: int,
    body_length_mm: Mm,
    body_diameter_mm: Mm,
    lead_diameter_mm: Mm | None = None,
    polarized: bool = False,
    upright: Literal[1, 2] | None = None,
    body_height_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """Axial two-lead part lying flat on the board: resistors, DO-41/DO-35 diodes.

    ``body_height_mm`` is how high the part reaches off the board, when that is more than
    its diameter -- a package whose model holds the body up off the board (``MODEL_TOP_MM``).
    Lying parts only: a standing one's height is its own (``_upright_axial_footprint``).
    Pin 1 is the anchor at (0,0); pin 2 sits `span_holes` grid steps to the right on
    the same row. The body is centred between the leads and the courtyard covers
    the full lead span even when it is longer than the body itself.

    ``upright`` stands the same part ON END over pin 1 or pin 2 instead -- see
    "Stood on end" below. The pins do not move: pin 1 is still the anchor, whichever pin
    the body is over, because a netlist's pin 1 is a diode's cathode either way round.
    """
    if upright is not None:
        return _upright_axial_footprint(
            span_holes=span_holes,
            body_length_mm=body_length_mm,
            body_diameter_mm=body_diameter_mm,
            lead_diameter_mm=lead_diameter_mm,
            polarized=polarized,
            stands_on=upright,
            id=id,
            name=name,
        )
    lead_diameter = 0.5 if lead_diameter_mm is None else lead_diameter_mm
    pins = (_make_pin("1", 0, 0), _make_pin("2", span_holes, 0))
    outline = _rect_outline(_to_mm(pins), body_length_mm, body_diameter_mm, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else (
        f"axial-{span_holes}h-{_format_mm_token(body_length_mm)}"
        f"x{_format_mm_token(body_diameter_mm)}{'-pol' if polarized else ''}"
    )
    fp_name = name if name is not None else (
        f"Axial ({span_holes}-hole span, {_format_mm_token(body_length_mm)}"
        f"x{_format_mm_token(body_diameter_mm)} mm body)"
    )
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=body_diameter_mm if body_height_mm is None else body_height_mm,
        body=BodySpec(archetype="axial-cylinder", dims={"length": body_length_mm, "diameter": body_diameter_mm}),
        lead_diameter=lead_diameter,
        polarized=polarized,
    )



# AN AXIAL RESISTOR'S BODY IS NOT ITS SPAN. A 1/8 W resistor is a 0204, a 1/4 W one a 0207
# and a 1/2 W one a 0309, and each is bent to whatever span the board has room for; the
# registry ties a body to each of its four spans, so a 1/4 W resistor moved to six holes
# became a 1/2 W one (#16). Every other pairing is the generated ``axial-<span>h-<L>x<D>``,
# and ``axial_resistor_id`` is the one place that spells it, so a resistor chosen by its
# body and one imported from KiCad by its DIN size are the same part.

AxialResistorBody = Literal["0204", "0207", "0309"]

#: Body length x diameter (mm) by DIN size, at the maker's largest. 0204: Vishay MBA/SMA
#: 0204 (doc 28766), 3.6 x 1.6; 0207: MBB/SMA 0207, same document, 6.5 x 2.5; 0309: the
#: registry's long resistor as it always was, 9.0 x 3.6.
AXIAL_RESISTOR_BODIES: dict[AxialResistorBody, tuple[Mm, Mm]] = {
    "0204": (3.6, 1.6),
    "0207": (6.5, 2.5),
    "0309": (9.0, 3.6),
}

#: The rating each body is sold as, for a choice that names it the way a shop does.
AXIAL_RESISTOR_WATTS: dict[AxialResistorBody, str] = {
    "0204": "1/8 W",
    "0207": "1/4 W",
    "0309": "1/2 W",
}

#: The body each registry resistor ``r-axial-<span>`` has, by span.
REGISTRY_AXIAL_RESISTOR_BODIES: dict[int, AxialResistorBody] = {
    3: "0207",
    4: "0207",
    5: "0207",
    6: "0309",
}


def axial_resistor_spans(body: AxialResistorBody, *, longest: int = 12) -> tuple[int, ...]:
    """The lead spans, in holes, a body lies flat in: the shortest is the first whose hole
    centres are as far apart as the body is long, so the leads leave its ends and go
    straight down (a 0207 lies in three holes, which is ``r-axial-3``; a 0309 needs four)."""
    length = AXIAL_RESISTOR_BODIES[body][0]
    shortest = max(math.ceil(length / STANDARD_PITCH_MM - 1e-9), 1)
    return tuple(range(shortest, longest + 1))


def axial_resistor_id(span_holes: int, body: AxialResistorBody) -> str:
    """The footprint id of an axial resistor with ``body`` lying across ``span_holes``.

    The registry's ``r-axial-<span>`` where that is exactly this body -- it is the one with a
    borrowed model -- and the generated id otherwise, spelled by the generator itself so the
    two cannot disagree. A span shorter than the body is a ``ValueError``: the leads would
    have to leave the body's ends going inwards.
    """
    if span_holes not in axial_resistor_spans(body, longest=max(span_holes, 1)):
        raise ValueError(f"a {body} resistor does not lie in a {span_holes}-hole span")
    if REGISTRY_AXIAL_RESISTOR_BODIES.get(span_holes) == body:
        return f"r-axial-{span_holes}"
    length, diameter = AXIAL_RESISTOR_BODIES[body]
    return axial_footprint(
        span_holes=span_holes, body_length_mm=length, body_diameter_mm=diameter
    ).id


_GENERATED_AXIAL = re.compile(r"^axial-(\d+)h-([\d.]+)x([\d.]+)$")


def axial_resistor_body(footprint_id: str) -> tuple[int, AxialResistorBody] | None:
    """The span and body of a resistor footprint ``axial_resistor_id`` spells, or ``None``.

    The inverse, for a choice that shows what a part already is: a registry resistor, or a
    flat, unpolarised generated axial whose body is one of ``AXIAL_RESISTOR_BODIES``. A
    diode's ``-pol``, an upright ``-v`` and a body of any other size are not a resistor
    body this table knows, and answer ``None``.
    """
    registry = re.fullmatch(r"r-axial-(\d+)", footprint_id)
    if registry is not None:
        span = int(registry[1])
        body = REGISTRY_AXIAL_RESISTOR_BODIES.get(span)
        return None if body is None else (span, body)
    generated = _GENERATED_AXIAL.match(footprint_id)
    if generated is None:
        return None
    span = int(generated[1])
    for body in AXIAL_RESISTOR_BODIES:
        try:
            if axial_resistor_id(span, body) == footprint_id:
                return span, body
        except ValueError:
            continue
    return None


def axial_standing_state(footprint_id: str) -> bool | None:
    """Whether ``footprint_id`` is a standing axial part (True), a flat axial part (False),
    or not an axial part (None)."""
    fp = get_footprint(footprint_id)
    if fp is None:
        return None
    if fp.body.archetype == "axial-upright":
        return True
    if fp.body.archetype == "axial-cylinder":
        return False
    return None


def toggle_axial_standing(footprint_id: str, standing: bool) -> str | None:
    """Return the standing (``-v``, 1-hole span) or flat counterpart of an axial resistor
    or diode footprint, preserving body dimensions and polarity, or ``None`` if not axial."""
    fp = get_footprint(footprint_id)
    if fp is None or fp.body.archetype not in ("axial-cylinder", "axial-upright"):
        return None
    if standing:
        if fp.body.archetype == "axial-upright":
            return fp.id
        length = fp.body.dims.get("length")
        diameter = fp.body.dims.get("diameter")
        if length is None or diameter is None:
            return None
        return axial_footprint(
            span_holes=1,
            body_length_mm=length,
            body_diameter_mm=diameter,
            polarized=fp.polarized,
            upright=1,
        ).id
    if fp.body.archetype == "axial-cylinder":
        return fp.id
    length = fp.body.dims.get("length")
    diameter = fp.body.dims.get("diameter")
    if length is None or diameter is None:
        return None
    if fp.polarized:
        if abs(length - 4.0) < 1e-6 and abs(diameter - 2.0) < 1e-6:
            return "d-do35"
        if abs(length - 5.2) < 1e-6 and abs(diameter - 2.7) < 1e-6:
            return "d-do41"
    else:
        for body_code, (body_l, body_d) in AXIAL_RESISTOR_BODIES.items():
            if abs(length - body_l) < 1e-6 and abs(diameter - body_d) < 1e-6:
                return axial_resistor_id(axial_resistor_spans(body_code)[0], body_code)
    min_span = max(2, math.ceil(length / STANDARD_PITCH_MM - 1e-9))
    return axial_footprint(
        span_holes=min_span,
        body_length_mm=length,
        body_diameter_mm=diameter,
        polarized=fp.polarized,
    ).id


# STOOD ON END. Where a board has no room to lay a resistor down, it is stood up over one
# of its holes and its far lead is bent back over the top and down into the next: one hole
# of board instead of four, and a part three or four times as tall. The two are the same
# part and nothing else about them is the same, so the upright one is its own archetype
# (``axial-upright``) and every table keyed on archetypes says what it does with it.
#
# Its body is NOT on its pins' centroid -- the one archetype whose body stands over a single
# pin. ``body_extent`` reads which from ``dims["standsOnPin"]`` and puts the body on that
# pin's own position at the board's pitch, so it cannot drift off its hole on a board whose
# pitch is not 2.54 the way a millimetre offset would.
#
# The heights were MEASURED off KiCad 10's own models, `Resistor_THT.3dshapes` and
# `Diode_THT.3dshapes`, `*_Vertical*.step`, on the exact B-rep with OpenCASCADE
# (`BRepBndLib.AddOptimal`, no triangulation, no shape tolerance): the body's ends and the
# top of the bent-over lead.
#
#   R_Axial_DIN0204 L3.6 D1.6   body 1.00..4.60   lead to  6.60   loop over the body 2.00
#   R_Axial_DIN0207 L6.3 D2.5   body 1.00..7.30   lead to  9.50   loop 2.20
#   R_Axial_DIN0309 L9.0 D3.2   body 1.00..10.00  lead to 12.40   loop 2.40
#   D_DO-35_SOD27  L4.0 D2.0    body 0.50..4.50   lead to  5.75   loop 1.25
#   D_DO-41_SOD81  L5.2 D2.7    body 0.50..5.70   lead to  7.40   loop 1.70
#
# Identical at P2.54 and P5.08, and for a diode AnodeUp and CathodeUp alike: the span and the
# pin do not move the top. OpenCASCADE's ordinary box (`BRepBndLib.Add`) pads every face by
# the shape's tolerance and reads 0.06-0.12 mm higher (6.68, 9.60, 12.52, 5.81, 7.50); a
# tessellated mesh lies on the surface, so a height taken from the B-rep holds every borrowed
# mesh inside the envelope DRC measures with no tolerance at all (``ui/partmodels``).
#
# So a resistor stands 1 mm off the board and a diode half that, and the loop grows with the
# body's diameter -- KiCad bends a fatter part's lead over a wider radius. A size KiCad
# models takes its measured loop; every other size takes its family's measurements joined
# by straight lines in the diameter and carried straight on past the end points
# (:func:`upright_loop_mm`). Over the id's whole range of diameters, 0.1 mm up, that never
# comes out below zero.

#: How far a standing resistor's body is off the board, and a diode's: measured, see above.
UPRIGHT_RESISTOR_STANDOFF_MM: Mm = 1.0
UPRIGHT_DIODE_STANDOFF_MM: Mm = 0.5

#: How far the bent-over lead rises above the body's top, by body diameter, for a resistor
#: (False) and a diode (True): KiCad 10's models as measured above, thinnest first.
UPRIGHT_LOOP_MEASURED_MM: dict[bool, tuple[tuple[Mm, Mm], ...]] = {
    False: ((1.6, 2.0), (2.5, 2.2), (3.2, 2.4)),
    True: ((2.0, 1.25), (2.7, 1.7)),
}


def upright_loop_mm(diameter_mm: Mm, polarized: bool) -> Mm:
    """How far a standing axial part's bent-over lead rises above its body's top.

    The measured value for a diameter KiCad models; between two of them, the straight line
    joining them; past either end, the end segment carried on. See "Stood on end" above.
    """
    points = UPRIGHT_LOOP_MEASURED_MM[polarized]
    for diameter, loop in points:
        if diameter == diameter_mm:
            return loop
    index = next((i for i, (d, _loop) in enumerate(points) if d > diameter_mm), len(points))
    (d0, l0), (d1, l1) = points[min(max(index - 1, 0), len(points) - 2):][:2]
    return l0 + (l1 - l0) * (diameter_mm - d0) / (d1 - d0)


def upright_body_span(footprint: Footprint) -> tuple[Mm, Mm]:
    """Where a standing axial body is, as heights above the board: its bottom and its top.

    Everything above the top is the bent-over lead, up to ``body_height``. ``(0, height)``
    for any other archetype, which has no standoff to speak of.
    """
    if footprint.body.archetype != "axial-upright":
        return (0.0, footprint.body_height)
    standoff = UPRIGHT_DIODE_STANDOFF_MM if footprint.polarized else UPRIGHT_RESISTOR_STANDOFF_MM
    return (standoff, standoff + footprint.body.dims.get("length", 0.0))


def standing_pin(footprint: Footprint) -> FootprintPin | None:
    """The pin a standing axial body is over, or None for any other footprint."""
    if footprint.body.archetype != "axial-upright":
        return None
    number = str(int(footprint.body.dims.get("standsOnPin", 1.0)))
    return next((pin for pin in footprint.pins if pin.number == number), None)


@dataclass(frozen=True, slots=True)
class FittingNote:
    """What a builder has to do to a part before it fits these holes, which nothing in the
    pins or the body says: a kind the guide has a sentence for, and the facts that make the
    sentence true as named numbers (millimetres), so the sentence is written once and the
    figures stay beside the footprint they were measured for."""

    kind: Literal["snip-lugs", "snip-switch", "off-pitch"]
    facts: tuple[tuple[str, float], ...]


#: The footprints that need one. ``snip-lugs``: lugs longer than the pins hold the part off
#: the board (RV09: 3.8 against 3.2 mm). ``snip-switch``: terminals that sit on no hole
#: (EC11's D and E, 14.5 mm out and 0.74 off a row, and its pegs as long as its pins).
#: ``off-pitch``: leads off the 2.54 grid by less than the hole has to spare (SW-520D).
FITTING_NOTES: dict[str, FittingNote] = {
    "box-3x1-p1-r1-10.6x12.5x20-o0x-6.25": FittingNote(
        "snip-lugs", (("lug", 3.8), ("pin", 3.2), ("gap", 0.6))
    ),
    "box-3x1-p1-r1-12.5x14.5x24.5-o0x-7.25": FittingNote(
        "snip-switch", (("out", 14.5), ("off", 0.74))
    ),
    "box-2x1-p1-r1-5.5x5.5x11.9": FittingNote(
        "off-pitch", (("lead", 2.4), ("pitch", 2.54), ("off", 0.07))
    ),
}


def fitting_note(footprint: Footprint) -> FittingNote | None:
    """The :class:`FittingNote` of a footprint, or None for the many that need none."""
    return FITTING_NOTES.get(footprint.id)


def _upright_axial_footprint(
    *,
    span_holes: int,
    body_length_mm: Mm,
    body_diameter_mm: Mm,
    lead_diameter_mm: Mm | None,
    polarized: bool,
    stands_on: Literal[1, 2],
    id: str | None,
    name: str | None,
) -> Footprint:
    """An axial part stood on end over pin ``stands_on``: see "Stood on end" above."""
    if stands_on not in (1, 2):
        raise ValueError(f"an axial part stands on pin 1 or pin 2, not {stands_on}")
    lead_diameter = 0.5 if lead_diameter_mm is None else lead_diameter_mm
    pins = (_make_pin("1", 0, 0), _make_pin("2", span_holes, 0))
    pins_mm = _to_mm(pins)
    # The courtyard is the standing body and the far pin together: the body's circle over
    # its pin, offset from the pins' centre by half the span towards it.
    half_span = span_holes * STANDARD_PITCH_MM / 2
    offset_x = -half_span if stands_on == 1 else half_span
    outline = _offset_rect_outline(
        pins_mm, body_diameter_mm, body_diameter_mm, offset_x, 0.0, COURTYARD_MARGIN_MM
    )
    standoff = UPRIGHT_DIODE_STANDOFF_MM if polarized else UPRIGHT_RESISTOR_STANDOFF_MM
    loop = upright_loop_mm(body_diameter_mm, polarized)
    size = f"{_format_mm_token(body_length_mm)}x{_format_mm_token(body_diameter_mm)}"
    fp_id = id if id is not None else (
        f"axial-{span_holes}h-{size}{'-pol' if polarized else ''}"
        f"-v{'' if stands_on == 1 else stands_on}"
    )
    fp_name = name if name is not None else (
        f"Axial, standing on pin {stands_on} ({span_holes}-hole span, {size} mm body)"
    )
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=standoff + body_length_mm + loop,
        body=BodySpec(
            archetype="axial-upright",
            dims={
                "length": body_length_mm,
                "diameter": body_diameter_mm,
                "standsOnPin": float(stands_on),
            },
        ),
        lead_diameter=lead_diameter,
        polarized=polarized,
    )


# ---------------------------------------------------------------------------
# Radial electrolytic capacitors
# ---------------------------------------------------------------------------


def radial_electrolytic_footprint(
    *,
    pitch_holes: int,
    can_diameter_mm: Mm,
    can_height_mm: Mm,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """Radial electrolytic capacitor: a round can standing upright on two leads.
    Pin 1 (the anchor, "+") sits at (0,0); pin 2 ("-") sits `pitch_holes` grid
    steps to the right.
    """
    lead_diameter = 0.5 if lead_diameter_mm is None else lead_diameter_mm
    pins = (_make_pin("1", 0, 0, "+"), _make_pin("2", pitch_holes, 0, "-"))
    outline = _circle_outline(_to_mm(pins), can_diameter_mm, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else (
        f"c-elec-d{_format_mm_token(can_diameter_mm)}-p{pitch_holes}"
        f"-h{_format_mm_token(can_height_mm)}"
    )
    fp_name = name if name is not None else f"Electrolytic capacitor, {_format_mm_token(can_diameter_mm)} mm dia, {pitch_holes}-hole pitch"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=can_height_mm,
        body=BodySpec(archetype="radial-electrolytic", dims={"diameter": can_diameter_mm, "height": can_height_mm}),
        lead_diameter=lead_diameter,
        polarized=True,
    )


# ---------------------------------------------------------------------------
# Disc ceramic capacitors
# ---------------------------------------------------------------------------


def disc_ceramic_footprint(
    *,
    pitch_holes: int,
    body_diameter_mm: Mm,
    body_thickness_mm: Mm | None = None,
    lead_diameter_mm: Mm | None = None,
    body_height_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """Disc ceramic capacitor: a flat round disc standing on edge, two leads down.
    Pin 1 is the anchor at (0,0); pin 2 sits `pitch_holes` grid steps to the right.
    ``body_height_mm`` is its top when that is above its diameter (``MODEL_TOP_MM``).
    """
    body_thickness = 2.5 if body_thickness_mm is None else body_thickness_mm
    lead_diameter = 0.5 if lead_diameter_mm is None else lead_diameter_mm
    pins = (_make_pin("1", 0, 0), _make_pin("2", pitch_holes, 0))
    outline = _rect_outline(_to_mm(pins), body_diameter_mm, body_thickness, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else (
        f"c-disc-d{_format_mm_token(body_diameter_mm)}-p{pitch_holes}"
        f"-t{_format_mm_token(body_thickness)}"
    )
    fp_name = name if name is not None else f"Disc ceramic capacitor, {_format_mm_token(body_diameter_mm)} mm dia, {pitch_holes}-hole pitch"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=body_diameter_mm if body_height_mm is None else body_height_mm,
        body=BodySpec(archetype="disc-ceramic", dims={"diameter": body_diameter_mm, "thickness": body_thickness}),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# Boxed film capacitors
# ---------------------------------------------------------------------------


def box_film_capacitor_footprint(
    *,
    pitch_holes: int,
    body_length_mm: Mm,
    body_width_mm: Mm,
    body_height_mm: Mm,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """Boxed film capacitor: a rectangular block, two leads down from the bottom.
    Pin 1 is the anchor at (0,0); pin 2 sits `pitch_holes` grid steps to the right.
    """
    lead_diameter = 0.5 if lead_diameter_mm is None else lead_diameter_mm
    pins = (_make_pin("1", 0, 0), _make_pin("2", pitch_holes, 0))
    outline = _rect_outline(_to_mm(pins), body_length_mm, body_width_mm, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else (
        f"c-film-{_format_mm_token(body_length_mm)}x{_format_mm_token(body_width_mm)}"
        f"x{_format_mm_token(body_height_mm)}-p{pitch_holes}"
    )
    fp_name = name if name is not None else f"Film capacitor, {_format_mm_token(body_length_mm)}x{_format_mm_token(body_width_mm)} mm, {pitch_holes}-hole pitch"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=body_height_mm,
        body=BodySpec(
            archetype="box-film",
            dims={"length": body_length_mm, "width": body_width_mm, "height": body_height_mm},
        ),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# DIP packages
# ---------------------------------------------------------------------------


def dip_footprint(
    *,
    pin_count: int,
    wide: bool = False,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """DIP package: two rows of pins, `pin_count / 2` per side, rows 3 grid holes
    apart (0.3" narrow, the standard) or 6 holes apart (0.6" wide, `wide=True`).

    Pin 1 is the anchor at (0,0), at the top of the left column. Numbering runs
    counter-clockwise as on a real DIP viewed from above with pin 1 at the top
    left: 1..pin_count/2 go DOWN the left column (d_col 0), then pin_count/2+1..
    pin_count go back UP the right column (d_col = row spacing), so the highest
    pin number ends up beside pin 1 at the top of the package, same as the real
    part's pin-1 notch marks both ends of that row.
    """
    if not isinstance(pin_count, int) or pin_count < 4 or pin_count % 2 != 0:
        raise ValueError(f"dip_footprint: pin_count must be an even integer >= 4 (got {pin_count}).")
    per_side = pin_count // 2
    row_spacing_holes = 6 if wide else 3
    lead_diameter = 0.46 if lead_diameter_mm is None else lead_diameter_mm

    pins: list[FootprintPin] = []
    for i in range(per_side):
        pins.append(_make_pin(str(i + 1), 0, i))
    for i in range(per_side):
        number = str(per_side + i + 1)
        d_row = per_side - 1 - i
        pins.append(_make_pin(number, row_spacing_holes, d_row))
    pins_t = tuple(pins)

    row_spacing_mm = row_spacing_holes * STANDARD_PITCH_MM
    # The body is a little narrower than the row spacing and longer than the pin column
    # span (the plastic overhangs the outermost pins at each end): the original's formula,
    # or the PDIP's datasheet maximum where that is longer (``_PDIP_LENGTH_MAX_MM``).
    body_length_mm = (per_side - 1) * STANDARD_PITCH_MM + 2.2
    body_length_mm = max(body_length_mm, _PDIP_LENGTH_MAX_MM.get((pin_count, wide), 0.0))
    body_width_mm = row_spacing_mm - 0.2
    # The courtyard holds the body's length, as every other archetype's does: a DIP-14's
    # plastic runs 2.2 mm past its end pins, and a courtyard round the pins alone stopped at
    # the pins.
    outline = _rect_outline(_to_mm(pins_t), 0, body_length_mm, COURTYARD_MARGIN_MM)

    fp_id = id if id is not None else f"dip-{pin_count}{'-wide' if wide else ''}"
    wide_suffix = ' (0.6" wide)' if wide else ""
    fp_name = name if name is not None else f"DIP-{pin_count}{wide_suffix}"

    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins_t,
        body_outline=outline,
        body_height=5,
        body=BodySpec(
            archetype="dip",
            dims={"length": body_length_mm, "width": body_width_mm, "rowSpacing": row_spacing_mm},
        ),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# TO-92
# ---------------------------------------------------------------------------


#: A TO-92's case is 5.21 mm across and 4.19 mm from the flat to the back (TI LP0003A,
#: maxima), and its legs leave it nearer the flat than the back: KiCad's model reaches 2.41 mm
#: from the pin row behind and 1.33 mm in front, so the case's middle is 0.54 mm behind the
#: row (``tests/test_bodies.py`` measures it off the mesh). A box CENTRED on the row had to be
#: 4.82 mm deep to hold the case, and two TO-92s two rows apart -- the commonest way to lay
#: transistors out -- read 0.26 mm apart where they stand 0.89 mm apart.
TO92_BODY_OFFSET_MM = -0.54


def to92_footprint(
    *,
    staggered: bool = False,
    lead_diameter_mm: Mm | None = None,
    body_height_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """TO-92 transistor package.

    The default (``staggered=False``, id ``to92``) is the inline-on-grid variant: 3 pins
    in a row, one hole apart. ``staggered=True`` (id ``to92-s``) steps the middle leg
    one row back toward the rounded back of the D-shaped case (pins at ``(0, 0)``,
    ``(1, -1)`` and ``(2, 0)``), keeping pins 1-2-3 left to right with the flat face on
    local +y.

    The inline one is drawn from KiCad's model, which stands the case on 2.5 mm of leg, so
    its height is that model's top (``MODEL_TOP_MM``); the staggered one has no model and
    keeps the case's own 5.2 mm. ``body_height_mm`` overrides either.
    """
    lead_diameter = 0.45 if lead_diameter_mm is None else lead_diameter_mm
    if staggered:
        pins = (_make_pin("1", 0, 0), _make_pin("2", 1, -1), _make_pin("3", 2, 0))
        outline = _rect_outline(_to_mm(pins), 5.21, 4.19, COURTYARD_MARGIN_MM)
        fp_id = id if id is not None else "to92-s"
        fp_name = name if name is not None else "TO-92 (staggered, middle leg back)"
        dims: dict[str, float] = {"width": 5.21, "depth": 4.19}
    else:
        pins = (_make_pin("1", 0, 0), _make_pin("2", 1, 0), _make_pin("3", 2, 0))
        outline = _offset_rect_outline(
            _to_mm(pins), 5.21, 4.19, 0.0, TO92_BODY_OFFSET_MM, COURTYARD_MARGIN_MM
        )
        fp_id = id if id is not None else "to92"
        fp_name = name if name is not None else "TO-92 (inline, on-grid)"
        dims = {"width": 5.21, "depth": 4.19, "offsetY": TO92_BODY_OFFSET_MM}
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=(5.2 if staggered else MODEL_TOP_MM["to92"]) if body_height_mm is None else body_height_mm,
        body=BodySpec(
            archetype="to92",
            dims=dims,
        ),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# TO-220
# ---------------------------------------------------------------------------


#: A TO-220's legs leave the plastic nearer its front than its back, where the tab is: KiCad's
#: model of it reaches 3.15 mm behind the pin row and 1.29 in front, so the case's middle is
#: 0.93 mm behind the row (``tests/test_bodies.py`` measures it off the mesh). Centred on the
#: row, the box missed the back 0.8 mm of the tab -- the side a heatsink bolts to.
TO220_BODY_OFFSET_MM = -0.93


def to220_footprint(
    *,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """TO-220 power package: 3 pins in a row at 2.54 mm pitch, tall body, plus the
    metal mounting tab above it (tabHeight / tabHoleDiameter in `body.dims`). The body is
    10.36 mm wide and 4.7 mm deep, TI KCS0003B's maxima.
    """
    lead_diameter = 0.7 if lead_diameter_mm is None else lead_diameter_mm
    pins = (_make_pin("1", 0, 0), _make_pin("2", 1, 0), _make_pin("3", 2, 0))
    outline = _offset_rect_outline(
        _to_mm(pins), 10.36, 4.7, 0.0, TO220_BODY_OFFSET_MM, COURTYARD_MARGIN_MM
    )
    fp_id = id if id is not None else "to220"
    fp_name = name if name is not None else "TO-220"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=20,
        body=BodySpec(
            archetype="to220",
            dims={
                "width": 10.36,
                "depth": 4.7,
                "tabHeight": 3.5,
                "tabHoleDiameter": 3.4,
                "offsetY": TO220_BODY_OFFSET_MM,
            },
        ),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# LEDs
# ---------------------------------------------------------------------------

#: Total height above the board for each round LED size: KiCad's model of it, which stands
#: the lens on its legs (``MODEL_TOP_MM``). Every round LED id is one of these three, so the
#: generator and the registry cannot give one id two heights.
_LED_HEIGHT_BY_DIAMETER_MM: dict[int, Mm] = {d: MODEL_TOP_MM[f"led-{d}mm"] for d in (3, 5, 10)}

#: The four-legged 5 mm one is KiCad's LED_D5.0mm-4_RGB_Wide_Pins, which stands lower than
#: the two-legged one: its model's top.
_RGB_LED_HEIGHT_MM: Mm = 8.6


#: A round LED's flange -- the rim at its base, wider than the dome it is named for -- at its
#: largest: 5 mm is Kingbright WP7113ID's 5.9 +-0.25, and 3 mm and 10 mm are KiCad's models,
#: which are larger than the datasheets (WP710A10ID gives 3 mm a 3.2 +-0.25 flange), because
#: the 3D view draws the model and DRC must not measure a smaller part than the one on screen.
_LED_FLANGE_MAX_MM: dict[int, float] = {3: 3.8, 5: 6.15, 10: 11.0}


#: The milky white of a diffused RGB LED's dome.
RGB_LED_DOME = "#e9e6dc"


def led_footprint(
    *,
    diameter_mm: int,
    body_height_mm: Mm | None = None,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
    rgb: bool = False,
) -> Footprint:
    """Round LED: 3, 5 or 10 mm. Pin 1 (the anchor, anode "A") sits at (0,0); pin 2
    (cathode "K", the flat-side/shorter lead) sits one hole to the right.

    ``rgb`` is the four-legged one: red, the common leg (the longest), then green and blue
    in an order the makers do not agree on, in one row. Its legs leave the lens 1.27 mm
    apart and are bent out to holes one apart, as KiCad's LED_D5.0mm-4_RGB_Wide_Pins has
    them. Only pin 1 is named here, because red is the one leg every maker puts in the same
    place, and the common leg is an anode on one LED and a cathode on the next: the catalog
    names the rest, part by part.
    """
    lead_diameter = 0.5 if lead_diameter_mm is None else lead_diameter_mm
    if body_height_mm is not None:
        body_height = body_height_mm
    elif rgb:
        body_height = _RGB_LED_HEIGHT_MM
    else:
        body_height = _LED_HEIGHT_BY_DIAMETER_MM[diameter_mm]
    pins: tuple[FootprintPin, ...]
    if rgb:
        pins = (
            _make_pin("1", 0, 0, "R"),
            _make_pin("2", 1, 0),
            _make_pin("3", 2, 0),
            _make_pin("4", 3, 0),
        )
    else:
        pins = (_make_pin("1", 0, 0, "A"), _make_pin("2", 1, 0, "K"))
    flange = _LED_FLANGE_MAX_MM.get(diameter_mm, float(diameter_mm))
    outline = _circle_outline(_to_mm(pins), flange, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else f"led-{diameter_mm}mm" + ("-rgb" if rgb else "")
    fp_name = name if name is not None else (
        f"RGB LED, {diameter_mm} mm round, 4 legs" if rgb else f"LED, {diameter_mm} mm round"
    )
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=body_height,
        # An RGB LED is diffused: its dome is milky, lit or not, where a one-colour LED is the
        # colour it shines.
        body=BodySpec(
            archetype="led-round", dims={"diameter": flange}, color=RGB_LED_DOME if rgb else None
        ),
        lead_diameter=lead_diameter,
        polarized=True,
    )


# ---------------------------------------------------------------------------
# Pin headers
# ---------------------------------------------------------------------------


def pin_header_footprint(
    *,
    rows: int,
    cols: int,
    mirror_image: bool = False,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """Pin header, single or dual row, 2.54 mm pitch. Pin 1 is the anchor at (0,0).

    1xN: pins run left to right, 1, 2, 3, ... N.
    2xN: zig-zag, odd pins along row 0 and each even pin across from the odd one before it.
    Numbered as every cable, programmer and Raspberry Pi has it (``hdr-2xN-std``).
    ``mirror_image`` runs the row the other way, which is what ``hdr-2xN`` always was and, for
    the boards saved with it, stays (``SUPERSEDED_FOOTPRINTS``).
    """
    if not mirror_image and rows not in (1, 2):
        raise ValueError(f"pin_header_footprint: a header strip is 1 or 2 rows (got {rows}).")
    if not isinstance(cols, int) or cols < 1:
        raise ValueError(f"pin_header_footprint: cols must be a positive integer (got {cols}).")
    lead_diameter = 0.64 if lead_diameter_mm is None else lead_diameter_mm
    standard = _numbered_as_made(rows, cols, mirror_image)
    pins_t = _standard_header_pins(cols) if standard else _header_pins(rows, cols)
    outline = _rect_outline(_to_mm(pins_t), 0, 0, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else f"hdr-{rows}x{cols}{STANDARD_NUMBERING if standard else ''}"
    fp_name = name if name is not None else f"Pin header, {rows}x{cols}"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins_t,
        body_outline=outline,
        body_height=8.5,
        body=BodySpec(
            archetype="pin-header",
            dims={
                "length": (cols - 1) * STANDARD_PITCH_MM,
                "width": (rows - 1) * STANDARD_PITCH_MM,
                "height": 8.5,
            },
        ),
        lead_diameter=lead_diameter,
        polarized=False,
    )


def _header_pins(rows: int, cols: int) -> tuple[FootprintPin, ...]:
    """A header's pins: 1xN left to right, 2xN zig-zag with pin 2 across from pin 1."""
    pins: list[FootprintPin] = []
    if rows == 1:
        for i in range(cols):
            pins.append(_make_pin(str(i + 1), i, 0))
    else:
        for i in range(cols):
            pins.append(_make_pin(str(2 * i + 1), i, 0))
            pins.append(_make_pin(str(2 * i + 2), i, 1))
    return tuple(pins)


#: What the id of a two-row header numbered as the real part ends in.
STANDARD_NUMBERING = "-std"


def _numbered_as_made(rows: int, cols: int, mirror_image: bool) -> bool:
    """Whether a header has the ``-std`` numbering: one row, or a single pair, is its own
    mirror image and keeps the id it has."""
    return rows == 2 and cols >= 2 and not mirror_image


def _standard_header_pins(cols: int) -> tuple[FootprintPin, ...]:
    """A two-row header's pins as made: looking from pin 1 to pin 3, pin 2 is on the LEFT
    (KiCad's PinHeader_2xNN and IDC-Header_2xNN, the Raspberry Pi's, Microchip's 6-pin ISP
    drawing in AVR042). The row runs towards -col from pin 1, which keeps pin 1 at the anchor,
    the odd pins on row 0 and everything lying off the last row where it was."""
    return tuple(_make_pin(pin.number, -pin.d_col, pin.d_row) for pin in _header_pins(2, cols))


def _one_or_two_rows(rows: int, cols: int, caller: str) -> None:
    if rows not in (1, 2):
        raise ValueError(f"{caller}: a header strip is 1 or 2 rows (got {rows}).")
    if not isinstance(cols, int) or cols < 1:
        raise ValueError(f"{caller}: cols must be a positive integer (got {cols}).")


#: A female header's moulding, standing: KiCad 10's PinSocket_1xNN_P2.54mm_Vertical and
#: its model. The same number as ``MODULE_SEAT_SOCKETED_MM``, because it is the same strip.
PIN_SOCKET_HEIGHT_MM: Mm = 8.5


def pin_socket_footprint(
    *,
    rows: int,
    cols: int,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """Female header ("pin socket"), single or dual row, 2.54 mm pitch, standing up.

    A strip of two rows is numbered as KiCad's PinSocket_2xNN is, which is the mirror image
    of the header's: a socket is looked into, a header looked down on. The moulding is one pitch per hole,
    as a header's is, and :data:`PIN_SOCKET_HEIGHT_MM` tall.
    """
    _one_or_two_rows(rows, cols, "pin_socket_footprint")
    pins_t = _header_pins(rows, cols)
    return Footprint(
        id=id if id is not None else f"skt-{rows}x{cols}",
        name=name if name is not None else f"Female header, {rows}x{cols}",
        pins=pins_t,
        body_outline=_rect_outline(_to_mm(pins_t), 0, 0, COURTYARD_MARGIN_MM),
        body_height=PIN_SOCKET_HEIGHT_MM,
        body=BodySpec(
            archetype="pin-socket",
            dims={
                "length": (cols - 1) * STANDARD_PITCH_MM,
                "width": (rows - 1) * STANDARD_PITCH_MM,
                "height": PIN_SOCKET_HEIGHT_MM,
            },
        ),
        lead_diameter=0.64 if lead_diameter_mm is None else lead_diameter_mm,
        polarized=False,
    )


#: Where a right-angle part lies, in mm from its LAST pin row's centre towards increasing
#: row: ``(bodyFrom, bodyTo, pinReach)`` -- the moulding's near face, its far face, and the
#: tips of the pins. Measured off KiCad 10's PinHeader_1xNN_P2.54mm_Horizontal and
#: PinSocket_1xNN_P2.54mm_Horizontal, and the same from the second row of their 2xNN
#: siblings. A socket's contacts end inside its moulding, so its reach is its far face.
RIGHT_ANGLE_REACH_MM: dict[BodyArchetype, tuple[Mm, Mm, Mm]] = {
    "pin-header-ra": (1.5, 4.04, 10.04),
    "pin-socket-ra": (1.52, 10.03, 10.03),
}


def right_angle_header_footprint(
    *,
    rows: int,
    cols: int,
    female: bool = False,
    mirror_image: bool = False,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """A right-angle pin header (``hdr-RxC-ra``) or female header (``skt-RxC-ra``).

    Pins and numbering as the standing strip's. Every leg stands in its hole and bends over
    towards increasing row; the moulding and the pins lie flat past the last row, as far as
    :data:`RIGHT_ANGLE_REACH_MM` says, ``rows`` pitches high. The courtyard is all of it,
    the legs over their holes to the tips, because nothing else can stand there -- and a
    part is meant to put that far side over the edge (``REACHES_PAST_EDGE_BY_ARCHETYPE``).
    """
    _one_or_two_rows(rows, cols, "right_angle_header_footprint")
    archetype: BodyArchetype = "pin-socket-ra" if female else "pin-header-ra"
    body_from, body_to, pin_reach = RIGHT_ANGLE_REACH_MM[archetype]
    pitch = STANDARD_PITCH_MM
    half = pitch / 2
    standard = not female and _numbered_as_made(rows, cols, mirror_image)
    pins_t = _standard_header_pins(cols) if standard else _header_pins(rows, cols)
    first_x = -(cols - 1) * pitch if standard else 0.0
    min_x, max_x = first_x - half, first_x + (cols - 1) * pitch + half
    min_y, max_y = -half, (rows - 1) * pitch + pin_reach
    height = rows * pitch
    strip = "Female header" if female else "Pin header"
    return Footprint(
        id=id if id is not None else (
            f"{'skt' if female else 'hdr'}-{rows}x{cols}-ra{STANDARD_NUMBERING if standard else ''}"
        ),
        name=name if name is not None else f"{strip}, {rows}x{cols}, right angle",
        pins=pins_t,
        body_outline=(
            Point2(min_x, min_y),
            Point2(max_x, min_y),
            Point2(max_x, max_y),
            Point2(min_x, max_y),
        ),
        body_height=height,
        body=BodySpec(
            archetype=archetype,
            dims={
                "length": (cols - 1) * pitch,
                "width": body_to - body_from,
                "height": height,
                "bodyFrom": body_from,
                "bodyTo": body_to,
                "pinReach": pin_reach,
            },
        ),
        lead_diameter=0.64 if lead_diameter_mm is None else lead_diameter_mm,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# IDC box headers
# ---------------------------------------------------------------------------
#
# A 2xN pin header inside a moulded shroud with a key slot in one long wall: what a ribbon
# cable's IDC socket plugs into. Not a variant of ``pin_header_footprint``, because the one
# thing that matters about it is what a plain header does not have -- the key. A 2xN
# header can take an IDC socket either way round and nothing says which is right; a box
# header refuses the wrong one, and the slot is the mark the builder lines the cable's
# red stripe up with.
#
# The dimensions are Wurth Elektronik's WR-BHD 2.54 mm male box header, 61201621621
# (2x8, datasheet rev 002.001, 2026-08-30): pin-to-pin 17.78 mm and body length 27.98 mm,
# so the body is the pin span plus 10.2 mm for every size in the family; 9.0 mm wide,
# 9.1 mm tall above the board, and a 4.5 mm key slot in the middle of the long wall on the
# pin-1 row. The same outline is the common one across makers of this header, to within
# the 0.2 mm tolerance Wurth quotes on the length.

#: Wurth WR-BHD: body length minus the pin span, width, height above the board, key slot.
IDC_LENGTH_OVER_SPAN_MM: Mm = 10.2
IDC_WIDTH_MM: Mm = 9.0
IDC_HEIGHT_MM: Mm = 9.1
IDC_KEY_SLOT_MM: Mm = 4.5
#: The family runs from 2x3 (6 pins) to 2x32 (64 pins).
_IDC_MIN_PER_ROW = 3
_IDC_MAX_PER_ROW = 32


def box_header_footprint(
    *,
    pins_per_row: int,
    mirror_image: bool = False,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """A 2xN IDC box header, 2.54 mm pitch. Pin 1 is the anchor at (0,0).

    Numbered EXACTLY as the pin header is, ``mirror_image`` or not -- pin 1 and pin 2 are the pair
    in the first column, odd pins along row 0 -- because a straight ribbon cable with both
    ends keyed joins pin N to pin N. ``idc-2xN-std`` is the part as made; on its
    ``mirror_image``, ``idc-2xN``, a keyed cable puts every pin on its neighbour's. The key slot is in the long wall on the
    ODD-pin side (local -y), which is where Wurth draws it: next to the row pin 1 is in.
    """
    if not isinstance(pins_per_row, int) or not (
        _IDC_MIN_PER_ROW <= pins_per_row <= _IDC_MAX_PER_ROW
    ):
        raise ValueError(
            f"box_header_footprint: pins_per_row must be {_IDC_MIN_PER_ROW}.."
            f"{_IDC_MAX_PER_ROW} (got {pins_per_row})."
        )
    lead_diameter = 0.64 if lead_diameter_mm is None else lead_diameter_mm
    standard = not mirror_image
    pins_t = _standard_header_pins(pins_per_row) if standard else _header_pins(2, pins_per_row)
    length_mm = (pins_per_row - 1) * STANDARD_PITCH_MM + IDC_LENGTH_OVER_SPAN_MM
    outline = _rect_outline(_to_mm(pins_t), length_mm, IDC_WIDTH_MM, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else f"idc-2x{pins_per_row}{STANDARD_NUMBERING if standard else ''}"
    fp_name = name if name is not None else f"IDC box header, 2x{pins_per_row}"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins_t,
        body_outline=outline,
        body_height=IDC_HEIGHT_MM,
        body=BodySpec(
            archetype="box-header",
            dims={
                "length": length_mm,
                "width": IDC_WIDTH_MM,
                "height": IDC_HEIGHT_MM,
                "keySlot": IDC_KEY_SLOT_MM,
            },
        ),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# Wire-to-board headers
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class WireToBoardFamily:
    """One family of one-row wire-to-board headers, measured on KiCad 10's models of it.

    ``length = pitch x (pins - 1) + end``; the body is ``depth`` across the row and stands
    ``height`` above the board, its centre ``offset_y`` from the pin row (+y the side the
    housing reaches further to, which for a side entry is the face the plug goes in by).
    """

    name: str
    pitch_mm: Mm
    end_mm: Mm
    depth_mm: Mm
    height_mm: Mm
    offset_y_mm: Mm
    entry: Literal["top", "side"]
    min_pins: int
    max_pins: int
    #: Where pin 1's mark goes on the housing's top, from pin 1, mm: the back wall beside pin
    #: 1 of a top entry, the roof over it of a side entry, a KK 254's back wall -- the nearest
    #: place to pin 1 where a 0.8 mm disc lies all on the housing's top, measured on the mesh
    #: (``tests/test_wire_to_board.py``).
    pin_one_mark_mm: tuple[Mm, Mm] = (0.0, 0.0)


#: The posts of every family here are 0.64 mm square (JST eXH; Molex 22-27-2xx1 the
#: 0.025 in post every KK header has).
WIRE_TO_BOARD_POST_MM: Mm = 0.64

#: The drill this application's stock boards are sold with (``boardfamily``: every family's
#: ``drill_mm``). A wire-to-board housing on another pitch than the grid is held to it by
#: ``pins_on_the_grid``, and ``tests/test_wire_to_board.py`` holds this to the families.
STOCK_DRILL_MM: Mm = 1.0


def pins_on_the_grid(pitch_mm: Mm, drill_mm: Mm, post_mm: Mm = WIRE_TO_BOARD_POST_MM) -> int:
    """The most pins a housing ``pitch_mm`` apart can put into 2.54 mm holes of ``drill_mm``.

    THE ARITHMETIC, because the answer is not a matter of taste. A square post of side
    ``s`` in a round hole of diameter ``d`` can stand off the hole's centre along the row
    by at most ``e = sqrt((d/2)^2 - (s/2)^2) - s/2`` before a corner meets the bore. Centred
    on its holes, an n-pin housing has its end posts ``(n - 1) / 2 x |2.54 - pitch|`` off
    theirs. So n is the largest with ``(n - 1) x |2.54 - pitch| / 2 <= e``. A JST XH (2.50)
    in a 1.0 mm hole: e = sqrt(0.25 - 0.1024) - 0.32 = 0.064 mm, and its end posts are
    (n - 1) x 0.02 mm off -- 0.060 for 4 pins, which goes in, and 0.080 for 5, which does not.
    A housing on the grid's own pitch has no limit here, and is given its family's.
    """
    error = abs(STANDARD_PITCH_MM - pitch_mm)
    slack = math.sqrt((drill_mm / 2) ** 2 - (post_mm / 2) ** 2) - post_mm / 2
    if error < 1e-9:
        return 1_000
    return 1 + math.floor(2 * slack / error + 1e-9)


#: JST XH, 2.50 mm: B#B-XH-A is the top entry and S#B-XH-A the side entry (KiCad 10's
#: ``JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical`` and ``..._S2B-XH-A_..._Horizontal``, after JST's
#: eXH drawing: 7.4 mm long for 2 pins and 2.5 more a pin, 5.75 deep and 7.0 high, or 11.5
#: deep and 6.1 high on its side). Molex KK 254, 2.54 mm: AE-6410 (22-27-2xx1), whose
#: KF2510 clones are the same housing -- 2.54 mm a pin end to end, 5.8 deep and 11.7 high.
WIRE_TO_BOARD_FAMILIES: dict[str, WireToBoardFamily] = {
    "jst-xh": WireToBoardFamily(
        name="JST XH", pitch_mm=2.50, end_mm=4.9, depth_mm=5.75, height_mm=7.0,
        offset_y_mm=0.525, entry="top", min_pins=2,
        max_pins=pins_on_the_grid(2.50, STOCK_DRILL_MM), pin_one_mark_mm=(-0.9, -1.9),
    ),
    "jst-xh-side": WireToBoardFamily(
        name="JST XH", pitch_mm=2.50, end_mm=4.9, depth_mm=11.5, height_mm=6.1,
        offset_y_mm=3.45, entry="side", min_pins=2,
        max_pins=pins_on_the_grid(2.50, STOCK_DRILL_MM), pin_one_mark_mm=(0.0, 3.6),
    ),
    # KiCad's KK 254 model has a slot through its 3.2 mm base midway between each pair of
    # posts (|y| < 0.3 mm at x = 1.27 from a post), which the 2D view draws the board through.
    # It is KiCad's, and is NOT confirmed against Molex's 22-27-2xx1 drawing: whoever has the
    # drawing checks the base between posts. Its 11.7 mm friction wall is on the +y side, as
    # KiCad's footprint has it, so the posts stand in front of it seen from -y.
    "kk254": WireToBoardFamily(
        name="Molex KK 254", pitch_mm=2.54, end_mm=2.54, depth_mm=5.8, height_mm=11.7,
        offset_y_mm=0.0, entry="top", min_pins=2, max_pins=16, pin_one_mark_mm=(0.7, 2.4),
    ),
}


def wire_to_board_id(family: str, pins: int) -> str:
    """``jst-xh-3``, ``jst-xh-3-side``, ``kk254-3``: the id a family's n-pin header is."""
    if family == "jst-xh-side":
        return f"jst-xh-{pins}-side"
    return f"{family}-{pins}"


def wire_to_board_footprint(*, family: str, pins: int) -> Footprint:
    """A one-row wire-to-board header of ``pins`` pins. Pin 1 is the anchor at (0,0) and the
    pins go along +x one grid step apart, as a 1xN pin header's do -- the housing's own
    pitch is only its body, and where that is not the grid's (a JST XH) the count is held to
    what goes into the holes (``pins_on_the_grid``)."""
    spec = WIRE_TO_BOARD_FAMILIES.get(family)
    if spec is None:
        raise ValueError(f"wire_to_board_footprint: no family {family!r}.")
    if not isinstance(pins, int) or not spec.min_pins <= pins <= spec.max_pins:
        raise ValueError(
            f"wire_to_board_footprint: a {spec.name} header has {spec.min_pins}.."
            f"{spec.max_pins} pins on a 2.54 mm board (got {pins})."
        )
    pins_t = tuple(_make_pin(str(i + 1), i, 0) for i in range(pins))
    length_mm = round(spec.pitch_mm * (pins - 1) + spec.end_mm, 4)
    outline = _offset_rect_outline(
        _to_mm(pins_t), length_mm, spec.depth_mm, 0.0, spec.offset_y_mm, COURTYARD_MARGIN_MM
    )
    entry = "side entry" if spec.entry == "side" else "top entry"
    name = f"{spec.name}, {pins}-pin, {entry}" if family.startswith("jst-xh") else f"{spec.name}, {pins}-pin"
    dims: dict[str, Mm] = {"length": length_mm, "width": spec.depth_mm, "height": spec.height_mm}
    if spec.offset_y_mm:
        dims["offsetY"] = spec.offset_y_mm
    dims["markX"], dims["markY"] = spec.pin_one_mark_mm
    return Footprint(
        id=wire_to_board_id(family, pins),
        name=name,
        pins=pins_t,
        body_outline=outline,
        body_height=spec.height_mm,
        body=BodySpec(archetype="wire-to-board", dims=dims),
        lead_diameter=WIRE_TO_BOARD_POST_MM,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# Screw terminals
# ---------------------------------------------------------------------------


#: PDIP body length A, maximum, where it is longer than the formula above gives (MPDI002C N,
#: MPDI004 NT, MPDI008 N 600 mil) -- or KiCad's model of the package where that is longer
#: still, because the 3D view draws the model and DRC must not measure a smaller part.
_PDIP_LENGTH_MAX_MM: dict[tuple[int, bool], float] = {
    # A 4-pin DIP is an optocoupler's: Sharp's PC817X (D2-A03101EN) gives 4.58 +-0.5, so
    # 5.08; KiCad's DIP-4_W7.62mm model is 4.92.
    (4, False): 5.08,
    (14, False): 19.69,
    (18, False): 23.37,
    (20, False): 26.92,
    # Maxim's 21-0043 D (PDIP .300", in the MAX7219's datasheet), D for 24 pins: 1.265 in,
    # 32.13 mm; KiCad's DIP-24_W7.62mm model is 31.74.
    (24, False): 32.13,
    (28, False): 36.20,
    (40, True): 53.09,
}


#: A Phoenix MKDS 1,5's block is 9.8 mm deep (KiCad's model of it, MKDS-1,5-x-5.08: Phoenix's
#: own site refuses a script), and its pins are not in the middle of that: the block reaches
#: 5.2 mm behind the row and 4.6 mm in front of it, the front being the face its wires go in
#: by (``WIRE_ENTRY_BY_ARCHETYPE``). Measured off the mesh in ``tests/test_bodies.py``, like
#: the TO-92's.
SCREW_TERMINAL_BODY_OFFSET_MM = -0.3

#: And it stands 13.8 mm tall, screws included -- the same mesh's top, at every length, because
#: a block of any length is drawn from the 3-way model's slices (``ui/partmodels``). The
#: original said 10 (see ``MODEL_TOP_MM`` for why that is not kept).
SCREW_TERMINAL_HEIGHT_MM: Mm = 13.8


def screw_terminal_footprint(
    *,
    ways: int,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """Screw terminal block, 5.08 mm pitch (2 grid holes per way). Pin 1 is the
    anchor at (0,0).
    """
    if not isinstance(ways, int) or ways < 2:
        raise ValueError(f"screw_terminal_footprint: ways must be an integer >= 2 (got {ways}).")
    lead_diameter = 0.8 if lead_diameter_mm is None else lead_diameter_mm
    pins: list[FootprintPin] = []
    for i in range(ways):
        pins.append(_make_pin(str(i + 1), i * 2, 0))
    pins_t = tuple(pins)
    body_length_mm = ways * 5.08 + 1.5
    body_width_mm = 9.8
    outline = _offset_rect_outline(
        _to_mm(pins_t),
        body_length_mm,
        body_width_mm,
        0.0,
        SCREW_TERMINAL_BODY_OFFSET_MM,
        COURTYARD_MARGIN_MM,
    )
    fp_id = id if id is not None else f"screw-terminal-{ways}"
    fp_name = name if name is not None else f"Screw terminal, {ways}-way, 5.08 mm pitch"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins_t,
        body_outline=outline,
        body_height=SCREW_TERMINAL_HEIGHT_MM,
        body=BodySpec(
            archetype="screw-terminal",
            dims={
                "length": body_length_mm,
                "width": body_width_mm,
                "height": SCREW_TERMINAL_HEIGHT_MM,
                "offsetY": SCREW_TERMINAL_BODY_OFFSET_MM,
            },
        ),
        lead_diameter=lead_diameter,
        polarized=False,
    )


#: A vertical pluggable terminal's body. The HEADER is measured: KiCad's Phoenix
#: MSTBVA 2,5/N-G-5,08 STEP model (``Connector_Phoenix_MSTB.3dshapes``) spans the pin row
#: plus 3.54 mm at each end -- (N - 1) x 5.08 + 7.08, which is N x 5.08 + 2.0 -- is 8.6 mm
#: across and 12.0 mm tall. The PLUG standing in it is not in KiCad's library, so its depth
#: and the mated height are an ESTIMATE, written as one: a 5.08 mm screw plug is about 12 mm
#: deep, and seated in the header's collar the pair stands about 22 mm. The body is the
#: pair, because that is what occupies the board once the wires are in.
VERTICAL_TERMINAL_EXTRA_MM: Mm = 2.0
VERTICAL_TERMINAL_DEPTH_MM: Mm = 12.0
VERTICAL_TERMINAL_HEIGHT_MM: Mm = 22.0


def vertical_screw_terminal_footprint(
    *,
    ways: int,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """A pluggable screw terminal on a vertical header: the wires go in from ABOVE.

    Pinned exactly like ``screw_terminal_footprint`` -- 5.08 mm, two grid holes a way, pin 1
    at the anchor -- so swapping one for the other moves no pin. What differs is where the
    wire goes in, and that is why this is its own archetype rather than a flag: a side-entry
    terminal has a mouth that must face clear board and wants an edge, and this one has
    neither, which is exactly what makes it the right part for the middle of a board.
    """
    if not isinstance(ways, int) or ways < 2:
        raise ValueError(
            f"vertical_screw_terminal_footprint: ways must be an integer >= 2 (got {ways})."
        )
    lead_diameter = 0.8 if lead_diameter_mm is None else lead_diameter_mm
    pins = tuple(_make_pin(str(i + 1), i * 2, 0) for i in range(ways))
    body_length_mm = ways * 5.08 + VERTICAL_TERMINAL_EXTRA_MM
    outline = _rect_outline(
        _to_mm(pins), body_length_mm, VERTICAL_TERMINAL_DEPTH_MM, COURTYARD_MARGIN_MM
    )
    return Footprint(
        id=id if id is not None else f"screw-terminal-{ways}-v",
        name=(
            name
            if name is not None
            else f"Screw terminal, {ways}-way, 5.08 mm pitch, vertical (wires from above)"
        ),
        pins=pins,
        body_outline=outline,
        body_height=VERTICAL_TERMINAL_HEIGHT_MM,
        body=BodySpec(
            archetype="screw-terminal-vertical",
            dims={
                "length": body_length_mm,
                "width": VERTICAL_TERMINAL_DEPTH_MM,
                "height": VERTICAL_TERMINAL_HEIGHT_MM,
            },
        ),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# Flying leads: a part that is not on this board
# ---------------------------------------------------------------------------
#
# A pot on the panel, a jack, a footswitch, a DC socket, a speaker: none of them sits on the
# perfboard, and every one of them is wired to it. What the BOARD has of such a part is a row
# of pads with a wire soldered into each, so that row is the part's footprint -- exactly as
# KiCad assigns a ``Connector_Wire:SolderWire`` footprint to a panel pot's symbol. Nothing
# downstream needed to learn anything: the pads are pins, so connectivity, LVS, the router,
# the placer and DRC treat the part as they treat any other, and its nets are checked all
# the way to the pads its wires land in.
#
# What the part IS -- a 100k log pot, a 6.35 mm jack -- is on the part (its value, its pin
# names, its declared symbol), because the package here cannot say; that is
# ``model.PartSymbol``'s whole reason to exist.

#: How tall the wires stand where they leave the pads: a jacketed wire soldered in from the
#: component side and bent over towards the edge. An estimate, and only ever compared with a
#: height limit and with the heights of the other parts in phase 7.
FLYING_LEADS_HEIGHT_MM: Mm = 3.0
#: The tinned end of a 22-24 AWG stranded wire, which is what goes through the hole.
FLYING_LEAD_DIAMETER_MM: Mm = 0.6
#: The shortest and longest wire an id may ask for, in whole millimetres.
FLYING_LEAD_MIN_MM = 10
FLYING_LEAD_MAX_MM = 3000


def flying_leads_footprint(
    *,
    wires: int,
    step: int = 1,
    length_mm: int | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """The pads a part off the board is wired into: ``wires`` in a row, ``step`` holes apart.

    Pin N is the pad the wire from the part's lead N lands in, so the netlist's numbers are
    the part's own and nothing is renumbered. ``length_mm`` is how long each wire is cut, when
    somebody knows -- it is a fact about the enclosure, not the board, and ``None`` makes the
    guide say "cut to fit" rather than invent a number.
    """
    if not isinstance(wires, int) or wires < 1:
        raise ValueError(f"flying_leads_footprint: wires must be an integer >= 1 (got {wires}).")
    if not isinstance(step, int) or not 1 <= step <= _MAX_STEP_HOLES:
        raise ValueError(f"flying_leads_footprint: step must be 1..{_MAX_STEP_HOLES} (got {step}).")
    if length_mm is not None and not FLYING_LEAD_MIN_MM <= length_mm <= FLYING_LEAD_MAX_MM:
        raise ValueError(
            f"flying_leads_footprint: length must be {FLYING_LEAD_MIN_MM}.."
            f"{FLYING_LEAD_MAX_MM} mm (got {length_mm})."
        )
    pins = tuple(_make_pin(str(i + 1), i * step, 0) for i in range(wires))
    outline = _rect_outline(_to_mm(pins), 0, 0, COURTYARD_MARGIN_MM)
    span_mm = (wires - 1) * step * STANDARD_PITCH_MM
    fp_id = id if id is not None else (
        f"wire-{wires}"
        + (f"-p{step}" if step != 1 else "")
        + (f"-l{length_mm}" if length_mm is not None else "")
    )
    if name is None:
        name = f"Flying leads, {wires} {'wire' if wires == 1 else 'wires'} to a part off the board"
        if length_mm is not None:
            name += f", {length_mm} mm"
    return Footprint(
        id=fp_id,
        name=name,
        pins=pins,
        body_outline=outline,
        body_height=FLYING_LEADS_HEIGHT_MM,
        body=BodySpec(
            archetype="flying-leads",
            dims={
                "length": span_mm + STANDARD_PITCH_MM,
                "width": STANDARD_PITCH_MM,
                "height": FLYING_LEADS_HEIGHT_MM,
                # Only when known, so a footprint without one carries no key saying zero.
                **({"wireLength": float(length_mm)} if length_mm is not None else {}),
            },
        ),
        lead_diameter=FLYING_LEAD_DIAMETER_MM,
        polarized=False,
    )


def flying_lead_length_mm(footprint: Footprint) -> Mm | None:
    """How long a flying-leads footprint's wires are cut, or ``None`` when it does not say."""
    if footprint.body.archetype != "flying-leads":
        return None
    return footprint.body.dims.get("wireLength")


#: The symbol a package draws a part as, for the packages whose symbol a declaration can keep
#: drawing once the part is off the board. Anything else was a box or a connector there too.
_SYMBOL_KEPT_OFF_BOARD: dict[BodyArchetype, PartSymbol] = {
    "potentiometer": "potentiometer",
    "led-round": "led",
}


@dataclass(frozen=True, slots=True)
class OffBoardMount:
    """What a part becomes when it is taken off the board and wired to it instead."""

    footprint_id: str
    pin_names: PinNames
    symbol: PartSymbol | None


def off_board_mount(
    part: ComponentInstance | SchematicPart, footprint: Footprint
) -> OffBoardMount:
    """The same part, off the board: its pads, and everything its package used to say.

    A package knows things the pads do not -- an LED's ``A`` and ``K``, an electrolytic's
    ``+`` -- and a pot's package is what drew it as a pot. Swapping the footprint alone would
    throw all of that away and leave a part whose polarity nobody can read any more, so the
    names the package gave the leads become the part's own (its declared ones still win),
    and the symbol the package drew becomes a declared one where ``PartSymbol`` has it.

    Where the package's pins already stand in one row, evenly spaced and in number order --
    a pot, a resistor, an LED, a header -- the pads keep their spacing, so on a placed part
    every pad lands in the hole its pin was in and the copper on the board still reaches it.

    Raises ``ValueError`` for a part whose pins are not numbered 1 to N: pad N carries the
    wire from lead N, and a relay numbered 1, 2, 3, 5, 6 has no row of pads that says so.
    """
    numbers = [pin.number for pin in footprint.pins]
    if numbers != [str(n) for n in range(1, len(numbers) + 1)]:
        raise ValueError(
            f"{part.ref}'s pins are not numbered 1 to {len(numbers)}, so there is no row of "
            "pads that keeps each wire on its own number."
        )
    if footprint.body.archetype == "flying-leads":
        return OffBoardMount(footprint.id, part.pin_names, part.symbol)
    names = {pin.number: name for pin in footprint.pins if (name := pin_name_of(part, pin))}
    symbol = part.symbol
    if symbol is None:
        symbol = _SYMBOL_KEPT_OFF_BOARD.get(footprint.body.archetype)
    return OffBoardMount(
        footprint_id=flying_leads_footprint(
            wires=len(numbers), step=_row_step(footprint.pins)
        ).id,
        pin_names=normalized_pin_names(names),
        symbol=symbol,
    )


def _row_step(pins: tuple[FootprintPin, ...]) -> int:
    """The spacing of pins that run along row 0 from the anchor, evenly; 1 for anything else."""
    if len(pins) < 2 or any(pin.d_row != 0 for pin in pins):
        return 1
    step = pins[1].d_col
    if not 1 <= step <= _MAX_STEP_HOLES:
        return 1
    if all(pin.d_col == index * step for index, pin in enumerate(pins)):
        return step
    return 1


# ---------------------------------------------------------------------------
# Potentiometer
# ---------------------------------------------------------------------------


def potentiometer_footprint(
    *,
    body_diameter_mm: Mm | None = None,
    body_height_mm: Mm | None = None,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """Potentiometer, perfboard-friendly inline variant: 3 pins in a row, one hole
    apart, with the round body centred over them (real panel pots have pins that
    don't sit on a clean 2.54 mm grid; this is the on-grid approximation, same
    philosophy as to92_footprint).
    """
    body_diameter = 16 if body_diameter_mm is None else body_diameter_mm
    body_height = 10 if body_height_mm is None else body_height_mm
    lead_diameter = 0.5 if lead_diameter_mm is None else lead_diameter_mm
    pins = (_make_pin("1", 0, 0), _make_pin("2", 1, 0), _make_pin("3", 2, 0))
    outline = _circle_outline(_to_mm(pins), body_diameter, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else "pot-3"
    fp_name = name if name is not None else "Potentiometer, 3-pin inline"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=body_height,
        body=BodySpec(archetype="potentiometer", dims={"diameter": body_diameter, "height": body_height}),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# Tactile switch
# ---------------------------------------------------------------------------


def tactile_switch_footprint(
    *,
    body_size_mm: Mm | None = None,
    body_height_mm: Mm | None = None,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """Tactile switch, perfboard-friendly 4-pin variant: pins at the corners of a
    2-hole x 1-hole rectangle (pins 1/2 on the left, both the same node; pins
    3/4 on the right, both the same node) - the on-grid approximation of the
    common 4-leg tactile switch.
    """
    body_size = 6.0 if body_size_mm is None else body_size_mm
    body_height = 4.3 if body_height_mm is None else body_height_mm
    lead_diameter = 0.5 if lead_diameter_mm is None else lead_diameter_mm
    pins = (_make_pin("1", 0, 0), _make_pin("2", 0, 1), _make_pin("3", 2, 0), _make_pin("4", 2, 1))
    outline = _rect_outline(_to_mm(pins), body_size, body_size, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else "sw-tactile"
    fp_name = name if name is not None else "Tactile switch, 4-pin"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=body_height,
        body=BodySpec(archetype="tactile-switch", dims={"width": body_size, "depth": body_size}),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# THE PUSH BUTTON AS MADE. ``sw-tactile`` above is on a 2 x 1 hole rectangle, and no 6 x 6 mm
# button is: its legs stand 6.5 x 4.5 mm apart, which on a 2.54 mm grid -- and across a
# breadboard's gutter, where everybody first plugs one in -- is three holes by two. And which
# legs are which matters more than where they are: the two 6.5 mm apart are one strip of metal
# through the switch, the two 4.5 mm apart are what pressing it joins. ``sw-tactile`` calls its
# 2.54 mm pair one node; a netlist's pins 1 and 2 put there are a button pressed for ever.
#
# These are numbered as KiCad's SW_PUSH footprints are, so a netlist's pins land on them as
# they are: pin 1 and pin 2 are the switched pair, down one side; pins 3 and 4 are the far
# side, joined inside to 1 and 2. The names say so -- A, B, A, B -- where a builder reads them.

#: Size -> (holes across the joined pair, holes down the switched pair, body, height). The
#: legs as KiCad's SW_PUSH_6mm (6.5 x 4.5 mm) and SW_PUSH-12mm (12.5 x 5.0 mm) have them;
#: the heights to the top of the plunger, measured off the models KiCad draws them with.
PUSH_BUTTON_SIZES: dict[str, tuple[int, int, Mm, Mm]] = {
    "6x6": (3, 2, 6.0, 4.3),
    "12x12": (5, 2, 12.0, 8.5),
}


def push_button_footprint(size: str) -> Footprint:
    """A 4-leg tactile push button as made, ``sw-tactile-<size>``: see above."""
    across, down, body_size, body_height = PUSH_BUTTON_SIZES[size]
    pins = (
        _make_pin("1", 0, 0, "A"),
        _make_pin("2", 0, down, "B"),
        _make_pin("3", across, 0, "A"),
        _make_pin("4", across, down, "B"),
    )
    return Footprint(
        id=f"sw-tactile-{size}",
        name=f"Tactile switch, {size.replace('x', ' x ')} mm",
        pins=pins,
        body_outline=_rect_outline(_to_mm(pins), body_size, body_size, COURTYARD_MARGIN_MM),
        body_height=body_height,
        body=BodySpec(archetype="tactile-switch", dims={"width": body_size, "depth": body_size}),
        lead_diameter=0.7 if size == "6x6" else 1.0,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# HC-49 crystal
# ---------------------------------------------------------------------------


def crystal_hc49_footprint(
    *,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """HC-49/U crystal, mounted standing upright on 2 leads, 2 holes apart (5.08 mm;
    the real lead pitch is 4.88 mm, close enough that this is the standard
    perfboard approximation).

    THE CAN IS 11.05 x 4.65 mm ON THE BOARD, along its leads and across them. The original
    engine had 4.65 x 3.5 -- the can's thickness along the leads, and a height (the low
    HC-49/S is 3.5 mm tall) across them -- so the footprint, its courtyard and every check
    reading them thought the part a third of its length. On atmega328-relay the crystal
    stood on one of U1's pins and DRC saw nothing; the 3D view, drawing KiCad's real
    HC-49/U, showed it. A recorded divergence from the TypeScript golden, pinned by
    ``test_the_crystal_is_as_long_as_the_can`` in tests/test_footprints.py.
    """
    lead_diameter = 0.45 if lead_diameter_mm is None else lead_diameter_mm
    pins = (_make_pin("1", 0, 0), _make_pin("2", 2, 0))
    outline = _rect_outline(_to_mm(pins), 11.05, 4.65, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else "xtal-hc49"
    fp_name = name if name is not None else "Crystal, HC-49/U"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=13.46,
        body=BodySpec(archetype="crystal-hc49", dims={"width": 11.05, "depth": 4.65}),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# Small relay
# ---------------------------------------------------------------------------


def relay_footprint(
    *,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """Small SPDT relay, an on-grid approximation of no particular part: 2 coil pins in
    one column (2 holes apart), 3 switch pins (NO/COM/NC) in a second column 5 holes over
    (1 hole apart from each other). It is NOT the Songle SRD's arrangement, whose COM
    stands alone between the coil legs at one end -- that relay is :func:`srd_relay_footprint`.
    Real relay pinouts are rarely a clean 2.54 mm grid; verify against your specific part's
    datasheet before relying on this for anything but layout planning.
    """
    lead_diameter = 0.6 if lead_diameter_mm is None else lead_diameter_mm
    pins = (
        _make_pin("1", 0, 0),  # coil
        _make_pin("2", 0, 2),  # coil
        _make_pin("3", 5, 0),  # NO
        _make_pin("4", 5, 1),  # COM
        _make_pin("5", 5, 2),  # NC
    )
    outline = _rect_outline(_to_mm(pins), 19, 15, COURTYARD_MARGIN_MM)
    fp_id = id if id is not None else "relay-spdt"
    fp_name = name if name is not None else "Small SPDT relay"
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=15,
        body=BodySpec(archetype="relay-box", dims={"length": 19, "width": 15}),
        lead_diameter=lead_diameter,
        polarized=False,
    )


#: How far the Songle SRD's body sits towards its contacts from the middle of the holes its
#: legs are bent into, in mm. Its legs, measured from COM (Songle's drilling drawing): the
#: coil pair 2.0 along and 6.0 either side, the contacts 14.2 along and 6.0 either side; the
#: body from 1.4 behind COM to 17.7 past it. The holes are 1 and 6 pitches along and 2
#: either side, so the legs land 0.54 and 1.04 mm short along the body; standing the body
#: 0.52 mm on from COM's hole halves the worst of it. Every leg then bends 0.92 mm across
#: and at most 0.52 along -- COM 0.52, a coil leg 0.92, a contact leg 1.06 in all.
SRD_BODY_OFFSET_MM = 1.05


def srd_relay_footprint() -> Footprint:
    """The Songle SRD relay -- SRD-05VDC-SL-C and its family, and Sanyou's SRD of the same
    outline -- with its legs bent to the nearest holes.

    Its legs are not on the 2.54 mm grid (see ``SRD_BODY_OFFSET_MM`` for how far each one
    bends), which is why ``relay-spdt`` was never this part: that is a grid of no particular
    relay, with COM between the other two contacts. Here COM is where the SRD has it, alone
    between the coil legs at one end, and the contacts are the pair at the other.

    Numbered as KiCad's ``Relay_SPDT_SANYOU_SRD_Series_Form_C``, so a netlist drawn on it
    lands as drawn: 1 COM, 2 and 5 the coil, 3 NO, 4 NC. Songle's wiring diagram, drawn from
    the legs, rests the blade on the contact on the coil leg's side that KiCad's footprint,
    seen from the top, calls 4 -- and LCSC's model of the SRD-05VDC-SL-C agrees. The body is
    Songle's 19.1 x 15.5 x 15.3 mm maximum.
    """
    pins = (
        _make_pin("1", 0, 0),  # COM
        _make_pin("2", 1, 2),  # coil
        _make_pin("3", 6, 2),  # NO
        _make_pin("4", 6, -2),  # NC
        _make_pin("5", 1, -2),  # coil
    )
    length, width = 19.1, 15.5
    outline = _offset_rect_outline(
        _to_mm(pins), length, width, SRD_BODY_OFFSET_MM, 0.0, COURTYARD_MARGIN_MM
    )
    return Footprint(
        id="relay-srd",
        name="Songle SRD relay",
        pins=pins,
        body_outline=outline,
        body_height=15.3,
        body=BodySpec(
            archetype="relay-box",
            dims={"length": length, "width": width, "offsetX": SRD_BODY_OFFSET_MM},
        ),
        lead_diameter=0.6,
        polarized=False,
    )


#: ``relay-<family>``: the relays whose legs are measured, by family.
_RELAY_FAMILIES: dict[str, Callable[[], Footprint]] = {"srd": srd_relay_footprint}


# ---------------------------------------------------------------------------
# The generic box: whatever the sixty-one are not
# ---------------------------------------------------------------------------
#
# THE ARCHETYPE WAS ALREADY HERE AND NOTHING BUILT ONE. `generic-box` is coloured by
# `ui/bodies.py`, phased by `guide.PHASE_BY_ARCHETYPE`, drawn as a labelled box by
# `schematic.py` and extruded in 3D -- every consumer was ready for a part no generator
# produced. This is that generator, and it is the answer to "the library does not have my
# part": a rectangular package with a grid of leads covers a sensor board, a transformer,
# a seven-segment display, an optocoupler on an odd pitch and a module nobody has heard of.
#
# IT IS DELIBERATELY NOT A SHAPE EDITOR. An arbitrary outline would have to be STORED, and
# stored geometry is a document field, and a document field reopens the byte-for-byte .perf
# format for something that can be computed -- the same argument PLAN.md D6 makes about
# meshes makes about a shipped library. A box, a pin grid and three millimetre
# dimensions is what fits in an id, and an id is what a document already carries.


def generic_box_footprint(
    *,
    cols: int,
    rows: int,
    width_mm: Mm,
    depth_mm: Mm,
    height_mm: Mm,
    col_step: int = 1,
    row_step: int = 1,
    offset_x_mm: Mm = 0.0,
    offset_y_mm: Mm = 0.0,
    anticlockwise: bool = False,
    lead_diameter_mm: Mm | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """A rectangular part with a grid of leads, sized in grid steps and millimetres.

    ``offset_x_mm``/``offset_y_mm`` move the BODY off the centre of its pins, in the
    footprint's own frame (+x along the columns, +y down the rows). That is a module whose
    header runs along one edge of its board -- a CAN transceiver breakout, a buck module, a
    display -- and without it such a part could only be described as a body centred on its
    pins, reaching as far past the header on the side it does not reach as on the side it
    does. Zero is the default and is not written into the id, so every id this generator
    produced before the offset existed still names the same part.

    Pin 1 is the anchor at (0,0) like every other footprint here, and the rest are numbered
    ROW BY ROW, left to right and then down. That is a choice this generator has to make and
    cannot derive: a DIP is numbered anti-clockwise down one side and back up the other, a
    module's silkscreen is numbered straight across, and nothing in an id says which package
    convention an unknown part follows. Straight across is the one a person reading a
    two-row header or a display module expects -- and `dip_footprint` already exists for
    when the answer is the other one.

    ``anticlockwise`` (``-ccw``) is that other one under a body that is not a chip's: two
    columns numbered as ``dip_footprint`` numbers them, down the first and back up the
    second. A 7-segment display is pinned like a DIP and is a 19 x 12.7 mm block 8 mm
    tall, and as a DIP it would be drawn as a 4 mm chip with a notch it does not have.

    ``col_step``/``row_step`` are whole grid steps, so a part on a 5.08 mm pitch is
    ``col_step=2``. A single row or column forces its own step to 1: with one line of pins
    the other spacing describes nothing, and leaving it free would give one part two ids.
    """
    if cols < 1 or rows < 1:
        raise ValueError("a generic box needs at least one pin")
    if cols * rows > _MAX_BOX_PINS:
        raise ValueError(f"a generic box is limited to {_MAX_BOX_PINS} pins")
    if col_step < 1 or row_step < 1:
        raise ValueError("pin steps are whole grid steps and start at 1")
    if width_mm <= 0 or depth_mm <= 0 or height_mm <= 0:
        raise ValueError("a body needs a positive width, depth and height")
    if abs(offset_x_mm) > _MAX_BODY_MM or abs(offset_y_mm) > _MAX_BODY_MM:
        raise ValueError(f"a body offset is limited to {_MAX_BODY_MM} mm either way")
    if anticlockwise and cols != 2:
        raise ValueError("a box numbered as a DIP has two columns")
    # One line of pins has no second spacing to describe, so it gets exactly one spelling.
    col_step = col_step if cols > 1 else 1
    row_step = row_step if rows > 1 else 1

    lead_diameter = 0.6 if lead_diameter_mm is None else lead_diameter_mm
    if anticlockwise:
        down = [(0, row) for row in range(rows)]
        up = [(1, row) for row in reversed(range(rows))]
        pins = tuple(
            _make_pin(str(index + 1), col * col_step, row * row_step)
            for index, (col, row) in enumerate(down + up)
        )
    else:
        pins = tuple(
            _make_pin(str(row * cols + col + 1), col * col_step, row * row_step)
            for row in range(rows)
            for col in range(cols)
        )
    outline = _offset_rect_outline(
        _to_mm(pins), width_mm, depth_mm, offset_x_mm, offset_y_mm, COURTYARD_MARGIN_MM
    )
    offset = offset_x_mm != 0 or offset_y_mm != 0
    offset_token = (
        f"-o{_format_mm_token(offset_x_mm)}x{_format_mm_token(offset_y_mm)}" if offset else ""
    )
    fp_id = id if id is not None else (
        f"box-{cols}x{rows}-p{col_step}-r{row_step}-{_format_mm_token(width_mm)}"
        f"x{_format_mm_token(depth_mm)}x{_format_mm_token(height_mm)}{offset_token}"
        + ("-ccw" if anticlockwise else "")
    )
    fp_name = name if name is not None else (
        f"Custom part, {cols}x{rows} pins, {_format_mm_token(width_mm)}"
        f"x{_format_mm_token(depth_mm)}x{_format_mm_token(height_mm)} mm"
        + (
            f", body offset {_format_mm_token(offset_x_mm)}, "
            f"{_format_mm_token(offset_y_mm)} mm"
            if offset
            else ""
        )
        + (", numbered as a DIP" if anticlockwise else "")
    )
    dims: dict[str, Mm] = {"width": width_mm, "depth": depth_mm, "height": height_mm}
    if offset:
        # Only when there is one, like the id: a dims dict that grew two zero keys would be
        # a footprint that compares unequal to the one it is.
        dims["offsetX"] = offset_x_mm
        dims["offsetY"] = offset_y_mm
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=height_mm,
        body=BodySpec(archetype="generic-box", dims=dims),
        lead_diameter=lead_diameter,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# A module: a small board of its own, on header pins
# ---------------------------------------------------------------------------
#
# A BOX WAS THE WRONG SHAPE FOR THE COMMONEST THING ON A HOBBY BOARD. An ESP32 devkit, an
# Arduino Nano, a CAN transceiver breakout: each is a circuit board of its own standing on
# its pins, and ``box-`` described it as a solid block from the board up -- which DRC,
# the 3D view and the guide all then believed. What matters about a module is not its
# height as a block but three things a box cannot say: where its pins are (the only part of
# it on this board's grid), how big its own board is, and how high that board sits -- 8.5 mm
# up in a female header, which is how a devkit is usually fitted so it can come out again,
# or a couple of millimetres on its own pins' plastic when it is soldered straight in.

#: A module's own circuit board, which nearly every hobby module is made on.
MODULE_PCB_MM: Mm = 1.6

#: The two ways a module is fitted, as the height of its board's underside above this one.
#: A standard 2.54 mm female header is 8.5 mm tall; a male header's plastic spacer 2.5 mm.
MODULE_SEAT_SOCKETED_MM: Mm = 8.5
MODULE_SEAT_SOLDERED_MM: Mm = 2.5


def module_footprint(
    *,
    cols: int,
    rows: int,
    width_mm: Mm,
    depth_mm: Mm,
    top_mm: Mm,
    seat_mm: Mm,
    col_step: int = 1,
    row_step: int = 1,
    offset_x_mm: Mm = 0.0,
    offset_y_mm: Mm = 0.0,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """A module on header pins: its pins on the grid, its own board above them.

    The pins are laid out and numbered exactly as ``generic_box_footprint`` does -- a grid
    of ``cols`` x ``rows``, ``col_step``/``row_step`` holes apart, numbered ROW BY ROW from
    the anchor -- so a module and a box with the same pins are pinned the same, and what a
    module's own silkscreen calls each pin is the part's ``pinNames``, not the footprint's.

    ``width_mm`` x ``depth_mm`` is the module's board (x along the columns, y down the
    rows), placed off the pins' centre by the offset exactly as a box is. ``seat_mm`` is how
    high its underside sits above this board and ``top_mm`` how far its tallest part stands
    above its own board, so the part is ``seat + 1.6 + top`` tall -- which is what DRC's
    height rules and the guide measure.
    """
    if cols < 1 or rows < 1:
        raise ValueError("a module needs at least one pin")
    if cols * rows > _MAX_BOX_PINS:
        raise ValueError(f"a module is limited to {_MAX_BOX_PINS} pins")
    if col_step < 1 or row_step < 1:
        raise ValueError("pin steps are whole grid steps and start at 1")
    if min(width_mm, depth_mm, top_mm, seat_mm) <= 0:
        raise ValueError("a module needs a positive board size, top and seat")
    if abs(offset_x_mm) > _MAX_BODY_MM or abs(offset_y_mm) > _MAX_BODY_MM:
        raise ValueError(f"a body offset is limited to {_MAX_BODY_MM} mm either way")
    # One line of pins has no second spacing to describe, so it gets exactly one spelling.
    col_step = col_step if cols > 1 else 1
    row_step = row_step if rows > 1 else 1

    pins = tuple(
        _make_pin(str(row * cols + col + 1), col * col_step, row * row_step)
        for row in range(rows)
        for col in range(cols)
    )
    size = f"{_format_mm_token(width_mm)}x{_format_mm_token(depth_mm)}"
    offset = offset_x_mm != 0 or offset_y_mm != 0
    offset_token = (
        f"-o{_format_mm_token(offset_x_mm)}x{_format_mm_token(offset_y_mm)}" if offset else ""
    )
    fp_id = id if id is not None else (
        f"mod-{cols}x{rows}-p{col_step}-r{row_step}-{size}x{_format_mm_token(top_mm)}"
        f"-s{_format_mm_token(seat_mm)}{offset_token}"
    )
    fp_name = name if name is not None else (
        f"Module, {cols}x{rows} pins, {_format_mm_token(width_mm)} x "
        f"{_format_mm_token(depth_mm)} mm, seated {_format_mm_token(seat_mm)} mm up"
    )
    return _module_from_pins(
        pins, fp_id, fp_name, width_mm, depth_mm, top_mm, seat_mm, offset_x_mm, offset_y_mm
    )


def two_header_module_footprint(
    *,
    first: int,
    second: int,
    row_step: int,
    width_mm: Mm,
    depth_mm: Mm,
    top_mm: Mm,
    seat_mm: Mm,
    offset_x_mm: Mm = 0.0,
    offset_y_mm: Mm = 0.0,
) -> Footprint:
    """A module with two headers of different lengths on opposite edges.

    The first header's ``first`` pins are row 0, the second's ``second`` pins row
    ``row_step`` holes down, the shorter one centred along the longer one, which is how the
    boards that have two (a QT-style I/O expander, an illuminated encoder) are made. They are
    numbered row by row, 1..first then first+1..first+second, exactly as ``module_footprint``
    numbers a grid, and no hole is made for a place on the lattice where the module has no
    pin. The two lengths differ by an even number of pins -- that is what centred means on a
    lattice -- and are not equal, because two equal rows are the grid ``mod-`` already
    spells and one footprint gets one spelling.
    """
    if first < 1 or second < 1:
        raise ValueError("a module needs at least one pin in each header")
    if first == second:
        raise ValueError("two headers of one length are a mod- grid")
    if (first - second) % 2:
        raise ValueError("the shorter header sits centred along the longer: the counts differ by an even number")
    if first + second > _MAX_BOX_PINS:
        raise ValueError(f"a module is limited to {_MAX_BOX_PINS} pins")
    if row_step < 1:
        raise ValueError("the headers are whole grid steps apart and start at 1")
    if min(width_mm, depth_mm, top_mm, seat_mm) <= 0:
        raise ValueError("a module needs a positive board size, top and seat")
    if abs(offset_x_mm) > _MAX_BODY_MM or abs(offset_y_mm) > _MAX_BODY_MM:
        raise ValueError(f"a body offset is limited to {_MAX_BODY_MM} mm either way")
    span = max(first, second)
    pins = tuple(
        _make_pin(str(number), (span - count) // 2 + col, row * row_step)
        for row, (count, start) in enumerate(((first, 1), (second, first + 1)))
        for col, number in enumerate(range(start, start + count))
    )
    size = f"{_format_mm_token(width_mm)}x{_format_mm_token(depth_mm)}"
    offset = offset_x_mm != 0 or offset_y_mm != 0
    offset_token = (
        f"-o{_format_mm_token(offset_x_mm)}x{_format_mm_token(offset_y_mm)}" if offset else ""
    )
    return _module_from_pins(
        pins,
        f"mod2-{first}x{second}-r{row_step}-{size}x{_format_mm_token(top_mm)}"
        f"-s{_format_mm_token(seat_mm)}{offset_token}",
        f"Module, {first}+{second} pins, {_format_mm_token(width_mm)} x "
        f"{_format_mm_token(depth_mm)} mm, seated {_format_mm_token(seat_mm)} mm up",
        width_mm, depth_mm, top_mm, seat_mm, offset_x_mm, offset_y_mm,
    )


def _module_from_pins(
    pins: tuple[FootprintPin, ...],
    fp_id: str,
    fp_name: str,
    width_mm: Mm,
    depth_mm: Mm,
    top_mm: Mm,
    seat_mm: Mm,
    offset_x_mm: Mm,
    offset_y_mm: Mm,
) -> Footprint:
    """The body, courtyard and height of a module whose pins are already laid out."""
    outline = _offset_rect_outline(
        _to_mm(pins), width_mm, depth_mm, offset_x_mm, offset_y_mm, COURTYARD_MARGIN_MM
    )
    offset = offset_x_mm != 0 or offset_y_mm != 0
    dims: dict[str, Mm] = {
        "width": width_mm,
        "depth": depth_mm,
        "top": top_mm,
        "seat": seat_mm,
    }
    if offset:
        dims["offsetX"] = offset_x_mm
        dims["offsetY"] = offset_y_mm
    return Footprint(
        id=fp_id,
        name=fp_name,
        pins=pins,
        body_outline=outline,
        body_height=seat_mm + MODULE_PCB_MM + top_mm,
        body=BodySpec(archetype="module-board", dims=dims),
        # A header pin: 0.64 mm square, in a female header's contact or through a hole.
        lead_diameter=0.64,
        polarized=False,
    )


# ---------------------------------------------------------------------------
# A surface-mount chip on a DIP adapter
# ---------------------------------------------------------------------------
#
# A PERFBOARD CANNOT TAKE A SOIC, AND NEARLY EVERY NEW CHIP IS ONE. The answer every
# hobbyist reaches for is a small adapter board: the chip soldered onto it, two rows of
# header pins under it, numbered as the DIP of the same pin count -- "pin connection 1:1",
# as one maker puts it, which is what lets a netlist drawn for the SOIC land on the board
# without a pin moving.
#
# The board is not a module's, and the difference is measured rather than chosen. Five
# makers' adapters were read, and two rules hold across them:
#
#   - ROWS: 0.3 inch for eight pins, 0.6 inch above. SparkFun's BOB-13655 and ProtoSupplies'
#     SOIC/MSOP/TSSOP-8 board are 0.3 inch, as is Adafruit's 8-pin breakout (1212); Adafruit's
#     14-, 16- and 20-pin breakouts (1210, 1207, 1206) and Gotronik's 28-pin PCB-124 (15.28 mm)
#     are 0.6 inch.
#   - OUTLINE: one pitch along per pin pair, and one pitch more than the rows across --
#     half a pitch of board past every hole. SparkFun's 8-pin is 10.16 x 10.16 mm and
#     Gotronik's 28-pin 17.78 x 35.56 mm, exactly; Adafruit's 20-pin is 17.79 x 25.63 mm,
#     a quarter of a millimetre long. ProtoSupplies' 11 x 10 mm is the outlier, by 0.8 mm.
#
# Boards are 1.6 mm thick (ProtoSupplies, Adafruit's 20-pin; Adafruit's 8-pin is half
# that), and stand on a male header's 2.5 mm plastic as a soldered-in module does.
#
# The chip is drawn and measured from JEDEC's outlines -- MS-012 (SOIC), MS-013 (SOIC over
# 16 pins, which is wide-body only), MO-150 (SSOP), MO-153 (TSSOP), MO-187 (MSOP). Its
# height is the outline's maximum, so the part is never shorter than the one in a hand;
# its length is ``ADAPTER_CHIP_END_MM`` past the end pins, within a millimetre of every
# common size, which is all a drawing needs. A SOIC-16 can also be wide-body; it is drawn
# narrow, 0.9 mm too low, because the narrow one is by far the commoner.

SmdPackage = Literal["soic", "ssop", "tssop", "msop"]
SMD_PACKAGES: tuple[SmdPackage, ...] = ("soic", "ssop", "tssop", "msop")


@dataclass(frozen=True, slots=True)
class _ChipOutline:
    #: Lead pitch along each side.
    pitch: Mm
    #: The moulded body's width across its two rows of legs.
    body: Mm
    #: Leg tip to leg tip, across.
    span: Mm
    #: Seated height, the outline's maximum.
    height: Mm


_CHIP_OUTLINES: dict[SmdPackage, _ChipOutline] = {
    "soic": _ChipOutline(pitch=1.27, body=3.9, span=6.0, height=1.75),
    "ssop": _ChipOutline(pitch=0.65, body=5.3, span=7.8, height=2.0),
    "tssop": _ChipOutline(pitch=0.65, body=4.4, span=6.4, height=1.2),
    "msop": _ChipOutline(pitch=0.65, body=3.0, span=4.9, height=1.1),
}
#: SOIC over 16 pins is made wide-body only (MS-013); MSOP over 8 pins is 0.5 mm pitch.
_WIDE_SOIC = _ChipOutline(pitch=1.27, body=7.5, span=10.3, height=2.65)
_FINE_MSOP = _ChipOutline(pitch=0.5, body=3.0, span=4.9, height=1.1)

#: How far the moulding runs past the outermost pins' centres, at each end together.
ADAPTER_CHIP_END_MM: Mm = 1.2
#: The adapter's own board, and how high it stands on its header pins' plastic.
ADAPTER_PCB_MM: Mm = MODULE_PCB_MM
ADAPTER_SEAT_MM: Mm = MODULE_SEAT_SOLDERED_MM
#: How far a male header's short tail stands above its plastic: 3 mm on the common
#: 2.5 / 3 / 6 mm strip. Through a 1.6 mm board it stands 1.4 mm proud -- taller than a
#: TSSOP or an MSOP, so on those it is the pins and not the chip that sets the height.
ADAPTER_PIN_TAIL_MM: Mm = 3.0
#: The leg tips stay at least half this inside the hole centres on either side: a chip
#: wider than that cannot sit between the rows, which is why an SSOP-8 needs 0.6 inch.
ADAPTER_ROW_CLEARANCE_MM: Mm = 1.0
_ADAPTER_MIN_PINS = 8
_ADAPTER_MAX_PINS = 56


def _chip_outline(package: SmdPackage, pin_count: int) -> _ChipOutline:
    if package == "soic" and pin_count > 16:
        return _WIDE_SOIC
    if package == "msop" and pin_count > 8:
        return _FINE_MSOP
    return _CHIP_OUTLINES[package]


def adapter_row_holes(package: SmdPackage, pin_count: int) -> int:
    """The rows' spacing, in grid steps, of the adapter a chip is usually sold for.

    Three (0.3 inch) for eight pins and fewer, six (0.6 inch) above -- and six for an
    eight-pin chip too wide to sit between rows three steps apart.
    """
    outline = _chip_outline(package, pin_count)
    narrow = 3
    if pin_count <= 8 and outline.span <= narrow * STANDARD_PITCH_MM - ADAPTER_ROW_CLEARANCE_MM:
        return narrow
    return 6


def smd_adapter_footprint(
    *,
    package: SmdPackage,
    pin_count: int,
    row_holes: int | None = None,
    id: str | None = None,
    name: str | None = None,
) -> Footprint:
    """A ``package`` chip of ``pin_count`` legs on a DIP adapter. Pin 1 is the anchor.

    The header pins are laid out and numbered exactly as ``dip_footprint`` lays out a DIP:
    1 to n/2 down the first column, the rest back up the second, ``row_holes`` grid steps
    across (``adapter_row_holes`` when not given). The chip's own pin N is the header's
    pin N, which is what every adapter in the section comment does.
    """
    if package not in _CHIP_OUTLINES:
        raise ValueError(f"smd_adapter_footprint: no package {package!r}")
    if (
        not isinstance(pin_count, int)
        or pin_count % 2 != 0
        or not _ADAPTER_MIN_PINS <= pin_count <= _ADAPTER_MAX_PINS
    ):
        raise ValueError(
            f"smd_adapter_footprint: pin_count must be even, {_ADAPTER_MIN_PINS}.."
            f"{_ADAPTER_MAX_PINS} (got {pin_count})."
        )
    default_rows = adapter_row_holes(package, pin_count)
    rows = default_rows if row_holes is None else row_holes
    if not 3 <= rows <= _MAX_STEP_HOLES:
        raise ValueError(f"smd_adapter_footprint: rows must be 3..{_MAX_STEP_HOLES} steps apart")
    chip = _chip_outline(package, pin_count)
    row_spacing_mm = rows * STANDARD_PITCH_MM
    if chip.span > row_spacing_mm - ADAPTER_ROW_CLEARANCE_MM:
        raise ValueError(
            f"smd_adapter_footprint: a {chip.span} mm {package.upper()} does not fit between "
            f"rows {row_spacing_mm:g} mm apart"
        )

    per_side = pin_count // 2
    pins: list[FootprintPin] = [_make_pin(str(i + 1), 0, i) for i in range(per_side)]
    pins.extend(
        _make_pin(str(per_side + i + 1), rows, per_side - 1 - i) for i in range(per_side)
    )
    pins_t = tuple(pins)

    # Half a pitch of board past every hole, which is the outline rule above.
    width_mm = row_spacing_mm + STANDARD_PITCH_MM
    length_mm = per_side * STANDARD_PITCH_MM
    outline = _rect_outline(_to_mm(pins_t), width_mm, length_mm, COURTYARD_MARGIN_MM)

    family = package.upper()
    fp_id = id if id is not None else (
        f"adp-{package}-{pin_count}{'' if rows == default_rows else f'-r{rows}'}"
    )
    if name is None:
        name = f"{family}-{pin_count} on a DIP adapter"
        if rows == 6:
            name += ' (0.6" wide)'
        elif rows != 3:
            name += f", rows {rows} holes apart"
    return Footprint(
        id=fp_id,
        name=name,
        pins=pins_t,
        body_outline=outline,
        body_height=ADAPTER_SEAT_MM + max(ADAPTER_PCB_MM + chip.height, ADAPTER_PIN_TAIL_MM),
        body=BodySpec(
            archetype="smd-adapter",
            dims={
                "width": width_mm,
                "length": length_mm,
                "rowSpacing": row_spacing_mm,
                "seat": ADAPTER_SEAT_MM,
                "chipLength": (per_side - 1) * chip.pitch + ADAPTER_CHIP_END_MM,
                "chipWidth": chip.body,
                "chipSpan": chip.span,
                "chipHeight": chip.height,
                "chipPitch": chip.pitch,
            },
        ),
        # A header pin, as a module stands on.
        lead_diameter=0.64,
        polarized=False,
    )


def adapter_package(footprint: Footprint) -> str | None:
    """"SOIC-8" for a chip on an adapter -- what to buy and what is soldered onto it --
    and None for every other footprint. Read off the id, which is the one place it is."""
    match = _ADAPTER_ID.match(footprint.id)
    if match is None or footprint.body.archetype != "smd-adapter":
        return None
    return f"{match[1].upper()}-{match[2]}"


_ADAPTER_ID = re.compile(r"^adp-(soic|ssop|tssop|msop)-(\d+)(?:-r(\d+))?$")


def _smd_package(text: str) -> SmdPackage:
    for package in SMD_PACKAGES:
        if package == text:
            return package
    raise ValueError(f"no package {text!r}")


# ---------------------------------------------------------------------------
# Standard registry
# ---------------------------------------------------------------------------


def _build_standard_footprints() -> dict[str, Footprint]:
    footprint_list: list[Footprint] = []

    # Resistors: axial, 4 standard lead spans. The three shortest are one package, the 1/4 W
    # 0207, and the longest is a 0309 (``AXIAL_RESISTOR_BODIES`` has their sizes). Any other
    # span with any of those bodies is a generated id: ``axial_resistor_id``.
    for span, body in REGISTRY_AXIAL_RESISTOR_BODIES.items():
        length, diameter = AXIAL_RESISTOR_BODIES[body]
        footprint_list.append(
            axial_footprint(
                span_holes=span,
                body_length_mm=length,
                body_diameter_mm=diameter,
                id=f"r-axial-{span}",
                name=f"Resistor (axial, {span}-hole span)",
            )
        )

    # Diodes: DO-41 / DO-35, axial and polarized.
    footprint_list.append(
        axial_footprint(
            span_holes=4,
            body_length_mm=5.2,
            body_diameter_mm=2.7,
            polarized=True,
            body_height_mm=MODEL_TOP_MM["d-do41"],
            id="d-do41",
            name="Diode, DO-41",
        )
    )
    footprint_list.append(
        axial_footprint(
            span_holes=3,
            # KiCad's DO-35 model, which is longer than Vishay's 3.4 mm maximum.
            body_length_mm=4.0,
            body_diameter_mm=2.0,
            polarized=True,
            body_height_mm=MODEL_TOP_MM["d-do35"],
            id="d-do35",
            name="Diode, DO-35",
        )
    )

    # Radial electrolytic capacitors.
    electrolytics = (
        (5, 7, 2),
        (6.3, 11, 2),
        (8, 11.5, 3),
        (10, 12.5, 3),
    )
    for dia, height, pitch in electrolytics:
        footprint_list.append(
            radial_electrolytic_footprint(
                pitch_holes=pitch,
                can_diameter_mm=dia,
                can_height_mm=height,
                id=f"c-elec-d{_format_mm_token(dia)}-p{pitch}",
                name=f"Electrolytic capacitor, {dia} mm dia, {pitch}-hole pitch",
            )
        )

    # Disc ceramic capacitors.
    footprint_list.append(
        disc_ceramic_footprint(
            pitch_holes=2,
            body_diameter_mm=5,
            body_height_mm=MODEL_TOP_MM["c-disc-p2"],
            id="c-disc-p2",
            name="Disc ceramic capacitor, 2-hole pitch",
        )
    )
    footprint_list.append(
        disc_ceramic_footprint(
            pitch_holes=3,
            body_diameter_mm=7.5,
            body_height_mm=MODEL_TOP_MM["c-disc-p3"],
            id="c-disc-p3",
            name="Disc ceramic capacitor, 3-hole pitch",
        )
    )

    # Boxed film capacitors.
    footprint_list.append(
        box_film_capacitor_footprint(
            pitch_holes=2,
            body_length_mm=7,
            body_width_mm=4,
            body_height_mm=MODEL_TOP_MM["c-film-p2"],
            id="c-film-p2",
            name="Film capacitor, 2-hole pitch",
        )
    )
    footprint_list.append(
        box_film_capacitor_footprint(
            pitch_holes=3,
            body_length_mm=10,
            body_width_mm=5,
            body_height_mm=MODEL_TOP_MM["c-film-p3"],
            id="c-film-p3",
            name="Film capacitor, 3-hole pitch",
        )
    )

    # DIP packages, standard 0.3" narrow row spacing.
    dip_counts = (8, 14, 16, 18, 20, 28, 40)
    for n in dip_counts:
        footprint_list.append(dip_footprint(pin_count=n, id=f"dip-{n}", name=f"DIP-{n}"))
    # DIP-40 also commonly comes in a 0.6" wide body.
    footprint_list.append(
        dip_footprint(pin_count=40, wide=True, id="dip-40-wide", name='DIP-40 (0.6" wide)')
    )

    # TO-92, TO-220.
    footprint_list.append(to92_footprint(id="to92", name="TO-92"))
    footprint_list.append(to220_footprint(id="to220", name="TO-220"))

    # LEDs.
    for dia in (3, 5, 10):
        footprint_list.append(led_footprint(diameter_mm=dia, id=f"led-{dia}mm", name=f"LED, {dia} mm round"))

    # Pin headers, 1xN and 2xN, over a sensible range of common sizes.
    header_counts = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 16, 20)
    for n in header_counts:
        footprint_list.append(
            pin_header_footprint(rows=1, cols=n, id=f"hdr-1x{n}", name=f"Pin header, 1x{n}")
        )
        footprint_list.append(
            pin_header_footprint(
                rows=2, cols=n, mirror_image=True, id=f"hdr-2x{n}", name=f"Pin header, 2x{n}"
            )
        )

    # Screw terminals, 5.08 mm pitch.
    footprint_list.append(
        screw_terminal_footprint(ways=2, id="screw-terminal-2", name="Screw terminal, 2-way")
    )
    footprint_list.append(
        screw_terminal_footprint(ways=3, id="screw-terminal-3", name="Screw terminal, 3-way")
    )

    # Potentiometer, tactile switch, crystal, relay.
    footprint_list.append(potentiometer_footprint(id="pot-3", name="Potentiometer, 3-pin inline"))
    footprint_list.append(tactile_switch_footprint(id="sw-tactile", name="Tactile switch, 4-pin"))
    footprint_list.append(crystal_hc49_footprint(id="xtal-hc49", name="Crystal, HC-49/U"))
    footprint_list.append(relay_footprint(id="relay-spdt", name="Small SPDT relay"))

    registry: dict[str, Footprint] = {}
    for fp in footprint_list:
        if fp.id in registry:
            raise ValueError(f"Duplicate footprint id in standard registry: {fp.id}")
        registry[fp.id] = fp
    return registry


_cached_registry: dict[str, Footprint] | None = None


def standard_footprints() -> dict[str, Footprint]:
    """The full standard footprint library, keyed by id. Built once (lazily) and
    cached: construction is pure and deterministic, so sharing the same dict
    instance across calls is safe and avoids rebuilding ~60 footprints per call.
    """
    global _cached_registry
    if _cached_registry is None:
        _cached_registry = _build_standard_footprints()
    return _cached_registry


# ---------------------------------------------------------------------------
# Footprints that are not in the registry: the id IS the definition
# ---------------------------------------------------------------------------
#
# THE PROBLEM. Sixty-one footprints is a good library and it is not every part anybody
# owns, and until now there was no way to add one: the part could not be placed, so the
# board could not be built, and the guide said `unknown-footprint` about a component the
# user had no route to define. That is the likeliest thing to arrive through the
# "board I could not build" issue template.
#
# WHERE A CUSTOM FOOTPRINT LIVES, AND WHY IT LIVES NOWHERE. It is not stored in the
# document, which would reopen the byte-for-byte .perf format for something computable, and
# it is not in a user library beside the application, which would mean a board that opens
# on the machine that drew it and nowhere else -- exactly the failure the guide's
# `unknown-footprint` warning already describes. Instead the ID CARRIES THE PARAMETERS:
# ``box-4x2-p1-r3-15x10x8`` is not a name that refers to a definition, it IS the
# definition, and `footprints.py` generates it on demand. The document changes not at all,
# the fifteen golden fixtures are untouched, and a board mailed to a stranger opens with
# the same part on it. This is PLAN.md D6's argument -- generate, do not ship -- applied to
# the parts the library does not have.
#
# ONE SPELLING PER PART, ENFORCED STRUCTURALLY. Every parse ends by rebuilding the id from
# what it read and refusing anything that does not come back identical, so ``dip-08`` and
# ``box-2x1-p01-...`` are not accepted. Without that a document could hold a footprint id
# that its own footprint disagrees with, and two ids could mean one part.

#: The grammar, in one string, because two places have to tell somebody what to type: the
#: MCP tool that an agent reads and the custom-part dialog a person reads. Engine text, so
#: it is not translated -- these are identifiers, and an identifier does not have a Turkish
#: spelling any more than a hole address does.
GENERATED_ID_GRAMMAR = """A footprint the library does not have can be asked for by an id
that carries its own parameters. Steps are whole 2.54 mm grid steps; millimetres take at
most two decimals and are written without units.

  box-<cols>x<rows>-p<colStep>-r<rowStep>-<W>x<D>x<H>[-o<X>x<Y>][-ccw]
                                                        any rectangular part: a grid of
                                                        pins, a body in mm, and where the
                                                        body sits off the pins' centre;
                                                        -ccw numbers two columns as a
                                                        DIP is, down one and up the other
  dip-<pins>[-wide]                                     a DIP of any pin count
  to92-s                                                staggered TO-92 (middle leg one row back)
  hdr-1x<cols> | hdr-2x<cols>-std                       a pin header; -std numbers two rows as
                                                        a ribbon cable, a programmer and a
                                                        Raspberry Pi do. hdr-2x<cols> without
                                                        it is the mirror image, kept for the
                                                        boards saved with it
  skt-<rows>x<cols>                                     a female header (pin socket), 1 or
                                                        2 rows
  hdr-1x<cols>-ra | hdr-2x<cols>-ra-std | skt-<rows>x<cols>-ra
                                                        a right-angle pin or female header:
                                                        its pins lie flat past the last row,
                                                        pointing off the board
  mod-<cols>x<rows>-p<colStep>-r<rowStep>-<W>x<D>x<T>-s<S>[-o<X>x<Y>]
                                                        a module on header pins: its pins
                                                        as for box-, its own board W x D,
                                                        its tallest part T above that board,
                                                        and its board seated S mm up (8.5 in
                                                        a female header, 2.5 soldered in)
  mod2-<first>x<second>-r<rowStep>-<W>x<D>x<T>-s<S>[-o<X>x<Y>]
                                                        a module with two headers of different
                                                        lengths on opposite edges, <rowStep>
                                                        holes apart, the shorter centred along
                                                        the longer (so the counts differ by an
                                                        even number); numbered row by row
  idc-2x<n>-std                                         an IDC box header, 2 rows of n; not
                                                        idc-2x<n>, the mirror image
  adp-<package>-<pins>[-r<rowStep>]                     a surface-mount chip on a DIP
                                                        adapter: soic, ssop, tssop or msop;
                                                        numbered as the DIP, rows 0.3 inch
                                                        apart for 8 pins and 0.6 above
  jst-xh-<pins>[-side]                                  a JST XH wire-to-board header,
                                                        2 to 4 pins (its 2.50 mm pitch goes
                                                        into 2.54 mm holes no further); -side
                                                        takes its plug from the side
  kk254-<pins>                                          a Molex KK 254 (KF2510) header,
                                                        2 to 16 pins
  screw-terminal-<ways>[-v]                             a screw terminal; -v takes its
                                                        wires from above (pluggable, on a
                                                        vertical header)
  axial-<span>h-<L>x<D>[-pol][-v|-v2]                  resistor, inductor, diode; -v
                                                        stands it on end over pin 1, -v2
                                                        over pin 2, the other lead bent
                                                        back over the top
  c-elec-d<D>-p<pitch>-h<H>                             radial electrolytic
  c-disc-d<D>-p<pitch>-t<T>                             disc ceramic
  c-film-<L>x<W>x<H>-p<pitch>                           boxed film capacitor
  led-<D>mm[-rgb]                                       round LED; -rgb has four legs
                                                        in a row, pin 1 red and pin 2
                                                        the common one, bent out to
                                                        the grid
  sw-tactile-6x6 | sw-tactile-12x12                     a 4-leg push button as made: pins
                                                        1 and 2 are the switched pair, 3 and
                                                        4 are joined inside to 1 and 2
  relay-srd                                             a Songle SRD relay, its legs bent to
                                                        the nearest holes: 1 COM, 2 and 5
                                                        the coil, 3 NO, 4 NC
  wire-<n>[-p<step>][-l<L>]                           a part that is NOT on the board -- a
                                                        pot or jack on the panel -- as the n
                                                        pads its wires are soldered into,
                                                        <step> holes apart, each wire cut L
                                                        whole mm long when that is known

box-8x2-p1-r3-20.32x7.62x4 is a 16-pin module on a 0.1 inch grid, two rows three holes
apart. box-6x1-p1-r1-16x14.5x7-o0x6 is a 16 x 14.5 mm breakout whose one row of six pins
runs along an edge: its body sits 6 mm down the rows from the pins' centre. The offset is
signed, left out when it is zero, and moves the body on the part as it is turned.
mod-2x19-p10-r1-27.94x54.3x3.5-s8.5-o0x-3 is an ESP32-DevKitC in female headers: two
columns of 19 pins ten holes apart, its 27.94 x 54.3 mm board 8.5 mm up. mod2-6x10-r5-25.4x17.78x3-s8.5-o0x-2.5 is a board with a 6-pin and a 10-pin header 12.7 mm
apart, the six standing at columns 2 to 7 of the ten. idc-2x8-std
is a 16-pin box header, numbered like hdr-2x8-std with the key slot on the pin-1 row.
wire-3-l150 is a panel pot's three wires, 150 mm each, landing in three pads side by side;
give the part its value and pin names, and declare it a potentiometer.
axial-1h-6.3x2.5-v is a quarter-watt resistor stood on end over pin 1, one hole from
pin 2; axial-1h-5.2x2.7-pol-v2 is a 1N4007 stood over pin 2, its banded end -- pin 1,
the cathode -- at the top. Lead
diameter is not in the grammar: it is a manufacturing detail with a sensible default per
family, and putting it in every id would make every id unreadable."""


def _grid(text: str, limit: int = _MAX_GRID_SPAN) -> int:
    value = int(text)
    if not 1 <= value <= limit:
        raise ValueError(f"{value} is outside 1..{limit}")
    return value


def _step(text: str) -> int:
    return _grid(text, _MAX_STEP_HOLES)


def _mm(text: str) -> Mm:
    value = float(text)
    if not 0.1 <= value <= _MAX_BODY_MM:
        raise ValueError(f"{value} mm is outside 0.1..{_MAX_BODY_MM}")
    return value


def _stands_on(text: str) -> Literal[1, 2]:
    """Which pin a standing axial part is over: ``-v`` is pin 1, ``-v2`` pin 2."""
    if text in ("", "1"):
        return 1
    if text == "2":
        return 2
    raise ValueError(f"an axial part has no pin {text} to stand on")


def _offset(text: str | None) -> Mm:
    """A signed body offset in mm; absent is zero. The generator bounds it."""
    return 0.0 if text is None else float(text)


#: Pattern to builder. Ordered, and every pattern is anchored: an id is a whole word, and a
#: prefix match would let ``dip-8-oops`` build a DIP-8 and put a footprint in a document
#: under a name that is not its own.
_GENERATED: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], Footprint]], ...] = (
    (
        re.compile(
            r"^box-(\d+)x(\d+)-p(\d+)-r(\d+)-([\d.]+)x([\d.]+)x([\d.]+)"
            r"(?:-o(-?[\d.]+)x(-?[\d.]+))?(-ccw)?$"
        ),
        lambda m: generic_box_footprint(
            cols=_grid(m[1]),
            rows=_grid(m[2]),
            col_step=_step(m[3]),
            row_step=_step(m[4]),
            width_mm=_mm(m[5]),
            depth_mm=_mm(m[6]),
            height_mm=_mm(m[7]),
            # An "-o0x0" parses, builds a centred box, and is then refused by the id
            # comparison in generated_footprint: zero is spelled by leaving it out.
            offset_x_mm=_offset(m[8]),
            offset_y_mm=_offset(m[9]),
            anticlockwise=m[10] is not None,
        ),
    ),
    (
        re.compile(
            r"^mod-(\d+)x(\d+)-p(\d+)-r(\d+)-([\d.]+)x([\d.]+)x([\d.]+)-s([\d.]+)"
            r"(?:-o(-?[\d.]+)x(-?[\d.]+))?$"
        ),
        lambda m: module_footprint(
            cols=_grid(m[1]),
            rows=_grid(m[2]),
            col_step=_step(m[3]),
            row_step=_step(m[4]),
            width_mm=_mm(m[5]),
            depth_mm=_mm(m[6]),
            top_mm=_mm(m[7]),
            seat_mm=_mm(m[8]),
            offset_x_mm=_offset(m[9]),
            offset_y_mm=_offset(m[10]),
        ),
    ),
    (
        re.compile(
            r"^mod2-(\d+)x(\d+)-r(\d+)-([\d.]+)x([\d.]+)x([\d.]+)-s([\d.]+)"
            r"(?:-o(-?[\d.]+)x(-?[\d.]+))?$"
        ),
        lambda m: two_header_module_footprint(
            first=_grid(m[1]),
            second=_grid(m[2]),
            row_step=_step(m[3]),
            width_mm=_mm(m[4]),
            depth_mm=_mm(m[5]),
            top_mm=_mm(m[6]),
            seat_mm=_mm(m[7]),
            offset_x_mm=_offset(m[8]),
            offset_y_mm=_offset(m[9]),
        ),
    ),
    (
        re.compile(r"^jst-xh-(\d+)(-side)?$"),
        lambda m: wire_to_board_footprint(
            family="jst-xh-side" if m[2] else "jst-xh", pins=_grid(m[1])
        ),
    ),
    (
        re.compile(r"^kk254-(\d+)$"),
        lambda m: wire_to_board_footprint(family="kk254", pins=_grid(m[1])),
    ),
    (
        re.compile(r"^idc-2x(\d+)(-std)?$"),
        lambda m: box_header_footprint(pins_per_row=_grid(m[1]), mirror_image=m[2] is None),
    ),
    (
        _ADAPTER_ID,
        lambda m: smd_adapter_footprint(
            package=_smd_package(m[1]),
            pin_count=_grid(m[2]),
            # "-r3" on an eight-pin SOIC builds the default and is then refused by the id
            # comparison in generated_footprint: the usual rows are spelled by leaving them out.
            row_holes=_step(m[3]) if m[3] is not None else None,
        ),
    ),
    (
        re.compile(r"^dip-(\d+)(-wide)?$"),
        lambda m: dip_footprint(pin_count=_grid(m[1]), wide=m[2] is not None),
    ),
    (
        re.compile(r"^to92-(s)$"),
        lambda _m: to92_footprint(staggered=True),
    ),
    (
        re.compile(r"^hdr-(\d+)x(\d+)(-std)?$"),
        lambda m: pin_header_footprint(
            rows=_grid(m[1]), cols=_grid(m[2]), mirror_image=m[3] is None
        ),
    ),
    (
        re.compile(r"^skt-(\d+)x(\d+)$"),
        lambda m: pin_socket_footprint(rows=_grid(m[1]), cols=_grid(m[2])),
    ),
    (
        re.compile(r"^hdr-(\d+)x(\d+)-ra(-std)?$"),
        lambda m: right_angle_header_footprint(
            rows=_grid(m[1]), cols=_grid(m[2]), mirror_image=m[3] is None
        ),
    ),
    (
        re.compile(r"^skt-(\d+)x(\d+)-ra$"),
        lambda m: right_angle_header_footprint(rows=_grid(m[1]), cols=_grid(m[2]), female=True),
    ),
    (
        re.compile(r"^screw-terminal-(\d+)$"),
        lambda m: screw_terminal_footprint(ways=_grid(m[1])),
    ),
    (
        re.compile(r"^screw-terminal-(\d+)-v$"),
        lambda m: vertical_screw_terminal_footprint(ways=_grid(m[1])),
    ),
    (
        re.compile(r"^axial-(\d+)h-([\d.]+)x([\d.]+)(-pol)?(?:-v(\d*))?$"),
        lambda m: axial_footprint(
            span_holes=_grid(m[1]),
            body_length_mm=_mm(m[2]),
            body_diameter_mm=_mm(m[3]),
            polarized=m[4] is not None,
            # "-v1" builds pin 1 and is then refused by the id comparison in
            # generated_footprint: standing on pin 1 is spelled "-v".
            upright=None if m[5] is None else _stands_on(m[5]),
        ),
    ),
    (
        re.compile(r"^c-elec-d([\d.]+)-p(\d+)-h([\d.]+)$"),
        lambda m: radial_electrolytic_footprint(
            can_diameter_mm=_mm(m[1]), pitch_holes=_grid(m[2]), can_height_mm=_mm(m[3])
        ),
    ),
    (
        re.compile(r"^c-disc-d([\d.]+)-p(\d+)-t([\d.]+)$"),
        lambda m: disc_ceramic_footprint(
            body_diameter_mm=_mm(m[1]), pitch_holes=_grid(m[2]), body_thickness_mm=_mm(m[3])
        ),
    ),
    (
        re.compile(r"^c-film-([\d.]+)x([\d.]+)x([\d.]+)-p(\d+)$"),
        lambda m: box_film_capacitor_footprint(
            body_length_mm=_mm(m[1]),
            body_width_mm=_mm(m[2]),
            body_height_mm=_mm(m[3]),
            pitch_holes=_grid(m[4]),
        ),
    ),
    (
        re.compile(r"^led-(\d+)mm(-rgb)?$"),
        lambda m: led_footprint(diameter_mm=_grid(m[1]), rgb=m[2] is not None),
    ),
    (
        re.compile(r"^sw-tactile-(\d+x\d+)$"),
        lambda m: push_button_footprint(size=m[1]),
    ),
    (
        # A relay by its family: its legs are where its maker put them, not on a grid, so
        # there is nothing to parameterise. An unknown family is a KeyError, which is None.
        re.compile(r"^relay-([a-z]+)$"),
        lambda m: _RELAY_FAMILIES[m[1]](),
    ),
    (
        re.compile(r"^wire-(\d+)(?:-p(\d+))?(?:-l(\d+))?$"),
        lambda m: flying_leads_footprint(
            wires=_grid(m[1]),
            # "-p1" builds the default and is then refused by the id comparison in
            # generated_footprint: the default step is spelled by leaving it out.
            step=_step(m[2]) if m[2] is not None else 1,
            length_mm=int(m[3]) if m[3] is not None else None,
        ),
    ),
)


@functools.lru_cache(maxsize=1024)
def generated_footprint(id: str) -> Footprint | None:
    """Build the footprint an id describes, or ``None`` if it describes nothing.

    ``None`` rather than an exception, because this is a LOOKUP: an id that means nothing is
    an unknown footprint, which every consumer already handles -- the guide warns
    ``unknown-footprint``, the schematic draws a dashed box, the 2D view falls back to a
    plain pad. A raise here would turn a typo in a hand-edited file into a crash.

    The last two lines are the ones that matter. Rebuilding the id and comparing it is what
    makes the mapping one-to-one in both directions: without it ``dip-08`` builds a DIP-8
    and the document ends up holding a footprint whose own ``id`` is ``dip-8``, which is a
    part that disagrees with the name it is stored under.
    """
    for pattern, build in _GENERATED:
        match = pattern.match(id)
        if match is None:
            continue
        try:
            footprint = build(match)
        except (ValueError, KeyError, IndexError):
            # A well-formed id asking for something impossible: an odd DIP pin count, a
            # one-way screw terminal, an LED diameter no table has. The generators already
            # refuse those, and refusing them here is the same answer.
            return None
        return footprint if footprint.id == id else None
    return None


def get_footprint(id: str) -> Footprint | None:
    """The footprint an id names: a standard one, or one the id itself describes.

    The registry wins, always. A generated id can never shadow a library part, so
    ``dip-8`` is the library's DIP-8 rather than something rebuilt from its name -- and a
    board saved before a part joined the library still opens as the same part afterwards.
    """
    standard = standard_footprints().get(id)
    return standard if standard is not None else generated_footprint(id)


#: Footprint ids the catalog has stopped placing, each with the id that replaced it and what
#: was wrong with it, said as the end of a sentence about the part -- for DRC's
#: ``superseded-footprint``. A document saved with one still opens and draws exactly as it
#: did: a generated id builds the same footprint for good, and moving a builder's part to
#: another one behind their back would move its pins. So the fix is SAID, in the Problems
#: drawer, where it stays until the part is chosen again.
SUPERSEDED_FOOTPRINTS: dict[str, tuple[str, str]] = {
    **{
        old: (
            f"{old}{STANDARD_NUMBERING}",
            "is numbered as the mirror image of a real two-row header: a ribbon cable, a "
            "programmer or a module plugged onto it has its odd and even pins swapped",
        )
        for old in (
            *(f"hdr-2x{n}{angle}" for angle in ("", "-ra") for n in range(2, _MAX_GRID_SPAN + 1)),
            *(f"idc-2x{n}" for n in range(_IDC_MIN_PER_ROW, _IDC_MAX_PER_ROW + 1)),
        )
    },
    "mod-8x1-p1-r1-21.2x16.4x1.5-s8.5-o0x6.7": (
        "mod-8x1-p1-r1-21.2x16.4x1.5-s8.5-o0x-6.7",
        "draws a GY-521's board on the wrong side of its header, the mirror image of the "
        "real one: a module laid over it puts each pin in its mirror's hole, VCC in INT's",
    ),
    "box-4x1-p1-r1-27.3x27.8x12.2-o0x11.9": (
        "mod-4x1-p1-r1-27.3x27.8x2.1-s8.5-o0x12.45",
        "is a solid block where the SSD1306 module is a board standing 8.5 mm up on its "
        "header: it is drawn as a grey slab, and a short part beside the header cannot go "
        "under it",
    ),
    "mod-2x4-p1-r1-29x15.25x2-s8.5-o11.73x1.82": (
        "mod-2x4-p1-r1-29x15.25x3.8-s8.5-o11.73x1.82",
        "says the tallest thing on an nRF24L01+ module stands 2 mm, where its crystal, an "
        "HC-49/US can, stands up to 3.8 mm (YXC's drawing): a part that fits under 2 mm of "
        "room may not fit under the module",
    ),
    "box-4x1-p1-r1-45x15x22.5-o0x3.5": (
        "box-4x1-p1-r1-45x16x22.5-o0x6.8",
        "puts an HC-SR04's body 2.75 mm behind its pins, where nothing stands, and stops it "
        "3.9 mm short of where its transducers reach in front: a part placed there stands "
        "where the cans are, and nothing says so",
    ),
}


def replacement_moves_pins(footprint_id: str) -> bool:
    """Whether the footprint that replaced this one numbers its holes differently, so that the
    wires drawn to the old one end at the wrong pins."""
    entry = SUPERSEDED_FOOTPRINTS.get(footprint_id)
    old, new = get_footprint(footprint_id), get_footprint(entry[0]) if entry else None
    return old is not None and new is not None and [
        (pin.number, pin.d_col, pin.d_row) for pin in old.pins
    ] != [(pin.number, pin.d_col, pin.d_row) for pin in new.pins]


def replacement_shift(old_id: str, new_id: str) -> tuple[int, int]:
    """How far, in the part's own steps, the anchor goes when a superseded footprint gives way
    to its replacement: the same part stands in the same holes, whichever of them is pin 1."""
    if SUPERSEDED_FOOTPRINTS.get(old_id, ("",))[0] != new_id:
        return 0, 0
    old, new = get_footprint(old_id), get_footprint(new_id)
    if old is None or new is None:
        return 0, 0
    return (
        min(pin.d_col for pin in old.pins) - min(pin.d_col for pin in new.pins),
        min(pin.d_row for pin in old.pins) - min(pin.d_row for pin in new.pins),
    )


def offered_footprints() -> dict[str, Footprint]:
    """The library as a new part is chosen from it: :func:`standard_footprints`, with what
    replaced a superseded one standing in its place."""
    offered = (
        get_footprint(SUPERSEDED_FOOTPRINTS.get(id_, (id_,))[0]) for id_ in standard_footprints()
    )
    return {footprint.id: footprint for footprint in offered if footprint is not None}


def footprint_lookup() -> Callable[[str], Footprint | None]:
    """A lookup function over the standard registry, in the shape connectivity.py
    and the DRC/LVS modules expect (`(footprint_id) -> Footprint | None`).

    :func:`get_footprint` itself, not a lambda around it: a module-level function pickles
    by name, so a host can hand this lookup to a worker process with the work that needs
    it (``placer.Mapper``), and a lambda cannot be pickled at all.
    """
    return get_footprint


# ---------------------------------------------------------------------------
# The body, seen from directly above
# ---------------------------------------------------------------------------
#
# WHY THIS LIVES IN THE ENGINE. The courtyard is not the body -- ``body_outline`` is padded
# by half a pitch on every side, which is what overlap DRC needs and exactly what an edge
# check must NOT use: an ``r-axial-3`` on the outermost row has a courtyard reaching a full
# millimetre past the substrate while the resistor itself sits a quarter of a millimetre
# inside it. The real body was only ever worked out in ``ui/bodies.py``, for the two
# renderers, and an engine rule cannot import the UI. So the arithmetic moved here and
# ``bodies.placement_for`` reads it, which keeps the part the renderers draw and the part
# DRC and the placer measure one answer rather than two that happen to agree today.

#: Nothing is thinner than this. Guards the degenerate registry entries -- a 1x1 pin header
#: records length 0.0, and a zero-sized body is invisible rather than small.
MIN_BODY_MM: Mm = 1.2

#: A through-hole lead: 0.56 mm across, between a resistor's 0.5 mm wire and a DIP's
#: 0.6 mm-wide blade. The 3D view draws every lead at it and the STEP export cuts every lead
#: at it; here, in the engine, so the two are one number.
LEAD_RADIUS_MM: Mm = 0.28

#: How far a trimmed lead stands proud of the solder-side copper. Enough to see that
#: something came through the hole, not enough to look like a board nobody has cut the
#: legs off yet -- and, in the STEP export, how far the board has to stand off whatever it
#: is screwed to.
LEAD_TRIM_MM: Mm = 1.0

#: Per archetype: (``dims`` key for the LOCAL X extent, key for the LOCAL Y extent, the axis
#: the part's leads run along).
#:
#: Mapped straight to x and y rather than to "along" and "across", because the registry's
#: dimension names follow each package's own datasheet and DO NOT agree with each other about
#: orientation:
#:
#:   - ``relay_footprint`` builds its courtyard as ``_rect_outline(pins, 19, 15, ...)``, and
#:     that helper takes x first -- so a relay's ``length`` is its X extent.
#:   - ``dip_footprint`` derives ``length`` from the pin COLUMN span, which runs down y, and
#:     ``rowSpacing`` is the gap between the two columns, across x. Exactly the other way
#:     round.
#:
#: So no rule of the form "length is the long side" or "length runs along the pins" can be
#: right for both, and inferring the axis from the pin layout is no better: a DIP-8's pin
#: block is square, which makes any span comparison a coin toss on the one archetype where
#: being wrong turns the package sideways. The invariant that keeps this table honest is that
#: every body must fit inside its own courtyard, which tests/test_ui.py checks for all 61
#: registry footprints -- that check is what caught the relay.
BODY_DIM_KEYS: dict[BodyArchetype, tuple[str, str, Literal["x", "y"]]] = {
    "axial-cylinder": ("length", "diameter", "x"),
    "radial-electrolytic": ("diameter", "diameter", "x"),
    "disc-ceramic": ("diameter", "thickness", "x"),
    "box-film": ("length", "width", "x"),
    "dip": ("rowSpacing", "length", "y"),
    "to92": ("width", "depth", "x"),
    "to220": ("width", "depth", "x"),
    "led-round": ("diameter", "diameter", "x"),
    "screw-terminal": ("length", "width", "x"),
    "potentiometer": ("diameter", "diameter", "x"),
    "tactile-switch": ("width", "depth", "x"),
    "crystal-hc49": ("width", "depth", "x"),
    "relay-box": ("length", "width", "x"),
    # The one archetype whose dimension names were chosen rather than inherited from a
    # datasheet, because `generic_box_footprint` invents the part: width across the pin
    # rows, depth along them. Listed rather than left to the fallback so a reader can see
    # which way round it is without deducing it from a default.
    "generic-box": ("width", "depth", "x"),
    # Along the pin rows and across them, as the pin header runs; the key slot is not part
    # of the extent -- it is a gap in a wall, not a wall further out.
    "box-header": ("length", "width", "x"),
    # Along the row and across it, as a pin header's moulding is.
    "wire-to-board": ("length", "width", "x"),
    "screw-terminal-vertical": ("length", "width", "x"),
    # The module's own board, named as a box's body is: width along the columns.
    "module-board": ("width", "depth", "x"),
    # The row of pads and a pitch round them, as a single-row header's moulding is.
    "flying-leads": ("length", "width", "x"),
    # The adapter's board: across the two rows, and along them -- a DIP's way round.
    "smd-adapter": ("width", "length", "y"),
    # Seen from above, a standing barrel is its end: a circle as wide as the body.
    "axial-upright": ("diameter", "diameter", "x"),
}


#: The bodies that are circles seen from above, where every other body is its box: the
#: archetypes whose courtyard ``_circle_outline`` draws round, so a document measuring by
#: bodies treats as round exactly the parts its courtyard rule did. ``body_extent`` gives
#: each its diameter both ways, so the circle is the one inside the box.
ROUND_BODY_ARCHETYPES: frozenset[BodyArchetype] = frozenset(
    {"radial-electrolytic", "led-round", "potentiometer"}
)


#: Displays that stand on the board itself, and how each is turned where its figures are upright. A digit
#: has its pins along its top and its bottom, and its footprint, as every ``-ccw`` one, down its two sides:
#: it reads upright where pin 1 is at the bottom left.
READ_UPRIGHT: dict[str, Rotation] = {
    "mod-4x1-p1-r1-27.3x27.8x2.1-s8.5-o0x12.45": 0,
    "mod-4x1-p1-r1-35.5x33.7x2.1-s8.5-o0x15.55": 0,
    "mod-11x1-p1-r1-31.75x27.81x1.5-s8.5-o0x-11.49": 0,
    "box-16x1-p1-r1-80x36x15-o12.95x15.5": 0,
    "box-2x5-p6-r1-19.05x12.7x8-ccw": 270,
    "box-2x6-p6-r1-19x50.3x8.1-ccw": 270,
}


def body_is_round(footprint: Footprint) -> bool:
    """Whether this part's body is the circle inside its ``body_extent`` box."""
    return footprint.body.archetype in ROUND_BODY_ARCHETYPES


@dataclass(frozen=True, slots=True)
class BodyExtent:
    """The physical body as a rectangle seen from above, in component-local millimetres.

    Local space is the footprint's own: +x is increasing column, +y increasing row, origin
    at the anchor pin, before any rotation or mirroring. A rectangle even for a round can or
    a D-cut TO-92, and for every question the engine asks of it that is exact rather than an
    approximation: a part turns only by a multiple of 90 degrees, so its reach along either
    board axis is its bounding box's -- a circle touches its box on all four sides.
    """

    #: Centre of the body, which is the centroid of the pin holes -- see :func:`body_extent`.
    centre_x: Mm
    centre_y: Mm
    #: Extents in local x and y. Never below ``MIN_BODY_MM``: a body has to be drawable.
    size_x: Mm
    size_y: Mm
    #: The direction the part's leads run, so an axial body lies along its own wires.
    axis: Literal["x", "y"]

    @property
    def box(self) -> tuple[Mm, Mm, Mm, Mm]:
        """``(min_x, max_x, min_y, max_y)`` around the anchor, unturned."""
        half_x = self.size_x / 2
        half_y = self.size_y / 2
        return (
            self.centre_x - half_x,
            self.centre_x + half_x,
            self.centre_y - half_y,
            self.centre_y + half_y,
        )


def body_extent(footprint: Footprint, pitch: Mm) -> BodyExtent:
    """Work out the real body from ``dims``, centred on the part's pins.

    ``pitch`` converts the footprint's grid-step pin offsets to millimetres. Passed in
    rather than assumed to be 2.54, because ``Board.pitch`` is a field and a body placed on
    an assumed pitch would drift off its own pins on any board that sets it differently.

    Centring on the PIN CENTROID is one rule that is right for every archetype but one: it
    is the midpoint for a two-lead axial or radial part, the centre of the rectangle for a
    DIP, the middle pin of a TO-220, and the centre of the row for a header. The exception
    is an axial part STOOD ON END, whose body is over one pin and not between the two; it
    is put on that pin's own position at this pitch (``dims["standsOnPin"]``), never by a
    millimetre offset, which would drift off the hole on a board of another pitch.

    Dimensions missing from ``dims`` fall back to the courtyard's own extent, so an
    archetype added to the registry without full dims still measures something honest
    rather than nothing.
    """
    body = footprint.body
    dims = body.dims
    archetype = body.archetype

    pins_mm = [(pin.d_col * pitch, pin.d_row * pitch) for pin in footprint.pins]
    if pins_mm:
        xs = [x for x, _ in pins_mm]
        ys = [y for _, y in pins_mm]
        centre_x = (min(xs) + max(xs)) / 2
        centre_y = (min(ys) + max(ys)) / 2
        span_x = max(xs) - min(xs)
        span_y = max(ys) - min(ys)
    else:
        centre_x = centre_y = span_x = span_y = 0.0

    outline_x, outline_y = _outline_extent(footprint)
    x_key, y_key, axis = BODY_DIM_KEYS.get(archetype, ("length", "width", "x"))

    if archetype in ("pin-header", "pin-socket"):
        # Derived from the pins rather than from dims: the registry records a header's width
        # as 0.0 because the moulding is exactly one hole wide per ROW, and a 2xN header has
        # two. Growing the pin span by one pitch in each direction gives the moulding for any
        # arrangement, single row or double. A female header's moulding is the same strip.
        size_x = span_x + pitch
        size_y = span_y + pitch
        axis = "y" if span_y > span_x else "x"
    elif archetype in RIGHT_ANGLE_REACH_MM:
        # The legs over their holes, half a pitch round them as a header's moulding is, and
        # then everything lying flat past the last row out to the tips of the pins
        # (``pinReach``), which is what nothing else can stand on. From the pins at THIS
        # pitch and the reach in millimetres, so the body stays on its legs on any board.
        size_x = span_x + pitch
        near = centre_y - span_y / 2 - pitch / 2
        far = centre_y + span_y / 2 + dims.get("pinReach", pitch / 2)
        size_y = far - near
        centre_y = (near + far) / 2
        axis = "x"
    else:
        size_x = dims.get(x_key) or outline_x
        size_y = dims.get(y_key) or outline_y

    # A body off its pins' centre: ``generic_box_footprint``'s offset, the SRD relay's, and a
    # TO-92's, a TO-220's and a screw terminal's, measured off their meshes. Read from dims, which only
    # carries the keys when the offset is not zero, so every other footprint's centre is the
    # same float it always was.
    centre_x += dims.get("offsetX", 0.0)
    centre_y += dims.get("offsetY", 0.0)

    stands_on = standing_pin(footprint)
    if stands_on is not None:
        centre_x = stands_on.d_col * pitch
        centre_y = stands_on.d_row * pitch

    return BodyExtent(
        centre_x=centre_x,
        centre_y=centre_y,
        size_x=max(size_x, MIN_BODY_MM),
        size_y=max(size_y, MIN_BODY_MM),
        axis=axis,
    )


#: Archetypes whose body is MEANT to reach past the board's edge on one side, and that
#: side in the footprint's own frame: a right-angle header or socket, put on an edge so a
#: plug or another board goes in from beside it. Only the edge is measured without that
#: side (:func:`edge_box`); overlap, the courtyard and the 3D body still ask the whole body.
REACHES_PAST_EDGE_BY_ARCHETYPE: dict[BodyArchetype, tuple[int, int]] = {
    "pin-header-ra": (0, 1),
    "pin-socket-ra": (0, 1),
}


def edge_box(footprint: Footprint, pitch: Mm) -> tuple[Mm, Mm, Mm, Mm]:
    """The box a board's edge is measured against, ``(min_x, max_x, min_y, max_y)`` unturned.

    :func:`body_extent`'s box, except on the side a part reaches past the edge on purpose
    (``REACHES_PAST_EDGE_BY_ARCHETYPE``), where it stops half a pitch past its own pins: the
    legs in the holes still have to be over the board, and the pins beyond them are where
    they are meant to be. ``component-overhangs-edge`` and the placer's edge term both ask
    this, so the optimiser never prices an overhang DRC does not report, or the reverse.
    """
    min_x, max_x, min_y, max_y = body_extent(footprint, pitch).box
    side = REACHES_PAST_EDGE_BY_ARCHETYPE.get(footprint.body.archetype)
    if side is None or not footprint.pins:
        return min_x, max_x, min_y, max_y
    half = pitch / 2
    cols = [pin.d_col * pitch for pin in footprint.pins]
    rows = [pin.d_row * pitch for pin in footprint.pins]
    if side[0] > 0:
        max_x = max(cols) + half
    elif side[0] < 0:
        min_x = min(cols) - half
    if side[1] > 0:
        max_y = max(rows) + half
    elif side[1] < 0:
        min_y = min(rows) - half
    return min_x, max_x, min_y, max_y


def _outline_extent(footprint: Footprint) -> tuple[Mm, Mm]:
    """The courtyard's width and height, used only as a fallback for absent dims."""
    if not footprint.body_outline:
        return (MIN_BODY_MM, MIN_BODY_MM)
    xs = [point.x for point in footprint.body_outline]
    ys = [point.y for point in footprint.body_outline]
    return (max(xs) - min(xs), max(ys) - min(ys))


# ---------------------------------------------------------------------------
# Where a wire goes in
# ---------------------------------------------------------------------------
#
# A SCREW TERMINAL IS NOT SYMMETRIC, AND THE REGISTRY USED TO DRAW IT AS IF IT WERE. Its
# wire goes in through one long face and its screws are turned from the top; the body was a
# box centred on the pins, so nothing in the application knew which face the wire came in
# by. A terminal turned with its mouth against a capacitor, or pointing into the middle of a
# populated board, looked exactly like one that could be wired -- and the first real board
# laid out with this tool had its six terminals facing every which way.
#
# One fact, and it lives here because it is a fact about the PACKAGE: ``drc`` reports a
# blocked entry, ``placer`` prices the same predicate and turns the mouth outward, the guide
# says which edge the wires come in from, and both renderers draw the openings -- all four
# from :func:`wire_entry` and :func:`entry_corridor`.

#: The direction a part's wire entries face, in the footprint's own frame (+x is increasing
#: column, +y increasing row), per archetype.
#:
#: A table on the archetype rather than a ``Footprint`` field, and deliberately: a field
#: would be one more key in every footprint the differential fixtures dump, for a fact that
#: is the same for every part of the family.
#:
#: +y is MEASURED, not chosen. The screw terminals' 3D bodies are KiCad's Phoenix
#: MKDS-1,5-x-5.08 meshes (``ui/models/index.json``), and in the mesh the face carrying the
#: wire openings is the model's -y face -- the one at y = -4.6 mm, with the openings' rims a
#: few tenths behind it at z 2.0-5.95 mm and the wire channel running in at z 2.4-5.1 mm,
#: while the +y face is a plain step 4.57 mm high. A model's y runs AGAINST the row (see
#: ``view3d._model_pieces``), so the mesh's -y is this frame's +y. The generated body draws
#: its openings on the same face, so a terminal with a borrowed mesh and one without agree.
WIRE_ENTRY_BY_ARCHETYPE: dict[BodyArchetype, tuple[int, int]] = {
    "screw-terminal": (0, 1),
    # ``screw-terminal-vertical`` is absent ON PURPOSE: its wires come down from above, so
    # it has no face that must look at clear board. Absent here, it has no corridor for
    # ``terminal-entry-blocked`` to test and no edge for ``terminal-entry-faces-in`` to
    # want -- the whole reason to fit one in the middle of a board.
}

#: How much clear board a wire needs in front of an entry, in mm. A TAHMIN -- an estimate
#: -- and written down as one: the stripped end goes INTO the clamp (Phoenix quotes 6 mm
#: for this family), so what has to be clear outside the mouth is the insulated wire
#: approaching straight before it can bend -- about three jacket diameters for the 1.5-2.5
#: mm jackets these terminals take -- and a fingertip pushing it in. Eight millimetres is
#: the smaller of those rounded up, and it is one constant so DRC and the placer cannot
#: measure different corridors.
WIRE_ENTRY_CLEARANCE_MM: Mm = 8.0


#: How much air a part under a raised module keeps between its top and the module's own
#: board, in mm. A TAHMIN -- an estimate -- and written down as one: a module's board is not
#: bare underneath (a Nano carries its USB chip and crystal there, an ESP32 board its
#: regulator), and a part standing under it is never pushed quite flat onto its leads. A
#: millimetre and a half is what those underside parts stand, rounded up, and it is one
#: constant so DRC and the placer cannot measure different room.
UNDER_MODULE_CLEARANCE_MM: Mm = 1.5


@dataclass(frozen=True, slots=True)
class RaisedBoard:
    """A module's own board, held up on its header pins, and the room under it.

    The boxes are ``(min_x, max_x, min_y, max_y)`` in the footprint's own frame around the
    anchor, before any rotation or mirroring -- the frame of ``BodyExtent.box`` -- so a caller
    turns them with ``geometry.turned_box`` exactly as it turns the body.
    """

    #: How high the board's underside is: ``dims["seat"]``.
    seat: Mm
    #: The tallest part that fits under it: the seat less ``UNDER_MODULE_CLEARANCE_MM``.
    headroom: Mm
    #: The board itself, which is the body.
    board: tuple[Mm, Mm, Mm, Mm]
    #: A pitch square round each pin: the header moulding, which stands the whole seat tall,
    #: so however low a part is, it cannot stand there.
    headers: tuple[tuple[Mm, Mm, Mm, Mm], ...]


def raised_board(footprint: Footprint, pitch: Mm) -> RaisedBoard | None:
    """The board a module holds up over this one, or ``None`` for any other part.

    Only a module. A chip on a DIP adapter is held up the same way, but always on a male
    header's 2.5 mm spacer (``ADAPTER_SEAT_MM``), and no through-hole part is short enough
    for the millimetre that leaves under it; a module's seat is whatever its header is.
    """
    if footprint.body.archetype != "module-board":
        return None
    seat = footprint.body.dims.get("seat", 0.0)
    half = pitch / 2
    return RaisedBoard(
        seat=seat,
        headroom=seat - UNDER_MODULE_CLEARANCE_MM,
        board=body_extent(footprint, pitch).box,
        headers=tuple(
            (
                pin.d_col * pitch - half,
                pin.d_col * pitch + half,
                pin.d_row * pitch - half,
                pin.d_row * pitch + half,
            )
            for pin in footprint.pins
        ),
    )


#: Where the USB sockets of the modules that have one on top are, by the footprint's id
#: without its seat (a module is the same board on a socket and soldered in): the middle of
#: each socket along the columns, in mm from pin 1, and whether its mouth is at the end the
#: rows count up to (1) or at pin 1's (-1). The numbers are the drawings' own, which were read
#: off the makers' files (``ui/moduleart``); ``test_usb_sockets.py`` holds the two together.
_USB_SOCKETS: dict[str, tuple[tuple[Mm, ...], int]] = {
    "mod-2x15-p6-r1-17.78x45.72x4-o0x1.27": ((7.62,), 1),  # Arduino Nano
    "mod-2x12-p6-r1-17.78x33.9x2.6-o0x-1.71": ((7.62,), -1),  # SparkFun Pro Micro
    "mod-2x20-p7-r1-21x52.3x3.5-o0x-0.65": ((8.89,), -1),  # Raspberry Pi Pico
    "mod-2x20-p6-r1-23x53x10": ((7.62,), -1),  # Blue Pill
    "mod-2x19-p10-r1-27.94x54.3x3.5-o0x-3": ((12.7,), 1),  # ESP32-DevKitC
    "mod-2x15-p10-r1-28x51.1x3.2-o-0.3x1.81": ((13.72,), 1),  # ESP32 DEVKIT V1
    "mod-2x15-p9-r1-25.4x44.31x3.5-o0x-2.7": ((11.43,), 1),  # ESP32-C3-DevKitM-1
    "mod-2x22-p9-r1-25.4x69.4x3.5-o0x0.18": ((4.73, 18.13), 1),  # ESP32-S3-DevKitC-1
    "mod-2x15-p9-r1-25.4x48.26x3.2": ((11.43,), 1),  # NodeMCU
    "mod-2x7-p6-r1-17.78x21x3.2": ((7.62,), -1),  # Seeed XIAO
}

#: A USB cable's plug in its moulding: how wide it is, how far it reaches out of the socket
#: before the cable can bend, and how far below the module's own board it hangs. ESTIMATES,
#: written down as such: mouldings are 10 to 12 mm wide, 15 to 25 long and 7 to 8 thick, round
#: a socket that stands on top of a 1.6 mm board.
USB_PLUG_WIDTH_MM: Mm = 12.0
USB_PLUG_LENGTH_MM: Mm = 20.0
USB_PLUG_HANGS_MM: Mm = 1.0


@dataclass(frozen=True, slots=True)
class PlugRoom:
    """The room a USB plug needs in front of a module's socket."""

    #: How high the plug passes over this board: what is no taller is not in its way.
    clear: Mm
    #: ``(min_x, max_x, min_y, max_y)`` in the footprint's own frame, as ``entry_corridor``'s.
    box: tuple[Mm, Mm, Mm, Mm]


def plug_room(footprint: Footprint, pitch: Mm) -> PlugRoom | None:
    """What has to stay clear for a module's USB cable, or ``None`` for a part without one."""
    if footprint.body.archetype != "module-board":
        return None
    found = _USB_SOCKETS.get(re.sub(r"-s[\d.]+", "", footprint.id))
    if found is None:
        return None
    middles, end = found
    _, _, min_y, max_y = body_extent(footprint, pitch).box
    left = min(middles) - USB_PLUG_WIDTH_MM / 2
    right = max(middles) + USB_PLUG_WIDTH_MM / 2
    return PlugRoom(
        clear=footprint.body.dims.get("seat", 0.0) - USB_PLUG_HANGS_MM,
        box=(left, right, max_y, max_y + USB_PLUG_LENGTH_MM)
        if end > 0
        else (left, right, min_y - USB_PLUG_LENGTH_MM, min_y),
    )


def wire_entry(footprint: Footprint) -> tuple[int, int] | None:
    """The direction this part's wire entries face in its own frame, or ``None``."""
    return WIRE_ENTRY_BY_ARCHETYPE.get(footprint.body.archetype)


def entry_corridor(
    footprint: Footprint, pitch: Mm, depth: Mm = WIRE_ENTRY_CLEARANCE_MM
) -> tuple[Mm, Mm, Mm, Mm] | None:
    """The clear space a wire needs in front of this part's entries, or ``None``.

    ``(min_x, max_x, min_y, max_y)`` in the footprint's own frame around the anchor, before
    any rotation or mirroring -- the same frame as ``BodyExtent.box`` -- so a caller turns it
    with ``geometry.turned_box`` exactly as it turns the body. As wide as the BODY along the
    entry face, because every way of a terminal takes a wire, and ``depth`` deep, starting
    at the face: a part standing against the face is in the way, one beside the terminal
    is not.
    """
    direction = wire_entry(footprint)
    if direction is None:
        return None
    min_x, max_x, min_y, max_y = body_extent(footprint, pitch).box
    dx, dy = direction
    if dy > 0:
        return (min_x, max_x, max_y, max_y + depth)
    if dy < 0:
        return (min_x, max_x, min_y - depth, min_y)
    if dx > 0:
        return (max_x, max_x + depth, min_y, max_y)
    return (min_x - depth, min_x, min_y, max_y)


# ---------------------------------------------------------------------------
# What a part is called
# ---------------------------------------------------------------------------

#: Reference prefix per archetype, following the usual schematic letters. A part arrives with
#: no name, and "R4" tells a builder what it is at a glance where "cmp-4" tells them nothing --
#: and these are the names the build guide and every DRC message will use.
REF_PREFIXES: dict[str, str] = {
    "axial-cylinder": "R",
    "radial-electrolytic": "C",
    "disc-ceramic": "C",
    "box-film": "C",
    "dip": "U",
    "to92": "Q",
    "to220": "Q",
    "led-round": "LED",
    "pin-header": "J",
    "pin-socket": "J",
    "pin-header-ra": "J",
    "pin-socket-ra": "J",
    "screw-terminal": "TB",
    "potentiometer": "RV",
    "tactile-switch": "SW",
    "crystal-hc49": "Y",
    "relay-box": "K",
    "generic-box": "X",
    "box-header": "J",
    "wire-to-board": "J",
    "screw-terminal-vertical": "TB",
    "module-board": "U",
    # Whatever it is on the panel; "J" until it is given its own letter, as a jack would be.
    "flying-leads": "J",
    "smd-adapter": "U",
    "axial-upright": "R",
}


def reference_prefix(footprint: Footprint) -> str:
    """The schematic letter for a footprint. A polarized axial part is a diode, not a
    resistor -- the same distinction the window draws them by, lying or standing."""
    if footprint.body.archetype in ("axial-cylinder", "axial-upright") and footprint.polarized:
        return "D"
    return REF_PREFIXES.get(footprint.body.archetype, "X")
