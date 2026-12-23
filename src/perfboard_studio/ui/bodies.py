"""What each component archetype looks like, shared by the 2D and 3D views.

WHY THIS EXISTS AT ALL. The footprint library already describes every part properly:
``BodySpec.archetype`` says what kind of thing it is and ``BodySpec.dims`` gives its real
millimetre dimensions, for fifteen archetypes across sixty-one footprints. Both renderers
threw all of it away -- 3D extruded one grey cube per part and 2D filled one pale polygon --
so a DIP-8, a 10 mm electrolytic and a quarter-watt resistor were the same anonymous blob in
both views. Nothing was missing from the data; it simply was not being read.

THE OUTLINE IS NOT THE BODY. This is the specific mistake that made everything look wrong.
``Footprint.body_outline`` is the COURTYARD: a deliberately padded boundary around the pins
that DRC uses for overlap checks. For ``r-axial-3`` it spans 10.16 mm while the resistor
body is 5 mm long, so drawing the outline draws a box half again too big, with no leads and
no shape. The real body comes from ``dims`` and is centred on the pins -- which is what
:func:`placement_for` returns (worked out by ``footprints.body_extent``, which DRC reads
too), and why the parts now have leads with a body between them instead of a rectangle
covering both.

ONE TABLE, TWO RENDERERS. Colours live here rather than in either view so that a resistor is
the same beige in the editor, in the 3D view and in the build guide's step images. A part
that changed colour when the user turned the board over would undermine the one job the 3D
view has, which is to let someone check that what they are about to solder matches what they
meant (PLAN.md Sec 8.4).

NO ASSET LIBRARY, BY DECISION. PLAN.md's D6 fixes this as parametric generation: zero
assets, a body that cannot disagree with its own footprint, and no share-alike licence
inherited into an Apache-2.0 project (Sec 13 lists licence contamination as a high risk).
Everything here is derived from numbers already in the registry.
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal

from perfboard_studio.drc import placed_body_box, placed_entry
from perfboard_studio.footprints import MIN_BODY_MM, RIGHT_ANGLE_REACH_MM, body_extent, wire_entry
from perfboard_studio.geometry import (
    SubstrateEdges,
    board_note_centre_mm,
    flying_lead_routes,
    hole_span_mm,
    hole_to_mm,
    legend_layout,
    mounting_hole_centre_mm,
    substrate_edges_mm,
    transform_offset,
)
from perfboard_studio.ledcolour import LedColour, led_colour
from perfboard_studio.model import (
    Board,
    BodyArchetype,
    ComponentInstance,
    Footprint,
    PerfDocument,
    declared_pin_name,
    pin_name_of,
)

from . import partmodels

#: Half a flying lead's jacket, the width a pin name must stay clear of one by: the 3D view's
#: 0.55 mm radius, the wider of the two views' wires.
FLYING_LEAD_HALF_WIDTH_MM = 0.55

# ---------------------------------------------------------------------------
# Appearance
# ---------------------------------------------------------------------------

#: 2D silhouette shape. The 3D view builds a solid per archetype and does not use this --
#: except ``flat-face``, whose geometry both views read from :func:`flat_face_profile`.
type Silhouette = Literal["rect", "circle", "dcut", "rounded", "flat-face"]


@dataclass(frozen=True, slots=True)
class BodyStyle:
    """How one archetype is coloured, in both views."""

    fill: str
    edge: str
    #: Stripes, bands, polarity marks and pin-1 dots. Always readable against ``fill``.
    accent: str
    #: 3D shading hint: a metal can and a plastic case catch light very differently, and
    #: that difference is most of what makes a rendered board look like a board.
    metallic: bool = False
    #: A lens rather than a case. Drawn lighter in 2D and given a highlight in 3D.
    lens: bool = False


_PLASTIC_EDGE = "#0e0f13"

BODY_STYLES: dict[BodyArchetype, BodyStyle] = {
    # Axial parts split by polarity below -- a resistor and a DO-41 diode share an
    # archetype and look nothing alike.
    "axial-cylinder": BodyStyle(fill="#dfd0aa", edge="#7a6842", accent="#3b2d18"),
    "radial-electrolytic": BodyStyle(fill="#1d2b48", edge="#0a1020", accent="#dce4f0"),
    "disc-ceramic": BodyStyle(fill="#d49552", edge="#784d1f", accent="#2c1d0c"),
    "box-film": BodyStyle(fill="#c2652f", edge="#6f3617", accent="#f0e3d2"),
    "dip": BodyStyle(fill="#272a33", edge=_PLASTIC_EDGE, accent="#cfd6e2"),
    "to92": BodyStyle(fill="#282b34", edge=_PLASTIC_EDGE, accent="#cfd6e2"),
    "to220": BodyStyle(fill="#252830", edge=_PLASTIC_EDGE, accent="#a8b2be"),
    "led-round": BodyStyle(fill="#dc3535", edge="#7a1919", accent="#ffe0dc", lens=True),
    "pin-header": BodyStyle(fill="#1c1e24", edge=_PLASTIC_EDGE, accent="#d8b45a"),
    # Drawn as the pin header until their own bodies are drawn.
    "pin-socket": BodyStyle(fill="#1c1e24", edge=_PLASTIC_EDGE, accent="#d8b45a"),
    "pin-header-ra": BodyStyle(fill="#1c1e24", edge=_PLASTIC_EDGE, accent="#d8b45a"),
    "pin-socket-ra": BodyStyle(fill="#1c1e24", edge=_PLASTIC_EDGE, accent="#d8b45a"),
    "screw-terminal": BodyStyle(fill="#2c8252", edge="#144429", accent="#cfd4dc"),
    "potentiometer": BodyStyle(fill="#2a5298", edge="#13274d", accent="#c2c9d4"),
    "tactile-switch": BodyStyle(fill="#252830", edge=_PLASTIC_EDGE, accent="#d8dce3"),
    "crystal-hc49": BodyStyle(fill="#a8b0ba", edge="#5a626c", accent="#3a4048", metallic=True),
    "relay-box": BodyStyle(fill="#46566f", edge="#22303f", accent="#c8ccd2"),
    "generic-box": BodyStyle(fill="#6b7280", edge="#343a44", accent="#e6e8ec"),
    # The header's black and gold, because it IS a header -- inside a shroud.
    "box-header": BodyStyle(fill="#1c1e24", edge=_PLASTIC_EDGE, accent="#d8b45a"),
    # Natural nylon, as JST and Molex mould them: the off-white every one of them is.
    "wire-to-board": BodyStyle(fill="#e9e4d4", edge=_PLASTIC_EDGE, accent="#d8b45a"),
    # The same green as the side-entry terminal: it is the same family, plugged in upright.
    "screw-terminal-vertical": BodyStyle(fill="#2c8252", edge="#144429", accent="#cfd4dc"),
    # A module's own board: the blue solder mask most hobby modules are made in, with white
    # silkscreen -- the accent -- which is what its pin names are printed in.
    "module-board": BodyStyle(fill="#1f4f86", edge="#0e2b4d", accent="#eef2f7"),
    # Hookup-wire jacket, for the icon and anything else that asks: on the board the wires
    # are drawn in their nets' colours, and there is no body here to fill.
    "flying-leads": BodyStyle(fill="#4a515c", edge="#22262d", accent="#e6e8ec"),
    # The adapter's board, in a module's blue and white: it is a small board on header pins
    # too. The chip on it is drawn in the DIP's black, which is the colour of the package.
    "smd-adapter": BodyStyle(fill="#1f4f86", edge="#0e2b4d", accent="#eef2f7"),
    # The same resistor stood on end, so the same beige -- and split by polarity below the
    # same way, because a standing diode is the same black diode.
    "axial-upright": BodyStyle(fill="#dfd0aa", edge="#7a6842", accent="#3b2d18"),
}

#: The archetypes that are a resistor or, polarised, a diode: one lying down, one standing.
#: Everything that tells the two objects apart -- the colour, the bands, the cathode stripe,
#: the letter -- asks this rather than one archetype's name.
AXIAL_ARCHETYPES: frozenset[BodyArchetype] = frozenset({"axial-cylinder", "axial-upright"})

#: How much of a drawn electrolytic's diameter its minus stripe takes, seen from above, on
#: the side away from pin 1: the band view2d inks across a can it has no measured top view
#: for, and the segment view3d paints on the top of the same generated can.
ELECTROLYTIC_STRIPE_SHARE = 0.22

#: A polarized axial part is a diode, not a resistor. Same archetype, different object.
_DIODE_STYLE = BodyStyle(fill="#1d1f24", edge=_PLASTIC_EDGE, accent="#e8ecf2")

_FALLBACK_STYLE = BODY_STYLES["generic-box"]


@dataclass(frozen=True, slots=True)
class Surface:
    """How a material catches light, for both views at once.

    ``BodyStyle`` already records WHAT a part is made of (``metallic``, ``lens``); this
    turns that into the numbers each renderer needs. It exists because the two facts had
    drifted apart: the 3D view read ``metallic`` in exactly one builder (``_box_pieces``)
    and every other archetype hardcoded a specular value -- including the HC-49 crystal,
    the one part in the registry that is literally a metal can and whose own flag was
    therefore being ignored by the code that draws it. The 2D view read neither flag at
    all, so a metal can and a plastic case differed only in hue.

    One table, two renderers (see the module docstring): a material that is changed here
    changes in the editor, in the 3D view and in the guide's step images together.
    """

    #: VTK specular reflectance and its exponent. Kept for the 2D view's gradient and
    #: for any renderer that has no PBR: they are a description of a HIGHLIGHT, which is
    #: all Phong has.
    specular: float
    specular_power: float
    #: 0..1, how strong a highlight the 2D view sweeps across the top of the body. Flat
    #: fill is what made every 2D part read as a sticker rather than an object.
    sheen: float
    #: WHAT THE THING IS MADE OF, for the 3D view's PBR shading, and the reason the render
    #: stopped looking like painted card. Two numbers rather than a highlight:
    #:
    #: ``metallic`` is 0 or 1 and nothing between -- a material either conducts and tints
    #: its own reflection or it does not -- and it is the single largest difference between
    #: a crystal can and a DIP. Phong has no way to say it at all, so a metal can was a grey
    #: plastic case with a brighter dot on it.
    #:
    #: ``roughness`` is what separates two parts of the SAME class on a bench: moulded
    #: epoxy scatters wide, a tinned can throws one long highlight down its length. It is
    #: also the number a person recognises without being told, which is why guessing at
    #: specular exponents never converged.
    metallic: float
    roughness: float


_PLASTIC_SURFACE = Surface(
    specular=0.18, specular_power=12.0, sheen=0.14, metallic=0.0, roughness=0.55
)
_METAL_SURFACE = Surface(
    specular=0.85, specular_power=50.0, sheen=0.40, metallic=1.0, roughness=0.30
)
#: A lens is brighter than metal and tighter than plastic: it is transmitting, not
#: reflecting, and the highlight is the thing that says "this is glass, not paint".
_LENS_SURFACE = Surface(
    specular=0.9, specular_power=70.0, sheen=0.55, metallic=0.0, roughness=0.06
)


def surface_for(style: BodyStyle) -> Surface:
    """The shading a style implies. ``lens`` wins over ``metallic``: a part is one or the
    other, and no archetype sets both."""
    if style.lens:
        return _LENS_SURFACE
    if style.metallic:
        return _METAL_SURFACE
    return _PLASTIC_SURFACE


#: Packages with a "+" moulded on their top beside their + leg that KiCad's mesh leaves off:
#: the 12 mm buzzers, active and passive. Both views print it where ``plus_mark`` says,
#: because which leg is + is the one thing about a buzzer that has to be got right.
PLUS_MARKED: frozenset[str] = frozenset({"box-2x1-p3-r1-12x12x9.5", "box-2x1-p3-r1-12x12x8.5"})
#: The "+"'s span and stroke, and how far out from the body's centre towards the + leg it
#: stands, as a share of the way: on the real can it is printed between the sound hole and
#: the rim, above the leg.
PLUS_MARK_MM = 1.8
PLUS_MARK_STROKE_MM = 0.35
PLUS_MARK_REACH = 0.6
#: The ink it is shown in: the moulding catches the light, so it reads pale on the black can.
PLUS_MARK_INK = "#c9cdd4"


def plus_mark(footprint: Footprint, pitch: float) -> tuple[float, float] | None:
    """Where a package's "+" goes (``PLUS_MARKED``), in its local millimetres: between the
    body's centre and pin 1, its + leg -- or ``None`` for a package that has none."""
    if footprint.id not in PLUS_MARKED:
        return None
    plus = next((pin for pin in footprint.pins if pin.number == "1"), None)
    if plus is None:
        return None
    placement = placement_for(footprint, pitch)
    x, y = plus.d_col * pitch, plus.d_row * pitch
    return (
        placement.centre_x + (x - placement.centre_x) * PLUS_MARK_REACH,
        placement.centre_y + (y - placement.centre_y) * PLUS_MARK_REACH,
    )


