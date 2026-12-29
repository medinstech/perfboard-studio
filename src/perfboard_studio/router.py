"""Connection router (PLAN.md Sec 6).

Ported from the original TypeScript engine (packages/core/src/router.ts).

WHAT THIS IS, AND DELIBERATELY IS NOT.

This is not a press-the-button-and-get-a-finished-board autorouter. Every existing
perfboard tool that promised that produced the complaint the plan quotes: "it routed
most of it and left four connections that were then impossible to finish by hand."
The target here is an interactive assistant: route ONE connection well, fast enough
that dragging a part can re-route what it touched, and be honest when nothing works.

HOW IT DECIDES.

Perfboard offers several physically different ways to join two points, so the router
evaluates each as a candidate strategy and picks the cheapest feasible one. That maps
directly onto the cost table in PLAN.md Sec 6.1:

  solder trace        cheap per step, but orthogonal only, cannot cross other copper
  wired solder trace  same path, plus a spine -- for long runs and current-carrying rails
  bare wire           cheap, straight, but cannot cross other copper
  insulated wire       crosses anything, costs preparation time
  top jumper           last resort: visible, and it occupies component space

THE PART THAT MATTERS MOST.

The solder-trace search puts R5' -- the ~0.6 mm gap to a neighbouring pad of another
net -- into the COST, not into a post-hoc warning. A router that merely avoids illegal
routes produces boards that are legal and unpleasant to solder. A router that prices
the risk produces boards that are legal AND buildable, and that is the whole argument
for this project existing (PLAN.md Sec 6.1).

Deterministic: no clock, no RNG. The same board and request always give the same route.

PORT FIDELITY NOTE. The TypeScript source scans its open list linearly for the lowest
f-score, and which of several equal-f nodes it pops decides which of several equally good
paths comes out -- so the ORDER matters to the golden fixtures, not just the costs. It
pops the earliest-pushed of the lowest f. ``_OpenList`` is a heap keyed on (f, push order),
which pops exactly that node every time; it was a scan here for years on the belief that a
heap breaks ties differently, which a heap on f ALONE does. Every golden route stayed
byte-identical when it changed, which is the only reason to believe it was safe.

...and the scan was not most of the cost either, which was worth measuring first. Autorouting a 100 x 60 board with 60 parts took 6.8 s, and a profile
put the search's own loop at under a tenth of it: the time was in ``_has_foreign_neighbour``
(R5' priced into the search, asked a million times for about two thousand distinct
questions per route) and in building ``"37,12"`` hole-key strings 15.8 million times.
Memoising the first and keying this module's own sets on ``(col, row)`` tuples took the
same board to 4.5 s -- 33% -- with every golden route still byte-identical, which is the
only reason to believe the change was safe.

KNOWN COST-MODEL LIMITATION, kept for the same reason. The spine surcharge is applied
AFTER the search, once the path length is known (see ``_solder_trace_candidate``), so it
is not part of what A* minimises. A long detour that avoids proximity risk can therefore
be chosen over a shorter risky path and only then pick up the surcharge that makes it the
more expensive of the two -- e.g. a 12-step clear detour (12, then +6 spine = 18) beating
a 2-step path with one risk hole (14). Both routes are legal and buildable and the
difference is small, so this is a quality wart rather than a defect.

Expressing it properly means running the search twice -- once bounded to a pure trace's
maximum length, once unbounded -- and comparing the finished candidates. That is a real
improvement and it would change which path some existing routes take, which is exactly
what the golden fixtures exist to detect. It is deliberately NOT done here: the
differential proof against the TypeScript engine is worth more than the last few percent
of route quality, and a caller who needs the shorter route can already pick it out of
``RouteResult.alternatives``.
"""

from __future__ import annotations

import dataclasses
import functools
import heapq
import itertools
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, TypeAlias

from .commands import (
    NewConductor,
    NewLeadBendConductor,
    NewSolderTraceConductor,
    NewWireConductor,
    wire_side,
)
from .connectivity import FootprintLookup, PhysicalNet, extract_physical_nets
from .geometry import (
    FingerCell,
    bridge_needs_spine,
    finger_cells,
    format_hole,
    hole_to_mm,
    holes_under_heads,
    holes_under_line,
    is_inside_board,
    manhattan,
    mounting_head_covers_run,
    neighbors4,
    path_length_mm,
    same_hole,
    segments_touch,
    unusable_holes,
)
from .model import (
    Board,
    BoardSide,
    HoleCoord,
    NetId,
    PerfDocument,
    SolderBuildup,
    SpineSpec,
    contacts_every_path_hole,
    has_component_side_copper,
    is_crossing_blocked,
)
from .occupancy import OccupancyIndex, build_occupancy, stacking_layers
from .wiregauge import wire_gauge_for_current

# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RouterCosts:
    """Per-strategy cost table (PLAN.md Sec 6.1).

    Money is a proxy for a person's real judgement: solder is cheapest for a short
    hop, but nobody drags it twenty pads, so past ``max_pure_solder_trace_pads`` a
    wire wins on cost -- see ``RouterOptions.max_pure_solder_trace_pads``. The R5'
    proximity risk is charged here too, not merely flagged, so the A* search below
    steers around risky ground instead of only reporting it afterwards.
    """

    #: Per hole stepped along a pure solder trace. Cheap: this is the preferred primitive.
    solder_trace_step: float = 1
    #: One-off cost of preparing and laying a wire spine along a trace.
    solder_trace_spine_fixed: float = 6
    bare_wire_fixed: float = 8
    bare_wire_per_mm: float = 0.15
    insulated_wire_fixed: float = 18
    insulated_wire_per_mm: float = 0.2
    top_jumper_fixed: float = 40
    top_jumper_per_mm: float = 0.3
    #: Charged per trace hole that has a different-net pad as an orthogonal neighbour.
    #: This is DRC rule R5' expressed as money instead of a warning, so the search
    #: steers around risky ground instead of merely reporting it afterwards.
    proximity_risk: float = 12
    #: A component's own leg, bent to a nearby hole. Effectively free (PLAN.md Sec 6.1):
    #: there is no wire to cut, strip or dress, and it is already soldered at one end.
    #: Not zero, so that a shorter bend still beats a longer one and the search does not
    #: wander.
    lead_bend_fixed: float = 0.5
    lead_bend_per_mm: float = 0.02
    #: One short insulated jumper carrying a solder trace over something it may not cross.
    #: Cheaper than ``insulated_wire_fixed`` because that prices a whole run -- measuring,
    #: cutting, stripping and dressing a wire across the board -- whereas a hop is a
    #: two-or-three-hole offcut. Pricing them the same would mean a run needing one crossing
    #: might as well be wire end to end, which is the opposite of what a builder wants.
    insulated_hop_fixed: float = 10
    #: One bend in a wire laid along the grid (``RouterOptions.wire_path`` "grid"): a corner
    #: somebody forms with pliers, and one the eye has to follow afterwards. About six
    #: millimetres of bare wire, so the search takes one bend over a long detour and a
    #: straight run over a dog-leg. Unused by a straight wire, which is every golden route.
    wire_bend: float = 1
    #: Per hole a wire laid along the grid passes over that another conductor already lies
    #: across or ends on: what crossing one costs. Kept small, because an insulated wire
    #: crossing another is what insulation is for. Unused when straight.
    wire_over_copper: float = 1
    #: Per step a wire laid along the grid runs ALONG another conductor, on top of it. Two
    #: wires stacked down one row are legal and hide each other completely from above, so
    #: this is priced well past the two bends and two holes of a detour onto a free row --
    #: measured on atmega328-relay, where two insulated wires shared three holes of row 18
    #: at the crossing price alone. Unused when straight.
    wire_along_copper: float = 3
    #: Per hole a wire laid along the grid passes over where something is SOLDERED on the
    #: solder side: a pin, or the end of another conductor. Whatever is soldered there comes
    #: down to its pad -- a lead's trimmed stub, a joint's fillet, the other wire bending
    #: into its hole -- so the wire lying across has to be stacked above it
    #: (``occupancy.stacking_layers``), and the more of them it lies across the taller the
    #: stack gets. Priced at about a one-row detour (two bends and two holes): one joint on
    #: the direct row is still passed over, two are gone round. Measured on every example
    #: and golden board auto-wired: wires lying across a pin 110 -> 44, across another
    #: wire's end 64 -> 29. Unused when straight.
    wire_over_joint: float = 3
    #: Per level of the wire whose end a wire laid along the grid lies across, on top of
    #: ``wire_over_joint``. The wire lying across goes in above it
    #: (``occupancy.stacking_layers``), so lying across a level-5 wire's end makes a level-6
    #: wire -- and ``wire_over_joint`` priced it as lying across a lead. On atmega328-relay
    #: that was the whole tower: PB2 run straight down J4's pin column over the ends of
    #: PB3, PB4 and PB5, three wires already crossing one another, and RELAY_NC across
    #: PB2's end. At one ``wire_over_joint`` per level the stack went 6 -> 4, wires across a
    #: pin 22 -> 13 and across an end 14 -> 6, for 9.7 % more wire and 9 more bends; at a
    #: third of that the stack did not move, and at five thirds it went to 5. An insulated
    #: wire stands at level 1 at the least, so its end costs one level more than a bare
    #: wire's, which is right: one more layer goes over it. Unused when straight.
    wire_over_stack: float = 3
    #: Per hole a wire laid along the grid passes over where a wire ENDS that has to be
    #: above this one -- because it, or a wire that has to be above it, lies across one of
    #: this wire's own ends. Each would then have to be above the other: a loop
    #: (``occupancy.stacking_loops``) that no stacking draws apart and nobody can solder
    #: in any order. Priced like a wire of its own, so the search takes almost any detour
    #: first. Unused when straight.
    wire_into_loop: float = 30
    #: One bend in a SOLDER TRACE. Zero -- which is every golden route, and "balanced" -- is
    #: the original search, to which a run that goes one hole across and one hole down in a
    #: staircase costs exactly what an L of the same length does, so it drew staircases:
    #: 77 one-hole steps in the solder-first routing of the six examples. A trace somebody
    #: drags along a board goes straight and turns where it has to, and a staircase is a
    #: row of extra bridges to make and inspect. Above zero the searches run over (hole,
    #: heading) so a bend can be priced -- see ``_find_turning_trace_path``.
    trace_bend: float = 0
    #: The three below are read only with ``RouterOptions.faces`` "both", on a board with
    #: pads on the component side; every route on one face is priced without them.
    #:
    #: Carrying a trace to the other face through a pinless hole: a via, one more hole to
    #: fill and check. Through a pin of the net it is free -- the lead is soldered on both
    #: faces anyway.
    face_change: float = 3
    #: Per trace step on the face the net does not prefer (``Net.preferred_side``). Past a
    #: hole or two a step costs more than a change, so a route changes face early and
    #: rarely, which is what "GND on the component side" asks for (#14) -- and the face is
    #: still a preference: where it is blocked the route takes the other one.
    off_face_step: float = 2
    #: Once per connection laid with none of its copper on the face its net prefers, on top
    #: of ``off_face_step``. The preference already ranks first among a connection's
    #: candidates (``route_connection``); this carries it into the choices made between
    #: whole plans of a net -- a chain of links against a rail -- which compare prices.
    off_face_link: float = 40
    #: Per trace step on the component side for a net with no preference: that copper is
    #: laid among the fitted parts, with the iron reaching between them.
    component_face_step: float = 0.5
    #: Once per wire laid along the grid on the component side (a ``top-jumper``), on top of
    #: an insulated wire's price: it is dressed between fitted parts, with the iron reaching
    #: past them. Its gain is everything it does NOT lie across -- the solder side's joints,
    #: ends and wires -- which the solder-side wire it competes with is charged for.
    component_face_wire: float = 4
    #: On top of ``proximity_risk``, per risky hole a trace on the component side passes
    #: or ends in. That copper is laid after the parts are fitted (the guide's phase 7):
    #: the iron reaches between bodies to a pad beside another net's pin, and a bridge
    #: there is found last and reworked with the part in the way. Without it a net that
    #: prefers the component side ran a trace into the NE555 board's header, between two
    #: pins of other nets, rather than lay a jumper over the top for 1.6 more.
    component_face_risk: float = 6


DEFAULT_ROUTER_COSTS = RouterCosts()


#: How a wire is laid between its two ends.
#:
#:   "straight"  One straight run, whatever the angle. What the original engine did and what
#:               every golden route records, so it stays the engine's default.
#:   "grid"      Square to the grid, along the rows and columns of holes, with as few bends
#:               as the board allows -- how a person actually dresses wire on perfboard. A
#:               diagonal wire is shorter and is the one thing nobody builds: it crosses
#:               everything near it at an angle, lies across pads it has no business near
#:               (a straight bare wire passed 0.2 mm from a foreign pad on arduino-io-shield)
#:               and turns a finished board into a cat's cradle. A bare wire on the grid lies
#:               over pad centres and is refused where any of them is a pin, a joint or
#:               copper; an insulated one may pass over anything, and is laid square only so
#:               the board can be read.
#: ``"l-bend"``: square along the grid with AT MOST ONE 90-degree bend (straight when the
#:               ends share a row or column, or a single L-corner). Never produces multi-bend
#:               zigzags, matching stiff solid-core / pre-cut hookup wire.
type WirePath = Literal["straight", "l-bend", "grid"]

#: Every :data:`WirePath`, for a caller that has to check a name it was handed. Spelled out
#: rather than read with ``get_args``, which answers an empty tuple for a ``type`` alias.
WIRE_PATHS: tuple[WirePath, ...] = ("straight", "l-bend", "grid")


#: Which faces the router may lay solder on.
#:
#:   "solder"  The solder side only: what the router always did and what every golden route
#:             records, so it stays the engine's default. Except for a net whose
#:             ``preferred_side`` is "top": that net is routed as under "both", and only it.
#:             The per-net choice is the more explicit intent, and a builder who set it and
#:             saw nothing happen until they also found a global switch had been trapped.
#:   "both"    Either face of a board with pads on the component side
#:             (``model.has_component_side_copper``), changing face through a pin of the net
#:             or a via, for every net. Read as "solder" on any other board.
type RouterFaces = Literal["solder", "both"]

#: Every :data:`RouterFaces`, spelled out for the reason :data:`WIRE_PATHS` is.
ROUTER_FACES: tuple[RouterFaces, ...] = ("solder", "both")


#: What the router may do when a connection cannot be made without crossing something that
#: must not be crossed. This is a judgement about the builder, not about the board, so it is
#: theirs to make:
#:
#:   "hop"    Solder trace as far as it goes, and one short insulated jumper over each
#:            obstacle. The default, because it is what someone building by hand does: most
#:            of the run is solder and only the crossing costs a piece of wire.
#:   "wire"   A crossing means a single insulated wire for the whole connection, end to end.
#:            For anyone who would rather run one clean wire than solder up to a jumper.
#:   "refuse" No wire of any kind. Solder traces only, and a connection that needs more is
#:            reported unrouted rather than made with wire the user did not ask for.
type CrossingPolicy = Literal["hop", "wire", "refuse"]

#: Every :data:`CrossingPolicy`, for a caller that has to check a name it was handed --
#: spelled out for the reason :data:`WIRE_PATHS` is.
CROSSING_POLICIES: tuple[CrossingPolicy, ...] = ("hop", "wire", "refuse")


#: How the board is going to be ASSEMBLED, when the builder has decided that in advance.
#:
#: This is a commitment, not a weighting, and the difference is the whole point. A cost
#: table only makes the preferred primitive *cheaper*, so a single awkward pad can still
#: flip one connection to a wire -- on a board where most holes have a neighbour, R5'
#: proximity risk at 12 a hole outweighs an entire bare wire at 8, and the run somebody
#: asked to be solder becomes wire exactly where they were watching. Someone who has said
#: "I am building this with solder traces" is not asking for solder to be favoured; they
#: are telling the tool how the board gets built.
#:
#: So a preference RANKS BEFORE COST: every strategy in the chosen family beats every
#: strategy outside it, however the two are priced. Cost still decides within the family,
#: which is what keeps the search sensible. The other family is reached only when the
#: preferred one cannot make the connection at all -- a crossing it may not pass, a hole it
#: cannot reach -- so "wire for the rest" means the rest that is physically impossible,
#: rather than the rest that happened to score badly.
#:
#:   "solder"     Solder traces, including a run hopped over a crossing with a short
#:                jumper. Wire only where no trace can be made.
#:   "wire"       Wire, for someone assembling with wire.
#:   "lead-bend"  A component's own leg first, then solder, then wire.
type StrategyPreference = Literal["solder", "wire", "lead-bend"]

#: Which family each strategy belongs to. A hopped trace counts as SOLDER: it is a solder
#: run with a two-hole jumper where it had to cross something, and calling that "wire"
#: would mean a preference for solder rejected the very mechanism that lets solder get
#: past an obstacle -- leaving the whole connection to be a wire instead, which is more
#: wire, not less.
_STRATEGY_FAMILY: dict[RouteStrategy, StrategyPreference] = {
    "solder-trace": "solder",
    "solder-trace-wired": "solder",
    "solder-trace-hopped": "solder",
    "lead-bend": "lead-bend",
    "bare-wire": "wire",
    "insulated-wire": "wire",
    "top-jumper": "wire",
}


