"""Perfboard Studio domain model.

Ported from the original TypeScript engine. Two rules govern this file:

1. The document is IMMUTABLE. Every dataclass is frozen; mutations happen only by
   dispatching a Command (see command.py), which builds a new document with
   ``dataclasses.replace``. Nothing writes to a document in place.

2. The JSON wire format must stay byte-identical to what the TypeScript engine
   produced. Field names here are Python-cased, but persist.py maps them to the exact
   camelCase keys the .perf format uses. That is what lets the port be verified
   differentially against the old implementation rather than merely "tested".

The one idea worth carrying over above all others: a perfboard connection is not one
thing. There are six physically distinct ways to join two points, each with its own
constraints, costs and failure modes, and modelling that difference is what this whole
project rests on.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Literal, TypeAlias, get_args

# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

type Mm = float

#: Standard perfboard hole pitch.
STANDARD_PITCH_MM: Mm = 2.54

#: The widest body clearance a document may ask for (``PerfDocument.body_clearance_mm``),
#: exclusive: one pitch. The setting is there to let parts stand closer than their
#: courtyards keep them -- half a pitch round every body, so a pitch between two -- and a
#: pitch or more would ask for more room than the default already does.
BODY_CLEARANCE_LIMIT_MM: Mm = STANDARD_PITCH_MM

#: The largest number a document holds, either side of zero: no board has a use for one, and
#: squared it is past what a float is. Loading refuses a larger one (``persist``), so a
#: command does too (``command.CommandBus``).
LARGEST_NUMBER = 1e12

# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, order=True)
class HoleCoord:
    """A hole on the board grid, 0-indexed from the top-left.

    ``col`` grows to the right and ``row`` grows downward, matching both the canvas
    convention and the way a board reads when held component-side up.
    """

    col: int
    row: int


#: Human-facing hole address: column letters plus a 1-indexed row, e.g. "A1", "AC12".
#: This is the language the soldering guide speaks, so it is a first-class concept
#: rather than a formatting detail.
type HoleRef = str


@dataclass(frozen=True, slots=True)
class Point2:
    x: Mm
    y: Mm


#: Which physical face of the board something lives on.
#: 'top' is the component side, 'bottom' the solder side.
type BoardSide = Literal["top", "bottom"]

type Rotation = Literal[0, 90, 180, 270]

VALID_ROTATIONS: tuple[Rotation, ...] = (0, 90, 180, 270)

# ---------------------------------------------------------------------------
# Board
# ---------------------------------------------------------------------------

#: Which kind of board this is, and it decides what a connection IS: on pad-per-hole
#: every hole is an island and every connection is added, on stripboard whole rows
#: arrive joined and the design is where the copper is BROKEN (see stripboard.py), and
#: on a solderless breadboard the joins are clips nobody can break (see breadboard.py), and
#: a solderable breadboard is that pattern in copper: the same holes and strips, soldered.
#: Spelled with ``TypeAlias`` for the same reason ``BoardMaterial`` below is: it is READ
#: AT RUN TIME, by the MCP server validating an agent's requested type against
#: ``get_args`` -- which returns an empty tuple for a PEP 695 alias, so every value would
#: be refused by a check that raises nothing.
BoardType: TypeAlias = Literal[  # noqa: UP040
    "pad-per-hole", "stripboard", "plain", "breadboard", "solderable-breadboard"
]

#: Substrate material. Not cosmetic: FR-2 phenolic paper (cheap "pertinaks") lifts pads
#: under sustained heat far more readily than FR-4, which bounds how long a pure solder
#: trace may be.
#: Spelled with ``TypeAlias`` rather than PEP 695's ``type``, and it has to be: this name
#: is READ AT RUN TIME. ``get_args`` of a ``type`` alias returns an empty tuple, and the
#: tests that check every member of it is handled -- every material offered in the dialog,
#: every archetype drawable, every conductor kind covered -- would then assert that an
#: empty set equals an empty set and pass while checking nothing.
BoardMaterial: TypeAlias = Literal["FR4", "FR2", "FR1"]  # noqa: UP040

#: The solder mask a board is sold under, or ``"none"`` for a board with no mask at all --
#: the phenolic boards, whose substrate is what you see. ``TypeAlias`` for ``get_args``, as
#: above: persist and the MCP server read its members at run time.
BoardMask: TypeAlias = Literal[  # noqa: UP040
    "green", "blue", "black", "red", "purple", "white", "none"
]

#: What the copper is finished with: hot-air levelled solder, leaded or lead-free; nothing
#: at all; or gold over nickel (ENIG). ``TypeAlias`` for ``get_args``, as above.
BoardFinish: TypeAlias = Literal["hasl", "lf-hasl", "bare-copper", "enig"]  # noqa: UP040

#: Which edges a legend's letters are printed along, and its numbers down. ``TypeAlias``
#: for ``get_args``, as above: the board designer offers the members.
#: "none" is a board that prints the one run and not the other (the phenolic 5 x 7 letters
#: its long edge and numbers nothing).
LetterEdges: TypeAlias = Literal["top", "bottom", "both", "none"]  # noqa: UP040
NumberEdges: TypeAlias = Literal["left", "right", "both", "none"]  # noqa: UP040

#: How a printed run of letters goes on past Z. ``TypeAlias`` for ``get_args``, as above:
#: "spreadsheet" counts the way this tool's addresses do (Z, AA, AB, ... AZ, BA), "doubled"
#: the way some boards print (Z, AA, BB, ... ZZ, AAA), one letter repeated.
LegendLetters: TypeAlias = Literal["spreadsheet", "doubled"]  # noqa: UP040

#: An edge finger's outline: a rectangle with softened corners (what every finger was
#: drawn as), a stadium with fully rounded ends (the green boards' strips), or square
#: (the phenolic boards'). ``TypeAlias`` for ``get_args``.
FingerShape: TypeAlias = Literal["rounded", "stadium", "square"]  # noqa: UP040

#: One face, or both. Distinct from ``BoardSide``, which is always exactly one — a
#: silkscreen legend or a set of connector fingers is routinely printed on both.
type BoardFace = Literal["top", "bottom", "both"]

#: Pad outline. NOT cosmetic, for the same reason the pad diameter is not: the R5'
#: bridging risk that this whole tool is organised around is a function of the gap
#: between one pad's edge and the next one's, and an oblong pad has TWO different such
#: gaps — a small one along its long axis and a comfortable one across it. A board with
#: oblong pads is therefore easy to run a solder trace along and hard to run one across,
#: which is a real constraint on how it should be laid out. See
#: ``geometry.pad_extent_mm``.
type PadShape = Literal["round", "oblong"]

#: Which way an oblong pad's long axis points. "vertical" runs down a column (so
#: consecutive ROWS are the close pair), "horizontal" runs along a row.
type PadAxis = Literal["horizontal", "vertical"]

#: The two runs of a printed legend: along the columns (the top and bottom edges) and down
#: the rows (the left and right ones).
type LegendAxis = Literal["columns", "rows"]


@dataclass(frozen=True, slots=True)
class AxisLegend:
    """One axis of a legend a board prints in ITS OWN numbering rather than this tool's.

    Real boards do not all count the way the addresses do. An 8 × 12 cm board prints A..Z
    and then A..P again along its long edge, and A..Z then 1..4 along the short one; a
    Protopatch prints numbers on both axes and marks only every fifth hole. This is what
    such a board PRINTS, for the legend that is drawn and nothing else: every address the
    tool speaks stays its own (``C7``, ``AA12``), because a printed sequence that repeats
    cannot name a hole on its own. ``geometry.printed_label`` is the one reader.
    """

    #: The printed sequence as runs of (first, last), in order from the first hole: letters
    #: (``("A", "Z")``, ``("AA", "AP")``) or whole numbers (``("1", "60")``), one kind to a
    #: run. Holes past the end of the last run print nothing.
    runs: tuple[tuple[str, str], ...]
    #: Print every Nth hole only, counted from the first: 5 marks the 5th, the 10th, ...
    every: int = 1
    #: Zero-pad a NUMBER to this many digits, so 2 prints 5 as "05". Letters are never
    #: padded.
    digits: int = 1
    #: How this axis's letter runs count past Z (``LegendLetters``): AA, AB, ... as the
    #: addresses do, or AA, BB, ... ZZ. It is how a run's labels are READ too, so
    #: ``AA-ZZ`` is 676 holes in one and 26 in the other. Left out of the file at its
    #: default. Number runs ignore it.
    letters: LegendLetters = "spreadsheet"


@dataclass(frozen=True, slots=True)
class BoardLabels:
    """Hole addresses printed on the substrate itself.

    The boards this models carry their own legend — ``A``..``Z`` along one edge,
    ``01``..``22`` down the other — and it is the same address space this tool speaks
    everywhere else (``geometry.column_label`` / ``row_label``), which is what makes it
    worth modelling rather than leaving to the editor's ruler. On a board with a printed
    legend the builder reads "C7" straight off the copper instead of counting holes from
    a corner, and the guide's preparation step stops having to tell them to mark A1.
    """

    #: Which face carries the print.
    face: BoardFace = "both"
    #: Zero-pad the row number to this many digits. 1 gives "7", matching a HoleRef
    #: exactly; 2 gives "07", which is what boards printing "01".."22" actually show.
    #: The addresses themselves never change — this is how the *board* renders one.
    row_digits: int = 1
    #: Print the legend on all four edges — letters along the top AND bottom, numbers
    #: down the left AND right — as some boards do (a black ENIG one in the photographs).
    #: False prints letters along the top and numbers down the left only, which is what
    #: the stock green and phenolic boards print and what their presets ask for.
    all_edges: bool = True
    #: What the board prints along its columns when that is not this tool's own A..Z,
    #: AA..: None prints the column letters, which is what every board modelled before
    #: this did, and leaves the field out of the file.
    columns: AxisLegend | None = None
    #: The same down the rows, where None prints the row number padded to ``row_digits``.
    rows: AxisLegend | None = None
    #: Which edges the letters are printed along, None for what ``all_edges`` says (both,
    #: or the top). Per run, because the boards differ per run: the green 5 x 7 prints its
    #: letters along the top only and its numbers down BOTH short edges. Left out of the
    #: file when None. ``geometry.legend_edges`` is the one answer.
    letter_edges: LetterEdges | None = None
    #: Which edges the numbers are printed down, None for what ``all_edges`` says.
    number_edges: NumberEdges | None = None
    #: Speak the board's own printed numbering as its hole addresses (rulers, hover,
    #: DRC/LVS messages, build guide, and ``parse_hole``) instead of canonical A1.. coordinates.
    #: Allowed only when the printed runs give every hole a unique label; omitted from the
    #: file at its default ``False``.
    use_as_addresses: bool = False


@dataclass(frozen=True, slots=True)
class BoardText:
    """A line the board is printed with when it is made: its size ("5cmX7cm"), a batch
    code, a maker's name. Not a ``BoardNote``, which is the builder's own label in paint
    marker; this is silkscreen, part of the board that was bought, which is why it lives on
    ``Board`` and a preset (or a board family) brings it.

    Placed by EDGE rather than by millimetres, because that is how the boards place it: in
    the border, along one edge, centred where ``along`` says. It reads along the edge, turned
    on its side on the left and right as the stock boards print it, and sizes itself to the
    strip of bare substrate it is printed in (``geometry.board_text_placement``).
    """

    text: str
    edge: BoardEdge = "bottom"
    #: Where along the edge its centre is, as a share of the board's length that way: 0.5
    #: is the middle, 0 the left (or top) end.
    along: float = 0.5
    #: Cap height. Shrunk to the strip it is printed in when the strip is narrower.
    height_mm: Mm = 1.2
    #: The component side, where the stock boards print it.
    face: BoardSide = "top"


@dataclass(frozen=True, slots=True)
class Board:
    type: BoardType
    cols: int
    rows: int
    pitch: Mm
    thickness: Mm
    material: BoardMaterial
    #: Round pad: the diameter. Oblong pad: the SHORT axis, i.e. its width.
    pad_diameter: Mm
    drill_diameter: Mm
    #: Stripboard only: the axis the copper strips run along.
    strip_axis: Literal["horizontal", "vertical"] | None = None
    pad_shape: PadShape = "round"
    #: Oblong only: the long axis, which must exceed ``pad_diameter``. Required when
    #: ``pad_shape`` is "oblong" and meaningless otherwise.
    pad_length: Mm | None = None
    pad_axis: PadAxis = "vertical"
    #: Extra substrate beyond the usual half pitch, left/right and top/bottom.
    #:
    #: Zero on a plain board, which is cut flush half a pitch past the outermost hole
    #: centres. A board with a printed legend is NOT: at 2.54 mm pitch with 1.9 mm pads
    #: that half pitch leaves 0.32 mm of bare substrate, which is not room to print a
    #: character in, and the boards this models are physically wider at the edge for
    #: exactly that reason.
    #:
    #: TWO NUMBERS, NOT ONE, because real boards are not square about it: a 4 x 6 cm board
    #: with 20 x 14 holes carries about 4.6 mm of border on the edges with the numbers and
    #: the oblong pads, and about 2.2 mm on the edges with the letters. One figure would
    #: put the 1:1 printout several millimetres out on one axis, and that printout gets
    #: taped to the board.
    #:
    #: Anything that must land on a hole still measures from ``hole_span_mm``, which this
    #: deliberately does not touch — see the note there about mirroring.
    border_x_mm: Mm = 0.0
    border_y_mm: Mm = 0.0
    #: Copper on the solder side only, with plain drilled holes on the component side.
    #:
    #: The cheap brown/orange phenolic board. It is not a rendering detail: there is no
    #: pad to solder to on the component side at all, so nothing may be soldered there,
    #: and the pads lift more readily because there is no second annulus holding them on.
    single_sided: bool = False
    #: None when the board carries no printed legend, which is the common cheap board.
    labels: BoardLabels | None = None
    #: A breadboard whose channel is wider than 0.3 inch (more rows than 20 or 12; see
    #: ``breadboard.channel_of``) may keep the ordinary channel for part of its length, so a
    #: DIP still straddles it beside a wide module: how many columns, from column 1, do.
    #: Zero everywhere else, and then left out of the file (``breadboard.board_problem``).
    narrow_channel_cols: int = 0
    #: The solder mask, or None for the one the material is sold under (green on FR-4,
    #: none on phenolic: ``geometry.board_mask``). A DOCUMENT field, not a view setting,
    #: because it is the board you bought: a board drawn green on the screen while the one
    #: on the bench is black is not the board being designed for. None is left out of the
    #: file, so every older file is the board it always was.
    mask: BoardMask | None = None
    #: The pads' finish, or None for the material's (tinned on FR-4, bare copper on
    #: phenolic: ``geometry.board_finish``). Left out of the file when None, like ``mask``.
    finish: BoardFinish | None = None
    #: What the board is printed with besides its legend -- see ``BoardText``. Empty, and
    #: then left out of the file, on every board that prints nothing else.
    printed: tuple[BoardText, ...] = ()


# ---------------------------------------------------------------------------
# Mechanical features of the board itself
# ---------------------------------------------------------------------------

#: Which edge of the board something runs along. ``TypeAlias`` again, and again because
#: the MCP server reads its members at run time to tell an agent what the choices are.
BoardEdge: TypeAlias = Literal["top", "bottom", "left", "right"]  # noqa: UP040


@dataclass(frozen=True, slots=True)
class MountingHole:
    """A screw hole drilled through the board, addressed by the grid hole it replaces.

    Addressed by hole rather than by millimetres on purpose: every message and every
    measurement step in this system names a hole (PLAN.md §4.1), and "MH1 at A1" is
    something a builder can find where a coordinate pair is not.

    The bore is much wider than a pad, so it does not merely occupy its own hole — an M3
    clearance hole at 2.54 mm pitch eats the copper off its four orthogonal neighbours as
    well. Which holes those are is derived, once, by ``geometry.mounting_bore_consumes``,
    and it is why DRC has to be able to say that a pin has been placed on a pad that no
    longer exists.
    """

    id: str
    at: HoleCoord
    #: Millimetres from ``at``'s centre, which is how a hole gets to sit in the BORDER
    #: rather than on the grid. That is where these boards actually put their corner
    #: holes: outside the A column and the 01 row, eating no pads at all. Addressed by
    #: the nearest hole regardless, so "the hole outside A1" is still something a builder
    #: can find. Zero puts the bore on the grid, which destroys the pads around it.
    offset_x_mm: Mm = 0.0
    offset_y_mm: Mm = 0.0
    #: The drilled bore. 3.2 mm is an M3 clearance hole.
    diameter: Mm = 3.2
    #: Screw head or washer footprint. Nothing may sit under it on the component side,
    #: which is a separate and larger keepout than the bore's.
    head_diameter: Mm = 6.0


@dataclass(frozen=True, slots=True)
class EdgeConnector:
    """A run of elongated finger pads along one board edge.

    A finger is the pad of the hole it sits on, stretched out to the board edge and
    usually widened — more copper to take the mechanical load of a connector, and a
    target you can solder a shell or a ribbon to. It covers EXACTLY ONE HOLE, which is
    what makes this a purely physical feature: a finger is electrically its own pad and
    nothing more, so connectivity, LVS and the router are untouched by it. A true
    multi-hole card edge would join the rows it spans, and the format does not model one.

    ``finger_width`` must stay below the pitch. Two fingers as wide as the pitch are not
    two fingers, they are one piece of copper shorting two nets, and the model has no way
    to say that.
    """

    id: str
    edge: BoardEdge
    #: First column (top/bottom edge) or row (left/right edge) of the run, 0-indexed.
    start: int
    count: int
    #: Across the run. Wider than a pad, narrower than the pitch.
    finger_width: Mm = 2.0
    #: Inward from the BOARD EDGE, not from the hole. None means "as far as it should
    #: go": past its own hole by half a pitch, which is ``board_edge_margin_mm(board) +
    #: pitch / 2``. Left to be derived because the right answer depends on the board's
    #: border — a fixed length that reaches the hole on a flush-cut board stops short of
    #: it on one with a printed border, and a finger that does not include its own hole
    #: is not a finger.
    finger_length: Mm | None = None
    #: Bare substrate left between the finger's outer end and the board edge.
    #:
    #: Zero is a true card edge, where reaching the edge is the point. Anything else is
    #: what the prototyping boards actually do: the elongated pads stop short, and the
    #: strip left outside them is where the row numbers are printed. Without this the
    #: fingers swallow the whole border and the legend has nowhere to go.
    inset_mm: Mm = 0.0
    #: Both faces by default: these are plated through-hole pads like every other one on
    #: the board, just a different shape, so copper on one side only would be the odd
    #: case rather than the normal one.
    face: BoardFace = "both"
    #: WHERE the finger stands. False, the default and left out of the file: ON its hole,
    #: the outermost row's pad stretched out to the edge, so that hole is not drilled and
    #: has no round pad. True: OUTSIDE the grid, in the border beside the outermost row, a
    #: solid pad of its own -- which is what the stock boards' edge strips are, in every
    #: photograph of them: the lettered grid runs to its last row untouched and the strip
    #: stands beyond it. The grid's pad and hole beside it stay as they are, and nothing is
    #: soldered INTO an outside finger, because it has no hole.
    outside: bool = False
    #: The finger's outline -- see ``FingerShape``. "rounded", the default, is what every
    #: finger was drawn as and is left out of the file.
    shape: FingerShape = "rounded"


# ---------------------------------------------------------------------------
# Footprints and component bodies
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FootprintPin:
    number: str
    #: Hole offset from the component anchor, in grid steps (not mm).
    d_col: int
    d_row: int
    name: str | None = None


#: Spelled with ``TypeAlias`` rather than PEP 695's ``type``, and it has to be: this name
#: is READ AT RUN TIME. ``get_args`` of a ``type`` alias returns an empty tuple, and the
#: tests that check every member of it is handled -- every material offered in the dialog,
#: every archetype drawable, every conductor kind covered -- would then assert that an
#: empty set equals an empty set and pass while checking nothing.
BodyArchetype: TypeAlias = Literal[  # noqa: UP040
    "axial-cylinder",  # resistors, DO-41 diodes
    "radial-electrolytic",
    "disc-ceramic",
    "box-film",
    "dip",
    "to92",
    "to220",
    "led-round",
    "pin-header",
    "screw-terminal",
    "potentiometer",
    "tactile-switch",
    "crystal-hc49",
    "relay-box",
    "generic-box",
    # A 2xN IDC box header: the pin header's pins inside a shroud with a key slot, which
    # is what a ribbon cable plugs into and the one thing about it that says where pin 1 is.
    "box-header",
    # A one-row wire-to-board header in a moulded housing -- JST XH, Molex KK 254 and its
    # KF2510 clones -- that a crimped plug latches onto. Not a pin header: its housing
    # takes the plug one way round only, so it is soldered in one way round only too.
    "wire-to-board",
    # A screw terminal whose wires go in from ABOVE: a pluggable block on a vertical
    # (180 degree) header, the kind sold as "dik klemens". It has no side mouth, so nothing
    # has to stand clear in front of it and it can live in the middle of a board.
    "screw-terminal-vertical",
    # A small circuit board of its own -- a dev board, a breakout, a converter -- carried
    # on its header pins: plugged into female headers soldered to this board, or soldered
    # straight in on its own pins. The pins are the only part of it on this board's grid;
    # everything else is the module's board, lifted clear by its seat.
    "module-board",
    # A part that is NOT on this board -- a pot or a jack on the panel, a footswitch, a DC
    # socket, a speaker -- and the row of pads its wires are soldered into. Those pads are
    # all of it this board ever sees, so they are its footprint: every module that reads
    # pins (connectivity, LVS, the router, the placer, DRC) takes it as it takes any part.
    # What it IS lives on the part, in its value, its pin names and its declared symbol.
    "flying-leads",
    # A surface-mount chip soldered onto a small SOIC/SSOP/TSSOP/MSOP-to-DIP adapter board,
    # which stands on two rows of header pins numbered as the DIP it imitates. It goes in
    # like a DIP and is built like a module: the chip first, on the bench, then the board.
    "smd-adapter",
    # A resistor or a diode STOOD ON END over one of its two holes, the other lead bent back
    # over the top and down into the next: the axial part as it is fitted where a board has
    # no room to lay it down. Its own archetype rather than a flag on the lying one, because
    # everything about it that the board cares about is different -- where the body is,
    # how tall it stands, when it goes in, how its leads are bent.
    "axial-upright",
    # A female header -- a "pin socket" -- standing up: the strip a module's pins or a
    # jumper's plug go into. A header's pins and numbering in a moulding with a contact in
    # every hole, 8.5 mm tall where a header's plastic is 2.5.
    "pin-socket",
    # A pin header and a female header made RIGHT-ANGLE: the legs stand in their holes and
    # bend over, and the moulding and the pins lie flat beyond the last row, pointing off
    # the board -- put on an edge so a cable's plug or another board goes in from the side.
    "pin-header-ra",
    "pin-socket-ra",
]

#: Archetypes that get hot enough to matter to a neighbour.
#:
#: Here rather than in the two modules that act on it, because "a TO-220 runs hot" is a
#: fact about the part and not a policy either of them owns. `placer.py` prices it into
#: the arrangement it searches for and `drc.py` reports it on the arrangement it is
#: given, and the two disagreeing would mean the optimiser working to avoid something the
#: checker never mentions -- or, worse, moving parts apart for a reason the user is never
#: told.
HEAT_SOURCE_ARCHETYPES: frozenset[BodyArchetype] = frozenset({"to220", "relay-box"})

#: Archetypes whose body sits ON the board once it is fitted -- a chip, a relay, the
#: plastic of a header or a terminal block, a can on its base, a pot, a box capacitor -- so
#: a flat jumper laid under one lifts it off its pins or keeps it from going in at all. A
#: part standing on its leads (a resistor, an LED, a TO-92 or a TO-220, a module on its
#: header) clears one, which is ordinary practice at the bench. ``breadroute`` prices a
#: jumper under a part by which of the two it is; a body nothing describes is taken as
#: seated.
SEATED_ARCHETYPES: frozenset[BodyArchetype] = frozenset(
    {
        "dip",
        "relay-box",
        "pin-header",
        "pin-socket",
        "pin-header-ra",
        "pin-socket-ra",
        "box-header",
        "screw-terminal",
        "screw-terminal-vertical",
        "tactile-switch",
        "crystal-hc49",
        "radial-electrolytic",
        "potentiometer",
        "box-film",
        "generic-box",
    }
)

#: Archetypes whose life is measurably shortened by sitting next to one. An electrolytic
#: loses electrolyte with temperature; the usual rule of thumb is halved life per 10 °C.
HEAT_SENSITIVE_ARCHETYPES: frozenset[BodyArchetype] = frozenset({"radial-electrolytic"})

#: Body-centre spacing below which a heat source starts costing its neighbour, in mm.
HEAT_CLEARANCE_MM: Mm = 12.0


def is_heat_pair(a: BodyArchetype, b: BodyArchetype) -> bool:
    """Whether one of these two archetypes cooks the other. Symmetric, by construction."""
    return (a in HEAT_SOURCE_ARCHETYPES and b in HEAT_SENSITIVE_ARCHETYPES) or (
        b in HEAT_SOURCE_ARCHETYPES and a in HEAT_SENSITIVE_ARCHETYPES
    )


@dataclass(frozen=True, slots=True)
class BodySpec:
    """Parameters for procedurally generating the 3D body.

    We generate roughly 25 body archetypes rather than shipping a mesh library, which
    keeps assets at zero, guarantees the 3D body agrees with the footprint, and avoids
    inheriting a share-alike asset licence.
    """

    archetype: BodyArchetype
    #: Archetype-specific dimensions in mm, e.g. {"length": 6.3, "diameter": 2.4}.
    dims: dict[str, Mm] = field(default_factory=dict)
    color: str | None = None


@dataclass(frozen=True, slots=True)
class Footprint:
    id: str
    name: str
    pins: tuple[FootprintPin, ...]
    #: Body outline in mm relative to the anchor hole centre. Used for courtyard DRC.
    body_outline: tuple[Point2, ...]
    #: Height above the board surface, for clearance DRC and 3D.
    body_height: Mm
    body: BodySpec
    lead_diameter: Mm
    polarized: bool


# ---------------------------------------------------------------------------
# Component instances
# ---------------------------------------------------------------------------

type ComponentId = str

#: What a part IS, when the package cannot say and the person who chose the part can.
#:
#: THE PINOUT IS A FACT ABOUT THE PART, NOT THE PACKAGE -- which is why a TO-92 is a box on
#: the sheet: BC547 and 2N3904 share the outline and disagree about which leg is the base,
#: and a TO-220 is a regulator, a transistor, a MOSFET and a bridge rectifier. The registry
#: refuses to guess, and that refusal is right for the registry. It is not a reason for the
#: DOCUMENT to stay silent: the person who put an IRF9540N on the board knows it is a
#: P-channel MOSFET and knows which lead is the gate, and until this existed there was
#: nowhere to write that down. So the claim moves to where the knowledge is, and the
#: schematic draws the real symbol only when the part says what it is AND names the leads
#: the symbol needs (``schematic.DECLARED_SYMBOL_PINS``) -- a declared transistor with
#: unnamed leads is still a box, with a note saying why.
#:
#: Two of these are not about a pinout at all. A zener in a DO-35 is the same package as a
#: signal diode and a PTC fuse is a disc, so the package draws them as a diode and as a
#: capacitor; the declaration is the only thing that can say otherwise.
#:
#: A ``battery`` is the same shape of claim for a part off the board: a snap or a holder
#: is two flying leads, which draw as a box, and the leads' names (+ and -) are what the
#: cell symbol puts its long plate on. A ``jack`` is the same claim for a panel's DC barrel
#: jack: its centre pin is the + lead and its sleeve the - lead.
#:
#: The last two are the same shape of claim for a part that is not on the board at all. A
#: pot on the panel is three ``flying-leads`` pads here, which draw as a box; the part
#: declaring itself a potentiometer -- or an LED, once its leads are named A and K -- is
#: what keeps its symbol on the sheet.
#:
#: ``njf`` is an N-channel junction FET. A JFET conducts until its gate is taken below its
#: source, so it is no kind of ``nmos``, whose gate has to be driven up.
#:
#: The last eight are claims whose leads the part's own NAMES settle, never a package's pin
#: numbers: a 7805 is IN GND OUT, an LM317 ADJ OUT IN and an LD1117 GND OUT IN, all in the
#: same TO-220; a relay's coil is the two pins called COIL wherever the footprint puts them;
#: a buzzer's plus is the lead named +. The sheet draws one only when the names it needs are
#: there (``schsymbols.DECLARED_SYMBOL_RULES``).
#:
#: Spelled with ``TypeAlias`` because persist and the MCP server read it at run time with
#: ``get_args`` -- the trap this file documents above ``BodyArchetype``.
PartSymbol: TypeAlias = Literal[  # noqa: UP040
    "npn",
    "pnp",
    "nmos",
    "pmos",
    "njf",
    "zener",
    "fuse",
    "potentiometer",
    "led",
    "battery",
    "jack",
    "regulator",
    "relay",
    "switch",
    "button",
    "buzzer",
    "inductor",
    "motor",
    "optocoupler",
]

#: Pin number -> the name the part's datasheet gives that lead, in pin order.
#:
#: A tuple of pairs rather than a dict so an instance stays hashable and compares by value
#: like every other field in this file. ``normalized_pin_names`` is the one place the
#: order is decided.
type PinNames = tuple[tuple[str, str], ...]

#: What a lead DOES, for the functional symbol an IC or a module is drawn as on the sheet:
#: supplies on top, grounds at the bottom, inputs on the left, outputs on the right.
#:
#: - ``power``: a supply the part takes (VCC, VDD, VIN); ``power-neg``: the negative rail
#:   of a split supply (VEE, V-); ``power-out``: a supply it gives (a module's 3V3 out).
#: - ``ground``; ``in``; ``out`` (an open collector included); ``io``, both ways (a port).
#: - ``passive``: analogue, a reference, a crystal or a divider tap (AREF, CTRL).
#: - ``nc``: not connected inside the part.
#:
#: A part has a role for every pin or for none, and none is the numbered box it always
#: was: a role is read from the maker's pin table into the catalog and copied onto the part
#: when it is placed, NEVER guessed from a pin's name. Whether the roles cover exactly the
#: package's pins takes the footprint registry, which no command and no file load has, so
#: it is the sheet's to report, like a name on a pin the package lacks.
#:
#: Spelled with ``TypeAlias`` because ``normalized_pin_roles`` reads it at run time with
#: ``get_args`` -- the trap this file documents above ``BodyArchetype``.
PinRole: TypeAlias = Literal[  # noqa: UP040
    "power", "power-neg", "power-out", "ground", "in", "out", "io", "passive", "nc"
]

#: Pin number -> role, in pin order like ``PinNames``.
type PinRoles = tuple[tuple[str, PinRole], ...]


def pin_number_sort_key(number: str) -> tuple[int, float, str]:
    """Pin "10" after pin "9", and a lettered pin after every numbered one.

    The order ``schematic`` draws pins in, stated here because the document now stores pin
    numbers of its own and has to keep them in SOME order: sorted as text, pin 10 lands
    between 1 and 2.
    """
    try:
        return (0, float(number), "")
    except ValueError:
        return (1, 0.0, number)


def normalized_pin_names(names: object) -> PinNames:
    """Declared pin names in canonical form: stripped, blank names dropped, pin order.

    Takes a mapping or a sequence of pairs, because both callers exist -- an agent hands a
    dict, a document already holds pairs. A BLANK NAME is dropped rather than refused:
    clearing one cell in a table of forty pins means "this one has no name", and a dialog
    answering that with an error would be arguing with the obvious reading. A blank pin
    NUMBER is a name attached to nothing, and raises ``ValueError``.
    """
    pairs: list[object]
    if isinstance(names, dict):
        pairs = list(names.items())
    elif isinstance(names, (list, tuple)):
        pairs = list(names)
    else:
        raise ValueError("Pin names are a mapping of pin number to name.")
    kept: dict[str, str] = {}
    for entry in pairs:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValueError("Each pin name is a (pin number, name) pair.")
        number, name = entry
        if not isinstance(number, str) or not isinstance(name, str):
            raise ValueError("A pin number and a pin name are both text.")
        number, name = number.strip(), name.strip()
        if not number:
            raise ValueError(f"The name {name!r} is given to a pin with no number.")
        if name:
            kept[number] = name
    return tuple(sorted(kept.items(), key=lambda item: pin_number_sort_key(item[0])))


def normalized_pin_roles(roles: object) -> PinRoles:
    """Pin roles in canonical form: stripped, pin order, every role one ``PinRole`` names.

    Takes a mapping or a sequence of pairs, as ``normalized_pin_names`` does, and refuses
    with ``ValueError`` only what is wrong with the roles THEMSELVES: a role that is not a
    role, a pin with no number, a pin given two roles. Unlike a blank name, a blank role is
    refused rather than dropped, because "every pin or none" makes a dropped one a part
    that can no longer be drawn by its roles.
    """
    pairs: list[object]
    if isinstance(roles, dict):
        pairs = list(roles.items())
    elif isinstance(roles, (list, tuple)):
        pairs = list(roles)
    else:
        raise ValueError("Pin roles are a mapping of pin number to role.")
    allowed = get_args(PinRole)
    kept: dict[str, PinRole] = {}
    for entry in pairs:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValueError("Each pin role is a (pin number, role) pair.")
        number, role = entry
        if not isinstance(number, str) or not isinstance(role, str):
            raise ValueError("A pin number and a pin role are both text.")
        number, role = number.strip(), role.strip()
        if not number:
            raise ValueError(f"The role {role!r} is given to a pin with no number.")
        if role not in allowed:
            raise ValueError(
                f"Pin {number}: {role!r} is not a pin role. Use one of: {', '.join(allowed)}."
            )
        if number in kept:
            raise ValueError(f"Pin {number} is given two roles.")
        kept[number] = role  # type: ignore[assignment]
    return tuple(sorted(kept.items(), key=lambda item: pin_number_sort_key(item[0])))


def pin_roles_misfit(
    roles: PinRoles, pin_numbers: Iterable[str]
) -> tuple[int, int, tuple[str, ...]] | None:
    """How a part's roles fail to cover its package's pins, or ``None`` when they cover them
    exactly -- or when there are none, which is the numbered box and not a fault.

    ``(pins with a role, pins the package has, roles on pins it lacks)``. Every pin or none
    is the rule the functional symbol needs, and it is asked HERE, of the package the
    reader's registry has, rather than refused by a command: see ``PinRole``. The sheet's
    note and ERC's ``pin-roles-incomplete`` both read it, so the two say the same thing.
    """
    if not roles:
        return None
    numbers = list(dict.fromkeys(pin_numbers))
    given = {number for number, _ in roles}
    lacking = tuple(
        sorted(given - set(numbers), key=pin_number_sort_key)
    )
    covered = sum(1 for number in numbers if number in given)
    if not lacking and covered == len(numbers):
        return None
    return covered, len(numbers), lacking


def roles_misfit_phrase(misfit: tuple[int, int, tuple[str, ...]]) -> str:
    """``pin_roles_misfit`` in words: "roles for 7 of 8 pins", or "a role for pin 9, which
    the package does not have" -- the second first, because it is the stranger fault."""
    covered, total, lacking = misfit
    if lacking:
        pins = (
            f"pin {lacking[0]}"
            if len(lacking) == 1
            else f"pins {', '.join(lacking[:-1])} and {lacking[-1]}"
        )
        return f"a role for {pins}, which the package does not have"
    return f"roles for {covered} of {total} pins"