#: The archetypes whose colour in ``BODY_STYLES`` is a guess at a part nobody measured --
#: a generic box's grey, a relay's slate -- and which a borrowed model's own colour replaces:
#: a character LCD's green board, a Songle relay's blue.
MODEL_COLOURED_ARCHETYPES: frozenset[str] = frozenset({"generic-box", "relay-box"})


#: Dome styles for each named LED colour ``ledcolour.led_colour`` can answer.
#: ``red`` matches the default ``BODY_STYLES["led-round"]`` dome; every entry sets ``lens=True``
#: so 2D and 3D render the translucent dome highlight consistently.
LED_BODY_STYLES: dict[LedColour, BodyStyle] = {
    "red": BodyStyle(fill="#dc3535", edge="#7a1919", accent="#ffe0dc", lens=True),
    "orange": BodyStyle(fill="#e86e1c", edge="#8a3c0c", accent="#ffe5cc", lens=True),
    "amber": BodyStyle(fill="#e5941a", edge="#8a540b", accent="#fff0cc", lens=True),
    "yellow": BodyStyle(fill="#e6c826", edge="#8a740e", accent="#fffad0", lens=True),
    "green": BodyStyle(fill="#2fa84f", edge="#18602c", accent="#d5f7de", lens=True),
    "blue": BodyStyle(fill="#2d74e0", edge="#164085", accent="#d4e6ff", lens=True),
    "violet": BodyStyle(fill="#8a44d6", edge="#4c2080", accent="#ebd9ff", lens=True),
    "white": BodyStyle(fill="#e8edf5", edge="#8d96a6", accent="#ffffff", lens=True),
    "warm-white": BodyStyle(fill="#f3e6c8", edge="#998b6c", accent="#fffaf0", lens=True),
}