def _face_rank(candidate: RouteCandidate, preferred: BoardSide | None) -> int:
    """For a net that prefers a face: 0 for a candidate with copper on that face and no pad
    beside another net's (``risk_holes``), 1 for one off the face with none, 2 for any with
    one. 0 for every candidate of a net with no preference, which is every golden route.

    A preference ranks ahead of the style and of price (#14: "a strong preference"), but it
    never buys a warning: a candidate on the face that runs a pad beside another net's ranks
    behind a clean one off it.
    """
    if preferred is None:
        return 0
    if candidate.risk_holes:
        return 2
    return 0 if any(conductor.side == preferred for conductor in candidate.conductors) else 1


def _preference_rank(strategy: RouteStrategy, prefer: StrategyPreference | None) -> int:
    """0 for a strategy the builder committed to, 1 for anything else -- and for a builder
    committed to bending legs, solder before wire, 1 and 2.

    With no preference every strategy ranks 0, so the sort collapses to cost alone and the
    router behaves exactly as it always has -- which is what keeps the golden routes valid.

    "Lead-bend" always SAID "then solder, then wire", and ranked the two alike, leaving the
    order to the cost table: a winding trace with a hop in it once bends were priced came to
    more than a bare wire's 30, and a connection on the NE555 became a wire for a builder who
    had asked for solder second.
    """
    if prefer is None:
        return 0
    family = _STRATEGY_FAMILY.get(strategy)
    if family == prefer:
        return 0
    if prefer == "lead-bend":
        return 1 if family == "solder" else 2
    return 1


@dataclass(frozen=True, slots=True)
class RouterOptions:
    costs: RouterCosts = DEFAULT_ROUTER_COSTS
    #: Beyond this many pads, a pure solder trace is unreliable; a spine gets proposed.
    max_pure_solder_trace_pads: int = 6
    #: Top jumpers are ugly and block component space; off by default.
    allow_top_jumper: bool = False
    #: Whether the router may fold a component's own leg to a nearby hole. Off by
    #: default: it is the cheapest primitive there is, so turning it on changes what the
    #: router produces on the boards the golden fixtures pin, which has to be a decision
    #: somebody makes rather than a silent change.
    allow_lead_bend: bool = False
    #: How far a bent leg may reach, in holes. Past this the unsupported span fatigues and
    #: shorts against its neighbours -- the threshold DRC rule 10 reports on.
    max_lead_bend_holes: int = 4
    #: Search ceiling, so a hopeless request fails fast instead of scanning the board.
    max_expanded_nodes: int = 20000
    #: See :data:`CrossingPolicy`.
    crossing_policy: CrossingPolicy = "hop"
    #: See :data:`StrategyPreference`. ``None`` weighs every strategy purely on cost, which
    #: is what "balanced" means and what every golden route is produced with.
    prefer: StrategyPreference | None = None
    #: How many blocked holes one insulated hop may span. A wire crossing occupies about one
    #: hole and a trace two or three; past that the obstacle is a wall, not something to step
    #: over, and the search should go round it instead.
    max_hop_holes: int = 3
    #: See :data:`WirePath`. Top jumpers stay straight either way: a component-side link is
    #: a straight piece of wire between two holes by definition, and a hop is already square.
    wire_path: WirePath = "straight"
    #: Holes no new conductor may run through, lie across or end in, except where a
    #: connection itself starts or ends: what "wire it again without this wire" keeps clear
    #: (``autoroute.holes_to_avoid``). Walked round exactly like a hole with no pad, and then
    #: checked on every candidate's whole path, so no strategy can take one. Empty by
    #: default, which is every route the goldens record.
    avoid_holes: tuple[HoleCoord, ...] = ()
    #: See :data:`RouterFaces`. A net preferring the component side has both faces under
    #: either value.
    faces: RouterFaces = "solder"


DEFAULT_ROUTER_OPTIONS = RouterOptions()


# ---------------------------------------------------------------------------
# Routing styles -- which primitive the builder actually wants
# ---------------------------------------------------------------------------

#: How this board is going to be built. Not a quality setting: a judgement about the
#: person holding the iron, in the same way ``CrossingPolicy`` is.
#:
#: The cost table encodes ONE opinion about that person, and on a populated board that
#: opinion comes out as wire almost everywhere. Measured on the NE555 fixture with the
#: default table: 4 solder traces and 11 wires. The dominant term is ``proximity_risk``
#: at 12 per hole -- R5', the 0.6 mm gap to a neighbouring pad of another net. That is
#: the right thing to charge (PLAN.md Sec 6.1 argues for exactly it) and at that weight a
#: single risky hole makes a four-step trace dearer than a wire, which on a board where
#: most holes have a neighbour means traces are priced out precisely where they are most
#: wanted.
#:
#: So the weight becomes the user's choice rather than the tool's:
#:
#:   "balanced"    The table as it is, and NO commitment (``prefer`` stays None): every
#:                 primitive weighed on its own cost. Every golden fixture is routed with
#:                 this, so it must not move. NE555: 4 traces, 10 wires.
#:   "solder"      Solder wherever solder reaches. R5' still steers the search and still
#:                 becomes a measurement in the build guide, but it no longer vetoes a
#:                 trace; wire is dear, and a long run gets a spine rather than becoming
#:                 a wire. NE555: all 14 connections are traces (11 plain, 2 spined, 1
#:                 hopped over a crossing) and not one is a wire -- the planner tries
#:                 other net orders for this style, which is what took the hops from 4.
#:   "wire"        For someone who would rather cut and dress wire than drag solder
#:                 along a row of pads. Wire is cheap and traces are not. NE555: 14 wires.
#:   "lead-bend"   Fold the component's own leg wherever it reaches, then solder, then
#:                 wire. The cheapest primitive there is, and the only one the router
#:                 never used to produce at all. NE555: 5 bends and 9 traces.
#:
#: THE COSTS ARE NOT WHAT MAKES THESE HOLD. Every style except "balanced" also sets
#: ``RouterOptions.prefer``, and that is what turns each one from a tendency into a
#: commitment -- see StrategyPreference. Pricing alone left a single awkward pad able to
#: flip a run to wire, which is precisely the complaint these styles existed to answer.
#:
#: NOT a PEP 695 ``type`` alias, and it cannot become one. This name is read at RUN TIME:
#: ``mcp/session.py`` calls ``get_args(RoutingStyle)`` both to list the styles an agent
#: may ask for and to check the one it did. ``get_args`` of a ``type`` alias returns an
#: empty tuple, so the modern spelling would leave the list empty and refuse every style
#: on the surface -- silently, since neither call raises.
RoutingStyle: TypeAlias = Literal["balanced", "solder", "wire", "lead-bend"]  # noqa: UP040


#: What a bend in a trace costs in the two styles that lay long traces -- see
#: ``RouterCosts.trace_bend``. One hole's worth: a bend is taken over a detour of two holes
#: and a staircase never beats an L of the same length.
TRACE_BEND_FOR_SOLDER_STYLES: float = 1

#: What a short insulated hop costs in those two styles, against the 10 of every other.
#:
#: Pricing bends made a long winding trace dearer than a short one with a hop in it, so on
#: its own it bought straightness with jumpers -- 46 of them became 54 across the examples,
#: for a builder who chose solder to have fewer. A hop at 16 gives most of them back.
#: MEASURED over the six examples and the NE555, solder style, against no bend price and
#: hops at 10: bends 273 -> 186, trace length 1306 -> 1335 holes, jumpers 46 -> 49, nothing
#: unrouted. At 20 the jumpers were 45 but the traces 6% longer; the user chose this middle.
HOP_FOR_SOLDER_STYLES: float = 16


def costs_for_style(style: RoutingStyle) -> RouterCosts:
    """The cost table for a routing style. ``balanced`` is the defaults, untouched."""
    if style == "solder":
        return RouterCosts(
            # Still charged, so the search prefers a clear row to a risky one and the
            # guide still turns each risky hole into an isolation measurement. Just no
            # longer enough to lose to a wire on its own.
            proximity_risk=2,
            bare_wire_fixed=30,
            insulated_wire_fixed=40,
            solder_trace_spine_fixed=4,
            trace_bend=TRACE_BEND_FOR_SOLDER_STYLES,
            insulated_hop_fixed=HOP_FOR_SOLDER_STYLES,
        )
    if style == "wire":
        return RouterCosts(
            solder_trace_step=4,
            bare_wire_fixed=3,
            insulated_wire_fixed=6,
            solder_trace_spine_fixed=12,
        )
    if style == "lead-bend":
        return RouterCosts(
            proximity_risk=2,
            bare_wire_fixed=30,
            insulated_wire_fixed=40,
            trace_bend=TRACE_BEND_FOR_SOLDER_STYLES,
            insulated_hop_fixed=HOP_FOR_SOLDER_STYLES,
        )
    return DEFAULT_ROUTER_COSTS


def options_for_style(
    style: RoutingStyle, base: RouterOptions = DEFAULT_ROUTER_OPTIONS
) -> RouterOptions:
    """``base`` with the style's costs and the flags that style implies.

    Kept as one function so a caller cannot pick up the cheap-solder costs and forget the
    longer pure-trace limit that makes them usable, which would produce a board full of
    spines nobody asked for.
    """
    costs = costs_for_style(style)
    if style == "solder":
        # Solder-first means a long run stays a trace instead of turning into a wire. Past
        # ``max_pure_solder_trace_pads`` it gets a spine, which is what a long rail wants
        # anyway (Sec 6.2) and what DRC asks for at the same length. These two styles used
        # to raise the limit to 20, so the sweep's favourite plan on four of the seven
        # example boards came back with pure runs DRC then called too long (and, on
        # phenolic, a risk to the pads): 17 warnings on the NE555 from pressing Auto-wire.
        # The limit is DRC's, in every style (``test_every_style_keeps_drc_pure_trace_limit``).
        #
        # `prefer` is what makes the menu item mean what it says. Without it this was
        # "solder trace where it happens to be cheapest", and the costs below only tilted
        # the odds -- so a single pad next to another net could still turn the run somebody
        # asked to be solder into a wire. With it, a trace loses only to being impossible.
        return dataclasses.replace(base, costs=costs, prefer="solder")
    if style == "lead-bend":
        return dataclasses.replace(
            base,
            costs=costs,
            allow_lead_bend=True,
            prefer="lead-bend",
        )
    if style == "wire":
        return dataclasses.replace(base, costs=costs, prefer="wire")
    # "balanced" alone leaves `prefer` unset, and that IS what balanced means: no
    # commitment has been made, so every primitive is weighed on its own cost. It is also
    # what every golden route is produced with, so this branch must stay a no-op.
    return dataclasses.replace(base, costs=costs)

# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

type RouteStrategy = Literal[
    "solder-trace",
    "solder-trace-wired",
    "lead-bend",
    "bare-wire",
    "insulated-wire",
    "top-jumper",
    #: Solder trace with one or more short insulated jumpers where it has to cross something.
    #: Several conductors in one candidate -- which RouteCandidate.conductors has always been
    #: a tuple for.
    "solder-trace-hopped",
]


@dataclass(frozen=True, slots=True)
class RouteCandidate:
    strategy: RouteStrategy
    conductors: tuple[NewConductor, ...]
    cost: float
    #: Why this came out the way it did. Surfaced in the UI and reused by the guide.
    explanation: str
    #: Trace holes that sit next to a different net -- these become measurement steps.
    risk_holes: tuple[HoleCoord, ...]


@dataclass(frozen=True, slots=True)
class RouteResult:
    ok: bool
    best: RouteCandidate | None = None
    #: Every feasible strategy, cheapest first. Lets the UI offer "use a wire instead".
    alternatives: tuple[RouteCandidate, ...] = ()
    #: Populated only when nothing was feasible. Never fails silently.
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class RouteRequest:
    #: Trailing underscore: ``from`` is a Python keyword.
    from_: HoleCoord
    to: HoleCoord
    #: Net being routed. Holes already on this net are free to pass through.
    net_id: NetId | None = None
    buildup: SolderBuildup | None = None
    #: Holes the SCHEMATIC intends to be this same net, whether or not the board joins
    #: them yet -- normally every pin hole of the net (``ratsnest.NetRatsnest.pin_holes``).
    #:
    #: Without this, the router can only see PHYSICAL nets, so every unrouted pin of the
    #: very net being routed looks like foreign copper: passing beside one is charged R5'
    #: proximity risk and passing through one is forbidden outright. Both are wrong, and
    #: together they rule out the standard perfboard technique -- run a rail along the row
    #: and let it pick up each pin on the way (PLAN.md Sec 6.2). Supplying these holes
    #: says "this ground is mine", which makes the rail both legal and cheap.
    #:
    #: Empty by default, so a caller that does not supply it gets exactly the
    #: point-to-point behaviour the golden fixtures pin down.
    net_holes: tuple[HoleCoord, ...] = ()
    #: ``(component_id, pin_number)`` of the pin at ``from_``, when there is one. Only the
    #: caller knows it, and only a lead bend needs it: it is that component's leg being
    #: folded, so the conductor has to name whose. None means no lead bend is offered.
    from_pin: tuple[str, str] | None = None


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def route_connection(
    doc: PerfDocument,
    lookup: FootprintLookup,
    request: RouteRequest,
    options: RouterOptions = DEFAULT_ROUTER_OPTIONS,
    *,
    best_only: bool = False,
) -> RouteResult:
    """Every way from one hole to another, cheapest first.

    ``best_only`` is for a caller that reads ``best`` and nothing else: ``best`` is the same,
    and a trace that would cost more than a wire already found may be missing from
    ``alternatives``.
    """
    from_ = request.from_
    to = request.to

    if not is_inside_board(from_, doc.board) or not is_inside_board(to, doc.board):
        return RouteResult(ok=False, alternatives=(), reason="Endpoint is outside the board.")
    dead = _dead_hole_keys(doc)
    for endpoint in (from_, to):
        # Refused here rather than routed around, because there is nothing to route TO: a
        # finger has no bore and a bore has taken the pad, so no conductor of any kind can
        # be soldered at that end. The answer is to move the part, which is placement.
        if _key(endpoint) in dead:
            return RouteResult(
                ok=False,
                alternatives=(),
                reason=(
                    f"{format_hole(endpoint, doc.board)} has no pad to solder to — a mounting bore or "
                    f"an edge-connector finger is there. Move the part."
                ),
            )
    if same_hole(from_, to):
        return RouteResult(ok=False, alternatives=(), reason="Start and end are the same hole.")

    candidates = _candidates(doc, lookup, request, options, dead, best_only=best_only)
    candidates.extend(_rail_candidates(doc, lookup, request, options, dead, best_only=best_only))
    policy = options.crossing_policy
    # PREFERENCE RANKS BEFORE COST. With no preference this is the cost sort it has always
    # been (every rank is 0); with one, the family the builder committed to wins outright
    # and cost only decides within it. See StrategyPreference for why a cost table alone
    # cannot express "I am assembling this board with solder traces".
    preferred = _net_preferred_side(doc, request.net_id)
    candidates.sort(
        key=lambda c: (
            _face_rank(c, preferred),
            _preference_rank(c.strategy, options.prefer),
            c.cost,
            c.strategy,
        )
    )
    if not candidates:
        refused = (
            " No wire is allowed by the current crossing policy, so only a solder trace was "
            "tried."
            if policy == "refuse"
            else " Every strategy was blocked — try moving a part, or allow a top jumper."
        )
        return RouteResult(
            ok=False,
            alternatives=(),
            reason=f"No route found from {format_hole(from_, doc.board)} to {format_hole(to, doc.board)}.{refused}",
        )
    best = candidates[0]
    return RouteResult(ok=True, best=best, alternatives=tuple(candidates))