@dataclass(frozen=True, slots=True)
class ComponentInstance:
    id: ComponentId
    #: Designator, e.g. "R1". Matches the schematic netlist.
    ref: str
    value: str
    footprint_id: str
    #: Hole the footprint's origin sits on.
    anchor: HoleCoord
    rotation: Rotation = 0
    mirrored: bool = False
    locked: bool = False
    #: What this particular part calls its leads, over whatever the footprint calls them.
    #: Empty, the footprint's own names stand -- and the field is left out of the file.
    pin_names: PinNames = ()
    #: What this part is when its package cannot say. See ``PartSymbol``.
    symbol: PartSymbol | None = None
    #: Why this part is here, in the builder's own words ("10R keeps the speaker under
    #: 190 mA"): shown on hover, in Part Properties and at the part's step in the build
    #: guide. Months later the reason is the first thing anybody has forgotten. Empty is
    #: no note -- and the field is left out of the file.
    note: str = ""
    #: The face the BODY is on: "top", the component side, or "bottom", the solder side,
    #: the part put in from underneath with its body below the board. A part goes there by
    #: being turned over, which reflects its pins too, so a part on the solder side is
    #: always ``mirrored`` (``component.setSide`` sets both; see docs/ARCHITECTURE.md, "A
    #: part on the solder side is turned over, not reflected"). A part mirrored on the
    #: component side is the original engine's meaning of ``mirrored`` and stays legal.
    #: Left out of the file at "top".
    side: BoardSide = "top"
    #: What each lead does (``PinRole``), copied from the catalog when the part is placed.
    #: Empty, the part is drawn as a numbered box -- and the field is left out of the file.
    pin_roles: PinRoles = ()
    #: Where the window draws the THING a part off the board is -- the battery on the end of
    #: its clip, the LCD on the end of its cable -- once the builder has dragged it there:
    #: its centre, in board millimetres from the first hole's centre (the 2D view's frame).
    #: A DRAWING position and nothing else: the part's pads, its wires and every rule are
    #: ``off_board_mount``'s row of pads (docs/ARCHITECTURE.md, "A part off the board is the
    #: pads its wires land in"), and no module below ``ui/`` reads this. None, the window
    #: works out a place itself -- and the field is left out of the file. A part made anew
    #: (a paste, ``part.place``, ``component.add``) starts without one and is laid out again:
    #: the place belonged to the thing that was dragged, not to a copy of it.
    off_board_at: Point2 | None = None