def style_for(footprint: Footprint, value: str | None = None) -> BodyStyle:
    """The style for a footprint, honouring an explicit ``BodySpec.color`` override.

    The override replaces the fill only. A caller setting a colour is saying "this part is
    green", not "work out a whole new palette" -- so the edge and accent, which exist to
    stay legible against the fill, are left to the archetype.

    For ``led-round`` footprints without an explicit ``BodySpec.color`` (such as an RGB
    LED's milky dome), ``ledcolour.led_colour(value)`` picks the matching dome palette.

    A GENERIC BOX WITH A MEASURED MODEL IS THE MODEL'S COLOUR, and so is a relay
    (``MODEL_COLOURED_ARCHETYPES``). The box's grey is what this table says about a part it
    knows nothing of, and a borrowed model knows the part: a character LCD's board is green,
    a 7-segment display's case black and a Songle relay blue, in the 2D view, in 3D and in
    the guide alike, because all three ask here.
    """
    archetype = footprint.body.archetype
    if archetype in AXIAL_ARCHETYPES and footprint.polarized:
        base = _DIODE_STYLE
    else:
        base = BODY_STYLES.get(archetype, _FALLBACK_STYLE)
    override = footprint.body.color
    if not override and archetype == "led-round":
        colour = led_colour(value)
        if colour is not None:
            return LED_BODY_STYLES[colour]
    if not override and archetype in MODEL_COLOURED_ARCHETYPES:
        model = partmodels.model_for(footprint.id)
        override = model.body.color if model is not None and model.body is not None else None
    if override:
        return BodyStyle(
            fill=override,
            edge=base.edge,
            accent=base.accent,
            metallic=base.metallic,
            lens=base.lens,
        )
    return base


# ---------------------------------------------------------------------------
# Where the body actually sits
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BodyPlacement:
    """The physical body in component-local millimetres, before rotation or mirroring.

    Local space matches the footprint's own: +x is increasing column, +y increasing row,
    origin at the anchor pin. Both views apply the component's transform themselves, so
    nothing here needs to know about rotation.
    """

    silhouette: Silhouette
    #: Centre of the body: the centroid of the pin holes, or the hole a standing axial part
    #: is over -- see ``footprints.body_extent``.
    centre_x: float
    centre_y: float
    #: Extents in local x and y. Never zero: a body has to be drawable.
    size_x: float
    size_y: float
    #: Above the board surface.
    height: float
    #: The direction the part's leads run, so an axial body lies along its own wires and a
    #: 3D cylinder is turned the right way.
    axis: Literal["x", "y"]
    #: True when the part has a meaningful pin 1 / cathode / negative end to mark.
    polarized: bool

    @property
    def length(self) -> float:
        """The extent along ``axis``."""
        return self.size_x if self.axis == "x" else self.size_y

    @property
    def width(self) -> float:
        """The extent across ``axis``."""
        return self.size_y if self.axis == "x" else self.size_x


_SILHOUETTES: dict[BodyArchetype, Silhouette] = {
    "axial-cylinder": "rect",
    "radial-electrolytic": "circle",
    # A disc ceramic stands on edge, so from above it is a narrow rounded slab -- the disc
    # face is what you see from the SIDE, and drawing a circle in the top view would claim
    # it occupies twice the board it does.
    "disc-ceramic": "rounded",
    "box-film": "rect",
    "dip": "rect",
    # Not the LED's ``dcut``: that flattens the KEYED end, and a TO-92 is keyed by nothing
    # but its moulding -- see ``flat_face_profile``.
    "to92": "flat-face",
    "to220": "rect",
    "led-round": "dcut",
    "pin-header": "rect",
    "pin-socket": "rect",
    "pin-header-ra": "rect",
    "pin-socket-ra": "rect",
    "screw-terminal": "rect",
    "potentiometer": "circle",
    "tactile-switch": "rect",
    "crystal-hc49": "rounded",
    # A sealed case with square shoulders, as the 3D view moulds it (``RELAY_CORNER_MM``):
    # "rounded" drew a glossy pebble. Picked by Sinan on 2026-11-23 from rendered
    # candidates, with its part number printed on top (``view2d._paint_top_marking``).
    "relay-box": "rect",
    "generic-box": "rect",
    "box-header": "rect",
    "wire-to-board": "rect",
    "screw-terminal-vertical": "rect",
    "module-board": "rect",
    "flying-leads": "rounded",
    "smd-adapter": "rect",
    # From above, a barrel standing on end is its end cap.
    "axial-upright": "circle",
}

#: Nothing is drawn thinner than this. The engine's floor for a body's width, re-exported
#: because the height below falls back to it too.
_MIN_MM = MIN_BODY_MM

#: Which side of a ``flat-face`` case is flat, in the footprint's own frame (rows grow
#: downward): local +y. That is where KiCad's TO-92 model has it -- the case reaches 2.41 mm
#: from the pin row one way and 1.33 mm the other, measured off the mesh -- and where "legs
#: 1-2-3 left to right, flat face towards you" puts it for somebody reading the legs.
FLAT_FACE_LOCAL: tuple[float, float] = (0.0, 1.0)


@dataclass(frozen=True, slots=True)
class FlatFaceProfile:
    """A moulded case seen from above: a circle with one side cut flat.

    The flat is the only thing on a TO-92 that says which way round it goes, and it is part
    of the MOULDING rather than a mark printed on top, so it is drawn whether or not the
    part is keyed and on both faces of the board.
    """

    #: The round side's radius.
    radius: float
    #: From the circle's centre to the flat, towards :data:`FLAT_FACE_LOCAL`.
    flat: float
    #: From the body's centre to the circle's, towards :data:`FLAT_FACE_LOCAL`: the D fills
    #: the body's box, round side against one face and flat against the other.
    shift: float


def flat_face_profile(size_x: float, size_y: float) -> FlatFaceProfile:
    """The D both views draw a ``flat-face`` case as, from its body's two extents.

    The circle is as wide as the case's longer extent, its back meets the box's back face and
    the chord its front one, so the D is exactly the body DRC measures -- for a TO-92, 4.19 mm
    deep and 5.21 across puts the flat 1.585 mm from the circle's centre. The floor keeps a
    flat on a case nearly as deep as it is wide: at half the depth a chord shaves a sliver off
    a cylinder and reads as no flat at all, which is what the 3D view first drew. Either
    extent may be given first -- a quarter turn swaps them and changes nothing here.
    """
    radius = max(size_x, size_y) / 2
    depth = min(size_x, size_y)
    flat = max(depth - radius, radius * 0.25)
    # The D runs from ``radius`` behind its circle's centre to ``flat`` in front of it, so
    # its middle is on the box's when the circle sits half their difference forward.
    return FlatFaceProfile(radius=radius, flat=flat, shift=(radius - flat) / 2)


