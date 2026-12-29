"""Placement optimisation by simulated annealing (PLAN.md Sec 6.3, milestone M3).

WHY PLACEMENT IS THE ROUTER'S PROBLEM TOO.

Routing quality is decided before the router runs. The NE555 fixture makes the point
numerically: laid out by hand, 4 of its 14 connections need insulated wire; dropped into
a grid by the netlist importer, 10 do. Same circuit, same router, same cost table -- the
only difference is where the parts sit. A wire is the most expensive primitive on the
board (cut, strip, tin, position, solder twice) and the placement is what decides how
many of them exist, so this module is the one that makes the router look good.

WHAT IT OPTIMISES.

Cost is a weighted sum, all terms in millimetres or millimetres-squared so the weights
are readable as exchange rates against wire length (see :class:`PlacementWeights`):

  HPWL          half-perimeter of each schematic net's pin bounding box: the standard
                stand-in for "how much wire will this need", and the dominant term.
  ALIGNMENT     how many distinct rows OR columns a net's pins are spread across,
                whichever is fewer. A net whose pins share one row can be picked up by a
                single solder-trace rail (PLAN.md Sec 6.2); one spread over five rows
                cannot. This is the term the competing tools do not have, and it is why
                the output is cheap to SOLDER rather than merely short.
                ON STRIPBOARD only the strip axis counts, because only the strip axis
                joins anything: two pins sharing a column on a board whose strips run
                horizontally are as far apart electrically as two pins at opposite
                corners, and pricing that arrangement as free is pricing a connection the
                board does not make.
  STRIP         pairs of pins on one strip, in different nets, that no cut can separate.
                See :data:`stripboard.MIN_SEPARABLE_GAP`.
  OVERLAP       area of overlapping courtyards, in mm^2. An area rather than a boolean
                on purpose: a yes/no penalty is a plateau, and an annealer cannot
                descend a plateau. It needs to know that two parts are nearly clear.
  COLLISION     two pins in one hole (DRC rule 3). Priced to dominate.
  OFF-BOARD     pins outside the grid. Only reachable by a document that arrives that
                way, since every move this module proposes is checked against the board
                before it is scored -- the term exists to give such a part a reason to
                come back in.
  EDGE          connectors, headers, pots and switches want a board edge: something
                plugs into them, or a finger reaches them.
  OVERHANG      a BODY reaching past the substrate while its pins stay in holes -- a
                TO-220 on row 1. DRC reports it as a warning (``component-overhangs-edge``)
                by ``geometry.hangs_over_edge``, and this prices exactly that predicate,
                so the optimiser does not put a part where the checker then names it.
  ENTRY         a screw terminal whose wire entry has a part standing in front of it --
                DRC's ``terminal-entry-blocked``, by the same predicate
                (``geometry.entry_blocked_by``) -- and, as a preference DRC does not
                hold, how much board the wire has to cross from the mouth to the edge it
                faces. The second is what turns a terminal's mouth outward.
  HEAT          a TO-220 or a relay next to an electrolytic (PLAN.md Sec 5.2 rule 9).
                Which parts those are, and how close is too close, come from model.py,
                because drc.py reports the same pairs by the same measure -- an
                optimiser that avoids a hazard its own checker never names is one the
                user has no way to learn from.

STRIPBOARD IS A DIFFERENT PROBLEM AND THE SAME OPTIMISER. Its copper arrives already
joined along one axis, so placement is not merely most of the design there -- it is the
part of the design a router cannot rescue. ``striproute.py`` says so in its own docstring
("``placer.py`` is the tool for that half"), and reports every pair of pins it could not
separate rather than routing around them. Those reports are placements, so this module
prices them: the STRIP term above counts exactly the pairs ``striproute`` would refuse,
by the same rule, from the same constant in ``stripboard.py``. Both terms switch
themselves off on a pad-per-hole board, where they are meaningless and cost nothing.

A candidate board is also JUDGED by the planner that suits it (see :func:`_build_cost`):
handing a stripboard to ``autoroute.py`` ranks it by a build process nobody is going to
follow, since on that board most connections are made by cutting rather than adding.

DETERMINISM IS NOT NEGOTIABLE (PLAN.md Sec 6.3). The RNG is seeded from the options and
nothing else. Same document, same seed, same result -- byte for byte, run after run,
machine after machine. Anything else and the golden-fixture approach the rest of this
engine rests on stops working here, and a user cannot tell an improvement from noise.

NOTHING IS COMMITTED HERE, exactly as in autoroute.py: the result is a PLAN carrying a
preview document, and the caller dispatches one ``component.moveMany`` so the whole
placement is a single undo step.

IT IS A PRE-ROUTING STEP. Conductors are not moved with the parts and are not scored --
copper that was routed to the old positions is stale afterwards, which is what
``lvs.stale_conductor_ids`` finds and what the UI clears before it re-routes. Optimising
placement on a routed board and keeping the routing is not a thing that makes sense.

Pure and deterministic: no I/O, no clock. The only randomness is the seeded RNG.
"""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, get_args

from .autoroute import (
    ALL_ROUTING_STYLES,
    DEFAULT_AUTOROUTE_OPTIONS,
    AutorouteOptions,
    AutoroutePlan,
    plan_autoroute,
    plan_best_autoroute,
)
from .boardfamily import STANDARD_PRESETS, BoardPreset, board_from_preset
from .breadboard import clip_of, has_breadboard_pattern, has_hole, rail_of, rail_takes
from .breadroute import plan_joined_board
from .command import CommandContext
from .commands import (
    ComponentPlacement,
    MoveComponentsPayload,
    PartPlacement,
    PlacePartsPayload,
    RearrangePayload,
    ReplaceConductorsPayload,
    count_noun,
    create_document_id_generator,
    move_components,
    place_parts,
    preset_payload,
    replace_conductors,
)
from .connectivity import FootprintLookup
from .footprints import (
    READ_UPRIGHT,
    body_extent,
    body_is_round,
    edge_box,
    entry_corridor,
    plug_room,
    raised_board,
    wire_entry,
)
from .geometry import (
    EDGE_DIRECTIONS,
    FLYING_LEAD_LANE_MM,
    SubstrateEdges,
    all_pin_holes,
    bodies_clash,
    box_centre_distance_mm,
    convex_polygons_overlap,
    edge_overhangs_mm,
    entry_blocked_by,
    entry_faces_away,
    entry_run_mm,
    entry_side,
    fits_under_raised_board,
    flying_lead_side,
    format_hole,
    hangs_over_edge,
    is_axis_aligned_box,
    mounting_head_covers_box,
    mounting_head_reach_mm,
    mounting_hole_centre_mm,
    on_edge_reach_mm,
    stands_under_raised_board,
    substrate_edges_mm,
    transform_offset,
    turned_box,
    unusable_holes,
)
from .model import (
    HEAT_CLEARANCE_MM,
    HEAT_SENSITIVE_ARCHETYPES,
    HEAT_SOURCE_ARCHETYPES,
    VALID_ROTATIONS,
    Board,
    BoardSide,
    BodyArchetype,
    ComponentId,
    ComponentInstance,
    ConductorKind,
    DocumentMeta,
    Footprint,
    HoleCoord,
    MountingHole,
    Net,
    PerfDocument,
    Point2,
    Rotation,
)
from .router import DEFAULT_ROUTER_COSTS, RoutingStyle
from .stripboard import MIN_SEPARABLE_GAP, board_joins_holes, is_stripboard, strip_axis
from .striproute import StripboardPlan
from .wiringstats import WiringStats, wiring_stats

# ---------------------------------------------------------------------------
# Domain knowledge: which parts care about where they are
# ---------------------------------------------------------------------------

#: Parts that want a board edge. A connector has something plugged into it, a pot and a
#: switch have a finger on them, and a terminal block has a screwdriver approaching it --
#: none of which works from the middle of a populated board. Flying leads leave the board
#: for a part on the panel, and every wire landed mid-board is a wire lying across the rest.
EDGE_SEEKING_ARCHETYPES: frozenset[BodyArchetype] = frozenset(
    {
        "screw-terminal",
        "pin-header",
        "pin-header-ra",
        "pin-socket-ra",
        "box-header",
        "wire-to-board",
        "potentiometer",
        "tactile-switch",
        "flying-leads",
    }
)

# Which parts run hot, which parts mind, and how close is too close all live in
# model.py: they are facts about the part, and drc.py acts on the same ones. Edge-seeking
# stays here because it is the opposite -- a placement PREFERENCE that no rule checks.


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PlacementWeights:
    """Exchange rates against a millimetre of wire.

    Every term is reduced to millimetres (or mm^2) before being weighted, so these read
    directly: ``edge = 0.6`` says that pulling a connector 1 mm closer to the edge is
    worth 0.6 mm of wire, and ``overlap_area = 20`` says a square millimetre of courtyard
    overlap is worth 20 mm of wire -- which is another way of saying it is never worth it.
    """

    hpwl: float = 1.0
    alignment: float = 2.0
    #: Per extra LANE, where a lane is a row (or a column) some part's pins start on.
    #:
    #: The body half of ``alignment`` above, which prices only the pins of one NET. A
    #: board can have every net tidy and still look scattered, because nothing was ever
    #: asked to line the PARTS up -- and a scattered board is one nobody can read against
    #: the schematic, count holes on, or check at the bench. Counting distinct lanes is
    #: the same shape of measure as the net term: parts sharing a starting row cost one
    #: lane between them, and every part that starts on a row of its own costs another.
    #:
    #: Reduced to millimetres like everything else (a lane is a pitch), so this reads as
    #: "an extra row of parts is worth about a pitch and a half of wire". Deliberately not
    #: free: a lane the wiring genuinely wants is one the annealer can still buy.
    #:
    #: The number is measured, over ten fixtures and three seeds each, against the routed
    #: cost of the boards it produced:
    #:
    #:     weight   routed cost   lanes used
    #:        0.0        1030.2         6.20
    #:        1.5        1030.9         4.57
    #:        3.0        1061.7         4.10
    #:        5.0        1070.6         4.17
    #:
    #: Which says something worth writing down: most of the tidiness is FREE. Lining
    #: parts up costs nothing in wire until about 1.5, because a scattered board and a
    #: tidy one of the same circuit are the same length of copper -- and past that the
    #: term starts buying alignment with wire, at 3% for half a lane. So it is set where
    #: the curve turns, not where the boards look tidiest.
    lanes: float = 1.5
    #: Per PAIR of overlapping courtyards, however slightly they overlap.
    #:
    #: Both an area and a count, because they do different jobs. The area gives the
    #: annealer a gradient to descend -- a boolean alone is a plateau, and it cannot tell
    #: "nearly clear" from "right on top of each other". The count is what makes the
    #: result legal: it fires on exactly the predicate DRC uses, so an overlap of 7e-14
    #: mm^2 -- which is what packing parts until their courtyards touch actually produces,
    #: and which the area term prices at nothing -- still costs a full penalty. Without
    #: it the annealer reliably lands one float ULP inside a DRC error.
    overlap_pair: float = 250.0
    #: Per mm^2 of overlapping courtyard.
    overlap_area: float = 20.0
    #: Per pin sharing a hole with another pin.
    collision: float = 500.0
    #: Per pin hole outside the grid.
    off_board: float = 200.0
    #: Per pin standing where nothing can be soldered: a mounting bore has taken the pad,
    #: or an edge-connector finger is solid copper with no bore at all.
    #:
    #: Priced with the collision, not with the overlap, because it is the same KIND of
    #: fact -- the board cannot be built, rather than probably should not be. And it is
    #: the term an edge-seeking part most needs: a finger strip runs along the board edge,
    #: which is exactly where the ``edge`` term above is pulling connectors towards. The
    #: two are not in tension for long, since a finger takes only the outermost row and
    #: the connector wants the one behind it.
    dead_hole: float = 500.0
    #: Per mm of bare board between an edge-seeking part's COURTYARD and the nearest
    #: board edge.
    #:
    #: Ten times what it was, and measured from the body rather than from the anchor,
    #: because at 0.6 from an anchor it did not do its job: on the NE555 fixture the
    #: four-pin header came out of a full run SEVEN holes inside the board, which is a
    #: connector nothing can be plugged into. A connector is not a preference about wire
    #: length -- something has to reach it from outside the board -- so it has to be able
    #: to outbid the two or three nets that would rather it sat in the middle.
    edge: float = 6.0
    #: Per mm closer than HEAT_CLEARANCE_MM, per (source, sensitive) pair.
    heat: float = 4.0
    #: Per part whose BODY hangs past the substrate while its pins are all in holes.
    #:
    #: A count on exactly DRC's predicate, for the reason ``overlap_pair`` is one: the
    #: millimetre term below is only charged once a body is past the tolerance, so on its
    #: own it would let the annealer settle a hair over the line, where DRC reports it.
    #: Priced under an overlap because it is DRC's WARNING rather than its error -- a part
    #: can be meant to overhang, and a user who wants one there locks it -- and still far
    #: above any wire a single part could save by standing on the edge: a connector moved
    #: one hole in costs the ``edge`` term one pitch, about 15, which this outbids.
    overhang_part: float = 100.0
    #: Per mm of body past the edge, charged only for a part the count above says hangs
    #: over. The gradient the count does not have: a body 2 mm over is further from legal
    #: than one 0.3 mm over, and the annealer needs to be told which way is back.
    overhang: float = 20.0
    #: Per (terminal, part) pair where the part's BODY stands in the terminal's wire-entry
    #: corridor -- exactly the pairs DRC's ``terminal-entry-blocked`` names.
    #:
    #: A count on DRC's predicate for the reason ``overhang_part`` is one, and priced the
    #: same: a WARNING rather than an error, and still above anything a part could save by
    #: standing in front of the mouth -- the wire has to go in somewhere.
    entry_blocked: float = 100.0
    #: Per terminal standing on a board edge with its wire entry facing away from it --
    #: DRC's ``terminal-entry-faces-in``, by the same predicate
    #: (``geometry.entry_faces_away``). Priced like a blocked entry and for the same
    #: reason: a warning, and above anything the wires it would save could be worth.
    entry_faces_in: float = 100.0
    #: Per mm of board between a terminal's wire entry and the edge it faces.
    #:
    #: A PREFERENCE, and the one no rule holds: DRC deliberately says nothing about a mouth
    #: facing into the board over clear space (a cable can cross a board). What it buys is
    #: the orientation -- a terminal on the left edge facing right has the whole board in
    #: front of it and one facing left has none, and nothing else in the cost function can
    #: tell those two apart. Kept at the weight of wire (``hpwl``): turning a terminal a half
    #: turn costs a few millimetres of reversed pins, and what it saves is tens.
    entry: float = 1.0
    #: Per (part, screw) pair where the screw head or its washer would sit over the part's
    #: COURTYARD -- exactly the pairs DRC's ``mounting-hole-clearance`` names, by the one
    #: predicate both ask (``geometry.mounting_head_covers_box``).
    #:
    #: A count on DRC's predicate for the reason ``overhang_part`` is one, and priced the
    #: same: a WARNING rather than an error -- the board is buildable, the screw just cannot
    #: go in afterwards without pressing on a part -- and still above anything a part could
    #: save by standing in the corner. Nothing priced it before, and on a small stock board
    #: the corners are where the placer runs out of room first: it was the warning that
    #: most often separated a board one size down from the one the circuit had room on.
    mount_part: float = 100.0
    #: Per mm the head reaches past the courtyard's nearest point, charged only for a pair
    #: the count above names. The gradient the count does not have, as ``overhang`` is.
    mount: float = 20.0
    #: Per (part, module) pair where the part stands under the module's raised board --
    #: exactly the pairs DRC's ``under-module`` names, by the one predicate both ask
    #: (``geometry.stands_under_raised_board``).
    #:
    #: A count on DRC's predicate for the reason ``overhang_part`` is one, and priced the
    #: same: a WARNING rather than an error -- the part fits, but it is out of reach once the
    #: module is on -- and still above anything a part could save by tucking in there. The
    #: placer does not hide a part on its own initiative; a builder who wants one there puts
    #: it there and locks the two.
    under_module: float = 100.0
    #: Per (part, module) pair where the part is too tall for the module's USB cable to pass
    #: over -- DRC's ``usb-socket-blocked``. A warning's price, like the others.
    usb_blocked: float = 100.0
    #: Per mm of board between a module's USB socket and the edge it faces: the ``entry`` of a
    #: cable, and as much a preference. Measured on 68 layouts, 23 ready circuits on two to
    #: four controllers each: more than half the plug lay over the board on 50 of them without
    #: it, on 13 at 1.0 and on 6 at this, and their wiring cost 15100, 15287 and 14186.
    plug: float = 2.0
    #: Per wire of a part off the board that runs over another part's body on its way to the
    #: edge. A preference: such a board works, but the wires hold down whatever they cross,
    #: and on the ready distortion they hid its LED.
    #:
    #: Zero, and :func:`plan_placement` asks again with :data:`WIRE_OVER` where the answer has
    #: such a wire: nearly every board has none, and priced from the start it laid out four
    #: of the 14 examples differently for nothing.
    wire_over: float = 0.0
    #: Per pair of pins on one strip, in different nets, with no hole between them to
    #: cut. Stripboard only; always zero on a pad-per-hole board.
    #:
    #: Priced between an overlap and a collision, and for the same reason: it is not a
    #: preference. A board in this state cannot be wired as placed, whatever the planner
    #: does afterwards -- ``striproute`` reports it and tells the user to move a part.
    #: Below an overlap because a hole or two of slack fixes it, where an overlap means
    #: two bodies in one space.
    strip_conflict: float = 300.0


@dataclass(frozen=True, slots=True)
class PlacementOptions:
    """Annealing controls. The defaults are the ones tuned against the fixtures."""

    #: The seed, and the whole of the nondeterminism. Changing it explores a different
    #: sequence of moves; two seeds on the same board are two independent attempts.
    seed: int = 0
    #: Moves to consider per restart. ``None`` scales it with the number of movable
    #: parts, which is what a caller without an opinion should use.
    iterations: int | None = None
    #: Independent anneals, each from the original placement with seed + n. Annealing is
    #: a random walk and its outcome genuinely varies -- on the NE555 fixture the spread
    #: across six seeds was 3 to 7 insulated wires for the same circuit. Restarts are the
    #: cheapest way to buy back that variance.
    restarts: int = 4
    #: Whether the winning candidate is chosen by ROUTING each one (see _pick_best).
    #: Off falls back to the internal cost, which is far faster and measurably worse.
    score_with_router: bool = True
    #: How many candidates get routed. Bounds the expensive half of the search
    #: independently of how many anneals were run.
    route_scored_restarts: int = 4
    weights: PlacementWeights = PlacementWeights()
    #: Whether parts may be turned. Off for boards where the user has already chosen
    #: orientations and only wants them shuffled.
    allow_rotation: bool = True
    #: Whether two parts may exchange anchors. The move that escapes the local minimum
    #: where two parts each want the other's spot.
    allow_swap: bool = True
    #: Whether half the restarts begin from a placement built out of the NETLIST (see
    #: :func:`arrange`) rather than from the one the document arrived with.
    #:
    #: Half, not all: a board somebody has arranged by hand is a good starting point and
    #: throwing it away would be the tool overruling them. Half and half means the search
    #: samples both, and ``_pick_best`` routes the shortlist and keeps whichever actually
    #: builds cheaper.
    seed_from_arrangement: bool = True
    #: End temperature as a fraction of the calibrated start. Small enough that the last
    #: tenth of the run is effectively a greedy descent.
    final_temperature_ratio: float = 1e-3


DEFAULT_PLACEMENT_OPTIONS = PlacementOptions()

#: Iterations per movable part when ``PlacementOptions.iterations`` is None, and the
#: floor and ceiling around it. The floor keeps a three-part board from finishing before
#: it has annealed at all; the ceiling keeps a sixty-part board interactive.
ITERATIONS_PER_PART = 700
MIN_ITERATIONS = 2500
MAX_ITERATIONS = 40000

#: Moves sampled to calibrate the start temperature. Enough for a stable mean without
#: being a meaningful fraction of the run.
CALIBRATION_MOVES = 120


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PlacementCost:
    """One placement scored, term by term.

    Kept broken down rather than summed because the number that matters to a user is
    "how much wire did this save" (``hpwl_mm``), and a single total cannot answer it.
    """

    hpwl_mm: float
    alignment_mm: float
    #: Extra lanes the parts are spread over, as millimetres (one lane, one pitch).
    lane_mm: float
    #: Pairs whose courtyards overlap -- or, on a document with a body clearance, whose
    #: bodies are in each other's way -- by exactly the predicate DRC rule 1 uses.
    overlap_pairs: int
    overlap_mm2: float
    collisions: int
    off_board_pins: int
    #: Pins on a hole nothing can be soldered into. See ``geometry.unusable_holes``.
    dead_pins: int
    edge_mm: float
    heat_mm: float
    #: Pairs of pins the board joins and no cut can separate. Always 0 off stripboard.
    strip_conflicts: int = 0
    #: Parts whose body hangs past the substrate, by exactly the predicate DRC's
    #: ``component-overhangs-edge`` uses, and how far past it they reach between them.
    overhanging_parts: int = 0
    overhang_mm: float = 0.0
    #: (terminal, part) pairs where the part stands in the terminal's wire entry, by the
    #: predicate DRC's ``terminal-entry-blocked`` uses, and the board the terminals' wires
    #: cross to reach the edge each one faces. Both zero on a board with no terminal.
    entry_blocked: int = 0
    entry_mm: float = 0.0
    #: Terminals on an edge whose mouth faces away from it, by the predicate DRC's
    #: ``terminal-entry-faces-in`` uses.
    entry_facing_in: int = 0
    #: (source, sensitive) pairs closer than ``HEAT_CLEARANCE_MM``, by exactly the measure
    #: DRC's ``heat-proximity`` uses. Not in :meth:`total` -- ``heat_mm`` already prices the
    #: same pairs by how far inside the clearance they are -- but in
    #: :attr:`physical_warnings`, because a count is what the ranking needs.
    heat_pairs: int = 0
    #: (part, screw) pairs where the head would sit over the courtyard, by the predicate
    #: DRC's ``mounting-hole-clearance`` uses, and how far past the courtyard the heads
    #: reach between them. Both zero on a board with no mounting hole.
    mount_covered: int = 0
    mount_mm: float = 0.0
    #: (part, module) pairs where the part stands under the module's raised board, by the
    #: predicate DRC's ``under-module`` uses. Zero on a board with no module.
    under_module: int = 0
    #: (part, module) pairs where the part is in the way of the module's USB cable, by the
    #: predicate DRC's ``usb-socket-blocked`` uses.
    usb_blocked: int = 0
    #: The board the modules' USB cables cross to reach the edge each socket faces.
    plug_mm: float = 0.0
    #: Wires of parts off the board lying over another part, as ``flying_lead_routes`` draws
    #: them, counted per (wire, part) pair.
    wires_over: int = 0

    def total(self, weights: PlacementWeights) -> float:
        return (
            weights.hpwl * self.hpwl_mm
            + weights.alignment * self.alignment_mm
            + weights.lanes * self.lane_mm
            + weights.overlap_pair * self.overlap_pairs
            + weights.overlap_area * self.overlap_mm2
            + weights.collision * self.collisions
            + weights.off_board * self.off_board_pins
            + weights.dead_hole * self.dead_pins
            + weights.edge * self.edge_mm
            + weights.heat * self.heat_mm
            + weights.strip_conflict * self.strip_conflicts
            + weights.overhang_part * self.overhanging_parts
            + weights.overhang * self.overhang_mm
            + weights.entry_blocked * self.entry_blocked
            + weights.entry * self.entry_mm
            + weights.entry_faces_in * self.entry_facing_in
            # Last, so a board with no mounting hole sums exactly as it did: ``x + 0.0`` is
            # ``x``, and every term before these is added in the order it always was.
            + weights.mount_part * self.mount_covered
            + weights.mount * self.mount_mm
            # And after them, by the same argument, for a board with no module.
            + weights.under_module * self.under_module
            + weights.usb_blocked * self.usb_blocked
            + weights.plug * self.plug_mm
            + weights.wire_over * self.wires_over
        )

    def warning_count(self, rule: str) -> int:
        """How many of DRC's ``rule`` warnings this placement would draw, in this module's
        own units -- the field :data:`PHYSICAL_WARNING_RULES` pairs with the rule."""
        field_name = next(name for name, named in PHYSICAL_WARNING_RULES if named == rule)
        return int(getattr(self, field_name))

    @property
    def physical_warnings(self) -> int:
        """Everything DRC will WARN about in where the parts are, though the document is
        legal: a body past the edge, a part in a terminal's wire entry, a terminal on an
        edge facing away from it, a hot part too close to one that minds, a part under a
        screw head, one under a module's board and one in the way of its USB cable. What ``_pick_best`` ranks ahead of the
        routed cost -- see there for why -- and the list :data:`PHYSICAL_WARNING_RULES`
        names rule by rule."""
        return sum(self.warning_count(rule) for _, rule in PHYSICAL_WARNING_RULES)

    @property
    def is_legal(self) -> bool:
        """Whether this placement breaks no hard DRC rule.

        Overlaps, collisions and off-board pins are errors, not preferences; a placement
        with any of them is one the tool should not have proposed. Deliberately keyed on
        ``overlap_pairs`` rather than the area, so it agrees with DRC to the last ULP.

        ``dead_pins`` IS here, and for the reason the other three are: DRC calls a pin on
        a mounting bore or an edge-connector finger an error about physical impossibility
        rather than likely failure, so a placement holding one is not a placement this
        module should have proposed.

        ``strip_conflicts`` is deliberately NOT here, and the omission is the same
        distinction the whole project rests on: a stripboard whose pins cannot be
        separated is still a legal DOCUMENT -- nothing overlaps, every pin is in a real
        hole, and DRC says nothing about it. It is a board that cannot be finished, which
        is priced dearly in :meth:`total` and is what ``striproute`` reports, but "legal"
        here means "breaks no hard rule" and it would stop meaning that if this crept in.

        ``overhanging_parts`` is left out for the same reason: DRC reports a body past the
        edge as a warning, so a placement holding one breaks no hard rule. It is priced in
        :meth:`total` well above anything standing on the edge could save, which is what
        keeps the annealer from proposing one, and a part somebody locked there on purpose
        is not an illegal board.

        ``entry_blocked`` and ``entry_facing_in`` are left out by the same argument: DRC
        reports both as warnings.
        """
        return (
            self.overlap_pairs == 0
            and self.collisions == 0
            and self.off_board_pins == 0
            and self.dead_pins == 0
        )