@dataclass(frozen=True, slots=True)
class SchematicPart:
    """A part the DESIGN has and the board has not yet: drawn, wired, not placed.

    This is what makes schematic-first capture possible — draw the circuit, then place it
    — and it is deliberately a SEPARATE list rather than a ``ComponentInstance`` with an
    optional anchor.

    EVERY MODULE DOWNSTREAM OF THE BOARD ITERATES ``doc.components`` AND IS RIGHT TO
    ASSUME EACH ONE HAS A POSITION. DRC, occupancy, connectivity, the router, the placer,
    the guide, the 1:1 PDF and both renderers — sixty-odd sites between them. An optional
    anchor would make every one of those responsible for remembering that a part might be
    nowhere, and the first one to forget would either crash or quietly treat the part as
    sitting at hole A1. Keeping the two lists apart means the board modules never see a
    part that is not on the board, and it costs one rule instead: a reference is unique
    across BOTH lists, which the commands enforce in one helper.

    It carries no rotation and no lock. Both are answers about a physical object on a
    board, and this is not on a board yet; they are chosen when it is placed. It DOES carry
    the pin names, the symbol, the note and the pin roles, because those are answers about
    the part itself: the same on the sheet before placement as after it, and moved across by
    ``part.place``.
    """

    id: ComponentId
    ref: str
    value: str
    footprint_id: str
    pin_names: PinNames = ()
    symbol: PartSymbol | None = None
    note: str = ""
    pin_roles: PinRoles = ()