def _candidates(
    doc: PerfDocument,
    lookup: FootprintLookup,
    request: RouteRequest,
    options: RouterOptions,
    dead: frozenset[tuple[int, int]],
    *,
    best_only: bool = False,
) -> list[RouteCandidate]:
    """Every strategy's way from ``request.from_`` to ``request.to``, unsorted. For
    ``best_only`` see :func:`route_connection`."""
    from_ = request.from_
    to = request.to
    avoided = _avoided_keys(options, from_, to)
    ctx = _route_context(doc, lookup, request, options, dead | avoided)

    buildup: SolderBuildup = request.buildup if request.buildup is not None else "normal"
    # An end under its own part's body on the solder side -- a part turned over onto it,
    # on a board with copper on both -- can be reached only from the component side, so the
    # connection is given both faces whatever the options say.
    two_faces = _two_faces(options, doc, request.net_id) or (
        has_component_side_copper(doc.board)
        and not (_pad_open(ctx, from_, 0) and _pad_open(ctx, to, 0))
    )
    # What may be used when solder alone cannot get there is the BUILDER's decision, so it is
    # read from the options rather than assumed -- see CrossingPolicy.
    policy = options.crossing_policy

    def usable(*found: RouteCandidate | None) -> list[RouteCandidate]:
        kept = [c for c in found if c is not None and not _lands_on_a_closed_pad(ctx, c)]
        if two_faces:
            kept = [_off_face(ctx, c) for c in kept]
        return [c for c in kept if not _touches(c, avoided)] if avoided else kept

    def wires() -> list[RouteCandidate]:
        if policy == "refuse":
            return []
        if options.wire_path == "grid":
            wire = _grid_wire_candidate
        elif options.wire_path == "l-bend":
            wire = _l_bend_wire_candidate
        else:
            wire = _straight_wire_candidate
        found = [wire(ctx, from_, to, "bare-wire"), wire(ctx, from_, to, "insulated-wire")]
        if two_faces and options.wire_path in ("grid", "l-bend"):
            found.append(
                _component_side_wire_candidate(
                    doc,
                    lookup,
                    ctx,
                    from_,
                    to,
                    max_bends=1 if options.wire_path == "l-bend" else None,
                )
            )
        if options.allow_top_jumper:
            found.append(_straight_wire_candidate(ctx, from_, to, "top-jumper"))
        if options.wire_path != "grid" and any(c is not None and _is_under_a_head(ctx, c) for c in found):
            # No straight wire and no L clears the screw, so one laid along the grid is let in.
            round_it = _route_context(
                doc, lookup, request, dataclasses.replace(options, wire_path="grid"), dead | avoided)
            found += [_grid_wire_candidate(round_it, from_, to, "bare-wire"),
                      _grid_wire_candidate(round_it, from_, to, "insulated-wire")]
        return usable(*found)

    def traces(ceiling: float) -> list[RouteCandidate]:
        found = usable(
            _two_face_trace_candidate(ctx, from_, to, buildup, ceiling)
            if two_faces
            else _solder_trace_candidate(ctx, from_, to, buildup, ceiling)
        )
        if policy == "hop":
            if by_cost and found:
                ceiling = min(ceiling, found[0].cost + _COST_SLACK)
            found.extend(usable(_hopping_trace_candidate(ctx, from_, to, buildup, ceiling)))
        return found

    # MEASURED. On a full board nearly all of the time the traces take went into ways round
    # it that no one would take: 33 holes for pins 7 apart, where a wire was cheaper all
    # along. A caller that reads only the best has the search stop once nothing it could
    # still find would be cheaper than what is in hand, and a family the builder ranks lower
    # is not looked for at all once there is one of a higher (``_preference_rank``). Not for
    # a net with a face of its own, which ranks before both.
    by_cost = best_only and _net_preferred_side(doc, request.net_id) is None
    bends = usable(_lead_bend_candidate(ctx, from_, to) if options.allow_lead_bend else None)
    if by_cost and options.prefer in ("solder", "lead-bend"):
        if bends and options.prefer == "lead-bend":
            return bends
        soldered = traces(math.inf)
        return soldered or [*bends, *wires()]
    wired = wires()
    if by_cost and options.prefer == "wire" and wired:
        return wired
    others = [*bends, *wired]
    ceiling = min((c.cost for c in others), default=math.inf) + _COST_SLACK
    return [*traces(ceiling if by_cost else math.inf), *others]


#: What two prices of one path may differ by for being added up in another order.
_COST_SLACK = 1e-6


#: How many of a rail's fingers a connection tries to reach, nearest first. Each is a whole
#: route search, and past the nearest few a farther finger is a longer route to the same
#: copper.
RAIL_TARGETS = 3


@dataclass(frozen=True, slots=True)
class _RailEnd:
    """One end of a connection whose copper already holds solder on outside fingers: the
    fingers it can be reached at, and the other end, which goes to them."""

    start: HoleCoord
    from_pin: tuple[str, str] | None
    #: Each finger of that copper, and the face its solder is on.
    fingers: tuple[tuple[FingerCell, BoardSide], ...]
    #: Every hole that copper already holds, by this module's key.
    holes: frozenset[tuple[int, int]]


def _rail_candidates(
    doc: PerfDocument,
    lookup: FootprintLookup,
    request: RouteRequest,
    options: RouterOptions,
    dead: frozenset[tuple[int, int]],
    *,
    best_only: bool = False,
) -> list[RouteCandidate]:
    """Ways to reach the rail an end of this connection is already joined to, the way a
    pin of it would be reached: a route from the other end to the hole beside one of its
    fingers, and the bridge from that hole onto the finger -- or no bridge where the hole is
    already on the rail's copper. Never another net's rail: only the copper the end is
    physically on counts, so a rail of the net nothing has joined yet is not this one.

    Nothing on a board without solder on a finger, which is every golden route."""
    cells = finger_cells(doc)
    if not cells:
        return []
    out: list[RouteCandidate] = []
    for end in _rail_ends(doc, lookup, request, cells):
        tried: set[tuple[int, int]] = set()
        for cell, side in sorted(
            end.fingers,
            key=lambda f: (manhattan(end.start, f[0].beside), f[0].cell.col, f[0].cell.row, f[1]),
        ):
            beside = cell.beside
            if _key(beside) in tried:
                continue
            if len(tried) == RAIL_TARGETS:
                break
            tried.add(_key(beside))
            if _key(beside) in dead:
                continue
            bridge = (
                None
                if _key(beside) in end.holes
                else _bridge(doc, options, cell, side, request.net_id)
            )
            if same_hole(end.start, beside):
                if bridge is not None:
                    out.append(_bridged(_bare_bridge(cell, doc), bridge, cell, doc))
                continue
            sub = RouteRequest(
                from_=end.start,
                to=beside,
                net_id=request.net_id,
                buildup=request.buildup,
                net_holes=request.net_holes,
                from_pin=end.from_pin,
            )
            out.extend(
                _bridged(c, bridge, cell, doc) if bridge is not None else c
                for c in _candidates(doc, lookup, sub, options, dead, best_only=best_only)
            )
    return out


def _rail_ends(
    doc: PerfDocument, lookup: FootprintLookup, request: RouteRequest, cells: dict[str, FingerCell]
) -> list[_RailEnd]:
    """The ends of this connection that are on copper with solder on a finger."""
    nets = extract_physical_nets(doc, lookup)

    def net_of(hole: HoleCoord) -> PhysicalNet | None:
        return next((n for n in nets if any(same_hole(node.hole, hole) for node in n.nodes)), None)

    # ``finger_cells`` speaks geometry's ``hole_key`` across the module boundary; this
    # module's sets are keyed on coordinates (``_key``), so the cells are too, once.
    by_hole = {_key(cell.cell): cell for cell in cells.values()}
    ends: list[_RailEnd] = []
    near, far = net_of(request.from_), net_of(request.to)
    for railed, start, from_pin in ((far, request.from_, request.from_pin), (near, request.to, None)):
        if railed is None or (near is not None and far is not None and near.id == far.id):
            continue
        fingers = tuple(
            (by_hole[_key(node.hole)], node.side)
            for node in railed.nodes
            if _key(node.hole) in by_hole
        )
        if fingers:
            ends.append(
                _RailEnd(
                    start=start,
                    from_pin=from_pin,
                    fingers=fingers,
                    holes=frozenset(_key(node.hole) for node in railed.nodes),
                )
            )
    return ends


def _bridge(
    doc: PerfDocument, options: RouterOptions, cell: FingerCell, side: BoardSide, net_id: NetId | None
) -> tuple[NewSolderTraceConductor, float]:
    """The run from the hole beside a finger onto it, on the rail's face, and its price: a
    solder step, and a spine where the gap is wider than solder spans
    (``geometry.bridge_needs_spine``) -- which it is on every stock board."""
    costs = options.costs
    needs_spine = bridge_needs_spine(cell, doc.board)
    conductor = NewSolderTraceConductor(
        path=(cell.beside, cell.cell),
        spine=SpineSpec(material="tinned-copper", gauge=0.6) if needs_spine else None,
        net_id=net_id,
        kind="solder-trace-wired" if needs_spine else "solder-trace",
        side=side,
    )
    cost = costs.solder_trace_step + (costs.solder_trace_spine_fixed if needs_spine else 0.0)
    return conductor, cost


def _bare_bridge(cell: FingerCell, doc: PerfDocument) -> RouteCandidate:
    """A connection whose end is the very hole beside the finger: nothing to route."""
    return RouteCandidate(
        strategy="solder-trace",
        conductors=(),
        cost=0.0,
        explanation=f"{format_hole(cell.beside, doc.board)} is beside the rail.",
        risk_holes=(),
    )


def _bridged(
    candidate: RouteCandidate,
    bridge: tuple[NewSolderTraceConductor, float],
    cell: FingerCell,
    doc: PerfDocument,
) -> RouteCandidate:
    conductor, cost = bridge
    strategy = candidate.strategy
    if not candidate.conductors:
        strategy = conductor.kind
    return dataclasses.replace(
        candidate,
        strategy=strategy,
        conductors=(*candidate.conductors, conductor),
        cost=candidate.cost + cost,
        explanation=(
            f"{candidate.explanation} Then bridged onto the rail at "
            f"{format_hole(cell.cell, doc.board)}"
            + (" over a wire spine, across the gap to the finger." if conductor.spine else ".")
        ),
    )

def relay_grid_wire(
    doc: PerfDocument,
    lookup: FootprintLookup,
    request: RouteRequest,
    kind: Literal["bare-wire", "insulated-wire"],
    path: tuple[HoleCoord, ...],
    options: RouterOptions,
) -> RouteCandidate | None:
    """The same wire laid again on ``doc``, when that is cheaper than ``path`` is there.

    ``doc`` is the board WITHOUT the wire, holding everything laid after it. A wire laid
    early in a plan was priced against the board as it was then, and the ends of the wires
    laid after it -- the joints it should have kept clear of, the loops lying across them
    would close -- did not exist yet; laid again against the finished plan it is priced on
    what is really there (``autoroute._relay_wires``). The same search and the same prices
    as ``route_connection``. None unless the new path is strictly cheaper than ``path``
    priced on the same board, so a tie never moves a wire and a pass always ends.
    """
    avoided = _avoided_keys(options, request.from_, request.to)
    ctx = _route_context(doc, lookup, request, options, _dead_hole_keys(doc) | avoided)
    bare = kind == "bare-wire"
    per_mm = ctx.opts.costs.bare_wire_per_mm if bare else ctx.opts.costs.insulated_wire_per_mm
    current_cost = _grid_path_cost(ctx, path, bare=bare, per_mm=per_mm)
    if options.wire_path == "l-bend":
        found_l = _find_l_bend_wire_path(ctx, request.from_, request.to, bare=bare, per_mm=per_mm)
        if found_l is None or found_l[1] >= current_cost:
            return None
        candidate = _l_bend_wire_candidate(ctx, request.from_, request.to, kind)
    else:
        found = _find_grid_wire_path(ctx, request.from_, request.to, bare=bare, per_mm=per_mm)
        if found is None or found[1] >= current_cost:
            return None
        candidate = _grid_wire_candidate(ctx, request.from_, request.to, kind)
    if candidate is not None and avoided and _touches(candidate, avoided):
        return None
    return candidate


def _avoided_keys(
    options: RouterOptions, from_: HoleCoord, to: HoleCoord
) -> frozenset[tuple[int, int]]:
    """``RouterOptions.avoid_holes`` in this module's key, less the connection's own ends.

    The ends are excepted because they are where the connection has to arrive: a pin the
    wire being replaced was soldered to is still a pin of the net, and keeping clear of it
    would leave nothing to wire to.
    """
    if not options.avoid_holes:
        return frozenset()
    return frozenset(_key(hole) for hole in options.avoid_holes) - {_key(from_), _key(to)}


def _touches(candidate: RouteCandidate, keys: frozenset[tuple[int, int]]) -> bool:
    """Whether any conductor of ``candidate`` runs through, lies across or ends in ``keys``."""
    return any(
        key in keys
        for conductor in candidate.conductors
        for start, stop in zip(conductor.path, conductor.path[1:], strict=False)
        for key in _keys_under_line(start, stop)
    )


def _route_context(
    doc: PerfDocument,
    lookup: FootprintLookup,
    request: RouteRequest,
    options: RouterOptions,
    dead: frozenset[tuple[int, int]],
) -> _RouteContext:
    """Everything one connection's searches ask of the board, worked out once."""
    from_ = request.from_
    to = request.to
    occupancy = build_occupancy(doc, lookup)
    net_at = _build_net_index(doc, lookup)
    blocked_segments = _blocked_segments(doc)
    two_faces = _two_faces(options, doc, request.net_id)
    return _RouteContext(
        doc=doc,
        occupancy=occupancy,
        net_at=net_at,
        opts=options,
        own_net_id=request.net_id,
        net_holes=frozenset(_key(hole) for hole in request.net_holes),
        declared_own_nets=frozenset(
            net_id for net_id in (net_at(hole) for hole in request.net_holes) if net_id is not None
        ),
        blocked_segments=blocked_segments,
        swept_blocked_holes=_trace_blocked_holes(doc),
        wire_joint_holes=_wire_joint_holes(doc),
        unusable_holes=dead,
        under_heads=frozenset(_key(hole) for hole in holes_under_heads(doc)),
        opts_from_pin=request.from_pin,
        wire_gauge_awg=_declared_wire_gauge(doc, request.net_id),
        segment_cells=(
            _segment_cells(blocked_segments) if options.wire_path == "grid" else {}
        ),
        covered_holes=_covered_holes(doc) if options.wire_path == "grid" else frozenset(),
        covered_steps=_covered_steps(doc) if options.wire_path == "grid" else frozenset(),
        joint_holes=(
            _joint_holes(doc, occupancy) if options.wire_path == "grid" else frozenset()
        ),
        loop_holes=_loop_holes(doc, from_, to) if options.wire_path == "grid" else frozenset(),
        end_levels=(
            _end_levels(doc, lookup) if options.wire_path == "grid" and options.costs.wire_over_stack else {}
        ),
        preferred_side=_net_preferred_side(doc, request.net_id) if two_faces else None,
        swept_any_face=_trace_blocked_holes(doc, any_face=True) if two_faces else frozenset(),
    )