def placement_for(footprint: Footprint, pitch: float) -> BodyPlacement:
    """The real body, centred on the part's pins, with what only a renderer needs added.

    The rectangle itself -- centre, size and the axis the leads run along -- is
    ``footprints.body_extent``, and it is not worked out a second time here. It used to be:
    this function WAS that arithmetic, until DRC needed to ask whether a body hangs past the
    edge of the board, and an engine rule cannot import the UI. So it moved, and the two
    renderers and the rule now read one answer. Everything its docstring says about centring
    on the pin centroid and about ``BODY_DIM_KEYS`` is true of what this returns.

    ``pitch`` converts the footprint's grid-step pin offsets to millimetres. Passed in
    rather than assumed to be 2.54, because ``Board.pitch`` is a field and a body placed on
    an assumed pitch would drift off its own pins on any board that sets it differently.
    """
    extent = body_extent(footprint, pitch)
    height = footprint.body_height or footprint.body.dims.get("height") or _MIN_MM
    return BodyPlacement(
        silhouette=_SILHOUETTES.get(footprint.body.archetype, "rect"),
        centre_x=extent.centre_x,
        centre_y=extent.centre_y,
        size_x=extent.size_x,
        size_y=extent.size_y,
        height=max(height, 0.6),
        axis=extent.axis,
        polarized=footprint.polarized,
    )


# ---------------------------------------------------------------------------
# Right-angle headers and sockets
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RightAngle:
    """A right-angle header or socket from above, in mm in the footprint's own frame.

    Its legs stand in their holes and bend over towards increasing row; the moulding lies
    flat past the last row, and a header's pins go on through it to their tips. That
    is one rectangle to DRC (``footprints.body_extent``: nothing else can stand on any of
    it), but three things to the eye -- bent legs over the board, a black block, and bare
    pins in the air -- and a view that fills the whole rectangle black shows a block six
    holes deep where the part is one hole of plastic and two rows of gold.
    """

    #: The moulding's two ends along the pin row.
    left: float
    right: float
    #: Each row of legs, as a y, the farthest from the moulding first.
    rows: tuple[float, ...]
    #: The moulding's near and far faces.
    near: float
    far: float
    #: Where the pins end: the far face for a socket, whose contacts end inside it.
    reach: float
    #: A female header: its mouths are on the far face, and no pin comes out of it.
    socket: bool


def right_angle_for(footprint: Footprint, pitch: float) -> RightAngle | None:
    """How a right-angle header or socket lies, or None for every other part.

    From the footprint's pins at THIS pitch and its reach in millimetres, as
    ``body_extent`` measures it, so the drawing and the body DRC measures agree.
    """
    archetype = footprint.body.archetype
    if archetype not in RIGHT_ANGLE_REACH_MM or not footprint.pins:
        return None
    body_from, body_to, pin_reach = RIGHT_ANGLE_REACH_MM[archetype]
    dims = footprint.body.dims
    body_from = dims.get("bodyFrom", body_from)
    body_to = dims.get("bodyTo", body_to)
    pin_reach = dims.get("pinReach", pin_reach)
    xs = [pin.d_col * pitch for pin in footprint.pins]
    rows = sorted({pin.d_row * pitch for pin in footprint.pins})
    last = rows[-1]
    return RightAngle(
        left=min(xs) - pitch / 2,
        right=max(xs) + pitch / 2,
        rows=tuple(rows),
        near=last + body_from,
        far=last + body_to,
        reach=last + pin_reach,
        socket=archetype == "pin-socket-ra",
    )


# ---------------------------------------------------------------------------
# Leads
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Lead:
    """A visible lead from a pin hole to the edge of the body, in local mm."""

    from_x: float
    from_y: float
    to_x: float
    to_y: float


def leads_for(footprint: Footprint, placement: BodyPlacement, pitch: float) -> tuple[Lead, ...]:
    """Where a part's leads show between its pins and its body.

    Only for parts whose body is visibly smaller than their pin span -- a resistor bridging
    a three-hole span with a 5 mm body has a clear 2.5 mm of wire at each end, and drawing
    it is most of what makes the part read as a resistor rather than a block. Parts whose
    body already covers their pins (a DIP, a header) get none, and a can sits over its own
    leads so it gets none either.

    Each lead runs from the pin straight to the body edge along the part's axis, keeping the
    pin's own cross-axis position, so a part whose pins are not exactly on its centre line
    still gets leads that meet their pins.
    """
    # A can sits over its own leads. A disc ceramic and a resistor stood on end do not: the
    # first stands between its leads and the second over one of them, its far lead running
    # back across the board to the other hole -- which from above is exactly a lead.
    if placement.silhouette == "circle" and footprint.body.archetype not in (
        "disc-ceramic",
        "axial-upright",
    ):
        return ()

    leads: list[Lead] = []
    half_x = placement.size_x / 2
    half_y = placement.size_y / 2
    for pin in footprint.pins:
        pin_x, pin_y = pin.d_col * pitch, pin.d_row * pitch
        if placement.axis == "x":
            offset = pin_x - placement.centre_x
            if abs(offset) <= half_x + 0.05:
                continue  # The body already reaches this pin.
            edge_x = placement.centre_x + (half_x if offset > 0 else -half_x)
            leads.append(Lead(pin_x, pin_y, edge_x, pin_y))
        else:
            offset = pin_y - placement.centre_y
            if abs(offset) <= half_y + 0.05:
                continue
            edge_y = placement.centre_y + (half_y if offset > 0 else -half_y)
            leads.append(Lead(pin_x, pin_y, pin_x, edge_y))
    return tuple(leads)


# ---------------------------------------------------------------------------
# Polarity
# ---------------------------------------------------------------------------


#: Archetypes that are keyed even though the registry does not call them polarized. A DIP
#: has no electrical polarity -- which is what ``Footprint.polarized`` records -- and fitting
#: one backwards still destroys it, so its pin-1 dot must be drawn regardless. A chip on an
#: adapter is the same chip, one board further up.
#: A wire-to-board housing is the same: no polarity, and its plug goes in one way round.
_ALWAYS_KEYED: frozenset[BodyArchetype] = frozenset({"dip", "smd-adapter", "wire-to-board"})


def polarity_pin_offset(footprint: Footprint, pitch: float) -> tuple[float, float] | None:
    """Local mm of the pin that says which way round the part goes, or None if it is
    symmetrical.

    Always pin 1, whatever pin 1 happens to MEAN for that part. The registry names the pin
    where it is not obvious -- an electrolytic's pin 1 is '+', an LED's is 'A', the anode --
    and leaves it unnamed where the convention is settled, which for a diode makes pin 1 the
    cathode (the banded end, as KiCad's DO-41 has it).

    So this returns "which end is keyed", and each caller decides what to draw there: an
    axial band at pin 1 is a cathode stripe, an electrolytic's printed stripe goes on the
    OPPOSITE side because it marks the negative lead. Anything that has to state the
    polarity in words -- above all guide.py, where getting it backwards is exactly the
    failure the build guide exists to prevent -- must read the pin NAME rather than assume
    a meaning for pin 1.
    """
    if not footprint.polarized and footprint.body.archetype not in _ALWAYS_KEYED:
        return None
    for pin in footprint.pins:
        if pin.number == "1":
            return (pin.d_col * pitch, pin.d_row * pitch)
    return None