def declared_pin_name(part: ComponentInstance | SchematicPart, number: str) -> str | None:
    """The name this part declares for one of its leads, or ``None``."""
    for pin, name in part.pin_names:
        if pin == number:
            return name
    return None


def pin_name_of(
    part: ComponentInstance | SchematicPart | None, pin: FootprintPin
) -> str | None:
    """What a lead is called: the part's own name for it first, the footprint's second.

    THE ONE ANSWER to "what is this pin called", for the sheet, the guide and the MCP
    server alike. The declared name wins because it is the more specific fact: an LED's
    footprint says ``A`` and ``K`` and a part may say the same, but a TO-220's footprint
    says nothing and the part is the only source there is.
    """
    if part is not None:
        declared = declared_pin_name(part, pin.number)
        if declared is not None:
            return declared
    return pin.name


# ---------------------------------------------------------------------------
# What a supply pin's name says
# ---------------------------------------------------------------------------
#
# Here rather than in ``erc``, which reads them first: drawing a wire from a pin called GND
# makes a net called GND (``commands.plan_pin_join``), and a command cannot import the
# circuit checker. One set of names, two consumers.

type SupplyKind = Literal["positive", "ground", "negative"]

#: A positive supply: VCC, VDD and their numbered, analogue and I/O forms, V+, VS.
_POSITIVE = re.compile(r"^(?:[AD]?V(?:CC|DD)(?:\d+|[ABD]|IO)?|V\+|\+VS|VS\+?)$")
#: Ground: GND and its analogue, digital, power, signal and numbered forms, and 0V.
_GROUND = re.compile(r"^(?:[ADPS]?GND\d*|GND[ADP]|0V)$")
#: Ground OR a negative supply, depending on the circuit -- VSS is a CMOS chip's ground
#: and some op-amps' negative rail, VEE and V- the same. Needed like any supply; never
#: compared with a net's class, since either class can be right.
_NEGATIVE = re.compile(r"^(?:A?VSS\d*|VSSA|VEE|V-|-VS|VS-)$")