def _declared_wire_gauge(doc: PerfDocument, net_id: NetId | None) -> int | None:
    """The gauge to write on this net's wires, or None if the net declares no current.

    Only a DECLARED current chooses a gauge. A net that says nothing gets None, not AWG 24:
    the file then records exactly what it always recorded, and the build guide still prints
    AWG 24 for it, from the same function it would have used anyway.
    """
    if net_id is None:
        return None
    for net in doc.nets:
        if net.id == net_id:
            return None if net.current_a is None else wire_gauge_for_current(net.current_a)
    return None


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _RouteContext:
    doc: PerfDocument
    occupancy: OccupancyIndex
    #: Physical net id occupying a hole's solder side, if any.
    net_at: Callable[[HoleCoord], str | None]
    opts: RouterOptions
    own_net_id: NetId | None
    #: Hole keys of ``RouteRequest.net_holes``. Empty for a plain point-to-point request.
    net_holes: frozenset[tuple[int, int]] = frozenset()
    #: Segments of existing conductors that may not be crossed, on the solder side.
    #: Checked geometrically, because occupancy is per HOLE and two runs cross between holes
    #: (see geometry.segments_touch) -- which is how the router used to produce boards with
    #: bare wires lying across each other that DRC then reported as clean.
    blocked_segments: tuple[tuple[HoleCoord, HoleCoord], ...] = ()
    #: Hole keys those segments sweep across, including the ones a wire merely passes over.
    #: Precomputed so the trace search can reject them in constant time.
    swept_blocked_holes: frozenset[tuple[int, int]] = frozenset()
    #: Holes where an insulated wire or a top jumper is soldered down. See
    #: :func:`_wire_joint_holes` for why neither of the two sets above contains them.
    wire_joint_holes: frozenset[tuple[int, int]] = frozenset()
    #: Holes nothing can be soldered into at all -- a mounting bore has taken the pad, or
    #: an edge-connector finger is solid copper with no bore. See geometry.unusable_holes,
    #: which is the same set drc.py reports a run on as an error.
    unusable_holes: frozenset[tuple[int, int]] = frozenset()
    #: The holes a screw head covers: :data:`UNDER_HEAD_COST`.
    under_heads: frozenset[tuple[int, int]] = frozenset()
    #: Physical net ids those declared holes already sit in -- precomputed here rather
    #: than rediscovered per neighbour, since the set is fixed for the whole search.
    declared_own_nets: frozenset[str] = frozenset()
    #: See ``RouteRequest.from_pin``.
    opts_from_pin: tuple[str, str] | None = None
    #: The gauge every wire laid for this net is written with: the one the build guide
    #: would cut for the current the net declares (``wiregauge.wire_gauge_for_current``),
    #: stored so the document says what was planned and DRC's ``current-capacity`` rule can
    #: notice when the net later outgrows it. None when the net declares no current, which
    #: leaves every such wire exactly as the golden routes record it.
    wire_gauge_awg: int | None = None
    #: The nets that count as "ours" for a given pair of endpoints, worked out once.
    #:
    #: MEASURED, not guessed at. Routing a 100 x 60 board with 60 parts spent 9 of its 19
    #: seconds inside ``_has_foreign_neighbour``, which was rebuilding this set -- two
    #: net lookups and a set construction -- on each of a million calls, for a value that
    #: cannot change during a search. The cache is a plain dict on a frozen dataclass,
    #: which is legal and is the point: the context is immutable, the memo is not part of
    #: what it means.
    endpoint_own_nets: dict[tuple[int, int, int, int], frozenset[str]] = field(
        default_factory=dict
    )
    #: Whether a hole is risky, for a given pair of endpoints. Same reasoning and the same
    #: measurement: for a fixed search the answer depends only on the hole, the net index
    #: and the endpoints, none of which move -- and A* asks about the same hole once per
    #: neighbour that leads to it. The million calls above were about 2,000 distinct
    #: questions per search, asked over and over.
    risky_holes: dict[tuple[int, int, int, int, int, int], bool] = field(default_factory=dict)
    #: The nets on the copper beside a hole that are not declared this net's own, with where.
    nets_beside: dict[tuple[int, int], tuple[tuple[tuple[int, int], str], ...]] = field(
        default_factory=dict
    )
    #: Whether a solder trace may pass through a hole (``_is_traversable_by_trace``), by
    #: hole. Fixed for the life of the context like the two above, and asked by every
    #: search this context runs -- the plain trace, the hopping one -- once per neighbour
    #: that leads to the hole: 880,000 questions in one auto-place of atmega328-relay.
    traversable: dict[tuple[int, int], bool] = field(default_factory=dict)
    #: For a wire laid along the grid: which of ``blocked_segments`` have a bounding box
    #: covering each hole, so a step between two neighbours is tested against the few
    #: segments near it rather than every one on the board. Empty for straight wires.
    segment_cells: dict[tuple[int, int], tuple[int, ...]] = field(default_factory=dict)
    #: For a wire laid along the grid: every hole some solder-side conductor already lies
    #: across or ends on, whatever it is -- see ``RouterCosts.wire_over_copper``.
    covered_holes: frozenset[tuple[int, int]] = frozenset()
    #: ...and every step between two neighbouring holes that one of them already runs along,
    #: smaller hole first -- see ``RouterCosts.wire_along_copper``.
    covered_steps: frozenset[tuple[tuple[int, int], tuple[int, int]]] = frozenset()
    #: For a wire laid along the grid: every hole where something is soldered on the solder
    #: side, a pin or a conductor's end -- see ``RouterCosts.wire_over_joint``.
    joint_holes: frozenset[tuple[int, int]] = frozenset()
    #: For a wire laid along the grid: the tallest stacking level of the wires that end in
    #: each hole on its face -- see ``RouterCosts.wire_over_stack``.
    end_levels: dict[tuple[int, int], int] = field(default_factory=dict)
    #: For a wire laid along the grid: where the wires end that have to be above this one
    #: -- see ``RouterCosts.wire_into_loop`` and :func:`_loop_holes`.
    loop_holes: frozenset[tuple[int, int]] = frozenset()
    #: Whether a step between two neighbouring holes lies across blocked copper, asked once
    #: per step and remembered -- the search asks about the same step from several states.
    blocked_edges: dict[tuple[tuple[int, int], tuple[int, int]], bool] = field(
        default_factory=dict
    )
    #: With both faces in play: the face the net prefers (``Net.preferred_side``), the
    #: holes a bare conductor of EITHER face lies across, and the two-face search's memo of
    #: :func:`_traversable_on_face` by (col, row, face). Unused on one face.
    preferred_side: BoardSide | None = None
    #: The face the grid-wire search lays on: "top" only in the context
    #: :func:`_component_side_wire_candidate` makes, where the sets above are the
    #: component side's.
    wire_face: BoardSide = "bottom"
    swept_any_face: frozenset[tuple[int, int]] = frozenset()
    face_traversable: dict[tuple[int, int, int], bool] = field(default_factory=dict)


#: What a wire pays to lie under a screw head, and along the grid for each hole it does so at:
#: more than any way round. A price and not a refusal, because a pin under a wide washer has
#: to be wired all the same, and DRC's ``mounting-hole-clearance`` says what it costs.
UNDER_HEAD_COST: float = 1000


def _runs_under_a_head(ctx: _RouteContext, path: tuple[HoleCoord, ...]) -> bool:
    return any(mounting_head_covers_run(mount, path, ctx.doc.board) for mount in ctx.doc.mounting_holes)


def _is_under_a_head(ctx: _RouteContext, candidate: RouteCandidate) -> bool:
    return any(_runs_under_a_head(ctx, conductor.path) for conductor in candidate.conductors)


def _dead_hole_keys(doc: PerfDocument) -> frozenset[tuple[int, int]]:
    """``geometry.unusable_holes`` in this module's own (col, row) key.

    Translated once per route rather than per hole, for the reason :func:`_key` exists and
    which ``test_this_module_keys_its_own_sets_on_coordinates_not_strings`` pins: the
    trace search asks about a hole millions of times on a large board, and ``hole_key``'s
    string is the encoding for things that cross a module boundary, not for a hot set.
    """
    return frozenset(
        (int(col), int(row))
        for col, _, row in (key.partition(",") for key in unusable_holes(doc))
    )


@functools.lru_cache(maxsize=1 << 16)
def _keys_under_line(start: HoleCoord, stop: HoleCoord) -> tuple[tuple[int, int], ...]:
    """``holes_under_line`` in this module's key, remembered.

    MEASURED. Every route works out which holes the board's conductors already lie across
    -- ``_trace_blocked_holes``, ``_covered_holes``, ``_loop_holes`` -- from the same few
    hundred segments, and re-laying a plan's wires (``relay_grid_wire``) does it once per
    wire: on atmega328-relay that was 40 000 calls and two thirds of the pass. A segment's
    holes depend on its two ends alone, so they are asked once.
    """
    return tuple(_key(hole) for hole in holes_under_line(start, stop))


def _key(hole: HoleCoord) -> tuple[int, int]:
    """This module's hole key, and deliberately NOT ``geometry.hole_key``.

    MEASURED. The searches below key their closed set, their g-scores and three
    membership sets by hole, and on a 100 x 60 board that was 15.8 million calls to
    ``hole_key`` -- 2.1 seconds of building ``"37,12"`` strings, more than the A* search
    itself spent. A tuple of two ints hashes to the same effect with none of the
    formatting, and nothing here ever needs the key to be readable: these sets are
    internal to one route and never cross a module boundary, which is exactly the
    condition under which the shared string encoding stops earning its keep.

    ``geometry.hole_key`` stays the one encoding for everything that DOES cross one --
    occupancy, connectivity, DRC -- and those have golden output that must not move.
    """
    return (hole.col, hole.row)


def _blocked_segments(doc: PerfDocument) -> tuple[tuple[HoleCoord, HoleCoord], ...]:
    """Every solder-side run of existing conductor that a new one may not cross."""
    segments: list[tuple[HoleCoord, HoleCoord]] = []
    for conductor in doc.conductors:
        if conductor.side != "bottom" or not is_crossing_blocked(conductor):
            continue
        for index in range(len(conductor.path) - 1):
            segments.append((conductor.path[index], conductor.path[index + 1]))
    return tuple(segments)


def _trace_blocked_holes(
    doc: PerfDocument, *, any_face: bool = False
) -> frozenset[tuple[int, int]]:
    """Holes a new solder trace may not use because existing copper lies across them.

    The holes a conductor's `path` LISTS are already blocked by the occupancy index; these are
    the ones it only passes over, which for a wire is everything between its two ends. Kept
    here rather than folded into occupancy because that index's golden output is part of the
    differential proof against the TypeScript engine, and widening it moves three suites at
    once -- see the note in occupancy.build_occupancy.

    With ``any_face``, conductors on either face: on a plated board solder in a hole comes
    out on both pads, so a hole is closed to a trace under a bare wire on either face.
    """
    keys: set[tuple[int, int]] = set()
    for conductor in doc.conductors:
        if (not any_face and conductor.side != "bottom") or not is_crossing_blocked(conductor):
            continue
        for start, stop in itertools.pairwise(conductor.path):
            keys.update(_keys_under_line(start, stop))
    return frozenset(keys)


def _wire_joint_holes(doc: PerfDocument) -> frozenset[tuple[int, int]]:
    """Holes where an insulated wire or a top jumper is soldered to its pad.

    The insulation stops at the two ends: each is a bare solder joint on the solder side,
    exactly like a pin. But neither kind is ``is_crossing_blocked``, so occupancy does not
    block those holes, and a joint that is not also a pin was blocked by nothing at all.
    Two insulated hops meeting on an empty pad (``_emit_trace_run`` lays no trace for a
    one-hole run) left that pad free, and the next net's trace ran straight through it: a
    short that LVS reported and DRC did not. The same hole under a bare wire or a bent lead
    is the same short.

    Every golden route already avoids these holes, which is why blocking them moves none.
    """
    keys: set[tuple[int, int]] = set()
    for conductor in doc.conductors:
        if is_crossing_blocked(conductor) or len(conductor.path) < 2:
            continue
        keys.add(_key(conductor.path[0]))
        keys.add(_key(conductor.path[-1]))
    return frozenset(keys)


def _crosses_existing(ctx: _RouteContext, a: HoleCoord, b: HoleCoord) -> bool:
    """Would a straight run from ``a`` to ``b`` lie across existing uncrossable copper?"""
    return any(
        segments_touch(a, b, start, end) for start, end in ctx.blocked_segments
    )


def _build_net_index(doc: PerfDocument, lookup: FootprintLookup) -> Callable[[HoleCoord], str | None]:
    nets: list[PhysicalNet] = extract_physical_nets(doc, lookup)
    by_hole: dict[tuple[int, int], str] = {}
    for net in nets:
        for node in net.nodes:
            by_hole[_key(node.hole)] = net.id

    def net_at(hole: HoleCoord) -> str | None:
        return by_hole.get(_key(hole))

    return net_at


# ---------------------------------------------------------------------------
# Strategy 1: solder trace, via A* over the 4-neighbour grid
# ---------------------------------------------------------------------------


def _solder_trace_candidate(
    ctx: _RouteContext,
    from_: HoleCoord,
    to: HoleCoord,
    buildup: SolderBuildup,
    ceiling: float = math.inf,
) -> RouteCandidate | None:
    """A trace all the way, or None. One that costs more than ``ceiling`` may be None too."""
    path = _find_solder_trace_path(ctx, from_, to, ceiling)
    if path is None:
        return None

    costs = ctx.opts.costs
    max_pure_solder_trace_pads = ctx.opts.max_pure_solder_trace_pads
    risk_holes = tuple(hole for hole in path if _has_foreign_neighbour(ctx, hole, from_, to))
    step_cost = (len(path) - 1) * costs.solder_trace_step
    # The bends the search priced, priced again here, or the candidates below are compared
    # on a different bill from the one that chose their paths: a trace that went round the
    # long way to stay straight would lose to a hop that the search itself would not take.
    # Nothing at all when bends are free, which keeps every golden cost to the last bit.
    risk_cost = len(risk_holes) * costs.proximity_risk + _bends_of(path) * costs.trace_bend

    needs_spine = len(path) > max_pure_solder_trace_pads
    kind: Literal["solder-trace", "solder-trace-wired"] = (
        "solder-trace-wired" if needs_spine else "solder-trace"
    )
    spine_cost = costs.solder_trace_spine_fixed if needs_spine else 0.0

    conductor: NewConductor = NewSolderTraceConductor(
        path=tuple(path),
        buildup=buildup,
        spine=SpineSpec(material="tinned-copper", gauge=0.6) if needs_spine else None,
        net_id=ctx.own_net_id,
        layer_z=0,
        kind=kind,
        side="bottom",
    )

    parts: list[str] = [
        f"{len(path)} pads from {format_hole(from_, ctx.doc.board)} to {format_hole(to, ctx.doc.board)}"
    ]
    if needs_spine:
        parts.append(
            f"longer than {max_pure_solder_trace_pads} pads, so a tinned-copper spine is "
            "proposed — it drops the resistance by roughly an order of magnitude and makes "
            "the joint repeatable"
        )
    if risk_holes:
        holes_text = ", ".join(format_hole(hole, ctx.doc.board) for hole in risk_holes)
        parts.append(
            f"{len(risk_holes)} pad(s) sit next to a different net ({holes_text}) — check "
            "isolation there after soldering"
        )

    return RouteCandidate(
        strategy=kind,
        conductors=(conductor,),
        cost=step_cost + risk_cost + spine_cost,
        explanation=f"Solder trace: {'; '.join(parts)}.",
        risk_holes=risk_holes,
    )


# ---------------------------------------------------------------------------
# Strategy 1b: solder trace that hops what it may not cross
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Step:
    """One step of a hopping path: where it lands, and whether it got there over an obstacle."""

    hole: HoleCoord
    hopped: bool


def _hopping_trace_candidate(
    ctx: _RouteContext,
    from_: HoleCoord,
    to: HoleCoord,
    buildup: SolderBuildup,
    ceiling: float = math.inf,
) -> RouteCandidate | None:
    """Solder trace most of the way, with a short insulated jumper over each blockage.

    This is how a perfboard actually gets built when two connections have to cross. You do not
    run wire the whole way and you cannot run solder through another net's copper; you solder
    up to the obstacle, bridge it with a scrap of insulated wire, and carry on soldering. The
    result is several conductors for one connection, which ``RouteCandidate.conductors`` has
    always been a tuple to allow.

    Only offered under ``CrossingPolicy`` "hop". Under "wire" the whole run becomes one
    insulated wire instead, and under "refuse" neither is offered and the connection is
    reported unrouted -- the user's call, not the router's.

    One that costs more than ``ceiling`` may be None.
    """
    steps = _find_hopping_path(ctx, from_, to, _hopping_ceiling(ctx.opts, ctx.doc.board, ceiling))
    if steps is None:
        return None
    if not any(step.hopped for step in steps):
        return None  # No obstacle: the plain solder-trace candidate already covers this.
    folded = _fold_end_steps(steps, ctx.opts.max_hop_holes)
    if len(folded) == 2 and len(steps) > 2:
        # The fold left one hop end to end and no solder at all: a short insulated wire from
        # pin to pin, which the insulated-wire candidate already is. Offered here too it
        # would be the same jumper at a second, cheaper price, and filed as solder, so a
        # builder who prefers solder would be handed a wire as if it were a trace. A link
        # the search found as one hop on its own is left as the original engine priced it:
        # the golden routes record it, and the fold is ours.
        return None
    steps = folded

    costs = ctx.opts.costs
    conductors: list[NewConductor] = []
    risk_holes: list[HoleCoord] = []
    cost = 0.0
    hops = 0

    run: list[HoleCoord] = [steps[0].hole]
    for step in steps[1:]:
        if not step.hopped:
            run.append(step.hole)
            continue
        # A hop closes the trace run before it, then jumps.
        cost += _emit_trace_run(ctx, run, buildup, conductors, risk_holes, from_, to)
        hop_from, hop_to = run[-1], step.hole
        conductors.append(
            NewWireConductor(
                path=(hop_from, hop_to),
                kind="insulated-wire",
                side="bottom",
                gauge_awg=ctx.wire_gauge_awg,
                net_id=ctx.own_net_id,
                # Above the copper it steps over, so the 3D view stacks it correctly.
                layer_z=1,
            )
        )
        cost += costs.insulated_hop_fixed + path_length_mm((hop_from, hop_to), ctx.doc.board) * (
            costs.insulated_wire_per_mm
        )
        hops += 1
        run = [step.hole]
    cost += _emit_trace_run(ctx, run, buildup, conductors, risk_holes, from_, to)
    # As for the plain trace: the bends the search priced -- see _solder_trace_candidate.
    cost += _bends_of([step.hole for step in steps]) * costs.trace_bend

    if not conductors:
        return None

    trace_count = sum(1 for c in conductors if c.kind in ("solder-trace", "solder-trace-wired"))
    ends = f"from {format_hole(from_, ctx.doc.board)} to {format_hole(to, ctx.doc.board)}"
    parts = [
        f"solder trace {ends} in {trace_count} run(s), "
        f"with {hops} insulated hop(s) over conductors it may not cross"
        if trace_count
        else f"{'one insulated hop' if hops == 1 else f'{hops} insulated hops'} {ends} "
        "over conductors a solder trace may not cross"
    ]
    if risk_holes:
        holes_text = ", ".join(format_hole(hole, ctx.doc.board) for hole in risk_holes)
        parts.append(
            f"{len(risk_holes)} pad(s) sit next to a different net ({holes_text}) — check "
            "isolation there after soldering"
        )
    return RouteCandidate(
        strategy="solder-trace-hopped",
        conductors=tuple(conductors),
        cost=cost,
        explanation=f"Hopped solder trace: {'; '.join(parts)}.",
        risk_holes=tuple(risk_holes),
    )


def _hopping_ceiling(options: RouterOptions, board: Board, ceiling: float) -> float:
    """How far the hopping search has to look for every candidate up to ``ceiling``.

    ``_fold_end_steps`` can make a candidate cheaper than the path it came from, by the
    solder step at each end. And the search's estimate is of solder steps, so it promises
    nothing where a hop could come cheaper than the steps it stands for."""
    costs = options.costs
    if any(
        costs.insulated_hop_fixed + span * board.pitch * costs.insulated_wire_per_mm
        < span * costs.solder_trace_step
        for span in range(2, options.max_hop_holes + 2)
    ):
        return math.inf
    return ceiling + 2 * (costs.solder_trace_step + costs.proximity_risk + costs.trace_bend)


