"""PCB fabrication export: Gerber X2 layers and Excellon drill files in one ZIP.

A perfboard layout is often a prototype on the way to a manufactured 2-layer PCB.
This module turns a placed and wired ``PerfDocument`` into a standard 2-layer
through-hole PCB fabrication package (Gerber X2 + Excellon drill, KiCad / Protel
naming) that fabs such as JLCPCB, PCBWay and OSH Park accept directly:

* ``<name>-F_Cu.gtl`` / ``<name>-B_Cu.gbl`` — Top and bottom copper (PTH pads,
  plated vias, edge fingers, and copper tracks).
* ``<name>-F_Mask.gts`` / ``<name>-B_Mask.gbs`` — Top and bottom solder mask
  openings over component pads and edge fingers (vias tented).
* ``<name>-F_Silkscreen.gto`` / ``<name>-B_Silkscreen.gbo`` — Component outlines,
  pin-1 markers, reference designators and board notes in a 0.15 mm stroke font.
* ``<name>-Edge_Cuts.gm1`` — Board outline rectangle from ``board_outline_mm``.
* ``<name>-PTH.drl`` — Plated through-hole Excellon drill file (component pins
  and vias, metric with explicit decimal points).
* ``<name>-NPTH.drl`` — Non-plated Excellon drill file for mounting holes
  (included when the board carries mounting holes).

**WHY A 2-LAYER CONVERTER RATHER THAN A LITERAL COPY.** On a perfboard, an
insulated wire carries a plastic jacket: it may cross a bare solder trace on the
bottom side and pass straight over another net's pin without shorting. Etched PCB
copper has no plastic jacket, and a plated through-hole pad exists on BOTH faces,
so copying perfboard wires literally onto ``B_Cu`` or ``F_Cu`` would produce dead
shorts on almost every real board.

Instead, the exporter preserves every conflict-free perfboard path on its own face
(promoting a bottom insulated wire straight to ``F_Cu`` whenever its exact path is
clear there) and routes only the remaining colliding or over-pin connections on a
2-layer half-pitch (1.27 mm) PCB grid with plated vias, maintaining safe fab
clearances to every foreign pad, track, via and mounting bore.

**THE FRAME.** Millimetres, ``+X`` right and ``+Y`` up, with the board's
bottom-left corner at ``(0, 0)`` viewed from the component side (top), matching
the Ucamco Gerber X2 specification and KiCad fabrication output.

Pure and deterministic, like every engine module: no Qt, no VTK, no filesystem,
no wall clock and no RNG.
"""

from __future__ import annotations

import heapq
import io
import math
import re
import unicodedata
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from .connectivity import FootprintLookup, PhysicalNet, extract_physical_nets
from .drc import placed_body_box
from .geometry import (
    RectMm,
    all_pin_holes,
    board_note_centre_mm,
    board_outline_mm,
    edge_finger_rect,
    finger_cell_mm,
    finger_cells,
    format_hole,
    hole_key,
    hole_to_mm,
    is_inside_board,
    mounting_hole_centre_mm,
    path_point_mm,
    surviving_finger_holes,
    unusable_holes,
)
from .model import (
    Board,
    BoardFace,
    BoardSide,
    BodyArchetype,
    Conductor,
    HoleCoord,
    Mm,
    PerfDocument,
    Point2,
    contacts_every_path_hole,
)
from .stripboard import board_joins_holes, segment_of
from .version import __version__

type PointMm = tuple[float, float]
type PadShape = Literal["circle", "rect", "obround"]
type PadKind = Literal["component", "via", "finger", "mounting"]

#: Archetypes whose body is drawn as a circle on silkscreen (matching step_export).
_ROUND_SILK_ARCHETYPES: frozenset[BodyArchetype] = frozenset(
    {"radial-electrolytic", "led-round", "potentiometer"}
)

#: Deterministic ZIP entry timestamp used when the caller supplies no clock.
_DEFAULT_ZIP_DATE: tuple[int, int, int, int, int, int] = (2026, 1, 1, 0, 0, 0)

#: Gerber 4.6 integer scaling (nanometres per millimetre).
_GERBER_SCALE = 1_000_000

#: Minimum copper-to-board-edge clearance for routed tracks/vias (mm).
_EDGE_CLEARANCE_MM = 0.35

#: Minimum stroke width for fab-legible silkscreen (mm; JLCPCB min is 0.15 mm).
_SILK_WIDTH_MM = 0.15


# ---------------------------------------------------------------------------
# Public options & fabrication data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FabOptions:
    """Design rules for converting a perfboard layout into a 2-layer PCB."""

    #: Copper width for signal tracks on full-grid runs (mm).
    signal_track_mm: Mm = 0.30
    #: Copper width for signal tracks routed through half-pitch channels (mm).
    channel_track_mm: Mm = 0.25
    #: Copper width for power and ground tracks on full-grid runs (mm).
    power_track_mm: Mm = 0.50
    #: Copper width for power and ground tracks through half-pitch channels (mm).
    power_channel_track_mm: Mm = 0.30
    #: Minimum copper-to-copper clearance (mm; JLCPCB 2-layer min is 0.127-0.15 mm).
    min_clearance_mm: Mm = 0.16
    #: Outer copper diameter of plated vias (mm; JLCPCB min is 0.45 mm).
    via_pad_mm: Mm = 0.80
    #: Finished drill diameter of plated vias (mm; JLCPCB min is 0.30 mm).
    via_drill_mm: Mm = 0.40
    #: Solder mask expansion per side around component pads and fingers (mm).
    mask_expansion_mm: Mm = 0.05
    #: Board outline stroke width on Edge_Cuts (mm).
    outline_width_mm: Mm = 0.10
    #: Whether to emit component outlines, pin-1 markers and ref designators on silkscreen.
    include_silkscreen: bool = True


@dataclass(frozen=True, slots=True)
class FabPad:
    """One copper pad, via, edge finger or non-plated mounting bore."""

    x: float
    y: float
    width: float
    height: float
    shape: PadShape
    drill: float | None
    plated: bool
    layers: BoardFace | Literal["none"]
    net_key: str | None
    kind: PadKind


@dataclass(frozen=True, slots=True)
class FabTrack:
    """One copper polyline on ``F_Cu`` (``"top"``) or ``B_Cu`` (``"bottom"``)."""

    layer: BoardSide
    width: float
    points: tuple[PointMm, ...]
    net_key: str
    source_id: str | None = None


@dataclass(frozen=True, slots=True)
class FabSilkLine:
    """One silkscreen vector polyline on ``F_Silkscreen`` or ``B_Silkscreen``."""

    layer: BoardSide
    width: float
    points: tuple[PointMm, ...]


@dataclass(frozen=True, slots=True)
class FabStats:
    """Summary counts of the generated 2-layer PCB."""

    component_pads: int
    vias: int
    edge_fingers: int
    mounting_holes: int
    top_tracks: int
    bottom_tracks: int
    direct_conductors: int
    rerouted_conductors: int
    unrouted_conductors: int


@dataclass(frozen=True, slots=True)
class FabBoard:
    """Intermediate 2-layer PCB geometry derived from a ``PerfDocument``."""

    width_mm: float
    height_mm: float
    pads: tuple[FabPad, ...]
    tracks: tuple[FabTrack, ...]
    silk_lines: tuple[FabSilkLine, ...]
    warnings: tuple[str, ...]
    stats: FabStats


@dataclass(frozen=True, slots=True)
class GerberPackage:
    """A complete fabrication file set ready to write as a ZIP or directory."""

    prefix: str
    board: FabBoard
    files: tuple[tuple[str, str], ...]

    def to_zip_bytes(self, timestamp: str | None = None) -> bytes:
        """Pack every Gerber and Excellon file into a deterministic ZIP archive."""
        date_time = _zip_datetime(timestamp)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for filename, content in self.files:
                info = zipfile.ZipInfo(filename=filename, date_time=date_time)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                zf.writestr(info, content.encode("ascii"))
        return buf.getvalue()


# ---------------------------------------------------------------------------
# Coordinate conversion & sizing helpers
# ---------------------------------------------------------------------------


def _to_gerber(point: Point2, outline: RectMm) -> PointMm:
    """Convert Perfboard Studio mm (+Y down) to Gerber mm (+Y up, origin bottom-left)."""
    bottom = outline.y + outline.height
    return (round(point.x - outline.x, 6), round(bottom - point.y, 6))