# ---------------------------------------------------------------------------
# The resistor colour code
# ---------------------------------------------------------------------------
#
# A resistor is the commonest part on almost any board, and until this existed every one
# of them was an anonymous beige blob in both views -- so "is the 10k in the right place"
# could not be answered by looking, which is the one job the 3D view has (PLAN.md Sec 8.4).
# The bands come from ``ComponentInstance.value``, which is already in the document, so
# nothing new is stored and nothing can disagree with the netlist.
#
# NEVER GUESS. A wrong band is worse than no band: someone would read it and fit the wrong
# part. So the parser is strict and returns None on anything it does not fully understand
# -- which is also what keeps a 100nF capacitor, a 2A fuse and an NE555 from being decoded
# as resistances by accident.

#: Digit colours, indexed by the digit. The multiplier band uses the same table.
_BAND_COLOURS: tuple[str, ...] = (
    "#141519",  # 0 black
    "#6b4423",  # 1 brown
    "#c62f2a",  # 2 red
    "#e2701f",  # 3 orange
    "#efc430",  # 4 yellow
    "#3c8f45",  # 5 green
    "#2062c4",  # 6 blue
    "#7a3fa3",  # 7 violet
    "#8f959d",  # 8 grey
    "#f2f4f8",  # 9 white
)
_BAND_GOLD = "#c9a227"
_BAND_SILVER = "#c6cad1"

#: Hex colour to English band name, single-sourced beside the band palette itself.
BAND_COLOUR_NAMES: dict[str, str] = {
    _BAND_COLOURS[0]: "Black",
    _BAND_COLOURS[1]: "Brown",
    _BAND_COLOURS[2]: "Red",
    _BAND_COLOURS[3]: "Orange",
    _BAND_COLOURS[4]: "Yellow",
    _BAND_COLOURS[5]: "Green",
    _BAND_COLOURS[6]: "Blue",
    _BAND_COLOURS[7]: "Violet",
    _BAND_COLOURS[8]: "Grey",
    _BAND_COLOURS[9]: "White",
    _BAND_GOLD: "Gold",
    _BAND_SILVER: "Silver",
}

#: `470`, `470R`, `4R7`, `10k`, `4k7`, `2.2k`, `1M`. The unit letter may stand in for the
#: decimal point, which is the whole reason this is not a float() call. Anything with a
#: letter outside this set -- `100nF`, `10uH`, `2A` -- fails to match and gets no bands.
_RESISTANCE_RE = re.compile(r"^(\d+)(?:[.,](\d+))?\s*([RKMG])?\s*(\d*)$", re.IGNORECASE)

_DECADE: dict[str, float] = {"R": 1.0, "K": 1e3, "M": 1e6, "G": 1e9}


def parse_resistance(value: str) -> float | None:
    """Ohms from a schematic value string, or None if it is not unambiguously a resistance.

    Lowercase ``m`` is read as MEGA rather than milli. That is the EDA convention every
    netlist this tool imports follows (`4m7` beside `4M7`), and a milliohm resistor is not
    a thing anyone fits to perfboard -- but it is the one deliberate ambiguity here, so it
    is written down rather than left to be discovered.
    """
    text = value.strip().rstrip("ΩΩ")  # Greek capital omega, and the ohm sign.
    for suffix in ("ohms", "ohm"):
        if text.lower().endswith(suffix):
            text = text[: -len(suffix)].strip()
    match = _RESISTANCE_RE.match(text)
    if match is None:
        return None
    whole, decimal, unit, trailing = match.groups()
    if decimal and trailing:
        return None  # `4.7k7` means nothing.
    if trailing and not unit:
        return None  # A bare `4 7` is not a value.
    mantissa = float(f"{whole}.{decimal or trailing or '0'}")
    ohms = mantissa * _DECADE[unit.upper()] if unit else mantissa
    return ohms if ohms > 0 else None


def resistance_bands(ohms: float) -> tuple[str, ...] | None:
    """The four printed bands for a resistance: two digits, a multiplier and a tolerance.

    Four rather than three because a real part has four and the fourth is the one at the
    end that tells you which way to read the other three. Gold, for the 5% that E24
    describes -- the series this is decoding.
    """
    if ohms <= 0 or not math.isfinite(ohms):
        return None
    exponent = math.floor(math.log10(ohms)) - 1
    mantissa = round(ohms / (10.0**exponent))
    if mantissa >= 100:  # 99.6 rounds to 100: carry it rather than emit a third digit.
        mantissa //= 10
        exponent += 1
    if exponent == -1:
        multiplier = _BAND_GOLD
    elif exponent == -2:
        multiplier = _BAND_SILVER
    elif 0 <= exponent < len(_BAND_COLOURS):
        multiplier = _BAND_COLOURS[exponent]
    else:
        return None  # Beyond what the code can print; no band beats a wrong band.
    tens, units = divmod(mantissa, 10)
    return (_BAND_COLOURS[tens], _BAND_COLOURS[units], multiplier, _BAND_GOLD)


def resistor_bands(footprint: Footprint, value: str) -> tuple[str, ...] | None:
    """The colour bands for a part, or None if it is not a resistor with a readable value.

    Gated on the footprint as well as the value: an axial body that IS polarized is a
    diode, which carries a cathode stripe instead and must never be given bands on top of
    it. ``style_for`` splits the same archetype the same way, for the same reason.
    """
    if footprint.body.archetype not in AXIAL_ARCHETYPES or footprint.polarized:
        return None
    ohms = parse_resistance(value)
    return None if ohms is None else resistance_bands(ohms)


__all__ = [
    "AXIAL_ARCHETYPES",
    "BODY_STYLES",
    "BodyPlacement",
    "BodyStyle",
    "Lead",
    "Silhouette",
    "Surface",
    "leads_for",
    "parse_resistance",
    "placement_for",
    "polarity_pin_offset",
    "resistance_bands",
    "resistor_bands",
    "style_for",
    "surface_for",
]


# ---------------------------------------------------------------------------
# Pin names beside the pins
# ---------------------------------------------------------------------------
#
# WHAT A BOARD IS WIRED BY. A screw terminal's four ways look the same, a devkit's thirty-
# eight pins look the same, and which one is 24V-L or GPIO4 is written nowhere on the board
# a person solders -- only in the part's pin names, which the sheet and the guide already
# print. So both views print them beside the pins as well, where they are needed, and one
# function decides where: the 2D view and the 3D view put each name in the same place, or
# the two pictures of one board would disagree about which pin is which.
#
# Where depends on what the part is. A MODULE has its names printed on its own board, as
# its silkscreen does: beside each pin, running in towards the middle. Anything else gets
# them on THIS board, just outside its body, running away from it -- a DIP's names down
# either side like a pinout drawing, a terminal's behind it rather than across its mouth.
# Only a part's DECLARED names are printed there: an LED's registry A and K on every LED
# would be noise, and a name somebody typed in is one they wanted seen.