def _fold_end_steps(steps: list[_Step], max_hop_holes: int) -> list[_Step]:
    """A hop that lands one hole short of an end, in line with it, goes on to the end.

    The search prices a hop and a solder step separately, so it would land a hop beside the
    pin and solder the last hole -- two conductors where one wire does: the builder cuts,
    strips and solders a jumper, then bridges one more pad. On the tour's board that split
    the +9V link into a hop and a one-hole trace and sent the supply round the long way.
    Carrying the hop the one hole further is the same wire a hole longer. Only at the two
    ends, only in a straight line, and only while the hop still flies over no more than
    ``max_hop_holes``. A link that folds into one hop end to end is a short jumper over
    what is in the way: ``_hopping_trace_candidate`` then offers nothing, and the link is
    the insulated-wire candidate, priced as the wire it is. A link the search finds as one
    hop without folding is still offered at the hop's price as well, as the original engine
    offered it: that double price survives only for the differential proof, whose golden
    routes record it.
    """

    def reaches(a: HoleCoord, b: HoleCoord, via: HoleCoord) -> bool:
        in_line = (a.col == via.col == b.col) or (a.row == via.row == b.row)
        between = manhattan(a, via) + manhattan(via, b) == manhattan(a, b)
        return in_line and between and manhattan(a, b) - 1 <= max_hop_holes

    folded = list(steps)
    # ..., X, (hop) H, (step) E  ->  ..., X, (hop) E
    if (
        len(folded) >= 3
        and folded[-2].hopped
        and not folded[-1].hopped
        and reaches(folded[-3].hole, folded[-1].hole, folded[-2].hole)
    ):
        folded = [*folded[:-2], _Step(folded[-1].hole, True)]
    # S, (step) A, (hop) H, ...  ->  S, (hop) H, ...
    if (
        len(folded) >= 3
        and not folded[1].hopped
        and folded[2].hopped
        and reaches(folded[0].hole, folded[2].hole, folded[1].hole)
    ):
        folded = [folded[0], _Step(folded[2].hole, True), *folded[3:]]
    return folded


def _emit_trace_run(
    ctx: _RouteContext,
    run: list[HoleCoord],
    buildup: SolderBuildup,
    conductors: list[NewConductor],
    risk_holes: list[HoleCoord],
    from_: HoleCoord,
    to: HoleCoord,
) -> float:
    """Append one solder-trace conductor for ``run`` and return its cost.

    A run of a single hole is not a conductor -- it is the landing pad of one hop and the
    take-off of the next, which happens when two obstacles sit two holes apart. The pad is
    still joined, by the two wires that meet on it.
    """
    if len(run) < 2:
        return 0.0
    costs = ctx.opts.costs
    risky = [hole for hole in run if _has_foreign_neighbour(ctx, hole, from_, to)]
    risk_holes.extend(risky)
    needs_spine = len(run) > ctx.opts.max_pure_solder_trace_pads
    conductors.append(
        NewSolderTraceConductor(
            path=tuple(run),
            buildup=buildup,
            spine=SpineSpec(material="tinned-copper", gauge=0.6) if needs_spine else None,
            net_id=ctx.own_net_id,
            layer_z=0,
            kind="solder-trace-wired" if needs_spine else "solder-trace",
            side="bottom",
        )
    )
    return (
        (len(run) - 1) * costs.solder_trace_step
        + len(risky) * costs.proximity_risk
        + (costs.solder_trace_spine_fixed if needs_spine else 0.0)
    )


def _find_hopping_path(
    ctx: _RouteContext, from_: HoleCoord, to: HoleCoord, ceiling: float = math.inf
) -> list[_Step] | None:
    """A* over holes where, as well as stepping to a free neighbour, the search may JUMP over
    up to ``max_hop_holes`` blocked ones in a straight line and land on a free hole.

    Separate from ``_find_solder_trace_path`` rather than a flag on it, because that function
    reproduces the TypeScript engine's search exactly and forty-five golden routes depend on
    it doing so. A hop is a different move with a different cost, and bolting it on would put
    the differential proof at risk for no gain.

    Gives up once nothing it could find costs ``ceiling`` or less.
    """
    costs = ctx.opts.costs
    if costs.trace_bend > 0:
        turning = _find_turning_trace_path(ctx, from_, to, hops=True, within=ceiling)
        if turning is not None:
            return turning
    start_key = _key(from_)
    goal_key = _key(to)

    g_score: dict[tuple[int, int], float] = {start_key: 0.0}
    came_from: dict[tuple[int, int], tuple[HoleCoord, bool]] = {}
    open_list = _OpenList(from_, manhattan(from_, to) * costs.solder_trace_step)
    closed: set[tuple[int, int]] = set()
    expanded = 0

    while open_list:
        f, current = open_list.pop()
        if f > ceiling:
            return None
        current_key = _key(current)
        if current_key == goal_key:
            return _reconstruct_steps(came_from, current, from_)
        if current_key in closed:
            continue
        closed.add(current_key)

        expanded += 1
        if expanded > ctx.opts.max_expanded_nodes:
            return None

        g = g_score.get(current_key, math.inf)
        for move_to, hopped, step_cost in _moves_from(ctx, current, from_, to):
            next_key = _key(move_to)
            if next_key in closed:
                continue
            tentative = g + step_cost
            if tentative >= g_score.get(next_key, math.inf):
                continue
            g_score[next_key] = tentative
            came_from[next_key] = (current, hopped)
            open_list.push(move_to, tentative + manhattan(move_to, to) * costs.solder_trace_step)
    return None


def _bends_of(holes: list[HoleCoord]) -> int:
    """How many times a run of holes changes direction -- a hop counting as one straight
    move along its own line."""
    bends = 0
    previous: tuple[int, int] | None = None
    for a, b in itertools.pairwise(holes):
        heading = ((b.col > a.col) - (b.col < a.col), (b.row > a.row) - (b.row < a.row))
        if previous is not None and heading != previous:
            bends += 1
        previous = heading
    return bends


#: A trace's state in the turning search: (col, row, d_col, d_row), the direction it
#: arrived in -- (0, 0) at the start, where no bend has been made yet.
_Heading = tuple[int, int, int, int]


def _find_turning_trace_path(
    ctx: _RouteContext, from_: HoleCoord, to: HoleCoord, *, hops: bool, within: float = math.inf
) -> list[_Step] | None:
    """The trace searches with bends priced (``RouterCosts.trace_bend``): A* over (hole,
    heading), with exactly the moves and costs of ``_find_solder_trace_path`` -- or, with
    ``hops``, of ``_find_hopping_path`` -- plus the bend cost wherever the heading changes.

    Only reached when bends cost something, which no golden route does, so those searches
    keep reproducing the original byte for byte; this one only has to be deterministic,
    which a heap on (f, push order) is. Given four times the node ceiling, because a state
    per heading is up to four per hole; a caller whose search this cannot finish falls back
    to its own, so pricing bends never costs a connection.
    """
    costs = ctx.opts.costs
    bend = costs.trace_bend
    step_cost = costs.solder_trace_step
    goal = _key(to)
    start: _Heading = (from_.col, from_.row, 0, 0)
    g_score: dict[_Heading, float] = {start: 0.0}
    came_from: dict[_Heading, tuple[_Heading, bool]] = {}
    heap: list[tuple[float, int, _Heading]] = [(manhattan(from_, to) * step_cost, 0, start)]
    pushed = 1
    closed: set[_Heading] = set()
    expanded = 0
    ceiling = ctx.opts.max_expanded_nodes * 4
    # A hole is left once for every heading it was reached in, and what leads out of it does
    # not depend on the heading: only the bend's price does. Worked out once per hole, with
    # each move's own heading beside it.
    leaving: dict[tuple[int, int], list[tuple[_Heading, bool, float, float]]] = {}

    while heap:
        f, _order, state = heapq.heappop(heap)
        if f > within:
            return None
        col, row, heading_col, heading_row = state
        if (col, row) == goal:
            steps: list[_Step] = []
            cursor = state
            while cursor != start:
                previous, hopped = came_from[cursor]
                steps.append(_Step(hole=HoleCoord(col=cursor[0], row=cursor[1]), hopped=hopped))
                cursor = previous
            steps.append(_Step(hole=from_, hopped=False))
            steps.reverse()
            return steps
        if state in closed:
            continue
        closed.add(state)
        expanded += 1
        if expanded > ceiling:
            return None
        g = g_score[state]
        moves = leaving.get((col, row))
        if moves is None:
            moves = leaving[(col, row)] = [
                (
                    (
                        landing.col,
                        landing.row,
                        (landing.col > col) - (landing.col < col),
                        (landing.row > row) - (landing.row < row),
                    ),
                    hopped,
                    cost,
                    manhattan(landing, to) * step_cost,
                )
                for landing, hopped, cost in _moves_from(
                    ctx, HoleCoord(col=col, row=row), from_, to
                )
                if hops or not hopped
            ]
        for nxt, hopped, cost, ahead in moves:
            if nxt in closed:
                continue
            turned = (heading_col, heading_row) not in ((0, 0), nxt[2:])
            tentative = g + cost + (bend if turned else 0.0)
            if tentative >= g_score.get(nxt, math.inf):
                continue
            g_score[nxt] = tentative
            came_from[nxt] = (state, hopped)
            heapq.heappush(heap, (tentative + ahead, pushed, nxt))
            pushed += 1
    return None


def _moves_from(
    ctx: _RouteContext, hole: HoleCoord, from_: HoleCoord, to: HoleCoord
) -> list[tuple[HoleCoord, bool, float]]:
    """Legal moves out of a hole: (destination, was it a hop, cost)."""
    costs = ctx.opts.costs
    goal_key = _key(to)
    moves: list[tuple[HoleCoord, bool, float]] = []

    for direction_col, direction_row in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        step = HoleCoord(col=hole.col + direction_col, row=hole.row + direction_row)
        if not is_inside_board(step, ctx.doc.board):
            continue
        is_goal = _key(step) == goal_key
        if is_goal or _is_traversable_by_trace(ctx, step):
            cost = costs.solder_trace_step
            if _has_foreign_neighbour(ctx, step, from_, to):
                cost += costs.proximity_risk
            moves.append((step, False, cost))
            continue

        # Blocked. Try to jump over it and land on clear ground beyond, which is what a short
        # insulated jumper does. The landing hole must be free (or the goal); the holes flown
        # over need not be, since the wire is insulated.
        for span in range(2, ctx.opts.max_hop_holes + 2):
            landing = HoleCoord(
                col=hole.col + direction_col * span, row=hole.row + direction_row * span
            )
            if not is_inside_board(landing, ctx.doc.board):
                break
            landing_is_goal = _key(landing) == goal_key
            if not landing_is_goal and not _is_traversable_by_trace(ctx, landing):
                continue
            moves.append(
                (
                    landing,
                    True,
                    costs.insulated_hop_fixed
                    + path_length_mm((hole, landing), ctx.doc.board) * costs.insulated_wire_per_mm,
                )
            )
            break
    return moves


def _reconstruct_steps(
    came_from: dict[tuple[int, int], tuple[HoleCoord, bool]], goal: HoleCoord, start: HoleCoord
) -> list[_Step]:
    # Each entry records how the search ARRIVED at that hole, so a hole's flag must be read
    # from its own entry. Carrying the flag over to the predecessor instead shifts every hop
    # one step back along the path: the jumper gets placed before the obstacle, and the trace
    # after it inherits the jump -- producing a "solder trace" with a hole missing from its
    # chain, which is not a solder trace at all.
    steps: list[_Step] = []
    cursor = goal
    while not same_hole(cursor, start):
        entry = came_from.get(_key(cursor))
        steps.append(_Step(hole=cursor, hopped=entry is not None and entry[1]))
        if entry is None:
            break
        cursor = entry[0]
    steps.append(_Step(hole=start, hopped=False))
    steps.reverse()
    return steps


class _OpenList:
    """A*'s open list: the lowest f first, and among equal f the one pushed EARLIEST.

    That is exactly what the original engine's linear scan picked -- it kept entries in the
    order they were appended, removed them in place, and took the first with the lowest f
    under a strict ``<`` -- so a heap keyed on (f, push order) pops the same hole every time
    and every golden route stays byte-identical. It was kept a scan on the belief that a
    heap would break ties differently; a heap on f ALONE would, and this is not that one.
    Measured: the scan was an eighth of an auto-place on atmega328-relay.
    """

    __slots__ = ("_heap", "_pushed")

    def __init__(self, start: HoleCoord, f: float) -> None:
        self._heap: list[tuple[float, int, HoleCoord]] = [(f, 0, start)]
        self._pushed = 1

    def __bool__(self) -> bool:
        return bool(self._heap)

    def push(self, hole: HoleCoord, f: float) -> None:
        heapq.heappush(self._heap, (f, self._pushed, hole))
        self._pushed += 1

    def pop(self) -> tuple[float, HoleCoord]:
        f, _order, hole = heapq.heappop(self._heap)
        return f, hole


def _find_solder_trace_path(
    ctx: _RouteContext, from_: HoleCoord, to: HoleCoord, ceiling: float = math.inf
) -> list[HoleCoord] | None:
    """A* over holes, 4-connected.

    Blocked cells are holes whose solder-side copper already belongs to something
    else; the two endpoints are always allowed since they are what we are joining.
    The proximity risk is charged as step cost so the search prefers routes that
    keep clear of foreign pads rather than merely legal ones. Gives up once nothing it
    could find costs ``ceiling`` or less.
    """
    costs = ctx.opts.costs
    if costs.trace_bend > 0:
        turning = _find_turning_trace_path(ctx, from_, to, hops=False, within=ceiling)
        if turning is not None:
            return [step.hole for step in turning]
    max_expanded_nodes = ctx.opts.max_expanded_nodes
    step_cost = costs.solder_trace_step
    risky_cost = step_cost + costs.proximity_risk
    cols, rows = ctx.doc.board.cols, ctx.doc.board.rows
    start = _key(from_)
    goal = _key(to)
    goal_col, goal_row = goal

    # MEASURED. A hole is come to from up to four sides, and this search and the risk of each
    # step were a third of the time a board of 57 parts took to route. What a step into a hole
    # costs is worked out once a search, None where no trace may go.
    into: dict[tuple[int, int], float | None] = {}
    g_score: dict[tuple[int, int], float] = {start: 0.0}
    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    # Lowest f first, ties to the earliest pushed -- the original's scan, see _OpenList.
    heap: list[tuple[float, int, tuple[int, int]]] = [(manhattan(from_, to) * step_cost, 0, start)]
    pushed = 1
    closed: set[tuple[int, int]] = set()
    expanded = 0

    while heap:
        f, _order, current = heapq.heappop(heap)
        if f > ceiling:
            return None
        if current == goal:
            path = [current]
            while current != start:
                current = came_from[current]
                path.append(current)
            path.reverse()
            return [HoleCoord(col=col, row=row) for col, row in path]
        if current in closed:
            continue
        closed.add(current)

        expanded += 1
        if expanded > max_expanded_nodes:
            return None

        g = g_score[current]
        col, row = current
        # North, east, south, west: neighbors4's order, which is what breaks a tie.
        for nxt in ((col, row - 1), (col + 1, row), (col, row + 1), (col - 1, row)):
            if nxt in closed:
                continue
            if nxt in into:
                step = into[nxt]
            else:
                next_col, next_row = nxt
                step = None
                if 0 <= next_col < cols and 0 <= next_row < rows:
                    hole = HoleCoord(col=next_col, row=next_row)
                    if nxt == goal or _is_traversable_by_trace(ctx, hole):
                        risky = _has_foreign_neighbour(ctx, hole, from_, to)
                        step = risky_cost if risky else step_cost
                into[nxt] = step
            if step is None:
                continue
            tentative = g + step
            if tentative >= g_score.get(nxt, math.inf):
                continue
            g_score[nxt] = tentative
            came_from[nxt] = current
            ahead = (abs(nxt[0] - goal_col) + abs(nxt[1] - goal_row)) * step_cost
            heapq.heappush(heap, (tentative + ahead, pushed, nxt))
            pushed += 1

    return None


def _is_traversable_by_trace(ctx: _RouteContext, hole: HoleCoord) -> bool:
    """A trace may pass through a hole that is empty, or already on the net being routed."""
    key = (hole.col, hole.row)
    remembered = ctx.traversable.get(key)
    if remembered is None:
        remembered = ctx.traversable[key] = _traversable(ctx, hole)
    return remembered