def _effective_pad_and_drill(board: Board, options: FabOptions) -> tuple[float, float]:
    """Safe fabricated PTH pad and drill diameters for ``board``.

    Preserves ``board.drill_diameter`` (clamped >= 0.30 mm) and chooses a pad diameter
    with at least a 0.25 mm annular ring while keeping room for a half-pitch routing
    channel between adjacent pads when the board pitch allows it.
    """
    drill = max(0.30, float(board.drill_diameter))
    min_pad = drill + 0.50
    # Leave room for a half-pitch channel track + 2*clearance between adjacent pads.
    channel_cap = board.pitch - options.channel_track_mm - 2.0 * options.min_clearance_mm - 0.16
    max_pad = max(min_pad, min(board.pitch - 0.20, channel_cap))
    pad = min(max(float(board.pad_diameter), min_pad), max_pad)
    return (round(pad, 3), round(drill, 3))


def _sanitize_prefix(name: str) -> str:
    """Turn a document name into a fab-safe ASCII filename stem."""
    normalized = unicodedata.normalize("NFKD", name or "board")
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_only).strip("._-")
    return cleaned or "board"


def _ascii_clean(text: str) -> str:
    """Replace non-ASCII characters with safe ASCII approximations for Gerber/Excellon."""
    normalized = unicodedata.normalize("NFKD", text)
    return normalized.encode("ascii", "ignore").decode("ascii")


def _zip_datetime(timestamp: str | None) -> tuple[int, int, int, int, int, int]:
    """Parse an ISO-8601 timestamp into a ZIP ``date_time`` tuple, or return the default."""
    if not timestamp:
        return _DEFAULT_ZIP_DATE
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})", timestamp.strip())
    if not match:
        return _DEFAULT_ZIP_DATE
    year, month, day, hour, minute, second = (int(g) for g in match.groups())
    if year < 1980:
        return _DEFAULT_ZIP_DATE
    return (year, month, day, hour, minute, second)


# ---------------------------------------------------------------------------
# 2-layer half-grid PCB router & converter
# ---------------------------------------------------------------------------


type _GridNode = tuple[int, int]  # (2*col, 2*row) on the half-pitch grid
type _LayerIdx = Literal[0, 1]  # 0 = bottom (B_Cu), 1 = top (F_Cu)

_SIDE_TO_IDX: dict[BoardSide, _LayerIdx] = {"bottom": 0, "top": 1}
_IDX_TO_SIDE: tuple[BoardSide, BoardSide] = ("bottom", "top")


@dataclass(slots=True)
class _RouteRequest:
    source_id: str | None
    net_key: str
    start: _GridNode
    end: _GridNode
    preferred_layer: _LayerIdx
    full_width: float
    channel_width: float
    orig_points: tuple[_GridNode, ...]
    exact_allowed: bool