#: Cap height of a printed pin name: silkscreen-sized, so it is millimetres, not pixels.
PIN_NAME_HEIGHT_MM = 0.9
#: On a module, how far from the pin's centre its name starts -- clear of the pad ring.
PIN_NAME_GAP_MM = 1.25
#: Off a module, how far past the body's edge a name starts, and never nearer the pin
#: than this -- a pad ring is 0.95 mm across its radius.
PIN_NAME_CLEAR_MM = 0.6
PIN_NAME_NEAREST_MM = 1.1
#: The longest a name is printed; longer ones are narrowed to fit.
PIN_NAME_MAX_MM = 6.0
#: How much of a module's board the block standing for its parts covers, each way. Both
#: views draw it this size, and a module's names stop short of it.
MODULE_BLOCK_FRACTION = 0.36
#: The smallest that block is drawn, so a tiny breakout still has something on it.
MODULE_BLOCK_MIN_MM = 3.0


def module_block_size(size_x: float, size_y: float) -> tuple[float, float]:
    """The block standing for what is on a module, centred on its board."""
    return (
        min(size_x, max(size_x * MODULE_BLOCK_FRACTION, MODULE_BLOCK_MIN_MM)),
        min(size_y, max(size_y * MODULE_BLOCK_FRACTION, MODULE_BLOCK_MIN_MM)),
    )


@dataclass(frozen=True, slots=True)
class PinLabel:
    """One pin's name and where it goes, in the footprint's own millimetres.

    Local like ``BodyPlacement``: +x along the columns, +y down the rows, pin 1 at the
    origin. Each view turns it with the part as it turns the body.
    """

    number: str
    name: str
    #: The pin's centre.
    x: float
    y: float
    #: Which way the name runs from its pin: one of (1, 0), (-1, 0), (0, 1), (0, -1).
    dx: float
    dy: float
    #: How far from the pin's centre the name starts, and the most it may run.
    start: float
    room: float
    #: On the module's own board rather than on this one.
    on_module: bool
    #: The name could run the other way just as well: the part's pins are in one row, so
    #: its body is as far away on both sides, and it has no mouth to keep clear. What
    #: ``lay_out_pin_names`` turns round when this side is taken.
    either_side: bool = False
    #: Printed on a tag over whatever stands under it, because the module's own parts cover
    #: the board where its names would go (``moduleart.ModuleArt.names_over_parts``).
    backed: bool = False
    #: Printed on the part's own top, running in from its pin, because outside there was
    #: no room for it (``lay_out_pin_names``): the 3D view lifts it onto the body.
    on_body: bool = False


def pin_labels(
    footprint: Footprint, component: ComponentInstance | None, pitch: float
) -> tuple[PinLabel, ...]:
    """Every named pin of a placed part, and where its name is printed.

    None for a part off the board: its names are on its wires' markers
    (``guide.lead_marker``), where the wire they name is, and printed beside the pads as
    well they would land on top of those same wires.
    """
    if component is None or not footprint.pins or footprint.body.archetype == "flying-leads":
        return ()
    placement = placement_for(footprint, pitch)
    module = footprint.body.archetype == "module-board"
    # Names run ACROSS the header rows: along a row each has one pitch of room, across it
    # has the width of the part.
    columns = {pin.d_col for pin in footprint.pins}
    rows = {pin.d_row for pin in footprint.pins}
    across_y = len(columns) >= len(rows)
    half = (placement.size_y if across_y else placement.size_x) / 2
    # A terminal's names go BEHIND it: in front is its mouth, where the wires are.
    entry = wire_entry(footprint)
    behind = None
    if entry is not None and not module:
        along_entry = entry[1] if across_y else entry[0]
        behind = -1.0 if along_entry > 0 else 1.0 if along_entry < 0 else None
    block = module_block_size(placement.size_x, placement.size_y)
    block_half = (block[1] if across_y else block[0]) / 2
    art = None
    over_parts = False
    if module:
        # Here rather than at the top: ``moduleart`` builds on this module's placement.
        from .moduleart import fit_module_art, name_room, prints_names_over_parts

        art = fit_module_art(footprint, component, pitch)
        over_parts = art is not None and prints_names_over_parts(component)
    # A HEADER OF SEVERAL ROWS AT ONE END of a module -- an ESP-01's two rows of four, an
    # nRF24's -- has every name running the same way, so the outer row's ran across the inner
    # row's pads and over its names: "TXD" printed on "GND". The row nearest the middle keeps
    # its names on the module, running in; every other row prints its names OUTWARD, on
    # this board past the module's edge, as a part that is not a module does.
    outer_rows: set[float] = set()
    if module:
        towards = {
            round((pin.d_row if across_y else pin.d_col) * pitch, 6): (
                (placement.centre_y - pin.d_row * pitch)
                if across_y
                else (placement.centre_x - pin.d_col * pitch)
            )
            for pin in footprint.pins
        }
        one_side = all(t > 0 for t in towards.values()) or all(t < 0 for t in towards.values())
        if one_side and len(towards) > 1:
            inner = min(towards, key=lambda row: abs(towards[row]))
            outer_rows = set(towards) - {inner}
    labels: list[PinLabel] = []
    for pin in footprint.pins:
        name = (
            pin_name_of(component, pin) if module else declared_pin_name(component, pin.number)
        )
        if not name:
            continue
        x, y = pin.d_col * pitch, pin.d_row * pitch
        toward = (placement.centre_y - y) if across_y else (placement.centre_x - x)
        either_side = False
        if round(y if across_y else x, 6) in outer_rows:
            # Outward, on this board, from just past the module's edge on that side.
            sign = -1.0 if toward > 0 else 1.0
            start = max(max(half + sign * toward, 0.0) + PIN_NAME_CLEAR_MM, PIN_NAME_NEAREST_MM)
            dx, dy = (0.0, sign) if across_y else (sign, 0.0)
            labels.append(
                PinLabel(pin.number, name, x, y, dx, dy, start, PIN_NAME_MAX_MM, False, False, False)
            )
            continue
        if module:
            sign = 1.0 if toward >= 0 else -1.0
            start = PIN_NAME_GAP_MM
            # Up to the block in the middle, which stands over anything printed under it.
            room = min(max(abs(toward) - start - block_half - 0.3, 2.0), PIN_NAME_MAX_MM)
        else:
            # Away from the body, starting just past its edge on that side.
            sign = behind if behind is not None else (-1.0 if toward > 1e-6 else 1.0)
            # The body's edge on that side: its half-size, less the pin's offset from its
            # centre towards that side (``toward`` points from the pin to the centre).
            start = max(half + sign * toward, 0.0) + PIN_NAME_CLEAR_MM
            start = max(start, PIN_NAME_NEAREST_MM)
            room = PIN_NAME_MAX_MM
            either_side = behind is None and abs(toward) <= 1e-6
        dx, dy = (0.0, sign) if across_y else (sign, 0.0)
        if art is not None and not over_parts:
            # A module drawn as what is on it: the parts stand where they stand on the real
            # board, and a name stops short of the first one in its way.
            room = min(room, name_room(art, x, y, dx, dy, start))
        labels.append(
            PinLabel(
                pin.number, name, x, y, dx, dy, start, room, module, either_side, over_parts
            )
        )
    return tuple(labels)