def _traversable(ctx: _RouteContext, hole: HoleCoord) -> bool:
    """The answer :func:`_is_traversable_by_trace` remembers."""
    if ctx.occupancy.is_copper_blocked(hole, "bottom"):
        return False
    # Also refuse holes an existing WIRE lies across. Occupancy indexes a wire by its two
    # ends only (a documented gap it keeps for its own differential proof), so without this
    # the search would run a solder trace straight through the middle of an existing wire --
    # which DRC's conductor-crossing rule then, correctly, calls an error. A router must not
    # produce what the checker rejects.
    if _key(hole) in ctx.swept_blocked_holes:
        return False
    # A part on the solder side stands on whatever copper is under it, and a trace laid
    # there is hidden for good once it is fitted (``copper-under-body``). As the top jumper
    # keeps from under a component-side body, a trace keeps from under this one; the search
    # reaches the trace's own ends whatever covers them.
    if ctx.occupancy.body_covers(hole, "bottom") is not None:
        return False
    # A solder trace is soldered down at EVERY pad it crosses, so a hole with no pad
    # breaks the run part-way along. Exactly the set drc.py calls an error, read from the
    # one function both of them share.
    if _key(hole) in ctx.unusable_holes:
        return False
    # A wire's soldered end is a joint like a pin, and gets the same treatment below: a
    # hole the caller declared this net's own may be run through, anything else may not.
    if _key(hole) in ctx.wire_joint_holes and _key(hole) not in ctx.net_holes:
        return False
    pin = ctx.occupancy.pin_at(hole)
    # A foreign pin in the way is a hard stop: soldering across it would short it in. A pin
    # the caller has declared part of this same net is the opposite -- running the trace
    # through it is how a rail collects its pins (see RouteRequest.net_holes), and doing so
    # is what makes one long rail cheaper than a fan of separate hops.
    return not (pin and _key(hole) not in ctx.net_holes)


def _has_foreign_neighbour(
    ctx: _RouteContext, hole: HoleCoord, from_: HoleCoord, to: HoleCoord
) -> bool:
    """Does this hole have an orthogonal neighbour belonging to a different net?

    At 2.54 mm pitch the pad-edge gap is well under a millimetre, so this is where a
    dragged bead of solder ends up somewhere it should not. DRC rule R5', priced into
    the search.

    "Different" is judged against the physical nets of the two endpoints AND against any
    holes the caller declared as this net's own (``RouteRequest.net_holes``): a bridge to
    a pad that is supposed to be on this net is not a defect, so charging risk for it
    would price the router out of the rails it should be building.
    """
    memo_key = (from_.col, from_.row, to.col, to.row, hole.col, hole.row)
    remembered = ctx.risky_holes.get(memo_key)
    if remembered is not None:
        return remembered

    key = (from_.col, from_.row, to.col, to.row)
    own_nets = ctx.endpoint_own_nets.get(key)
    if own_nets is None:
        found: set[str] = set(ctx.declared_own_nets)
        for endpoint in (from_, to):
            net_id = ctx.net_at(endpoint)
            if net_id is not None:
                found.add(net_id)
        own_nets = frozenset(found)
        ctx.endpoint_own_nets[key] = own_nets

    # The nets beside a hole are the same whichever two holes are being joined, and beside
    # most holes there are none.
    beside = ctx.nets_beside.get((hole.col, hole.row))
    if beside is None:
        beside = ctx.nets_beside[(hole.col, hole.row)] = tuple(
            (_key(neighbour), net_id)
            for neighbour in neighbors4(hole, ctx.doc.board)
            if _key(neighbour) not in ctx.net_holes
            and (net_id := ctx.net_at(neighbour)) is not None
        )
    risky = any(
        net_id not in own_nets and at != key[:2] and at != key[2:] for at, net_id in beside
    )
    ctx.risky_holes[memo_key] = risky
    return risky


# ---------------------------------------------------------------------------
# Strategy 1c: a solder trace on either face of a plated board (RouterOptions.faces)
# ---------------------------------------------------------------------------

_FACES: tuple[BoardSide, BoardSide] = ("bottom", "top")

#: A trace's state in the two-face search: (col, row, face, d_col, d_row), the face an
#: index into ``_FACES`` and the heading the one ``_find_turning_trace_path`` keeps.
_FaceState = tuple[int, int, int, int, int]


def _two_faces(options: RouterOptions, doc: PerfDocument, net_id: NetId | None) -> bool:
    """Whether this connection may lay copper on the component side: every net's with
    ``faces`` "both", and with "solder" a net that prefers the component side, alone. Never
    on a board with no pads there."""
    if not has_component_side_copper(doc.board):
        return False
    return options.faces == "both" or _net_preferred_side(doc, net_id) == "top"


def _net_preferred_side(doc: PerfDocument, net_id: NetId | None) -> BoardSide | None:
    """``Net.preferred_side`` of the net being routed, or None."""
    if net_id is None:
        return None
    return next((net.preferred_side for net in doc.nets if net.id == net_id), None)


def _face_step_cost(costs: RouterCosts, face: BoardSide, preferred: BoardSide | None) -> float:
    """What one step on ``face`` costs beyond the step itself."""
    if preferred is None:
        return costs.component_face_step if face == "top" else 0.0
    return 0.0 if face == preferred else costs.off_face_step


def _traversable_on(ctx: _RouteContext, hole: HoleCoord, face: int) -> bool:
    """:func:`_traversable_on_face`, remembered per (hole, face)."""
    key = (hole.col, hole.row, face)
    remembered = ctx.face_traversable.get(key)
    if remembered is None:
        remembered = ctx.face_traversable[key] = _traversable_on_face(ctx, hole, _FACES[face])
    return remembered


def _traversable_on_face(ctx: _RouteContext, hole: HoleCoord, face: BoardSide) -> bool:
    """:func:`_traversable` for a trace on either face of a plated board.

    A plated hole is one piece of copper through the board, so whatever claims a hole on
    one face claims it on both: copper of either face, a pin, a wire's joint, and the holes
    a bare conductor lies across on either face -- solder put into a plated hole comes out
    on the far pad, under the wire lying there. Two traces on opposite faces therefore
    cannot cross any more than two on one face can: on the grid they meet in a hole. Only
    the bodies are a face's own, and a trace on the component side keeps from under them,
    because it is laid after the parts are fitted (the guide's phase 7).
    """
    key = _key(hole)
    occupancy = ctx.occupancy
    if occupancy.is_copper_blocked(hole, "bottom") or occupancy.is_copper_blocked(hole, "top"):
        return False
    if key in ctx.swept_any_face or key in ctx.unusable_holes:
        return False
    if occupancy.body_covers(hole, face) is not None:
        return False
    if not _pad_open(ctx, hole, _FACES.index(face)):
        return False
    if key in ctx.wire_joint_holes and key not in ctx.net_holes:
        return False
    return not (occupancy.pin_at(hole) and key not in ctx.net_holes)


def _pad_open(ctx: _RouteContext, hole: HoleCoord, face: int) -> bool:
    """Whether copper on ``face`` may touch this hole's pad: not at a pin under its own
    SEATED body on that face (``OccupancyIndex.covered_pin``) -- a header's plastic, a chip,
    on the component side, or on the solder side when the part is turned over onto it --
    where the joint cannot be made. A part on its leads leaves it open, and DRC's
    ``copper-at-covered-pin`` says to keep its leads long."""
    covered = ctx.occupancy.covered_pin(hole, _FACES[face])
    return covered is None or not covered[1]


def _lands_on_a_closed_pad(ctx: _RouteContext, candidate: RouteCandidate) -> bool:
    """Whether any of ``candidate``'s copper touches a pad :func:`_pad_open` closes on its
    face: a trace at every hole of its path, anything else at its two ends. The two-face
    search never lays one; the single-face strategies are searched without asking, so
    they are asked here."""
    for conductor in candidate.conductors:
        if not conductor.path:
            continue
        face = _FACES.index(getattr(conductor, "side", "bottom"))
        touched = (
            conductor.path
            if conductor.kind in ("solder-trace", "solder-trace-wired")
            else (conductor.path[0], conductor.path[-1])
        )
        if any(not _pad_open(ctx, hole, face) for hole in touched):
            return True
    return False


def _face_change_cost(ctx: _RouteContext, hole: HoleCoord) -> float | None:
    """What it costs to carry a trace from one face to the other in ``hole``, or None
    where it cannot be done.

    Free through a pin of the net: its lead is soldered on both faces anyway. At a pinless
    hole clear on both faces, ``RouterCosts.face_change``: a via, which the builder fills so
    the solder shows on both faces, and checks. Never at another net's pin, which no trace
    may enter at all.
    """
    key = _key(hole)
    if ctx.occupancy.pin_at(hole) is not None:
        return 0.0 if key in ctx.net_holes else None
    if _traversable_on(ctx, hole, 0) and _traversable_on(ctx, hole, 1):
        return ctx.opts.costs.face_change
    return None


def _endpoint_face_cost(ctx: _RouteContext, hole: HoleCoord, face: BoardSide) -> float:
    """What it costs for a run on ``face`` to start or end in ``hole``.

    Nothing at a pin, at a hole of the net, or at a hole nothing is soldered in yet. A
    pinless hole whose copper is on the OTHER face becomes a via when the run arrives on
    this one, and is priced as one.
    """
    if ctx.occupancy.pin_at(hole) is not None or _key(hole) in ctx.net_holes:
        return 0.0
    native = [side for side in _FACES if ctx.occupancy.is_copper_blocked(hole, side)]
    return 0.0 if not native or face in native else ctx.opts.costs.face_change


def _find_two_face_trace_path(
    ctx: _RouteContext, from_: HoleCoord, to: HoleCoord, within: float = math.inf
) -> list[tuple[HoleCoord, int]] | None:
    """A* over (hole, face, heading): ``_find_turning_trace_path``'s moves on each face, and a
    move to the other face in the same hole where :func:`_face_change_cost` allows one.

    Only reached with ``RouterOptions.faces`` "both" on a board with pads on the component
    side, so the single-face searches keep reproducing the goldens byte for byte. The heap
    is on (f, push order), so it is deterministic. Given twice the turning search's node
    ceiling, a state per face; a search that cannot finish returns None, and the caller
    falls back to the solder side alone. One that stops because nothing it could find costs
    ``within`` or less returns an empty path: there is nothing to fall back for.
    """
    costs = ctx.opts.costs
    preferred = ctx.preferred_side
    board = ctx.doc.board
    floor = costs.solder_trace_step + min(_face_step_cost(costs, f, preferred) for f in _FACES)
    goal = _key(to)
    starts: list[_FaceState] = [
        (from_.col, from_.row, face, 0, 0) for face in range(2) if _pad_open(ctx, from_, face)
    ]
    g_score: dict[_FaceState, float] = {
        state: _endpoint_face_cost(ctx, from_, _FACES[state[2]]) for state in starts
    }
    came_from: dict[_FaceState, _FaceState] = {}
    heap: list[tuple[float, int, _FaceState]] = [
        (g_score[state] + manhattan(from_, to) * floor, order, state)
        for order, state in enumerate(starts)
    ]
    heapq.heapify(heap)
    pushed = len(heap)
    closed: set[_FaceState] = set()
    expanded = 0
    ceiling = ctx.opts.max_expanded_nodes * 8

    while heap:
        f, _order, state = heapq.heappop(heap)
        if f > within:
            return []
        col, row, face, heading_col, heading_row = state
        if (col, row) == goal:
            path: list[tuple[HoleCoord, int]] = []
            cursor = state
            while True:
                path.append((HoleCoord(col=cursor[0], row=cursor[1]), cursor[2]))
                if cursor not in came_from:
                    break
                cursor = came_from[cursor]
            path.reverse()
            return path
        if state in closed:
            continue
        closed.add(state)
        expanded += 1
        if expanded > ceiling:
            return None
        g = g_score[state]
        here = HoleCoord(col=col, row=row)
        moves: list[tuple[_FaceState, float]] = []
        for step in neighbors4(here, board):
            is_goal = _key(step) == goal
            if not is_goal and not _traversable_on(ctx, step, face):
                continue
            if is_goal and not _pad_open(ctx, step, face):
                continue
            d_col, d_row = step.col - col, step.row - row
            cost = costs.solder_trace_step + _face_step_cost(costs, _FACES[face], preferred)
            if _has_foreign_neighbour(ctx, step, from_, to):
                cost += costs.proximity_risk + (costs.component_face_risk if face == 1 else 0.0)
            if (heading_col, heading_row) not in ((0, 0), (d_col, d_row)):
                cost += costs.trace_bend
            if is_goal:
                cost += _endpoint_face_cost(ctx, to, _FACES[face])
            moves.append(((step.col, step.row, face, d_col, d_row), cost))
        if not same_hole(here, from_):
            change = _face_change_cost(ctx, here)
            if change is not None and _pad_open(ctx, here, 1 - face):
                moves.append(((col, row, 1 - face, 0, 0), change))
        for nxt, cost in moves:
            if nxt in closed:
                continue
            tentative = g + cost
            if tentative >= g_score.get(nxt, math.inf):
                continue
            g_score[nxt] = tentative
            came_from[nxt] = state
            landing = HoleCoord(col=nxt[0], row=nxt[1])
            heapq.heappush(heap, (tentative + manhattan(landing, to) * floor, pushed, nxt))
            pushed += 1
    return None


def _two_face_trace_candidate(
    ctx: _RouteContext,
    from_: HoleCoord,
    to: HoleCoord,
    buildup: SolderBuildup,
    ceiling: float = math.inf,
) -> RouteCandidate | None:
    """A solder trace that may run on either face and change face on the way: one
    conductor per face run, as a hopped trace is several.

    Priced on the bill the search used -- the steps, their face, the risk, the bends, the
    face changes -- with each run's spine added after, as :func:`_solder_trace_candidate`
    adds its one. A search that cannot finish falls back to the solder side alone. One that
    costs more than ``ceiling`` may be None.
    """
    found = _find_two_face_trace_path(ctx, from_, to, ceiling)
    if found is None:
        return _solder_trace_candidate(ctx, from_, to, buildup, ceiling)
    if not found:
        return None

    costs = ctx.opts.costs
    preferred = ctx.preferred_side
    runs: list[tuple[BoardSide, list[HoleCoord]]] = []
    for hole, index in found:
        if runs and runs[-1][0] == _FACES[index]:
            runs[-1][1].append(hole)
        else:
            runs.append((_FACES[index], [hole]))

    risk_holes = tuple(
        dict.fromkeys(
            hole for _face, run in runs for hole in run if _has_foreign_neighbour(ctx, hole, from_, to)
        )
    )
    vias = [run[0] for _face, run in runs[1:]]
    cost = len(risk_holes) * costs.proximity_risk
    risky = {_key(hole) for hole in risk_holes}
    cost += costs.component_face_risk * len(
        {_key(hole) for face, run in runs if face == "top" for hole in run if _key(hole) in risky}
    )
    cost += _endpoint_face_cost(ctx, from_, runs[0][0]) + _endpoint_face_cost(ctx, to, runs[-1][0])
    cost += sum(_face_change_cost(ctx, hole) or 0.0 for hole in vias)
    conductors: list[NewConductor] = []
    wired = False
    for face, run in runs:
        if len(run) < 2:
            continue
        needs_spine = len(run) > ctx.opts.max_pure_solder_trace_pads
        wired = wired or needs_spine
        cost += (len(run) - 1) * (costs.solder_trace_step + _face_step_cost(costs, face, preferred))
        cost += _bends_of(run) * costs.trace_bend
        cost += costs.solder_trace_spine_fixed if needs_spine else 0.0
        conductors.append(
            NewSolderTraceConductor(
                path=tuple(run),
                buildup=buildup,
                spine=SpineSpec(material="tinned-copper", gauge=0.6) if needs_spine else None,
                net_id=ctx.own_net_id,
                layer_z=0,
                kind="solder-trace-wired" if needs_spine else "solder-trace",
                side=face,
            )
        )
    if not conductors:
        return None

    board = ctx.doc.board
    pads = sum(len(run) for _face, run in runs) - len(vias)
    parts = [f"{pads} pads from {format_hole(from_, board)} to {format_hole(to, board)}"]
    faces = {face for face, run in runs if len(run) > 1}
    if faces == {"top"}:
        parts.append("on the component side")
    elif len(faces) > 1:
        parts.append(
            "changing face at "
            + ", ".join(format_hole(hole, board) for hole in vias)
            + " — fill each so the solder shows on both faces"
        )
    if preferred is not None and any(face != preferred for face in faces):
        parts.append(
            f"off the {'component' if preferred == 'top' else 'solder'} side it prefers, "
            "where that side is blocked"
        )
    if wired:
        parts.append(
            f"a run longer than {ctx.opts.max_pure_solder_trace_pads} pads gets a "
            "tinned-copper spine"
        )
    if risk_holes:
        holes_text = ", ".join(format_hole(hole, board) for hole in risk_holes)
        parts.append(
            f"{len(risk_holes)} pad(s) sit next to a different net ({holes_text}) — check "
            "isolation there after soldering"
        )
    return RouteCandidate(
        strategy="solder-trace-wired" if wired else "solder-trace",
        conductors=tuple(conductors),
        cost=cost,
        explanation=f"Solder trace: {'; '.join(parts)}.",
        risk_holes=risk_holes,
    )