class _HalfGridBoard:
    """2-layer half-pitch routing grid with exact clearance checks."""

    def __init__(
        self,
        board: Board,
        outline: RectMm,
        pad_diameter: float,
        options: FabOptions,
        mounting_keepouts: tuple[tuple[float, float, float], ...],
    ) -> None:
        self.board = board
        self.outline = outline
        self.width_mm = outline.width
        self.height_mm = outline.height
        self.pad_radius = pad_diameter / 2.0
        self.via_radius = options.via_pad_mm / 2.0
        self.options = options
        self.mounting_keepouts = mounting_keepouts

        # Grid coordinate bounds inside the board outline (with copper-to-edge clearance).
        half_pitch = board.pitch / 2.0
        margin_mm = _EDGE_CLEARANCE_MM + options.channel_track_mm / 2.0
        min_gx = math.ceil((outline.x + margin_mm) / half_pitch)
        max_gx = math.floor((outline.x + outline.width - margin_mm) / half_pitch)
        min_gy = math.ceil((outline.y + margin_mm) / half_pitch)
        max_gy = math.floor((outline.y + outline.height - margin_mm) / half_pitch)
        # Always include all valid integer holes on the board.
        self.min_gx = min(min_gx, 0)
        self.max_gx = max(max_gx, 2 * (board.cols - 1))
        self.min_gy = min(min_gy, 0)
        self.max_gy = max(max_gy, 2 * (board.rows - 1))

        #: Through-hole component pads & fixed pinless junctions: node -> net_key.
        self.pth_pads: dict[_GridNode, str] = {}
        #: Plated vias (pinless through-holes): node -> net_key.
        self.vias: dict[_GridNode, str] = {}
        #: Layer occupancy: layer_idx -> {node -> net_key}.
        self.copper: tuple[dict[_GridNode, str], dict[_GridNode, str]] = ({}, {})
        #: Undirected edges occupied per layer: layer_idx -> {edge -> net_key}.
        self.edges: tuple[
            dict[tuple[_GridNode, _GridNode], str],
            dict[tuple[_GridNode, _GridNode], str],
        ] = ({}, {})

        #: Precomputed nodes blocked by mounting holes (tracks vs vias).
        self._mh_track_blocked: set[_GridNode] = set()
        self._mh_via_blocked: set[_GridNode] = set()
        if mounting_keepouts:
            t_pad = options.channel_track_mm / 2.0 + 0.30
            v_pad = self.via_radius + 0.30
            for gx in range(self.min_gx, self.max_gx + 1):
                for gy in range(self.min_gy, self.max_gy + 1):
                    px, py = self.node_to_gerber((gx, gy))
                    for mx, my, mr in mounting_keepouts:
                        dist = math.hypot(px - mx, py - my)
                        if dist < mr + t_pad:
                            self._mh_track_blocked.add((gx, gy))
                        if dist < mr + v_pad:
                            self._mh_via_blocked.add((gx, gy))

    def node_to_gerber(self, node: _GridNode) -> PointMm:
        half = self.board.pitch / 2.0
        px = node[0] * half
        py = node[1] * half
        return _to_gerber(Point2(px, py), self.outline)

    def in_bounds(self, node: _GridNode) -> bool:
        return self.min_gx <= node[0] <= self.max_gx and self.min_gy <= node[1] <= self.max_gy

    def _edge_key(self, a: _GridNode, b: _GridNode) -> tuple[_GridNode, _GridNode]:
        return (a, b) if a <= b else (b, a)

    def can_use_node(self, node: _GridNode, layer: _LayerIdx, net_key: str) -> bool:
        if not self.in_bounds(node):
            return False
        if node in self._mh_track_blocked:
            return False
        pth_owner = self.pth_pads.get(node)
        if pth_owner is not None and pth_owner != net_key:
            return False
        via_owner = self.vias.get(node)
        if via_owner is not None and via_owner != net_key:
            return False
        cu_owner = self.copper[layer].get(node)
        return not (cu_owner is not None and cu_owner != net_key)

    def can_place_via(self, node: _GridNode, net_key: str) -> bool:
        """Whether a plated via for ``net_key`` is safe at ``node``."""
        if not self.in_bounds(node):
            return False
        if node in self._mh_via_blocked:
            return False
        # Already a PTH pad or via for this net -> free layer change!
        if self.pth_pads.get(node) == net_key or self.vias.get(node) == net_key:
            return True
        if node in self.pth_pads or node in self.vias:
            return False
        # Must not hit foreign copper on EITHER layer.
        for layer_idx in (0, 1):
            cu_owner = self.copper[layer_idx].get(node)
            if cu_owner is not None and cu_owner != net_key:
                return False
        # Must clear every foreign PTH pad (a via at (2c+1, 2r) next to a 1.8 mm pad at (2c, 2r)
        # would violate pad-to-via clearance, whereas (2c+1, 2r+1) clears by ~0.50 mm).
        nx, ny = self.node_to_gerber(node)
        min_pad_dist = self.pad_radius + self.via_radius + self.options.min_clearance_mm
        gx, gy = node
        for dx in (-2, -1, 0, 1, 2):
            for dy in (-2, -1, 0, 1, 2):
                cand = (gx + dx, gy + dy)
                owner = self.pth_pads.get(cand)
                if owner is not None and owner != net_key:
                    cx, cy = self.node_to_gerber(cand)
                    if math.hypot(nx - cx, ny - cy) < min_pad_dist - 1e-6:
                        return False
        min_via_dist = 2.0 * self.via_radius + self.options.min_clearance_mm
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                cand = (gx + dx, gy + dy)
                owner = self.vias.get(cand)
                if owner is not None and owner != net_key:
                    cx, cy = self.node_to_gerber(cand)
                    if math.hypot(nx - cx, ny - cy) < min_via_dist - 1e-6:
                        return False
        return True

    def is_path_clear(self, nodes: list[_GridNode], layer: _LayerIdx, net_key: str) -> bool:
        """Whether a single-layer orthogonal polyline crosses nothing of another net and no bore."""
        expanded = _expand_orthogonal_grid(nodes) if len(nodes) >= 2 else None
        if expanded is None or not all(self.can_use_node(node, layer, net_key) for node in expanded):
            return False
        return all(
            self.edges[layer].get(self._edge_key(a, b), net_key) == net_key for a, b in pairwise(expanded)
        )

    def try_commit_orthogonal_path(
        self,
        nodes: list[_GridNode],
        layer: _LayerIdx,
        net_key: str,
    ) -> bool:
        """Check and commit a single-layer orthogonal half-grid polyline if clear."""
        if not self.is_path_clear(nodes, layer, net_key):
            return False
        expanded = _expand_orthogonal_grid(nodes)
        assert expanded is not None
        for node in expanded:
            self.copper[layer][node] = net_key
        for a, b in pairwise(expanded):
            self.edges[layer][self._edge_key(a, b)] = net_key
        return True

    def commit_routed_states(
        self,
        states: list[tuple[_GridNode, _LayerIdx]],
        net_key: str,
        full_width: float,
        channel_width: float,
        source_id: str | None,
    ) -> list[FabTrack]:
        """Commit a routed 2-layer state sequence and return simplified ``FabTrack`` segments."""
        tracks: list[FabTrack] = []
        if len(states) < 2:
            return tracks

        # Split into contiguous same-layer runs and register vias at layer changes.
        run_layer = states[0][1]
        run_nodes: list[_GridNode] = [states[0][0]]
        for prev_state, cur_state in pairwise(states):
            prev_node, prev_layer = prev_state
            cur_node, cur_layer = cur_state
            if cur_layer != prev_layer:
                # Flush previous layer run if it has at least one segment.
                if len(run_nodes) >= 2:
                    tracks.append(
                        self._flush_run(run_nodes, run_layer, net_key, full_width, channel_width, source_id)
                    )
                # Place a plated via if this node is not already a component PTH pad.
                if prev_node not in self.pth_pads:
                    self.vias[prev_node] = net_key
                self.copper[prev_layer][prev_node] = net_key
                self.copper[cur_layer][cur_node] = net_key
                run_layer = cur_layer
                run_nodes = [cur_node]
            else:
                run_nodes.append(cur_node)

        if len(run_nodes) >= 2:
            tracks.append(
                self._flush_run(run_nodes, run_layer, net_key, full_width, channel_width, source_id)
            )
        return tracks

    def _flush_run(
        self,
        run_nodes: list[_GridNode],
        layer: _LayerIdx,
        net_key: str,
        full_width: float,
        channel_width: float,
        source_id: str | None,
    ) -> FabTrack:
        for node in run_nodes:
            self.copper[layer][node] = net_key
        for a, b in pairwise(run_nodes):
            self.edges[layer][self._edge_key(a, b)] = net_key
        # If any node in this run passes adjacent to a foreign PTH pad, use channel_width.
        width = full_width
        if any(self._touches_channel_of_foreign_pad(n, net_key) for n in run_nodes):
            width = min(full_width, channel_width)
        simplified = _simplify_grid_polyline(run_nodes)
        pts = tuple(self.node_to_gerber(n) for n in simplified)
        return FabTrack(
            layer=_IDX_TO_SIDE[layer],
            width=round(width, 3),
            points=pts,
            net_key=net_key,
            source_id=source_id,
        )

    def _touches_channel_of_foreign_pad(self, node: _GridNode, net_key: str) -> bool:
        gx, gy = node
        if gx % 2 == 0 and gy % 2 == 0:
            return False
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            owner = self.pth_pads.get((gx + dx, gy + dy))
            if owner is not None and owner != net_key:
                return True
        return False

    def astar_route(
        self,
        req: _RouteRequest,
    ) -> list[tuple[_GridNode, _LayerIdx]] | None:
        """2-layer A* router on the half-pitch grid from ``req.start`` to ``req.end``."""
        start = req.start
        end = req.end
        if start == end:
            return [(start, req.preferred_layer)]

        net_key = req.net_key
        # Determine which layers can start/end without adding an illegal via.
        start_layers: list[_LayerIdx] = []
        end_layers: list[_LayerIdx] = []
        for layer_idx in (0, 1):
            if self.can_use_node(start, layer_idx, net_key):
                start_layers.append(layer_idx)
            if self.can_use_node(end, layer_idx, net_key):
                end_layers.append(layer_idx)
        if not start_layers or not end_layers:
            return None

        # Bounding box hint from original perfboard path for gentle tie-breaking.
        orig_xs = [p[0] for p in req.orig_points]
        orig_ys = [p[1] for p in req.orig_points]
        bbox = (min(orig_xs), min(orig_ys), max(orig_xs), max(orig_ys))

        # State: (gx, gy, layer, dir_idx) where dir_idx in 0..3 or 4 = start/via.
        type State = tuple[int, int, _LayerIdx, int]
        dirs: tuple[tuple[int, int], ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))

        # Priority queue entries: (f_score, tie_counter, g_score, state)
        pq: list[tuple[float, int, float, State]] = []
        best_g: dict[State, float] = {}
        came_from: dict[State, State] = {}
        counter = 0

        for layer_idx in start_layers:
            init_cost = 0.0 if layer_idx == req.preferred_layer else 0.15
            # If start is a pinless node that already has copper on the OTHER layer only,
            # starting on a new layer requires a legal via there.
            if (
                start not in self.pth_pads
                and start not in self.vias
                and self.copper[1 - layer_idx].get(start) == net_key
                and self.copper[layer_idx].get(start) != net_key
                and not self.can_place_via(start, net_key)
            ):
                continue
            st: State = (start[0], start[1], layer_idx, 4)
            best_g[st] = init_cost
            h = float(abs(start[0] - end[0]) + abs(start[1] - end[1]))
            heapq.heappush(pq, (init_cost + h, counter, init_cost, st))
            counter += 1

        end_layer_set = set(end_layers)
        goal_state: State | None = None
        expansions = 0
        max_expansions = max(12_000, (self.max_gx - self.min_gx + 2) * (self.max_gy - self.min_gy + 2) * 8)

        while pq and expansions < max_expansions:
            _f, _tie, g, st = heapq.heappop(pq)
            if g > best_g.get(st, math.inf) + 1e-9:
                continue
            gx, gy, layer, prev_dir = st
            if (gx, gy) == end and layer in end_layer_set:
                # Check if ending on this layer at a pinless node requires a via to meet existing copper.
                if (
                    end not in self.pth_pads
                    and end not in self.vias
                    and self.copper[1 - layer].get(end) == net_key
                    and self.copper[layer].get(end) != net_key
                    and not self.can_place_via(end, net_key)
                ):
                    pass
                else:
                    goal_state = st
                    break

            expansions += 1
            cur_node = (gx, gy)

            # 1) Orthogonal moves on the same layer.
            for d_idx, (dx, dy) in enumerate(dirs):
                nx, ny = gx + dx, gy + dy
                nxt = (nx, ny)
                if not self.can_use_node(nxt, layer, net_key):
                    continue
                ek = self._edge_key(cur_node, nxt)
                e_owner = self.edges[layer].get(ek)
                if e_owner is not None and e_owner != net_key:
                    continue

                # Step cost: slightly cheaper to reuse existing copper of the same net.
                step_cost = 0.25 if e_owner == net_key else 1.0
                # Mild preference for natural orientation (bottom horizontal/vertical parity is free,
                # slight bias for preferred layer, mild penalty for hugging a foreign pad channel).
                if prev_dir < 4 and prev_dir != d_idx:
                    step_cost += 0.35
                if self._touches_channel_of_foreign_pad(nxt, net_key):
                    step_cost += 0.15
                if nx < bbox[0] - 2 or nx > bbox[2] + 2 or ny < bbox[1] - 2 or ny > bbox[3] + 2:
                    step_cost += 0.08

                ng = g + step_cost
                nst: State = (nx, ny, layer, d_idx)
                if ng + 1e-9 < best_g.get(nst, math.inf):
                    best_g[nst] = ng
                    came_from[nst] = st
                    h = float(abs(nx - end[0]) + abs(ny - end[1]))
                    heapq.heappush(pq, (ng + h, counter, ng, nst))
                    counter += 1

            # 2) Layer change (through own PTH pad/via for nearly free, or drop a new via).
            other_layer: _LayerIdx = 1 if layer == 0 else 0
            if self.can_place_via(cur_node, net_key) and self.can_use_node(cur_node, other_layer, net_key):
                already_thru = (
                    self.pth_pads.get(cur_node) == net_key or self.vias.get(cur_node) == net_key
                )
                via_cost = 0.2 if already_thru else 4.5
                ng = g + via_cost
                nst = (gx, gy, other_layer, 4)
                if ng + 1e-9 < best_g.get(nst, math.inf):
                    best_g[nst] = ng
                    came_from[nst] = st
                    h = float(abs(gx - end[0]) + abs(gy - end[1]))
                    heapq.heappush(pq, (ng + h, counter, ng, nst))
                    counter += 1

        if goal_state is None:
            return None

        # Reconstruct (node, layer) sequence.
        rev: list[tuple[_GridNode, _LayerIdx]] = []
        cur: State | None = goal_state
        while cur is not None:
            rev.append(((cur[0], cur[1]), cur[2]))
            cur = came_from.get(cur)
        rev.reverse()
        return rev