def supply_kind(name: str | None) -> SupplyKind | None:
    """Which kind of supply pin a pin's name says it is, or None. Case is ignored."""
    if not name:
        return None
    upper = name.strip().upper()
    if _POSITIVE.match(upper):
        return "positive"
    if _GROUND.match(upper):
        return "ground"
    if _NEGATIVE.match(upper):
        return "negative"
    return None


def names_a_negative_rail(name: str) -> bool:
    """Whether a net's NAME puts it below ground: -12V, VEE, V-."""
    upper = name.strip().upper()
    return upper.startswith(("-", "VEE")) or upper in {"V-", "VNEG"}


def is_negative_rail(net: Net) -> bool:
    """Whether a net is BELOW ground: declared so, or named so (-12V, VEE, V-)."""
    if net.voltage_v is not None:
        return net.voltage_v < 0
    return names_a_negative_rail(net.name)


def supply_net_class(name: str | None) -> NetClass | None:
    """The class of a net named after a supply pin, or None for a name that is no supply.

    Ground is ground and a positive supply is power. The names that can be either (VSS,
    VEE, V-) are a negative rail -- power, as KiCad's import classes ``-12V`` and ``VEE``
    -- when the name says it is below ground, and ground otherwise: VSS is a CMOS chip's
    ground far more often than anybody's negative rail.
    """
    kind = supply_kind(name)
    if kind is None or name is None:
        return None
    if kind == "ground":
        return "ground"
    if kind == "positive":
        return "power"
    return "power" if names_a_negative_rail(name) else "ground"


def shorts_supplies(a: NetClass, b: NetClass) -> bool:
    """Whether one net of class ``a`` and one of class ``b`` are a supply and the ground it is
    measured from, so that one net holding both is a short.

    One answer with two askers: ERC's ``supply-on-wrong-net`` reports a supply pin on a net of
    this opposite class, and ``net.merge`` refuses to join two such nets -- labelling a wire on
    VCC "GND" is the same short drawn the other way, and a check that disagreed with the
    command about it would be two applications in one window.
    """
    return {a, b} == {"power", "ground"}


@dataclass(frozen=True, slots=True)
class SymbolPlacement:
    """Where one part's symbol sits on the sheet, and which way round it is.

    MILLIMETRES, AND THAT IS THE WHOLE OF IT. This used to be a CELL in a grid the layout
    owned, which is what let the sheet stay derived: wires ran only in the channels between
    cells, so no wire could cross a symbol. That guarantee is real and it is also the reason
    the sheet was not a schematic editor -- a symbol could be moved to another cell and
    nowhere else, it could not be turned, and a wire could not be drawn at all. A tool that
    can capture a circuit and cannot DRAW one is asking people to keep another one open
    beside it.

    So the sheet has two states, and which one a document is in is decided by whether this
    tuple is empty. Empty, the whole drawing is derived exactly as before, and every one of
    the fifteen golden fixtures serializes to the bytes it always did. Non-empty, the
    positions here are the sheet: every symbol has one, the layout arranges nothing, and
    what is not joined by a wire somebody drew is joined by a net LABEL, which is what a
    schematic does with a net too busy to draw.

    ``at`` is the top-left of the symbol's own box, on the sheet grid. ``rotation`` is
    clockwise and ``mirrored`` is applied before it, about the symbol's vertical centre --
    the same order ``ComponentInstance`` uses on the board, so the two never have to be
    reasoned about differently.

    Keyed on the part's ID rather than its reference, so it survives a rename -- and so it
    survives ``part.place`` and ``component.unplace``, which move a part between the two
    lists and keep the id.
    """

    id: ComponentId
    at: Point2
    rotation: Rotation = 0
    mirrored: bool = False
    #: Optional millimetres added to the default position of this symbol's reference and value
    #: labels when dragged by hand on the sheet. Omitted from JSON when unset or zero.
    ref_offset: Point2 | None = None
    value_offset: Point2 | None = None