def _off_face(ctx: _RouteContext, candidate: RouteCandidate) -> RouteCandidate:
    """``candidate`` charged ``off_face_step`` for every hole its copper runs off the face
    its net prefers, so every candidate is weighed on the bill the two-face trace search
    pays. A trace's own steps are already on its bill, so only the others are charged
    here: a solder-side trace from a single-face strategy (a hop's runs), and every wire.
    Nothing without a preference."""
    preferred = ctx.preferred_side
    if preferred is None:
        return candidate
    two_face_trace = candidate.strategy in ("solder-trace", "solder-trace-wired")
    steps = 0
    for conductor in candidate.conductors:
        if conductor.side == preferred:
            continue
        if two_face_trace and conductor.kind in ("solder-trace", "solder-trace-wired"):
            continue
        steps += sum(
            abs(b.col - a.col) + abs(b.row - a.row)
            for a, b in itertools.pairwise(conductor.path)
        )
    given_up = not any(conductor.side == preferred for conductor in candidate.conductors)
    if not steps and not given_up:
        return candidate
    return dataclasses.replace(
        candidate,
        cost=candidate.cost
        + steps * ctx.opts.costs.off_face_step
        + (ctx.opts.costs.off_face_link if given_up else 0.0),
    )


def _component_side_wire_candidate(
    doc: PerfDocument,
    lookup: FootprintLookup,
    ctx: _RouteContext,
    from_: HoleCoord,
    to: HoleCoord,
    *,
    max_bends: int | None = None,
) -> RouteCandidate | None:
    """A jumper over the component side, laid along the grid like a solder-side wire.

    The same search, on the component side's sets: what lies across and ends on that face,
    the joints there, the loops its wires could close. It lies across no pin -- the lead
    stands there -- and under no body, so it is never squeezed under a part however high
    the part stands. It does not lie across the solder side's joints, ends and wires,
    which is the whole of its gain: two wires on opposite faces do not stack. A
    ``top-jumper``, the kind the guide, DRC and both views already know as wire over the
    parts, priced as an insulated wire plus ``component_face_wire``. Its ends are soldered
    underneath, as every jumper's are.
    """
    occupancy = ctx.occupancy
    starts = _jumper_landings(ctx, from_)
    ends = _jumper_landings(ctx, to)
    if not starts or not ends:
        return None
    costs = ctx.opts.costs
    covered_holes = _covered_holes(doc, "top")
    covered_steps = _covered_steps(doc, "top")
    joint_holes = _joint_holes(doc, occupancy, "top")
    end_levels = _end_levels(doc, lookup, "top") if costs.wire_over_stack else {}
    best: tuple[float, HoleCoord, HoleCoord, tuple[HoleCoord, ...]] | None = None
    for start in starts:
        for end in ends:
            if same_hole(start, end):
                continue
            top = dataclasses.replace(
                ctx,
                wire_face="top",
                covered_holes=covered_holes,
                covered_steps=covered_steps,
                joint_holes=joint_holes,
                loop_holes=_loop_holes(doc, start, end, "top"),
                end_levels=end_levels,
                traversable={},
                blocked_edges={},
                risky_holes={},
                nets_beside={},
                endpoint_own_nets={},
                face_traversable={},
            )
            if max_bends == 1:
                found_l = _find_l_bend_wire_path(
                    top, start, end, bare=False, per_mm=costs.insulated_wire_per_mm
                )
                if found_l is None:
                    continue
                corners, laying = found_l
            else:
                found = _find_grid_wire_path(
                    top, start, end, bare=False, per_mm=costs.insulated_wire_per_mm
                )
                if found is None:
                    continue
                holes, laying = found
                corners = _corners(holes)
            stubs = sum(
                1 for pin, landing in ((from_, start), (to, end)) if not same_hole(pin, landing)
            )
            cost = (
                costs.insulated_wire_fixed
                + costs.component_face_wire
                + laying
                + stubs * (costs.bare_wire_fixed + doc.board.pitch * costs.bare_wire_per_mm)
            )
            if best is None or cost < best[0]:
                best = (cost, start, end, corners)
    if best is None:
        return None
    cost, start, end, path = best
    length_mm = path_length_mm(path, doc.board)
    jumper = NewWireConductor(
        path=path,
        kind="top-jumper",
        side="top",
        gauge_awg=ctx.wire_gauge_awg,
        color=None,
        net_id=ctx.own_net_id,
        layer_z=0,
    )
    conductors: list[NewConductor] = []
    beside: list[str] = []
    if not same_hole(from_, start):
        conductors.append(_stub(ctx, from_, start))
        beside.append(f"{format_hole(from_, doc.board)} through {format_hole(start, doc.board)}")
    conductors.append(jumper)
    if not same_hole(to, end):
        conductors.append(_stub(ctx, end, to))
        beside.append(f"{format_hole(to, doc.board)} through {format_hole(end, doc.board)}")
    explanation = (
        f"Top jumper: {length_mm:.1f} mm from {format_hole(start, doc.board)} to "
        f"{format_hole(end, doc.board)} with {len(path) - 2} bend(s) — along the grid over "
        "the component side, clear of every part, so it lies across nothing underneath"
    )
    if beside:
        explanation += (
            "; down beside the covered pin "
            + " and ".join(beside)
            + ", joined to it by an offcut of bare wire underneath"
        )
    return RouteCandidate(
        strategy="top-jumper",
        conductors=tuple(conductors),
        cost=cost,
        explanation=explanation + ".",
        risk_holes=(),
    )


def _jumper_landings(ctx: _RouteContext, end: HoleCoord) -> list[HoleCoord]:
    """Where a component-side jumper may end to reach ``end``.

    The hole itself where no body covers its pad on the component side. Else, for a net
    that prefers that side, each free hole beside it -- no pin, no copper, under no body on
    either face, its pad open on both -- from which an offcut of bare wire on the solder
    side reaches the pin (#14). A builder running GND over the parts to a header does
    exactly this: down through the hole beside the plastic, and an offcut across to the
    pin underneath. That goes for a part standing on its leads too, whose pad DRC's
    ``copper-at-covered-pin`` would otherwise ask to be reached with the leads left long.
    For any other net, the hole itself where its pad is open, as before. Empty where
    nothing will do."""
    covered = ctx.occupancy.covered_pin(end, "top")
    if covered is None:
        return [end]
    if ctx.preferred_side != "top" or not _pad_open(ctx, end, 0):
        # A part standing on its leads leaves its pad open, and DRC asks for long leads.
        return [end] if _pad_open(ctx, end, 1) else []
    return [
        hole
        for hole in neighbors4(end, ctx.doc.board)
        if ctx.occupancy.pin_at(hole) is None
        and _traversable_on_face(ctx, hole, "top")
        and _traversable_on_face(ctx, hole, "bottom")
    ]


def _stub(ctx: _RouteContext, first: HoleCoord, second: HoleCoord) -> NewWireConductor:
    """The offcut of bare wire on the solder side between a covered pin and the hole beside
    it that a component-side jumper ends in: one pitch, soldered at its two ends and dragged
    along nothing, so it puts no run beside another net's pin (R5') the way a two-hole
    solder bridge from a header's pin always would."""
    return NewWireConductor(
        path=(first, second),
        kind="bare-wire",
        side="bottom",
        gauge_awg=ctx.wire_gauge_awg,
        color=None,
        net_id=ctx.own_net_id,
        layer_z=0,
    )


# ---------------------------------------------------------------------------
# Strategies 2-4: straight wires
# ---------------------------------------------------------------------------


def _lead_bend_candidate(
    ctx: _RouteContext, from_: HoleCoord, to: HoleCoord
) -> RouteCandidate | None:
    """The component's own leg, bent over to reach a nearby hole.

    The cheapest primitive on the board and, until now, the only one the router never
    produced: PLAN.md Sec 6.1 prices it at roughly nothing because there is no wire to
    cut, stretch or strip -- the leg is already there and already soldered at one end.

    Three constraints make it a real thing rather than free wire. It has to start at a
    COMPONENT PIN, since that is whose leg is being bent, which is why ``RouteRequest``
    grew ``from_pin``. It is bounded by ``max_lead_bend_holes``, because past that the
    unsupported span fatigues and shorts against its neighbours -- the same threshold
    DRC rule 10 reports on. And it is bare metal on the solder side, so it may not cross
    other copper any more than a bare wire may.

    Off by default (``RouterOptions.allow_lead_bend``). Turning it on changes what the
    router produces on boards the golden fixtures pin, so it is a deliberate choice --
    the same treatment ``allow_top_jumper`` gets, and for the same reason.
    """
    pin = ctx.opts_from_pin
    if pin is None:
        return None
    component_id, pin_number = pin

    if manhattan(from_, to) > ctx.opts.max_lead_bend_holes:
        return None

    crossed = holes_under_line(from_, to)
    for hole in crossed:
        if same_hole(hole, from_) or same_hole(hole, to):
            continue
        if ctx.occupancy.is_copper_blocked(hole, "bottom"):
            return None
        if ctx.occupancy.pin_at(hole):
            return None
        if _key(hole) in ctx.wire_joint_holes:
            return None
    if _crosses_existing(ctx, from_, to):
        return None

    length_mm = path_length_mm((from_, to), ctx.doc.board)
    conductor: NewConductor = NewLeadBendConductor(
        path=(from_, to),
        component_id=component_id,
        pin_number=pin_number,
        net_id=ctx.own_net_id,
        layer_z=0,
    )
    return RouteCandidate(
        strategy="lead-bend",
        conductors=(conductor,),
        cost=ctx.opts.costs.lead_bend_fixed + length_mm * ctx.opts.costs.lead_bend_per_mm,
        explanation=(
            f"Lead bend: fold {pin_number}'s own leg {length_mm:.1f} mm from "
            f"{format_hole(from_, ctx.doc.board)} to {format_hole(to, ctx.doc.board)} — no wire to cut, and it is "
            "already soldered at one end."
        ),
        risk_holes=(),
    )


def _straight_wire_candidate(
    ctx: _RouteContext,
    from_: HoleCoord,
    to: HoleCoord,
    kind: Literal["bare-wire", "insulated-wire", "top-jumper"],
) -> RouteCandidate | None:
    costs = ctx.opts.costs
    crossed = holes_under_line(from_, to)

    if kind == "bare-wire":
        # Bare wire cannot cross another conductor's copper or sit on a foreign pad.
        for hole in crossed:
            if same_hole(hole, from_) or same_hole(hole, to):
                continue
            if ctx.occupancy.is_copper_blocked(hole, "bottom"):
                return None
            if ctx.occupancy.pin_at(hole):
                return None
            if _key(hole) in ctx.wire_joint_holes:
                return None
        # ...and it cannot lie ACROSS one either. The hole checks above only see copper the
        # line lands on; two runs at an angle cross between holes, touching none in common.
        # Without this the router happily produced boards with bare wires resting on each
        # other -- physically a short, and the exact defect DRC's conductor-crossing rule
        # reports (see geometry.segments_touch).
        if _crosses_existing(ctx, from_, to):
            return None
    if kind == "top-jumper":
        # A top jumper must not have to run underneath a component body.
        for hole in crossed:
            if ctx.occupancy.body_covers(hole, "top"):
                return None
    else:
        # ...and a wire on the solder side not under a part put on that side
        # (``copper-under-body``), its ends excepted as the jumper's are.
        for hole in crossed:
            if same_hole(hole, from_) or same_hole(hole, to):
                continue
            if ctx.occupancy.body_covers(hole, "bottom"):
                return None

    length_mm = path_length_mm((from_, to), ctx.doc.board)

    if kind == "bare-wire":
        fixed = costs.bare_wire_fixed
        per_mm = costs.bare_wire_per_mm
    elif kind == "insulated-wire":
        fixed = costs.insulated_wire_fixed
        per_mm = costs.insulated_wire_per_mm
    else:
        fixed = costs.top_jumper_fixed
        per_mm = costs.top_jumper_per_mm

    side = wire_side(kind, ctx.doc.board)
    layer_z = 1 if kind == "insulated-wire" else 0

    conductor: NewConductor = NewWireConductor(
        path=(from_, to),
        kind=kind,
        side=side,
        gauge_awg=ctx.wire_gauge_awg,
        color=None,
        net_id=ctx.own_net_id,
        layer_z=layer_z,
    )

    if kind == "bare-wire":
        note = "clear straight run on the solder side"
    elif kind == "insulated-wire":
        note = "insulated, so it may pass over other conductors"
    else:
        note = "component-side jumper — visible, and it takes up board space"

    # Capitalised like every other candidate's explanation: these lines are read side by
    # side in the router's report, and "Solder trace: ..." above "bare wire: ..." reads as
    # two different kinds of sentence rather than two entries in one list.
    explanation = (
        f"{kind.replace('-', ' ', 1).capitalize()}: {length_mm:.1f} mm from "
        f"{format_hole(from_, ctx.doc.board)} to {format_hole(to, ctx.doc.board)} — {note}."
    )

    return RouteCandidate(
        strategy=kind,
        conductors=(conductor,),
        cost=fixed + length_mm * per_mm + (
            UNDER_HEAD_COST if _runs_under_a_head(ctx, conductor.path) else 0),
        explanation=explanation,
        risk_holes=(),
    )


# ---------------------------------------------------------------------------
# Strategies 2-3, laid along the grid
# ---------------------------------------------------------------------------

#: The four steps along the grid, and which of them turns straight back on each.
_GRID_STEPS: tuple[tuple[int, int], ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))
_REVERSE = (1, 0, 3, 2)


def _l_bend_paths(from_: HoleCoord, to: HoleCoord) -> tuple[tuple[HoleCoord, ...], ...]:
    """Every orthogonal corner path from ``from_`` to ``to`` with at most one 90-degree bend."""
    if from_.col == to.col or from_.row == to.row:
        return ((from_, to),)
    return (
        (from_, HoleCoord(to.col, from_.row), to),
        (from_, HoleCoord(from_.col, to.row), to),
    )


def _orthogonal_joint_count(ctx: _RouteContext, path: tuple[HoleCoord, ...]) -> int:
    """Intermediate holes along an orthogonal corner path that sit on a joint."""
    goal = _key(path[-1])
    here = _key(path[0])
    joints = 0
    for corner in path[1:]:
        target = _key(corner)
        d_col, d_row = _sign(target[0] - here[0]), _sign(target[1] - here[1])
        while here != target:
            nxt = (here[0] + d_col, here[1] + d_row)
            if nxt != goal and nxt in ctx.joint_holes:
                joints += 1
            here = nxt
    return joints


def _find_l_bend_wire_path(
    ctx: _RouteContext, from_: HoleCoord, to: HoleCoord, *, bare: bool, per_mm: float
) -> tuple[tuple[HoleCoord, ...], float] | None:
    """Cheapest legal orthogonal wire from ``from_`` to ``to`` with at most one bend."""
    best: tuple[float, int, int, tuple[HoleCoord, ...]] | None = None
    for idx, path in enumerate(_l_bend_paths(from_, to)):
        cost = _grid_path_cost(ctx, path, bare=bare, per_mm=per_mm)
        if not math.isfinite(cost):
            continue
        joints = _orthogonal_joint_count(ctx, path)
        key = (cost, joints, idx, path)
        if best is None or key[:3] < best[:3]:
            best = key
    if best is None:
        return None
    return best[3], best[0]


def _l_bend_wire_candidate(
    ctx: _RouteContext,
    from_: HoleCoord,
    to: HoleCoord,
    kind: Literal["bare-wire", "insulated-wire", "top-jumper"],
) -> RouteCandidate | None:
    """A wire laid straight or with at most one 90-degree L-bend — never a multi-bend zigzag.

    Matches stiff solid-core hookup wire or pre-cut jumpers. If both orthogonal L-corners are
    blocked (e.g. by a mounting bore), bare wire declines and insulated wire falls back to a
    straight 0-bend run rather than introducing a zigzag. Only a screw is worth more bends than
    that: ``_candidates`` adds a grid wire where this one would lie under its head.
    """
    if kind == "top-jumper":
        return _straight_wire_candidate(ctx, from_, to, kind)
    bare = kind == "bare-wire"
    costs = ctx.opts.costs
    per_mm = costs.bare_wire_per_mm if bare else costs.insulated_wire_per_mm
    fixed = costs.bare_wire_fixed if bare else costs.insulated_wire_fixed
    found = _find_l_bend_wire_path(ctx, from_, to, bare=bare, per_mm=per_mm)
    if found is None:
        return None if bare else _straight_wire_candidate(ctx, from_, to, kind)
    path, laying = found
    bends = len(path) - 2
    length_mm = path_length_mm(path, ctx.doc.board)

    conductor: NewConductor = NewWireConductor(
        path=path,
        kind=kind,
        side="bottom",
        gauge_awg=ctx.wire_gauge_awg,
        color=None,
        net_id=ctx.own_net_id,
        layer_z=0 if bare else 1,
    )
    note = (
        "on the solder side, clear of every other net's pad"
        if bare
        else "insulated, so it may pass over other conductors"
    )
    return RouteCandidate(
        strategy=kind,
        conductors=(conductor,),
        cost=fixed + laying,
        explanation=(
            f"{kind.replace('-', ' ', 1).capitalize()}: {length_mm:.1f} mm from "
            f"{format_hole(from_, ctx.doc.board)} to {format_hole(to, ctx.doc.board)} with {bends} bend(s) — {note}."
        ),
        risk_holes=(),
    )