#: Each of :class:`PlacementCost`'s warning counts, and the DRC rule it counts by that
#: rule's own predicate. ONE table because three things read it and must not disagree:
#: :attr:`PlacementCost.physical_warnings`, which ``_pick_best`` ranks ahead of the routed
#: cost; the tests holding every count to the findings DRC makes on the same board; and
#: ``boardfit``, which judges a smaller board by whether it draws a warning the roomy one
#: does not. A warning about WHERE a part is belongs here; one about the copper does not,
#: because the placer cannot see copper.
PHYSICAL_WARNING_RULES: tuple[tuple[str, str], ...] = (
    ("overhanging_parts", "component-overhangs-edge"),
    ("entry_blocked", "terminal-entry-blocked"),
    ("entry_facing_in", "terminal-entry-faces-in"),
    ("heat_pairs", "heat-proximity"),
    ("mount_covered", "mounting-hole-clearance"),
    ("under_module", "under-module"),
    ("usb_blocked", "usb-socket-blocked"),
)


@dataclass(frozen=True, slots=True)
class PlacementChange:
    """One component that ended up somewhere else."""

    component_id: ComponentId
    ref: str
    from_anchor: HoleCoord
    to_anchor: HoleCoord
    from_rotation: Rotation
    to_rotation: Rotation

    @property
    def rotated(self) -> bool:
        return self.from_rotation != self.to_rotation

    @property
    def moved(self) -> bool:
        return self.from_anchor != self.to_anchor


@dataclass(frozen=True, slots=True)
class RoutedPlacement:
    """The route a placement was judged by, and the exact document it was planned on.

    Carried out on the winning :class:`PlacementPlan` so a caller about to route that same
    document with the same options can take this instead of planning it again --
    ``boardfit.try_board`` did exactly that, for one route in eight of every board trial.
    The document is kept beside the plan because ``==`` on it is the only proof that the
    caller's document is this one: the planner is pure, so the same document and options
    give the same plan, and anything less than the same document gives no such promise.
    """

    document: PerfDocument
    plan: AutoroutePlan


@dataclass(frozen=True, slots=True)
class PlacementPlan:
    """A proposed placement, not a committed one.

    ``document`` is a preview built by applying ``component.moveMany`` exactly as the
    bus will, so DRC, LVS, the ratsnest and a dry-run autoroute can all be run against
    it to show the user what they are about to accept. Commit it or discard it; it is on
    no undo stack and it is invalidated by any edit to the document it was planned from.
    """

    document: PerfDocument
    changes: tuple[PlacementChange, ...]
    before: PlacementCost
    after: PlacementCost
    weights: PlacementWeights
    #: The seed of the restart that won, not the seed that was asked for. Passing it back
    #: as ``PlacementOptions.seed`` with ``restarts=1`` reproduces this plan exactly.
    seed: int | None
    iterations: int
    accepted: int
    movable: int
    locked: int
    label: str
    #: What this placement would cost to build, when the winner was chosen by planning
    #: each candidate: the autorouter's total on a pad-per-hole board, and the cuts and
    #: links ``striproute`` would need on a stripboard. None when the internal cost
    #: decided (no netlist, or scoring turned off).
    route_cost: float | None = None
    #: Connections the planner could not make on this placement. The first thing a
    #: candidate is judged on, because a board that cannot be finished is not a board.
    route_unrouted: int | None = None
    #: What the best arrangement that LOST would have cost to build. Kept for one reason:
    #: when the winner is the board the user already has, "placement unchanged" on its own
    #: reads as a tool that did not work. The two numbers beside each other say that it
    #: looked, and what it decided.
    route_runner_up: float | None = None
    #: The autorouter's plan ``route_cost`` came from, on a pad-per-hole board (the default
    #: options, the copper stripped); None wherever ``route_cost`` came from elsewhere.
    routed: RoutedPlacement | None = None

    def payload(self) -> MoveComponentsPayload:
        """The one command that commits this plan, as a single undo step."""
        return MoveComponentsPayload(
            placements=tuple(
                ComponentPlacement(
                    id=change.component_id,
                    anchor=change.to_anchor,
                    rotation=change.to_rotation,
                )
                for change in self.changes
            ),
            label=self.label,
        )

    @property
    def is_empty(self) -> bool:
        """Nothing to commit -- the placement is already at least as good as anything the
        annealer found. ``component.moveMany`` refuses an empty batch on purpose, so a
        caller must check this rather than dispatch and hope."""
        return not self.changes

    @property
    def improvement(self) -> float:
        """Cost removed. Positive means better; zero means nothing was found."""
        return self.before.total(self.weights) - self.after.total(self.weights)

    @property
    def wire_saved_mm(self) -> float:
        """Estimated wire length removed. The number worth putting in front of a user."""
        return self.before.hpwl_mm - self.after.hpwl_mm


def describe(plan: PlacementPlan) -> str:
    """One line for a status bar. Leads with the estimate, not the cost function."""
    if plan.is_empty:
        # WHY it is unchanged, when the comparison can say. Ten seconds of work reported as
        # "unchanged" is indistinguishable from a broken button; the same ten seconds
        # reported as "nothing found would be cheaper to build than what you have, 796
        # against 845" is an answer, and it is one somebody can disagree with by asking for
        # another arrangement.
        because = ""
        if plan.route_cost is not None and plan.route_runner_up is not None:
            because = (
                f" — nothing found would be cheaper to build than the board you have "
                f"({plan.route_cost:.0f} against {plan.route_runner_up:.0f})"
            )
        return (
            f"Placement unchanged ({_count(plan.movable, 'movable part', 'movable parts')}, "
            f"{plan.iterations} moves tried){because}"
        )
    turned = sum(1 for c in plan.changes if c.rotated)
    parts = [_count(len(plan.changes), "part", "parts") + " placed"]
    if turned:
        parts.append(f"{turned} turned")
    parts.append(_connection_length_change(plan.wire_saved_mm))
    if plan.before.overlap_pairs > 0 and plan.after.overlap_pairs == 0:
        parts.append(_count(plan.before.overlap_pairs, "overlap", "overlaps") + " cleared")
    if plan.before.overhanging_parts > 0 and plan.after.overhanging_parts == 0:
        parts.append(
            _count(plan.before.overhanging_parts, "part", "parts") + " brought back over the board"
        )
    if plan.before.entry_blocked > 0 and plan.after.entry_blocked == 0:
        parts.append(
            _count(plan.before.entry_blocked, "blocked wire entry", "blocked wire entries")
            + " cleared"
        )
    if plan.before.entry_facing_in > 0 and plan.after.entry_facing_in == 0:
        parts.append(
            _count(plan.before.entry_facing_in, "terminal", "terminals")
            + " turned to face their edge"
        )
    if plan.before.heat_pairs > 0 and plan.after.heat_pairs == 0:
        parts.append(_count(plan.before.heat_pairs, "hot pair", "hot pairs") + " moved apart")
    if plan.before.mount_covered > 0 and plan.after.mount_covered == 0:
        parts.append(
            _count(plan.before.mount_covered, "part", "parts")
            + " moved out from under a screw head"
        )
    if plan.before.under_module > 0 and plan.after.under_module == 0:
        parts.append(
            _count(plan.before.under_module, "part", "parts") + " moved out from under a module"
        )
    if plan.before.usb_blocked > 0 and plan.after.usb_blocked == 0:
        parts.append(
            _count(plan.before.usb_blocked, "part", "parts")
            + " moved out from in front of a USB socket"
        )
    if plan.route_cost is not None:
        parts.append(f"wiring cost {plan.route_cost:.0f}")
    return ", ".join(parts)


def _count(count: int, one: str, many: str) -> str:
    """``count`` and its noun said once: "1 connection", "3 connections". The engine has
    no language of its own, and "(s)" read like a form to fill in."""
    return f"{count} {one if count == 1 else many}"


def _connection_length_change(saved_mm: float) -> str:
    """The estimate, worded by its sign.

    It CAN come out longer. The winner is picked on what the board costs to BUILD --
    legality, then what is left unrouted, then physical warnings, then the router's own
    total (``_pick_best``) -- and straight-line length is only an estimate of that, so an
    arrangement cheaper to wire can have longer connections. This printed "~-64 mm less
    connection length" for exactly that, which says the opposite of what happened.
    """
    rounded = round(saved_mm)
    if rounded > 0:
        return f"~{rounded} mm less connection length"
    if rounded < 0:
        return f"~{-rounded} mm more connection length"
    return "about the same connection length"


# ---------------------------------------------------------------------------
# Static per-component data
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Box:
    """A bounding box in mm relative to the component's anchor hole -- a courtyard's, or
    (``_Part.rel_body``) the real body's."""

    min_x: float
    max_x: float
    min_y: float
    max_y: float


def _placed(
    poly: tuple[Point2, ...] | None, box: _Box, x: float, y: float
) -> tuple[Point2, ...]:
    """One courtyard in board mm, from whichever of the two forms the part carries.

    A part with no outline of its own is a rectangle, so its box is handed over as the
    four corners it is -- which keeps the exact test's other operand honest without
    storing a polygon for 53 of the 61 footprints that would only ever be their own box.
    """
    if poly is not None:
        return tuple(Point2(p.x + x, p.y + y) for p in poly)
    return (
        Point2(box.min_x + x, box.min_y + y),
        Point2(box.max_x + x, box.min_y + y),
        Point2(box.max_x + x, box.max_y + y),
        Point2(box.min_x + x, box.max_y + y),
    )


def _body_centre(box: _Box | None, anchor_x: float, anchor_y: float) -> tuple[float, float]:
    """Centre of a part's body in board mm, given its anchor.

    Falls back to the anchor for a footprint carrying no outline, which is the only
    position such a part has.
    """
    if box is None:
        return anchor_x, anchor_y
    return anchor_x + (box.min_x + box.max_x) / 2, anchor_y + (box.min_y + box.max_y) / 2


@dataclass(frozen=True, slots=True)
class _Part:
    """Everything about one component that does not change while annealing.

    The four rotations are precomputed. A move then costs no trigonometry at all: it is
    an index into ``pin_offsets`` plus an integer add, which is what makes an O(n)
    delta evaluation per move affordable in Python.
    """

    #: Where this component sits in ``doc.components``. Everything else in this module
    #: indexes by POSITION IN ``parts``, which differs whenever the document contains a
    #: component whose footprint the registry does not have -- conflating the two is the
    #: obvious way to move the wrong part.
    doc_index: int
    component_id: ComponentId
    ref: str
    movable: bool
    archetype: BodyArchetype | None
    #: Pin numbers, parallel to every entry of ``pin_offsets``.
    pin_numbers: tuple[str, ...]
    #: Pin offsets per rotation index (0..3), each a tuple of (d_col, d_row).
    pin_offsets: tuple[tuple[tuple[int, int], ...], ...]
    #: Courtyard box per rotation index, relative to the anchor in mm.
    rel_box: tuple[_Box | None, ...]
    #: The real BODY's box per rotation index, relative to the anchor in mm -- the one
    #: ``footprints.body_extent`` gives both renderers and DRC, not the courtyard, which is
    #: padded by half a pitch and would put every edge-row resistor over the edge.
    rel_body: tuple[_Box, ...]
    #: The box the board's edge is measured against per rotation index --
    #: ``footprints.edge_box``, which is ``rel_body`` but for a right-angle header's far side.
    rel_edge: tuple[_Box, ...]
    #: The wire-entry corridor per rotation index, relative to the anchor in mm, and the
    #: direction it faces -- ``footprints.entry_corridor`` turned as the body is turned.
    #: ``None`` at every index for a part with no wire entry, which is nearly all of them.
    rel_entry: tuple[_Box | None, ...]
    entry_dir: tuple[tuple[float, float] | None, ...]
    #: Courtyard OUTLINE per rotation index, relative to the anchor in mm -- and ``None``
    #: whenever the box above is already that outline exactly, which it is for 53 of the
    #: 61 generated footprints (a part turns only by a multiple of 90 degrees, so a
    #: rectangle never leaves the axes). Only the circular courtyards -- the electrolytics
    #: and the LEDs -- carry one, and only they ever need one: a box round a 24-gon is 29%
    #: more area, all of it in the corners. ``drc._courtyards_overlap`` takes the same two
    #: paths for the same reason, and the two are not allowed to disagree.
    rel_poly: tuple[tuple[Point2, ...] | None, ...]
    #: Legal anchor range per rotation index: (min_col, max_col, min_row, max_row).
    #: None when the part cannot fit on the board at that rotation at all.
    anchor_bounds: tuple[tuple[int, int, int, int] | None, ...]
    #: The part's top-left PIN offset per rotation index, which is the lane it starts on
    #: once the anchor is added. Not the anchor itself: an anchor is pin 1, which on a
    #: DIP turned 180 degrees is the bottom-right corner -- two DIPs lying in one row
    #: would then be counted as two lanes for no reason but their orientation.
    pin_min: tuple[tuple[int, int], ...]
    edge_seeking: bool
    heat_source: bool
    heat_sensitive: bool
    #: How tall the part stands, ``footprint.body_height``, and the face it is on: the two
    #: facts that decide whether it fits under a module's raised board, which it can only be
    #: on the module's own face.
    height: float
    side: BoardSide
    #: For a module, the tallest part that fits under its board (``footprints.raised_board``)
    #: and, per rotation index, the board and its header mouldings relative to the anchor in
    #: mm. ``None``, ``None`` at every index and no mouldings for every other part.
    headroom: float | None
    rel_raised: tuple[_Box | None, ...]
    #: For a module with a USB socket, how high its cable passes and the room it needs per
    #: rotation index (``footprints.plug_room``), and which way it goes out: none on a
    #: breadboard, whose own arrangement is by its rails and its gap.
    plug_clear: float | None
    rel_plug: tuple[_Box, ...]
    plug_dir: tuple[tuple[float, float], ...]
    rel_headers: tuple[tuple[_Box, ...], ...]
    #: Whether the body is round (``footprints.body_is_round``), for a body clearance.
    round_body: bool
    #: The box ``_Scorer.local`` skips a pair by, per rotation index: the courtyard box --
    #: ``rel_box`` itself -- unless the document asks for a body clearance, and then the box
    #: round the body and the pins grown by half the clearance and a hair. Not the courtyard
    #: then, because a pin header's courtyard IS its moulding: two of them closer than the
    #: clearance have courtyards that never meet. Generous by the hair, so a pair it lets
    #: past is asked in full and a pair it skips has every term exactly zero.
    rel_gate: tuple[_Box | None, ...]