# WHEN THERE IS NO ROOM. ``pin_labels`` puts each part's names where they would go if the
# part were alone on the board, and on a real board it is not. The first one laid out with
# this program stood two terminals side by side, and each one's names ran under the other's
# body: printed, in both views, exactly where nobody could read them. So the names are laid
# out once more for the whole board. Each runs its own way until something stands in it --
# another part's body, the mouth of a terminal, a screw head, the edge of the board, a name
# already printed -- and then a part with its pins in one row prints them on its other side
# if that is clear; failing that a name is narrowed to the gap, while its letters still read
# as letters; and failing THAT it is left off, and the part says so, rather than being
# printed where it cannot be read.

#: A name narrowed further than this to fit a gap is left off instead.
PIN_NAME_MIN_SQUEEZE = 0.6
#: Parts whose top a name may be printed on, running in from its pin, when there is no
#: room outside: a DIP, whose names along its edge read like the pinout drawing they are.
#: Chosen 2026-11-23 from rendered candidates, over leaving them off: atmega328-relay's U1
#: stands on the first row, and its fourteen names ran across the column letters printed
#: above it, H to T, so the letters a hole is called by could not be read.
INWARD_NAME_ARCHETYPES: frozenset[str] = frozenset({"dip"})
#: How far from its pin a name on the part's top starts: past the pad ring.
INWARD_NAME_START_MM = 0.95
#: How far short of the body's middle it stops, so names from its two rows never meet.
#: The value printed along the chip moves over into the half they leave free
#: (``view2d._marking_gap``); held to the middle, XTAL1 and RESET did not fit.
INWARD_NAME_KEEPS_OFF_MM = 0.15
#: Clearance between a name's tag and the board's printed legend.
LEGEND_CLEAR_MM = 0.1
#: The dark tag a name on this board is printed on: how far it reaches past the ink at each
#: end, and how tall it is. Both views draw it this size, so it is what has to fit.
PIN_NAME_TAG_PAD_MM = 0.25
PIN_NAME_TAG_HEIGHT_MM = PIN_NAME_HEIGHT_MM * 1.7

#: ``(min_x, max_x, min_y, max_y)`` in the board's millimetres, rows growing downward.
type BoardBox = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class PrintedPinNames:
    """Every part's pin names as the rest of the board leaves room for them."""

    #: Per component id, the names to print -- turned, narrowed, or as ``pin_labels`` had
    #: them. A part with nothing to print has no entry.
    labels: dict[str, tuple[PinLabel, ...]]
    #: Per component id, the ``(number, name)`` of each pin whose name found no room.
    left_off: dict[str, tuple[tuple[str, str], ...]]


def lay_out_pin_names(
    document: PerfDocument,
    lookup: Callable[[str], Footprint | None],
    measure: Callable[[str], float],
) -> PrintedPinNames:
    """Every part's pin names, laid out against everything else on the board.

    ``measure`` is how long a name is printed, in millimetres, at ``PIN_NAME_HEIGHT_MM``:
    passed in, because only a view has a font to ask, and both views pass the same one so
    that they leave off the same names.
    """
    board = document.board
    substrate = substrate_edges_mm(board)
    edges = _short_of_the_legend(document, substrate)
    # Everything a name may not run under, by the part it belongs to.
    standing: list[tuple[str, BoardBox]] = []
    for comp in document.components:
        footprint = lookup(comp.footprint_id)
        if footprint is None:
            continue
        standing.append((comp.id, placed_body_box(comp, footprint, board)))
        entry = placed_entry(comp, footprint, board)
        if entry is not None:
            standing.append((comp.id, entry[0]))
        if footprint.body.archetype == "flying-leads":
            # Its wires lie across the board to the edge, and a name under one is a name
            # nobody can read. Each run on the board, a jacket wide.
            for _number, points in flying_lead_routes(comp, footprint, board, 0.0):
                for a, b in itertools.pairwise(points[:-1]):
                    standing.append((
                        comp.id,
                        (
                            min(a.x, b.x) - FLYING_LEAD_HALF_WIDTH_MM,
                            max(a.x, b.x) + FLYING_LEAD_HALF_WIDTH_MM,
                            min(a.y, b.y) - FLYING_LEAD_HALF_WIDTH_MM,
                            max(a.y, b.y) + FLYING_LEAD_HALF_WIDTH_MM,
                        ),
                    ))
    for mount in document.mounting_holes:
        centre = mounting_hole_centre_mm(mount, board)
        r = max(mount.head_diameter, mount.diameter) / 2
        standing.append(("", (centre.x - r, centre.x + r, centre.y - r, centre.y + r)))
    for note in document.board_notes:
        if note.side != "top":
            continue
        centre = board_note_centre_mm(note, board)
        # The box both views draw a label in: its text, set bold (a tenth wider than a pin
        # name's), and its tag round it.
        along = measure(note.text) * note.size_mm / PIN_NAME_HEIGHT_MM * 1.1 + 0.8
        across = note.size_mm * 1.8
        if note.rotation in (90, 270):
            along, across = across, along
        standing.append(
            ("", (centre.x - along / 2, centre.x + along / 2, centre.y - across / 2, centre.y + across / 2))
        )

    printed: list[BoardBox] = []
    labels: dict[str, tuple[PinLabel, ...]] = {}
    left_off: dict[str, tuple[tuple[str, str], ...]] = {}
    for comp in document.components:
        footprint = lookup(comp.footprint_id)
        if footprint is None:
            continue
        wanted = pin_labels(footprint, comp, board.pitch)
        if not wanted:
            continue
        # On the module's own board, which nothing else stands on, a name is printed as it
        # is; one on THIS board -- a module's outer header row's -- is laid out as any other.
        on_module = tuple(label for label in wanted if label.on_module)
        wanted = tuple(label for label in wanted if not label.on_module)
        if not wanted:
            labels[comp.id] = on_module
            continue
        others = [box for owner, box in standing if owner != comp.id]
        needs = [min(measure(label.name), label.room) for label in wanted]
        # Each pin's centre on the board and the way its name runs there, as ``pin_labels``
        # has it (1) and turned round (-1).
        runs = {
            turn: [_run_on_board(label, comp, board, turn) for label in wanted]
            for turn in (1.0, -1.0)
        }

        # A part in one row prints all its names on the same side: the side where more of
        # them fit, and the side ``pin_labels`` chose when that is a tie.
        turn = 1.0
        if all(label.either_side for label in wanted):
            fits = {
                way: sum(
                    _free_run(run, label.start, others + printed, edges) >= need
                    for label, need, run in zip(wanted, needs, runs[way], strict=True)
                )
                for way in (1.0, -1.0)
            }
            turn = -1.0 if fits[-1.0] > fits[1.0] else 1.0

        kept: list[PinLabel] = []
        dropped: list[tuple[str, str]] = []
        inward = turn == 1.0 and footprint.body.archetype in INWARD_NAME_ARCHETYPES
        for label, need, run in zip(wanted, needs, runs[turn], strict=True):
            free = _free_run(run, label.start, others + printed, edges)
            if free >= need:
                room = min(label.room, free)
            elif free >= need * PIN_NAME_MIN_SQUEEZE:
                room = free
            else:
                on_top = (
                    _on_its_own_top(label, footprint, comp, board, need, others + printed, edges)
                    if inward
                    else None
                )
                if on_top is not None:
                    kept.append(on_top[0])
                    printed.append(on_top[1])
                    continue
                # Nowhere else to go: across the legend after all, as before 2026-11-23,
                # rather than gone -- nano-relay's K1 lost NC, NO and COM. The letters it
                # hides are said again outside the board (``view2d.LegendEchoItem``).
                free = _free_run(run, label.start, others + printed, substrate)
                if free < need * PIN_NAME_MIN_SQUEEZE:
                    dropped.append((label.number, label.name))
                    continue
                room = min(label.room, free)
            kept.append(
                label
                if turn == 1.0 and room == label.room
                else replace(label, dx=label.dx * turn, dy=label.dy * turn, room=room)
            )
            printed.append(_tag_box(run, label.start, min(need, room)))
        if on_module or kept:
            labels[comp.id] = on_module + tuple(kept)
        if dropped:
            left_off[comp.id] = tuple(dropped)
    return PrintedPinNames(labels, left_off)