def _grid_wire_candidate(
    ctx: _RouteContext,
    from_: HoleCoord,
    to: HoleCoord,
    kind: Literal["bare-wire", "insulated-wire", "top-jumper"],
) -> RouteCandidate | None:
    """A wire laid square to the grid, with as few bends as the board allows.

    Its ``path`` is the two ends and the CORNERS between them, and nothing else has to
    learn anything for that to be right: a wire is joined only at its ends
    (``model.contacts_every_path_hole``), and occupancy, DRC and both views already read a
    wire as the straight runs between consecutive points of its path. A top jumper stays
    straight -- see ``RouterOptions.wire_path``.
    """
    if kind == "top-jumper":
        return _straight_wire_candidate(ctx, from_, to, kind)
    bare = kind == "bare-wire"
    costs = ctx.opts.costs
    per_mm = costs.bare_wire_per_mm if bare else costs.insulated_wire_per_mm
    fixed = costs.bare_wire_fixed if bare else costs.insulated_wire_fixed
    found = _find_grid_wire_path(ctx, from_, to, bare=bare, per_mm=per_mm)
    if found is None:
        return None
    holes, laying = found
    path = _corners(holes)
    bends = len(path) - 2
    length_mm = path_length_mm(path, ctx.doc.board)

    conductor: NewConductor = NewWireConductor(
        path=path,
        kind=kind,
        side="bottom",
        gauge_awg=ctx.wire_gauge_awg,
        color=None,
        net_id=ctx.own_net_id,
        layer_z=0 if bare else 1,
    )
    note = (
        "along the grid on the solder side, clear of every other net's pad"
        if bare
        else "insulated, so it may pass over other conductors"
    )
    return RouteCandidate(
        strategy=kind,
        conductors=(conductor,),
        # The search's own total -- length, bends, and what it lies over and along -- so a
        # wire that had to lie on top of another is priced as such against the other kinds.
        cost=fixed + laying,
        explanation=(
            f"{kind.replace('-', ' ', 1).capitalize()}: {length_mm:.1f} mm from "
            f"{format_hole(from_, ctx.doc.board)} to {format_hole(to, ctx.doc.board)} with {bends} bend(s) — {note}."
        ),
        risk_holes=(),
    )


def _find_grid_wire_path(
    ctx: _RouteContext, from_: HoleCoord, to: HoleCoord, *, bare: bool, per_mm: float
) -> tuple[list[HoleCoord], float] | None:
    """A* over (hole, heading), so a bend can be priced: the holes the wire lies over, in
    order, and what laying it costs.

    A heap keyed on (f, joints, insertion order), over a state that also carries a
    heading. ``joints`` is how many pins and wire ends the way to a state lies across, so of
    two ways that cost the same the one over fewer joints wins, on the heap and at one state
    alike: insertion order alone took whichever was pushed first, which is no reason at
    all. It only breaks ties; raising ``wire_over_joint`` instead stacked atmega328-relay's
    wires a level higher (docs/ARCHITECTURE.md, "Auto-wire is held to a scoreboard"). No
    golden route was ever laid along the grid, so there is nothing here for the order to
    agree with.
    """
    board = ctx.doc.board
    step = board.pitch * per_mm
    bend = ctx.opts.costs.wire_bend
    over = ctx.opts.costs.wire_over_copper
    along = ctx.opts.costs.wire_along_copper
    over_joint = ctx.opts.costs.wire_over_joint
    into_loop = ctx.opts.costs.wire_into_loop
    over_stack = ctx.opts.costs.wire_over_stack
    end_levels = ctx.end_levels
    start = _key(from_)
    goal = _key(to)

    def estimate(col: int, row: int) -> float:
        # Admissible: the Manhattan length is unavoidable, and so is one bend whenever
        # the two ends share neither a row nor a column.
        d_col, d_row = abs(col - goal[0]), abs(row - goal[1])
        return (d_col + d_row) * step + (bend if d_col and d_row else 0.0)

    # Where a wire can go from each hole, worked out once: (heading, the hole it comes to,
    # what that hole and the step to it add, whether it is a joint, the estimate from there).
    # A hole is come to in up to four headings, and on a board of 200 wires asking the board
    # the same things each time was a third of auto-wire. The additions stay apart and in
    # this order, so a path costs the same to the last bit whichever way it is added up.
    cols = board.cols
    moves: dict[int, list[tuple[int, int, tuple[float, ...], int, float]]] = {}

    def moves_from(cell: int) -> list[tuple[int, int, tuple[float, ...], int, float]]:
        row, col = divmod(cell, cols)
        here = (col, row)
        found: list[tuple[int, int, tuple[float, ...], int, float]] = []
        for turn, (d_col, d_row) in enumerate(_GRID_STEPS):
            nxt = (col + d_col, row + d_row)
            if not (0 <= nxt[0] < cols and 0 <= nxt[1] < board.rows):
                continue
            if nxt != goal and not _wire_may_lie_over(ctx, nxt, bare=bare):
                continue
            if bare and _step_crosses_copper(ctx, here, nxt):
                continue
            extras: list[float] = []
            joint = 0
            if nxt != goal:
                if nxt in ctx.covered_holes:
                    extras.append(over)
                if nxt in ctx.joint_holes:
                    extras.append(over_joint + over_stack * end_levels.get(nxt, 0))
                    joint = 1
                if nxt in ctx.loop_holes:
                    extras.append(into_loop)
                if nxt in ctx.under_heads:
                    extras.append(UNDER_HEAD_COST)
            if (min(here, nxt), max(here, nxt)) in ctx.covered_steps:
                extras.append(along)
            found.append((turn, nxt[1] * cols + nxt[0], tuple(extras), joint, estimate(*nxt)))
        moves[cell] = found
        return found

    # A state is a hole and the heading it was come to in, as cell * 4 + heading; -1 is the
    # start, where there is none yet. A state's best is (cost, joints lain across), compared
    # as a pair.
    best: dict[int, tuple[float, int]] = {}
    came_from: dict[int, int] = {}
    goal_cell = goal[1] * cols + goal[0]
    heap: list[tuple[float, int, int, float, int]] = [(estimate(*start), 0, 0, 0.0, -1)]
    order = 0
    expanded = 0
    # The ceiling counts HOLES, and this search may visit each one in four headings.
    ceiling = ctx.opts.max_expanded_nodes * len(_GRID_STEPS)
    while heap:
        _f, joints, _order, g, state = heapq.heappop(heap)
        if state < 0:
            cell, back = start[1] * cols + start[0], -1
        else:
            if (g, joints) > best[state]:
                continue
            cell, heading = divmod(state, 4)
            back = _REVERSE[heading]
        if cell == goal_cell:
            cells = [cell]
            while state >= 0:
                state = came_from[state]
                cells.append(state // 4 if state >= 0 else start[1] * cols + start[0])
            return [HoleCoord(col=c % cols, row=c // cols) for c in reversed(cells)], g
        expanded += 1
        if expanded > ceiling:
            return None
        straight = g + step
        turned = g + step + bend
        for turn, next_cell, extras, joint, ahead in moves.get(cell) or moves_from(cell):
            if turn == back:
                continue
            cost = straight if back < 0 or turn == heading else turned
            for extra in extras:
                cost += extra
            next_joints = joints + joint
            next_state = next_cell * 4 + turn
            known = best.get(next_state)
            if known is not None and (cost, next_joints) >= known:
                continue
            best[next_state] = (cost, next_joints)
            came_from[next_state] = state
            order += 1
            heapq.heappush(heap, (cost + ahead, next_joints, order, cost, next_state))
    return None


def _grid_path_cost(
    ctx: _RouteContext, path: tuple[HoleCoord, ...], *, bare: bool, per_mm: float
) -> float:
    """What ``_find_grid_wire_path`` would have paid for the wire along ``path``: the same
    terms, step for step. Infinite where the search could not have laid it, so a path the
    board has since closed is always worth laying again. ``path`` is a wire's corners, each
    run square to the grid."""
    costs = ctx.opts.costs
    step = ctx.doc.board.pitch * per_mm
    goal = _key(path[-1])
    total = 0.0
    heading = -1
    here = _key(path[0])
    for corner in path[1:]:
        target = _key(corner)
        d_col, d_row = target[0] - here[0], target[1] - here[1]
        if (d_col and d_row) or not (d_col or d_row):
            return math.inf
        turn = _GRID_STEPS.index((_sign(d_col), _sign(d_row)))
        while here != target:
            nxt = (here[0] + _GRID_STEPS[turn][0], here[1] + _GRID_STEPS[turn][1])
            if nxt != goal and not _wire_may_lie_over(ctx, nxt, bare=bare):
                return math.inf
            if bare and _step_crosses_copper(ctx, here, nxt):
                return math.inf
            total += step + (costs.wire_bend if heading not in (-1, turn) else 0.0)
            if nxt != goal:
                if nxt in ctx.covered_holes:
                    total += costs.wire_over_copper
                if nxt in ctx.joint_holes:
                    total += costs.wire_over_joint + costs.wire_over_stack * ctx.end_levels.get(nxt, 0)
                if nxt in ctx.loop_holes:
                    total += costs.wire_into_loop
                if nxt in ctx.under_heads:
                    total += UNDER_HEAD_COST
            if (min(here, nxt), max(here, nxt)) in ctx.covered_steps:
                total += costs.wire_along_copper
            heading = turn
            here = nxt
    return total


def _sign(value: int) -> int:
    return (value > 0) - (value < 0)


def _wire_may_lie_over(ctx: _RouteContext, key: tuple[int, int], *, bare: bool) -> bool:
    """Whether a wire may pass over this hole on its way somewhere else.

    Nothing may lie over a hole that has no pad -- a bore or a finger. A BARE wire touches
    every pad it lies on, so it is also refused wherever something is soldered: a pin, a
    wire's end, another conductor's copper, or the holes a straight bare wire already lies
    across -- the same four the straight bare wire and the trace search refuse.
    """
    if key in ctx.unusable_holes:
        return False
    hole = HoleCoord(col=key[0], row=key[1])
    if ctx.wire_face == "top":
        # On the component side a pin's lead stands up out of its hole into the part, and
        # a body stands over the holes it covers: a wire lies across neither. That keeps
        # it out from under every part (``jumper-under-body``), whatever its height.
        return not (ctx.occupancy.pin_at(hole) or ctx.occupancy.body_covers(hole, "top"))
    if not bare:
        return True
    return not (
        ctx.occupancy.is_copper_blocked(hole, "bottom")
        or ctx.occupancy.pin_at(hole)
        or key in ctx.wire_joint_holes
        or key in ctx.swept_blocked_holes
    )


def _step_crosses_copper(ctx: _RouteContext, a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Would a bare wire stepping from ``a`` to its neighbour ``b`` lie across blocked copper?

    The holes themselves are ``_wire_may_lie_over``'s business; this is copper crossing
    BETWEEN them. ``holes_under_line`` already counts both holes either side of such a gap,
    so on every board measured this refuses nothing the hole test had not -- it is here so
    a step is judged by ``segments_touch``, the one definition DRC's conductor-crossing
    uses, rather than by a sampling that happens to agree. Remembered per step, and asked
    only of the segments whose bounding box covers one of the two holes.
    """
    edge = (a, b) if a <= b else (b, a)
    known = ctx.blocked_edges.get(edge)
    if known is not None:
        return known
    near = set(ctx.segment_cells.get(a, ())) | set(ctx.segment_cells.get(b, ()))
    start, end = HoleCoord(col=a[0], row=a[1]), HoleCoord(col=b[0], row=b[1])
    crosses = any(
        segments_touch(start, end, *ctx.blocked_segments[index]) for index in sorted(near)
    )
    ctx.blocked_edges[edge] = crosses
    return crosses


def _covered_holes(doc: PerfDocument, face: BoardSide = "bottom") -> frozenset[tuple[int, int]]:
    """Every hole a conductor on ``face`` lies across or ends on -- see ``wire_over_copper``."""
    keys: set[tuple[int, int]] = set()
    for conductor in doc.conductors:
        if conductor.side != face:
            continue
        for start, stop in itertools.pairwise(conductor.path):
            keys.update(_keys_under_line(start, stop))
    return frozenset(keys)


def _joint_holes(
    doc: PerfDocument, occupancy: OccupancyIndex, face: BoardSide = "bottom"
) -> frozenset[tuple[int, int]]:
    """Every hole where something is soldered on ``face`` -- see ``wire_over_joint``.

    On the solder side every pin (a through-hole lead is soldered underneath, and its
    trimmed stub stands below the pad); on either, both ends of every conductor on it. A
    wire on the component side may not lie across a pin at all (``_wire_may_lie_over``).
    """
    keys = (
        {_key(hole) for hole in occupancy.occupied_holes() if occupancy.pin_at(hole)}
        if face == "bottom"
        else set()
    )
    for conductor in doc.conductors:
        if conductor.side == face and conductor.path:
            keys.add(_key(conductor.path[0]))
            keys.add(_key(conductor.path[-1]))
    return frozenset(keys)


def _end_levels(
    doc: PerfDocument, lookup: FootprintLookup, face: BoardSide = "bottom"
) -> dict[tuple[int, int], int]:
    """How tall the wires stand that end in each hole on ``face`` -- see
    ``RouterCosts.wire_over_stack``."""
    levels = stacking_layers(doc, lookup=lookup)
    found: dict[tuple[int, int], int] = {}
    for conductor in doc.conductors:
        if conductor.side != face or len(conductor.path) < 2 or contacts_every_path_hole(conductor):
            continue
        level = levels.get(conductor.id, 0)
        for hole in (conductor.path[0], conductor.path[-1]):
            key = _key(hole)
            if level > found.get(key, 0):
                found[key] = level
    return found


def _loop_holes(
    doc: PerfDocument, from_: HoleCoord, to: HoleCoord, face: BoardSide = "bottom"
) -> frozenset[tuple[int, int]]:
    """Where the wires end that a new wire from ``from_`` to ``to`` would have to lie under.

    ``occupancy.stacking_layers`` puts a wire lying across the hole another one ends in
    above it. So every solder-side wire lying across ``from_`` or ``to`` has to be above
    the new one, and so does every wire lying across the end of one of those, and so on.
    The new wire lying across the end of any of them would make each of the two have to be
    above the other -- see ``wire_into_loop``.
    """
    wires = [
        conductor
        for conductor in doc.conductors
        if conductor.side == face
        and len(conductor.path) >= 2
        and not contacts_every_path_hole(conductor)
    ]
    across: list[set[tuple[int, int]]] = []
    for wire in wires:
        ends = {_key(wire.path[0]), _key(wire.path[-1])}
        under = {
            key for start, stop in itertools.pairwise(wire.path) for key in _keys_under_line(start, stop)
        }
        across.append(under - ends)
    below = {_key(from_), _key(to)}
    above: set[int] = set()
    grew = True
    while grew:
        grew = False
        for index, holes in enumerate(across):
            if index not in above and holes & below:
                above.add(index)
                below |= {_key(wires[index].path[0]), _key(wires[index].path[-1])}
                grew = True
    return frozenset(
        key
        for index in above
        for key in (_key(wires[index].path[0]), _key(wires[index].path[-1]))
    ) - {_key(from_), _key(to)}


def _covered_steps(
    doc: PerfDocument, face: BoardSide = "bottom"
) -> frozenset[tuple[tuple[int, int], tuple[int, int]]]:
    """Every step between neighbouring holes a conductor on ``face`` runs along.

    Only a run square to the grid has any: a diagonal one crosses a grid step, which is
    ``wire_over_copper``'s business, and never lies along one.
    """
    steps: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    for conductor in doc.conductors:
        if conductor.side != face:
            continue
        for a, b in itertools.pairwise(conductor.path):
            if a.col != b.col and a.row != b.row:
                continue
            d_col = (b.col > a.col) - (b.col < a.col)
            d_row = (b.row > a.row) - (b.row < a.row)
            here = (a.col, a.row)
            while here != (b.col, b.row):
                there = (here[0] + d_col, here[1] + d_row)
                steps.add((min(here, there), max(here, there)))
                here = there
    return frozenset(steps)


def _segment_cells(
    segments: tuple[tuple[HoleCoord, HoleCoord], ...],
) -> dict[tuple[int, int], tuple[int, ...]]:
    """Which segments' bounding boxes cover each hole -- see ``_step_crosses_copper``."""
    cells: dict[tuple[int, int], list[int]] = {}
    for index, (a, b) in enumerate(segments):
        for col in range(min(a.col, b.col), max(a.col, b.col) + 1):
            for row in range(min(a.row, b.row), max(a.row, b.row) + 1):
                cells.setdefault((col, row), []).append(index)
    return {cell: tuple(indices) for cell, indices in cells.items()}


def _corners(holes: list[HoleCoord]) -> tuple[HoleCoord, ...]:
    """The two ends and every hole where the run turns: what a wire's ``path`` records."""
    kept = [holes[0]]
    for before, here, after in zip(holes, holes[1:], holes[2:], strict=False):
        if (here.col - before.col, here.row - before.row) != (
            after.col - here.col,
            after.row - here.row,
        ):
            kept.append(here)
    kept.append(holes[-1])
    return tuple(kept)


# ---------------------------------------------------------------------------
# Helpers used by callers
# ---------------------------------------------------------------------------


def connection_length_mm(from_: HoleCoord, to: HoleCoord, board: Board) -> float:
    """Straight-line distance in mm, for callers ordering work by how far apart pins are."""
    a = hole_to_mm(from_, board)
    b = hole_to_mm(to, board)
    return math.hypot(b.x - a.x, b.y - a.y)