def _rotation_index(rotation: Rotation) -> int:
    return (int(rotation) // 90) % 4


def upright_rotation(footprint: Footprint, board: Board, mirrored: bool = False) -> Rotation | None:
    """How a display is turned to be read, where it is read from the side the parts are on; None for
    any other part. On strips it lies as they let it: a digit upright has five pins in one of them."""
    if mirrored or (board_joins_holes(board) and not has_breadboard_pattern(board)):
        return None
    return READ_UPRIGHT.get(footprint.id)


def _upright(footprint: Footprint, board: Board, mirrored: bool) -> int | None:
    turn = upright_rotation(footprint, board, mirrored)
    return None if turn is None else _rotation_index(turn)


def _build_parts(doc: PerfDocument, lookup: FootprintLookup) -> list[_Part]:
    """One ``_Part`` per component with a known footprint, in document order.

    A component whose footprint id the registry does not have is skipped entirely, the
    same way connectivity, DRC and LVS skip it. Moving a part whose size and pins are
    unknown would be moving it blind.
    """
    board = doc.board
    parts: list[_Part] = []
    for index, component in enumerate(doc.components):
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue

        offsets: list[tuple[tuple[int, int], ...]] = []
        boxes: list[_Box | None] = []
        bodies: list[_Box] = []
        body = body_extent(footprint, board.pitch).box
        edge_boxes: list[_Box] = []
        edge_body = edge_box(footprint, board.pitch)
        corridor = entry_corridor(footprint, board.pitch)
        facing = wire_entry(footprint)
        entries: list[_Box | None] = []
        entry_dirs: list[tuple[float, float] | None] = []
        polys: list[tuple[Point2, ...] | None] = []
        gates: list[_Box | None] = []
        raised = raised_board(footprint, board.pitch)
        raised_boxes: list[_Box | None] = []
        plug = plug_room(footprint, board.pitch)
        headers: list[tuple[_Box, ...]] = []
        bounds: list[tuple[int, int, int, int] | None] = []
        pin_min: list[tuple[int, int]] = []
        for rotation in VALID_ROTATIONS:
            placed = tuple(
                (
                    int(transform_offset(p.d_col, p.d_row, rotation, component.mirrored)[0]),
                    int(transform_offset(p.d_col, p.d_row, rotation, component.mirrored)[1]),
                )
                for p in footprint.pins
            )
            offsets.append(placed)
            bodies.append(_Box(*turned_box(body, rotation, component.mirrored)))
            edge_boxes.append(_Box(*turned_box(edge_body, rotation, component.mirrored)))
            if corridor is not None and facing is not None:
                entries.append(_Box(*turned_box(corridor, rotation, component.mirrored)))
                entry_dirs.append(
                    transform_offset(facing[0], facing[1], rotation, component.mirrored)
                )
            else:
                entries.append(None)
                entry_dirs.append(None)
            if raised is not None:
                raised_boxes.append(_Box(*turned_box(raised.board, rotation, component.mirrored)))
                headers.append(
                    tuple(
                        _Box(*turned_box(header, rotation, component.mirrored))
                        for header in raised.headers
                    )
                )
            else:
                raised_boxes.append(None)
                headers.append(())

            if footprint.body_outline:
                outline = tuple(
                    Point2(*transform_offset(point.x, point.y, rotation, component.mirrored))
                    for point in footprint.body_outline
                )
                xs = [p.x for p in outline]
                ys = [p.y for p in outline]
                boxes.append(_Box(min(xs), max(xs), min(ys), max(ys)))
                polys.append(None if is_axis_aligned_box(outline) else outline)
                gates.append(
                    boxes[-1]
                    if doc.body_clearance_mm is None
                    else _gate(bodies[-1], placed, board.pitch, doc.body_clearance_mm)
                )
            else:
                boxes.append(None)
                polys.append(None)
                gates.append(None)

            if placed:
                min_dc = min(dc for dc, _ in placed)
                max_dc = max(dc for dc, _ in placed)
                min_dr = min(dr for _, dr in placed)
                max_dr = max(dr for _, dr in placed)
                lo_col, hi_col = -min_dc, board.cols - 1 - max_dc
                lo_row, hi_row = -min_dr, board.rows - 1 - max_dr
                fits = lo_col <= hi_col and lo_row <= hi_row
                bounds.append((lo_col, hi_col, lo_row, hi_row) if fits else None)
                pin_min.append((min_dc, min_dr))
            else:
                bounds.append((0, board.cols - 1, 0, board.rows - 1))
                pin_min.append((0, 0))

        upright = _upright(footprint, board, component.mirrored)
        if upright is not None and bounds[upright] is not None:
            # Read from one side: it stands upright, or as it stands already.
            ways = (upright, _rotation_index(component.rotation))
            bounds = [one if way in ways else None for way, one in enumerate(bounds)]

        archetype = footprint.body.archetype
        parts.append(
            _Part(
                doc_index=index,
                component_id=component.id,
                ref=component.ref,
                movable=not component.locked,
                archetype=archetype,
                pin_numbers=tuple(p.number for p in footprint.pins),
                pin_offsets=tuple(offsets),
                rel_box=tuple(boxes),
                rel_body=tuple(bodies),
                rel_edge=tuple(edge_boxes),
                rel_entry=tuple(entries),
                entry_dir=tuple(entry_dirs),
                rel_poly=tuple(polys),
                anchor_bounds=tuple(bounds),
                pin_min=tuple(pin_min),
                edge_seeking=archetype in EDGE_SEEKING_ARCHETYPES,
                heat_source=archetype in HEAT_SOURCE_ARCHETYPES,
                heat_sensitive=archetype in HEAT_SENSITIVE_ARCHETYPES,
                height=footprint.body_height,
                side=component.side,
                headroom=None if raised is None else raised.headroom,
                rel_raised=tuple(raised_boxes),
                plug_clear=None if plug is None else plug.clear,
                rel_plug=() if plug is None else tuple(
                    _Box(*turned_box(plug.box, rotation, component.mirrored))
                    for rotation in VALID_ROTATIONS
                ),
                plug_dir=() if plug is None or has_breadboard_pattern(board) else tuple(
                    transform_offset(0.0, 1.0 if plug.box[2] > body[2] else -1.0, rotation, component.mirrored)
                    for rotation in VALID_ROTATIONS
                ),
                rel_headers=tuple(headers),
                round_body=body_is_round(footprint),
                rel_gate=tuple(gates),
            )
        )
    return parts


#: How much past half the clearance a body-clearance gate reaches (``_Part.rel_gate``): a
#: hair, so float rounding in the gate can only ever let one more pair be asked.
_GATE_SLACK_MM = 1e-6


def _gate(
    body: _Box, pins: tuple[tuple[int, int], ...], pitch: float, clearance: float
) -> _Box:
    """The box round a body and its pins, grown by half ``clearance`` and the slack: two of
    them meet whenever the two parts could clash under ``geometry.bodies_clash``."""
    grow = clearance / 2 + _GATE_SLACK_MM
    xs = [body.min_x, body.max_x, *(dc * pitch for dc, _ in pins)]
    ys = [body.min_y, body.max_y, *(dr * pitch for _, dr in pins)]
    return _Box(min(xs) - grow, max(xs) + grow, min(ys) - grow, max(ys) + grow)


# ---------------------------------------------------------------------------
# The board's own copper
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Strips:
    """Everything about a stripboard the annealer needs, precomputed.

    ``None`` everywhere below on a pad-per-hole board, and that is the switch: no strip
    bookkeeping is kept, no strip term is scored, and the arithmetic of a placement run
    is exactly what it was before this existed.
    """

    #: Whether the strips run along rows. See ``stripboard.strip_axis``.
    horizontal: bool
    #: How many strips there are, and how many holes long each one is. Used only to
    #: ignore a pin that is off the board, which has no strip to be on.
    count: int
    length: int
    #: Per part POSITION (not document index), the net id of each of its pins, parallel
    #: to ``_Part.pin_numbers``. ``-1`` for a pin no net declares -- which is not the
    #: same as a pin in a net of its own: an undeclared pin is a gap in the schematic,
    #: and it is a party to no conflict, but it still stands in a hole and still blocks
    #: the drill. ``striproute._plan_cuts`` treats it identically. On a breadboard it IS
    #: a net of its own (:func:`_build_strips`), because nothing can part it from a clip.
    pin_nets: tuple[tuple[int, ...], ...]
    #: Positions along each strip whose copper has already been cut away, by strip index.
    #: Almost always empty -- placement comes before cutting -- but a board that has been
    #: worked on is a board whose strips are already broken in places, and two pins either
    #: side of an existing cut are not joined and need nothing done about them.
    cuts: dict[int, frozenset[int]]
    #: On a breadboard: every hole's (clip index, position along the clip), from
    #: ``breadboard.clip_of``. None on stripboard, whose strips are rows or columns.
    clips: dict[tuple[int, int], tuple[int, int]] | None = None
    #: On a breadboard: per RAIL clip index, the nets (by declaration index) whose pins
    #: belong in it -- ``breadboard.rail_takes``. A pin of any other net on a rail is
    #: counted with the conflicts, as ``breadroute`` reports it.
    rail_nets: dict[int, frozenset[int]] | None = None

    @property
    def separable(self) -> bool:
        """Whether two nets on one strip can be parted at all: by a cut on stripboard, by
        nothing on a breadboard."""
        return self.clips is None

    def strip_of(self, col: int, row: int) -> tuple[int, int] | None:
        """(strip index, position along it) for a hole, or None if it is off the board."""
        if self.clips is not None:
            return self.clips.get((col, row))
        index, position = (row, col) if self.horizontal else (col, row)
        if not (0 <= index < self.count and 0 <= position < self.length):
            return None
        return index, position


def _build_strips(
    doc: PerfDocument, parts: list[_Part], pin_nets: list[tuple[int, ...]]
) -> _Strips | None:
    """The strip facts for this document, or None if it has no strips.

    A breadboard's clips are its strips (``breadboard.py``): five holes up each half of a
    column, a long run down each rail, and nothing that can be cut. They are mapped hole by
    hole, which is what lets every count below take a breadboard unchanged.
    """
    board = doc.board
    if has_breadboard_pattern(board):
        index_of: dict[tuple[int, int], int] = {}
        clips: dict[tuple[int, int], tuple[int, int]] = {}
        rail_nets: dict[int, frozenset[int]] = {}
        for row in range(board.rows):
            rail = rail_of(board, row)
            for col in range(board.cols):
                clip = clip_of(board, HoleCoord(col, row))
                if clip is None:
                    continue
                index = index_of.setdefault(clip, len(index_of))
                clips[(col, row)] = (index, col if clip[1] == -1 else row)
                if rail is not None and index not in rail_nets:
                    rail_nets[index] = frozenset(
                        i for i, net in enumerate(doc.nets) if rail_takes(rail, net.net_class)
                    )
        # A pin no net declares is a party to a conflict here, unlike on stripboard: a clip
        # cannot be cut, so an unused lead in one with another lead is joined to it -- an
        # unused GPIO tied to a header's 5 V is a change to the circuit LVS cannot see,
        # because LVS asks only about declared nets. Each such pin is its own net, numbered
        # past the declared ones, which is ``breadroute._shorts``' rule over integers.
        unused = itertools.count(len(doc.nets))
        own_nets = [tuple(next(unused) if net < 0 else net for net in nets) for nets in pin_nets]
        return _Strips(
            horizontal=False,
            count=len(index_of),
            length=max(board.cols, board.rows),
            pin_nets=tuple(own_nets),
            cuts={},
            clips=clips,
            rail_nets=rail_nets,
        )
    if not is_stripboard(board):
        return None
    horizontal = strip_axis(board) == "horizontal"
    cuts: dict[int, set[int]] = {}
    for cut in doc.cuts:
        index, position = (
            (cut.at.row, cut.at.col) if horizontal else (cut.at.col, cut.at.row)
        )
        cuts.setdefault(index, set()).add(position)
    return _Strips(
        horizontal=horizontal,
        count=board.rows if horizontal else board.cols,
        length=board.cols if horizontal else board.rows,
        pin_nets=tuple(pin_nets),
        cuts={index: frozenset(positions) for index, positions in cuts.items()},
    )


def _conflicts_on_strip(
    entries: list[tuple[int, int]],
    cuts: frozenset[int],
    separable: bool = True,
    takes: frozenset[int] | None = None,
) -> int:
    """Pairs on one strip that no cut can separate, from its ``(position, net)`` pins.

    ``striproute._plan_cuts`` spelled out over integers instead of over a document, and
    it has to stay that way -- the optimiser and the planner disagreeing about which
    boards are wireable is worse than either of them being wrong alone:

    * pins are walked ALONG the strip and only CONSECUTIVE pairs are considered, because
      a cut between neighbours is the only cut that separates anything;
    * a pin whose net nobody declared is a party to no pair, but it does occupy a hole,
      so it is one less place the drill can go;
    * a pair with a cut already between them is on two segments -- the board does not
      join them and there is nothing to do;
    * and a pair with fewer than ``MIN_SEPARABLE_GAP`` holes between them is the conflict
      this counts. Two pins in ONE hole land here too, with a gap of zero, which is what
      they physically are: joined, in different nets, and not separable by drilling.

    On a breadboard (``separable`` False) no gap is enough, because nothing can be cut:
    every consecutive pair of declared pins in different nets is one, which is exactly what
    ``breadroute`` reports as ``cannot-separate``. And on a rail (``takes`` given) every
    pin of a net the rail is not for is one more -- ``breadroute``'s ``wrong-rail``.
    """
    conflicts = 0 if takes is None else sum(1 for _, net in entries if net not in takes)
    previous_position = -1
    previous_net = -1
    occupied_between = 0
    for position, net in sorted(entries):
        if position in cuts:
            continue  # A pin in a cut hole is joined to nothing; there is no pair here.
        if net < 0:
            if previous_net >= 0:
                occupied_between += 1
            continue
        if previous_net >= 0 and net != previous_net:
            # The room the drill actually has: how far apart the two pins are, less the
            # holes something else is already standing in. Measured the same way
            # ``cut_between`` measures it, so the same boards come out separable.
            gap = position - previous_position - occupied_between
            already_cut = bool(cuts) and any(
                at in cuts for at in range(previous_position + 1, position)
            )
            if not separable or (gap < MIN_SEPARABLE_GAP and not already_cut):
                conflicts += 1
        previous_position = position
        previous_net = net
        occupied_between = 0
    return conflicts


# ---------------------------------------------------------------------------
# Mutable annealing state
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _State:
    """Anchors and rotations, plus the two things that cannot be evaluated locally.

    ``hole_count``/``collisions``, ``lane_cols``/``lane_rows`` and
    ``strip_entries``/``strip_conflicts`` are maintained incrementally through
    :meth:`set_placement`, because all three are global questions -- whether a hole is
    shared, how many distinct lanes the whole board is spread over, and which pins end up
    NEXT to each other along a strip -- and recomputing any of them every iteration is a
    term that would dominate the run. Everything else is local, which is what
    :meth:`_Scorer.local` relies on.

    The strip half is the more easily got wrong of the two, because it is global in a
    second way: moving one part out from between two others changes whether THOSE two
    are neighbours. So the affected strips are rescored whole rather than adjusted,
    which is cheap -- a strip holds a handful of pins, not a boardful.
    """

    parts: list[_Part]
    col: list[int]
    row: list[int]
    rot: list[int]
    #: The board's own pitch, because the lane count below is reported in millimetres
    #: like every other term and a lane is one pitch wide.
    pitch: float = 2.54
    hole_count: dict[tuple[int, int], int] = field(default_factory=dict)
    collisions: int = 0
    #: How many parts start on each column and on each row. A COUNT per lane rather than
    #: a set, because the lane a part leaves stops existing only when the last part on it
    #: leaves -- which is the whole of the bookkeeping, and the obvious way to get it
    #: wrong.
    lane_cols: dict[int, int] = field(default_factory=dict)
    lane_rows: dict[int, int] = field(default_factory=dict)
    #: None on a pad-per-hole board, and then nothing below is touched at all.
    strips: _Strips | None = None
    #: Per strip index, one ``(position, net)`` entry per pin standing on it. A list
    #: rather than a dict keyed on position because two pins CAN share a hole -- that is
    #: a collision, priced elsewhere, and the bookkeeping still has to survive it.
    strip_entries: dict[int, list[tuple[int, int]]] = field(default_factory=dict)
    strip_conflict_of: dict[int, int] = field(default_factory=dict)
    strip_conflicts: int = 0
    #: Each part's pin holes as :meth:`pins` last worked them out, dropped by
    #: :meth:`set_placement` -- the only thing that moves a part. Asked for four times per
    #: moved part per move, and a million and a half times in one placement of a large board.
    pin_cache: dict[int, tuple[tuple[int, int], ...]] = field(default_factory=dict)

    def lane_mm(self) -> float:
        """Extra lanes the parts are spread over, in mm.

        The cheaper of counting rows and counting columns, which is exactly the choice
        :meth:`_Scorer.net_terms` makes for one net's pins: a board whose parts stand in
        four columns is as tidy as one whose parts lie in four rows, and demanding both
        would be asking for a layout no real board has. One lane costs nothing -- every
        part starting on the same line is as aligned as parts get.
        """
        return max(0, min(len(self.lane_cols), len(self.lane_rows)) - 1) * self.pitch

    def _lane_of(self, index: int) -> tuple[int, int]:
        d_col, d_row = self.parts[index].pin_min[self.rot[index]]
        return self.col[index] + d_col, self.row[index] + d_row

    def _leave_lanes(self, index: int) -> None:
        lane_col, lane_row = self._lane_of(index)
        for lanes, key in ((self.lane_cols, lane_col), (self.lane_rows, lane_row)):
            count = lanes[key]
            if count == 1:
                del lanes[key]
            else:
                lanes[key] = count - 1

    def _join_lanes(self, index: int) -> None:
        lane_col, lane_row = self._lane_of(index)
        self.lane_cols[lane_col] = self.lane_cols.get(lane_col, 0) + 1
        self.lane_rows[lane_row] = self.lane_rows.get(lane_row, 0) + 1

    def snapshot(self) -> tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]:
        return tuple(self.col), tuple(self.row), tuple(self.rot)

    def restore(
        self, snap: tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]
    ) -> None:
        for index in range(len(self.parts)):
            if (
                self.col[index] != snap[0][index]
                or self.row[index] != snap[1][index]
                or self.rot[index] != snap[2][index]
            ):
                self.set_placement(index, snap[0][index], snap[1][index], snap[2][index])

    def pins(self, index: int) -> tuple[tuple[int, int], ...]:
        cached = self.pin_cache.get(index)
        if cached is not None:
            return cached
        part = self.parts[index]
        c, r = self.col[index], self.row[index]
        holes = tuple((c + dc, r + dr) for dc, dr in part.pin_offsets[self.rot[index]])
        self.pin_cache[index] = holes
        return holes

    def set_placement(self, index: int, col: int, row: int, rot: int) -> None:
        """Move one part, keeping the shared-hole and strip bookkeeping exact."""
        for hole in self.pins(index):
            count = self.hole_count[hole]
            if count >= 2:
                self.collisions -= 1
            if count == 1:
                del self.hole_count[hole]
            else:
                self.hole_count[hole] = count - 1
        if self.strips is not None:
            self._leave_strips(index)
        self._leave_lanes(index)

        self.col[index] = col
        self.row[index] = row
        self.rot[index] = rot
        self.pin_cache.pop(index, None)

        self._join_lanes(index)

        for hole in self.pins(index):
            count = self.hole_count.get(hole, 0)
            if count >= 1:
                self.collisions += 1
            self.hole_count[hole] = count + 1
        if self.strips is not None:
            self._join_strips(index)

    # -- strip bookkeeping, only ever reached on a stripboard ---------------

    def _leave_strips(self, index: int) -> None:
        """Take one part's pins off the strips they are standing on."""
        strips = self.strips
        assert strips is not None
        touched: set[int] = set()
        for (col, row), net in zip(self.pins(index), strips.pin_nets[index], strict=True):
            on = strips.strip_of(col, row)
            if on is None:
                continue
            self.strip_entries[on[0]].remove((on[1], net))
            touched.add(on[0])
        for strip in touched:
            self._rescore_strip(strip)

    def _join_strips(self, index: int) -> None:
        """Put them back down where they now are."""
        strips = self.strips
        assert strips is not None
        touched: set[int] = set()
        for (col, row), net in zip(self.pins(index), strips.pin_nets[index], strict=True):
            on = strips.strip_of(col, row)
            if on is None:
                continue
            self.strip_entries.setdefault(on[0], []).append((on[1], net))
            touched.add(on[0])
        for strip in touched:
            self._rescore_strip(strip)

    def _rescore_strip(self, strip: int) -> None:
        strips = self.strips
        assert strips is not None
        was = self.strip_conflict_of.get(strip, 0)
        now = _conflicts_on_strip(
            self.strip_entries[strip],
            strips.cuts.get(strip, frozenset()),
            strips.separable,
            None if strips.rail_nets is None else strips.rail_nets.get(strip),
        )
        if now:
            self.strip_conflict_of[strip] = now
        else:
            self.strip_conflict_of.pop(strip, None)
        self.strip_conflicts += now - was


def _initial_state(
    doc: PerfDocument, parts: list[_Part], strips: _Strips | None = None
) -> _State:
    state = _State(
        parts=parts,
        col=[doc.components[p.doc_index].anchor.col for p in parts],
        row=[doc.components[p.doc_index].anchor.row for p in parts],
        rot=[_rotation_index(doc.components[p.doc_index].rotation) for p in parts],
        pitch=doc.board.pitch,
        strips=strips,
    )
    for position in range(len(parts)):
        for hole in state.pins(position):
            count = state.hole_count.get(hole, 0)
            if count >= 1:
                state.collisions += 1
            state.hole_count[hole] = count + 1
        state._join_lanes(position)
        if strips is not None:
            state._join_strips(position)
    return state


# ---------------------------------------------------------------------------
# Net topology
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _NetPins:
    """One schematic net reduced to (part position, pin index) pairs.

    Pins the netlist names but the board does not have are dropped here rather than
    carried as a special case: they cannot be placed, so they cannot contribute to
    placement cost. LVS is what reports them.
    """

    pins: tuple[tuple[int, int], ...]


def _build_nets(
    doc: PerfDocument, parts: list[_Part]
) -> tuple[list[_NetPins], list[tuple[int, ...]], list[tuple[int, ...]]]:
    """Nets as pin references, the reverse index from part position to its nets, and the
    net of every individual pin.

    The third one is what the strip terms need and the others cannot answer: they are
    keyed on the net, and the question on a stripboard is about a HOLE -- what is
    standing in it, and whether the thing next to it belongs to the same net.
    """
    by_ref: dict[str, int] = {}
    pin_index: dict[tuple[int, str], int] = {}
    for position, part in enumerate(parts):
        by_ref[part.ref] = position
        for number, pin_number in enumerate(part.pin_numbers):
            pin_index[(position, pin_number)] = number

    nets: list[_NetPins] = []
    touched: list[list[int]] = [[] for _ in parts]
    pin_nets: list[list[int]] = [[-1] * len(part.pin_numbers) for part in parts]
    for declared, net in enumerate(doc.nets):
        resolved: list[tuple[int, int]] = []
        for node in net.nodes:
            at = by_ref.get(node.component_ref)
            if at is None:
                continue
            pin_at = pin_index.get((at, node.pin))
            if pin_at is None:
                continue
            resolved.append((at, pin_at))
        for position, number in resolved:
            # Numbered by the DOCUMENT's net order rather than by the filtered list
            # below, and the difference matters on exactly one pin: one whose net reaches
            # nowhere else on the board. It constrains no placement, so it is dropped
            # from ``nets`` -- but it is still a declared net standing in a hole, and
            # ``striproute`` will still cut the strip between it and its neighbour. A
            # conflict the planner is going to report has to be a conflict here.
            pin_nets[position][number] = declared
        if len(resolved) < 2:
            # A net reaching one pin or none constrains nothing about placement.
            continue
        net_id = len(nets)
        nets.append(_NetPins(pins=tuple(resolved)))
        for position, _number in resolved:
            if net_id not in touched[position]:
                touched[position].append(net_id)

    return (
        nets,
        [tuple(entry) for entry in touched],
        [tuple(entry) for entry in pin_nets],
    )


# ---------------------------------------------------------------------------
# Cost
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Mount:
    """One screw, with where its head is worked out once rather than per move."""

    hole: MountingHole
    x: float
    y: float
    radius: float


#: Slack past a screw head's radius inside which :meth:`_Scorer.mount_terms` asks the
#: predicate at all. A box further than ``radius`` from the centre on one axis is further
#: than that from all of it, so the skip is exact; the millimetre is so that it stays exact
#: without leaning on the last bit of ``math.hypot``.
_MOUNT_SKIP_SLACK_MM = 1.0


#: How many pair answers one planning run keeps before it starts again from none. A bound
#: on memory, not a tuning knob: emptying the memo costs only recomputation, never a
#: different answer. 131 072 entries is about 34 MB, measured; atmega328-relay, the largest
#: example, met 332 000 distinct pairs over its four board trials, 83 000 a trial.
PAIR_MEMO_LIMIT = 1 << 17


#: One wire of a part off the board: the box of its straight run to the edge (min x, max x,
#: min y, max y), and the corners of the step aside before it, where it makes one.
type _LeadWire = tuple[tuple[float, float, float, float], tuple[Point2, ...]]

_ROOT_2 = math.sqrt(2.0)