@dataclass(frozen=True, slots=True)
class SheetWire:
    """A wire somebody drew on the sheet, between two pins.

    THE CIRCUIT IS STILL ``doc.nets`` AND THIS IS ONLY HOW IT WAS DRAWN. A wire carries no
    net id: which net it belongs to is whichever net holds both of its ends, looked up
    every time. That is what keeps the netlist the one answer to "what is connected" --
    LVS, the router, the placer, the guide and the board all read ``doc.nets`` and none of
    them has to learn about geometry -- and it is what makes a wire left over from a
    connection somebody has since removed simply stop being drawn, instead of quietly
    asserting a join that no longer exists.

    OR A PIN AND ANOTHER WIRE: a T. A net reaching four pins was drawn as three wires from
    pin to pin, which reads nothing like the one run with branches off it that a person
    draws. With ``tap`` set, this wire does not end at pin ``b``: it ends ON the drawn wire
    from ``b`` to ``tap``, at its last point. ``b`` is still its electrical partner -- it
    joins ``a`` to the net ``b`` is on, as any wire does -- and ``b`` and ``tap`` together
    name the wire it lands on, which is one wire because two wires never join the same two
    pins. Where on it the T is, is the path's last point laid back onto that wire each time
    the sheet is drawn: a symbol that moves drags only the end runs of its wires, so a T in
    the middle of one stays where it was put and a T on an end run slides with it.

    ``path`` is the orthogonal chain between them, in sheet millimetres, first point at
    ``a`` and last at ``b`` -- or at the T.
    """

    a: NetNode
    b: NetNode
    path: tuple[Point2, ...]
    #: The far end of the wire this one branches off, when it is a T. ``None`` -- the whole
    #: of every sheet drawn before there were T's -- is a wire from pin to pin, and is not
    #: written to the file.
    tap: NetNode | None = None

    @property
    def host_pins(self) -> frozenset[NetNode] | None:
        """The two pins of the wire this one branches off, or ``None`` for pin to pin."""
        return None if self.tap is None else frozenset((self.b, self.tap))


#: What a port on the sheet is: a supply's bar, a ground's bars, or a net's name on a flag.
type SheetPortKind = Literal["supply", "ground", "label"]

#: Every member of the above, spelled out, for the reason ``SHEET_NOTE_KINDS`` is.
SHEET_PORT_KINDS: tuple[SheetPortKind, ...] = ("supply", "ground", "label")


@dataclass(frozen=True, slots=True)
class PortLink:
    """A wire from a pin to a port, as it was drawn: ``path`` runs from the pin to the
    port's ``at``, orthogonal, in sheet millimetres. Its ends are put back on the pin and
    the port every time the sheet is drawn, as a ``SheetWire``'s are."""

    pin: NetNode
    path: tuple[Point2, ...]


@dataclass(frozen=True, slots=True)
class SheetPort:
    """A supply, a ground or a net's name somebody PUT on the sheet.

    THE NETLIST IS STILL THE CIRCUIT. A port names the net it stands for by NAME, as a
    label does in KiCad, and joins nothing by itself: the command that links a pin to it
    puts the pin on that net (``sheet.port.add``, ``sheet.port.link``), and a link is drawn
    only while its pin is on the net the port names -- the ``SheetWire`` rule, that the
    drawing never asserts a connection ``doc.nets`` does not have. By name and not by id so
    that a ground dropped in empty space needs no empty net to point at, and is still a
    ground after the net it named was dropped and made again; renaming a net and merging
    one into another carry its ports with it.

    ``at`` is where the glyph's stem starts, or the point of a name's flag, and every link
    ends there. A port whose kind is ``supply`` or ``ground`` is drawn upright -- a supply
    points up and a ground down, wherever its wires come from -- which is why it has no
    rotation.
    """

    id: str
    kind: SheetPortKind
    name: str
    at: Point2
    links: tuple[PortLink, ...] = ()


@dataclass(frozen=True, slots=True)
class LooseWire:
    """A wire drawn on the sheet with an end on nothing: a dangling end, for now.

    IT JOINS NOTHING. A ``SheetWire`` is drawn between two pins it joins and a port link
    between a pin and the net its port names; this one has a free end, so there is nothing
    for it to join, and ``doc.nets`` never hears of it -- LVS, the router and the guide are
    exactly as they were. It is a line somebody stopped drawing, as in KiCad, where a wire
    may end anywhere and is picked up again later: the sheet marks its free end and says so
    in its notes, and continuing it onto a pin, a wire or a port turns it into the wire that
    joins (``sheet.loose.extend``) in one command.

    ``path`` runs from its first point to its free LAST point, orthogonal, in sheet
    millimetres. The first point is on at most one thing, and is free when it is on none:

    - ``pin``, a pin: drawn from the pin wherever its symbol is, as a wire's end is;
    - ``on``, a drawn wire, named by its two pins as a T names the wire it lands on, the
      first point laid back onto that wire each time the sheet is drawn;
    - ``port``, a port's id: drawn from the port's ``at``.
    """

    id: str
    path: tuple[Point2, ...]
    pin: NetNode | None = None
    on: tuple[NetNode, NetNode] | None = None
    port: str | None = None


#: What a sheet note draws. Text, and the three shapes an annotation is made of -- which is
#: the same argument ``SymbolShape`` makes about having three kinds and no more.
type SheetNoteKind = Literal["text", "line", "rectangle", "circle"]

#: Every member of the above, spelled out. ``get_args`` returns an empty tuple for a PEP
#: 695 alias -- the trap ``BoardType`` and friends carry a ``noqa`` for -- so the run-time
#: list is written down and a test asserts the two agree.
SHEET_NOTE_KINDS: tuple[SheetNoteKind, ...] = ("text", "line", "rectangle", "circle")

#: Cap height a note's text is given when nobody has said otherwise. Here rather than in
#: ``persist`` so the default and the value the file omits are one number.
DEFAULT_NOTE_SIZE_MM: Mm = 3.5


@dataclass(frozen=True, slots=True)
class SheetNote:
    """Something on the sheet that is not the circuit: a caption, a box round a block.

    NOTHING DERIVES ANYTHING FROM THESE. They are not checked by DRC, they are not read by
    LVS, and no command refuses one for overlapping anything -- a note is a person writing
    on the drawing, and a drawing tool that argued with what was written on it would be
    worse than one with no notes at all.

    ``at`` and ``to`` are the two corners for ``rectangle`` and ``circle``, the two ends for
    ``line``, and both the same point for ``text``.
    """

    id: str
    kind: SheetNoteKind
    at: Point2
    to: Point2
    text: str = ""
    #: Cap height in millimetres of sheet, for ``text``. Millimetres and not points because
    #: everything else on this sheet is millimetres and the export is 1:1.
    size_mm: Mm = DEFAULT_NOTE_SIZE_MM


#: Cap height a board label is given when nobody has said otherwise: readable at arm's
#: length on the 1:1 print, and small enough to sit between two rows of pads.
DEFAULT_BOARD_NOTE_SIZE_MM: Mm = 1.5


@dataclass(frozen=True, slots=True)
class BoardNote:
    """Words written on the board itself: "MOTOR 24V", "-> module chain", "14 A stays off".

    A PERFBOARD HAS NO SILKSCREEN. These are what the builder writes on it with a marker or
    a label printer, and what the 1:1 print taped under it and the guide's pictures carry --
    which is where they are worth having: the connector that takes the battery is the one
    thing on a board that should never have to be worked out twice.

    NOTHING DERIVES ANYTHING FROM THESE, exactly as ``SheetNote``: DRC does not check them,
    LVS does not read them and the router does not avoid them. A label over a pad is a
    label over a pad.

    Addressed like a ``MountingHole``: by the hole a builder can find, and millimetres from
    its centre, so a label can sit between holes or out in the border and still names a
    place ("beside C7"). ``at`` + offset is the CENTRE of the text.
    """

    id: str
    text: str
    at: HoleCoord
    offset_x_mm: Mm = 0.0
    offset_y_mm: Mm = 0.0
    #: Cap height in millimetres.
    size_mm: Mm = DEFAULT_BOARD_NOTE_SIZE_MM
    #: Clockwise, as a part turns: 90 runs the text down a column.
    rotation: Rotation = 0
    #: The face it is written on. The solder side is where most of a board's wiring is
    #: checked, so a label there is as ordinary as one on top.
    side: BoardSide = "top"


# ---------------------------------------------------------------------------
# Conductors# ---------------------------------------------------------------------------
# Conductors — the heart of the model
# ---------------------------------------------------------------------------