def _expand_orthogonal_grid(nodes: list[_GridNode]) -> list[_GridNode] | None:
    """Expand an orthogonal polyline on the half-grid into unit-step cells, or ``None`` if diagonal."""
    if len(nodes) < 2:
        return None
    out: list[_GridNode] = [nodes[0]]
    for a, b in pairwise(nodes):
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        if dx == 0 and dy == 0:
            continue
        if dx != 0 and dy != 0:
            return None
        step_x = 0 if dx == 0 else (1 if dx > 0 else -1)
        step_y = 0 if dy == 0 else (1 if dy > 0 else -1)
        steps = abs(dx) + abs(dy)
        cx, cy = a
        for _ in range(steps):
            cx += step_x
            cy += step_y
            out.append((cx, cy))
    return out if len(out) >= 2 else None


def _simplify_grid_polyline(nodes: list[_GridNode]) -> list[_GridNode]:
    """Drop collinear intermediate vertices from a grid polyline."""
    if len(nodes) <= 2:
        return list(nodes)
    out: list[_GridNode] = [nodes[0]]
    for mid, nxt in pairwise(nodes[1:]):
        prev = out[-1]
        if prev == mid:
            continue
        # Collinear check
        if (mid[0] - prev[0]) * (nxt[1] - mid[1]) == (mid[1] - prev[1]) * (nxt[0] - mid[0]):
            continue
        out.append(mid)
    if nodes[-1] != out[-1]:
        out.append(nodes[-1])
    return out


# ---------------------------------------------------------------------------
# Document -> FabBoard conversion
# ---------------------------------------------------------------------------


def _net_widths(
    net: PhysicalNet,
    doc: PerfDocument,
    options: FabOptions,
) -> tuple[float, float]:
    """Full-grid and half-grid channel track widths (mm) for ``net``."""
    # Match physical net to any declared schematic net to pick up power/ground class.
    pin_set = {(p.component_ref, p.pin) for p in net.pins}
    is_power = False
    for snet in doc.nets:
        if snet.net_class in ("power", "ground") and any(
            (n.component_ref, n.pin) in pin_set for n in snet.nodes
        ):
            is_power = True
            break
    if is_power:
        return (options.power_track_mm, options.power_channel_track_mm)
    return (options.signal_track_mm, options.channel_track_mm)