#: A pin's centre on the board, ``(x, y)`` mm, and the axis its name runs along there.
type BoardRun = tuple[float, float, int, int]


def _short_of_the_legend(document: PerfDocument, edges: SubstrateEdges) -> SubstrateEdges:
    """Where a name on this board has to stop: at the board's edge, or short of the band
    along it that the board's own addresses are printed in.

    A name run across that band hid the letters under it, and the address a hole is
    called by is what the guide, DRC and the router all speak in; a DIP's name finds room on
    the chip's own top instead (``INWARD_NAME_ARCHETYPES``), anything else's is narrowed to
    the band, and one with no room short of it still crosses it rather than being lost --
    the window says the letters it hides again outside the board. Asked in the board's
    frame, unmirrored, like every box ``lay_out_pin_names`` measures against.
    """
    labels = document.board.labels
    if labels is None:
        return edges
    layout = legend_layout(document, labels)
    if layout.height <= 0.0:
        return edges
    span_w, span_h = hole_span_mm(document.board)
    clear = layout.height / 2 + LEGEND_CLEAR_MM
    min_x, max_x, min_y, max_y = edges.min_x, edges.max_x, edges.min_y, edges.max_y
    for y in layout.column_ys:
        if y < span_h / 2:
            min_y = max(min_y, y + clear)
        else:
            max_y = min(max_y, y - clear)
    for x in layout.row_xs:
        if x < span_w / 2:
            min_x = max(min_x, x + clear)
        else:
            max_x = min(max_x, x - clear)
    return SubstrateEdges(min_x=min_x, max_x=max_x, min_y=min_y, max_y=max_y)


def _on_its_own_top(
    label: PinLabel,
    footprint: Footprint,
    comp: ComponentInstance,
    board: Board,
    need: float,
    obstacles: list[BoardBox],
    edges: SubstrateEdges,
) -> tuple[PinLabel, BoardBox] | None:
    """``label`` turned round onto its part's top, running in from its pin and stopping
    short of the middle; None when it does not fit there either."""
    placement = placement_for(footprint, board.pitch)
    toward = abs(placement.centre_y - label.y) if label.dy else abs(placement.centre_x - label.x)
    room = toward - INWARD_NAME_START_MM - INWARD_NAME_KEEPS_OFF_MM - PIN_NAME_TAG_PAD_MM
    run = _run_on_board(label, comp, board, -1.0)
    px, py, _ux, _uy = run
    if not (edges.min_x <= px <= edges.max_x and edges.min_y <= py <= edges.max_y):
        # The pin hangs off the board (DRC says so), and its name would start off it too.
        return None
    room = min(room, label.room, _free_run(run, INWARD_NAME_START_MM, obstacles, edges))
    if room < need * PIN_NAME_MIN_SQUEEZE:
        return None
    turned = replace(
        label,
        dx=-label.dx,
        dy=-label.dy,
        start=INWARD_NAME_START_MM,
        room=room,
        either_side=False,
        on_body=True,
    )
    return turned, _tag_box(run, INWARD_NAME_START_MM, min(need, room))


def _run_on_board(
    label: PinLabel, comp: ComponentInstance, board: Board, turn: float
) -> BoardRun:
    """Where ``label``'s pin is on the board and which way its name runs -- turned round
    when ``turn`` is -1 -- through the part's own placement transform."""
    anchor = hole_to_mm(comp.anchor, board)
    px, py = transform_offset(label.x, label.y, comp.rotation, comp.mirrored)
    ux, uy = transform_offset(label.dx * turn, label.dy * turn, comp.rotation, comp.mirrored)
    return anchor.x + px, anchor.y + py, round(ux), round(uy)


def _free_run(
    run: BoardRun, start: float, obstacles: list[BoardBox], edges: SubstrateEdges
) -> float:
    """How far a name starting ``start`` along ``run`` may go before its tag meets an
    obstacle or the edge of the board; zero when its start is covered already."""
    px, py, ux, uy = run
    begin = start - PIN_NAME_TAG_PAD_MM
    half = PIN_NAME_TAG_HEIGHT_MM / 2
    if ux:
        edge = (edges.max_x - px) if ux > 0 else (px - edges.min_x)
        low, high = edges.min_y, edges.max_y
        side = py
    else:
        edge = (edges.max_y - py) if uy > 0 else (py - edges.min_y)
        low, high = edges.min_x, edges.max_x
        side = px
    # A part hanging off the board (DRC says so) has pins off it, and a name beside one
    # would be printed on nothing.
    if side - half < low or side + half > high:
        return 0.0
    free = edge - PIN_NAME_TAG_PAD_MM - start
    for min_x, max_x, min_y, max_y in obstacles:
        if ux:
            near, far = (min_x - px, max_x - px) if ux > 0 else (px - max_x, px - min_x)
            across = (min_y - py, max_y - py)
        else:
            near, far = (min_y - py, max_y - py) if uy > 0 else (py - max_y, py - min_y)
            across = (min_x - px, max_x - px)
        if across[1] <= -half or across[0] >= half or far <= begin:
            continue
        if near <= begin:
            return 0.0
        free = min(free, near - PIN_NAME_TAG_PAD_MM - start)
    return max(free, 0.0)


def _tag_box(run: BoardRun, start: float, length: float) -> BoardBox:
    """The board box a printed name's tag covers."""
    px, py, ux, uy = run
    a = start - PIN_NAME_TAG_PAD_MM
    b = start + length + PIN_NAME_TAG_PAD_MM
    half = PIN_NAME_TAG_HEIGHT_MM / 2
    if ux:
        xs = (px + ux * a, px + ux * b)
        return min(xs), max(xs), py - half, py + half
    ys = (py + uy * a, py + uy * b)
    return px - half, px + half, min(ys), max(ys)