#: Spelled with ``TypeAlias`` rather than PEP 695's ``type``, and it has to be: this name
#: is READ AT RUN TIME. ``get_args`` of a ``type`` alias returns an empty tuple, and the
#: tests that check every member of it is handled -- every material offered in the dialog,
#: every archetype drawable, every conductor kind covered -- would then assert that an
#: empty set equals an empty set and pass while checking nothing.
ConductorKind: TypeAlias = Literal[  # noqa: UP040
    "lead-bend",  # a component lead bent to reach a nearby hole; effectively free
    "solder-trace",  # TR "lehim yolu": adjacent pads joined with solder alone
    "solder-trace-wired",  # the same, over a tinned-wire or lead-offcut spine
    "bare-wire",  # bare/tinned wire on the solder side; cannot cross other copper
    "insulated-wire",  # may cross other conductors, at a preparation cost
    "top-jumper",  # insulated jumper routed over the component side
    "strip",  # stripboard's pre-existing copper strip (v2)
]

#: What each conductor kind is called where a person reads it. The id read aloud, except
#: the wired trace: "solder trace wired" was the id with its hyphens taken out, and the
#: toolbar called the same thing "Spine", a word nobody outside the code used. It is a
#: solder trace reinforced with a wire, so that is what it is called, in the guide, the
#: window and the undo list. Here, beside the kind, so a command's description says it in
#: the same words as the guide without reaching up into it.
CONDUCTOR_WORDS: dict[ConductorKind, str] = {
    kind: kind.replace("-", " ") for kind in get_args(ConductorKind)
} | {"solder-trace-wired": "reinforced solder trace"}

type ConductorId = str

#: How much solder has been built up, which sets the effective cross-section.
type SolderBuildup = Literal["light", "normal", "heavy"]


@dataclass(frozen=True, slots=True)
class SpineSpec:
    material: Literal["tinned-copper", "lead-offcut"]
    gauge: Mm


@dataclass(frozen=True, slots=True)
class SolderTraceConductor:
    """Pads joined with solder, optionally over a wire spine.

    INVARIANT: consecutive entries in ``path`` must be 4-neighbours (orthogonally
    adjacent). Solder cannot reliably span a diagonal gap — at 2.54 mm pitch the
    orthogonal pad-edge gap is around 0.6 mm, while the diagonal one is nearer 1.7 mm.
    """

    id: ConductorId
    path: tuple[HoleCoord, ...]
    buildup: SolderBuildup = "normal"
    spine: SpineSpec | None = None
    net_id: NetId | None = None
    layer_z: int = 0
    kind: Literal["solder-trace", "solder-trace-wired"] = "solder-trace"
    #: The face the solder is on. The component side only on a board with pads there
    #: (:func:`has_component_side_copper`), where a trace is laid among the fitted parts;
    #: a pinless hole the net's copper reaches from both faces is a via, joined through
    #: its plating (connectivity's pass 2b). Written on every conductor, as it always was,
    #: and a reader before 0.25 refuses "top" on a trace -- there is no field it could
    #: merely ignore.
    side: BoardSide = "bottom"


@dataclass(frozen=True, slots=True)
class WireConductor:
    id: ConductorId
    path: tuple[HoleCoord, ...]
    kind: Literal["bare-wire", "insulated-wire", "top-jumper"] = "bare-wire"
    side: BoardSide = "bottom"
    gauge_awg: int | None = None
    #: The wire's own insulation colour -- a name ("red") or a hex ("#1e6fd9") -- or None
    #: for its net's (``guide.COLOR_BY_NET_CLASS`` / ``SIGNAL_COLORS``). Both views read it
    #: with ``ui/view2d.explicit_colour``; the cut list names the reel it is cut from with
    #: ``guide.stocked_colour``.
    color: str | None = None
    net_id: NetId | None = None
    layer_z: int = 0


@dataclass(frozen=True, slots=True)
class LeadBendConductor:
    id: ConductorId
    path: tuple[HoleCoord, ...]
    component_id: ComponentId
    pin_number: str
    net_id: NetId | None = None
    layer_z: int = 0
    kind: Literal["lead-bend"] = "lead-bend"
    side: Literal["bottom"] = "bottom"


@dataclass(frozen=True, slots=True)
class StripConductor:
    id: ConductorId
    path: tuple[HoleCoord, ...]
    net_id: NetId | None = None
    layer_z: int = 0
    kind: Literal["strip"] = "strip"
    side: BoardSide = "bottom"


type Conductor = (
    SolderTraceConductor | WireConductor | LeadBendConductor | StripConductor
)


@dataclass(frozen=True, slots=True)
class TrackCut:
    """Stripboard track cut (v2)."""

    id: str
    at: HoleCoord


# ---------------------------------------------------------------------------
# Nets
# ---------------------------------------------------------------------------

type NetId = str

type NetClass = Literal["power", "ground", "signal"]


@dataclass(frozen=True, slots=True, order=True)
class NetNode:
    """A node in the schematic netlist: one pin of one component."""

    component_ref: str
    pin: str


@dataclass(frozen=True, slots=True)
class Net:
    """A net as declared by the schematic.

    This is the *intent*; what the board actually connects is derived from the
    conductors by the connectivity engine. Comparing the two is LVS.
    """

    id: NetId
    name: str
    nodes: tuple[NetNode, ...]
    net_class: NetClass = "signal"
    #: Expected current, if the user supplied it. Drives current-capacity DRC.
    current_a: float | None = None
    #: Nominal voltage, if supplied. Drives creepage DRC.
    voltage_v: float | None = None
    #: The face this net's copper should run on, when the builder has a preference: a cost
    #: the router pays for every step off it, never a rule, so a route the preferred face
    #: cannot carry still gets made. None means either face, which is every net before 0.25,
    #: and is then left out of the file.
    preferred_side: BoardSide | None = None


# ---------------------------------------------------------------------------
# Document
# ---------------------------------------------------------------------------

#: Bumped whenever a migration is needed. Persisted in the project file.
DOCUMENT_FORMAT_VERSION = 1


#: What a document is called until somebody names it. A board is named after its file
#: the first time it is saved (``document.rename``, dispatched by the host), because
#: this is the title the build guide, the schematic and the project folder all print --
#: and every board anybody ever made in the application used to go out with it.
UNTITLED_NAME = "untitled"


@dataclass(frozen=True, slots=True)
class DocumentMeta:
    name: str
    #: ISO 8601. Set by the host, never by the engine, which must stay deterministic.
    created: str
    modified: str


#: Names one board of a document. The first board's is ``system.FIRST_BOARD``; it is never
#: written, because the first board is the document's own top-level fields.
type BoardId = str


@dataclass(frozen=True, slots=True)
class ExtraBoard:
    """A board of the system after the first: everything the first board has at the top of
    the document, under an id and a name. The design -- ``parts``, ``nets``, the sheet -- is
    the document's, shared by every board. See docs/ARCHITECTURE.md, "Several boards are
    one document, and each is seen alone"; ``system.board_document`` is how the engine
    sees one."""

    id: BoardId
    #: "" when nobody named it: ``system.board_label`` calls it by its position.
    name: str
    board: Board
    components: tuple[ComponentInstance, ...] = ()
    conductors: tuple[Conductor, ...] = ()
    cuts: tuple[TrackCut, ...] = ()
    mounting_holes: tuple[MountingHole, ...] = ()
    edge_connectors: tuple[EdgeConnector, ...] = ()
    board_notes: tuple[BoardNote, ...] = ()
    height_limit_mm: Mm | None = None
    body_clearance_mm: Mm | None = None


@dataclass(frozen=True, slots=True)
class CableEnd:
    """One end of a cable: a connector part on one board. The part is named by its ID, which
    a rename and a move between the board and the design both keep."""

    board: BoardId
    connector: ComponentId


@dataclass(frozen=True, slots=True)
class CableWire:
    """One conductor of a cable, from a pin of the ``a`` end's connector to a pin of the
    ``b`` end's. Its colour and gauge, when given, are what the harness is cut from."""

    a_pin: str
    b_pin: str
    colour: str | None = None
    gauge_awg: int | None = None


@dataclass(frozen=True, slots=True)
class Cable:
    """Wires joining a connector on one board to a connector on another (or on the same).

    A first-class thing rather than wires on a board, because it belongs to neither board:
    it is cut, stripped and fitted on its own, it carries a net from one board to the next,
    and the system's connectivity runs through it. Between CONNECTOR parts only -- a header,
    a terminal, a ``wire-<n>`` pad row -- never a bare pad: the thing a builder plugs in is a
    part with pins, and those pins are already in ``doc.nets``."""

    id: str
    ref: str
    a: CableEnd
    b: CableEnd
    wires: tuple[CableWire, ...]
    length_mm: Mm | None = None
    note: str = ""


#: A face of a case, as it is held in front of you: the big one the knobs are on, and the four
#: round it. Read at run time by ``get_args``, hence ``TypeAlias``.
CaseSide: TypeAlias = Literal["face", "top", "bottom", "left", "right"]  # noqa: UP040


@dataclass(frozen=True, slots=True)
class PanelHole:
    """A hole to drill in the case, in millimetres on the outside of ``side``.

    On the face ``x`` runs right and ``y`` down, both from the middle. On a side ``x`` runs
    along the edge it shares with the face, from that edge's middle and the same way as the
    face's own axis, and ``y`` is how far down the side from the face it is."""

    side: CaseSide
    x: Mm
    y: Mm
    diameter: Mm
    #: The id of the part it is for, on any board or in the design; "" for a hole of its own.
    part: str = ""
    #: How many quarter turns clockwise the part stands in it, seen from outside.
    turn: int = 0
    #: What a hole of its own is for. A part's hole is called by the part.
    label: str = ""