def _node_name(node: _GridNode, board: Board) -> str:
    return format_hole(HoleCoord(node[0] // 2, node[1] // 2), board)


def build_fab_board(
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: FabOptions | None = None,
) -> FabBoard:
    """Convert ``doc`` into a 2-layer through-hole ``FabBoard`` ready for Gerber export."""
    opts = options or FabOptions()
    board = doc.board
    outline = board_outline_mm(board)
    pad_d, drill_d = _effective_pad_and_drill(board, opts)
    warnings: list[str] = []

    # 1) Electrical connectivity from the engine's single source of truth.
    phys_nets = extract_physical_nets(doc, lookup)
    net_by_hole: dict[str, str] = {}
    net_by_conductor: dict[str, str] = {}
    net_widths_map: dict[str, tuple[float, float]] = {}
    for pnet in phys_nets:
        net_widths_map[pnet.id] = _net_widths(pnet, doc, opts)
        for node in pnet.nodes:
            net_by_hole.setdefault(hole_key(node.hole), pnet.id)
        for cid in pnet.conductor_ids:
            net_by_conductor[cid] = pnet.id

    # 2) Mounting holes (non-plated bores + routing keepouts).
    mounting_pads: list[FabPad] = []
    mounting_keepouts: list[tuple[float, float, float]] = []
    for mh in doc.mounting_holes:
        centre = mounting_hole_centre_mm(mh, board)
        gx, gy = _to_gerber(centre, outline)
        mounting_pads.append(
            FabPad(
                x=gx,
                y=gy,
                width=mh.diameter,
                height=mh.diameter,
                shape="circle",
                drill=round(mh.diameter, 3),
                plated=False,
                layers="none",
                net_key=None,
                kind="mounting",
            )
        )
        mounting_keepouts.append((gx, gy, mh.diameter / 2.0))

    grid = _HalfGridBoard(board, outline, pad_d, opts, tuple(mounting_keepouts))

    # 3) Component PTH pads.
    component_pads: list[FabPad] = []
    pin_pad_seen: set[_GridNode] = set()
    for comp in sorted(doc.components, key=lambda c: (c.ref, c.id)):
        fp = lookup(comp.footprint_id)
        if fp is None:
            warnings.append(f"Skipped unknown footprint {comp.footprint_id!r} on {comp.ref}.")
            continue
        for _pin, coord in all_pin_holes(comp, fp):
            if not is_inside_board(coord, board):
                continue
            gnode: _GridNode = (2 * coord.col, 2 * coord.row)
            nkey = net_by_hole.get(hole_key(coord), f"pin:{comp.ref}:{coord.col}:{coord.row}")
            if gnode in pin_pad_seen:
                continue
            pin_pad_seen.add(gnode)
            grid.pth_pads[gnode] = nkey
            px, py = _to_gerber(hole_to_mm(coord, board), outline)
            component_pads.append(
                FabPad(
                    x=px,
                    y=py,
                    width=pad_d,
                    height=pad_d,
                    shape="circle",
                    drill=drill_d,
                    plated=True,
                    layers="both",
                    net_key=nkey,
                    kind="component",
                )
            )

    # 4) Edge connector fingers (on-grid and outside fingers).
    finger_pads: list[FabPad] = []
    cells = finger_cells(doc)
    outside_finger_keys = set(cells)
    for conn in doc.edge_connectors:
        if conn.outside:
            for key, cell in sorted(cells.items()):
                if cell.connector.id != conn.id:
                    continue
                fnkey: str | None = net_by_hole.get(key)
                fx, fy = _to_gerber(finger_cell_mm(cell, board), outline)
                rect = edge_finger_rect(cell.connector, cell.beside, board)
                shape: PadShape = "obround" if conn.shape == "stadium" else "rect"
                finger_pads.append(
                    FabPad(
                        x=fx,
                        y=fy,
                        width=round(rect.width, 3),
                        height=round(rect.height, 3),
                        shape=shape,
                        drill=None,
                        plated=True,
                        layers=conn.face,
                        net_key=fnkey,
                        kind="finger",
                    )
                )
        else:
            for hole in surviving_finger_holes(doc, conn):
                rect = edge_finger_rect(conn, hole, board)
                cx = rect.x + rect.width / 2.0
                cy = rect.y + rect.height / 2.0
                fx, fy = _to_gerber(Point2(cx, cy), outline)
                fnkey = net_by_hole.get(hole_key(hole))
                shape = "obround" if conn.shape == "stadium" else "rect"
                finger_pads.append(
                    FabPad(
                        x=fx,
                        y=fy,
                        width=round(rect.width, 3),
                        height=round(rect.height, 3),
                        shape=shape,
                        drill=None,
                        plated=True,
                        layers=conn.face,
                        net_key=fnkey,
                        kind="finger",
                    )
                )

    # 5) Collect pinless endpoint holes used by conductors so no foreign track steals them.
    unusable = unusable_holes(doc)
    pinless_endpoints: dict[_GridNode, str] = {}
    for cond in doc.conductors:
        cond_nkey = net_by_conductor.get(cond.id)
        if cond_nkey is None or len(cond.path) < 2:
            continue
        endpoints = cond.path if contacts_every_path_hole(cond) else (cond.path[0], cond.path[-1])
        for h in endpoints:
            hk = hole_key(h)
            if hk in outside_finger_keys or not is_inside_board(h, board) or hk in unusable:
                continue
            gnode = (2 * h.col, 2 * h.row)
            if gnode not in grid.pth_pads:
                pinless_endpoints.setdefault(gnode, cond_nkey)

    # 6) Built-in board copper segments on stripboard / breadboard / solderable-breadboard.
    tracks: list[FabTrack] = []
    pending_requests: list[_RouteRequest] = []
    if board_joins_holes(board):
        seg_holes: dict[tuple[int, int], list[HoleCoord]] = defaultdict(list)
        # Active holes: pins and conductor endpoints on the board.
        active_coords: set[HoleCoord] = set()
        for gnode in grid.pth_pads:
            active_coords.add(HoleCoord(gnode[0] // 2, gnode[1] // 2))
        for gnode in pinless_endpoints:
            active_coords.add(HoleCoord(gnode[0] // 2, gnode[1] // 2))
        for h in sorted(active_coords, key=lambda c: (c.row, c.col)):
            seg = segment_of(doc, h)
            if seg is not None:
                seg_holes[seg].append(h)
        for _seg_id, holes in sorted(seg_holes.items()):
            if len(holes) < 2:
                continue
            holes.sort(key=lambda c: (c.row, c.col))
            nkey = net_by_hole.get(hole_key(holes[0]), f"strip:{holes[0].col}:{holes[0].row}")
            fw, cw = net_widths_map.get(nkey, (opts.signal_track_mm, opts.channel_track_mm))
            nodes = [(2 * hole.col, 2 * hole.row) for hole in holes]
            # In one piece where it can be. Copper that is wide enough to pass a screw hole on the
            # board can lie too near it for a track down its middle: then hole by hole, and the
            # stretch at the screw goes round it like any wire.
            runs = [(nodes[0], nodes[-1])]
            if not grid.is_path_clear([nodes[0], nodes[-1]], 0, nkey):
                runs = list(pairwise(nodes))
            for start, end in runs:
                if grid.try_commit_orthogonal_path([start, end], 0, nkey):
                    pts = tuple(grid.node_to_gerber(n) for n in (start, end))
                    tracks.append(
                        FabTrack(layer="bottom", width=round(fw, 3), points=pts, net_key=nkey, source_id="strip")
                    )
                else:
                    pending_requests.append(
                        _RouteRequest(
                            source_id=f"strip:{start[0] // 2}:{start[1] // 2}",
                            net_key=nkey,
                            start=start,
                            end=end,
                            preferred_layer=0,
                            full_width=fw,
                            channel_width=cw,
                            orig_points=(start, end),
                            exact_allowed=False,
                        )
                    )

    # 7) Separate outside-finger rail conductors (drawn directly via path_point_mm) from grid conductors.
    direct_count = 0
    rerouted_count = 0
    unrouted_count = 0

    grid_conductors: list[Conductor] = []
    for cond in doc.conductors:
        if len(cond.path) < 2:
            continue
        if any(hole_key(h) in outside_finger_keys for h in cond.path):
            nkey = net_by_conductor.get(cond.id, f"cond:{cond.id}")
            fw, _cw = net_widths_map.get(nkey, (opts.signal_track_mm, opts.channel_track_mm))
            pts = tuple(_to_gerber(path_point_mm(h, board, cells), outline) for h in cond.path)
            tracks.append(
                FabTrack(
                    layer=cond.side,
                    width=round(fw, 3),
                    points=pts,
                    net_key=nkey,
                    source_id=cond.id,
                )
            )
            direct_count += 1
        else:
            grid_conductors.append(cond)

    # 8) Build route requests, prioritizing bare copper (solder traces & lead bends) first,
    #    then bare wires, then top jumpers & insulated wires.
    def _conductor_priority(c: Conductor) -> tuple[int, int, str]:
        if c.kind in ("solder-trace", "solder-trace-wired", "strip"):
            tier = 0
        elif c.kind == "lead-bend":
            tier = 1
        elif c.kind == "bare-wire":
            tier = 2
        elif c.kind == "top-jumper":
            tier = 3
        else:
            tier = 4
        span = abs(c.path[0].col - c.path[-1].col) + abs(c.path[0].row - c.path[-1].row)
        return (tier, span, c.id)

    sorted_conductors = sorted(grid_conductors, key=_conductor_priority)

    # Split into direct-committed vs needing 2-layer A* routing.
    for cond in sorted_conductors:
        nkey = net_by_conductor.get(cond.id, f"cond:{cond.id}")
        fw, cw = net_widths_map.get(nkey, (opts.signal_track_mm, opts.channel_track_mm))
        if not all(is_inside_board(h, board) for h in cond.path):
            warnings.append(
                f"The connection from {format_hole(cond.path[0], board)} to "
                f"{format_hole(cond.path[-1], board)} leaves the board and was left out."
            )
            unrouted_count += 1
            continue

        orig_nodes = tuple((2 * h.col, 2 * h.row) for h in cond.path)
        pref_layer: _LayerIdx = 1 if (cond.kind == "top-jumper" or cond.side == "top") else 0

        # Try exact perfboard path directly on preferred layer, then on the opposite layer
        # (promoting e.g. a bottom insulated wire straight to F_Cu if its exact path is clear!).
        alt_layer: _LayerIdx = 1 if pref_layer == 0 else 0
        layer_order: tuple[_LayerIdx, ...] = (
            (pref_layer,)
            if cond.kind in ("solder-trace", "solder-trace-wired", "strip")
            else (pref_layer, alt_layer)
        )

        placed_directly = False
        for try_layer in layer_order:
            if grid.try_commit_orthogonal_path(list(orig_nodes), try_layer, nkey):
                expanded = _expand_orthogonal_grid(list(orig_nodes))
                assert expanded is not None
                width = fw
                if any(grid._touches_channel_of_foreign_pad(n, nkey) for n in expanded):
                    width = min(fw, cw)
                simplified = _simplify_grid_polyline(list(orig_nodes))
                pts = tuple(grid.node_to_gerber(n) for n in simplified)
                tracks.append(
                    FabTrack(
                        layer=_IDX_TO_SIDE[try_layer],
                        width=round(width, 3),
                        points=pts,
                        net_key=nkey,
                        source_id=cond.id,
                    )
                )
                direct_count += 1
                placed_directly = True
                break

        if placed_directly:
            continue

        # Queue for 2-layer half-grid routing.
        if contacts_every_path_hole(cond):
            for a, b in pairwise(orig_nodes):
                pending_requests.append(
                    _RouteRequest(
                        source_id=cond.id,
                        net_key=nkey,
                        start=a,
                        end=b,
                        preferred_layer=pref_layer,
                        full_width=fw,
                        channel_width=cw,
                        orig_points=(a, b),
                        exact_allowed=False,
                    )
                )
        else:
            pending_requests.append(
                _RouteRequest(
                    source_id=cond.id,
                    net_key=nkey,
                    start=orig_nodes[0],
                    end=orig_nodes[-1],
                    preferred_layer=pref_layer,
                    full_width=fw,
                    channel_width=cw,
                    orig_points=orig_nodes,
                    exact_allowed=False,
                )
            )

    # 9) Route pending connections on the 2-layer half-grid (with rip-up-and-retry if any fail).
    if pending_requests:
        # Sort shortest first so short local jogs don't get boxed out by long buses.
        order = sorted(
            pending_requests,
            key=lambda r: (
                abs(r.start[0] - r.end[0]) + abs(r.start[1] - r.end[1]),
                r.source_id or "",
            ),
        )
        # Snapshot the pre-A* grid state so we can retry with failed requests prioritized.
        base_copper = (dict(grid.copper[0]), dict(grid.copper[1]))
        base_edges = (dict(grid.edges[0]), dict(grid.edges[1]))
        base_vias = dict(grid.vias)

        routed_tracks: list[FabTrack] = []
        failed_reqs: list[_RouteRequest] = []
        for attempt in range(3):
            if attempt > 0:
                grid.copper = (dict(base_copper[0]), dict(base_copper[1]))
                grid.edges = (dict(base_edges[0]), dict(base_edges[1]))
                grid.vias = dict(base_vias)
                # Put previously failed requests first.
                failed_ids = {id(r) for r in failed_reqs}
                order = [r for r in order if id(r) in failed_ids] + [
                    r for r in order if id(r) not in failed_ids
                ]
            routed_tracks = []
            failed_reqs = []
            for req in order:
                states = grid.astar_route(req)
                if states is None:
                    failed_reqs.append(req)
                else:
                    routed_tracks.extend(
                        grid.commit_routed_states(
                            states,
                            req.net_key,
                            req.full_width,
                            req.channel_width,
                            req.source_id,
                        )
                    )
            if not failed_reqs:
                break

        tracks.extend(routed_tracks)
        rerouted_ids = {r.source_id for r in order if r not in failed_reqs}
        failed_source_ids = {r.source_id for r in failed_reqs}
        rerouted_count += len(rerouted_ids - failed_source_ids)
        unrouted_count += len(failed_source_ids)
        for req in failed_reqs:
            warnings.append(
                f"There is no room for a track from {_node_name(req.start, board)} to "
                f"{_node_name(req.end, board)}: join them with a wire on the finished board."
            )

    # 10) Ensure any pinless hole where copper of the same net meets on BOTH F_Cu and B_Cu
    #     carries a plated via (e.g. a bottom solder trace meeting a promoted top wire).
    for gnode, nkey in sorted(pinless_endpoints.items()):
        if gnode in grid.pth_pads or gnode in grid.vias:
            continue
        if grid.copper[0].get(gnode) == nkey and grid.copper[1].get(gnode) == nkey:
            grid.vias[gnode] = nkey

    # 11) Convert registered vias into FabPads.
    via_pads: list[FabPad] = []
    for gnode, nkey in sorted(grid.vias.items()):
        vx, vy = grid.node_to_gerber(gnode)
        via_pads.append(
            FabPad(
                x=vx,
                y=vy,
                width=round(opts.via_pad_mm, 3),
                height=round(opts.via_pad_mm, 3),
                shape="circle",
                drill=round(opts.via_drill_mm, 3),
                plated=True,
                layers="both",
                net_key=nkey,
                kind="via",
            )
        )

    all_pads = tuple(component_pads + via_pads + finger_pads + mounting_pads)

    # 12) Silkscreen (component outlines, pin-1 markers, refs and board notes).
    silk_lines: tuple[FabSilkLine, ...] = (
        _build_silkscreen(doc, lookup, outline) if opts.include_silkscreen else ()
    )

    top_tracks = sum(1 for tr in tracks if tr.layer == "top")
    bottom_tracks = sum(1 for tr in tracks if tr.layer == "bottom")
    stats = FabStats(
        component_pads=len(component_pads),
        vias=len(via_pads),
        edge_fingers=len(finger_pads),
        mounting_holes=len(mounting_pads),
        top_tracks=top_tracks,
        bottom_tracks=bottom_tracks,
        direct_conductors=direct_count,
        rerouted_conductors=rerouted_count,
        unrouted_conductors=unrouted_count,
    )
    return FabBoard(
        width_mm=round(outline.width, 4),
        height_mm=round(outline.height, 4),
        pads=all_pads,
        tracks=tuple(tracks),
        silk_lines=silk_lines,
        warnings=tuple(warnings),
        stats=stats,
    )


# ---------------------------------------------------------------------------
# Silkscreen vector stroke font & component outlines
# ---------------------------------------------------------------------------

#: Minimal 4x6 single-stroke uppercase/digit vector font in normalized [0..4] x [0..6] coordinates
#: (origin bottom-left, +Y up). Used strictly for PCB silkscreen designators and notes.
_STROKE_GLYPHS: dict[str, tuple[tuple[tuple[float, float], ...], ...]] = {
    "0": (((0, 1), (0, 5), (1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0, 1)), ((0.5, 1), (3.5, 5))),
    "1": (((1, 4.5), (2, 6), (2, 0)), ((0.5, 0), (3.5, 0))),
    "2": (((0, 4.8), (1, 6), (3, 6), (4, 4.8), (4, 3.8), (0, 0), (4, 0)),),
    "3": (((0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (2.5, 3), (4, 2), (4, 1), (3, 0), (1, 0), (0, 1)), ((1.5, 3), (2.5, 3))),
    "4": (((3, 0), (3, 6), (0, 2), (4, 2)),),
    "5": (((4, 6), (0, 6), (0, 3.3), (3, 3.3), (4, 2.3), (4, 1), (3, 0), (1, 0), (0, 1)),),
    "6": (((3.5, 6), (1, 6), (0, 4.5), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2.5), (3, 3.3), (0, 3.3)),),
    "7": (((0, 6), (4, 6), (1.2, 0)),),
    "8": (((1, 3), (0, 4), (0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (3, 3), (1, 3), (0, 2), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2), (3, 3)),),
    "9": (((4, 2.8), (1, 2.8), (0, 3.8), (0, 5), (1, 6), (3, 6), (4, 5), (4, 1.2), (2.8, 0), (0.5, 0)),),
    "A": (((0, 0), (0, 4), (2, 6), (4, 4), (4, 0)), ((0, 2), (4, 2))),
    "B": (((0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)), ((3, 3), (4, 2), (4, 1), (3, 0), (0, 0))),
    "C": (((4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1)),),
    "D": (((0, 0), (0, 6), (2.5, 6), (4, 4.5), (4, 1.5), (2.5, 0), (0, 0)),),
    "E": (((4, 6), (0, 6), (0, 0), (4, 0)), ((0, 3), (3, 3))),
    "F": (((4, 6), (0, 6), (0, 0)), ((0, 3), (3, 3))),
    "G": (((4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1), (4, 3), (2.2, 3)),),
    "H": (((0, 0), (0, 6)), ((4, 0), (4, 6)), ((0, 3), (4, 3))),
    "I": (((1, 6), (3, 6)), ((2, 6), (2, 0)), ((1, 0), (3, 0))),
    "J": (((4, 6), (4, 1.5), (2.8, 0), (1, 0), (0, 1.2)),),
    "K": (((0, 0), (0, 6)), ((4, 6), (0, 2.5)), ((1.5, 3.8), (4, 0))),
    "L": (((0, 6), (0, 0), (4, 0)),),
    "M": (((0, 0), (0, 6), (2, 3), (4, 6), (4, 0)),),
    "N": (((0, 0), (0, 6), (4, 0), (4, 6)),),
    "O": (((0, 1), (0, 5), (1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0, 1)),),
    "P": (((0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)),),
    "Q": (((0, 1), (0, 5), (1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0, 1)), ((2.5, 1.8), (4.2, 0))),
    "R": (((0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)), ((2.2, 3), (4, 0))),
    "S": (((4, 5), (3, 6), (1, 6), (0, 5), (0, 4), (1, 3.2), (3, 2.8), (4, 2), (4, 1), (3, 0), (1, 0), (0, 1)),),
    "T": (((0, 6), (4, 6)), ((2, 6), (2, 0))),
    "U": (((0, 6), (0, 1), (1, 0), (3, 0), (4, 1), (4, 6)),),
    "V": (((0, 6), (2, 0), (4, 6)),),
    "W": (((0, 6), (0.8, 0), (2, 3.2), (3.2, 0), (4, 6)),),
    "X": (((0, 6), (4, 0)), ((4, 6), (0, 0))),
    "Y": (((0, 6), (2, 3), (4, 6)), ((2, 3), (2, 0))),
    "Z": (((0, 6), (4, 6), (0, 0), (4, 0)),),
    "-": (((0.5, 3), (3.5, 3)),),
    "+": (((0.5, 3), (3.5, 3)), ((2, 1.5), (2, 4.5))),
    ".": (((1.8, 0), (2.2, 0), (2.2, 0.4), (1.8, 0.4), (1.8, 0)),),
    "/": (((0.5, 0), (3.5, 6)),),
    "_": (((0, 0), (4, 0)),),
    ":": (((1.8, 4.2), (2.2, 4.2)), ((1.8, 1.2), (2.2, 1.2))),
}


def _stroke_text(
    text: str,
    cx: float,
    cy: float,
    height_mm: float,
    layer: BoardSide,
    board_w: float,
    board_h: float,
    mirror_x: bool = False,
) -> list[FabSilkLine]:
    """Render ``text`` centred at ``(cx, cy)`` in Gerber coordinates as silkscreen polylines."""
    cleaned = _ascii_clean(text).upper().strip()
    if not cleaned:
        return []
    scale = height_mm / 6.0
    char_w = 4.0 * scale
    advance = 5.4 * scale
    total_w = advance * (len(cleaned) - 1) + char_w
    half_w = total_w / 2.0
    half_h = height_mm / 2.0
    # Clamp centre inside board outline with 0.3 mm margin.
    margin = 0.30
    if total_w + 2 * margin > board_w or height_mm + 2 * margin > board_h:
        return []
    cx = min(max(cx, half_w + margin), board_w - half_w - margin)
    cy = min(max(cy, half_h + margin), board_h - half_h - margin)

    lines: list[FabSilkLine] = []
    start_x = cx - half_w
    base_y = cy - half_h
    for idx, ch in enumerate(cleaned):
        glyph = _STROKE_GLYPHS.get(ch)
        if not glyph:
            continue
        ox = start_x + idx * advance
        for stroke in glyph:
            pts: list[PointMm] = []
            for gx, gy in stroke:
                px = ox + gx * scale
                if mirror_x:
                    px = cx - (px - cx)
                py = base_y + gy * scale
                pts.append((round(px, 4), round(py, 4)))
            lines.append(FabSilkLine(layer=layer, width=_SILK_WIDTH_MM, points=tuple(pts)))
    return lines


def _clip_box(x0: float, y0: float, x1: float, y1: float, w: float, h: float) -> tuple[float, float, float, float] | None:
    margin = 0.25
    cx0 = max(margin, min(x0, x1))
    cy0 = max(margin, min(y0, y1))
    cx1 = min(w - margin, max(x0, x1))
    cy1 = min(h - margin, max(y0, y1))
    if cx1 - cx0 < 0.4 or cy1 - cy0 < 0.4:
        return None
    return (round(cx0, 4), round(cy0, 4), round(cx1, 4), round(cy1, 4))


def _build_silkscreen(
    doc: PerfDocument,
    lookup: FootprintLookup,
    outline: RectMm,
) -> tuple[FabSilkLine, ...]:
    """Component outlines, pin-1 markers, ref designators and board notes."""
    lines: list[FabSilkLine] = []
    board = doc.board
    bw = outline.width
    bh = outline.height

    for comp in sorted(doc.components, key=lambda c: (c.ref, c.id)):
        fp = lookup(comp.footprint_id)
        if fp is None:
            continue
        layer: BoardSide = comp.side
        min_x, max_x, min_y, max_y = placed_body_box(comp, fp, board)
        p_bl = _to_gerber(Point2(min_x, max_y), outline)
        p_tr = _to_gerber(Point2(max_x, min_y), outline)
        clipped = _clip_box(p_bl[0], p_bl[1], p_tr[0], p_tr[1], bw, bh)
        if clipped is not None:
            x0, y0, x1, y1 = clipped
            if fp.body.archetype in _ROUND_SILK_ARCHETYPES:
                rcx = (x0 + x1) / 2.0
                rcy = (y0 + y1) / 2.0
                rad = min(x1 - x0, y1 - y0) / 2.0
                if rad >= 0.4:
                    circle_pts: list[PointMm] = []
                    segs = 20
                    for i in range(segs + 1):
                        ang = 2.0 * math.pi * i / segs
                        circle_pts.append(
                            (round(rcx + rad * math.cos(ang), 4), round(rcy + rad * math.sin(ang), 4))
                        )
                    lines.append(FabSilkLine(layer=layer, width=_SILK_WIDTH_MM, points=tuple(circle_pts)))
            else:
                lines.append(
                    FabSilkLine(
                        layer=layer,
                        width=_SILK_WIDTH_MM,
                        points=((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)),
                    )
                )

            # Pin-1 dot marker for multi-pin components.
            pins = all_pin_holes(comp, fp)
            if len(pins) >= 2:
                _p1, p1_coord = pins[0]
                if is_inside_board(p1_coord, board):
                    p1x, p1y = _to_gerber(hole_to_mm(p1_coord, board), outline)
                    # Place a small square dot just outside the body corner nearest pin 1.
                    dx = -0.35 if p1x <= (x0 + x1) / 2.0 else 0.35
                    dy = 0.35 if p1y >= (y0 + y1) / 2.0 else -0.35
                    mx = min(max(p1x + dx, 0.4), bw - 0.4)
                    my = min(max(p1y + dy, 0.4), bh - 0.4)
                    d = 0.18
                    lines.append(
                        FabSilkLine(
                            layer=layer,
                            width=_SILK_WIDTH_MM,
                            points=((mx - d, my - d), (mx + d, my - d), (mx + d, my + d), (mx - d, my + d), (mx - d, my - d)),
                        )
                    )

            # Component reference designator centred inside the outline (or just above if tight).
            rcx = (x0 + x1) / 2.0
            rcy = (y0 + y1) / 2.0
            text_h = 1.0
            if (y1 - y0) < 2.2:
                rcy = y1 + 0.9 if (y1 + 1.6) < bh else y0 - 0.9
            lines.extend(
                _stroke_text(
                    comp.ref,
                    rcx,
                    rcy,
                    text_h,
                    layer,
                    bw,
                    bh,
                    mirror_x=(layer == "bottom"),
                )
            )

    # Board notes
    for note in doc.board_notes:
        nc = board_note_centre_mm(note, board)
        nx, ny = _to_gerber(nc, outline)
        lines.extend(
            _stroke_text(
                note.text,
                nx,
                ny,
                max(1.0, min(note.size_mm, 2.5)),
                note.side,
                bw,
                bh,
                mirror_x=(note.side == "bottom"),
            )
        )

    return tuple(lines)


# ---------------------------------------------------------------------------
# Gerber X2 & Excellon writers
# ---------------------------------------------------------------------------


def _fmt_coord(mm: float) -> str:
    val = round(mm * _GERBER_SCALE)
    return "0" if val == 0 else str(val)


def _gerber_header(
    file_function: str,
    polarity: Literal["Positive", "Negative"],
    timestamp: str | None,
) -> list[str]:
    lines = [
        f"G04 Generated by Perfboard Studio {__version__}*",
        "%FSLAX46Y46*%",
        "%MOMM*%",
        f"%TF.GenerationSoftware,Medinstech,Perfboard Studio,{__version__}*%",
    ]
    if timestamp:
        lines.append(f"%TF.CreationDate,{_ascii_clean(timestamp)}*%")
    lines.extend(
        [
            f"%TF.FileFunction,{file_function}*%",
            f"%TF.FilePolarity,{polarity}*%",
            "%TF.SameCoordinates,Original*%",
            "%LPD*%",
        ]
    )
    return lines


def _aperture_spec(shape: PadShape, w: float, h: float) -> str:
    if shape == "circle":
        return f"C,{w:.6f}"
    if shape == "rect":
        return f"R,{w:.6f}X{h:.6f}"
    return f"O,{w:.6f}X{h:.6f}"


def _write_copper_layer(
    fab: FabBoard,
    side: BoardSide,
    timestamp: str | None,
) -> str:
    file_fn = "Copper,L1,Top" if side == "top" else "Copper,L2,Bot"
    lines = _gerber_header(file_fn, "Positive", timestamp)

    # Collect unique apertures: (aper_function, spec_str) -> D-code.
    apertures: dict[tuple[str, str], int] = {}

    def get_dcode(aper_fn: str, spec: str) -> int:
        key = (aper_fn, spec)
        code = apertures.get(key)
        if code is None:
            code = 10 + len(apertures)
            apertures[key] = code
        return code

    # Pre-register pad and track apertures deterministically.
    pad_ops: list[tuple[int, float, float]] = []
    for pad in fab.pads:
        if pad.layers not in ("both", side):
            continue
        aper_fn = (
            "ComponentPad"
            if pad.kind == "component"
            else "ViaPad"
            if pad.kind == "via"
            else "SMDPad,CuDef"
        )
        dcode = get_dcode(aper_fn, _aperture_spec(pad.shape, pad.width, pad.height))
        pad_ops.append((dcode, pad.x, pad.y))

    track_ops: list[tuple[int, tuple[PointMm, ...]]] = []
    for tr in fab.tracks:
        if tr.layer != side or len(tr.points) < 2:
            continue
        dcode = get_dcode("Conductor", f"C,{tr.width:.6f}")
        track_ops.append((dcode, tr.points))

    # Emit aperture table.
    for (aper_fn, spec), dcode in apertures.items():
        lines.append(f"%TA.AperFunction,{aper_fn}*%")
        lines.append(f"%ADD{dcode}{spec}*%")
        lines.append("%TD*%")

    lines.append("G01*")
    current_d: int | None = None

    # Flash pads grouped by D-code.
    for dcode, x, y in pad_ops:
        if current_d != dcode:
            lines.append(f"D{dcode}*")
            current_d = dcode
        lines.append(f"X{_fmt_coord(x)}Y{_fmt_coord(y)}D03*")

    # Draw tracks.
    for dcode, pts in track_ops:
        if current_d != dcode:
            lines.append(f"D{dcode}*")
            current_d = dcode
        x0, y0 = pts[0]
        lines.append(f"X{_fmt_coord(x0)}Y{_fmt_coord(y0)}D02*")
        prev = pts[0]
        for pt in pts[1:]:
            if pt == prev:
                continue
            lines.append(f"X{_fmt_coord(pt[0])}Y{_fmt_coord(pt[1])}D01*")
            prev = pt

    lines.append("M02*")
    return "\n".join(lines) + "\n"


def _write_soldermask_layer(
    fab: FabBoard,
    side: BoardSide,
    options: FabOptions,
    timestamp: str | None,
) -> str:
    file_fn = "Soldermask,Top" if side == "top" else "Soldermask,Bot"
    lines = _gerber_header(file_fn, "Negative", timestamp)
    exp = 2.0 * options.mask_expansion_mm

    apertures: dict[str, int] = {}
    ops: list[tuple[int, float, float]] = []
    for pad in fab.pads:
        # Vias are tented (no mask opening); mounting holes have no copper pad.
        if pad.kind not in ("component", "finger"):
            continue
        if pad.layers not in ("both", side):
            continue
        spec = _aperture_spec(pad.shape, pad.width + exp, pad.height + exp)
        dcode = apertures.get(spec)
        if dcode is None:
            dcode = 10 + len(apertures)
            apertures[spec] = dcode
        ops.append((dcode, pad.x, pad.y))

    for spec, dcode in apertures.items():
        lines.append("%TA.AperFunction,NonConductor*%")
        lines.append(f"%ADD{dcode}{spec}*%")
        lines.append("%TD*%")

    lines.append("G01*")
    current_d: int | None = None
    for dcode, x, y in ops:
        if current_d != dcode:
            lines.append(f"D{dcode}*")
            current_d = dcode
        lines.append(f"X{_fmt_coord(x)}Y{_fmt_coord(y)}D03*")

    lines.append("M02*")
    return "\n".join(lines) + "\n"


def _write_silkscreen_layer(
    fab: FabBoard,
    side: BoardSide,
    timestamp: str | None,
) -> str:
    file_fn = "Legend,Top" if side == "top" else "Legend,Bot"
    lines = _gerber_header(file_fn, "Positive", timestamp)

    apertures: dict[str, int] = {}
    ops: list[tuple[int, tuple[PointMm, ...]]] = []
    for seg in fab.silk_lines:
        if seg.layer != side or len(seg.points) < 2:
            continue
        spec = f"C,{seg.width:.6f}"
        dcode = apertures.get(spec)
        if dcode is None:
            dcode = 10 + len(apertures)
            apertures[spec] = dcode
        ops.append((dcode, seg.points))

    for spec, dcode in apertures.items():
        lines.append("%TA.AperFunction,NonConductor*%")
        lines.append(f"%ADD{dcode}{spec}*%")
        lines.append("%TD*%")

    lines.append("G01*")
    current_d: int | None = None
    for dcode, pts in ops:
        if current_d != dcode:
            lines.append(f"D{dcode}*")
            current_d = dcode
        lines.append(f"X{_fmt_coord(pts[0][0])}Y{_fmt_coord(pts[0][1])}D02*")
        prev = pts[0]
        for pt in pts[1:]:
            if pt == prev:
                continue
            lines.append(f"X{_fmt_coord(pt[0])}Y{_fmt_coord(pt[1])}D01*")
            prev = pt

    lines.append("M02*")
    return "\n".join(lines) + "\n"


def _write_edge_cuts(
    fab: FabBoard,
    options: FabOptions,
    timestamp: str | None,
) -> str:
    lines = _gerber_header("Profile,NP", "Positive", timestamp)
    lines.extend(
        [
            "%TA.AperFunction,Profile*%",
            f"%ADD10C,{options.outline_width_mm:.6f}*%",
            "%TD*%",
            "G01*",
            "D10*",
            f"X{_fmt_coord(0.0)}Y{_fmt_coord(0.0)}D02*",
            f"X{_fmt_coord(fab.width_mm)}Y{_fmt_coord(0.0)}D01*",
            f"X{_fmt_coord(fab.width_mm)}Y{_fmt_coord(fab.height_mm)}D01*",
            f"X{_fmt_coord(0.0)}Y{_fmt_coord(fab.height_mm)}D01*",
            f"X{_fmt_coord(0.0)}Y{_fmt_coord(0.0)}D01*",
            "M02*",
        ]
    )
    return "\n".join(lines) + "\n"


def _write_excellon_drill(
    pads: list[FabPad],
    plated: bool,
    timestamp: str | None,
) -> str:
    """Write a metric Excellon 2 drill file with explicit decimals (KiCad convention)."""
    by_dia: dict[float, list[PointMm]] = defaultdict(list)
    for pad in pads:
        if pad.drill is None or pad.plated != plated:
            continue
        by_dia[round(pad.drill, 3)].append((pad.x, pad.y))

    kind_attr = "Plated,1,2,PTH" if plated else "NonPlated,1,2,NPTH"
    lines = [
        "M48",
        f"; DRILL file {{Perfboard Studio {__version__}}}",
        "; FORMAT={-:-/ absolute / metric / decimal}",
    ]
    if timestamp:
        lines.append(f"; #@! TF.CreationDate,{_ascii_clean(timestamp)}")
    lines.extend(
        [
            f"; #@! TF.GenerationSoftware,Medinstech,Perfboard Studio,{__version__}",
            f"; #@! TF.FileFunction,{kind_attr}",
            "FMAT,2",
            "METRIC",
        ]
    )

    tools = sorted(by_dia.keys())
    for idx, dia in enumerate(tools, start=1):
        lines.append(f"T{idx}C{dia:.3f}")
    lines.extend(["%", "G90", "G05"])

    for idx, dia in enumerate(tools, start=1):
        lines.append(f"T{idx}")
        for x, y in sorted(by_dia[dia]):
            lines.append(f"X{x:.3f}Y{y:.3f}")

    lines.extend(["T0", "M30"])
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Public export entry point
# ---------------------------------------------------------------------------


def export_gerber_package(
    doc: PerfDocument,
    lookup: FootprintLookup,
    *,
    name: str | None = None,
    timestamp: str | None = None,
    options: FabOptions | None = None,
) -> GerberPackage:
    """Build all Gerber X2 and Excellon drill files for ``doc`` as a pure ``GerberPackage``."""
    opts = options or FabOptions()
    prefix = _sanitize_prefix(name or doc.meta.name or "board")
    fab = build_fab_board(doc, lookup, opts)

    files: list[tuple[str, str]] = [
        (f"{prefix}-F_Cu.gtl", _write_copper_layer(fab, "top", timestamp)),
        (f"{prefix}-B_Cu.gbl", _write_copper_layer(fab, "bottom", timestamp)),
        (f"{prefix}-F_Mask.gts", _write_soldermask_layer(fab, "top", opts, timestamp)),
        (f"{prefix}-B_Mask.gbs", _write_soldermask_layer(fab, "bottom", opts, timestamp)),
        (f"{prefix}-F_Silkscreen.gto", _write_silkscreen_layer(fab, "top", timestamp)),
        (f"{prefix}-B_Silkscreen.gbo", _write_silkscreen_layer(fab, "bottom", timestamp)),
        (f"{prefix}-Edge_Cuts.gm1", _write_edge_cuts(fab, opts, timestamp)),
        (f"{prefix}-PTH.drl", _write_excellon_drill(list(fab.pads), plated=True, timestamp=timestamp)),
    ]
    if any(p.drill is not None and not p.plated for p in fab.pads):
        files.append(
            (
                f"{prefix}-NPTH.drl",
                _write_excellon_drill(list(fab.pads), plated=False, timestamp=timestamp),
            )
        )
    return GerberPackage(prefix=prefix, board=fab, files=tuple(files))


__all__ = [
    "FabBoard",
    "FabOptions",
    "FabPad",
    "FabSilkLine",
    "FabStats",
    "FabTrack",
    "GerberPackage",
    "build_fab_board",
    "export_gerber_package",
]