@dataclass(slots=True)
class _Scorer:
    board_pitch: float
    board_cols: int
    board_rows: int
    #: The substrate's four outer edges, in the same millimetre frame the holes are in
    #: (hole 0 at 0.0). Half a pitch outside the outermost hole centres PLUS whatever
    #: printed border the board was cut with, per axis -- ``board_edge_margin_mm`` is the
    #: one answer to that and this asks it rather than assuming half a pitch, for the
    #: reason CLAUDE.md gives about ``board_size_mm`` against ``hole_span_mm``: a 5 x 7 cm
    #: board has ~2.1 mm at the sides and ~4.5 mm top and bottom, and a connector judged
    #: against the hole grid would be told it is at the edge while 4 mm of bare board
    #: stands between it and the outside.
    edge_min_x: float
    edge_max_x: float
    edge_min_y: float
    edge_max_y: float
    #: The same four edges as one value, for ``geometry.edge_overhangs_mm`` -- which DRC
    #: hands the identical value from the identical function.
    edges: SubstrateEdges
    #: Holes nothing can be soldered into, in this module's own (col, row) key. The same
    #: set ``drc.py`` reports a pin on as an error and ``router.py`` refuses to solder in
    #: -- ``geometry.unusable_holes`` is the one answer all three read.
    dead_holes: frozenset[tuple[int, int]]
    weights: PlacementWeights
    nets: list[_NetPins]
    nets_of: list[tuple[int, ...]]
    #: The board itself, for the one predicate that needs it whole
    #: (``geometry.mounting_head_covers_box``, which finds the screw from its address).
    board: Board
    #: None on a pad-per-hole board. Only the axis is read here; the conflict count is
    #: kept on the state, because it is not a local question.
    strips: _Strips | None = None
    #: The document's screw holes. Empty on a board without one, which is every golden
    #: fixture -- and then nothing below asks about a screw at all.
    mounts: tuple[_Mount, ...] = ()
    #: :meth:`pair_terms` answers already worked out, keyed on everything they depend on:
    #: the two parts and where and how each stands. The annealer asks about the same pair at
    #: the same two spots again and again as parts move away and back -- 45 % of the calls
    #: across the examples' board trials -- and the exact convex test under it is the most
    #: expensive arithmetic in the placer. Held by the scorer, so it lives exactly as long as
    #: one planning run and never outlives the document it was worked out on.
    _pair_memo: dict[tuple[int, int, int, int, int, int, int, int], tuple[int, float, float]] = (
        field(default_factory=dict, repr=False, compare=False)
    )
    #: The part list ``_pair_memo`` was filled from. Every state one scorer is handed shares
    #: it; a different one empties the memo rather than trusting indices into another list.
    _pair_memo_parts: list[_Part] | None = field(default=None, repr=False, compare=False)
    #: Where the modules are in the part list ``_raised_parts`` was (:meth:`_raised`): empty
    #: on nearly every board, and then ``local`` asks nothing about a module at all.
    _raised_positions: tuple[int, ...] = field(default=(), repr=False, compare=False)
    _raised_parts: list[_Part] | None = field(default=None, repr=False, compare=False)
    #: Where the parts off the board are in the same list, and where each one's wires run at
    #: the places it has stood (:meth:`_wires`).
    _wired_parts: list[_Part] | None = field(default=None, repr=False, compare=False)
    _wired_positions: tuple[int, ...] = field(default=(), repr=False, compare=False)
    _wire_memo: dict[tuple[int, int, int, int], tuple[_LeadWire, ...]] = (
        field(default_factory=dict, repr=False, compare=False)
    )
    #: The document's body clearance (``PerfDocument.body_clearance_mm``), or ``None`` for
    #: the courtyard rule. Read once, in :meth:`__post_init__`, to choose ``_pair_impl``.
    body_clearance: float | None = None
    #: :meth:`_pair_terms` or :meth:`_pair_terms_bodies`, chosen once per scorer, so the
    #: courtyard path is not asked which it is on every pair it works out.
    _pair_impl: Callable[[_State, int, int], tuple[int, float, float]] = field(
        init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        self._pair_impl = (
            self._pair_terms if self.body_clearance is None else self._pair_terms_bodies
        )

    # -- individual terms, each returning millimetres (or mm^2) -------------

    def net_terms(self, state: _State, net_id: int) -> tuple[float, float]:
        """(HPWL, alignment) for one net, in mm."""
        net = self.nets[net_id]
        cols: list[int] = []
        rows: list[int] = []
        for position, number in net.pins:
            part = state.parts[position]
            dc, dr = part.pin_offsets[state.rot[position]][number]
            cols.append(state.col[position] + dc)
            rows.append(state.row[position] + dr)
        hpwl = (max(cols) - min(cols) + max(rows) - min(rows)) * self.board_pitch
        if self.strips is None:
            # The cheaper of "one rail along a row" and "one rail along a column": a net
            # whose pins share a row needs one trace, and every extra distinct row is
            # another stub or another wire. PLAN.md Sec 6.2.
            spread = min(len(set(rows)), len(set(cols))) - 1
        else:
            # On stripboard there is no choice of axis: the copper runs the way it runs,
            # and pins sharing a strip are joined by the board with nothing soldered at
            # all. Pins sharing the OTHER axis are joined by nothing, so counting them as
            # aligned would price a free connection where a jumper has to go.
            if self.strips.clips is not None:
                # A breadboard joins what shares a CLIP, and nothing else: a net is as
                # spread out as the number of clips its pins stand in. A pin on no clip
                # (off the board, or where there is no hole) is an island of its own.
                on = [self.strips.clips.get(pin) for pin in zip(cols, rows, strict=True)]
                clips = {clip[0] for clip in on if clip is not None}
                spread = len(clips) + sum(clip is None for clip in on) - 1
            else:
                along = rows if self.strips.horizontal else cols
                spread = len(set(along)) - 1
        return hpwl, spread * self.board_pitch

    def part_terms(self, state: _State, position: int) -> tuple[int, int, float]:
        """(off-board pins, pins on a dead hole, bare board outside this part mm).

        The edge distance is measured from the part's COURTYARD to the nearest substrate
        edge, and both halves of that were wrong before.

        From the courtyard, because an anchor is pin 1: on a four-pin header turned 90
        degrees it is one END of the part, so the same connector reads as three holes
        further in or three holes further out depending on which way it happens to be
        facing. ``pair_terms`` already refuses to measure heat from an anchor for exactly
        this reason, and the two terms have no business disagreeing about where a part is.

        To the SUBSTRATE edge rather than to the outermost hole, because what a connector
        needs is that nothing stands between it and the outside of the board -- and on a
        board with a printed border there are millimetres of bare board out there that the
        hole grid cannot see.

        The number returned is therefore "how much board is outside this part", which is
        zero for a connector sitting on the edge where it belongs.
        """
        part = state.parts[position]
        off = 0
        dead = 0
        for col, row in state.pins(position):
            if not (0 <= col < self.board_cols and 0 <= row < self.board_rows):
                off += 1
            elif (col, row) in self.dead_holes:
                dead += 1
        if not part.edge_seeking:
            return off, dead, 0.0
        x = state.col[position] * self.board_pitch
        y = state.row[position] * self.board_pitch
        box = part.rel_box[state.rot[position]]
        if box is None:
            # No outline to measure from; the anchor hole is the only position it has.
            return off, dead, max(
                0.0,
                min(x - self.edge_min_x, self.edge_max_x - x,
                    y - self.edge_min_y, self.edge_max_y - y),
            )
        return off, dead, max(
            0.0,
            min(
                (x + box.min_x) - self.edge_min_x,
                self.edge_max_x - (x + box.max_x),
                (y + box.min_y) - self.edge_min_y,
                self.edge_max_y - (y + box.max_y),
            ),
        )

    def overhang_terms(self, state: _State, position: int) -> tuple[int, float]:
        """(hangs over? 0/1, mm past the edge) for one part's BODY.

        DRC's ``component-overhangs-edge`` spelled out: the body box ``footprints`` gives
        both renderers, turned with the part, against ``geometry.substrate_edges_mm``, and
        judged by ``geometry.hangs_over_edge``. A part with a pin off the grid is skipped,
        as DRC skips it -- ``off_board`` already prices that part, far more dearly, and
        counting its body too would score one fact twice.

        Both halves are zero inside the tolerance, which is what keeps a board with no
        part over the edge annealing bit for bit as it did before this term existed.
        """
        for col, row in state.pins(position):
            if not (0 <= col < self.board_cols and 0 <= row < self.board_rows):
                return 0, 0.0
        body = state.parts[position].rel_edge[state.rot[position]]
        x = state.col[position] * self.board_pitch
        y = state.row[position] * self.board_pitch
        worst = max(
            edge_overhangs_mm(
                x + body.min_x, x + body.max_x, y + body.min_y, y + body.max_y, self.edges
            )
        )
        if not hangs_over_edge(worst):
            return 0, 0.0
        return 1, worst

    def entry_run(self, state: _State, position: int) -> float:
        """How much board this part's wire has to cross to the edge its mouth faces, mm.

        Zero for a part with no wire entry, and ``geometry.entry_run_mm`` otherwise -- a
        preference only this module holds; see ``PlacementWeights.entry``.
        """
        rot = state.rot[position]
        corridor = state.parts[position].rel_entry[rot]
        direction = state.parts[position].entry_dir[rot]
        if corridor is None or direction is None:
            return 0.0
        x = state.col[position] * self.board_pitch
        y = state.row[position] * self.board_pitch
        return entry_run_mm(
            (x + corridor.min_x, x + corridor.max_x, y + corridor.min_y, y + corridor.max_y),
            direction,
            self.edges,
        )

    def plug_run(self, state: _State, position: int) -> float:
        """How much board this module's USB cable has to cross to the edge its socket faces, mm:
        :meth:`entry_run` for a plug, and zero for a part without a socket."""
        part, rot = state.parts[position], state.rot[position]
        if not part.plug_dir:
            return 0.0
        room = part.rel_plug[rot]
        x = state.col[position] * self.board_pitch
        y = state.row[position] * self.board_pitch
        return entry_run_mm(
            (x + room.min_x, x + room.max_x, y + room.min_y, y + room.max_y), part.plug_dir[rot], self.edges)

    def entry_inward(self, state: _State, position: int) -> int:
        """1 if this part is a terminal on an edge with its mouth facing away from it.

        DRC's ``terminal-entry-faces-in`` spelled out: the real body turned with the part,
        the direction its entry faces, ``geometry.on_edge_reach_mm`` as the reach -- through
        ``geometry.entry_faces_away``, which is the whole of the rule. A part with a pin off
        the grid is skipped, as DRC skips it: ``off_board`` prices that part, and counting it
        here too would score one fact twice -- and disagree with the checker.
        """
        direction = state.parts[position].entry_dir[state.rot[position]]
        if direction is None:
            return 0
        for col, row in state.pins(position):
            if not (0 <= col < self.board_cols and 0 <= row < self.board_rows):
                return 0
        body = state.parts[position].rel_body[state.rot[position]]
        x = state.col[position] * self.board_pitch
        y = state.row[position] * self.board_pitch
        box = (x + body.min_x, x + body.max_x, y + body.min_y, y + body.max_y)
        reach = on_edge_reach_mm(self.board_pitch)
        return 1 if entry_faces_away(box, direction, self.edges, reach) else 0

    def mount_terms(self, state: _State, position: int) -> tuple[int, float]:
        """(screw heads over this part's courtyard, mm they reach past its nearest point).

        DRC's ``mounting-hole-clearance`` spelled out: the courtyard's box, placed by adding
        the anchor to each relative edge -- which is bit for bit the box DRC builds from the
        placed outline, since adding one number is monotone -- asked of
        ``geometry.mounting_head_covers_box``, which is the whole of the rule. Not skipped for
        a pin off the grid, because DRC does not skip it: the two counts are held equal. A
        part with no outline has no courtyard to be under anything, for both.
        """
        if not self.mounts:
            return 0, 0.0
        box = state.parts[position].rel_box[state.rot[position]]
        if box is None:
            return 0, 0.0
        x = state.col[position] * self.board_pitch
        y = state.row[position] * self.board_pitch
        placed = (x + box.min_x, x + box.max_x, y + box.min_y, y + box.max_y)
        covered = 0
        reach = 0.0
        for mount in self.mounts:
            clear = mount.radius + _MOUNT_SKIP_SLACK_MM
            if (
                placed[0] - mount.x > clear
                or mount.x - placed[1] > clear
                or placed[2] - mount.y > clear
                or mount.y - placed[3] > clear
            ):
                continue
            if mounting_head_covers_box(mount.hole, placed, self.board):
                covered += 1
                reach += mounting_head_reach_mm(mount.hole, placed, self.board)
        return covered, reach

    def entry_pair(self, state: _State, a: int, b: int) -> int:
        """How many of the two stand in the other's wire entry: 0, 1 or 2.

        DRC's ``terminal-entry-blocked`` spelled out -- the corridor ``footprints`` gives,
        turned with the part, against the other's real BODY, by ``geometry.entry_blocked_by``
        -- counted per (terminal, obstacle) pair. A part with a pin off the grid is in nobody's
        way and has no mouth to block, as DRC skips it; ``off_board`` prices that part.
        Almost every pair on a board has no terminal in it, and those return before any
        arithmetic.
        """
        part_a, part_b = state.parts[a], state.parts[b]
        corridor_a = part_a.rel_entry[state.rot[a]]
        corridor_b = part_b.rel_entry[state.rot[b]]
        if corridor_a is None and corridor_b is None:
            return 0
        ax = state.col[a] * self.board_pitch
        ay = state.row[a] * self.board_pitch
        bx = state.col[b] * self.board_pitch
        by = state.row[b] * self.board_pitch
        count = 0
        if corridor_a is not None:
            body_b = part_b.rel_body[state.rot[b]]
            count += entry_blocked_by(
                (ax + corridor_a.min_x, ax + corridor_a.max_x, ay + corridor_a.min_y, ay + corridor_a.max_y),
                (bx + body_b.min_x, bx + body_b.max_x, by + body_b.min_y, by + body_b.max_y),
            )
        if corridor_b is not None:
            body_a = part_a.rel_body[state.rot[a]]
            count += entry_blocked_by(
                (bx + corridor_b.min_x, bx + corridor_b.max_x, by + corridor_b.min_y, by + corridor_b.max_y),
                (ax + body_a.min_x, ax + body_a.max_x, ay + body_a.min_y, ay + body_a.max_y),
            )
        # Asked last because it walks both parts' pins, and a pair nothing blocks -- nearly
        # every pair a terminal is in -- is zero either way.
        if count and not (self._on_grid(state, a) and self._on_grid(state, b)):
            return 0
        return count

    def under_pair(self, state: _State, a: int, b: int) -> int:
        """How many of the two stand under the other's raised board: 0 or 1, since a part
        tall enough to be a module never fits under one.

        DRC's ``under-module`` counted per (part, module) pair, by :meth:`_beneath`. A pair
        with no module in it -- every pair on most boards -- returns before any arithmetic.
        """
        if state.parts[a].headroom is None and state.parts[b].headroom is None:
            return 0
        return self._beneath(state, a, b, covered=True) + self._beneath(state, b, a, covered=True)

    def _beneath(self, state: _State, low: int, high: int, *, covered: bool) -> bool:
        """Whether ``low`` fits under ``high``'s raised board -- and, when ``covered``, whether
        the board is over it as well.

        DRC's two questions about a module spelled out: ``drc.fits_under``, which lets rule 1
        pass the pair, and ``under-module``, which names a part the board covers. The same
        boxes by the same arithmetic -- the anchor added to each edge of a box turned once, as
        ``drc.placed_body_box`` and ``drc.placed_raised_board`` build them -- asked of the same
        predicates in ``geometry``, so the two cannot disagree in the last place.
        """
        part_low, part_high = state.parts[low], state.parts[high]
        headroom = part_high.headroom
        if headroom is None or part_low.side != part_high.side:
            return False
        if part_low.height > headroom:
            return False  # The predicate's first answer, before any box is built.
        pitch = self.board_pitch
        lx = state.col[low] * pitch
        ly = state.row[low] * pitch
        hx = state.col[high] * pitch
        hy = state.row[high] * pitch
        rot = state.rot[high]
        body = part_low.rel_body[state.rot[low]]
        placed = (lx + body.min_x, lx + body.max_x, ly + body.min_y, ly + body.max_y)
        headers = (
            (hx + header.min_x, hx + header.max_x, hy + header.min_y, hy + header.max_y)
            for header in part_high.rel_headers[rot]
        )
        if not covered:
            return fits_under_raised_board(placed, part_low.height, headroom, headers)
        board = part_high.rel_raised[rot]
        assert board is not None  # A part with headroom is a module at every rotation.
        return stands_under_raised_board(
            placed,
            part_low.height,
            (hx + board.min_x, hx + board.max_x, hy + board.min_y, hy + board.max_y),
            headroom,
            headers,
        )

    def plug_pair(self, state: _State, a: int, b: int) -> int:
        """How many of the two are in the way of the other's USB cable: 0, 1 or 2.

        DRC's ``usb-socket-blocked`` counted per (part, module) pair, on the same boxes and by
        the same predicate; a part with a pin off the grid is in nobody's way, as DRC skips it.
        """
        count = self._in_the_way(state, a, b) + self._in_the_way(state, b, a)
        if count and not (self._on_grid(state, a) and self._on_grid(state, b)):
            return 0
        return count

    def _in_the_way(self, state: _State, low: int, high: int) -> bool:
        part, module = state.parts[low], state.parts[high]
        if module.plug_clear is None or part.height <= module.plug_clear:
            return False
        if part.side != module.side:
            return False
        pitch = self.board_pitch
        px, py = state.col[low] * pitch, state.row[low] * pitch
        mx, my = state.col[high] * pitch, state.row[high] * pitch
        room = module.rel_plug[state.rot[high]]
        body = part.rel_body[state.rot[low]]
        return entry_blocked_by(
            (mx + room.min_x, mx + room.max_x, my + room.min_y, my + room.max_y),
            (px + body.min_x, px + body.max_x, py + body.min_y, py + body.max_y),
        )

    def wires_pair(self, state: _State, a: int, b: int) -> int:
        """How many wires of one of the two, a part off the board, run over the other's body
        on their way to the edge."""
        return self._wires_over(state, a, b) + self._wires_over(state, b, a)

    def _wires_over(self, state: _State, wired: int, other: int) -> int:
        part, under = state.parts[wired], state.parts[other]
        if part.archetype != "flying-leads" or under.archetype in ("flying-leads", None):
            return 0
        if part.side != under.side:
            return 0
        body = under.rel_body[state.rot[other]]
        x, y = state.col[other] * self.board_pitch, state.row[other] * self.board_pitch
        x0, x1, y0, y1 = x + body.min_x, x + body.max_x, y + body.min_y, y + body.max_y
        count = 0
        for (wx0, wx1, wy0, wy1), aside in self._wires(state, wired):
            if (wx1 > x0 and x1 > wx0 and wy1 > y0 and y1 > wy0) or (
                aside and convex_polygons_overlap(
                    aside, (Point2(x0, y0), Point2(x1, y0), Point2(x1, y1), Point2(x0, y1)), 0.0
                )
            ):
                count += 1
        return count

    def _wires(self, state: _State, position: int) -> tuple[_LeadWire, ...]:
        """The board each wire of a part off the board covers, on the line
        ``geometry.flying_lead_routes`` gives it, a lane wide."""
        key = (position, state.rot[position], state.col[position], state.row[position])
        known = self._wire_memo.get(key)
        if known is not None:
            return known
        holes = [HoleCoord(col, row) for col, row in state.pins(position)]
        edges, pitch, half = self.edges, self.board_pitch, FLYING_LEAD_LANE_MM / 2
        d_col, d_row = EDGE_DIRECTIONS[flying_lead_side(holes, self.board)]
        boxes = []
        for hole in holes:
            ahead = sum(
                1
                for other in holes
                if other.col * d_row == hole.col * d_row
                and other.row * d_col == hole.row * d_col
                and (other.col - hole.col) * d_col + (other.row - hole.row) * d_row > 0
            )
            lane = ahead * FLYING_LEAD_LANE_MM
            from_x, from_y = hole.col * pitch, hole.row * pitch
            x, y = from_x + (d_col - d_row) * lane, from_y + (d_row + d_col) * lane
            aside: tuple[Point2, ...] = ()
            if lane:
                # At 45 degrees, so the band's corners are this far off its line both ways.
                off_x, off_y = (y - from_y) / lane * half / _ROOT_2, (from_x - x) / lane * half / _ROOT_2
                aside = (
                    Point2(from_x + off_x, from_y + off_y), Point2(x + off_x, y + off_y),
                    Point2(x - off_x, y - off_y), Point2(from_x - off_x, from_y - off_y),
                )
            if d_col:
                end = edges.max_x if d_col > 0 else edges.min_x
                boxes.append(((min(x, end), max(x, end), y - half, y + half), aside))
            else:
                end = edges.max_y if d_row > 0 else edges.min_y
                boxes.append(((x - half, x + half, min(y, end), max(y, end)), aside))
        if len(self._wire_memo) >= PAIR_MEMO_LIMIT:
            self._wire_memo.clear()
        known = self._wire_memo[key] = tuple(boxes)
        return known

    def _wired(self, parts: list[_Part]) -> tuple[int, ...]:
        """The positions of the parts off the board, worked out once per part list."""
        if parts is not self._wired_parts:
            self._wired_parts = parts
            self._wire_memo.clear()
            self._wired_positions = tuple(
                position for position, part in enumerate(parts) if part.archetype == "flying-leads"
            )
        return self._wired_positions

    def _on_grid(self, state: _State, position: int) -> bool:
        return all(
            0 <= col < self.board_cols and 0 <= row < self.board_rows
            for col, row in state.pins(position)
        )

    def pair_terms(self, state: _State, a: int, b: int) -> tuple[int, float, float]:
        """(overlapping? 0/1, courtyard overlap mm^2, heat proximity mm) for one pair.

        The 0/1 is ``drc._courtyards_overlap`` spelled out, both of its paths, because
        this module and DRC are not allowed to disagree about whether two parts are in
        each other's way: the boxes first, with strict inequality on all four sides so
        that parts packed until their courtyards meet are correct rather than one ULP
        inside an error; then, only when a circular courtyard is involved, the exact
        convex test. A rectangle clipping the corner of an electrolytic is the case that
        separates the two, and scoring it as an overlap DRC will not confirm means the
        annealer moves parts apart to satisfy nobody.

        The AREA stays the boxes' intersection: it is the annealer's gradient, not a
        verdict, and it is charged only for a pair the verdict above says overlaps -- so
        it never prices a square millimetre of overlap that does not exist.

        Answered from ``_pair_memo`` when this pair has stood exactly here before, which is
        the same answer: it is worked out from the key and from parts that do not change.
        """
        if state.parts is not self._pair_memo_parts:
            self._pair_memo.clear()
            self._pair_memo_parts = state.parts
        key = (a, b, state.rot[a], state.col[a], state.row[a], state.rot[b], state.col[b], state.row[b])
        known = self._pair_memo.get(key)
        if known is not None:
            return known
        if len(self._pair_memo) >= PAIR_MEMO_LIMIT:
            self._pair_memo.clear()
        known = self._pair_memo[key] = self._pair_impl(state, a, b)
        return known

    def _pair_terms(self, state: _State, a: int, b: int) -> tuple[int, float, float]:
        """:meth:`pair_terms`, worked out.

        Face-blind on purpose, where rule 1 is not: two courtyards that overlap on two faces
        nearly always put one part's joints under the other's body, which DRC names as
        ``copper-under-body``, so keeping them apart is the cheaper truth.

        Strict to the last digit, where rule 1 lets two bodies that only touch be
        (``geometry.TOUCHING_MM``): a pair the rounding puts a hair into each other costs the
        search a hole, and is never a finding. Given rule 1's slack it laid 11 of the 14 examples
        out differently, no better on the whole, and worse on a breadboard: led-heart's longest
        jumper from a rail went from 3 columns to 46.
        """
        part_a, part_b = state.parts[a], state.parts[b]
        box_a = part_a.rel_box[state.rot[a]]
        box_b = part_b.rel_box[state.rot[b]]
        ax = state.col[a] * self.board_pitch
        ay = state.row[a] * self.board_pitch
        bx = state.col[b] * self.board_pitch
        by = state.row[b] * self.board_pitch

        touching = 0
        overlap = 0.0
        if box_a is not None and box_b is not None:
            dx = min(box_a.max_x + ax, box_b.max_x + bx) - max(box_a.min_x + ax, box_b.min_x + bx)
            dy = min(box_a.max_y + ay, box_b.max_y + by) - max(box_a.min_y + ay, box_b.min_y + by)
            if dx > 0 and dy > 0:
                poly_a = part_a.rel_poly[state.rot[a]]
                poly_b = part_b.rel_poly[state.rot[b]]
                if poly_a is None and poly_b is None:
                    inside = True  # Both boxes ARE their courtyards; the answer is exact.
                else:
                    inside = convex_polygons_overlap(
                        _placed(poly_a, box_a, ax, ay), _placed(poly_b, box_b, bx, by), 0.0
                    )
                if inside and (part_a.headroom is not None or part_b.headroom is not None):
                    # In the air over the other, not in its way: rule 1 lets the pair go by
                    # the same predicate (``drc.fits_under``), and ``under_pair`` prices a
                    # part the board covers instead.
                    inside = not (
                        self._beneath(state, a, b, covered=False)
                        or self._beneath(state, b, a, covered=False)
                    )
                if inside:
                    touching = 1
                    overlap = dx * dy

        heat = 0.0
        distance = self._heat_distance(state, a, b)
        if distance is not None:
            heat = max(0.0, HEAT_CLEARANCE_MM - distance)
        return touching, overlap, heat

    def _pair_terms_bodies(self, state: _State, a: int, b: int) -> tuple[int, float, float]:
        """:meth:`pair_terms` on a document with a body clearance.

        The verdict is ``geometry.bodies_clash`` -- DRC rule 1's on such a document
        (``drc._check_body_clearance``) -- asked of the pairs whose gates
        (``_Part.rel_gate``) meet, with a part that fits under a module let go exactly as
        in :meth:`_pair_terms`; the area, the annealer's gradient, is the gates' overlap,
        charged only for a pair the verdict names. Heat is the courtyards', as DRC's is.
        Kept apart from :meth:`_pair_terms` so the courtyard rule is not asked one question
        more on every board that does not set a clearance.
        """
        part_a, part_b = state.parts[a], state.parts[b]
        gate_a = part_a.rel_gate[state.rot[a]]
        gate_b = part_b.rel_gate[state.rot[b]]
        touching = 0
        overlap = 0.0
        if gate_a is not None and gate_b is not None:
            ax = state.col[a] * self.board_pitch
            ay = state.row[a] * self.board_pitch
            bx = state.col[b] * self.board_pitch
            by = state.row[b] * self.board_pitch
            dx = min(gate_a.max_x + ax, gate_b.max_x + bx) - max(gate_a.min_x + ax, gate_b.min_x + bx)
            dy = min(gate_a.max_y + ay, gate_b.max_y + by) - max(gate_a.min_y + ay, gate_b.min_y + by)
            if dx > 0 and dy > 0 and self._bodies_clash(state, a, b):
                fits = (part_a.headroom is not None or part_b.headroom is not None) and (
                    self._beneath(state, a, b, covered=False)
                    or self._beneath(state, b, a, covered=False)
                )
                if not fits:
                    touching = 1
                    overlap = dx * dy

        heat = 0.0
        distance = self._heat_distance(state, a, b)
        if distance is not None:
            heat = max(0.0, HEAT_CLEARANCE_MM - distance)
        return touching, overlap, heat

    def _bodies_clash(self, state: _State, a: int, b: int) -> bool:
        """``geometry.bodies_clash`` for two placed parts, on the boxes and pins DRC builds:
        the anchor added to each edge of a body turned once (``drc.placed_body_box``), and
        each pin's hole times the pitch (``geometry.hole_to_mm``)."""
        part_a, part_b = state.parts[a], state.parts[b]
        pitch = self.board_pitch
        clearance = self.body_clearance
        assert clearance is not None  # Only _pair_terms_bodies asks, and only with one.
        ax = state.col[a] * pitch
        ay = state.row[a] * pitch
        bx = state.col[b] * pitch
        by = state.row[b] * pitch
        body_a = part_a.rel_body[state.rot[a]]
        body_b = part_b.rel_body[state.rot[b]]
        return bodies_clash(
            (ax + body_a.min_x, ax + body_a.max_x, ay + body_a.min_y, ay + body_a.max_y),
            part_a.round_body,
            ((col * pitch, row * pitch) for col, row in state.pins(a)),
            (bx + body_b.min_x, bx + body_b.max_x, by + body_b.min_y, by + body_b.max_y),
            part_b.round_body,
            ((col * pitch, row * pitch) for col, row in state.pins(b)),
            clearance,
        )

    def _heat_distance(self, state: _State, a: int, b: int) -> float | None:
        """Body-centre distance of a (source, sensitive) pair, mm, or None for any other.

        Between the BODIES, not the anchors. An anchor is pin 1, which on a TO-220 is at
        one end of a 10 mm tab and on a DIP is a corner -- measuring from it puts the heat
        source millimetres from where it physically is, in a direction that depends on the
        rotation. Two parts with courtyards are measured by ``geometry.box_centre_distance_mm``
        on their placed boxes, which is DRC's own arithmetic, so a board the annealer scores
        as clear is one DRC agrees is clear to the last place. A part with no outline, which
        DRC skips, falls back to its anchor -- still a gradient for the annealer, never a
        count (:meth:`heat_pair`).
        """
        part_a, part_b = state.parts[a], state.parts[b]
        hot = (part_a.heat_source and part_b.heat_sensitive) or (
            part_b.heat_source and part_a.heat_sensitive
        )
        if not hot:
            return None
        box_a = part_a.rel_box[state.rot[a]]
        box_b = part_b.rel_box[state.rot[b]]
        ax = state.col[a] * self.board_pitch
        ay = state.row[a] * self.board_pitch
        bx = state.col[b] * self.board_pitch
        by = state.row[b] * self.board_pitch
        if box_a is not None and box_b is not None:
            return box_centre_distance_mm(
                (ax + box_a.min_x, ax + box_a.max_x, ay + box_a.min_y, ay + box_a.max_y),
                (bx + box_b.min_x, bx + box_b.max_x, by + box_b.min_y, by + box_b.max_y),
            )
        acx, acy = _body_centre(box_a, ax, ay)
        bcx, bcy = _body_centre(box_b, bx, by)
        return math.hypot(acx - bcx, acy - bcy)

    def heat_pair(self, state: _State, a: int, b: int) -> int:
        """1 if DRC's ``heat-proximity`` names this pair: a source and a part that minds,
        both with a courtyard (DRC measures nothing else), closer than the clearance."""
        parts = state.parts
        if parts[a].rel_box[state.rot[a]] is None or parts[b].rel_box[state.rot[b]] is None:
            return 0
        distance = self._heat_distance(state, a, b)
        return 1 if distance is not None and distance < HEAT_CLEARANCE_MM else 0

    # -- full and local evaluation -----------------------------------------

    def full(self, state: _State) -> PlacementCost:
        hpwl = alignment = 0.0
        for net_id in range(len(self.nets)):
            net_hpwl, net_align = self.net_terms(state, net_id)
            hpwl += net_hpwl
            alignment += net_align

        off_board = 0
        dead_pins = 0
        edge = 0.0
        overhanging = 0
        overhang = 0.0
        entry_run = plug_run = 0.0
        facing_in = 0
        mount_covered = 0
        mount_reach = 0.0
        for position in range(len(state.parts)):
            part_off, part_dead, part_edge = self.part_terms(state, position)
            off_board += part_off
            dead_pins += part_dead
            edge += part_edge
            part_over, part_overhang = self.overhang_terms(state, position)
            overhanging += part_over
            overhang += part_overhang
            entry_run += self.entry_run(state, position)
            plug_run += self.plug_run(state, position)
            facing_in += self.entry_inward(state, position)
            covered, reach = self.mount_terms(state, position)
            mount_covered += covered
            mount_reach += reach

        pairs = 0
        blocked = 0
        heat_pairs = 0
        under = 0
        plugs = 0
        wires = 0
        self._wired(state.parts)
        overlap = heat = 0.0
        for a in range(len(state.parts)):
            for b in range(a + 1, len(state.parts)):
                touching, pair_overlap, pair_heat = self.pair_terms(state, a, b)
                pairs += touching
                overlap += pair_overlap
                heat += pair_heat
                blocked += self.entry_pair(state, a, b)
                under += self.under_pair(state, a, b)
                plugs += self.plug_pair(state, a, b)
                wires += self.wires_pair(state, a, b)
                if pair_heat:
                    heat_pairs += self.heat_pair(state, a, b)

        return PlacementCost(
            hpwl_mm=hpwl,
            alignment_mm=alignment,
            lane_mm=state.lane_mm(),
            overlap_pairs=pairs,
            overlap_mm2=overlap,
            collisions=state.collisions,
            off_board_pins=off_board,
            dead_pins=dead_pins,
            edge_mm=edge,
            heat_mm=heat,
            strip_conflicts=state.strip_conflicts,
            overhanging_parts=overhanging,
            overhang_mm=overhang,
            entry_blocked=blocked,
            entry_mm=entry_run,
            entry_facing_in=facing_in,
            heat_pairs=heat_pairs,
            mount_covered=mount_covered,
            mount_mm=mount_reach,
            under_module=under,
            usb_blocked=plugs,
            plug_mm=plug_run,
            wires_over=wires,
        )

    def local(self, state: _State, positions: tuple[int, ...]) -> float:
        """Every LOCAL cost term involving ``positions``, weighted.

        Correctness rests on two things: every term not involving one of these parts is
        unaffected by moving them, and no term is counted twice when two parts move at
        once (the ``a in moved`` guard below). Collisions and strip conflicts are tracked
        on the state instead, because they are the terms that are not local --
        :func:`_global_delta` is how a move's effect on them reaches the annealer.
        """
        moved = set(positions)
        weights = self.weights
        total = 0.0

        seen_nets: set[int] = set()
        for position in positions:
            for net_id in self.nets_of[position]:
                if net_id in seen_nets:
                    continue
                seen_nets.add(net_id)
                net_hpwl, net_align = self.net_terms(state, net_id)
                total += weights.hpwl * net_hpwl + weights.alignment * net_align

        for position in positions:
            off, dead, edge = self.part_terms(state, position)
            total += (
                weights.off_board * off + weights.dead_hole * dead + weights.edge * edge
            )
            over, overhang = self.overhang_terms(state, position)
            if over:
                # Added only when there is something to add, rather than as a weighted
                # zero: ``x + 0.0`` is exact, but keeping the sum's shape untouched on
                # every board without an overhang is what the goldens were measured on.
                total += weights.overhang_part * over + weights.overhang * overhang
            run = self.entry_run(state, position)
            if run:
                # The same care: only a terminal has a run, and a board without one sums
                # exactly as it did.
                total += weights.entry * run
            if self.entry_inward(state, position):
                total += weights.entry_faces_in
            plug = self.plug_run(state, position)
            if plug:
                total += weights.plug * plug
            covered, reach = self.mount_terms(state, position)
            if covered:
                # Only a part under a head has anything to add, and a board without a
                # mounting hole never gets here -- its sum is the one it always was.
                total += weights.mount_part * covered + weights.mount * reach

        # Most pairs on a board are nowhere near each other, and for those every pair term
        # is EXACTLY zero -- no courtyard overlap, no heat pair, no wire entry -- so they
        # are not asked. Skipping a zero is exact: ``total + 0.0`` is ``total``, which is
        # what keeps every golden placement where it was. The box test below is the one
        # ``pair_terms`` makes, written as comparisons (``min(p, q) - max(r, s) > 0`` is
        # ``min(p, q) > max(r, s)``), and anything it lets through is asked in full.
        # Measured on atmega328-relay: three million pair evaluations per placement, and
        # the placement a fifth faster without them.
        parts = state.parts
        pitch = self.board_pitch
        count = len(parts)
        for a in positions:
            part_a = parts[a]
            rot_a = state.rot[a]
            box_a = part_a.rel_gate[rot_a]
            a_entry = part_a.rel_entry[rot_a] is not None
            a_source = part_a.heat_source
            a_sensitive = part_a.heat_sensitive
            if box_a is not None:
                ax = state.col[a] * pitch
                ay = state.row[a] * pitch
                a_x0, a_x1 = box_a.min_x + ax, box_a.max_x + ax
                a_y0, a_y1 = box_a.min_y + ay, box_a.max_y + ay
            for b in range(count):
                if b == a or (b in moved and b < a):
                    continue  # The pair (a, b) with both moved is counted once, at min(a, b).
                part_b = parts[b]
                rot_b = state.rot[b]
                ask = (a_source and part_b.heat_sensitive) or (part_b.heat_source and a_sensitive)
                if not ask and box_a is not None:
                    box_b = part_b.rel_gate[rot_b]
                    if box_b is not None:
                        bx = state.col[b] * pitch
                        by = state.row[b] * pitch
                        ask = (
                            a_x1 > box_b.min_x + bx
                            and box_b.max_x + bx > a_x0
                            and a_y1 > box_b.min_y + by
                            and box_b.max_y + by > a_y0
                        )
                if ask:
                    touching, overlap, heat = self.pair_terms(state, a, b)
                    total += (
                        weights.overlap_pair * touching
                        + weights.overlap_area * overlap
                        + weights.heat * heat
                    )
                if a_entry or part_b.rel_entry[rot_b] is not None:
                    blocked = self.entry_pair(state, a, b)
                    if blocked:
                        total += weights.entry_blocked * blocked

        # A module's term, asked only on a board that has one, and outside the loop above
        # so that every other board pays nothing per pair for the question -- asked inside
        # it, atmega328-relay's anneal took about 3% longer, best of three. A part pairs with
        # every module, a module with every part, and two moved parts are counted once, at
        # the smaller position, exactly as above.
        raised = self._raised_positions if parts is self._raised_parts else self._raised(parts)
        if raised:
            for a in positions:
                for b in range(count) if parts[a].headroom is not None else raised:
                    if b == a or (b in moved and b < a):
                        continue
                    under = self.under_pair(state, a, b)
                    if under:
                        total += weights.under_module * under
                    plugs = self.plug_pair(state, a, b)
                    if plugs:
                        total += weights.usb_blocked * plugs

        # And the wires of the parts off the board, by the same argument.
        wired: tuple[int, ...] = ()
        if weights.wire_over:
            wired = self._wired_positions if parts is self._wired_parts else self._wired(parts)
        if wired:
            for a in positions:
                for b in range(count) if parts[a].archetype == "flying-leads" else wired:
                    if b == a or (b in moved and b < a):
                        continue
                    wires = self.wires_pair(state, a, b)
                    if wires:
                        total += weights.wire_over * wires

        return total

    def _raised(self, parts: list[_Part]) -> tuple[int, ...]:
        """The positions of the modules in ``parts``, worked out once per part list."""
        if parts is not self._raised_parts:
            self._raised_parts = parts
            self._raised_positions = tuple(
                position for position, part in enumerate(parts) if part.headroom is not None
            )
        return self._raised_positions


def _dead_hole_keys(doc: PerfDocument) -> frozenset[tuple[int, int]]:
    """``geometry.unusable_holes`` in this module's own (col, row) key.

    Translated once per run rather than per hole, for the reason ``router._key`` exists:
    the inner loops here ask about a hole a great many times and ``hole_key``'s string is
    the encoding for things that cross a module boundary, not for a hot set.
    """
    return frozenset(
        (int(col), int(row))
        for col, _, row in (key.partition(",") for key in unusable_holes(doc))
    )


def _make_scorer(
    board: Board,
    weights: PlacementWeights,
    nets: list[_NetPins],
    nets_of: list[tuple[int, ...]],
    strips: _Strips | None,
    dead_holes: frozenset[tuple[int, int]] = frozenset(),
    mounts: Sequence[MountingHole] = (),
    body_clearance: float | None = None,
) -> _Scorer:
    """The one place a board becomes a cost function.

    A function rather than four more keyword arguments at every call site: the substrate
    edges are derived from the board and nothing else, and two callers deriving them
    separately is how the annealer and a test end up measuring different boards.
    """
    edges = substrate_edges_mm(board)
    return _Scorer(
        board_pitch=board.pitch,
        board_cols=board.cols,
        board_rows=board.rows,
        edge_min_x=edges.min_x,
        edge_max_x=edges.max_x,
        edge_min_y=edges.min_y,
        edge_max_y=edges.max_y,
        edges=edges,
        dead_holes=dead_holes,
        weights=weights,
        nets=nets,
        nets_of=nets_of,
        board=board,
        strips=strips,
        mounts=tuple(
            _Mount(
                hole=mount,
                x=mounting_hole_centre_mm(mount, board).x,
                y=mounting_hole_centre_mm(mount, board).y,
                radius=mount.head_diameter / 2,
            )
            for mount in mounts
        ),
        body_clearance=body_clearance,
    )


def _global_counts(state: _State) -> tuple[int, int, float]:
    """The three terms :meth:`_Scorer.local` cannot see, before a move is made.

    Collisions and strip conflicts are global because they are questions about what ELSE
    is in a hole or next along a strip. Lanes are global in a third way: moving the last
    part off a row deletes a lane that every other part was sharing the cost of, so no
    neighbourhood of the moved part contains the answer.
    """
    return state.collisions, state.strip_conflicts, state.lane_mm()


def _global_delta(
    state: _State, before: tuple[int, int, float], weights: PlacementWeights
) -> float:
    """What a move did to them, weighted, to be added to the local delta.

    Written as weight-times-difference rather than as a difference of weighted totals so
    that a board with no strips adds an exact ``0.0`` and anneals bit for bit as it did
    before that term existed. The distinction is not pedantic: the annealer compares a
    delta against ``exp(-delta/T)`` and a rounding difference in the last place is enough
    to flip an acceptance, which would move every golden placement for no reason at all.
    The lane term follows the same rule, so ``lanes=0`` is exactly the old arithmetic.
    """
    return (
        weights.collision * (state.collisions - before[0])
        + weights.strip_conflict * (state.strip_conflicts - before[1])
        + weights.lanes * (state.lane_mm() - before[2])
    )


# ---------------------------------------------------------------------------
# Moves
# ---------------------------------------------------------------------------


def _in_bounds(part: _Part, rot: int, col: int, row: int) -> bool:
    bounds = part.anchor_bounds[rot]
    if bounds is None:
        return False
    lo_col, hi_col, lo_row, hi_row = bounds
    return lo_col <= col <= hi_col and lo_row <= row <= hi_row


def _propose(
    rng: random.Random,
    state: _State,
    movable: list[int],
    radius: int,
    options: PlacementOptions,
) -> tuple[tuple[int, ...], tuple[tuple[int, int, int], ...]] | None:
    """One candidate move, or None if the drawn move is not legal.

    Returns the positions it touches and their proposed (col, row, rot). Illegality is
    reported rather than retried so that an impossible board cannot spin forever: a
    rejected proposal simply costs one of the iteration budget.
    """
    kinds = ["translate"]
    if options.allow_rotation:
        kinds.append("rotate")
    if options.allow_swap and len(movable) >= 2:
        kinds.append("swap")
    # Translation carries the search; the other two are escapes from local minima, so
    # they get a minority of the budget between them.
    weightings = {"translate": 6, "rotate": 2, "swap": 2}
    kind = rng.choices(kinds, weights=[weightings[k] for k in kinds], k=1)[0]

    if kind == "swap":
        a, b = rng.sample(movable, 2)
        part_a, part_b = state.parts[a], state.parts[b]
        col_a, row_a, rot_a = state.col[a], state.row[a], state.rot[a]
        col_b, row_b, rot_b = state.col[b], state.row[b], state.rot[b]
        if not _in_bounds(part_a, rot_a, col_b, row_b):
            return None
        if not _in_bounds(part_b, rot_b, col_a, row_a):
            return None
        return (a, b), ((col_b, row_b, rot_a), (col_a, row_a, rot_b))

    position = rng.choice(movable)
    part = state.parts[position]

    # Turned IN PLACE, and it was worth trying the other way before believing it. A part
    # turned on the spot sweeps a different rectangle -- a DIP-14 turned 90 degrees is 5
    # holes wide instead of 14 -- so on a packed board it lands in its neighbour, is
    # scored on an overlap that a hole or two of slack would have avoided, and the
    # orientation is never seen again with the translation that makes it fit. Letting a
    # rotation nudge the anchor is the obvious fix and it MEASURED WORSE: summed mean
    # routed cost over seven fixtures and four seeds went 254.1 -> 261.0 at half the
    # rotations nudging, 260.0 at a quarter, 262.6 at 0.15, with ne555 losing most of it
    # (152.2 -> 161.9, and 3 insulated wires becoming 4.8). Translation already carries
    # the search; a rotation that needs a translation to pay off is reachable as two
    # accepted moves, and coupling them mostly perturbs the sequence that finds the rest.
    if kind == "rotate":
        turned = rng.choice((1, 2, 3))
        rot = (state.rot[position] + turned) % 4
        col, row = state.col[position], state.row[position]
        if turned == 2 and part.plug_dir:
            # A half turn of a module is onto its own holes. About its first pin it swings the
            # whole length of the board, so the one move that brings its USB socket to the
            # other end was next to never on the board at all.
            before, after = part.pin_offsets[state.rot[position]], part.pin_offsets[rot]
            col += min(c for c, _ in before) - min(c for c, _ in after)
            row += min(r for _, r in before) - min(r for _, r in after)
        if not _in_bounds(part, rot, col, row):
            return None
        return (position,), ((col, row, rot),)

    col = state.col[position] + rng.randint(-radius, radius)
    row = state.row[position] + rng.randint(-radius, radius)
    rot = state.rot[position]
    if (col, row) == (state.col[position], state.row[position]):
        return None
    if not _in_bounds(part, rot, col, row):
        return None
    return (position,), ((col, row, rot),)


# ---------------------------------------------------------------------------
# A first arrangement: from the netlist, not from the alphabet
# ---------------------------------------------------------------------------
#
# WHY A CONSTRUCTIVE PLACER SITS IN FRONT OF THE ANNEALER.
#
# Annealing improves an arrangement; it does not invent one. Every restart used to begin
# from the placement the document already had, so the search only ever sampled basins
# around wherever the parts happened to be -- and on four of this project's own example
# boards, forty thousand moves across four restarts found nothing at all to change,
# because the run heated the layout up past the hand-made one it started from and never
# climbed back. A schematic-first document is the other half of the same problem: the
# parts arrive in a grid ordered by REFERENCE, which is to say in an order that has
# nothing to do with the circuit, and the annealer spends its whole budget undoing that.
#
# So the netlist gets to say where the parts go first, and the annealer refines it:
#
#   * parts are ORDERED by connectivity -- the best-connected part first, then whichever
#     unplaced part is most tied to the ones already placed. Parts that talk to each other
#     come out next to each other in the sequence, which is most of what placement is;
#   * connectors go on the EDGE, before anything else has a chance to take the room;
#   * everything else is packed into LANES -- rows of parts with a hole of board between
#     them and a clear row between lanes. That is what a hand-built board looks like, and
#     it is what the lane term in the cost function is asking for.
#
# It is deterministic (every tie broken by reference), pure, and cheap enough to run on
# every restart. And it is worth having on its own: it is what the schematic panel places
# a design with, and what suggest_boards tries a circuit against to work out which stock
# board it needs.


#: Nets that join everything to everything, and therefore say nothing about which parts
#: want to be neighbours.
#:
#: The same call ``schematic.py`` makes when it draws ground and power as rail glyphs
#: rather than wires, for the same reason and with the same consequence if it is not made:
#: a GND net touching eleven parts makes all eleven mutually adjacent, the ordering below
#: degenerates to "everything is connected to everything", and the arrangement is back to
#: being alphabetical. Kept to nets that actually reach three or more parts, so a
#: two-part +5V is still a real bond between those two parts.
ARRANGEMENT_RAIL_CLASSES: frozenset[str] = frozenset({"ground", "power"})
ARRANGEMENT_RAIL_MIN_NODES = 3

#: Holes of bare board left between two parts in a lane, and between one lane and the next.
#:
#: One, not zero, and not for looks. A courtyard is padded by half a pitch on every side,
#: so two parts in touching hole cells have courtyards that meet EXACTLY -- and the
#: overlap predicate this module shares with DRC compares floats, where "exactly" is
#: whichever side of zero the last bit lands on. The module docstring says the same thing
#: about the annealer landing one ULP inside a DRC error. A hole of board also happens to
#: be where a solder trace goes.
ARRANGEMENT_GAP = 1


@dataclass(frozen=True, slots=True)
class ArrangedPart:
    """One part, and where a first arrangement would put it."""

    id: ComponentId
    ref: str
    anchor: HoleCoord
    rotation: Rotation


@dataclass(frozen=True, slots=True)
class Arrangement:
    """Where a whole design would go on a board, by footprint and netlist alone.

    Carries no document: it describes parts that may be on the board already (the
    annealer's seed) or may only be in the design (the schematic panel's placement), and
    those are two different commands over two different lists.
    """

    placements: tuple[ArrangedPart, ...]
    #: References that did not fit, or whose footprint the registry does not have.
    unplaced: tuple[str, ...]
    #: Hole cells the arrangement covers, out of the whole grid. What
    #: :func:`suggest_boards` reads to tell a board that fits from one that fits with
    #: nowhere left to run a wire.
    cells_used: int
    cells_total: int

    @property
    def fits(self) -> bool:
        return not self.unplaced

    @property
    def fill(self) -> float:
        return self.cells_used / self.cells_total if self.cells_total else 0.0


@dataclass(frozen=True, slots=True)
class _Shape:
    """The hole cells one part covers at one rotation, relative to its anchor."""

    lo_col: int
    hi_col: int
    lo_row: int
    hi_row: int

    @property
    def cols(self) -> int:
        return self.hi_col - self.lo_col + 1

    @property
    def rows(self) -> int:
        return self.hi_row - self.lo_row + 1


@dataclass(frozen=True, slots=True)
class ArrangeRequest:
    """One part for :func:`arrange` to find a place for.

    ``mirrored`` is not decoration. A part mounted on the SOLDER side has its pins
    reflected, so the same footprint covers different holes -- and an arrangement that
    ignored it laid a mirrored DIP-8 down with its pins a column off the board and put
    another one on top of its neighbour. A part that is only in the design has not been
    put on a face yet, which is why it defaults to False rather than being asked for.
    """

    id: ComponentId
    ref: str
    footprint_id: str
    mirrored: bool = False


@dataclass(frozen=True, slots=True)
class _Item:
    component_id: ComponentId
    ref: str
    shapes: tuple[_Shape, ...]
    edge_seeking: bool
    #: Which way the part's wire entry faces at each rotation index, or ``None`` at every
    #: index for a part without one. See :func:`_edge_rotation`.
    entry: tuple[tuple[float, float] | None, ...] = (None, None, None, None)
    #: The rotation index a display is read at (:func:`_upright`).
    upright: int | None = None


def _cell_span(low_mm: float, high_mm: float, pitch: float) -> tuple[int, int]:
    """The hole cells a millimetre span covers, as (first, last).

    A hole's cell is the pitch square centred on it -- exactly the tile ``view3d`` glyphs
    both faces of the board out of -- so two parts whose cells do not meet have courtyards
    that at worst touch, and the overlap predicate needs a strict overlap to object.
    Rounding is outward at both ends on purpose: a cell claimed and not needed costs a
    hole of slack, and a cell needed and not claimed is a DRC error.
    """
    return math.floor(low_mm / pitch + 0.5), math.ceil(high_mm / pitch - 0.5)


def _shapes_of(
    footprint: Footprint, pitch: float, mirrored: bool = False
) -> tuple[_Shape, ...]:
    """The four rotations of one footprint, as hole-cell boxes around its anchor.

    The union of the pins and the courtyard, because neither contains the other in
    general: a courtyard is the pins padded by half a pitch for most parts, and wider than
    them for a TO-220's tab or a potentiometer's body.
    """
    shapes: list[_Shape] = []
    for rotation in VALID_ROTATIONS:
        placed = [
            transform_offset(p.d_col, p.d_row, rotation, mirrored) for p in footprint.pins
        ]
        if placed:
            lo_col = min(int(dc) for dc, _ in placed)
            hi_col = max(int(dc) for dc, _ in placed)
            lo_row = min(int(dr) for _, dr in placed)
            hi_row = max(int(dr) for _, dr in placed)
        else:
            lo_col = hi_col = lo_row = hi_row = 0
        if footprint.body_outline:
            corners = [
                transform_offset(point.x, point.y, rotation, mirrored)
                for point in footprint.body_outline
            ]
            xs = [x for x, _ in corners]
            ys = [y for _, y in corners]
            box_lo_col, box_hi_col = _cell_span(min(xs), max(xs), pitch)
            box_lo_row, box_hi_row = _cell_span(min(ys), max(ys), pitch)
            lo_col, hi_col = min(lo_col, box_lo_col), max(hi_col, box_hi_col)
            lo_row, hi_row = min(lo_row, box_lo_row), max(hi_row, box_hi_row)
        shapes.append(_Shape(lo_col, hi_col, lo_row, hi_row))
    return tuple(shapes)


def _lying_rotation(shapes: tuple[_Shape, ...]) -> int:
    """The rotation that makes a part as FLAT as it goes.

    Lanes are rows, so a part standing on end is a part that makes its whole lane as tall
    as itself. Ties go to the lowest rotation index, which is the one the user would have
    got by dropping the part on the board unturned.
    """
    return min(range(4), key=lambda r: (shapes[r].rows, shapes[r].cols, r))


def _standing_rotation(shapes: tuple[_Shape, ...]) -> int:
    """The rotation that makes a part as NARROW as it goes -- for a side edge.

    A connector on the left or right edge wants its pins running down the edge, not into
    the board: every pin is then the same one hole from the outside, which is what makes
    the thing pluggable, and it takes one column of board instead of four.
    """
    return min(range(4), key=lambda r: (shapes[r].cols, shapes[r].rows, r))


def _adjacency(nets: Sequence[Net], refs: frozenset[str]) -> dict[str, dict[str, int]]:
    """How many nets join each pair of parts, rails excluded."""
    bonds: dict[str, dict[str, int]] = {ref: {} for ref in refs}
    for net in nets:
        members = sorted({node.component_ref for node in net.nodes} & refs)
        if len(members) < 2:
            continue
        if (
            net.net_class in ARRANGEMENT_RAIL_CLASSES
            and len(members) >= ARRANGEMENT_RAIL_MIN_NODES
        ):
            continue
        for index, one in enumerate(members):
            for other in members[index + 1 :]:
                bonds[one][other] = bonds[one].get(other, 0) + 1
                bonds[other][one] = bonds[other].get(one, 0) + 1
    return bonds


def _connectivity_order(refs: Sequence[str], bonds: dict[str, dict[str, int]]) -> list[str]:
    """Parts in the order a person would place them: the busiest first, then its
    neighbours, then theirs.

    Greedy rather than a graph partition, because the annealer is what refines this and a
    better ordering would buy a fraction of what one more restart does. Every tie is
    broken by reference, so the sequence is the same on every machine -- which everything
    downstream of this, goldens included, depends on.
    """
    degree = {ref: sum(bonds.get(ref, {}).values()) for ref in refs}
    remaining = set(refs)
    order: list[str] = []
    placed: set[str] = set()
    while remaining:
        if not order:
            pick = min(remaining, key=lambda ref: (-degree[ref], ref))
        else:
            pick = min(
                remaining,
                key=lambda ref: (
                    -sum(w for other, w in bonds.get(ref, {}).items() if other in placed),
                    -degree[ref],
                    ref,
                ),
            )
        order.append(pick)
        placed.add(pick)
        remaining.discard(pick)
    return order


class _Floor:
    """Which hole cells are spoken for, and whether a part will fit somewhere.

    A set of cells rather than a bitmap: the biggest stock board is 78 x 118 and a design
    covers a fraction of it, so the set stays smaller than the board and the test is a
    handful of lookups.
    """

    def __init__(
        self,
        cols: int,
        rows: int,
        reserved: frozenset[tuple[int, int]] = frozenset(),
        gap: int = ARRANGEMENT_GAP,
    ) -> None:
        self.cols = cols
        self.rows = rows
        self.taken: set[tuple[int, int]] = set(reserved)
        self.gap = gap

    def fits(self, shape: _Shape, col: int, row: int) -> bool:
        """Whether the part's cells are on the board and free, with a hole to spare.

        The free test is grown by :data:`ARRANGEMENT_GAP` in every direction and the
        on-board test is not: a part may sit flush against the edge of the board, and must
        not sit flush against another part.
        """
        if col < 0 or row < 0 or col + shape.cols > self.cols or row + shape.rows > self.rows:
            return False
        for c in range(col - self.gap, col + shape.cols + self.gap):
            for r in range(row - self.gap, row + shape.rows + self.gap):
                if (c, r) in self.taken:
                    return False
        return True

    def occupy(self, shape: _Shape, col: int, row: int) -> None:
        for c in range(col, col + shape.cols):
            for r in range(row, row + shape.rows):
                self.taken.add((c, r))


def arrange(
    board: Board,
    entries: Sequence[ArrangeRequest],
    nets: Sequence[Net],
    lookup: FootprintLookup,
    reserved: frozenset[tuple[int, int]] = frozenset(),
) -> Arrangement:
    """A first placement of ``entries`` on ``board``.

    ``reserved`` is hole cells something else already stands in: the locked components,
    when the annealer seeds a restart with this, or everything already placed, when a
    design is being moved onto a board. A part whose footprint the registry does not have,
    or that will not fit, comes back in ``unplaced`` rather than being dropped silently --
    the caller has to be able to say so.
    """
    pitch = board.pitch
    items: dict[str, _Item] = {}
    unplaced: list[str] = []
    for request in entries:
        footprint = lookup(request.footprint_id)
        if footprint is None:
            unplaced.append(request.ref)
            continue
        facing = wire_entry(footprint)
        items[request.ref] = _Item(
            component_id=request.id,
            ref=request.ref,
            shapes=_shapes_of(footprint, pitch, request.mirrored),
            edge_seeking=footprint.body.archetype in EDGE_SEEKING_ARCHETYPES,
            entry=tuple(
                None
                if facing is None
                else transform_offset(facing[0], facing[1], rotation, request.mirrored)
                for rotation in VALID_ROTATIONS
            ),
            upright=_upright(footprint, board, request.mirrored),
        )

    bonds = _adjacency(nets, frozenset(items))
    order = _connectivity_order(sorted(items), bonds)
    if has_breadboard_pattern(board):
        return _arrange_on_breadboard(
            board, entries, items, order, bonds, nets, lookup, reserved, unplaced
        )
    floor = _Floor(board.cols, board.rows, reserved)
    placements: list[ArrangedPart] = []

    # Connectors first, before the rest of the design has a chance to take the edge. They
    # alternate sides rather than queueing along one, because the common board has power
    # in at one end and signal out at the other -- and because a connectivity ordering
    # puts the two ends of a signal chain at opposite ends of the sequence anyway. Which
    # edge a given connector ends up on is the annealer's to change; all of them on ONE
    # edge is a hole the annealer would have to dig itself out of.
    leftovers: list[str] = []
    for index, ref in enumerate([ref for ref in order if items[ref].edge_seeking]):
        item = items[ref]
        sides = ("left", "right") if index % 2 == 0 else ("right", "left")
        spot = _place_on_an_edge(floor, item, (*sides, "top", "bottom"))
        if spot is None:
            leftovers.append(ref)
            continue
        rotation, col, row = spot
        floor.occupy(item.shapes[rotation], col, row)
        placements.append(_arranged(item, rotation, col, row))

    # Then everything else, packed into lanes.
    lane_top = 0
    lane_height = 0
    cursor = 0
    for ref in [r for r in order if not items[r].edge_seeking] + leftovers:
        item = items[ref]
        rotation = _lying_rotation(item.shapes)
        if item.upright is not None and item.shapes[item.upright].cols <= board.cols and item.shapes[item.upright].rows <= board.rows:
            rotation = item.upright
        shape = item.shapes[rotation]
        while True:
            if lane_top + shape.rows > board.rows:
                unplaced.append(ref)
                break
            if cursor + shape.cols <= board.cols and floor.fits(shape, cursor, lane_top):
                floor.occupy(shape, cursor, lane_top)
                placements.append(_arranged(item, rotation, cursor, lane_top))
                cursor += shape.cols + ARRANGEMENT_GAP
                lane_height = max(lane_height, shape.rows)
                break
            cursor += 1
            if cursor + shape.cols > board.cols:
                # A new lane, one clear row below the tallest thing in this one. A lane
                # that never took a part still has to advance, or this loops forever.
                lane_top += (lane_height or shape.rows) + ARRANGEMENT_GAP
                lane_height = 0
                cursor = 0

    return Arrangement(
        placements=tuple(sorted(placements, key=lambda p: p.ref)),
        unplaced=tuple(sorted(unplaced)),
        cells_used=len(floor.taken) - len(reserved),
        cells_total=board.cols * board.rows,
    )


#: What a pin sharing a clip with a pin of its own net is worth against distance, in
#: holes of Manhattan distance to the parts it is wired to. A shared clip is a connection
#: made by putting the part in, with no jumper -- how a breadboard is built -- so it is
#: worth more than standing a column or two closer.
BREADBOARD_SHARED_CLIP_HOLES = 12

#: Holes kept clear between two parts' cells on a breadboard: none. The lanes keep one
#: because they pack coarse boxes on a board where every hole is a pad; on a breadboard the
#: clips already keep parts apart electrically, and cells that only meet are courtyards
#: that only touch. With one, atmega328-relay's arrangement ran out of room for seven of
#: its twenty-four parts on an 830 board; with none it places all of them.
BREADBOARD_GAP = 0

#: The most pins one clip is given by the arrangement. A clip is five holes, and a net that
#: goes on from it needs one of them free for its jumper.
BREADBOARD_PINS_PER_CLIP = 4


@dataclass(frozen=True, slots=True)
class _Spot:
    """One place a part's pins can go on an empty breadboard."""

    rotation: int
    col: int  # the anchor's
    row: int
    #: Each pin's clip and its net (None for a pin no net reaches), in pin order.
    clips: tuple[tuple[tuple[int, int], str | None], ...]
    centre: tuple[float, float]


def _arrange_on_breadboard(
    board: Board,
    entries: Sequence[ArrangeRequest],
    items: dict[str, _Item],
    order: Sequence[str],
    bonds: dict[str, dict[str, int]],
    nets: Sequence[Net],
    lookup: FootprintLookup,
    reserved: frozenset[tuple[int, int]],
    unplaced: list[str],
) -> Arrangement:
    """A breadboard laid out the way one is built, not packed in lanes.

    The lanes never worked here: the rails, the strips beside them with no hole and the
    groove cut every lane, the reserved holes made the groove a wall no chip could straddle,
    and on an 830 board the arrangement placed none of nano-relay's fourteen parts. Every
    part was crowded in and left to the annealer, which found the few places a relay fits
    on some seeds and not on others. Here every pin goes in a hole that is not on a rail;
    two pins share a clip only when they are on one net, so a chip straddles the groove and
    a two-leg part lies across columns or puts a leg in the clip of the pin it is wired to,
    the way somebody pushing parts into a breadboard would; and a body may stand over the
    groove, which has no hole but is not in the way of one.

    The parts with the FEWEST places they fit go first -- a relay, a module, a wide chip --
    because the rest fit almost anywhere and would otherwise take the few places those
    have. Each goes where it is nearest the parts it is wired to, counting a pin in a clip
    of its own net as a connection already made (``BREADBOARD_SHARED_CLIP_HOLES``); a part
    wired to nothing placed yet takes the first place from the top left. Deterministic:
    every tie goes to the earlier place in one fixed scan.
    """
    holeless = _holeless_cells(board)
    floor = _Floor(board.cols, board.rows, frozenset(reserved - holeless), BREADBOARD_GAP)
    net_of: dict[tuple[str, str], str] = {}
    for declared in nets:
        for node in declared.nodes:
            net_of[(node.component_ref, node.pin)] = declared.id
    # A clip something already on the board has a lead in is that thing's: the cells say
    # where it stands, not which net its leads are on, so it is not shared.
    owner: dict[tuple[int, int], str | None] = {}
    count: dict[tuple[int, int], int] = {}
    for col, row in reserved - holeless:
        clip = clip_of(board, HoleCoord(col, row))
        if clip is not None:
            owner[clip] = "#taken"
            count[clip] = BREADBOARD_PINS_PER_CLIP

    requests = {request.ref: request for request in entries}
    spots: dict[str, list[_Spot]] = {}
    for ref in order:
        request = requests[ref]
        footprint = lookup(request.footprint_id)
        assert footprint is not None  # an unknown footprint is in ``unplaced`` already
        spots[ref] = _breadboard_spots(board, items[ref], footprint, request, net_of)
    sequence = sorted(order, key=lambda ref: (len(spots[ref]), order.index(ref)))

    placements: list[ArrangedPart] = []
    centres: dict[str, tuple[float, float]] = {}
    for ref in sequence:
        item = items[ref]
        best: tuple[float, int] | None = None
        chosen: _Spot | None = None
        neighbours = [(other, weight) for other, weight in bonds[ref].items() if other in centres]
        for index, spot in enumerate(spots[ref]):
            shape = item.shapes[spot.rotation]
            box_col, box_row = spot.col + shape.lo_col, spot.row + shape.lo_row
            if not floor.fits(shape, box_col, box_row):
                continue
            shared = 0
            legal = True
            for clip, net in spot.clips:
                held = owner.get(clip)
                if held is None:
                    continue
                if net is None or held != net or count.get(clip, 0) >= BREADBOARD_PINS_PER_CLIP:
                    legal = False
                    break
                shared += 1
            if not legal:
                continue
            distance = sum(
                weight * (abs(spot.centre[0] - centres[other][0]) + abs(spot.centre[1] - centres[other][1]))
                for other, weight in neighbours
            )
            score = (distance - BREADBOARD_SHARED_CLIP_HOLES * shared, index)
            if best is None or score < best:
                best, chosen = score, spot
            if not neighbours and chosen is not None:
                break  # wired to nothing placed yet: the first place will do
        if chosen is None:
            unplaced.append(ref)
            continue
        shape = item.shapes[chosen.rotation]
        floor.occupy(shape, chosen.col + shape.lo_col, chosen.row + shape.lo_row)
        for clip, net in chosen.clips:
            owner[clip] = net if net is not None else f"#no-net:{ref}"
            count[clip] = count.get(clip, 0) + 1
        centres[ref] = chosen.centre
        placements.append(
            ArrangedPart(
                id=item.component_id,
                ref=ref,
                anchor=HoleCoord(col=chosen.col, row=chosen.row),
                rotation=VALID_ROTATIONS[chosen.rotation],
            )
        )

    return Arrangement(
        placements=tuple(sorted(placements, key=lambda p: p.ref)),
        unplaced=tuple(sorted(unplaced)),
        cells_used=len(floor.taken) - len(reserved - holeless),
        cells_total=board.cols * board.rows,
    )


def _holeless_cells(board: Board) -> frozenset[tuple[int, int]]:
    """The positions a breadboard has no hole at, in this module's (col, row) key."""
    return frozenset(
        (col, row)
        for col in range(board.cols)
        for row in range(board.rows)
        if not has_hole(board, HoleCoord(col, row))
    )


def _breadboard_spots(
    board: Board,
    item: _Item,
    footprint: Footprint,
    request: ArrangeRequest,
    net_of: dict[tuple[str, str], str],
) -> list[_Spot]:
    """Every anchor and rotation that puts each pin in a hole off the rails, with no two
    pins of different nets -- or of no net -- in one clip, on an empty board. In one fixed
    order: column by column from the left, then down, then by rotation."""
    pins = [(pin, net_of.get((request.ref, pin.number))) for pin in footprint.pins]
    found: list[_Spot] = []
    for col in range(board.cols):
        for row in range(board.rows):
            for rotation, angle in enumerate(VALID_ROTATIONS):
                shape = item.shapes[rotation]
                if (
                    col + shape.lo_col < 0
                    or row + shape.lo_row < 0
                    or col + shape.hi_col >= board.cols
                    or row + shape.hi_row >= board.rows
                ):
                    continue
                clips: list[tuple[tuple[int, int], str | None]] = []
                seen: dict[tuple[int, int], str | None] = {}
                xs = ys = 0.0
                for pin, net in pins:
                    d_col, d_row = transform_offset(pin.d_col, pin.d_row, angle, request.mirrored)
                    hole = HoleCoord(col + int(d_col), row + int(d_row))
                    clip = clip_of(board, hole)
                    if clip is None or rail_of(board, hole.row) is not None:
                        break
                    if clip in seen and (net is None or seen[clip] != net):
                        break
                    seen[clip] = net
                    clips.append((clip, net))
                    xs += hole.col
                    ys += hole.row
                else:
                    count = max(1, len(pins))
                    found.append(_Spot(rotation, col, row, tuple(clips), (xs / count, ys / count)))
    return [spot for spot in found if spot.rotation == item.upright] or found


def _arranged(item: _Item, rotation: int, col: int, row: int) -> ArrangedPart:
    """One placement, converting the cell box back to the anchor a document stores."""
    shape = item.shapes[rotation]
    return ArrangedPart(
        id=item.component_id,
        ref=item.ref,
        anchor=HoleCoord(col=col - shape.lo_col, row=row - shape.lo_row),
        rotation=VALID_ROTATIONS[rotation],
    )


def _place_on_an_edge(
    floor: _Floor, item: _Item, sides: Sequence[str]
) -> tuple[int, int, int] | None:
    """(rotation, first column, first row) for a connector on the first side with room,
    or None when none of them have any.

    Walked from the top or from the left rather than from the middle, so a board with
    three connectors down one edge gets them in a row instead of scattered along it.
    """
    for side in sides:
        vertical = side in ("left", "right")
        rotation = _edge_rotation(item, side)
        shape = item.shapes[rotation]
        if vertical:
            col = 0 if side == "left" else floor.cols - shape.cols
            for row in range(floor.rows - shape.rows + 1):
                if floor.fits(shape, col, row):
                    return rotation, col, row
        else:
            row = 0 if side == "top" else floor.rows - shape.rows
            for col in range(floor.cols - shape.cols + 1):
                if floor.fits(shape, col, row):
                    return rotation, col, row
    return None


def _edge_rotation(item: _Item, side: str) -> int:
    """The rotation a connector takes on one edge: as narrow (or as flat) as it goes, and
    for a part with a wire entry, the one of those whose mouth faces OUT of that edge.

    Narrowness decides first and always did: a connector on a side edge runs its pins down
    the edge. But narrowness ties -- a terminal standing on end is exactly as narrow facing
    left as facing right -- and the tie used to go to the lowest rotation index, which on
    the right-hand edge is the one with its mouth against the rest of the board. A part
    with no wire entry breaks the tie exactly as before.
    """
    vertical = side in ("left", "right")
    chosen = _standing_rotation(item.shapes) if vertical else _lying_rotation(item.shapes)
    if item.entry[chosen] is None:
        return chosen

    def size(shape: _Shape) -> tuple[int, int]:
        return (shape.cols, shape.rows) if vertical else (shape.rows, shape.cols)

    for rotation in range(4):
        direction = item.entry[rotation]
        if (
            direction is not None
            and size(item.shapes[rotation]) == size(item.shapes[chosen])
            and entry_side(direction) == side
        ):
            return rotation
    return chosen


def arrange_document(
    doc: PerfDocument, lookup: FootprintLookup, board: Board | None = None
) -> Arrangement:
    """A first arrangement of everything on the board, locked parts left where they are.

    What the annealer seeds half its restarts with.
    """
    on = board if board is not None else doc.board
    reserved: set[tuple[int, int]] = set(_dead_hole_keys(doc))
    movable: list[ArrangeRequest] = []
    for component in doc.components:
        if not component.locked:
            movable.append(
                ArrangeRequest(
                    component.id, component.ref, component.footprint_id, component.mirrored
                )
            )
            continue
        _reserve(reserved, component, on, lookup)
    return arrange(on, movable, doc.nets, lookup, frozenset(reserved))


def arrange_design(
    doc: PerfDocument, lookup: FootprintLookup, board: Board | None = None
) -> Arrangement:
    """A first arrangement of the parts that are in the DESIGN and not on the board yet.

    Everything already placed is reserved rather than moved: putting a design on the board
    is not the moment to rearrange what somebody has already positioned, and auto-place is
    a separate gesture with a separate undo step.
    """
    entries = [ArrangeRequest(part.id, part.ref, part.footprint_id) for part in doc.parts]
    return arrange_around(doc, entries, lookup, board)


def arrange_around(
    doc: PerfDocument,
    entries: Sequence[ArrangeRequest],
    lookup: FootprintLookup,
    board: Board | None = None,
) -> Arrangement:
    """A first arrangement of ``entries`` around everything already on the board, which is
    reserved rather than moved. ``arrange_design`` asks it for the parts in the design; a
    netlist import asks it for parts that are in no list yet, before they are added."""
    on = board if board is not None else doc.board
    reserved: set[tuple[int, int]] = set(_dead_hole_keys(doc))
    for component in doc.components:
        _reserve(reserved, component, on, lookup)
    return arrange(on, entries, doc.nets, lookup, frozenset(reserved))


def _reserve(
    into: set[tuple[int, int]],
    component: ComponentInstance,
    board: Board,
    lookup: FootprintLookup,
) -> None:
    """Mark the cells one already-positioned part stands in. A part the registry does not
    know covers nothing, exactly as it is invisible to every other module here."""
    footprint = lookup(component.footprint_id)
    if footprint is None:
        return
    shape = _shapes_of(footprint, board.pitch, component.mirrored)[
        _rotation_index(component.rotation)
    ]
    for c in range(shape.lo_col, shape.hi_col + 1):
        for r in range(shape.lo_row, shape.hi_row + 1):
            into.add((component.anchor.col + c, component.anchor.row + r))


# ---------------------------------------------------------------------------
# Putting the design on the board
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DesignPlacement:
    """Where the parts in the design go, as one ``part.place``, and what did not go.

    ``document`` is the input with :attr:`placements` applied through the real command --
    what the bus holds once :meth:`payload` is dispatched -- so a caller that judges the
    board (a board trial) and a caller that commits it (the window) are talking about one
    board, not two that were worked out alike.
    """

    placements: tuple[PartPlacement, ...]
    #: Refs left in the design: a footprint the registry does not have, one wider than the
    #: board at every rotation, or a part the annealer could not find a legal place for.
    unplaced: tuple[str, ...]
    #: Refs :func:`arrange` had no room for, put down overlapping for the annealer to sort
    #: out. Not a failure: the arrangement packs coarse boxes into lanes with a hole between
    #: them, and the annealer fits the real courtyards far tighter than that.
    crowded: tuple[str, ...]
    document: PerfDocument
    plan: PlacementPlan | None

    def payload(self) -> PlacePartsPayload:
        return PlacePartsPayload(
            placements=self.placements,
            label=f"Place and arrange {count_noun(len(self.placements), 'part')} from the schematic",
        )


def place_design(
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: PlacementOptions = DEFAULT_PLACEMENT_OPTIONS,
    should_stop: Callable[[], bool] | None = None,
    mapper: Mapper | None = None,
) -> DesignPlacement:
    """Every part in the design onto the board, arranged and then annealed -- the whole of
    "Place on the Board", as a question about a document.

    1. :func:`arrange_design` lays the design out in lanes around whatever is already down.
    2. What it had no room for is CROWDED IN (:func:`_crowd_in`): put wherever it overlaps
       least, deterministically. This step is the reason the function exists. The window
       used to leave such parts in the design and report a count, so a board the annealer
       could lay out comfortably -- a 24-part design on 7 x 9 cm, which the lanes cannot
       pack -- came back with five parts missing, and the board looked too small when the
       packing was.
    3. :func:`plan_placement` anneals the lot, with every part already on the board LOCKED:
       placing a design is not rearranging a board, which is auto-place's job.

    If the annealer cannot make the board legal, the parts with the most conflicts go back
    to the design one at a time until it is (:func:`_conflicts_by_part`), so nothing illegal
    is ever proposed. Those refs are in ``unplaced``, and a board that leaves any there is
    too small for the design.
    """
    arrangement = arrange_design(doc, lookup)
    positions: dict[ComponentId, tuple[HoleCoord, Rotation]] = {
        placed.id: (placed.anchor, placed.rotation) for placed in arrangement.placements
    }
    refs: dict[ComponentId, str] = {placed.id: placed.ref for placed in arrangement.placements}
    crowded: list[str] = []
    unplaced: list[str] = []
    if arrangement.unplaced:
        by_ref = {part.ref: part for part in doc.parts}
        taken = _taken_cells(doc, lookup, arrangement)
        dead = _dead_hole_keys(doc)
        for ref in arrangement.unplaced:
            part = by_ref.get(ref)
            footprint = lookup(part.footprint_id) if part is not None else None
            spot = None if footprint is None else _crowd_in(footprint, doc.board, taken, dead)
            if part is None or spot is None:
                unplaced.append(ref)
                continue
            anchor, rotation, cells = spot
            taken |= cells
            positions[part.id] = (anchor, rotation)
            refs[part.id] = ref
            crowded.append(ref)

    if not positions:
        return DesignPlacement((), tuple(sorted(unplaced)), (), doc, None)

    ctx = CommandContext(next_id=create_document_id_generator(doc))
    preview = place_parts.apply(
        doc,
        PlacePartsPayload(
            placements=tuple(
                PartPlacement(id=id_, anchor=anchor, rotation=rotation)
                for id_, (anchor, rotation) in sorted(positions.items())
            ),
            label="preview",
        ),
        ctx,
    )
    preview = replace(
        preview,
        components=tuple(
            c if c.id in positions else replace(c, locked=True) for c in preview.components
        ),
    )
    plan = plan_placement(preview, lookup, options, should_stop=should_stop, mapper=mapper)

    placed = plan.document
    crowded_ids = {id_ for id_, ref in refs.items() if ref in crowded}
    while True:
        conflicts = {
            id_: count
            for id_, count in _conflicts_by_part(placed, lookup).items()
            if id_ in positions
        }
        if not conflicts:
            break
        # The part in the most trouble goes back first; a crowded one before one the
        # arrangement had room for, then by reference, so the answer is the same every run.
        worst = max(conflicts, key=lambda id_: (conflicts[id_], id_ in crowded_ids, refs[id_]))
        placed = replace(placed, components=tuple(c for c in placed.components if c.id != worst))
        unplaced.append(refs.pop(worst))
        del positions[worst]

    final = {c.id: c for c in placed.components}
    placements = tuple(
        PartPlacement(id=id_, anchor=final[id_].anchor, rotation=final[id_].rotation)
        for id_ in sorted(positions)
    )
    document = (
        place_parts.apply(doc, PlacePartsPayload(placements=placements), ctx)
        if placements
        else doc
    )
    return DesignPlacement(
        placements=placements,
        unplaced=tuple(sorted(unplaced)),
        crowded=tuple(sorted(ref for ref in crowded if ref in refs.values())),
        document=document,
        plan=plan,
    )


def _cells(
    footprint: Footprint, board: Board, anchor: HoleCoord, rotation: Rotation, mirrored: bool
) -> set[tuple[int, int]]:
    shape = _shapes_of(footprint, board.pitch, mirrored)[_rotation_index(rotation)]
    return {
        (anchor.col + c, anchor.row + r)
        for c in range(shape.lo_col, shape.hi_col + 1)
        for r in range(shape.lo_row, shape.hi_row + 1)
    }


def _taken_cells(
    doc: PerfDocument, lookup: FootprintLookup, arrangement: Arrangement
) -> set[tuple[int, int]]:
    """Every cell something already stands in: the dead holes, the parts on the board, and
    the ones the arrangement just put down."""
    taken: set[tuple[int, int]] = set(_dead_hole_keys(doc))
    for component in doc.components:
        _reserve(taken, component, doc.board, lookup)
    footprints = {part.id: part.footprint_id for part in doc.parts}
    for placed in arrangement.placements:
        footprint = lookup(footprints.get(placed.id, ""))
        if footprint is not None:
            taken |= _cells(footprint, doc.board, placed.anchor, placed.rotation, False)
    return taken


def _crowd_in(
    footprint: Footprint,
    board: Board,
    taken: set[tuple[int, int]],
    dead: frozenset[tuple[int, int]],
) -> tuple[HoleCoord, Rotation, set[tuple[int, int]]] | None:
    """(anchor, rotation, cells) for a part :func:`arrange` had no room for: every pin on
    the grid, as few pins on a dead hole as there can be, then as few cells on top of
    something else, then the first rotation, row and column -- a total order, so the same
    design always crowds in the same way. None only when the part is wider than the board
    at every rotation, which no amount of annealing can fix.

    Overlap is ALLOWED here, and that is the point. The annealer prices an overlap as a
    gradient and walks out of it; what it cannot do is bring a part back from nowhere.
    """
    best: tuple[tuple[int, int, int, int, int], HoleCoord, Rotation] | None = None
    shapes = _shapes_of(footprint, board.pitch)
    upright = _upright(footprint, board, False)
    # A display stands upright where it goes on the board that way at all, and it is asked first.
    for index, rotation in sorted(enumerate(VALID_ROTATIONS), key=lambda one: one[0] != upright):
        if best is not None and upright is not None and index != upright:
            break
        pins = [
            (int(dc), int(dr))
            for dc, dr in (
                transform_offset(p.d_col, p.d_row, rotation, False) for p in footprint.pins
            )
        ] or [(0, 0)]
        lo_col, hi_col = -min(dc for dc, _ in pins), board.cols - 1 - max(dc for dc, _ in pins)
        lo_row, hi_row = -min(dr for _, dr in pins), board.rows - 1 - max(dr for _, dr in pins)
        shape = shapes[index]
        for row in range(lo_row, hi_row + 1):
            for col in range(lo_col, hi_col + 1):
                on_dead = sum((col + dc, row + dr) in dead for dc, dr in pins)
                overlap = sum(
                    (col + c, row + r) in taken
                    for c in range(shape.lo_col, shape.hi_col + 1)
                    for r in range(shape.lo_row, shape.hi_row + 1)
                )
                key = (on_dead, overlap, index, row, col)
                if best is None or key < best[0]:
                    best = (key, HoleCoord(col, row), rotation)
                    if on_dead == 0 and overlap == 0:
                        # Nothing later in the scan can beat a clean spot: the key's
                        # remaining fields are the scan order itself.
                        return best[1], rotation, _cells(footprint, board, best[1], rotation, False)
    if best is None:
        return None
    _, anchor, rotation = best
    return anchor, rotation, _cells(footprint, board, anchor, rotation, False)


def _conflicts_by_part(doc: PerfDocument, lookup: FootprintLookup) -> dict[ComponentId, int]:
    """How many of the placer's hard errors each part is in: overlapping courtyards, pins
    sharing a hole, pins off the grid, pins on a dead hole. Exactly the terms
    :attr:`PlacementCost.is_legal` reads, attributed to the parts that caused them, so an
    empty answer is a legal board."""
    parts = _build_parts(doc, lookup)
    nets, nets_of, pin_nets = _build_nets(doc, parts)
    strips = _build_strips(doc, parts, pin_nets)
    state = _initial_state(doc, parts, strips)
    scorer = _make_scorer(
        doc.board,
        PlacementWeights(),
        nets,
        nets_of,
        strips,
        _dead_hole_keys(doc),
        doc.mounting_holes,
        doc.body_clearance_mm,
    )
    counts = [0] * len(parts)
    occupants: dict[tuple[int, int], list[int]] = {}
    for position in range(len(parts)):
        off, dead, _ = scorer.part_terms(state, position)
        counts[position] += off + dead
        for pin in state.pins(position):
            occupants.setdefault(pin, []).append(position)
    for sharing in occupants.values():
        if len(sharing) > 1:
            for position in sharing:
                counts[position] += len(sharing) - 1
    for a in range(len(parts)):
        for b in range(a + 1, len(parts)):
            if scorer.pair_terms(state, a, b)[0]:
                counts[a] += 1
                counts[b] += 1
    return {parts[i].component_id: n for i, n in enumerate(counts) if n}


#: What a placement cannot see and must not be keyed on: the drawing, and the document's
#: name and dates. See :func:`placement_inputs`.
_BLANK_META = DocumentMeta(name="", created="", modified="")


def placement_inputs(doc: PerfDocument) -> PerfDocument:
    """``doc`` with the fields no placement depends on blanked, for comparing with ``==``:
    whether a placement worked out earlier is still one for THIS document.

    Blind only to what is declared blind here -- the schematic drawing, and the name and
    dates a save changes. Every other field counts, including any added later, because a
    stale placement committed onto a changed board is the failure this key exists to stop.
    """
    return replace(
        doc, meta=_BLANK_META, sheet=(), sheet_wires=(), sheet_ports=(), sheet_notes=()
    )


# ---------------------------------------------------------------------------
# Which board to buy
# ---------------------------------------------------------------------------


#: How much of a board's holes an arrangement may cover and still be a board the circuit
#: certainly has room on.
#:
#: This picks the REFERENCE, not the board to buy. The board to buy is ``boardfit``'s answer,
#: which builds the design on this board and on the smaller ones and keeps the smallest that
#: builds as well. The number was set by looking at where the shipped examples sat on the
#: boards this very rule had recommended for them -- between 21% and 30% -- which is to say
#: it was calibrated on itself, and it was a board and a half too big: atmega328-relay was
#: sent to 9 x 15 cm and builds as cleanly on 7 x 9. As a yardstick that is exactly what is
#: wanted: a board with room to spare, that the smaller ones are measured against.
ARRANGEMENT_FILL_LIMIT = 0.33


@dataclass(frozen=True, slots=True)
class BoardSuggestion:
    """One stock board, and what this circuit would look like on it."""

    preset: BoardPreset
    board: Board
    arrangement: Arrangement

    @property
    def fits(self) -> bool:
        """Whether every part found a place. A board failing this is not an option."""
        return self.arrangement.fits

    @property
    def roomy(self) -> bool:
        """Whether it fits with room left to wire it. What a recommendation needs."""
        return self.fits and self.arrangement.fill <= ARRANGEMENT_FILL_LIMIT

    @property
    def fill(self) -> float:
        return self.arrangement.fill


def suggest_boards(
    base: Board,
    entries: Sequence[ArrangeRequest],
    nets: Sequence[Net],
    lookup: FootprintLookup,
    presets: Sequence[BoardPreset] = STANDARD_PRESETS,
) -> tuple[BoardSuggestion, ...]:
    """Every stock board this circuit could go on, smallest first.

    ANSWERED BY ARRANGING THE CIRCUIT, not by adding up footprint areas. A design is
    limited by the shape of its biggest part and by the lanes it packs into, not by the
    sum of its parts: eight resistors and one DIP-40 need a board the DIP fits on. So each
    candidate is laid out for real, by the same function that lays out the board the user
    ends up with, and the answer is what actually happened.

    Only boards of the family ``base`` is already on are offered. A phenolic board and a
    plated double-sided one are different products with different pads, and a size
    suggestion is not the place to change which one somebody bought.

    Each board is laid out as the PRODUCT, not the grid: its finger strips and the pads its
    corner screws take are reserved, as they are when the design is placed on it for real.
    They used to be ignored here, so the arrangement counted a strip of holes nothing can be
    soldered into as room.

    Nothing is offered for a breadboard: a stock perfboard is not one, and resizing one to a
    perfboard's grid is a breadboard ``board.set`` refuses. Its sizes are its pattern, and
    are chosen as such in Board Setup.
    """
    if has_breadboard_pattern(base):
        return ()
    suggestions: list[BoardSuggestion] = []
    for preset in sorted(presets, key=lambda p: (p.width_mm * p.height_mm, p.name)):
        if preset.single_sided != base.single_sided:
            continue
        board = board_from_preset(preset, base)
        features = preset_payload(preset, board)
        product = PerfDocument(
            meta=_BLANK_META,
            board=board,
            edge_connectors=features.edge_connectors,
            mounting_holes=features.mounting_holes,
        )
        arrangement = arrange(board, entries, nets, lookup, _dead_hole_keys(product))
        suggestions.append(BoardSuggestion(preset, board, arrangement))
    return tuple(suggestions)


def recommended_board(suggestions: Sequence[BoardSuggestion]) -> BoardSuggestion | None:
    """The board the circuit certainly has room on: the first with room to wire it, or
    failing that the first the circuit fits on at all. ``boardfit.choose_board`` measures
    the smaller boards against it; on its own it is a board and a half too big.

    The fallback matters. A design that fills every stock board past the comfortable ratio
    still has to be offered the biggest one rather than nothing -- "no board suits this"
    is not an answer anybody can act on.
    """
    for suggestion in suggestions:
        if suggestion.roomy:
            return suggestion
    for suggestion in suggestions:
        if suggestion.fits:
            return suggestion
    return None


def design_entries(doc: PerfDocument) -> tuple[ArrangeRequest, ...]:
    """The whole design as :func:`arrange` takes it: the parts and the components alike.

    Both lists, because "which board does this circuit need" is a question about the
    CIRCUIT, and a half-placed document is the normal state of one being designed. A
    component already on the board keeps whichever face it is on; a part still in the
    design has not been given one.
    """
    return tuple(
        ArrangeRequest(part.id, part.ref, part.footprint_id) for part in doc.parts
    ) + tuple(
        ArrangeRequest(c.id, c.ref, c.footprint_id, c.mirrored) for c in doc.components
    )


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------


#: How a planning run hands its independent pieces of work to the caller: called as
#: ``mapper(work, jobs)``, it returns ``work(job, should_stop)`` for every job, IN ORDER,
#: with whatever stop predicate it can offer where the work runs (or None). The window
#: hands in a process pool's (``ui/planner_pool.py``); nothing here knows or asks which,
#: and the answer cannot depend on it: every job is a pure function of what it carries.
#: Whatever runs a job elsewhere has to be able to pickle it, which is why
#: ``footprints.footprint_lookup`` is a module function and not a lambda.
type Mapper = Callable[[Callable[[Any, Callable[[], bool] | None], Any], Sequence[Any]], Iterable[Any]]

#: One restart's result: its cost, the moves it accepted, and where it left the parts.
type _RestartOutcome = tuple[PlacementCost, int, tuple[PlacementChange, ...]]


@dataclass(frozen=True, slots=True)
class _RestartJob:
    """Everything one restart needs, and nothing that cannot be pickled."""

    doc: PerfDocument
    lookup: FootprintLookup
    options: PlacementOptions
    iterations: int
    seed: int
    arrangement: Arrangement | None


def _restart(
    doc: PerfDocument,
    parts: list[_Part],
    strips: _Strips | None,
    scorer: _Scorer,
    movable: list[int],
    options: PlacementOptions,
    iterations: int,
    seed: int,
    arrangement: Arrangement | None,
    should_stop: Callable[[], bool] | None,
) -> _RestartOutcome:
    """One anneal, from the document's own layout or from ``arrangement``."""
    run_state = _initial_state(doc, parts, strips)
    if arrangement is not None:
        _apply_arrangement(run_state, arrangement)
    after, accepted = _anneal(
        run_state, scorer, movable, doc, options, iterations, seed, should_stop
    )
    if _bring_sockets_out(run_state, scorer, movable, doc.board, options):
        after = scorer.full(run_state)
    return after, accepted, _changes(doc, run_state)


def _bring_sockets_out(
    state: _State, scorer: _Scorer, movable: list[int], board: Board, options: PlacementOptions
) -> bool:
    """The whole layout turned half round, slid, or both, where that brings a module's USB socket
    to the edge it faces. Whether anything moved.

    Neither changes where one part is from another, so no wire gets longer -- which is why the
    annealer, moving a part at a time, does not find it: every step on the way costs wire. Only
    where nothing is locked, and only when the whole cost goes down, so a terminal or a hole
    that has to be kept clear still has its say. A board with no such module is left alone.
    """
    plugs = [position for position, part in enumerate(state.parts) if part.plug_dir]
    if not plugs or len(movable) != len(state.parts):
        return False
    stood = [(state.col[p], state.row[p], state.rot[p]) for p in movable]
    ways = [stood]
    if options.allow_rotation:
        ways.append([(board.cols - 1 - col, board.rows - 1 - row, (rot + 2) % 4) for col, row, rot in stood])
    best, chosen = scorer.full(state).total(options.weights), stood
    for way in ways:
        # Towards the edge the first module's socket faces, a hole at a time.
        d_col, d_row = state.parts[plugs[0]].plug_dir[way[movable.index(plugs[0])][2]]
        for by in range(max(board.cols, board.rows)):
            there = [(col + round(d_col) * by, row + round(d_row) * by, rot) for col, row, rot in way]
            if not all(_in_bounds(state.parts[p], rot, col, row)
                       for p, (col, row, rot) in zip(movable, there, strict=True)):
                break
            for position, (col, row, rot) in zip(movable, there, strict=True):
                state.set_placement(position, col, row, rot)
            total = scorer.full(state).total(options.weights)
            if total < best - 1e-9:
                best, chosen = total, there
    for position, (col, row, rot) in zip(movable, chosen, strict=True):
        state.set_placement(position, col, row, rot)
    return chosen is not stood


def _run_restart(job: _RestartJob, should_stop: Callable[[], bool] | None) -> _RestartOutcome:
    """:func:`_restart` for a :data:`Mapper`, wherever it runs: the parts, the nets and the
    scorer rebuilt from the document and the lookup, as :func:`plan_placement` builds them."""
    parts = _build_parts(job.doc, job.lookup)
    nets, nets_of, pin_nets = _build_nets(job.doc, parts)
    strips = _build_strips(job.doc, parts, pin_nets)
    scorer = _make_scorer(
        job.doc.board,
        job.options.weights,
        nets,
        nets_of,
        strips,
        _dead_hole_keys(job.doc),
        job.doc.mounting_holes,
        job.doc.body_clearance_mm,
    )
    movable = [position for position, part in enumerate(parts) if part.movable]
    return _restart(
        job.doc, parts, strips, scorer, movable, job.options, job.iterations, job.seed,
        job.arrangement, should_stop,
    )


def _run_judge(
    job: tuple[PerfDocument, FootprintLookup], should_stop: Callable[[], bool] | None
) -> tuple[int, float, RoutedPlacement | None]:
    """:func:`_judge_build` for a :data:`Mapper`. A route is not cut short: it is the
    measure the candidates are compared by, and half of one compares nothing."""
    return _judge_build(*job)


def plan_placement(
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: PlacementOptions = DEFAULT_PLACEMENT_OPTIONS,
    should_stop: Callable[[], bool] | None = None,
    mapper: Mapper | None = None,
) -> PlacementPlan:
    """Anneal the placement of every unlocked component and return a plan.

    Locked components never move and are still scored: they are the fixed points the
    rest of the board is arranged around, which is exactly what a user locks a connector
    for.

    Runs ``options.restarts`` independent anneals and returns the best. What "best"
    means is the interesting part -- see :func:`_pick_best`.

    ``should_stop`` lets a caller cut a run short -- a Cancel button, a deadline -- and
    get back the best placement found so far rather than nothing. Stopping early yields a
    worse answer, never an invalid one: every candidate is a complete, legal placement.
    Leave it None and the function is exactly as deterministic as before.

    ``mapper`` runs the independent pieces -- the restarts, and the routes that judge
    their results -- however the caller likes (:data:`Mapper`); the answer is the same
    either way, which ``tests/test_planner_pool.py`` holds. A stop then reaches the
    restarts through whatever predicate the mapper hands them.
    """
    search = _search(doc, lookup, options, should_stop, mapper)
    if isinstance(search, PlacementPlan):
        return search
    winner, _is_baseline, _key = search.ranked[0]
    if (
        winner.after.wires_over
        and not options.weights.wire_over
        and (should_stop is None or not should_stop())
    ):
        # Wires to a part off the board lie over a part here: once more, minding them. The
        # board as it is competes there too, so this can only be as good or better.
        minding = replace(options, weights=replace(options.weights, wire_over=WIRE_OVER))
        again = plan_placement(doc, lookup, minding, should_stop=should_stop, mapper=mapper)
        settled = search.settle(winner, doc, lookup, options)
        return min(settled, again, key=lambda plan: _worth(plan, minding))
    # AFTER the winner is chosen, and only to the winner. Settling every candidate before
    # the choice changes what the router is shown and therefore which candidate wins --
    # measured on the dense fixture, where doing it that way left the mean routed cost
    # 31.5 -> 35.9 while the best was identical. Tidying the one board that won cannot do
    # that, and is checked against the router besides.
    return search.settle(winner, doc, lookup, options)


@dataclass(slots=True)
class _Search:
    """The restarts and the board as it is, ranked as :func:`_pick_best` ranks them, and
    what settling one of them needs. Each ranked entry says whether it is the baseline."""

    ranked: list[tuple[PlacementPlan, bool, RankKey]]
    parts: list[_Part]
    scorer: _Scorer
    movable: list[int]
    original_rotations: tuple[int, ...]

    def settle(
        self, plan: PlacementPlan, doc: PerfDocument, lookup: FootprintLookup,
        options: PlacementOptions,
    ) -> PlacementPlan:
        return _settle_winner(
            plan, doc, lookup, self.parts, self.scorer, self.movable,
            self.original_rotations, options,
        )


def _search(
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: PlacementOptions,
    should_stop: Callable[[], bool] | None,
    mapper: Mapper | None,
) -> _Search | PlacementPlan:
    """Everything :func:`plan_placement` does short of settling the winner; the plan
    itself when nothing can move."""
    parts = _build_parts(doc, lookup)
    nets, nets_of, pin_nets = _build_nets(doc, parts)
    strips = _build_strips(doc, parts, pin_nets)
    state = _initial_state(doc, parts, strips)

    scorer = _make_scorer(
        doc.board,
        options.weights,
        nets,
        nets_of,
        strips,
        _dead_hole_keys(doc),
        doc.mounting_holes,
        doc.body_clearance_mm,
    )
    before = scorer.full(state)
    movable = [position for position, part in enumerate(state.parts) if part.movable]
    locked = len(state.parts) - len(movable)
    #: The orientations the user chose, kept so a run can hand back any it changed for
    #: nothing. See _settle_rotations.
    original_rotations = tuple(state.rot)

    if not movable:
        return _plan_from(doc, (), before, before, options, 0, 0, 0, locked, None)

    iterations = (
        options.iterations
        if options.iterations is not None
        else min(MAX_ITERATIONS, max(MIN_ITERATIONS, ITERATIONS_PER_PART * len(movable)))
    )

    seeded = (
        arrange_document(doc, lookup)
        if options.seed_from_arrangement and options.restarts > 1
        else None
    )

    # Every restart starts from the original placement or from the constructive one,
    # never from the last restart's result: restarts exist to sample independent
    # basins, and chaining them would just be one longer anneal with the temperature
    # reset. Odd attempts take the constructive seed, so a run of one is still the
    # document's own layout and "try another arrangement" alternates between them.
    attempts = range(max(1, options.restarts))
    outcomes: list[_RestartOutcome] = []
    if mapper is None or len(attempts) < 2:
        for attempt in attempts:
            if outcomes and should_stop is not None and should_stop():
                # At least one complete candidate exists, so stopping here returns a real
                # placement rather than nothing. Checked between restarts as well as inside
                # the anneal so a cancel lands promptly either way.
                break
            outcomes.append(
                _restart(
                    doc, parts, strips, scorer, movable, options, iterations,
                    options.seed + attempt, seeded if attempt % 2 == 1 else None, should_stop,
                )
            )
    else:
        # The same restarts, handed to the caller's map. Being independent is what makes
        # that possible, and being seeded is what makes the answer the same however they
        # run: _run_restart rebuilds each one's parts and scorer from the document and the
        # lookup, which is deterministic, and anneals exactly as the loop above does.
        outcomes = list(
            mapper(
                _run_restart,
                [
                    _RestartJob(
                        doc, lookup, options, iterations, options.seed + attempt,
                        seeded if attempt % 2 == 1 else None,
                    )
                    for attempt in attempts
                ],
            )
        )
    candidates = [
        _plan_from(
            doc, changes, before, after, options, iterations, accepted,
            len(movable), locked, options.seed + attempt,
        )
        for attempt, (after, accepted, changes) in zip(attempts, outcomes, strict=False)
    ]

    # Leaving the board exactly as it is, as a candidate in its own right. Without it a
    # constructive seed could win the routing comparison against the other CANDIDATES
    # while still being worse than doing nothing, and a placer that can hand back a worse
    # board than it was given is one nobody presses twice.
    baseline = _plan_from(doc, (), before, before, options, iterations, 0, len(movable), locked, None)
    return _Search(
        ranked=_rank(candidates, baseline, doc, lookup, options, mapper),
        parts=parts,
        scorer=scorer,
        movable=movable,
        original_rotations=original_rotations,
    )


# ---------------------------------------------------------------------------
# Alternatives: the ranking kept whole, for a person to choose from
# ---------------------------------------------------------------------------

#: How an arrangement ranks, comparable across runs of the same options: routed or not
#: (0 first), then :func:`_pick_best`'s own key -- shorted clips, illegal, connections
#: not made, physical warnings, routed cost, internal cost -- with zeros where an
#: arrangement was not routed.
type RankKey = tuple[int, int, int, int, int, float, float]

#: The key of the board as it is when nothing can move, so nothing was ranked.
_UNRANKED: RankKey = (0, 0, 0, 0, 0, 0.0, 0.0)

#: How many arrangements besides the board as it is :func:`plan_placements` offers.
DEFAULT_ALTERNATIVES = 3


def rearrange_label(moved: int, *, rewired: bool) -> str:
    """The undo label of a chosen alternative: ``component.moveMany`` on a board with no
    copper, ``component.rearrange`` on one whose copper is laid again."""
    said = f"Rearrange {count_noun(moved, 'part')}"
    return f"{said} and rewire" if rewired else said


@dataclass(frozen=True, slots=True)
class PlacementAlternative:
    """One arrangement on offer: a plan, where it ranks, and whether it is the board as it
    is. ``rank`` counts from 1, the arrangement :func:`plan_placement` would have chosen."""

    plan: PlacementPlan
    rank: int
    is_baseline: bool
    #: What it was ranked by, for :func:`merge_alternatives`; not for display.
    rank_key: RankKey = _UNRANKED

    @property
    def moved(self) -> int:
        return len(self.plan.changes)

    def move_payload(self) -> MoveComponentsPayload | None:
        """The parts moved and nothing else -- what committing it is on a board with no
        copper. None for the board as it is, which has nothing to commit."""
        if self.is_baseline or not self.plan.changes:
            return None
        return replace(self.plan.payload(), label=rearrange_label(self.moved, rewired=False))


@dataclass(frozen=True, slots=True)
class PlacementAlternatives:
    """Arrangements best first, the board as it is among them wherever it ranks.

    Distinct: an arrangement that is another one shifted, turned half round or mirrored --
    every pin in the same hole relative to the rest -- is offered once, at its better rank.
    So there can be fewer than were asked for, and when the board as it is is all there is,
    there is nothing to choose between."""

    alternatives: tuple[PlacementAlternative, ...]

    @property
    def best(self) -> PlacementAlternative:
        return self.alternatives[0]

    @property
    def baseline(self) -> PlacementAlternative:
        return next(a for a in self.alternatives if a.is_baseline)

    @property
    def candidates(self) -> tuple[PlacementAlternative, ...]:
        return tuple(a for a in self.alternatives if not a.is_baseline)


def plan_placements(
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: PlacementOptions = DEFAULT_PLACEMENT_OPTIONS,
    count: int = DEFAULT_ALTERNATIVES,
    should_stop: Callable[[], bool] | None = None,
    mapper: Mapper | None = None,
) -> PlacementAlternatives:
    """Up to ``count`` distinct arrangements and the board as it is, ranked.

    The same search as :func:`plan_placement` -- the same restarts, the same routes judging
    them, the same order -- with the ranking kept whole instead of cut to its first: the
    first IS what :func:`plan_placement` returns, a test holds it so, and nothing here
    costs a restart more. Each one offered is settled on its own, after the ranking, for
    the reason the winner is: settling before the choice changes the choice.

    An arrangement is dropped when it is one already offered, or the board as it is,
    shifted, turned half round or mirrored (:func:`_layout_key`); one with nothing moved
    is the board as it is. ``should_stop`` stops the settling of any after the first.
    """
    search = _search(doc, lookup, options, should_stop, mapper)
    if isinstance(search, PlacementPlan):
        return PlacementAlternatives((PlacementAlternative(search, 1, True),))

    kept: list[tuple[PlacementPlan, bool, RankKey]] = []
    keys: list[tuple[tuple[str, str, int, int], ...]] = []
    taken = 0
    have_baseline = False
    as_it_is = _layout_key(doc, lookup)
    for position, (plan, is_baseline, rank_key) in enumerate(search.ranked):
        if is_baseline and position > 0:
            if not have_baseline:
                kept.append((plan, True, rank_key))
                have_baseline = True
            continue
        if position > 0 and (taken >= count or (should_stop is not None and should_stop())):
            continue
        settled = search.settle(plan, doc, lookup, options)
        if not settled.changes:
            # The board as it is, however it got here. First, it is what plan_placement
            # returns, so it is kept as settled; further down, the baseline's own entry
            # stands for it.
            if position == 0:
                kept.append((settled, True, rank_key))
                have_baseline = True
            continue
        key = _layout_key(settled.document, lookup)
        if position > 0 and (key == as_it_is or key in keys):
            continue
        keys.append(key)
        kept.append((settled, False, rank_key))
        taken += 1
        if is_baseline:
            # The baseline won and settling moved something: that is an arrangement in
            # its own right, and the board as it is follows it.
            kept.append((plan, True, rank_key))
            have_baseline = True
    return PlacementAlternatives(
        tuple(
            PlacementAlternative(plan, rank, is_baseline, rank_key)
            for rank, (plan, is_baseline, rank_key) in enumerate(kept, 1)
        )
    )


def merge_alternatives(
    first: PlacementAlternatives,
    second: PlacementAlternatives,
    lookup: FootprintLookup,
    limit: int | None = None,
) -> PlacementAlternatives:
    """Two runs' arrangements as one offer: "Try Another Arrangement" adding to the
    cards already on screen rather than replacing them.

    Ranked by the key each was ranked by in its own run (``rank_key``), ``first`` ahead
    of ``second`` on a tie, so each run keeps its own order and the first run's best
    stays first unless the second found one that ranks above it. One board as it is,
    ``first``'s. An arrangement offered twice -- the same layout shifted, turned or
    mirrored -- is kept where it ranks better, and one that is the board as it is is
    dropped. At most ``limit`` arrangements besides the board as it is, the lowest ranked
    going first. Ranks are counted again from 1; every plan is the same object it was,
    and so is an alternative whose rank did not change, so a caller can keep what it
    worked out for one (its wiring) by identity. Both runs must be of the same document
    with the same options, or their keys do not compare."""
    baseline = first.baseline
    pool = sorted(
        [*first.alternatives, *(a for a in second.alternatives if not a.is_baseline)],
        key=lambda alternative: alternative.rank_key,
    )
    as_it_is = _layout_key(baseline.plan.document, lookup)
    keys: set[tuple[tuple[str, str, int, int], ...]] = set()
    kept: list[PlacementAlternative] = []
    taken = 0
    for alternative in pool:
        if alternative is baseline:
            kept.append(alternative)
            continue
        key = _layout_key(alternative.plan.document, lookup)
        if key in keys or (key == as_it_is and alternative is not first.best):
            continue
        if limit is not None and taken >= limit:
            continue
        keys.add(key)
        kept.append(alternative)
        taken += 1
    return PlacementAlternatives(
        tuple(
            alternative if alternative.rank == rank else replace(alternative, rank=rank)
            for rank, alternative in enumerate(kept, 1)
        )
    )


def _layout_key(
    doc: PerfDocument, lookup: FootprintLookup
) -> tuple[tuple[str, str, int, int], ...]:
    """Every pin's hole relative to the layout's corner, the same for a layout shifted,
    turned half round or mirrored: the smallest of the four reflections' sorted pins.

    A mirror matches only where the pins themselves land mirrored, so in practice it is a
    layout of parts with two pins; a DIP mirrored is a different board."""
    pins = [
        (component.id, pin.number, hole.col, hole.row)
        for component in doc.components
        for footprint in (lookup(component.footprint_id),)
        if footprint is not None
        for pin, hole in all_pin_holes(component, footprint)
    ]
    keys: list[tuple[tuple[str, str, int, int], ...]] = []
    for flip_col, flip_row in ((1, 1), (-1, -1), (-1, 1), (1, -1)):
        turned = [(c, p, col * flip_col, row * flip_row) for c, p, col, row in pins]
        low_col = min((col for _c, _p, col, _r in turned), default=0)
        low_row = min((row for _c, _p, _col, row in turned), default=0)
        keys.append(
            tuple(sorted((c, p, col - low_col, row - low_row) for c, p, col, row in turned))
        )
    return min(keys)


@dataclass(frozen=True, slots=True)
class WiredAlternative:
    """An arrangement wired as Auto-wire would wire it, counted as the window counts it.

    ``document`` is the preview: the parts where the arrangement puts them and the copper
    that goes with them -- the board's own copper for the board as it is, when it has any.
    ``commit`` is the one command that makes it the board, or None for the board as it is:
    ``component.moveMany`` where the board has no copper yet (the copper here is only
    shown), ``component.rearrange`` where it has, every conductor replaced by these."""

    document: PerfDocument
    stats: WiringStats
    #: Conductors by kind, every kind in ``ConductorKind``'s order, zeros included.
    conductors_by_kind: tuple[tuple[ConductorKind, int], ...]
    physical_warnings: int
    #: The style the copper was laid in; None where it is the board's own copper.
    style: RoutingStyle | None
    commit: MoveComponentsPayload | RearrangePayload | None


def wire_alternative(
    alternative: PlacementAlternative,
    lookup: FootprintLookup,
    options: AutorouteOptions = DEFAULT_AUTOROUTE_OPTIONS,
    styles: tuple[RoutingStyle, ...] = ALL_ROUTING_STYLES,
    should_stop: Callable[[], bool] | None = None,
) -> WiredAlternative:
    """Wire one arrangement with Auto-wire's own call: its copper taken off, then
    :func:`autoroute.plan_best_autoroute` with the options and styles the caller wires
    with, so what a card shows is what Auto-wire would lay. The board as it is keeps its
    own copper when it has some; with none, it is wired like the rest so they compare.

    The new copper takes ids after every id the board already holds, and the preview is
    built through ``conductor.replace`` with them, so committing ``commit`` on the board
    the plan was made from gives exactly ``document``."""
    plan = alternative.plan
    source = plan.document
    if alternative.is_baseline and source.conductors:
        return _wired(source, lookup, plan, None, None)

    best = plan_best_autoroute(
        replace(source, conductors=()), lookup, options, styles=styles, should_stop=should_stop
    )
    laid = best.plan.conductors
    if alternative.is_baseline or not plan.changes:
        return _wired(best.plan.document, lookup, plan, best.style, None)
    if not source.conductors:
        return _wired(best.plan.document, lookup, plan, best.style, alternative.move_payload())

    next_id = create_document_id_generator(source)
    ids = tuple(next_id("cond") for _ in laid)
    remove_ids = tuple(conductor.id for conductor in source.conductors)
    commit = RearrangePayload(
        placements=plan.payload().placements,
        remove_ids=remove_ids,
        conductors=laid,
        ids=ids,
        label=rearrange_label(alternative.moved, rewired=True),
    )
    preview = replace_conductors.apply(
        source,
        ReplaceConductorsPayload(remove_ids=remove_ids, conductors=laid, ids=ids),
        CommandContext(next_id=next_id),
    )
    return _wired(preview, lookup, plan, best.style, commit)


def _wired(
    document: PerfDocument,
    lookup: FootprintLookup,
    plan: PlacementPlan,
    style: RoutingStyle | None,
    commit: MoveComponentsPayload | RearrangePayload | None,
) -> WiredAlternative:
    stats = wiring_stats(document, lookup)
    return WiredAlternative(
        document=document,
        stats=stats,
        conductors_by_kind=tuple(
            (kind, sum(1 for c in stats.conductors if c.kind == kind))
            for kind in get_args(ConductorKind)
        ),
        physical_warnings=plan.after.physical_warnings,
        style=style,
        commit=commit,
    )


@dataclass(frozen=True, slots=True)
class _WireJob:
    """Everything wiring one arrangement needs, and nothing that cannot be pickled."""

    alternative: PlacementAlternative
    lookup: FootprintLookup
    options: AutorouteOptions
    styles: tuple[RoutingStyle, ...]


def _run_wire(job: _WireJob, should_stop: Callable[[], bool] | None) -> WiredAlternative | None:
    """:func:`wire_alternative` for a :data:`Mapper`: None when the stop came before it
    began, so a cancel keeps the cards already wired and wires no more."""
    if should_stop is not None and should_stop():
        return None
    return wire_alternative(job.alternative, job.lookup, job.options, job.styles, should_stop)


def wire_alternatives(
    alternatives: PlacementAlternatives,
    lookup: FootprintLookup,
    options: AutorouteOptions = DEFAULT_AUTOROUTE_OPTIONS,
    styles: tuple[RoutingStyle, ...] = ALL_ROUTING_STYLES,
    should_stop: Callable[[], bool] | None = None,
    mapper: Mapper | None = None,
) -> tuple[WiredAlternative | None, ...]:
    """:func:`wire_alternative` for every one, in their order, side by side when a mapper
    is given; None for each one a stop came before. The answers are the same however they
    are run: each is a function of its arrangement alone."""
    jobs = [_WireJob(a, lookup, options, styles) for a in alternatives.alternatives]
    if mapper is None:
        return tuple(_run_wire(job, should_stop) for job in jobs)
    return tuple(mapper(_run_wire, jobs))


def _apply_arrangement(state: _State, arrangement: Arrangement) -> None:
    """Move a state's parts to where a constructive arrangement put them.

    Placements the state cannot take are skipped rather than forced: a part the
    arrangement could not fit stays where it was, which leaves a complete, legal state --
    the annealer's whole contract with its caller.
    """
    at = {part.ref: position for position, part in enumerate(state.parts)}
    for placed in arrangement.placements:
        position = at.get(placed.ref)
        if position is None or not state.parts[position].movable:
            continue
        rotation = _rotation_index(placed.rotation)
        if not _in_bounds(state.parts[position], rotation, placed.anchor.col, placed.anchor.row):
            continue
        state.set_placement(position, placed.anchor.col, placed.anchor.row, rotation)


def _anneal(
    state: _State,
    scorer: _Scorer,
    movable: list[int],
    doc: PerfDocument,
    options: PlacementOptions,
    iterations: int,
    seed: int,
    should_stop: Callable[[], bool] | None = None,
) -> tuple[PlacementCost, int]:
    """One annealing run, in place on ``state``. Returns its cost and accepted count."""
    rng = random.Random(seed)
    max_radius = max(2, max(doc.board.cols, doc.board.rows) // 3)

    start_temperature = _calibrate(rng, state, scorer, movable, max_radius, options)
    end_temperature = max(start_temperature * options.final_temperature_ratio, 1e-9)
    cooling = (end_temperature / start_temperature) ** (1.0 / max(1, iterations))

    current = scorer.full(state).total(options.weights)
    best = current
    best_snapshot = state.snapshot()
    temperature = start_temperature
    accepted = 0

    for step in range(iterations):
        # Every 512th move, not every move: should_stop crosses a thread boundary in the
        # GUI and calling it forty thousand times would cost more than the annealing.
        if should_stop is not None and step % 512 == 0 and step and should_stop():
            break
        progress = step / iterations
        radius = max(1, round(max_radius * (1.0 - progress)))
        proposal = _propose(rng, state, movable, radius, options)
        temperature *= cooling
        if proposal is None:
            continue

        positions, placements = proposal
        local_before = scorer.local(state, positions)
        global_before = _global_counts(state)
        snapshot = tuple((state.col[p], state.row[p], state.rot[p]) for p in positions)

        for position, (col, row, rot) in zip(positions, placements, strict=True):
            state.set_placement(position, col, row, rot)

        local_after = scorer.local(state, positions)
        delta = (local_after - local_before) + _global_delta(
            state, global_before, options.weights
        )

        if delta <= 0 or rng.random() < math.exp(-delta / temperature):
            current += delta
            accepted += 1
            if current < best:
                best = current
                best_snapshot = state.snapshot()
        else:
            for position, (col, row, rot) in zip(positions, snapshot, strict=True):
                state.set_placement(position, col, row, rot)

    # The annealer ends wherever the last accepted uphill move left it, which is not
    # necessarily the best thing it saw. Return the best.
    state.restore(best_snapshot)
    return scorer.full(state), accepted


def _settle_rotations(
    state: _State,
    scorer: _Scorer,
    movable: list[int],
    original: tuple[int, ...],
    options: PlacementOptions,
) -> None:
    """Put back every orientation the search changed for nothing.

    The annealer accepts any move whose delta is ``<= 0``, and a rotation's delta is
    EXACTLY zero for every part the cost function cannot tell apart turned -- a part on no
    net, or one whose courtyard is square. So the placer turned parts for no reason at
    all: on the dense fixture it turned 11, and 5 of those cost 0.00 to turn back.

    That is not free to the person holding the soldering iron. Every rotation is an
    orientation to get right at the bench and a polarity line in the build guide, and a
    plan that says "11 turned" reads as work the tool did rather than noise it made. When
    the tool has no reason to prefer an orientation, the user's own is the one to keep.

    Non-worsening by construction: an original orientation goes back only when the total
    does not go up. Greedy and in order, so it stays deterministic; scored with ``full``
    rather than a local delta because it runs once at the end of a run, not a hundred
    thousand times inside one.

    Repeated to a fixpoint, because one sweep is not enough: handing back one part's
    orientation can be what makes the next part's free, and a single pass leaves those
    behind depending on the order it happened to visit them. It terminates -- every pass
    either changes nothing or moves at least one part back towards the orientation it
    started in, and no part is ever turned away from it here.
    """
    weights = options.weights
    current = scorer.full(state).total(weights)
    changed = True
    while changed:
        changed = False
        for position in movable:
            was = original[position]
            if state.rot[position] == was:
                continue
            part = state.parts[position]
            col, row = state.col[position], state.row[position]
            if not _in_bounds(part, was, col, row):
                continue
            turned = state.rot[position]
            state.set_placement(position, col, row, was)
            restored = scorer.full(state).total(weights)
            if restored <= current:
                current = restored
                changed = True
            else:
                state.set_placement(position, col, row, turned)


def _settle_edges(
    state: _State,
    scorer: _Scorer,
    movable: list[int],
    options: PlacementOptions,
) -> None:
    """Push every connector out to the board edge, as far as nothing gets worse.

    The twin of :func:`_settle_rotations`, and it exists for the same reason. The annealer
    accepts any move whose delta is ``<= 0``, so a connector two holes in from the edge
    with a flat cost surface between it and the edge wanders: it is as likely to end the
    run inside as out, and which one it does is noise. When the tool has no reason to
    prefer a position, the EDGE is the one to keep -- a connector is a thing something
    gets plugged into, and every hole of board outside it is a hole in the way.

    Non-worsening by construction: a step is taken only when the whole cost does not go
    up. Greedy, in ``movable`` order, repeated to a fixpoint. It terminates because every
    accepted step strictly reduces one part's distance to the edge, which is a whole
    number of holes and cannot go below zero.

    Scored with ``full`` rather than a local delta because it runs once at the end of a
    run, not a hundred thousand times inside one.
    """
    weights = options.weights
    current = scorer.full(state).total(weights)
    changed = True
    while changed:
        changed = False
        for position in movable:
            part = state.parts[position]
            if not part.edge_seeking:
                continue
            col, row, rot = state.col[position], state.row[position], state.rot[position]
            _off, _dead, gap = scorer.part_terms(state, position)
            if gap <= 0.0:
                continue  # Already against the edge; there is nowhere further out to go.
            best: tuple[tuple[float, float], int, int, float] | None = None
            for d_col, d_row in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                to_col, to_row = col + d_col, row + d_row
                if not _in_bounds(part, rot, to_col, to_row):
                    continue
                state.set_placement(position, to_col, to_row, rot)
                _off, _dead, moved_gap = scorer.part_terms(state, position)
                total = scorer.full(state).total(weights)
                state.set_placement(position, col, row, rot)
                if moved_gap < gap - 1e-9 and total <= current + 1e-9:
                    key = (moved_gap, total)
                    if best is None or key < best[0]:
                        best = (key, to_col, to_row, total)
            if best is not None:
                state.set_placement(position, best[1], best[2], rot)
                current = best[3]
                changed = True


def _calibrate(
    rng: random.Random,
    state: _State,
    scorer: _Scorer,
    movable: list[int],
    max_radius: int,
    options: PlacementOptions,
) -> float:
    """Start temperature: the mean absolute cost change of a random move.

    Set from the board rather than from a constant because the cost is in millimetres and
    a 30x20 board and a 100x60 board produce deltas an order of magnitude apart. A fixed
    starting temperature would anneal one of them and randomise the other.

    Uses the same seeded RNG as the run itself, so calibration is part of the
    deterministic sequence rather than a separate source of variation.
    """
    deltas: list[float] = []
    for _ in range(CALIBRATION_MOVES):
        proposal = _propose(rng, state, movable, max_radius, options)
        if proposal is None:
            continue
        positions, placements = proposal
        local_before = scorer.local(state, positions)
        global_before = _global_counts(state)
        snapshot = tuple((state.col[p], state.row[p], state.rot[p]) for p in positions)
        for position, (col, row, rot) in zip(positions, placements, strict=True):
            state.set_placement(position, col, row, rot)
        delta = (scorer.local(state, positions) - local_before) + _global_delta(
            state, global_before, options.weights
        )
        for position, (col, row, rot) in zip(positions, snapshot, strict=True):
            state.set_placement(position, col, row, rot)
        deltas.append(abs(delta))

    if not deltas:
        return 1.0
    mean = sum(deltas) / len(deltas)
    return mean if mean > 0 else 1.0


def _changes(doc: PerfDocument, state: _State) -> tuple[PlacementChange, ...]:
    changes: list[PlacementChange] = []
    by_id = {c.id: c for c in doc.components}
    for position, part in enumerate(state.parts):
        component = by_id[part.component_id]
        anchor = HoleCoord(state.col[position], state.row[position])
        rotation: Rotation = VALID_ROTATIONS[state.rot[position]]
        if anchor == component.anchor and rotation == component.rotation:
            continue
        changes.append(
            PlacementChange(
                component_id=part.component_id,
                ref=part.ref,
                from_anchor=component.anchor,
                to_anchor=anchor,
                from_rotation=component.rotation,
                to_rotation=rotation,
            )
        )
    return tuple(changes)


#: What one track cut costs, in the router's own money -- the same table the pad-per-hole
#: side is priced from, so the two kinds of board are judged in one currency. A cut is a
#: drill bit twisted by hand in a hole: real work, and an order of magnitude less of it
#: than measuring, cutting, stripping and fitting a jumper (``top_jumper_fixed``, 40).
STRIP_CUT_COST = 4.0


def _strip_build_cost(plan: StripboardPlan, board: Board) -> float:
    """What building this stripboard would cost: the cuts, plus the links.

    The links are priced as what they are -- ``striproute`` lays every one of them as a
    top jumper, so the router's own top-jumper cost is the honest number rather than a
    second table invented here.
    """
    costs = DEFAULT_ROUTER_COSTS
    total = STRIP_CUT_COST * len(plan.cuts)
    for link in plan.links:
        span = math.hypot(
            link.to_hole.col - link.from_hole.col, link.to_hole.row - link.from_hole.row
        )
        total += costs.top_jumper_fixed + costs.top_jumper_per_mm * span * board.pitch
    return total


def _build_cost(doc: PerfDocument, lookup: FootprintLookup) -> tuple[int, float]:
    """(connections this placement cannot finish, what BUILDING it would cost).

    :func:`_judge_build`'s first two answers; see there.
    """
    unfinished, cost, _ = _judge_build(doc, lookup)
    return unfinished, cost


def _judge_build(
    doc: PerfDocument, lookup: FootprintLookup
) -> tuple[int, float, RoutedPlacement | None]:
    """(connections this placement cannot finish, what BUILDING it would cost, the route).

    The route is the autorouter's plan with the document it was made on, kept so the winner
    can carry it out (:class:`RoutedPlacement`); None on a board ``striproute`` judges.

    The two numbers a candidate is judged on, from the planner that suits the board.
    Which planner that is, is not a detail: a stripboard is not routed by ``autoroute.py``
    at all -- its copper is subtracted rather than added, and a wire laid on its solder
    side shorts every strip it crosses -- so scoring one with the pad-per-hole router
    ranks candidates by a build process nobody is going to follow, and would happily
    prefer a board ``striproute`` then refuses to wire.

    **THE COPPER ALREADY ON THE BOARD IS TAKEN OFF FIRST, AND THAT IS THE WHOLE POINT.**
    Every arrangement here is asked one question -- what would it cost to build this? -- and
    it is only an answer if all of them are asked it from the same starting board. They were
    not: the baseline is the user's own document, whose copper still fits its own parts, so
    the router found nothing left to do and returned almost nothing; every candidate has
    moved those parts, so its copper is stale and the router priced the whole board again.

    Measured on ``atmega328-relay`` with one part shoved into a corner: the baseline scored
    119 against 936-959 for four arrangements that were all better on every other measure.
    The result was that **autoplace could never move anything on a board that had been
    routed** -- which is every board anybody would think to ask.
    """
    doc = replace(doc, conductors=())
    if board_joins_holes(doc.board):
        plan = plan_joined_board(doc, lookup)
        # Every problem, not only the inseparable pairs: a pin the planner could not find
        # and a strip it could not cut are both "this board cannot be finished as placed",
        # which is what the first number means on the other branch too.
        return len(plan.problems), _strip_build_cost(plan, doc.board), None
    route = plan_autoroute(doc, lookup)
    return route.summary.links_unrouted, route.summary.total_cost, RoutedPlacement(doc, route)


#: What a millimetre of USB cable over the board counts for beside the cost of the wiring,
#: when finished arrangements are compared.
PLUG_IN_WIRE = 0.5


def _pick_best(
    candidates: list[PlacementPlan],
    baseline: PlacementPlan,
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: PlacementOptions,
    mapper: Mapper | None = None,
) -> PlacementPlan:
    """Choose between independent anneals -- by ROUTING each one, when it is worth it.

    HPWL is a proxy, and measuring showed how loose a proxy it is: on the NE555 fixture
    one candidate with 152 mm of HPWL routes for 191, while another with 145 mm routes
    for 209. Half-perimeter cannot see that a shorter net crosses three others, and
    crossings are what turn a solder trace into an insulated wire.

    So rather than tune the proxy, ask the thing that knows. Each candidate is handed to
    the planner that suits the board (:func:`_build_cost`) and scored on what it would
    actually cost to build: connections that could not be made first (a placement that
    cannot be finished is worse than any that can), then the cost of making the rest. It
    is the same relationship as between the router and DRC -- the cheap heuristic
    searches, the expensive truth decides.

    Costs one planning run per restart, which is why ``route_scored_restarts`` bounds it
    rather than the restart count doing so. Falls back to the internal cost when the
    board has no netlist to route, when scoring is turned off, or beyond that bound.

    **What DRC warns cannot be BUILT is ranked ahead of what it costs to route**
    (:attr:`PlacementCost.physical_warnings`). The router knows nothing about a body over the
    edge or a resistor in front of a terminal's mouth, so the routed cost alone kept whatever
    board routed cheapest: on the first real board laid out with this tool the annealer
    found an arrangement with both blocked wire entries cleared, it routed for 812 against
    the original's 726, and the original -- two terminals nobody could push a wire into --
    was handed back as "nothing cheaper to build". Cheaper to route is not cheaper to
    build when the wire cannot go in.
    Every fixture has zero of both, so the ordering there is exactly what it was.

    **On a breadboard a clip shared by two nets outranks even legality**
    (:func:`_shorted_clips`). Nothing can part them, so it is a short, not a board that is
    hard to finish -- and a user's own board with two bodies touching is not legal, which
    let every legal candidate beat it however many clips it shorted: autoplace on a
    breadboard handed back a header standing in a chip's clips.
    """
    ranked = _rank(candidates, baseline, doc, lookup, options, mapper)
    return ranked[0][0]


def _rank(
    candidates: list[PlacementPlan],
    baseline: PlacementPlan,
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: PlacementOptions,
    mapper: Mapper | None = None,
) -> list[tuple[PlacementPlan, bool, RankKey]]:
    """Every candidate and the baseline, best first, each with whether it IS the
    baseline and the key it was ranked by: :func:`_pick_best`'s ranking kept whole, so the
    first is its answer and the rest are the alternatives a person may prefer
    (:func:`plan_placements`). The routed ones carry their route; only the first carries
    the runner-up's cost. Sorting the entries on their keys gives this order again,
    which is what lets two runs be merged (:func:`merge_alternatives`)."""
    legal_first = sorted(
        [*candidates, baseline],
        key=lambda plan: (
            _shorted_clips(plan, doc), not plan.after.is_legal, plan.after.total(options.weights)
        ),
    )
    # Never routed: ranked below everything that was, in the cheap cost's order.
    unrouted_order = [
        (
            plan,
            plan is baseline,
            (
                1, _shorted_clips(plan, doc), 0 if plan.after.is_legal else 1, 0, 0, 0.0,
                plan.after.total(options.weights),
            ),
        )
        for plan in legal_first
    ]
    routable = options.score_with_router and bool(doc.nets)
    if not routable or options.route_scored_restarts <= 0:
        return unrouted_order

    # Only the most promising few are routed: routing is two orders of magnitude more
    # expensive than scoring, and a candidate the cheap cost already ranks last is not
    # going to win on the expensive one.
    shortlist = legal_first[: options.route_scored_restarts]
    if not any(plan is baseline for plan in shortlist):
        # Always routed, however the cheap cost ranked it: it is the promise that the
        # answer is never worse than the board the user already has.
        shortlist = [*shortlist, baseline]
    if len(shortlist) < 2:
        return unrouted_order

    # Each route is independent of the others, so a caller's mapper may run them side by
    # side; the answers come back in the shortlist's order either way.
    judged = (
        [_judge_build(plan.document, lookup) for plan in shortlist]
        if mapper is None
        else list(mapper(_run_judge, [(plan.document, lookup) for plan in shortlist]))
    )
    scored: list[
        tuple[tuple[int, int, int, int, float, float], PlacementPlan, RoutedPlacement | None, float]
    ] = []
    for plan, (unfinished, cost, routed) in zip(shortlist, judged, strict=True):
        scored.append(
            (
                (
                    _shorted_clips(plan, doc),
                    0 if plan.after.is_legal else 1,
                    unfinished,
                    plan.after.physical_warnings,
                    # A USB cable over the board is worth some wire to be rid of.
                    cost
                    + PLUG_IN_WIRE * options.weights.plug * plan.after.plug_mm
                    + _wires_over_in_wire(plan, options),
                    plan.after.total(options.weights),  # Deterministic tie-break.
                ),
                plan,
                routed,
                cost,
            )
        )
    # Sorted on the KEY alone, and stably, so two arrangements that cost the same to build
    # keep the shortlist's own order rather than being compared as objects.
    scored.sort(key=lambda item: item[0])
    runner_up = scored[1][3] if len(scored) > 1 else None
    ranked = [
        (
            replace(
                plan,
                routed=routed,
                route_cost=cost,
                route_unrouted=key[2],
                route_runner_up=runner_up if position == 0 else None,
            ),
            plan is baseline,
            (0, *key),
        )
        for position, (key, plan, routed, cost) in enumerate(scored)
    ]
    # What the shortlist left out follows.
    judged_plans = {id(plan) for _key, plan, _routed, _cost in scored}
    return ranked + [entry for entry in unrouted_order if id(entry[0]) not in judged_plans]


#: What :attr:`PlacementWeights.wire_over` is when wires over parts are minded. Measured on
#: the two ready pedals, three boards, eight seeds each, on the straight part of each wire:
#: some lay over a part on 9 of the 24 layouts at zero, 6 at 4.0 and none at this, for the same
#: wiring cost (534 against 528). At 16.0 the small board got stuck with some again, on 4.
WIRE_OVER = 8.0

#: A wire over a part against wire laid on the board, when routed boards are compared.
WIRE_OVER_IN_WIRE = 2.0


def _worth(plan: PlacementPlan, options: PlacementOptions) -> tuple[bool, int, int, float]:
    """What two finished answers are compared on, in the order ``_pick_best`` ranks by."""
    built = plan.after.total(options.weights) if plan.route_cost is None else (
        plan.route_cost
        + PLUG_IN_WIRE * options.weights.plug * plan.after.plug_mm
        + _wires_over_in_wire(plan, options)
    )
    return not plan.after.is_legal, plan.route_unrouted or 0, plan.after.physical_warnings, built


def _wires_over_in_wire(plan: PlacementPlan, options: PlacementOptions) -> float:
    """What the wires lying over parts are worth in the router's cost, which knows nothing
    of them: at the annealer's weight alone, a board that routed a little cheaper won with
    the footswitch's five wires over the LED."""
    return WIRE_OVER_IN_WIRE * options.weights.wire_over * plan.after.wires_over


def _shorted_clips(plan: PlacementPlan, doc: PerfDocument) -> int:
    """The pairs a breadboard's clips join that nothing can part -- ``strip_conflicts``,
    which on that board is ``breadroute``'s ``cannot-separate`` and ``wrong-rail`` -- and
    zero on every other board, where a cut can part them or there are no strips at all."""
    return plan.after.strip_conflicts if has_breadboard_pattern(doc.board) else 0


def _settle_winner(
    plan: PlacementPlan,
    doc: PerfDocument,
    lookup: FootprintLookup,
    parts: list[_Part],
    scorer: _Scorer,
    movable: list[int],
    original: tuple[int, ...],
    options: PlacementOptions,
) -> PlacementPlan:
    """Tidy the chosen board: hand back every orientation it was turned for nothing, and
    push every connector out to the edge it was left short of.

    Both passes are kept honest by the same arbiter that chose the board in the first
    place: if the planner prefers what the passes changed away from, that is what ships.
    So they can remove a gratuitous rotation and a connector stranded two holes in, and
    neither can cost a connection -- across eight fixtures and eight seeds the rotation
    pass alone took the parts turned from 46 to 27 with the routed cost unchanged.

    Costs one extra planning run on a board that has a netlist, next to the four
    ``_pick_best`` already ran.
    """
    settled_state = _initial_state(plan.document, parts, scorer.strips)
    _settle_rotations(settled_state, scorer, movable, original, options)
    _settle_edges(settled_state, scorer, movable, options)
    state = settled_state
    was = _initial_state(plan.document, parts, scorer.strips)
    if (tuple(state.rot), tuple(state.col), tuple(state.row)) == (
        tuple(was.rot), tuple(was.col), tuple(was.row)
    ):
        return plan

    settled = _plan_from(
        doc, _changes(doc, state), plan.before, scorer.full(state), options,
        plan.iterations, plan.accepted, plan.movable, plan.locked, plan.seed,
    )
    if plan.route_cost is None or plan.route_unrouted is None:
        # Nothing routed this board -- no netlist, or scoring turned off -- so the
        # internal cost is the only measure there is, and _settle_rotations has already
        # guaranteed it did not go up.
        return settled

    unfinished, cost, routed = _judge_build(settled.document, lookup)
    # The same order ``_pick_best`` chose by: what cannot be built outranks what it costs.
    if (unfinished, settled.after.physical_warnings, cost + _wires_over_in_wire(settled, options)) <= (
        plan.route_unrouted,
        plan.after.physical_warnings,
        plan.route_cost + _wires_over_in_wire(plan, options),
    ):
        return replace(
            settled,
            route_cost=cost,
            route_unrouted=unfinished,
            routed=routed,
        )
    return plan


def _plan_from(
    doc: PerfDocument,
    changes: tuple[PlacementChange, ...],
    before: PlacementCost,
    after: PlacementCost,
    options: PlacementOptions,
    iterations: int,
    accepted: int,
    movable: int,
    locked: int,
    seed: int | None,
) -> PlacementPlan:
    label = (
        f"Auto-place {count_noun(len(changes), 'component')}"
        if changes
        else "Auto-place (no change)"
    )
    preview = doc
    if changes:
        payload = MoveComponentsPayload(
            placements=tuple(
                ComponentPlacement(id=c.component_id, anchor=c.to_anchor, rotation=c.to_rotation)
                for c in changes
            ),
            label=label,
        )
        # Built through the real command, not by editing the document here: the preview
        # has to be the document the bus will produce, or "run DRC on the preview" is
        # answering a question about something the user will never see.
        preview = move_components.apply(
            doc, payload, CommandContext(next_id=create_document_id_generator(doc))
        )

    return PlacementPlan(
        document=preview,
        changes=changes,
        before=before,
        after=after,
        weights=options.weights,
        seed=seed,
        iterations=iterations,
        accepted=accepted,
        movable=movable,
        locked=locked,
        label=label,
        route_cost=None,
        route_unrouted=None,
    )


def summarize_changes(plan: PlacementPlan, limit: int = 12, *, board: Board | None = None) -> list[str]:
    """Human-readable moves, for a confirmation dialog or a log.

    Uses hole addresses (``B7``), not coordinates: that is the language the rest of the
    tool and the build guide speak.
    """
    lines: list[str] = []
    for change in plan.changes[:limit]:
        turn = f", turned to {change.to_rotation} deg" if change.rotated else ""
        lines.append(
            f"{change.ref}: {format_hole(change.from_anchor, board)} -> "
            f"{format_hole(change.to_anchor, board)}{turn}"
        )
    if len(plan.changes) > limit:
        lines.append(f"... and {len(plan.changes) - limit} more")
    return lines