@dataclass(frozen=True, slots=True)
class CaseSize:
    """A case nobody lists: its outside at the drilled face, its depth without the lid, and
    how thick its walls are."""

    length: Mm
    width: Mm
    depth: Mm
    wall: Mm


@dataclass(frozen=True, slots=True)
class Enclosure:
    """The case the finished build goes in and what is drilled in it (``enclosure``)."""

    #: ``enclosure.CASES``'s id, or "custom" with ``size``.
    case: str
    #: Whether its long side lies across, as a wide pedal's does, instead of up and down.
    turned: bool = False
    size: CaseSize | None = None
    holes: tuple[PanelHole, ...] = ()


@dataclass(frozen=True, slots=True)
class PerfDocument:
    meta: DocumentMeta
    board: Board
    components: tuple[ComponentInstance, ...] = ()
    conductors: tuple[Conductor, ...] = ()
    cuts: tuple[TrackCut, ...] = ()
    #: Parts the design has and the board does not yet — see ``SchematicPart``. Empty on
    #: a board laid out the other way round, part first, which is still a supported way
    #: to work and the only one there used to be.
    parts: tuple[SchematicPart, ...] = ()
    #: Schematic intent, imported from a netlist or drawn on the schematic. Empty until
    #: one or the other has happened. THE ONE ANSWER to what is connected: the sheet's own
    #: geometry below says how a connection was drawn and never what it is.
    nets: tuple[Net, ...] = ()
    #: Sheet cells somebody has chosen for particular symbols — see ``SymbolPlacement``.
    #: Empty on every document the layout has been left to arrange, which is most of them,
    #: and empty is what the file then says by saying nothing. Non-empty, the sheet is
    #: drawn from these and from ``sheet_wires`` rather than laid out.
    sheet: tuple[SymbolPlacement, ...] = ()
    #: Wires somebody drew between two pins. Geometry only -- what is CONNECTED is still
    #: ``nets``, and a wire whose two pins are no longer on one net is simply not drawn.
    sheet_wires: tuple[SheetWire, ...] = ()
    #: Supplies, grounds and names somebody put on the sheet -- see ``SheetPort``. Drawing
    #: only, as the wires are: which pins a port joins is what ``nets`` says.
    sheet_ports: tuple[SheetPort, ...] = ()
    #: Wires drawn with an end on nothing -- see ``LooseWire``. Drawing only, joining nothing.
    sheet_loose_wires: tuple[LooseWire, ...] = ()
    #: Captions and boxes on the drawing. Nothing derives anything from them.
    sheet_notes: tuple[SheetNote, ...] = ()
    #: Mechanical features of the board. They sit on the document rather than on
    #: ``board`` — following ``cuts``, which is the same kind of thing — so that adding
    #: one is its own command and its own undo step instead of a wholesale board
    #: replacement.
    mounting_holes: tuple[MountingHole, ...] = ()
    edge_connectors: tuple[EdgeConnector, ...] = ()
    #: Words written on the board -- see ``BoardNote``. Nothing derives anything from them.
    board_notes: tuple[BoardNote, ...] = ()
    #: Clear height available above the component side, in mm — the inside of the case
    #: the finished board has to fit, measured from the board surface to whatever is
    #: over it. ``None`` means unconstrained, which is the honest default: most boards
    #: are built before anyone has chosen a box.
    #:
    #: On the document rather than on ``board`` because it is not a property of the
    #: stock you bought — the same 5 x 7 board goes in a slim case one week and a deep
    #: one the next. It is the one constraint in this file that only the third dimension
    #: can check: a part that is too tall looks exactly like a part that is not, from
    #: directly above.
    height_limit_mm: Mm | None = None
    #: How far apart two parts' real BODIES must stand, in mm -- or ``None``, which is the
    #: default and judges every pair by its courtyards, as DRC always has (#12).
    #:
    #: A courtyard pads every body and pin by half a pitch, so two TO-92s two rows apart --
    #: bodies 1.4 mm apart, which any builder fits -- are an overlap error. With a clearance
    #: set, rule 1 and the placer measure the bodies themselves (round where the body is
    #: round) and a pin under another part's body, by one predicate
    #: (``geometry.bodies_clash``). On the document rather than the board for the reason
    #: ``height_limit_mm`` is: it is how this build is laid out, not the stock it is on, and
    #: a field on ``board`` would be lost each time the board is chosen again.
    body_clearance_mm: Mm | None = None
    #: Every board of the system after the first, which is the fields above. Empty on a
    #: board alone -- which is every document before 0.24 -- and then left out of the file.
    #: The first board's own name, when somebody gave it one; "" when not. Only a
    #: document of several boards shows it -- ``system.board_label`` says what an
    #: unnamed one is called -- and it is omitted from the file when "".
    board_name: str = ""
    boards: tuple[ExtraBoard, ...] = ()
    #: The cables between the system's connectors. Empty on a board alone, and then left
    #: out of the file.
    cables: tuple[Cable, ...] = ()
    #: The case the whole build goes in, once somebody has laid out its holes. The system's
    #: and no board's own; ``None`` until then, and left out of the file.
    enclosure: Enclosure | None = None
    format_version: int = DOCUMENT_FORMAT_VERSION


# ---------------------------------------------------------------------------
# Predicates
# ---------------------------------------------------------------------------


def body_clearance_problem(clearance_mm: float) -> str | None:
    """Why ``clearance_mm`` cannot be a document's body clearance, or ``None`` when it can.

    One answer for the two places a clearance comes in: ``body-clearance.set`` refuses one
    in these words, and the loader drops one from a hand-edited file with them.
    """
    if 0 <= clearance_mm < BODY_CLEARANCE_LIMIT_MM:
        return None
    return (
        f"A body clearance is at least 0 mm and less than {BODY_CLEARANCE_LIMIT_MM:g} mm, "
        f"the pitch the courtyards already keep between two bodies; got {clearance_mm:g}. "
        f"Pass null to measure parts by their courtyards instead."
    )


def has_component_side_copper(board: Board) -> bool:
    """Whether the component side has pads that copper can be soldered to.

    A pad-per-hole board unless it is single-sided, and a solderable breadboard, both
    plated through. Not a stripboard, whose strips are on the solder side only, a plain
    board, which has no copper at all, or a solderless breadboard, which has none to
    solder. A wire may still lie on a face with no pads -- a top jumper does -- because it
    is soldered where its ends come through, not where it lies.
    """
    return board.type in ("pad-per-hole", "solderable-breadboard") and not board.single_sided


def is_solder_trace(c: Conductor) -> bool:
    return c.kind in ("solder-trace", "solder-trace-wired")


def is_wire(c: Conductor) -> bool:
    return c.kind in ("bare-wire", "insulated-wire", "top-jumper")


def is_lead_bend(c: Conductor) -> bool:
    return c.kind == "lead-bend"


def is_crossing_blocked(c: Conductor) -> bool:
    """Conductors occupying the copper plane, which therefore cannot cross one another.

    Insulated wire and top jumpers are excluded: they may pass over.
    """
    return c.kind in ("solder-trace", "solder-trace-wired", "bare-wire", "lead-bend", "strip")


def contacts_every_path_hole(c: Conductor) -> bool:
    """Whether every hole along ``path`` is an electrical contact.

    A solder trace is soldered down at each pad it crosses. A wire is soldered only at
    its two endpoints and merely passes over the holes between. This single distinction
    is the crux of the connectivity engine, and getting it wrong silently produces a
    board that is wired differently from what the screen shows.
    """
    return c.kind in ("solder-trace", "solder-trace-wired", "strip")


def net_named(nets: tuple[Net, ...], name: str) -> Net | None:
    """The net called ``name``, as a port or a label says it: by name, ignoring case and the
    spaces round it, which is how two nets are told apart everywhere a name is typed."""
    wanted = name.strip().upper()
    return next((net for net in nets if net.name.strip().upper() == wanted), None)


def with_honest_ports(doc: PerfDocument) -> PerfDocument:
    """``doc`` with every port link whose pin is not on the net its port names taken off.

    A LINK CLAIMS ITS PIN IS ON THAT NET, and ``nets`` is the truth. Every command that
    takes a pin off a net -- a disconnect, a deleted net, a deleted or unplaced part, a cut
    wire -- would otherwise leave a ground drawn on a pin that is not on ground, so the bus
    settles it here after every command (``CommandBus.dispatch``), once, rather than in
    each of them and in every one written later. Renaming a net and merging one into
    another carry the ports with them first, so neither loses a link here. The port stays:
    a ground with nothing wired to it is still a ground somebody put down.
    """
    if not doc.sheet_ports:
        return doc
    changed = False
    ports: list[SheetPort] = []
    for port in doc.sheet_ports:
        net = net_named(doc.nets, port.name)
        links = tuple(
            link for link in port.links if net is not None and link.pin in net.nodes
        )
        if len(links) != len(port.links):
            changed = True
            port = replace(port, links=links)
        ports.append(port)
    return replace(doc, sheet_ports=tuple(ports)) if changed else doc
