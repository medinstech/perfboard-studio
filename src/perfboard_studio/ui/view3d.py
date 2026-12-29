"""3D board view on VTK, rewired onto the real engine.

Promoted from ``prototypes/qt/view3d.py``; the three claims it existed to test
(instanced pad rendering, offscreen render for the build guide, and a solder trace
looking different from a wire) are unchanged, only the data source is. The document is
a real ``perfboard_studio.model.PerfDocument`` and footprints come from an injected
``FootprintLookup`` (``perfboard_studio.footprints.footprint_lookup()`` in practice) rather
than a JSON sidecar file.

Axis note, unchanged from the prototype: rows grow downward in board space
(screen-like), so 3D uses y = -row*pitch. Looking down +Z then matches the 2D editor's
orientation instead of mirroring it.
"""

from __future__ import annotations

import dataclasses
import functools
import math
import os
import subprocess
import sys
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import pairwise
from types import SimpleNamespace
from typing import Any, Literal, NamedTuple

from vtkmodules import (
    vtkCommonCore,
    vtkCommonDataModel,
    vtkCommonTransforms,
    vtkFiltersCore,
    vtkFiltersGeneral,
    vtkFiltersModeling,
    vtkFiltersSources,
    vtkInteractionStyle,
    vtkIOImage,
    vtkIOPLY,
    vtkRenderingCore,
    vtkRenderingFreeType,
    vtkRenderingOpenGL2,
)
from vtkmodules.util import numpy_support

from perfboard_studio.breadboard import (
    CLIP_DEPTH_MM,
    RAIL_CLASS,
    STANDARD_CHANNEL,
    channel_stretches,
    has_hole,
    is_breadboard,
    is_solderable_breadboard,
    rail_of,
    strip_letter,
)
from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.footprints import (
    ADAPTER_PIN_TAIL_MM,
    LEAD_RADIUS_MM,
    LEAD_TRIM_MM,
    MODULE_PCB_MM,
    MODULE_SEAT_SOCKETED_MM,
    MODULE_SEAT_SOLDERED_MM,
    RIGHT_ANGLE_REACH_MM,
    upright_body_span,
    wire_entry,
)
from perfboard_studio.geometry import (
    FLYING_LEAD_MARKER_MM,
    FingerCell,
    RectMm,
    all_pin_holes,
    board_note_centre_mm,
    board_outline_mm,
    board_size_mm,
    board_text_placement,
    edge_finger_rect,
    finger_cells,
    finger_corner_radius_mm,
    flying_lead_routes,
    hole_key,
    holeless_positions,
    holes_in_bores,
    holes_without_grid_pad,
    legend_ink_width_mm,
    legend_layout,
    mounting_hole_centre_mm,
    pad_extent_mm,
    path_point_mm,
    printed_label,
    printed_label_is_clear,
    surviving_finger_holes,
    transform_offset,
    undrilled_holes,
    unusable_holes,
)
from perfboard_studio.guide import (
    Guide,
    all_steps,
    document_at_step,
    lead_marker,
    signal_colour_index,
    step_focus,
)
from perfboard_studio.model import (
    Board,
    BoardId,
    BoardSide,
    CableEnd,
    Conductor,
    DocumentMeta,
    Footprint,
    HoleCoord,
    Mm,
    MountingHole,
    NetClass,
    PerfDocument,
    Point2,
    contacts_every_path_hole,
    pin_name_of,
)
from perfboard_studio.occupancy import build_occupancy, stacking_layers
from perfboard_studio.stripboard import cut_holes, segments
from perfboard_studio.system import board_document, board_ids, board_row, connector_of
from perfboard_studio.wirecolour import net_colours
from perfboard_studio.wiringstats import vias as board_vias

from .boardcolors import BREADBOARD, laminate_edge_rgb, scheme_for
from .bodies import (
    BODY_STYLES,
    ELECTROLYTIC_STRIPE_SHARE,
    FLAT_FACE_LOCAL,
    PIN_NAME_HEIGHT_MM,
    PIN_NAME_TAG_HEIGHT_MM,
    PIN_NAME_TAG_PAD_MM,
    PLUS_MARK_INK,
    PLUS_MARK_MM,
    PLUS_MARK_STROKE_MM,
    BodyStyle,
    PinLabel,
    Surface,
    flat_face_profile,
    lay_out_pin_names,
    module_block_size,
    pin_labels,
    placement_for,
    plus_mark,
    polarity_pin_offset,
    resistor_bands,
    style_for,
    surface_for,
)
from .moduleart import (
    ART_COLOURS,
    CAMERA_MM,
    ENCODER_MM,
    FPC_MM,
    FRESNEL_DOME_MM,
    GULL_WING_LEGS,
    HOLE_EDGE_MM,
    JST_SH_PITCH_MM,
    JST_SH_TAILS_MM,
    MICROSD_LATCH_MM,
    MICROSD_TAILS,
    PCB_ANTENNA_TRACE_MM,
    QUAD_LEGS,
    SOT23_LEGS,
    TANTALUM_BAND_SHADE,
    TERMINAL_MOUTH_MM,
    TERMINAL_SCREW_MM,
    TQFP32_BODY_MM,
    PlacedArt,
    PlacedStanding,
    board_colour_for,
    fit_module_art,
    fit_standing_board,
    gull_wing_dot,
    oled_view,
)
from .partmodels import (
    ModelPiece,
    PartModel,
    header_pin_model,
    terminal_block_models,
    vertical_header_models,
    wire_to_board_slices,
)
from .partmodels import model_for as _model_for
from .valuestyle import said

#: What ``vtk.`` means in this module: the thirteen of VTK's modules it draws with, and
#: not ``import vtk``, which imports all forty -- the web exporter, volume rendering,
#: charts, the widgets -- and was 425 of the 560 ms the window spent importing before it
#: could show anything (`tests/test_startup.py`). Importing ``vtkRenderingOpenGL2``,
#: ``vtkRenderingFreeType`` and ``vtkInteractionStyle`` is also what REGISTERS the OpenGL
#: backend, text and the interactor styles, so a module dropped from this list because
#: nothing names a class in it can still be one the view needs: that test renders through
#: it. A namespace rather than 260 rewritten call sites, so every name stays ``Any`` to
#: mypy as it was under the untyped umbrella.
vtk: Any = SimpleNamespace(
    **{
        name: getattr(module, name)
        for module in (
            vtkCommonCore,
            vtkCommonDataModel,
            vtkCommonTransforms,
            vtkFiltersCore,
            vtkFiltersGeneral,
            vtkFiltersModeling,
            vtkFiltersSources,
            vtkInteractionStyle,
            vtkIOImage,
            vtkIOPLY,
            vtkRenderingCore,
            vtkRenderingFreeType,
            vtkRenderingOpenGL2,
        )
        for name in dir(module)
        if name.startswith(("vtk", "VTK_"))
    }
)

SUBSTRATE_RGB = {
    "FR4": (0.16, 0.36, 0.21),
    "FR2": (0.62, 0.48, 0.29),
    "FR1": (0.68, 0.55, 0.35),
}
#: Fallback copper. The real colour comes from the board's scheme -- bare copper on a
#: phenolic board, plated gold on a masked one.
PAD_RGB = (0.80, 0.66, 0.32)
#: Solder: dull pewter, and rough. Solder is NOT shiny wire, and PLAN.md Sec 8.3 makes
#: telling the two apart at a glance a requirement of this view rather than a nicety --
#: these two used to be (0.72,0.74,0.77) and (0.85,0.87,0.89), which is the same grey.
SOLDER_RGB = (0.80, 0.81, 0.84)
#: Tinned copper wire: brighter, and specular enough to read as metal.
BARE_RGB = (0.90, 0.92, 0.95)
#: An insulated wire with no net colour of its own.
INSULATED_RGB = (0.45, 0.47, 0.52)
#: The bore through the board. Near black, unlit: it is a hole.
DRILL_RGB = (0.06, 0.06, 0.07)
BODY_RGB = (0.22, 0.22, 0.26)
#: Tinned component lead.
LEAD_RGB = (0.78, 0.80, 0.84)
#: Silkscreen ink. Slightly off-white, because a printed legend never is.
LEGEND_RGB = (0.92, 0.93, 0.95)


def _hex_rgb(value: str | None, fallback: tuple[float, float, float]) -> tuple[float, float, float]:
    if not value or not value.startswith("#") or len(value) != 7:
        return fallback
    return (int(value[1:3], 16) / 255, int(value[3:5], 16) / 255, int(value[5:7], 16) / 255)


def _lit(value: str, factor: float) -> tuple[float, float, float]:
    """One colour a shade lighter or darker, clamped. For a detail that belongs to the
    part it sits on -- a capacitor's crimped rim, the groove scored into its top -- where
    a second colour from the table would read as a second material."""
    return tuple(min(1.0, channel * factor) for channel in _rgb(value))  # type: ignore[return-value]


def _rgb(value: str) -> tuple[float, float, float]:
    """A colour from ui/bodies.py, which is where 2D and 3D agree on what a part looks like."""
    return _hex_rgb(value, BODY_RGB)


def _xy(board: Board, hole: HoleCoord) -> tuple[float, float]:
    return hole.col * board.pitch, -hole.row * board.pitch


def _place_xy(
    board: Board, hole: HoleCoord, cells: Mapping[str, FingerCell] | None = None
) -> tuple[float, float]:
    """Where a conductor's path point is, in world mm: a hole's centre, or -- for the place
    one step past the grid where an outside finger stands -- the middle of that finger's
    copper (``geometry.path_point_mm``, which 2D and STEP ask too). A cell's own address is one pitch outside the
    grid, which is on the copper of one stock board, in the gap on another and 4 mm short
    of it on a third, so solder drawn at the address floated beside its finger. The same
    flip ``_xy`` and ``finger_outline`` apply: board y grows down, the world's grows up."""
    if cells:
        at = path_point_mm(hole, board, cells)
        return at.x, -at.y
    return _xy(board, hole)


def _board_size_mm(board: Board) -> tuple[float, float]:
    """Delegates to geometry rather than repeating the arithmetic: the substrate here and
    the substrate in the 2D editor and on the 1:1 printout have to be the same size, and a
    second copy of the formula is how a board's border silently stops existing in 3D."""
    return board_size_mm(board)


# --------------------------------------------------------------------------- pieces


#: A rectangle in board millimetres: x0, y0, x1, y1, with y increasing upwards as the
#: renderer has it (a row further down the board is a smaller y).
_Rect = tuple[float, float, float, float]


def board_outline_rect(board: Board) -> _Rect:
    """The substrate's own extent. Pure, so it can be asserted directly.

    From ``board_size_mm``, never from the hole span: the two differ by the printed
    border, and a board whose substrate is drawn to the hole span has no border to print
    the row letters on.
    """
    w, h = _board_size_mm(board)
    centre_x = (board.cols - 1) * board.pitch / 2
    centre_y = -(board.rows - 1) * board.pitch / 2
    return (centre_x - w / 2, centre_y - h / 2, centre_x + w / 2, centre_y + h / 2)


def _tile_grid_rect(board: Board) -> _Rect:
    """What the tiles cover: half a pitch beyond the outermost hole centres, all round."""
    half = board.pitch / 2
    return (
        -half,
        -(board.rows - 1) * board.pitch - half,
        (board.cols - 1) * board.pitch + half,
        half,
    )


def _border_rects(board: Board) -> list[_Rect]:
    """The bare strip between the tiles and the board's edge, as up to four rectangles.

    Empty on a flush-cut board, which is the usual case: most stock is cut on the grid and
    ``border_x_mm``/``border_y_mm`` are zero.
    """
    x0, y0, x1, y1 = board_outline_rect(board)
    gx0, gy0, gx1, gy1 = _tile_grid_rect(board)
    # A tolerance, not a bare comparison: a flush-cut board's border is zero and the two
    # rectangles are computed by different routes, so they differ in the last bit and the
    # naive test produces four rectangles a thousandth of a micron wide.
    slop = board.pitch * 1e-6
    rects: list[_Rect] = []
    if gy1 + slop < y1:
        rects.append((x0, gy1, x1, y1))
    if gy0 - slop > y0:
        rects.append((x0, y0, x1, gy0))
    if gx0 - slop > x0:
        rects.append((x0, gy0, gx0, gy1))
    if gx1 + slop < x1:
        rects.append((gx1, gy0, x1, gy1))
    return rects


def _rect_without(rect: _Rect, hole: _Rect) -> list[_Rect]:
    """What is left of one rectangle once another is taken out of it: up to four pieces."""
    x0, y0, x1, y1 = rect
    hx0, hy0, hx1, hy1 = hole
    if hx1 <= x0 or hx0 >= x1 or hy1 <= y0 or hy0 >= y1:
        return [rect]
    pieces: list[_Rect] = []
    if hy1 < y1:
        pieces.append((x0, hy1, x1, y1))
    if hy0 > y0:
        pieces.append((x0, y0, x1, hy0))
    band_y0, band_y1 = max(y0, hy0), min(y1, hy1)
    if hx0 > x0:
        pieces.append((x0, band_y0, hx0, band_y1))
    if hx1 < x1:
        pieces.append((hx1, band_y0, x1, band_y1))
    return pieces


def _rects_without(rects: list[_Rect], holes: list[_Rect]) -> list[_Rect]:
    for hole in holes:
        rects = [piece for rect in rects for piece in _rect_without(rect, hole)]
    return rects


@dataclass(frozen=True, slots=True)
class _Bore:
    """A hole wider than the grid's own, with the patch of plate it is punched in.

    ``covers`` is the ground this one patch is laid over -- the tile squares whose own hole
    the bore opened (``geometry.holes_in_bores``) and what it reaches of the printed border --
    the outer boundary of their union, with the bore taken out of the middle.

    ``bites`` are the tiles it reaches into and leaves the hole of: an M3 bore on the grid
    reaches a third of a millimetre into its four neighbours. Each is drawn as itself, with
    its hole, less the bite (``_bitten_tile``). They were part of the patch, which is solid,
    so every screw on the grid stood among four blind holes.
    """

    x: float
    y: float
    radius: float
    covers: tuple[_Rect, ...]
    bites: tuple[HoleCoord, ...] = ()


def _tile_rect(board: Board, col: int, row: int) -> _Rect:
    half = board.pitch / 2
    x, y = _xy(board, HoleCoord(col, row))
    return (x - half, y - half, x + half, y + half)


def _reach(bore_x: float, bore_y: float, angle: float, rects: tuple[_Rect, ...]) -> float:
    """How far a ray from the bore's centre stays inside a union of rectangles.

    Walked as intervals rather than "the furthest rectangle it hits", because a diagonal
    ray out of a cross-shaped patch leaves through the middle tile's corner and must stop
    there -- the arm it would reach next is not connected along that ray.
    """
    dx, dy = math.cos(angle), math.sin(angle)
    spans: list[tuple[float, float]] = []
    for x0, y0, x1, y1 in rects:
        near, far = 0.0, math.inf
        for origin, delta, low, high in ((bore_x, dx, x0, x1), (bore_y, dy, y0, y1)):
            if abs(delta) < 1e-9:
                if not low <= origin <= high:
                    near, far = 1.0, -1.0
                    break
                continue
            first, second = (low - origin) / delta, (high - origin) / delta
            near = max(near, min(first, second))
            far = min(far, max(first, second))
        if far > max(near, 0.0):
            spans.append((max(near, 0.0), far))
    spans.sort()
    reach = 0.0
    for start, end in spans:
        if start <= reach + 1e-9:
            reach = max(reach, end)
    return reach


def _mounting_bores(doc: PerfDocument) -> list[_Bore]:
    return _bores(doc.board, doc.mounting_holes)


def _bores(board: Board, mounting_holes: tuple[MountingHole, ...]) -> list[_Bore]:
    bores: list[_Bore] = []
    for mount in mounting_holes:
        # mounting_hole_centre_mm, NEVER hole_to_mm(mount.at): the offset is what puts a
        # corner hole in the border, and this view was drawing every one of them back on
        # the grid -- in the middle of four pads that are perfectly intact.
        centre = mounting_hole_centre_mm(mount, board)
        x, y = centre.x, -centre.y
        radius = mount.diameter / 2
        covers: list[_Rect] = []
        bites: list[HoleCoord] = []
        for col in range(board.cols):
            for row in range(board.rows):
                tile = _tile_rect(board, col, row)
                if not _overlaps(tile, x, y, radius):
                    continue
                hx, hy = _xy(board, HoleCoord(col, row))
                if math.hypot(hx - x, hy - y) < radius + board.drill_diameter / 2:
                    covers.append(tile)
                else:
                    bites.append(HoleCoord(col, row))
        # Whatever of the bore lies OUTSIDE the tiled grid -- a corner hole in the printed
        # border is entirely outside it -- is patched as a rectangle of its own, clipped so
        # it cannot reach a tile the bore never touched. Growing it to whole tiles instead
        # was the first attempt, and it swallowed the neighbouring hole: the pad was still
        # drawn, over solid board, so the board came out with a blind hole beside every
        # screw. Clipped at the board's edge too: a bore that breaks out of it left a tab of
        # board standing in the air beside it.
        reach = radius * 1.2
        x0, y0, x1, y1 = board_outline_rect(board)
        around = (max(x - reach, x0), max(y - reach, y0), min(x + reach, x1), min(y + reach, y1))
        if around[0] < around[2] and around[1] < around[3]:
            covers.extend(_rect_without(around, _tile_grid_rect(board)))
        bores.append(_Bore(x=x, y=y, radius=radius, covers=tuple(covers), bites=tuple(bites)))
    return bores


def _overlaps(rect: _Rect, x: float, y: float, radius: float) -> bool:
    """Whether a circle reaches into a rectangle. The usual nearest-point test."""
    x0, y0, x1, y1 = rect
    near_x = min(max(x, x0), x1)
    near_y = min(max(y, y0), y1)
    return (near_x - x) ** 2 + (near_y - y) ** 2 < radius**2


class _Mesh:
    """Polygons accumulated by hand, for the parts of the plate there is only one of.

    The tiled surface is glyphed and costs nothing per hole; the border, the bore patches
    and the four edges are a handful of polygons each and go into one actor together.
    """

    def __init__(self) -> None:
        self.points = vtk.vtkPoints()
        self.polys = vtk.vtkCellArray()

    def polygon(self, ring: list[tuple[float, float, float]]) -> None:
        first = self.points.GetNumberOfPoints()
        for x, y, z in ring:
            self.points.InsertNextPoint(x, y, z)
        self.polys.InsertNextCell(len(ring))
        for index in range(len(ring)):
            self.polys.InsertCellPoint(first + index)

    def rectangle(self, rect: _Rect, z: float) -> None:
        x0, y0, x1, y1 = rect
        self.polygon([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)])

    def data(self) -> vtk.vtkPolyData:
        data = vtk.vtkPolyData()
        data.SetPoints(self.points)
        data.SetPolys(self.polys)
        return data


def _patch(mesh: _Mesh, bore: _Bore, z: float) -> None:
    """The plate around one bore: the outline of the tiles it took, minus the bore."""
    corners = [
        (corner_x, corner_y)
        for x0, y0, x1, y1 in bore.covers
        for corner_x, corner_y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    ]
    # The corners of the patch are sample points, or its outline would be cut across and
    # leave a gap against the tiles beside it.
    angles = sorted(
        {math.atan2(cy - bore.y, cx - bore.x) % (2 * math.pi) for cx, cy in corners}
        | {2 * math.pi * index / TILE_SIDES for index in range(TILE_SIDES)}
    )
    outer: list[tuple[float, float]] = []
    inner: list[tuple[float, float]] = []
    for angle in angles:
        reach = max(_reach(bore.x, bore.y, angle, bore.covers), bore.radius)
        dx, dy = math.cos(angle), math.sin(angle)
        outer.append((bore.x + reach * dx, bore.y + reach * dy))
        inner.append((bore.x + bore.radius * dx, bore.y + bore.radius * dy))
    for index in range(len(angles)):
        following = (index + 1) % len(angles)
        mesh.polygon(
            [
                (*outer[index], z),
                (*outer[following], z),
                (*inner[following], z),
                (*inner[index], z),
            ]
        )


def _bitten_tile(
    mesh: _Mesh, middle: tuple[float, float], rect: _Rect, radius: float, bores: list[_Bore], z: float
) -> None:
    """One tile, ``rect`` round the hole at ``middle``, with that hole (none at ``radius`` 0)
    and less what ``bores`` reach of it: a square of board, or a hole's piece of a strip.

    Walked round the tile's own hole: along each ray the tile runs from the hole to its
    edge, but for the stretch inside a bore. The rays go through every point where
    that changes -- the tile's corners, each bore's facets, its crossings of the tile's sides
    and its two tangents -- so between two of them every stretch is one quad."""
    cx, cy = middle
    x0, y0, x1, y1 = rect
    points: list[tuple[float, float]] = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    turns = {math.pi / 4 + 2 * math.pi * index / TILE_SIDES for index in range(TILE_SIDES)}
    for bore in bores:
        for index in range(TILE_SIDES):
            angle = 2 * math.pi * index / TILE_SIDES
            points.append((bore.x + bore.radius * math.cos(angle), bore.y + bore.radius * math.sin(angle)))
        for side, middle_of, across in (
            (x0, bore.x, True), (x1, bore.x, True), (y0, bore.y, False), (y1, bore.y, False)
        ):
            if abs(side - middle_of) < bore.radius:
                half = math.sqrt(bore.radius**2 - (side - middle_of) ** 2)
                points += (
                    [(side, bore.y - half), (side, bore.y + half)] if across
                    else [(bore.x - half, side), (bore.x + half, side)]
                )
        away = max(math.hypot(bore.x - cx, bore.y - cy), 1e-9)
        towards, spread = math.atan2(bore.y - cy, bore.x - cx), math.asin(min(1.0, bore.radius / away))
        turns |= {towards - spread, towards + spread}
    turns |= {
        math.atan2(py - cy, px - cx) for px, py in points
        if x0 - 1e-9 <= px <= x1 + 1e-9 and y0 - 1e-9 <= py <= y1 + 1e-9
    }
    angles = sorted({round(turn % (2 * math.pi), 7) for turn in turns})

    def stretches(angle: float) -> list[tuple[float, float]]:
        dx, dy = math.cos(angle), math.sin(angle)
        edge = min(
            ((x1 if dx > 0 else x0) - cx) / dx if abs(dx) > 1e-12 else math.inf,
            ((y1 if dy > 0 else y0) - cy) / dy if abs(dy) > 1e-12 else math.inf,
        )
        gaps: list[tuple[float, float]] = []
        for bore in bores:
            along = (bore.x - cx) * dx + (bore.y - cy) * dy
            under = bore.radius**2 - ((bore.x - cx) ** 2 + (bore.y - cy) ** 2 - along**2)
            if under > 0 and along + math.sqrt(under) > 0:
                gaps.append((along - math.sqrt(under), along + math.sqrt(under)))
        found: list[tuple[float, float]] = []
        start = radius
        for near, far in sorted(gaps):
            found.append((start, max(start, min(near, edge))))
            start = max(start, min(far, edge))
        return [*found, (start, edge)]

    def at(angle: float, distance: float) -> tuple[float, float, float]:
        return (cx + distance * math.cos(angle), cy + distance * math.sin(angle), z)

    for a, b in pairwise([*angles, angles[0] + 2 * math.pi]):
        # A hair inside the two rays, where both see the same bores.
        hair = min(1e-6, (b - a) / 4)
        for (near_a, far_a), (near_b, far_b) in zip(stretches(a + hair), stretches(b - hair), strict=True):
            if far_a - near_a > 1e-6 or far_b - near_b > 1e-6:
                mesh.polygon([at(a, near_a), at(a, far_a), at(b, far_b), at(b, near_b)])


def _side_without(
    a: tuple[float, float], b: tuple[float, float], bores: list[_Bore]
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """One side of the board, less where a bore breaks out through it."""
    length = math.dist(a, b)
    dx, dy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    left: list[tuple[float, float]] = []
    start = 0.0
    for near, far in sorted(
        (along - half, along + half)
        for bore in bores
        for along in ((bore.x - a[0]) * dx + (bore.y - a[1]) * dy,)
        for off in (abs((bore.x - a[0]) * dy - (bore.y - a[1]) * dx),)
        if off < bore.radius
        for half in (math.sqrt(bore.radius**2 - off**2),)
    ):
        if near > start:
            left.append((start, min(near, length)))
        start = max(start, far)
    if start < length:
        left.append((start, length))
    return [
        ((a[0] + near * dx, a[1] + near * dy), (a[0] + far * dx, a[1] + far * dy))
        for near, far in left
    ]


#: Facets round a hole punched in the board itself, and round the bore's wall. A multiple
#: of four, and the tile is sampled from a corner, so all four corners of a tile are
#: vertices -- a contour that cut them off would leave a pinhole in the board at the
#: corner of every tile.
TILE_SIDES = 24

#: How much wider the hole's wall is than the hole punched in the surface. The wall then
#: sits just BEHIND the rim rather than exactly on it, so no sliver of background can show
#: through the seam between the two.
WALL_OVERSIZE_MM = 0.01


def _tile_with_hole(board: Board) -> vtk.vtkPolyData:
    """One pitch square of substrate with its hole taken out of the middle.

    Tiles are exactly a pitch across, so neighbours share an edge exactly and the tiled
    surface is watertight.
    """
    half = board.pitch / 2
    radius = board.drill_diameter / 2
    angles = [math.pi / 4 + 2 * math.pi * index / TILE_SIDES for index in range(TILE_SIDES)]
    outer: list[tuple[float, float]] = []
    inner: list[tuple[float, float]] = []
    for angle in angles:
        dx, dy = math.cos(angle), math.sin(angle)
        reach = half / max(abs(dx), abs(dy))
        outer.append((reach * dx, reach * dy))
        inner.append((radius * math.cos(angle), radius * math.sin(angle)))
    return _annulus(outer, inner)


def _solid_tile(board: Board) -> vtk.vtkPolyData:
    """The same square with nothing taken out, for a position that was never drilled: an
    edge-connector finger is a solid contact on solid board."""
    half = board.pitch / 2
    mesh = _Mesh()
    mesh.rectangle((-half, -half, half, half), 0.0)
    return mesh.data()


def _glyphed(points: vtk.vtkPoints, source: vtk.vtkPolyData) -> vtk.vtkActor:
    data = vtk.vtkPolyData()
    data.SetPoints(points)
    glyph = vtk.vtkGlyph3DMapper()
    glyph.SetInputData(data)
    glyph.SetSourceData(source)
    glyph.SetOrient(False)
    glyph.SetScaling(False)
    actor = vtk.vtkActor()
    actor.SetMapper(glyph)
    return actor


def build_substrate(doc: PerfDocument) -> list[vtk.vtkActor]:
    """The board itself, WITH ITS HOLES IN IT.

    It used to be one solid cube, and every hole on it was faked by laying a dark cylinder
    over the top. A dark disc on green reads as a mark printed on the board rather than as
    something you can push a lead through -- and on a mounting bore, which has no pad ring
    around it to explain the darkness, it read as a sticker. The fake was chosen because a
    boolean subtraction per hole is thousands of them on a real board, which remains true.
    This is neither: the face is ONE TILE, a pitch square with its hole taken out, glyphed
    at every hole. Both faces come out of the same glyph, so a 945-hole board costs one
    source and two actors rather than 1890 subtractions.

    Three actors: the drilled tiles, the few undrilled ones, and one mesh holding the
    printed border, the patch around each mounting bore and the four edges.
    """
    board = doc.board
    top, bottom = 0.0, -board.thickness
    bores = _mounting_bores(doc)
    patched = [rect for bore in bores for rect in bore.covers]
    # A breadboard pattern's positions with no hole are solid board, as a finger is: empty
    # everywhere but on a solderable breadboard (the solderless one is build_breadboard).
    undrilled = undrilled_holes(doc) | holeless_positions(board)
    bitten: dict[HoleCoord, list[_Bore]] = {}
    for bore in bores:
        for hole in bore.bites:
            bitten.setdefault(hole, []).append(bore)

    drilled_at = vtk.vtkPoints()
    solid_at = vtk.vtkPoints()
    for col in range(board.cols):
        for row in range(board.rows):
            x, y = _xy(board, HoleCoord(col, row))
            if HoleCoord(col, row) in bitten:
                continue  # Drawn as itself, less the bite, with the patches below.
            if any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in patched):
                continue  # A bore took this tile; its patch covers the ground instead.
            target = solid_at if hole_key(HoleCoord(col, row)) in undrilled else drilled_at
            for z in (top, bottom):
                target.InsertNextPoint(x, y, z)

    mesh = _Mesh()
    for z in (top, bottom):
        for rect in _rects_without(_border_rects(board), patched):
            mesh.rectangle(rect, z)
        for bore in bores:
            _patch(mesh, bore, z)
        for hole, near in bitten.items():
            own = 0.0 if hole_key(hole) in undrilled else board.drill_diameter / 2
            _bitten_tile(mesh, _xy(board, hole), _tile_rect(board, hole.col, hole.row), own, near, z)
    side_mesh = _Mesh()
    x0, y0, x1, y1 = board_outline_rect(board)
    for (ax, ay), (bx, by) in (
        ((x0, y0), (x1, y0)),
        ((x1, y0), (x1, y1)),
        ((x1, y1), (x0, y1)),
        ((x0, y1), (x0, y0)),
    ):
        for (fx, fy), (tx, ty) in _side_without((ax, ay), (bx, by), bores):
            side_mesh.polygon([(fx, fy, top), (tx, ty, top), (tx, ty, bottom), (fx, fy, bottom)])

    rgb = scheme_for(board).rgb
    actors: list[vtk.vtkActor] = []
    for points, source in (
        (drilled_at, _tile_with_hole(board)),
        (solid_at, _solid_tile(board)),
    ):
        if points.GetNumberOfPoints() == 0:
            continue
        actors.append(_glyphed(points, source))
    edge_data = mesh.data()
    if edge_data.GetNumberOfPoints() > 0:
        edges = vtk.vtkActor()
        edge_mapper = vtk.vtkPolyDataMapper()
        edge_mapper.SetInputData(edge_data)
        edges.SetMapper(edge_mapper)
        actors.append(edges)
    for actor in actors:
        actor.GetProperty().SetColor(*rgb)
        _finish(actor.GetProperty(), MASK)
    side_actor = vtk.vtkActor()
    side_mapper = vtk.vtkPolyDataMapper()
    side_mapper.SetInputData(side_mesh.data())
    side_actor.SetMapper(side_mapper)
    side_actor.GetProperty().SetColor(*laminate_edge_rgb(board))
    _finish(side_actor.GetProperty(), LAMINATE)
    actors.append(side_actor)
    return actors


# ---------------------------------------------------------------------------
# A solderless breadboard
# ---------------------------------------------------------------------------

#: The square opening, across, and how deep the dark well behind it is drawn -- enough to
#: read as a hole into the plastic from any angle this view is looked at from.
BREADBOARD_HOLE_MM = 1.1
BREADBOARD_WELL_MM = 2.2
#: The groove down the middle, the rail lines and the print, laid this far proud of the top.
_BREADBOARD_INLAY_MM = 0.02
BREADBOARD_GROOVE_MM = 1.6
BREADBOARD_LINE_MM = 0.35
BREADBOARD_NUMBER_MM = 1.3
BREADBOARD_LETTER_MM = 1.5


def _square_tile_with_hole(pitch: float, hole: float) -> vtk.vtkPolyData:
    """A pitch square of plastic with a square opening in the middle, as four quads, so the
    tiled top is watertight the way ``_tile_with_hole``'s is."""
    half, inner = pitch / 2, hole / 2
    mesh = _Mesh()
    mesh.rectangle((-half, -half, half, -inner), 0.0)
    mesh.rectangle((-half, inner, half, half), 0.0)
    mesh.rectangle((-half, -inner, -inner, inner), 0.0)
    mesh.rectangle((inner, -inner, half, inner), 0.0)
    return mesh.data()


def _square_well(hole: float, depth: float) -> vtk.vtkPolyData:
    """The inside of an opening: four walls and the clip's dark floor."""
    h = hole / 2
    mesh = _Mesh()
    corners = [(-h, -h), (h, -h), (h, h), (-h, h)]
    for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1], strict=True):
        mesh.polygon([(ax, ay, 0.0), (bx, by, 0.0), (bx, by, -depth), (ax, ay, -depth)])
    mesh.rectangle((-h, -h, h, h), -depth)
    return mesh.data()


def _breadboard_row_y(board: Board, row: float) -> float:
    return -row * board.pitch


def _breadboard_col_x(board: Board, col: float) -> float:
    return col * board.pitch


def build_breadboard(doc: PerfDocument) -> list[vtk.vtkActor]:
    """A solderless breadboard, in place of the substrate, the copper and the legend.

    THE OPENINGS ARE REAL, for ``build_substrate``'s reason: a dark square laid on white
    reads as print. The top is tiles -- a pitch square with a square taken out, glyphed at
    every hole the pattern has, and a solid tile everywhere it has none -- with a dark well
    behind each opening. On top of that, as the board has them: the groove down the middle,
    a line beside each rail in the ink of the class it is for, and the print -- column
    numbers every five and the row letters at both ends -- from ``boardcolors.BREADBOARD``,
    the table the 2D view paints from. ``vtkVectorText`` prints ASCII only, so the rail
    signs are drawn as bars rather than as the minus sign the 2D view uses.
    """
    board = doc.board
    top, bottom = 0.0, -board.thickness
    holed = vtk.vtkPoints()
    solid = vtk.vtkPoints()
    wells = vtk.vtkPoints()
    for col in range(board.cols):
        for row in range(board.rows):
            x, y = _xy(board, HoleCoord(col, row))
            if has_hole(board, HoleCoord(col, row)):
                holed.InsertNextPoint(x, y, top)
                wells.InsertNextPoint(x, y, top)
            else:
                solid.InsertNextPoint(x, y, top)

    mesh = _Mesh()
    for rect in _border_rects(board):
        mesh.rectangle(rect, top)
    x0, y0, x1, y1 = board_outline_rect(board)
    mesh.rectangle((x0, y0, x1, y1), bottom)
    for (ax, ay), (bx, by) in (
        ((x0, y0), (x1, y0)),
        ((x1, y0), (x1, y1)),
        ((x1, y1), (x0, y1)),
        ((x0, y1), (x0, y0)),
    ):
        mesh.polygon([(ax, ay, top), (bx, by, top), (bx, by, bottom), (ax, ay, bottom)])

    body_rgb = _rgb(BREADBOARD.body)
    actors: list[vtk.vtkActor] = []
    plastic: list[vtk.vtkActor] = []
    if holed.GetNumberOfPoints():
        plastic.append(_glyphed(holed, _square_tile_with_hole(board.pitch, BREADBOARD_HOLE_MM)))
    if solid.GetNumberOfPoints():
        plastic.append(_glyphed(solid, _solid_tile(board)))
    sides = vtk.vtkActor()
    sides_mapper = vtk.vtkPolyDataMapper()
    sides_mapper.SetInputData(mesh.data())
    sides.SetMapper(sides_mapper)
    plastic.append(sides)
    for actor in plastic:
        actor.GetProperty().SetColor(*body_rgb)
        _finish(actor.GetProperty(), MOULDED)
    actors.extend(plastic)

    if wells.GetNumberOfPoints():
        well = _glyphed(wells, _square_well(BREADBOARD_HOLE_MM, BREADBOARD_WELL_MM))
        well.GetProperty().SetColor(*_rgb(BREADBOARD.hole))
        _finish(well.GetProperty(), LAMINATE)
        actors.append(well)

    groove = _Mesh()
    for first, end, upper, lower in channel_stretches(board):
        # The ordinary groove, widened by every pitch the channel is wider; to the board's
        # edge at an end of the board, half way between columns where a channel narrows.
        middle = (_breadboard_row_y(board, upper) + _breadboard_row_y(board, lower)) / 2
        half = (BREADBOARD_GROOVE_MM + (lower - upper - STANDARD_CHANNEL) * board.pitch) / 2
        left = x0 if first == 0 else _breadboard_col_x(board, first - 0.5)
        right = x1 if end == board.cols else _breadboard_col_x(board, end - 0.5)
        groove.rectangle((min(left, right), middle - half, max(left, right), middle + half), _BREADBOARD_INLAY_MM)
    groove_actor = vtk.vtkActor()
    groove_mapper = vtk.vtkPolyDataMapper()
    groove_mapper.SetInputData(groove.data())
    groove_actor.SetMapper(groove_mapper)
    groove_actor.GetProperty().SetColor(*_rgb(BREADBOARD.groove))
    _finish(groove_actor.GetProperty(), MOULDED)
    actors.append(groove_actor)
    actors.extend(build_pattern_print(board, _rgb(BREADBOARD.print_ink), _BREADBOARD_INLAY_MM))
    return actors


def build_pattern_print(
    board: Board, ink: tuple[float, float, float], z: float
) -> list[vtk.vtkActor]:
    """What a breadboard prints, plastic or copper: a line beside each rail and a + or a -
    at its ends, in the rail's ink, and the column numbers every five and the row letters
    at both ends in ``ink`` -- at height ``z``, just proud of whatever it is printed on.

    The solderless board's in its print grey on the plastic; a solderable one's in the
    silkscreen white every copper board's legend is drawn in. A rail line that would fall
    off the board is left out, as the 2D view leaves it out: a solderable breadboard's
    border is a tenth of a millimetre.
    """
    _, y0, _, y1 = board_outline_rect(board)
    actors: list[vtk.vtkActor] = []
    lines: dict[str, _Mesh] = {}
    left = _breadboard_col_x(board, 0) - board.pitch * 0.4
    right = _breadboard_col_x(board, board.cols - 1) + board.pitch * 0.4
    rail_rows = [row for row in range(board.rows) if rail_of(board, row) is not None]
    for row in rail_rows:
        rail = rail_of(board, row)
        assert rail is not None
        pair = [r for r in rail_rows if (r < board.rows / 2) == (row < board.rows / 2)]
        away = -1 if row == min(pair) else 1
        y = _breadboard_row_y(board, row + away * 0.62)
        colour = BREADBOARD.rail_ink(RAIL_CLASS[rail])
        target = lines.setdefault(colour, _Mesh())
        if min(y0, y1) + board.pitch * 0.1 < y < max(y0, y1) - board.pitch * 0.1:
            target.rectangle((left, y - BREADBOARD_LINE_MM / 2, right, y + BREADBOARD_LINE_MM / 2), z)
        for at_col in (-1.15, board.cols - 1 + 1.15):
            cx = _breadboard_col_x(board, at_col)
            cy = _breadboard_row_y(board, row)
            arm = BREADBOARD_LETTER_MM * 0.45
            target.rectangle((cx - arm, cy - 0.12, cx + arm, cy + 0.12), z)
            if rail.endswith("+"):
                target.rectangle((cx - 0.12, cy - arm, cx + 0.12, cy + arm), z)

    for colour, mesh_ in lines.items():
        actor = vtk.vtkActor()
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputData(mesh_.data())
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(*_rgb(colour))
        _finish(actor.GetProperty(), INK)
        actors.append(actor)

    texts: list[tuple[str, float, float, float]] = []
    for col in range(board.cols):
        number = col + 1
        if number != 1 and number % 5:
            continue
        # Per column, and each end's letters its own: where a wide channel narrows, its
        # strips move in, and the print with them.
        strip_rows = [row for row in range(board.rows) if strip_letter(board, row, col) is not None]
        for at_row in (min(strip_rows) - 1.05, max(strip_rows) + 1.05):
            texts.append((str(number), _breadboard_col_x(board, col), _breadboard_row_y(board, at_row), BREADBOARD_NUMBER_MM))
    for at_col, col in ((-1.15, 0), (board.cols - 1 + 1.15, board.cols - 1)):
        for row in range(board.rows):
            letter = strip_letter(board, row, col)
            if letter is not None:
                texts.append((letter, _breadboard_col_x(board, at_col), _breadboard_row_y(board, row), BREADBOARD_LETTER_MM))
    append = vtk.vtkAppendPolyData()
    for text, x, y, height in texts:
        glyphs = _printed(text, height, board.pitch * 1.6)
        if glyphs is None:
            continue
        moved = vtk.vtkTransform()
        moved.Translate(x, y, z)
        placed = vtk.vtkTransformFilter()
        placed.SetTransform(moved)
        placed.SetInputData(glyphs)
        placed.Update()
        append.AddInputData(placed.GetOutput())
    if texts:
        append.Update()
        printed = vtk.vtkActor()
        printed_mapper = vtk.vtkPolyDataMapper()
        printed_mapper.SetInputData(append.GetOutput())
        printed.SetMapper(printed_mapper)
        printed.GetProperty().SetColor(*ink)
        _finish(printed.GetProperty(), INK)
        actors.append(printed)
    return actors


#: How far each face's copper stands off the substrate: enough that a flat pad never
#: z-fights the board it lies on, small enough to be invisible.
PAD_LIFT_MM = 0.05

#: How far the dark bore stops SHORT of each face's copper.
#:
#: It used to overshoot by 0.10 mm instead, and a hole that stands proud of its own pad is
#: not a hole. At any grazing angle -- which is most of them, since this view is orbited --
#: every bore showed a black cap standing above the copper and occluding the pads on the
#: rows behind it, so a board read as a grid of black buttons rather than as one with
#: holes drilled through it. Below the copper on both faces, the ring is the topmost thing
#: at every hole, which is what makes it read as a hole.
BORE_UNDER_PAD_MM = 0.015


# ---------------------------------------------------------------------------
# What things are made of
# ---------------------------------------------------------------------------
#
# WHY THE BOARD USED TO LOOK LIKE PAINTED CARD. Every actor was shaded with Phong and a
# pair of hand-picked numbers -- a specular reflectance and an exponent -- which between
# them describe a HIGHLIGHT and say nothing about the material under it. There is no value
# of those two that makes aluminium look like aluminium, because what separates a crystal
# can from a DIP is not the size of its highlight: it is that one of them is a conductor
# and reflects the room in its own colour and the other scatters. Thirty call sites each
# guessed a pair, and the render came out uniformly matte whatever was guessed.
#
# PBR says it in two numbers instead, and both are ones a person can check against a part
# in their hand:
#
#   * ``metallic`` is 0 or 1 and never between. A material either conducts -- tinting what
#     it reflects and having no diffuse colour of its own -- or it does not.
#   * ``roughness`` is how wide it scatters. It is the whole difference between two parts
#     of the same class: moulded epoxy against glossy nylon, a solder fillet against the
#     tinned wire running into it.
#
# The pairs below are the materials actually on a perfboard, named once. A part builder
# names a material rather than inventing numbers, which is what stops two pieces of the
# same physical object -- a solder run and the bead at its end -- being given two finishes
# and drawing a seam that is not there.

#: Moulded epoxy and ABS: a DIP's body, a TO-92, a header's shroud, a switch case.
MOULDED = (0.0, 0.56)
#: Glossy injection-moulded nylon: a screw terminal, a relay case, a potentiometer body.
GLOSS = (0.0, 0.24)
#: Ceramic and phenolic: a disc capacitor, a resistor's own body, the bands printed on it.
CERAMIC = (0.0, 0.66)
#: The printed PVC sleeve shrunk over an electrolytic's can.
SLEEVE = (0.0, 0.24)
#: Tinned copper: a pad, a trimmed lead, a strip of stripboard.
TINNED = (1.0, 0.24)
#: Bright tinned wire, which is what a bare-wire link is. Tighter than a pad because it is
#: drawn wire rather than plated foil.
BRIGHT_TIN = (1.0, 0.12)
#: Solder, WET TIN: freshly flowed solder is a bright, low-roughness metal with a sharp
#: highlight, and that is what makes a joint read as made rather than as grey plastic. It
#: was a broad matte sheen (0.44) so that a run could not be mistaken for wire; what keeps
#: the two apart now is the colour (a cooler, lighter grey than the wire's tin), the
#: squashed section and the joints along it, which the tests below hold.
SOLDER_MAT = (1.0, 0.18)
#: Bare steel and aluminium: a TO-220 tab, a screw head, an electrolytic's crimped rim.
STEEL = (1.0, 0.24)
#: A plated pin. The one part of a board with a mirror finish on it.
PLATED = (1.0, 0.16)
#: Silkscreen ink and the printing on a sleeve: matte, and the only thing on a board that
#: reflects nothing at all.
INK = (0.0, 0.88)
#: Solder mask over laminate. Glossier than anything else large on the board, which is
#: what makes a bare board read as a board.
MASK = (0.0, 0.28)
#: The cut edge of the laminate and the wall of a drilled hole: raw glass-epoxy.
LAMINATE = (0.0, 0.74)
#: PVC insulation on a hook-up wire: satin finish, like the wire you buy on a reel.
INSULATION = (0.0, 0.34)
#: An LED's epoxy lens: smoother than anything else on the board, because it is cast rather
#: than moulded and it is transmitting rather than reflecting.
LENS = (0.0, 0.06)

#: The names ``ui/models/index.json`` uses for the materials above. A borrowed mesh answers
#: light by the same rules a generated body does, which is the point of not borrowing the
#: source model's own shading.
MODEL_MATERIALS: dict[str, tuple[float, float]] = {
    "moulded": MOULDED,
    "gloss": GLOSS,
    "ceramic": CERAMIC,
    "sleeve": SLEEVE,
    "tinned": TINNED,
    "steel": STEEL,
    "plated": PLATED,
    "lens": LENS,
}


def _to_linear(channel: float) -> float:
    """One sRGB channel as the linear light a physical shader multiplies.

    THE COLOURS IN ``bodies.BODY_STYLES`` ARE sRGB, because they were picked as hex the way
    every colour in this application is picked, and sRGB is what a 2D fill wants. A PBR
    shader wants ALBEDO -- the fraction of light a surface returns -- and the two differ by
    a gamma curve, which is not a small correction: a DIP's #24262d is 0.14 as sRGB and
    0.017 as albedo, and handing the shader the first number renders black epoxy as mid
    grey. Every part on the board came out washed out together, which is the shape of
    mistake that reads as "the lighting is wrong" rather than "the colours are wrong".
    """
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


def _finish(prop: Any, material: tuple[float, float]) -> None:
    """Shade one actor as a material rather than as a highlight.

    The single place ``SetInterpolationToPBR`` is called, so no actor can be left behind on
    the old model: a scene with both in it lights the two halves by different rules, and
    the half still on Phong reads as a sticker beside the half that is not.

    IT ALSO CONVERTS THE COLOUR, which is why it must be called AFTER ``SetColor`` and not
    before -- see ``_to_linear``. Doing it here rather than at every call site is what makes
    "shaded as a material" and "given an albedo" the same single act: an actor that got one
    without the other is exactly the washed-out part this is here to prevent.
    """
    prop.SetInterpolationToPBR()
    prop.SetMetallic(material[0])
    prop.SetRoughness(material[1])
    prop.SetColor(*(_to_linear(channel) for channel in prop.GetColor()))


def _material_of(surface: Surface) -> tuple[float, float]:
    """The archetype-level material ``bodies.surface_for`` already decided."""
    return (surface.metallic, surface.roughness)


#: How far a contact shadow reaches, in millimetres of board. One hole's width: see
#: ``apply_contact_shadows`` for why it is the whole setting.
CONTACT_SHADOW_MM = 3.2
#: Enough to keep a flat face from shadowing itself, small next to anything real on a board.
CONTACT_SHADOW_BIAS_MM = 0.015
#: Samples per pixel. 32 is where the noise stops showing through the blur on a dense board.
CONTACT_SHADOW_SAMPLES = 32

#: How much rougher a part goes when it is not the subject of a guide step, and how
#: smooth the one that IS goes. See ``_dim`` and ``_pick_out``; they are a pair and the
#: numbers only mean anything against each other.
DIM_ROUGHEN = 0.30
PICK_OUT_ROUGHNESS = 0.30


def pad_z(board: Board, side: BoardSide) -> float:
    """Where one face's copper sits, in board z. Pure, so it can be asserted directly."""
    return PAD_LIFT_MM if side == "top" else -board.thickness - PAD_LIFT_MM


def bore_span_z(board: Board) -> tuple[float, float]:
    """The dark bore's top and bottom, in board z. Pure, for the reason ``pad_z`` is.

    Between the two faces' copper and never past it, while still standing clear of the
    substrate's own faces: the bore has to be visible through the pad's hole from either
    side without standing above the metal around it.
    """
    return (
        pad_z(board, "top") - BORE_UNDER_PAD_MM,
        pad_z(board, "bottom") + BORE_UNDER_PAD_MM,
    )


#: What a conductor measures on the board, in mm.
#:
#: A SOLDER RUN is two numbers, because it is not a uniform thing: a mound on each pad it
#: is soldered to, and a narrower bridge of solder between them. That narrowing is not
#: decoration -- it is what makes the joints countable, and counting joints along a run
#: against the real board is exactly what somebody following the build guide does.
#: 1.2 mm across a joint sits inside a 1.9 mm pad and leaves the copper ring showing;
#: 0.72 mm across the bridge still spans the 0.64 mm gap to the next pad, which is what a
#: run is for.
#:
#: The tube was 0.34 mm at a constant radius with a 1.9x SPHERE dropped on every pad. Under
#: half a real run, thinner than its own joints, and two primitives meeting in a hard
#: crease all the way round -- so it read as balls threaded on a stick, a molecular model
#: rather than a length of solder. It is one varying-radius surface now; see
#: ``_trace_swell``.
TRACE_JOINT_RADIUS_MM = 0.72
TRACE_WAIST_RATIO = 0.60

#: How tall a run stands against how wide it is. Solder WETS copper and spreads: a run is a
#: low bright ridge and a dome on each pad, not a pipe -- and a round tube, however its
#: radius swells, read as grey plumbing laid on the board. Squashed about the copper it is
#: fused to, so the joints and the bridges keep their silhouette from above and lose the
#: height that made them tubes.
TRACE_FLATTEN = 0.56

#: What ``SolderTraceConductor.buildup`` does to a run: its width (a multiple of the
#: radius) and its height (a multiple of the flatten), "normal" being exactly the run
#: above. Mild on purpose -- a heavy run is the same shape, fatter, and never wider than
#: the pad it sits on, or it hides the copper that says which pads it is soldered to.
TRACE_BUILDUP: dict[str, tuple[float, float]] = {
    "light": (0.8, 0.9),
    "normal": (1.0, 1.0),
    "heavy": (1.28, 1.25),
}

#: The tinned or lead-offcut wire a wired run is laid over, drawn as its own tube through
#: the pads. It shows in the waists and a little past each end -- which is how a wired
#: run differs from plain solder on the bench, and what the 2D view's spine line says.
#: Tinned wire is silver, but a spine that is the solder's own grey vanishes into it: a
#: shade warmer and duller than the solder, so it reads as a different metal in the waists.
SPINE_RGB = (0.62, 0.52, 0.42)
SPINE_MAT = (1.0, 0.42)
#: How far up between the bridge and the joint's dome the spine's top reaches: enough to
#: show in every waist, never as high as the joint -- a wired run is solder OVER a wire, so
#: the wire must not stand out of the solder along its length.
SPINE_SHOWS = 0.45
SPINE_PAST_END_MM = 0.9
SPINE_DEFAULT_RADIUS_MM = 0.30

#: Points along a run per step from one pad to the next. Two -- a pad and a midpoint --
#: made the radius change in straight lines, and a run's outline came out as a row of
#: diamonds; with this many the swell follows a cosine and the outline is round.
TRACE_SAMPLES_PER_STEP = 8

#: The fillet of solder round a lead or a wire end where it goes through its pad: out to
#: this radius on the copper, up the lead this far. A joint is a cone with a concave flank
#: -- a meniscus -- and it is what makes a board look soldered at all: without it a lead
#: came out of a bare ring, which is a board nobody has finished.
SOLDER_FILLET_BASE_MM = 0.90
SOLDER_FILLET_HEIGHT_MM = 0.62

#: How much insulation is stripped off each end of an insulated wire, and the copper core
#: that shows there and goes down into the hole. A sleeve running right into the joint was
#: a coloured capsule sitting on two pads. Stripped long, like a wire somebody cut and
#: stripped by hand, and never more than a third of a short wire, which would otherwise be
#: all copper.
WIRE_STRIP_MM = 1.35
WIRE_STRIP_SHARE = 0.3
WIRE_CORE_RADIUS_MM = 0.22
WIRE_CORE_RGB = (0.76, 0.72, 0.66)
WIRE_CORE_MAT = (1.0, 0.22)
#: How far the core goes down into its hole, below the pad: it passes through the board,
#: and the solder is where it meets the copper.
WIRE_IN_HOLE_MM = 0.9

#: The radius a wire is bent round, at every corner of its run and where it turns down
#: into its hole. Wire is bent over a finger or a pair of pliers, not folded: a 90-degree
#: mitre in a tube reads as plumbing, which is what an insulated wire looked like.
WIRE_BEND_RADIUS_MM = 0.9

#: A hookup wire on the board is bent wider than that along its run and tighter where it
#: turns down into its hole: wire is bent by hand over a finger along the way and over
#: pliers at the end, and a tight corner on a long run is what made it look like plumbing.
#: The turn into the hole stays inside a third of a pitch so a wire coming down from a
#: stacking level does not sweep across its neighbours.
WIRE_BEND_MID_MM = 2.6
WIRE_BEND_END_MM = 0.85

#: A wire does not lie on the board, it stands a little off it: lifted by this much beyond
#: resting on the copper, which is also what leaves room under it for the contact shadow
#: and for the solder joint of a neighbour. Everything stacks from here, so a stacking
#: step is measured from a lifted wire, not from one on the board.
WIRE_LIFT_MM = 0.16

#: Dressed by hand a wire is not a ruler: a long run bows up a little, by this share of its
#: length up to a limit, and a top jumper -- which goes OVER parts -- more so. The limits
#: are in ``STACK_STEP_MM``: two wires crossing differ by that much at worst and still clear
#: each other, which is what ``test_no_two_conductors_are_drawn_in_the_same_place`` holds.
WIRE_ARC = 0.025
WIRE_ARC_MAX_MM = 0.22
JUMPER_ARC = 0.045
JUMPER_ARC_MAX_MM = 0.45

#: 24 AWG tinned wire for a bare link, and 28 AWG PVC jacket for a hookup wire on the
#: board (cables between boards keep ``INSULATED_RADIUS_MM``, a thicker jacket).
BARE_WIRE_RADIUS_MM = 0.26
HOOKUP_RADIUS_MM = 0.46
INSULATED_RADIUS_MM = 0.55

#: The contact shadow under a wire: peak centre opacity, and tight sun throw per mm of height.
WIRE_SHADOW_OPACITY = 0.24
WIRE_SHADOW_THROW_X = 0.14
WIRE_SHADOW_THROW_Y = -0.18

#: A wire's two ends get a solder fillet and its length gets none, which is the distinction
#: ``contacts_every_path_hole`` draws and the single most important thing this view says.
#: Modest, because a joint on the end of a wire is a fillet around it, not a bead on it.
BEAD_RATIO_WIRE = 1.20

#: Facets round a drilled hole and round a pad's outline. Twelve made every hole on the
#: board a visible dodecagon as soon as anyone looked closely -- and a perfboard is mostly
#: holes, so that one number set how machine-made the whole thing looked. Both are ONE
#: glyphed source instanced at every hole, so the cost is per board and not per hole.
BORE_SIDES = 28
PAD_SEGMENTS = 40

#: Facets round a tube and round a fillet. Ten and twelve were enough at the whole-board
#: zoom the default camera gives and visibly polygonal as soon as anyone looked closely at
#: a joint -- which is the thing they are most likely to want to look closely at.
TUBE_SIDES = 24
BEAD_RESOLUTION = 20

#: How far one stacking level lifts a conductor clear of the one it crosses.
#:
#: DERIVED FROM THE RADII ABOVE, not chosen: the worst pair that can actually cross is an
#: insulated wire over a solder run, and their tubes stop overlapping when their centres
#: are the sum of the two radii apart. Anything less does not fix the thing stacking
#: exists for -- which is what the 0.08 mm this used to be did not, being a tenth of what
#: two tubes needed, while the offset still accumulated: the level was a running index
#: over every conductor on the board, putting the last one on the dense fixture 4.47 mm
#: off a board 1.6 mm thick. It bought levitation and no clearance.
#: ``occupancy.stacking_layers`` now lifts only what actually crosses something, which is
#: what makes a step this size affordable.
#: Two wires of one kind can cross, and they clear each other by this step MINUS how much
#: one is bowed up more than the other where they cross -- so the step is two radii, a
#: margin, and the highest arc. A wire over the heaviest run needs less than that (the run
#: does not bow), so the arcs decide it.
_RUN_STANDS_MM = max(w * h for w, h in TRACE_BUILDUP.values()) * TRACE_JOINT_RADIUS_MM * TRACE_FLATTEN
STACK_STEP_MM = max(
    2 * max(HOOKUP_RADIUS_MM, BARE_WIRE_RADIUS_MM) + 0.15 + max(WIRE_ARC_MAX_MM, JUMPER_ARC_MAX_MM),
    _RUN_STANDS_MM + INSULATED_RADIUS_MM + 0.04,
)
#: Additional step for wires stacked over wires (``stack >= 2``): solder runs live only at
#: level 0, so higher layers only need to clear another wire's jacket plus its bow.
WIRE_STACK_STEP_MM = 2 * HOOKUP_RADIUS_MM + WIRE_ARC_MAX_MM + 0.05
JUMPER_STACK_STEP_MM = 2 * HOOKUP_RADIUS_MM + JUMPER_ARC_MAX_MM + 0.05


def conductor_radius(cond: Conductor) -> float:
    """The tube one conductor is drawn as. Read by ``build_conductor`` and by
    :func:`conductor_z`, which needs it to rest the tube ON the copper rather than near
    it."""
    if contacts_every_path_hole(cond):
        # The widest it gets, which is what has to clear -- scaled by how much solder it
        # carries.
        return TRACE_JOINT_RADIUS_MM * _buildup(cond)[0]
    if cond.kind in ("insulated-wire", "top-jumper"):
        return HOOKUP_RADIUS_MM
    return BARE_WIRE_RADIUS_MM


def _buildup(cond: Conductor) -> tuple[float, float]:
    """(width, height) multiples of a solder run's ``buildup``; (1, 1) for a wire."""
    return TRACE_BUILDUP.get(getattr(cond, "buildup", "normal"), (1.0, 1.0))


def conductor_z(cond: Conductor, board: Board, stack: int = 0) -> float:
    """Where one conductor sits, in board z.

    Split out from ``build_conductor`` because the interesting property is arithmetic and
    testing it through VTK means reaching into an unexecuted pipeline, which segfaults.

    RESTING ON THE COPPER, not near it. The height used to be a constant 0.5 mm clear of
    the substrate, which is 0.45 from the pad surface -- and with a 0.34 mm trace radius
    that leaves 0.11 mm of daylight between a solder run and the pad it is supposedly
    soldered to. Small, and visible as a shadow line under every run: it read as floating,
    which is the one thing solder does not do. Taking the radius off the PAD plane makes
    the tube tangent to the copper by construction, for a wire lying on the board as much
    as for a run fused to it, and takes a magic number out of the file.

    The beads at each joint are deliberately larger than that and so reach into the
    substrate. That is correct: a fillet wicks into the hole, the board is opaque, and
    what shows on the surface is the dome.

    ``stack`` is the conductor's level from ``occupancy.stacking_layers`` -- how many
    conductors it has to pass over. Everything on the solder side used to sit at one z per
    ``layer_z``, so two crossing bare wires were drawn INTERSECTING: occupying the same
    space, which is not a thing wire does and looked like a modelling error because it was
    one. See :data:`STACK_STEP_MM` for why the first attempt at fixing that did not.
    """
    # ``stack`` is the WHOLE answer, from ``occupancy.stacking_layers``, which already has
    # the document's own ``layer_z`` as its floor. Adding layer_z again here is what put
    # conductors the stacker had deliberately separated back at one height -- one at
    # layer_z 1 and stack 0, the other at layer_z 0 and stack 1 -- and drew them straight
    # through each other on four of the fifteen golden fixtures.
    if stack <= 1:
        lift = STACK_STEP_MM * stack
    else:
        extra = JUMPER_STACK_STEP_MM if cond.kind == "top-jumper" else WIRE_STACK_STEP_MM
        lift = STACK_STEP_MM + extra * (stack - 1)
    # A RUN IS IN THE SURFACE; A WIRE IS ON IT. Solder wets the copper and stands as a
    # half-round ridge over it, so a run's centreline is the pad plane itself and only its
    # outer half shows -- which is also why a joint swells concentrically out of it instead
    # of hanging off its back. A wire lies on top of the board and touches it along one
    # line, so its centreline is a radius clear.
    #
    # The distinction is the one this view exists to make (PLAN.md Sec 8.3), and it is now
    # in the geometry rather than only in the colour.
    standoff = 0.0 if contacts_every_path_hole(cond) else conductor_radius(cond) + WIRE_LIFT_MM
    if cond.side == "bottom":
        return pad_z(board, "bottom") - standoff - lift
    return pad_z(board, "top") + standoff + lift


def _stadium_contour(extent_x: float, extent_y: float, count: int) -> list[tuple[float, float]]:
    """Points around a stadium: a rectangle capped with a semicircle at each end.

    That is what an oblong pad is -- not an ellipse, which is what scaling a disc would
    give and what the copper visibly is not. A round pad falls out of the same code with
    a zero-length straight section, so there is one contour routine rather than two.
    """
    radius = min(extent_x, extent_y) / 2
    half = (max(extent_x, extent_y) - min(extent_x, extent_y)) / 2
    vertical = extent_y >= extent_x
    per_arc = max(3, count // 2)
    points: list[tuple[float, float]] = []
    for cap in (1.0, -1.0):
        for i in range(per_arc):
            # Each arc runs a half turn; the straight sides are the polygon edges between
            # the end of one arc and the start of the next, so they need no points of
            # their own.
            angle = math.pi * i / (per_arc - 1)
            dx = radius * math.cos(angle) * cap
            dy = radius * math.sin(angle) * cap
            if vertical:
                points.append((dx, dy + cap * half))
            else:
                points.append((dy + cap * half, dx))
    return points


#: Physical pad skirt height towards the board substrate (leaves 0.012 mm clear above z=0
#: since PAD_LIFT_MM = 0.05, avoiding z-fighting while giving pads real thickness).
PAD_SKIRT_MM = 0.038


def _pad_annulus(board: Board, side: BoardSide = "top") -> vtk.vtkPolyData:
    """One pad as a slightly raised ring: a stadium (or circle) face with an outer skirt
    and inner collar extending towards the substrate.

    Built by hand rather than with ``vtkDiskSource`` because that source only makes
    circles, and an oblong pad is the shape the board actually has. Still ONE source,
    glyphed at every hole, so the instanced-rendering claim this view exists to prove is
    unaffected.
    """
    extent_x, extent_y = pad_extent_mm(board)
    outer = _stadium_contour(extent_x, extent_y, PAD_SEGMENTS)
    n = len(outer)
    drill_r = board.drill_diameter / 2
    inner = [
        (drill_r * math.cos(2 * math.pi * i / n), drill_r * math.sin(2 * math.pi * i / n))
        for i in range(n)
    ]
    dz = -PAD_SKIRT_MM if side == "top" else PAD_SKIRT_MM
    outer_area = sum(
        ax * by - bx * ay
        for (ax, ay), (bx, by) in zip(outer, outer[1:] + outer[:1], strict=True)
    )
    outer_ccw = outer if outer_area >= 0 else list(reversed(outer))

    points = vtk.vtkPoints()
    for x, y in (*outer, *inner):
        points.InsertNextPoint(x, y, 0.0)
    base_os = 2 * n
    for x, y in outer_ccw:
        points.InsertNextPoint(x, y, 0.0)
    base_os_d = 3 * n
    for x, y in outer_ccw:
        points.InsertNextPoint(x, y, dz)
    base_in_d = 4 * n
    for x, y in inner:
        points.InsertNextPoint(x, y, dz)

    polys = vtk.vtkCellArray()
    # Flat face annulus.
    for i in range(n):
        j = (i + 1) % n
        polys.InsertNextCell(4)
        for index in (i, j, n + j, n + i):
            polys.InsertCellPoint(index)
    # Outer perimeter skirt (outward-facing winding).
    for i in range(n):
        j = (i + 1) % n
        polys.InsertNextCell(4)
        quad = (
            (base_os + i, base_os_d + i, base_os_d + j, base_os + j)
            if dz < 0
            else (base_os + i, base_os + j, base_os_d + j, base_os_d + i)
        )
        for index in quad:
            polys.InsertCellPoint(index)
    # Inner barrel lip (inward-facing winding into the drill hole).
    for i in range(n):
        j = (i + 1) % n
        polys.InsertNextCell(4)
        quad = (
            (n + i, n + j, base_in_d + j, base_in_d + i)
            if dz < 0
            else (n + i, base_in_d + i, base_in_d + j, n + j)
        )
        for index in quad:
            polys.InsertCellPoint(index)

    data = vtk.vtkPolyData()
    data.SetPoints(points)
    data.SetPolys(polys)
    return data


def _annulus(
    outer: list[tuple[float, float]], inner: list[tuple[float, float]]
) -> vtk.vtkPolyData:
    """A flat ring between two closed contours, paired point by point.

    Every punched surface here is one of these -- a pad, a tile of substrate, the patch of
    board around a mounting bore -- so the winding and the pairing are decided once rather
    than three times. The two contours need the same number of points and nothing else:
    the pad's outer contour is a stadium walked by arc and its inner one a circle walked by
    angle, and the quads between them are none the worse for it.
    """
    n = len(outer)
    points = vtk.vtkPoints()
    for x, y in (*outer, *inner):
        points.InsertNextPoint(x, y, 0.0)
    polys = vtk.vtkCellArray()
    for i in range(n):
        j = (i + 1) % n
        polys.InsertNextCell(4)
        for index in (i, j, n + j, n + i):
            polys.InsertCellPoint(index)
    data = vtk.vtkPolyData()
    data.SetPoints(points)
    data.SetPolys(polys)
    return data


def _hole_wall(board: Board, radius: float) -> vtk.vtkPolyData:
    """The inside of one hole: a tube through the board, open at both ends.

    OPEN is the point. A capped cylinder is a plug -- it was the plug this view used to
    fake every hole with, and you cannot see through a plug. With the surface punched
    (see :func:`build_substrate`) this is the wall the drill left, and a hole shows what
    is behind the board, which is what a hole does.
    """
    wall = vtk.vtkCylinderSource()
    wall.SetRadius(radius + WALL_OVERSIZE_MM)
    wall.SetHeight(board.thickness)
    wall.SetResolution(BORE_SIDES)
    wall.CappingOff()
    wall.Update()
    upright = vtk.vtkTransform()
    upright.RotateX(90)  # vtkCylinderSource stands along Y; thickness is along Z.
    turn = vtk.vtkTransformFilter()
    turn.SetTransform(upright)
    turn.SetInputData(wall.GetOutput())
    turn.Update()
    return turn.GetOutput()


def _notch_wall(board: Board, bore: _Bore) -> vtk.vtkPolyData | None:
    """The wall of a bore that breaks out of the board's edge: what is left of the tube
    inside the board, or None for a bore that is whole."""
    x0, y0, x1, y1 = board_outline_rect(board)
    r = bore.radius
    if x0 <= bore.x - r and bore.x + r <= x1 and y0 <= bore.y - r and bore.y + r <= y1:
        return None
    mesh = _Mesh()
    ring = [
        (r * math.cos(angle), r * math.sin(angle))
        for angle in (2 * math.pi * index / (BORE_SIDES * 4) for index in range(BORE_SIDES * 4))
    ]
    half = board.thickness / 2
    for (ax, ay), (bx, by) in pairwise([*ring, ring[0]]):
        if all(x0 <= bore.x + x <= x1 and y0 <= bore.y + y <= y1 for x, y in ((ax, ay), (bx, by))):
            mesh.polygon([(ax, ay, half), (bx, by, half), (bx, by, -half), (ax, ay, -half)])
    return mesh.data()


def build_drills(board: Board, consumed: frozenset[str] = frozenset()) -> vtk.vtkActor:
    """Every hole's wall, in one instanced actor.

    THE BOARD HAD NO HOLES FROM UNDERNEATH before any of this: the substrate was one cube
    and the pads sat only on top, so turning the board over showed a blank green slab, on
    the very view whose job is to check the solder side. The first answer was a dark
    cylinder laid over the surface, which is what this replaces.
    """
    points = vtk.vtkPoints()
    for col in range(board.cols):
        for row in range(board.rows):
            # A mounting bore is a bigger hole in the same place, walled by
            # `build_mounting_holes`. Leaving this one in as well puts a 1 mm tube inside
            # a 3.2 mm one, which z-fights along its whole length.
            if consumed and hole_key(HoleCoord(col, row)) in consumed:
                continue
            x, y = _xy(board, HoleCoord(col, row))
            points.InsertNextPoint(x, y, -board.thickness / 2)

    actor = _glyphed(points, _hole_wall(board, board.drill_diameter / 2))
    prop = actor.GetProperty()
    # Double-sided FR-4 boards carry plated through-hole tin barrels; single-sided boards
    # expose the raw cut laminate wall inside the drill hole.
    if not board.single_sided:
        prop.SetColor(*(channel * 0.86 for channel in scheme_for(board).pad_rgb))
        _finish(prop, TINNED)
    else:
        prop.SetColor(*(channel * 0.62 for channel in laminate_edge_rgb(board)))
        _finish(prop, LAMINATE)
    return actor


def build_pads(
    board: Board, side: BoardSide = "top", consumed: frozenset[str] = frozenset()
) -> vtk.vtkActor:
    """Every pad on one face, in one instanced actor. The scalability claim, tested.

    Called for BOTH faces. The boards this is modelled on are plated through-hole with an
    annular ring on each side, which is also why the solder side is somewhere you can
    solder at all -- and until now the underside had no copper on it whatsoever.

    An annulus, not a disc: a pad with no hole in it makes the board read as a dotted
    sheet rather than as perfboard, and the hole is the entire point of the part.
    """
    z = pad_z(board, side)
    points = vtk.vtkPoints()
    for col in range(board.cols):
        for row in range(board.rows):
            if consumed and hole_key(HoleCoord(col, row)) in consumed:
                continue  # A mounting bore took this pad's copper away.
            x, y = _xy(board, HoleCoord(col, row))
            points.InsertNextPoint(x, y, z)
    data = vtk.vtkPolyData()
    data.SetPoints(points)

    glyph = vtk.vtkGlyph3DMapper()
    glyph.SetInputData(data)
    glyph.SetSourceData(_pad_annulus(board, side))
    glyph.SetOrient(False)
    glyph.SetScaling(False)

    actor = vtk.vtkActor()
    actor.SetMapper(glyph)
    actor.GetProperty().SetColor(*scheme_for(board).pad_rgb)
    _finish(actor.GetProperty(), TINNED)
    return actor


#: How far a strip's copper sits INSIDE the pads on its face. Behind each pad's ring, so the
#: ring and the hole in it read through the strip, and still proud of the substrate the
#: strip is etched on.
STRIP_UNDER_PAD_MM = 0.02


def _strip_tile(
    low: float, high: float, half_width: float, radius: float, along_x: bool
) -> vtk.vtkPolyData:
    """One hole's piece of a strip, with the hole punched out of it: ``low`` to ``high``
    along the run, ``half_width`` either side of it.

    The rectangle's four corners are sampled exactly, beside the evenly spaced angles a
    circle needs, so two pieces meet along a shared edge with no pinhole at the corner --
    the reason ``_tile_with_hole`` starts its square at a corner.
    """
    if along_x:
        x0, x1, y0, y1 = low, high, -half_width, half_width
    else:
        x0, x1, y0, y1 = -half_width, half_width, low, high
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    angles = sorted(
        {math.atan2(y, x) % (2 * math.pi) for x, y in corners}
        | {2 * math.pi * index / TILE_SIDES for index in range(TILE_SIDES)}
    )
    outer: list[tuple[float, float]] = []
    inner: list[tuple[float, float]] = []
    for angle in angles:
        dx, dy = math.cos(angle), math.sin(angle)
        reach_x = (x1 / dx if dx > 0 else x0 / dx) if abs(dx) > 1e-12 else math.inf
        reach_y = (y1 / dy if dy > 0 else y0 / dy) if abs(dy) > 1e-12 else math.inf
        reach = min(reach_x, reach_y)
        outer.append((reach * dx, reach * dy))
        inner.append((radius * dx, radius * dy))
    return _annulus(outer, inner)


def build_strips(doc: PerfDocument) -> list[vtk.vtkActor]:
    """The copper a stripboard or a solderable breadboard came with, one run at a time.

    On the solder side only, because that is the only side it is on. Without it the 3D
    view of a stripboard shows a grid of separate pads -- which is a picture of a
    different board, and this view exists to be checked against the real one.

    WITH ITS HOLES IN IT, and UNDER the pads. It was one thin box per run, centred where the
    pads are and so standing a few hundredths proud of them, with nothing taken out: from
    underneath every strip was a solid bar with no pad and no hole anywhere along it. Now a
    run is one piece per hole, a pitch long with the hole punched out -- glyphed, so the
    pieces cost a handful of sources however long the board is -- and the end pieces stop
    as far past their hole as the pad does. Where a run skips a position, as a breadboard's
    rail skips every sixth column, the copper carries on across it, because the strip does.

    LESS WHAT A SCREW TAKES OF IT. A bore between two strips takes the edge of both and parts
    neither, so their runs are whole: drawn whole, they closed over the hole from underneath.
    """
    runs = segments(doc)
    if not runs:
        return []
    board = doc.board
    extent_x, extent_y = pad_extent_mm(board)
    half_pitch = board.pitch / 2
    radius = board.drill_diameter / 2
    z = pad_z(board, "bottom") + STRIP_UNDER_PAD_MM
    pieces: dict[tuple[bool, float, float], vtk.vtkPoints] = {}
    bridges = _Mesh()
    bores = _mounting_bores(doc)

    def bitten_by(rect: _Rect) -> list[_Bore]:
        return [bore for bore in bores if _overlaps(rect, bore.x, bore.y, bore.radius)]

    for run in runs:
        along_x = len({hole.row for hole in run.holes}) == 1
        at = [_xy(board, hole) for hole in run.holes]
        along = extent_x if along_x else extent_y
        half_width = (extent_y if along_x else extent_x) / 2
        positions = sorted(x if along_x else y for x, y in at)
        first, last = positions[0], positions[-1]
        for x, y in at:
            position = x if along_x else y
            low = -half_pitch if position > first + 1e-9 else -along / 2
            high = half_pitch if position < last - 1e-9 else along / 2
            piece = (
                (x + low, y - half_width, x + high, y + half_width)
                if along_x
                else (x - half_width, y + low, x + half_width, y + high)
            )
            if near := bitten_by(piece):
                _bitten_tile(bridges, (x, y), piece, radius, near, z)
                continue
            key = (along_x, round(low, 6), round(high, 6))
            pieces.setdefault(key, vtk.vtkPoints()).InsertNextPoint(x, y, z)
        across = at[0][1] if along_x else at[0][0]
        for a, b in pairwise(positions):
            if b - a > board.pitch + 1e-9:
                start, end = a + half_pitch, b - half_pitch
                bridge_rect = (
                    (start, across - half_width, end, across + half_width)
                    if along_x
                    else (across - half_width, start, across + half_width, end)
                )
                if near := bitten_by(bridge_rect):
                    middle = ((start + end) / 2, across) if along_x else (across, (start + end) / 2)
                    _bitten_tile(bridges, middle, bridge_rect, 0.0, near, z)
                else:
                    bridges.rectangle(bridge_rect, z)

    actors = [
        _glyphed(points, _strip_tile(low, high, _strip_half_width(board, along_x), radius, along_x))
        for (along_x, low, high), points in sorted(pieces.items())
    ]
    if bridges.points.GetNumberOfPoints():
        bridge = vtk.vtkActor()
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputData(bridges.data())
        bridge.SetMapper(mapper)
        actors.append(bridge)
    for actor in actors:
        actor.GetProperty().SetColor(*scheme_for(board).pad_rgb)
        _finish(actor.GetProperty(), TINNED)
    return actors


def _strip_half_width(board: Board, along_x: bool) -> float:
    """Half a strip's width: as wide as the pads it joins, across the run."""
    extent_x, extent_y = pad_extent_mm(board)
    return (extent_y if along_x else extent_x) / 2


def build_mounting_holes(doc: PerfDocument) -> list[vtk.vtkActor]:
    """The screw bores' walls. The plate around them is punched by :func:`build_substrate`.

    A mounting hole is where the old fake was worst. Every other hole had a copper ring
    round it, which explained the darkness in the middle; a bore has its copper taken away,
    so a dark disc lying on bare green read as a sticker on the board rather than a hole
    through it. It is punched now, like every other hole and by the same machinery, which
    is also what stops the two reading as different kinds of thing.
    """
    board = doc.board
    if not doc.mounting_holes:
        return []
    actors: list[vtk.vtkActor] = []
    for bore in _mounting_bores(doc):
        points = vtk.vtkPoints()
        points.InsertNextPoint(bore.x, bore.y, -board.thickness / 2)
        actor = _glyphed(points, _notch_wall(board, bore) or _hole_wall(board, bore.radius))
        prop = actor.GetProperty()
        prop.SetColor(*(channel * 0.70 for channel in laminate_edge_rgb(board)))
        _finish(prop, LAMINATE)
        actors.append(actor)
    return actors


#: Segments in each rounded corner of a finger: enough that a stadium's end reads round at
#: the closest zoom, few enough that a 9 x 15 board's hundred fingers stay one cheap actor.
FINGER_CORNER_STEPS = 6
#: A finger's copper, as thin as the plate it replaced.
FINGER_THICKNESS_MM = 0.05


def finger_outline(rect: RectMm, radius: Mm) -> list[tuple[float, float]]:
    """One finger's copper as a closed ring in world x/y, counter-clockwise from above.

    ``rect`` is ``geometry.edge_finger_rect``'s, in board millimetres with y growing DOWN,
    so its y is negated on the way in -- the flip ``_xy`` applies to every hole -- and its
    corners are rounded to ``radius``, which is ``geometry.finger_corner_radius_mm``: the
    one answer view2d draws a rounded, stadium or square finger from. The fingers were
    cubes here, and the green board's stadium strip came out as grey bricks beside the
    round-ended pads the 2D view had shown a moment before.
    """
    cx = rect.x + rect.width / 2
    cy = -(rect.y + rect.height / 2)
    half_w, half_h = rect.width / 2, rect.height / 2
    r = max(0.0, min(radius, half_w, half_h))
    ring: list[tuple[float, float]] = []
    for ox, oy, start in (
        (half_w - r, half_h - r, 0.0),
        (-half_w + r, half_h - r, 90.0),
        (-half_w + r, -half_h + r, 180.0),
        (half_w - r, -half_h + r, 270.0),
    ):
        for step in range(FINGER_CORNER_STEPS + 1):
            angle = math.radians(start + 90.0 * step / FINGER_CORNER_STEPS)
            point = (cx + ox + r * math.cos(angle), cy + oy + r * math.sin(angle))
            # A stadium's two arcs meet in one point where its straight side has no length.
            if not ring or math.dist(ring[-1], point) > 1e-9:
                ring.append(point)
    if math.dist(ring[0], ring[-1]) <= 1e-9:
        ring.pop()
    return ring


def _finger_plate(ring: list[tuple[float, float]], z: float) -> vtk.vtkPolyData:
    """``ring`` as a thin plate centred on ``z``."""
    return _slab(ring, z - FINGER_THICKNESS_MM / 2, z + FINGER_THICKNESS_MM / 2)


def _slab(ring: list[tuple[float, float]], bottom: float, top: float) -> vtk.vtkPolyData:
    """A convex ``ring`` (counter-clockwise from above) stood from ``bottom`` to ``top``: its
    two faces and its edge."""
    mesh = _Mesh()
    mesh.polygon([(x, y, top) for x, y in ring])
    mesh.polygon([(x, y, bottom) for x, y in reversed(ring)])
    for (ax, ay), (bx, by) in pairwise([*ring, ring[0]]):
        mesh.polygon([(ax, ay, bottom), (bx, by, bottom), (bx, by, top), (ax, ay, top)])
    return mesh.data()


def build_edge_connectors(doc: PerfDocument) -> list[vtk.vtkActor]:
    """Connector fingers, as thin copper plates lying on the board's faces, each the shape
    view2d draws it (:func:`finger_outline`)."""
    board = doc.board
    actors: list[vtk.vtkActor] = []
    for connector in doc.edge_connectors:
        faces: tuple[BoardSide, ...] = (
            ("top", "bottom") if connector.face == "both" else (connector.face,)
        )
        for face in faces:
            if board.single_sided and face == "top":
                continue  # No copper on the component side at all -- see Board.single_sided.
            append = vtk.vtkAppendPolyData()
            # Only the fingers a bore has not drilled through -- see
            # geometry.surviving_finger_holes, which view2d asks the same question of.
            for hole in surviving_finger_holes(doc, connector):
                rect = edge_finger_rect(connector, hole, board)
                ring = finger_outline(rect, finger_corner_radius_mm(connector, rect))
                append.AddInputData(_finger_plate(ring, pad_z(board, face)))
            if append.GetNumberOfInputConnections(0) == 0:
                continue
            append.Update()
            mapper = vtk.vtkPolyDataMapper()
            mapper.SetInputConnection(append.GetOutputPort())
            actor = vtk.vtkActor()
            actor.SetMapper(mapper)
            actor.GetProperty().SetColor(*scheme_for(board).pad_rgb)
            _finish(actor.GetProperty(), TINNED)
            actors.append(actor)
    return actors


def build_legend(doc: PerfDocument) -> list[vtk.vtkActor]:
    """The addresses printed on the substrate, as flat text on the board's faces.

    Every label of one face goes into ONE actor. A vtkVectorText per label would be a
    hundred actors on a modest board and several hundred on a real one, which is the same
    mistake the pad grid exists to avoid -- and a legend is not worth more actors than
    the copper.
    """
    labels = doc.board.labels
    if labels is None:
        return []
    board = doc.board
    # The strip of bare substrate between the outermost pads and the board edge -- NOT the
    # whole margin, which the pads eat half their extent of. Same reasoning, and the same
    # arithmetic, as view2d.BoardLegendItem._free_strip_mm: the two views have to print the
    # legend in the same place or the 3D board stops matching the one being edited.
    # Asked of the DOCUMENT, not the board: an edge carrying connector fingers has only
    # whatever inset those fingers left, and the 2D legend measures it the same way.
    layout = legend_layout(doc, labels)
    height = layout.height
    faces: tuple[BoardSide, ...] = (
        ("top", "bottom") if labels.face == "both" else (labels.face,)
    )

    actors: list[vtk.vtkActor] = []
    for face in faces:
        append = vtk.vtkAppendPolyData()
        # (text, x, y, widest it may be) -- the width limits differ between the two runs
        # because their free axes are swapped, exactly as in the 2D legend.
        # 3D y runs up where board rows run down, so the top border is at POSITIVE y here.
        #
        # Measured IN FROM THE BOARD EDGE, exactly as view2d does and for the same reason:
        # out from the pad puts the column letters on top of the connector fingers, which
        # reach most of the way to the edge on the board this application opens on.
        column_ys = [-y for y in layout.column_ys]
        row_xs = list(layout.row_xs)
        # Row numbers are turned on their side, as they are on the real boards and in the
        # 2D view: the strip beside a row is narrow across and a whole pitch deep, so a
        # turned number fits where an upright one has to shrink.
        #
        # WHAT THE BOARD PRINTS, which is not always the address (`printed_label`): a board
        # counting A..Z and then A..P again, or marking every fifth hole, shows exactly that,
        # and a hole it leaves unmarked gets nothing.
        column_texts = [printed_label("columns", col, labels) for col in range(board.cols)]
        row_texts = [printed_label("rows", row, labels) for row in range(board.rows)]
        entries: list[tuple[str, float, float, float, float]] = [
            (text, col * board.pitch, y, board.pitch * 0.9, 0.0)
            for col, text in enumerate(column_texts)
            if text is not None
            for y in column_ys
        ]
        entries += [
            (text, x, -row * board.pitch, board.pitch * 0.9, 90.0)
            for row, text in enumerate(row_texts)
            if text is not None
            for x in row_xs
        ]
        for text, x, y, max_width, rotate in entries:
            # Not printed where a bore was drilled -- the same question view2d asks, in
            # the same units: board millimetres with y growing DOWN, so 3D's y is negated
            # on the way in. A turned number's box is turned with it.
            ink = legend_ink_width_mm(text, height, max_width)
            box = (height, ink) if rotate else (ink, height)
            if not printed_label_is_clear(doc, Point2(x, -y), box[0], box[1]):
                continue
            glyphs = _glyphs(text)
            bounds = glyphs.GetBounds()
            # A capital is one unit tall from the origin (``_glyphs``), so it is scaled to
            # the wanted cap height and then centred on its own bounds.
            scale = height
            text_width = max(bounds[1] - bounds[0], 1e-6)
            if text_width * scale > max_width:
                scale = max_width / text_width
            transform = vtk.vtkTransform()
            transform.Translate(x, y, 0.0)
            if face == "bottom":
                # Ink on the underside, being looked at from underneath: each glyph is
                # reflected about its OWN centre, or turning the board over in 3D shows the
                # legend written backwards. This is the one view where the text is a
                # physical object seen directly rather than an annotation drawn over a
                # picture. (view2d deliberately does the opposite for the face it sees
                # THROUGH the board: reversed 1 mm text is noise there.)
                #
                # ONLY the glyph. Its position is already the physical one, under the column
                # it names, and the camera turning over is what mirrors the picture. The
                # whole legend used to be reflected about the hole span as well, which
                # mirrored it twice: column A was labelled "AH" on the underside, and a
                # one-edge legend moved to the other edge from the one the 2D view prints.
                transform.Scale(-1.0, 1.0, 1.0)
            if rotate:
                transform.RotateZ(rotate)
            transform.Scale(scale, scale, scale)
            transform.Translate(
                -(bounds[0] + bounds[1]) / 2, -(bounds[2] + bounds[3]) / 2, 0.0
            )
            placed = vtk.vtkTransformFilter()
            placed.SetTransform(transform)
            placed.SetInputData(glyphs)
            placed.Update()
            append.AddInputData(placed.GetOutput())
        append.Update()

        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputConnection(append.GetOutputPort())
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        # Just clear of the substrate, on whichever face carries the print. Silkscreen is
        # ink: unlit and matte, so it does not catch highlights the way copper does.
        actor.SetPosition(0.0, 0.0, 0.02 if face == "top" else -board.thickness - 0.02)
        actor.GetProperty().SetColor(*scheme_for(board).legend_rgb())
        _finish(actor.GetProperty(), INK)
        actors.append(actor)
    return actors


def build_board_text(doc: PerfDocument) -> list[vtk.vtkActor]:
    """What the board is printed with besides its legend, as flat text on its face -- one
    actor per face, placed by ``geometry.board_text_placement`` like the 2D line.

    3D y runs up where board rows run down, so the placement's y is negated; ink on the
    underside is reflected about its own centre, exactly as the legend's is.
    """
    board = doc.board
    actors: list[vtk.vtkActor] = []
    for face in ("top", "bottom"):
        lines = [line for line in board.printed if line.face == face]
        if not lines:
            continue
        append = vtk.vtkAppendPolyData()
        for line in lines:
            centre, width, height, turn = board_text_placement(doc, line)
            cap = width if turn else height
            if cap <= 0:
                continue
            glyphs = _glyphs(line.text)
            bounds = glyphs.GetBounds()
            transform = vtk.vtkTransform()
            transform.Translate(centre.x, -centre.y, 0.0)
            if face == "bottom":
                transform.Scale(-1.0, 1.0, 1.0)
            if turn:
                # The placement turns clockwise on the screen, y down; here y is up.
                transform.RotateZ(-turn)
            transform.Scale(cap, cap, cap)
            transform.Translate(-(bounds[0] + bounds[1]) / 2, -(bounds[2] + bounds[3]) / 2, 0.0)
            placed = vtk.vtkTransformFilter()
            placed.SetTransform(transform)
            placed.SetInputData(glyphs)
            placed.Update()
            append.AddInputData(placed.GetOutput())
        append.Update()
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputConnection(append.GetOutputPort())
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        actor.SetPosition(0.0, 0.0, 0.02 if face == "top" else -board.thickness - 0.02)
        actor.GetProperty().SetColor(*scheme_for(board).legend_rgb())
        _finish(actor.GetProperty(), INK)
        actors.append(actor)
    return actors


# ------------------------------------------------------- parametric component bodies
#
# One solid per archetype, built from the dimensions already in the footprint registry
# (PLAN.md D6: parametric generation, no mesh library, no share-alike asset licence).
# Previously every part was one grey cube sized from its COURTYARD -- which is padded well
# beyond the physical part -- so a resistor, a DIP and a 10 mm electrolytic were the same
# oversized block. See ui/bodies.py for where the real dimensions come from.


@dataclass(frozen=True, slots=True)
class _Piece:
    """One solid of one component. Positioned by the actor, not baked into the source.

    VTK applies an actor's scale, then its orientation, then its position, so every source
    below is built centred on the origin and placed afterwards. That is what lets a single
    cylinder source serve as an upright can, a lying resistor body and -- squashed by a
    non-uniform scale -- an oval crystal can.
    """

    source: Any
    rgb: tuple[float, float, float]
    position: tuple[float, float, float]
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0)
    #: Euler angles in degrees, as VTK's actor orientation.
    orientation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    #: What the solid is made of, as ``(metallic, roughness)`` -- one of the named pairs
    #: above, never two numbers invented here. See the material table's own comment.
    material: tuple[float, float] = MOULDED
    opacity: float = 1.0
    #: When set, the source is glyphed at each of these world positions in ONE actor and
    #: ``position`` is ignored; ``scale`` and ``orientation`` still hold (``_instanced_source``).
    #: For repeated identical solids -- a header's pins -- where an actor each would cost
    #: more than the whole instanced pad grid.
    instances: tuple[tuple[float, float, float], ...] = ()


#: vtkCylinderSource points along +Y. These turn it along each world axis.
_ALONG_X = (0.0, 0.0, 90.0)
_ALONG_Y = (0.0, 0.0, 0.0)
_ALONG_Z = (90.0, 0.0, 0.0)


def _upright_scale(scale: tuple[float, float, float]) -> tuple[float, float, float]:
    """A world scale rewritten for a cylinder stood upright by ``_ALONG_Z``.

    VTK scales BEFORE it orients, and that turn maps the source's own z onto world y -- so
    a scale written to flatten the world y of an upright can flattens its LENGTH instead.
    The crystal came out a quarter too short with its domed cap floating in the air above
    it, which is what measuring the actors' bounds says and what squinting at the render
    did not.
    """
    return (scale[0], 1.0, scale[1])

#: Component bodies sit this far above the board so they never z-fight with the pads.
_LIFT = 0.12


def _box(x: float, y: float, z: float) -> Any:
    cube = vtk.vtkCubeSource()
    cube.SetXLength(x)
    cube.SetYLength(y)
    cube.SetZLength(z)
    cube.SetCenter(0.0, 0.0, 0.0)
    return cube


#: How much of a moulded case's edge is broken, in millimetres.
#:
#: There is no such thing as a knife edge out of an injection tool: every moulded part has
#: a break on every edge, and it is what a highlight runs along. Small enough to read as a
#: highlight rather than as a shape of its own.
CHAMFER_MM = 0.3


def _moulded_box(x: float, y: float, z: float, chamfer: float = CHAMFER_MM) -> vtk.vtkPolyData:
    """A box with its top and bottom edges broken, which is what a plastic case has.

    A ``vtkCubeSource`` meets its neighbours at a knife edge, and a knife edge takes exactly
    one shade: this face is flat, the next face is flat, and the boundary between them is a
    line. That is most of why a DIP read as a black rectangle rather than as a piece of
    plastic -- an eye finds an object's edge in the highlight running along it, and there
    was nowhere for one to sit. It costs 16 vertices.

    Only the HORIZONTAL edges are cut. From anywhere this view is looked at, the top edge
    is the one seen against the board; cutting the four vertical corners as well doubles the
    geometry to change a silhouette nobody is looking at. ``chamfer`` is for a case whose
    break is bigger than a moulding's, and it is never more than the box can take.
    """
    chamfer = min(chamfer, x / 4, y / 4, z / 3)
    corners = ((0.5, 0.5), (-0.5, 0.5), (-0.5, -0.5), (0.5, -0.5))
    rings = (
        (-z / 2, x - 2 * chamfer, y - 2 * chamfer),
        (-z / 2 + chamfer, x, y),
        (z / 2 - chamfer, x, y),
        (z / 2, x - 2 * chamfer, y - 2 * chamfer),
    )
    points = vtk.vtkPoints()
    for height, width, depth in rings:
        for u, v in corners:
            points.InsertNextPoint(u * width, v * depth, height)
    faces = vtk.vtkCellArray()
    for ring in range(3):
        low, high = ring * 4, (ring + 1) * 4
        for index in range(4):
            nxt = (index + 1) % 4
            faces.InsertNextCell(4)
            for point in (low + index, low + nxt, high + nxt, high + index):
                faces.InsertCellPoint(point)
    for cap, order in ((0, (0, 3, 2, 1)), (12, (0, 1, 2, 3))):
        faces.InsertNextCell(4)
        for index in order:
            faces.InsertCellPoint(cap + index)
    box = vtk.vtkPolyData()
    box.SetPoints(points)
    box.SetPolys(faces)
    # Per-face normals, and the feature angle keeps the chamfer a crease rather than
    # smearing it into the faces either side -- a rounded-looking DIP is the other way to
    # get this wrong.
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(box)
    normals.SetFeatureAngle(30.0)
    normals.ConsistencyOn()
    normals.AutoOrientNormalsOn()
    normals.SplittingOn()
    normals.Update()
    result: vtk.vtkPolyData = normals.GetOutput()
    return result


def _cylinder(radius: float, height: float, resolution: int = 32) -> Any:
    cyl = vtk.vtkCylinderSource()
    cyl.SetRadius(radius)
    cyl.SetHeight(height)
    cyl.SetResolution(resolution)
    cyl.SetCenter(0.0, 0.0, 0.0)
    cyl.CappingOn()
    return cyl


def _upright_cylinder(radius: float, height: float, resolution: int = 12) -> Any:
    """A cylinder standing along Z, ready to be glyphed at every pin of one component.

    The turn is baked into the SOURCE rather than set on the actor because the instanced
    path in ``_actor_for`` has no actor to turn -- one glyph mapper draws every copy, and
    ``SetOrient(False)`` means each copy arrives exactly as the source was built.

    ``SetInputData`` and not ``SetInputConnection``: a connection keeps a RAW pointer back
    to the algorithm that produced it, and the cylinder here is a local that dies with
    this function. Connecting one segfaults the interpreter outright -- measured, not
    feared. Handing over the computed polydata takes a real reference to it and leaves no
    producer to outlive.
    """
    cylinder = _cylinder(radius, height, resolution)
    cylinder.Update()
    upright = vtk.vtkTransform()
    upright.RotateX(90)
    turn = vtk.vtkTransformFilter()
    turn.SetTransform(upright)
    turn.SetInputData(cylinder.GetOutput())
    turn.Update()
    return turn


def _d_prism(radius: float, flat: float, height: float, resolution: int = 22) -> vtk.vtkPolyData:
    """A cylinder with ONE side flattened, standing along Z: the shape of a TO-92.

    The flat is not decoration -- it is the only thing on the package that says which way
    round the three legs go, and squashing a cylinder to fake it gives an ellipse, which
    has two flats and marks nothing. Built as a profile rather than as a source because
    VTK has no source for it.
    """
    limit = math.asin(min(max(flat / radius, -1.0), 1.0))
    span = math.pi + 2 * limit
    profile = [
        (
            radius * math.cos(math.pi - limit + span * index / (resolution - 1)),
            radius * math.sin(math.pi - limit + span * index / (resolution - 1)),
        )
        for index in range(resolution)
    ]
    mesh = _Mesh()
    top, bottom = height / 2, -height / 2
    mesh.polygon([(x, y, top) for x, y in profile])
    mesh.polygon([(x, y, bottom) for x, y in reversed(profile)])
    for index in range(len(profile)):
        (ax, ay), (bx, by) = profile[index], profile[(index + 1) % len(profile)]
        mesh.polygon([(ax, ay, bottom), (bx, by, bottom), (bx, by, top), (ax, ay, top)])
    return mesh.data()


def _lathe(profile: list[tuple[float, float]], resolution: int = 48) -> vtk.vtkPolyData:
    """A turned part, from its ``(radius, z)`` profile read bottom to top and swept about Z.

    That is how a turned part is drawn on its own datasheet, and it is the only way to get a
    thread or a chamfer onto a round part: a stack of cylinders meets itself in flat rings
    that catch no light. The profile starts and ends on the axis, so the sweep closes itself.
    Corners sharper than the feature angle stay creases -- a thread's crest, a shaft's
    shoulder -- and everything else is shaded round.
    """
    points = vtk.vtkPoints()
    line = vtk.vtkCellArray()
    line.InsertNextCell(len(profile))
    for index, (radius, z) in enumerate(profile):
        points.InsertNextPoint(radius, 0.0, z)
        line.InsertCellPoint(index)
    outline = vtk.vtkPolyData()
    outline.SetPoints(points)
    outline.SetLines(line)
    sweep = vtk.vtkRotationalExtrusionFilter()
    sweep.SetInputData(outline)
    sweep.SetResolution(resolution)
    sweep.SetAngle(360.0)
    sweep.CappingOff()
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputConnection(sweep.GetOutputPort())
    normals.SetFeatureAngle(50.0)
    normals.SplittingOn()
    normals.ConsistencyOn()
    normals.AutoOrientNormalsOn()
    normals.Update()
    result: vtk.vtkPolyData = normals.GetOutput()
    return result


def _rounded_case(x: float, y: float, z: float, corner: float) -> vtk.vtkPolyData:
    """``_moulded_box`` with its four vertical edges rounded to ``corner``: a sealed case.

    A DIP's corners are sharp enough that nobody sees them, which is why ``_moulded_box``
    does not spend geometry on them. A relay is a 15 mm cube standing over everything round
    it, and a cube with knife-edge corners at that size is the look of a placeholder; the
    radius is what a moulded cover of that size has, and the highlight down each corner is
    what reads as one.
    """
    chamfer = min(CHAMFER_MM, x / 4, y / 4, z / 3)
    corner = min(corner, x / 2 - chamfer, y / 2 - chamfer)
    steps = 6

    def ring(width: float, depth: float, height: float) -> list[tuple[float, float, float]]:
        points = []
        for cx, cy, start in (
            (width / 2 - corner, depth / 2 - corner, 0.0),
            (-width / 2 + corner, depth / 2 - corner, 90.0),
            (-width / 2 + corner, -depth / 2 + corner, 180.0),
            (width / 2 - corner, -depth / 2 + corner, 270.0),
        ):
            for step in range(steps + 1):
                angle = math.radians(start + 90.0 * step / steps)
                points.append((cx + corner * math.cos(angle), cy + corner * math.sin(angle), height))
        return points

    rings = [
        ring(x - 2 * chamfer, y - 2 * chamfer, -z / 2),
        ring(x, y, -z / 2 + chamfer),
        ring(x, y, z / 2 - chamfer),
        ring(x - 2 * chamfer, y - 2 * chamfer, z / 2),
    ]
    mesh = _Mesh()
    for low, high in pairwise(rings):
        for index in range(len(low)):
            nxt = (index + 1) % len(low)
            mesh.polygon([low[index], low[nxt], high[nxt], high[index]])
    mesh.polygon(list(reversed(rings[0])))
    mesh.polygon(rings[-1])
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(mesh.data())
    normals.SetFeatureAngle(30.0)
    normals.ConsistencyOn()
    normals.AutoOrientNormalsOn()
    normals.SplittingOn()
    normals.Update()
    result: vtk.vtkPolyData = normals.GetOutput()
    return result


def _knurled_prism(radius: float, height: float, teeth: int = 18) -> vtk.vtkPolyData:
    """A knurled shaft, standing along Z from 0 to ``height``: ``teeth`` straight ridges.

    A plain cylinder is a peg; the ridges are what say "turn me" -- a potentiometer's shaft
    is knurled so a push-on knob grips it, eighteen teeth being the usual count. Faceted on
    purpose: the flat faces between ridges are what catch the light as a knurl does. Capped
    as a fan from the axis, because the star is not convex and a polygon that is not convex
    is drawn wrong.
    """
    ring = [
        (
            (radius if index % 2 == 0 else radius * 0.88) * math.cos(math.pi * index / teeth),
            (radius if index % 2 == 0 else radius * 0.88) * math.sin(math.pi * index / teeth),
        )
        for index in range(2 * teeth)
    ]
    mesh = _Mesh()
    for index in range(len(ring)):
        (ax, ay), (bx, by) = ring[index], ring[(index + 1) % len(ring)]
        mesh.polygon([(0.0, 0.0, height), (ax, ay, height), (bx, by, height)])
        mesh.polygon([(0.0, 0.0, 0.0), (bx, by, 0.0), (ax, ay, 0.0)])
        mesh.polygon([(ax, ay, 0.0), (bx, by, 0.0), (bx, by, height), (ax, ay, height)])
    return mesh.data()


def _qt_available() -> bool:
    """Whether Qt can draw letters here: an application, and a font database behind it.
    Qt's offscreen plugin on Windows has none, and its glyphs come out empty -- a legend
    that vanished rather than one in the stand-in's strokes."""
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance()
    return app is not None and _has_fonts(id(app))


@lru_cache(maxsize=4)
def _has_fonts(_application: int) -> bool:
    """Asked once per application: the font database does not change while one runs."""
    from PySide6.QtGui import QFontDatabase

    return bool(QFontDatabase.families())


def _glyphs(text: str, bold: bool = True) -> vtk.vtkPolyData:
    """``text`` as flat filled glyphs, one unit per cap height with the baseline at y = 0, in
    the letters the 2D view and the 1:1 print draw it in (``scenetext.draw_physical_label``'s
    font, bold as it is there for the legend and the board's own lines).

    ``vtkVectorText`` was the letters here, and it is a stroke font: the bold "01" beside a
    row in 2D came out in hairlines in 3D, and it knows ASCII and nothing else. A glyph is
    now the font's own outline, off a ``QPainterPath``, filled with its counters left open.
    Without a Qt application -- a bare engine test -- ``vtkVectorText`` stands in, the rule
    the board-note tags already follow (``_label_decal``). Both put a capital about one unit
    tall from the origin, which is what every caller scales by.
    """
    if not _qt_available():
        vector = vtk.vtkVectorText()
        vector.SetText(text)
        vector.Update()
        fallback: vtk.vtkPolyData = vector.GetOutput()
        return fallback
    return _font_glyphs(text, bold)


def can_print(text: str) -> bool:
    """Whether :func:`_glyphs` prints ``text`` whole: any text the font has with Qt to draw
    it, and ASCII alone without, where ``vtkVectorText`` drops every other letter."""
    return _qt_available() or all(" " <= char <= "~" for char in text)


@lru_cache(maxsize=2048)
def _font_glyphs(text: str, bold: bool) -> vtk.vtkPolyData:
    """:func:`_glyphs` drawn by Qt. Cached per string, because the view is rebuilt after every
    command and a board prints the same addresses each time; the polydata is only ever read,
    by the transform filters that place it."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QFontMetricsF, QPainterPath

    from .scenetext import _PHYSICAL_FONT_PX, label_font

    font = label_font(_PHYSICAL_FONT_PX, bold)
    cap = QFontMetricsF(font).capHeight() or _PHYSICAL_FONT_PX * 0.7
    path = QPainterPath()
    path.addText(QPointF(0.0, 0.0), font, text)
    rings = [ring for ring in path.toSubpathPolygons() if ring.size() >= 3]
    points = vtk.vtkPoints()
    lines = vtk.vtkCellArray()
    for ring in rings:
        # Qt's y runs down and the world's up.
        loop = [(ring.at(i).x() / cap, -ring.at(i).y() / cap) for i in range(ring.size())]
        if loop[0] == loop[-1]:
            loop.pop()
        if len(loop) < 3:
            continue
        # A ring inside an odd number of others is a counter -- the hole in an O or an A --
        # and the triangulator takes a hole as a ring wound the other way round.
        probe = ring.at(0)
        depth = sum(
            1
            for other in rings
            if other is not ring and other.containsPoint(probe, Qt.FillRule.OddEvenFill)
        )
        area = sum(ax * by - bx * ay for (ax, ay), (bx, by) in pairwise([*loop, loop[0]]))
        if (area > 0) != (depth % 2 == 0):
            loop.reverse()
        line = vtk.vtkPolyLine()
        ids = line.GetPointIds()
        ids.SetNumberOfIds(len(loop) + 1)
        first = points.GetNumberOfPoints()
        for index, (x, y) in enumerate(loop):
            points.InsertNextPoint(x, y, 0.0)
            ids.SetId(index, first + index)
        ids.SetId(len(loop), first)
        lines.InsertNextCell(line)
    contours = vtk.vtkPolyData()
    contours.SetPoints(points)
    contours.SetLines(lines)
    fill = vtk.vtkContourTriangulator()
    fill.SetInputData(contours)
    fill.Update()
    result: vtk.vtkPolyData = fill.GetOutput()
    return result


def _printed(text: str, height_mm: float, max_width_mm: float) -> vtk.vtkPolyData | None:
    """``text`` as flat glyphs ``height_mm`` tall, centred on the origin and narrowed to fit
    ``max_width_mm``: the ink printed on a part, in the 2D's regular weight for it
    (``view2d._paint_top_marking``). ``None`` when nothing would be printed."""
    glyphs = _glyphs(text, bold=False)
    x0, x1, y0, y1, _z0, _z1 = glyphs.GetBounds()
    if x1 <= x0:
        return None
    # A capital is about one unit tall, as the legend relies on too.
    scale = min(height_mm, max_width_mm / (x1 - x0))
    transform = vtk.vtkTransform()
    transform.Scale(scale, scale, 1.0)
    transform.Translate(-(x0 + x1) / 2, -(y0 + y1) / 2, 0.0)
    placed = vtk.vtkTransformFilter()
    placed.SetTransform(transform)
    placed.SetInputData(glyphs)
    placed.Update()
    result: vtk.vtkPolyData = placed.GetOutput()
    return result


def _sphere(radius: float, resolution: int = 28) -> Any:
    sphere = vtk.vtkSphereSource()
    sphere.SetRadius(radius)
    sphere.SetThetaResolution(resolution)
    sphere.SetPhiResolution(resolution)
    sphere.SetCenter(0.0, 0.0, 0.0)
    return sphere


@dataclass(frozen=True, slots=True)
class _WorldBody:
    """A component's body in 3D world space, with its transform already applied."""

    x: float
    y: float
    size_x: float
    size_y: float
    height: float
    axis: str
    style: BodyStyle
    #: The board's own thickness. A body knows where its pins are; without this it does
    #: not know how deep their holes go, and a lead cannot be drawn through one.
    thickness: float
    #: World positions of every pin, and of the polarity pin if the part has one.
    pins: tuple[tuple[float, float], ...]
    polarity: tuple[float, float] | None
    #: The printed colour code, for a resistor whose value could be decoded. Empty for
    #: everything else -- see ``bodies.resistor_bands``, which refuses to guess.
    bands: tuple[str, ...] = ()
    #: Which way the wire entries face, as a world direction, for a part that has them
    #: (``footprints.wire_entry``). The generated terminal draws its openings on that face.
    entry: tuple[float, float] | None = None
    #: What is printed on the part, for a package that carries print -- see ``_marking``.
    marking: str = ""
    #: Which face a vertical terminal's screws are on, as a world direction -- see
    #: ``VERTICAL_TERMINAL_SCREW_FACE``. ``None`` for every other part.
    screws: tuple[float, float] | None = None
    #: A standing axial body's bottom and top above the board (``footprints.
    #: upright_body_span``); above the top is its bent-over lead. ``None`` for everything else.
    standing: tuple[float, float] | None = None
    #: Which way a ``flat-face`` case's flat faces, as a world direction --
    #: ``bodies.FLAT_FACE_LOCAL`` turned and mirrored with the part. ``None`` otherwise.
    flat: tuple[float, float] | None = None

    @property
    def along(self) -> float:
        return self.size_x if self.axis == "x" else self.size_y

    @property
    def across(self) -> float:
        return self.size_y if self.axis == "x" else self.size_x

    @property
    def lead_bottom_z(self) -> float:
        """Where a lead ends: just past the solder-side copper, as a trimmed one does.

        Not at the copper: an end coplanar with the pad would z-fight it, and a lead you
        cannot see from underneath is one the solder side has no evidence of.
        """
        return -self.thickness - PAD_LIFT_MM - LEAD_TRIM_MM

    @property
    def surface(self) -> Surface:
        """How this part's material catches light. One table, two renderers: the 2D view
        derives its highlight from the same call."""
        return surface_for(self.style)


def _world_body(lookup: FootprintLookup, comp: Any, board: Board) -> _WorldBody | None:
    fp = lookup(comp.footprint_id)
    if fp is None:
        return None
    placement = placement_for(fp, board.pitch)

    def to_world(local_x: float, local_y: float) -> tuple[float, float]:
        tx, ty = transform_offset(local_x, local_y, comp.rotation, comp.mirrored)
        return (
            comp.anchor.col * board.pitch + tx,
            -(comp.anchor.row * board.pitch + ty),
        )

    x, y = to_world(placement.centre_x, placement.centre_y)
    # A quarter turn swaps which world axis each extent lies along; the extents themselves
    # are unchanged, and a sign flip from mirroring cannot affect a length.
    swapped = comp.rotation in (90, 270)
    size_x = placement.size_y if swapped else placement.size_x
    size_y = placement.size_x if swapped else placement.size_y
    axis = placement.axis
    if swapped:
        axis = "y" if axis == "x" else "x"

    polarity_local = polarity_pin_offset(fp, board.pitch)
    facing = wire_entry(fp)
    entry: tuple[float, float] | None = None
    if facing is not None:
        # The footprint frame counts rows downward and the world counts them up-negative,
        # the sign ``to_world`` applies to a position, applied here to a direction.
        turned_x, turned_y = transform_offset(facing[0], facing[1], comp.rotation, comp.mirrored)
        entry = (turned_x, -turned_y)
    screws: tuple[float, float] | None = None
    if fp.body.archetype == "screw-terminal-vertical":
        face_x, face_y = VERTICAL_TERMINAL_SCREW_FACE
        turned_x, turned_y = transform_offset(face_x, face_y, comp.rotation, comp.mirrored)
        screws = (turned_x, -turned_y)
    flat: tuple[float, float] | None = None
    if placement.silhouette == "flat-face":
        turned_x, turned_y = transform_offset(*FLAT_FACE_LOCAL, comp.rotation, comp.mirrored)
        flat = (turned_x, -turned_y)
    return _WorldBody(
        x=x,
        y=y,
        size_x=size_x,
        size_y=size_y,
        height=placement.height,
        axis=axis,
        style=style_for(fp, comp.value),
        # On a breadboard a lead stops in its clip, inside the plastic, instead of coming
        # through to be trimmed on a solder side the board does not have.
        thickness=CLIP_DEPTH_MM if is_breadboard(board) else board.thickness,
        pins=tuple(
            (hole.col * board.pitch, -hole.row * board.pitch)
            for _pin, hole in all_pin_holes(comp, fp)
        ),
        polarity=to_world(*polarity_local) if polarity_local is not None else None,
        # From the document's own value, so the bands cannot disagree with the netlist.
        bands=resistor_bands(fp, comp.value) or (),
        entry=entry,
        marking=_marking(fp, said(comp.value, fp, comp.symbol)),
        screws=screws,
        standing=upright_body_span(fp) if fp.body.archetype == "axial-upright" else None,
        flat=flat,
    )


#: Packages whose real parts carry their value in print: a relay's part number across its
#: top, a potentiometer's value stamped into its cover. Nothing else is printed, because
#: nothing else says anything the document knows -- a DIP's print is its manufacturer's.
PRINTED_ARCHETYPES = frozenset({"relay-box", "potentiometer"})


def _marking(fp: Footprint, value: str) -> str:
    """The print on a part: its value, from the document, as a real one carries it.

    Only a value the glyphs print whole (:func:`can_print`): any text with Qt to draw it,
    and ASCII alone without, where ``vtkVectorText`` would print "Röle 12V" as "Rle 12V" -- a
    wrong label, which is worse than none, and the board and the parts list still say what
    it is.
    """
    text = value.strip()
    if fp.body.archetype not in PRINTED_ARCHETYPES or not text:
        return ""
    return text if can_print(text) else ""


def _through_hole_pieces(
    body: _WorldBody,
    top_z: float,
    radius: float = LEAD_RADIUS_MM,
    blade: tuple[float, float] | None = None,
) -> list[_Piece]:
    """The part of every lead that goes down its hole, in ONE instanced actor.

    THE LEADS USED TO STOP IN MID-AIR. A resistor's wire ran horizontally to the pin
    position and ended there, a hand's breadth above the board at this scale, and a DIP
    had no pins at all -- so every part hovered over the holes it is supposed to be
    soldered into, which is the one thing this view exists to show. The lead now turns
    down at the pin, disappears into the hole (the bore is opaque, as a board is) and
    reappears trimmed on the solder side.

    Instanced rather than an actor per pin, for the reason the pad grid is: a 2x20 header
    has forty pins, and forty actors for one connector would cost more than every pad on
    the board.
    """
    bottom = body.lead_bottom_z
    height = top_z - bottom
    if height <= 0 or not body.pins:
        return []
    # ``blade`` is a flat pin rather than a round lead: a DIP and a header are stamped from
    # sheet, and a round pin on a DIP is the detail that makes a rendered package look like
    # a toy. A box needs no turning, so the instanced path takes it as it is.
    return [
        _Piece(
            source=_box(blade[0], blade[1], height)
            if blade is not None
            else _upright_cylinder(radius, height),
            rgb=LEAD_RGB,
            position=(0.0, 0.0, 0.0),
            material=TINNED,
            instances=tuple((pin_x, pin_y, bottom + height / 2) for pin_x, pin_y in body.pins),
        )
    ]


def _lead_pieces(
    body: _WorldBody, radius: float = LEAD_RADIUS_MM, *, raised: float = 0.0
) -> list[_Piece]:
    """Tinned wire from each pin to the body edge, and down through the hole from there.

    This is most of what makes a resistor read as a resistor: the horizontal run says the
    part is standing on its own leads, and the bend down at each end says which holes
    those leads are in. ``raised`` lifts the run with a barrel that stands off the board.
    """
    pieces: list[_Piece] = []
    half = body.along / 2
    z = min(body.across, 1.4) / 2 + _LIFT + raised
    for pin_x, pin_y in body.pins:
        if body.axis == "x":
            offset = pin_x - body.x
            if abs(offset) <= half + 0.05:
                continue
            run = abs(offset) - half
            centre = body.x + (half + run / 2) * (1 if offset > 0 else -1)
            pieces.append(
                _Piece(
                    source=_cylinder(radius, run, resolution=10),
                    rgb=LEAD_RGB,
                    position=(centre, pin_y, z),
                    orientation=_ALONG_X,
                    material=TINNED,
                )
            )
        else:
            offset = pin_y - body.y
            if abs(offset) <= half + 0.05:
                continue
            run = abs(offset) - half
            centre = body.y + (half + run / 2) * (1 if offset > 0 else -1)
            pieces.append(
                _Piece(
                    source=_cylinder(radius, run, resolution=10),
                    rgb=LEAD_RGB,
                    position=(pin_x, centre, z),
                    orientation=_ALONG_Y,
                    material=TINNED,
                )
            )
    # The drop is added for EVERY pin, including the ones with no horizontal run: a pin
    # under its own body still has to reach the hole it is in. It starts at the TOP of the
    # horizontal run rather than at its centreline, so its flat cap is buried inside that
    # tube and the corner reads as a bend rather than as two pieces meeting.
    return pieces + _through_hole_pieces(body, z + radius, radius)


def _axial_pieces(body: _WorldBody) -> list[_Piece]:
    """A cylinder lying on the board along its leads, with a band at the marked end.

    Covers resistors and DO-41/DO-35 diodes, which share this archetype and are told apart
    by polarity: a diode's band is its cathode stripe, and it is the difference between a
    working circuit and a dead one.
    """
    radius = body.across / 2
    raised = _axial_raise(body)
    z = radius + _LIFT + raised
    orientation = _ALONG_X if body.axis == "x" else _ALONG_Y
    surface = body.surface
    # A resistor's body is not a tin can: it is moulded with a shoulder at each end, and a
    # flat-ended cylinder is the single thing that made these read as machined blanks. The
    # barrel is shortened by what the two domes add back, so the part still measures the
    # length its footprint says it does.
    dome = min(radius * 0.55, body.along * 0.16)
    pieces = [
        _Piece(
            source=_cylinder(radius, body.along - 2 * dome),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, z),
            orientation=orientation,
            material=_material_of(surface),
        )
    ]
    for end in (-1.0, 1.0):
        along = 1.0 if body.axis == "x" else 0.0
        pieces.append(
            _Piece(
                source=_sphere(radius),
                rgb=_rgb(body.style.fill),
                position=_offset_along(body, end * (body.along / 2 - dome), z),
                # Squashed along the part's own axis, so the end is a shoulder rather than
                # a ball stuck on the end of a tube.
                scale=(
                    (dome / radius, 1.0, 1.0) if along else (1.0, dome / radius, 1.0)
                ),
                material=_material_of(surface),
            )
        )

    return pieces + _axial_markings(body) + _lead_pieces(body, raised=raised)


def _axial_raise(body: _WorldBody) -> float:
    """How far a lying barrel stands off the board: enough for its top to be the height
    the footprint gives -- the model's top (``footprints.MODEL_TOP_MM``), a DO-35 is 2.51 mm
    on legs 2 mm across -- and nothing for a height under its own diameter, which rests it
    on the board. The STEP envelope stands an axial part the same way."""
    return max(body.height - body.across, 0.0)


def _axial_markings(
    body: _WorldBody,
    barrel: tuple[float, float, float] | None = None,
    *,
    polarity_band: bool = True,
) -> list[_Piece]:
    """What is PRINTED on a lying cylinder: the colour code, or the cathode band.

    Separate from the body it is printed on because a borrowed mesh needs it too. A KiCad
    resistor is a bare beige barrel -- the library has no way to know what value a part is,
    and this application does (``bodies.resistor_bands`` reads the document's own value), so
    the shape comes from there and the marking from here. A diode without its band is worse
    than a diode drawn as a box: it is a part whose one distinguishing feature the picture
    has quietly dropped.
    """
    # ``barrel`` is the borrowed mesh's own (radius, centre height, length), because a
    # footprint describes a package family at its largest and a model is one part in it: a
    # 9 mm resistor's placement says 3.6 mm across where KiCad's DIN0309 is 3.2. Printed at
    # the footprint's size the bands stand off the barrel; printed at a size smaller than the
    # barrel they are INSIDE it, which is not a subtle failure: they vanish.
    radius, z, along = barrel or (
        body.across / 2, body.across / 2 + _LIFT + _axial_raise(body), body.along
    )
    orientation = _ALONG_X if body.axis == "x" else _ALONG_Y
    pieces: list[_Piece] = []
    # Same layout as the 2D view draws: three bands in the near half and the tolerance band
    # at the far end, because that asymmetry is what says which way round to read them.
    for index, colour in enumerate(body.bands):
        fraction = 0.16 + index * 0.15 if index < len(body.bands) - 1 else 0.80
        pieces.append(
            _Piece(
                source=_cylinder(radius * 1.03, along * 0.11, resolution=20),
                rgb=_rgb(colour),
                position=_offset_along(body, (fraction - 0.5) * along, z),
                orientation=orientation,
                material=CERAMIC,
            )
        )

    if body.polarity is not None and polarity_band:
        # A band at the end nearest the marked pin, standing very slightly proud so it is
        # visible against the body rather than fighting it for the same pixels.
        band_width = max(along * 0.16, 0.5)
        offset = (along / 2 - band_width) * _towards(body, body.polarity)
        pieces.append(
            _Piece(
                source=_cylinder(radius * 1.04, band_width),
                rgb=_rgb(body.style.accent),
                position=_offset_along(body, offset, z),
                orientation=orientation,
                material=CERAMIC,
            )
        )
    return pieces


def _axial_upright_pieces(body: _WorldBody) -> list[_Piece]:
    """A resistor or a diode stood on end over one of its holes.

    The barrel stands where ``footprints.upright_body_span`` says, off the board by its
    standoff, with the same moulded shoulders as the lying one; its near lead goes straight
    down into the hole under it, and its far lead rises past the top, bends over and comes
    down into the other hole -- as tall as ``body_height``, which is what DRC measured. The
    print is the lying part's, turned upright: the colour code read from the top down, and
    a diode's band at whichever end the cathode is, which on a part standing on its cathode
    is the bottom.
    """
    bottom, top = body.standing or (0.0, body.height)
    radius = body.across / 2
    length = max(top - bottom, 2 * radius)
    centre_z = _LIFT + (bottom + top) / 2
    surface = body.surface
    dome = min(radius * 0.55, length * 0.16)
    pieces = [
        _Piece(
            source=_cylinder(radius, length - 2 * dome),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, centre_z),
            orientation=_ALONG_Z,
            material=_material_of(surface),
        )
    ]
    for end in (-1.0, 1.0):
        pieces.append(
            _Piece(
                source=_sphere(radius),
                rgb=_rgb(body.style.fill),
                position=(body.x, body.y, centre_z + end * (length / 2 - dome)),
                scale=(1.0, 1.0, dome / radius),
                material=_material_of(surface),
            )
        )
    pieces.extend(_upright_markings(body, (radius, centre_z, length)))

    under = tuple(pin for pin in body.pins if _over_body(body, pin))
    pieces.extend(_through_hole_pieces(replace(body, pins=under), _LIFT + bottom + dome))
    crown = _LIFT + body.height - LEAD_RADIUS_MM
    for pin_x, pin_y in body.pins:
        if _over_body(body, (pin_x, pin_y)):
            continue
        path = [
            (body.x, body.y, _LIFT + top - dome),
            (body.x, body.y, crown),
            (pin_x, pin_y, crown),
            (pin_x, pin_y, body.lead_bottom_z),
        ]
        bend = min(WIRE_BEND_RADIUS_MM, math.hypot(pin_x - body.x, pin_y - body.y) / 2)
        pieces.append(
            _Piece(
                source=_tube_source(_rounded(path, bend), LEAD_RADIUS_MM),
                rgb=LEAD_RGB,
                position=(0.0, 0.0, 0.0),
                material=TINNED,
            )
        )
    return pieces


def _over_body(body: _WorldBody, point: tuple[float, float]) -> bool:
    """Whether a pin is the one a standing axial body is over."""
    return math.hypot(point[0] - body.x, point[1] - body.y) <= 0.05


def _upright_markings(
    body: _WorldBody,
    barrel: tuple[float, float, float],
    *,
    polarity_band: bool = True,
) -> list[_Piece]:
    """What is PRINTED on a standing barrel: the lying part's print turned upright -- the
    colour code read from the top down, and a diode's band at whichever end the cathode is,
    which on a part standing on its cathode is the bottom.

    ``barrel`` is (radius, centre height, length), as ``_axial_markings`` takes a lying one:
    the generated barrel's, or a borrowed mesh's own (``_standing_barrel_of``), because KiCad's
    barrel and the footprint's need not be one size and bands printed inside a barrel vanish.
    ``polarity_band`` is off where the mesh carries its own band (see ``_pieces_for``).
    """
    radius, centre_z, length = barrel
    pieces: list[_Piece] = []
    for index, colour in enumerate(body.bands):
        fraction = 0.16 + index * 0.15 if index < len(body.bands) - 1 else 0.80
        pieces.append(
            _Piece(
                source=_cylinder(radius * 1.03, length * 0.11, resolution=20),
                rgb=_rgb(colour),
                position=(body.x, body.y, centre_z + (0.5 - fraction) * length),
                orientation=_ALONG_Z,
                material=CERAMIC,
            )
        )
    if body.polarity is not None and polarity_band:
        band_width = max(length * 0.16, 0.5)
        down = -1.0 if _over_body(body, body.polarity) else 1.0
        pieces.append(
            _Piece(
                source=_cylinder(radius * 1.04, band_width),
                rgb=_rgb(body.style.accent),
                position=(body.x, body.y, centre_z + down * (length / 2 - band_width)),
                orientation=_ALONG_Z,
                material=CERAMIC,
            )
        )
    return pieces


def _can_pieces(body: _WorldBody) -> list[_Piece]:
    """An upright cylinder: electrolytic can or potentiometer.

    An electrolytic gets its polarity stripe down the side nearest the negative lead. On a
    real part that stripe is the only thing distinguishing the two ends, and reversing an
    electrolytic is the classic way to make one vent.
    """
    radius = min(body.size_x, body.size_y) / 2
    pieces = [
        _Piece(
            source=_cylinder(radius, body.height, resolution=48),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, body.height / 2 + _LIFT),
            orientation=_ALONG_Z,
            material=SLEEVE,
        ),
        # The crimped rim at the top, where the sleeve is folded over the can. A thin
        # bright ring and nothing more: this was a WHITE DISC across the whole top, and
        # the two capacitors on a board then read as screw heads -- the first person to
        # see it called them mounting holes.
        _Piece(
            source=_cylinder(radius, 0.22, resolution=48),
            rgb=_lit(body.style.fill, 1.5),
            position=(body.x, body.y, body.height + _LIFT - 0.11),
            orientation=_ALONG_Z,
            material=STEEL,
        ),
        # The top itself is the sleeve, as it is on the real part.
        _Piece(
            source=_cylinder(radius * 0.93, 0.24, resolution=48),
            rgb=_lit(body.style.fill, 1.12),
            position=(body.x, body.y, body.height + _LIFT - 0.1),
            orientation=_ALONG_Z,
            material=SLEEVE,
        ),
    ]
    # The vent, scored into that top rather than printed on it: two shallow grooves, which
    # is what a radial can carries and what it splits along when one lets go.
    for across in (False, True):
        pieces.append(
            _Piece(
                source=(
                    _box(radius * 1.45, radius * 0.1, 0.1)
                    if across
                    else _box(radius * 0.1, radius * 1.45, 0.1)
                ),
                rgb=_lit(body.style.fill, 0.55),
                position=(body.x, body.y, body.height + _LIFT - 0.02),
                material=SLEEVE,
            )
        )
    if body.polarity is not None:
        # The stripe marks the end AWAY from pin 1: pin 1 is the positive lead, so the printed
        # band belongs on the negative side.
        #
        # Thin RADIALLY and wide tangentially, sitting just inside the can's surface, so it
        # reads as printing on the side. A square slab, which is what this was, stuck out of
        # the cylinder as a separate bolted-on block.
        direction = -_towards(body, body.polarity)
        thickness = radius * 0.22
        tangential = radius * 1.05
        source = (
            _box(thickness, tangential, body.height * 0.9)
            if body.axis == "x"
            else _box(tangential, thickness, body.height * 0.9)
        )
        pieces.append(
            _Piece(
                source=source,
                rgb=_rgb(body.style.accent),
                position=_offset_along(
                    body, direction * (radius - thickness * 0.45), body.height / 2 + _LIFT
                ),
                material=INK,
            )
        )
        # And across the top, which is what shows from above: the band view2d inks across
        # the same can, ``ELECTROLYTIC_STRIPE_SHARE`` of its diameter in from the minus side,
        # on the sleeve's top inside the crimped rim. Down the side alone, the stripe faced
        # away from the camera on half the boards and the can said nothing.
        if body.axis == "x":
            heading = 0.0 if direction > 0 else 180.0
        else:
            heading = 90.0 if direction > 0 else 270.0
        top = body.height + _LIFT + 0.02
        pieces.append(
            _Piece(
                source=_slab(
                    _circle_segment(
                        radius * 0.93, radius * (1.0 - 2 * ELECTROLYTIC_STRIPE_SHARE), heading
                    ),
                    top,
                    top + 0.02,
                ),
                rgb=_rgb(body.style.accent),
                position=(body.x, body.y, 0.0),
                material=SLEEVE,
            )
        )
    # Under the can, so only the hole and the solder side ever show them -- which is
    # exactly where a radial capacitor's legs are.
    return pieces + _through_hole_pieces(body, _LIFT + 0.15)


def _circle_segment(radius: float, chord: float, heading_deg: float) -> list[tuple[float, float]]:
    """The part of a circle of ``radius`` round the origin beyond a chord ``chord`` from its
    centre, towards ``heading_deg``, as a counter-clockwise ring."""
    half = math.acos(max(-1.0, min(1.0, chord / radius)))
    steps = 16
    return [
        (
            radius * math.cos(math.radians(heading_deg) - half + 2 * half * step / steps),
            radius * math.sin(math.radians(heading_deg) - half + 2 * half * step / steps),
        )
        for step in range(steps + 1)
    ]


def _disc_pieces(body: _WorldBody) -> list[_Piece]:
    """A ceramic disc standing on edge -- a LENS, not a coin.

    The dipped case is thicker in the middle and thins to a rounded edge, and a flat
    cylinder with a sharp rim was the single thing that made these read as washers stood
    up on the board. A sphere squashed across the leads is the shape, and costs the same
    one solid.
    """
    diameter = body.along
    thickness = body.across
    squash = max(thickness / diameter, 0.08)
    return [
        _Piece(
            source=_sphere(diameter / 2, resolution=32),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, diameter / 2 + _LIFT),
            # Flattened across the leads: the disc's faces look sideways, which is how one
            # is fitted and why two of them side by side need the room they do.
            scale=(1.0, squash, 1.0) if body.axis == "x" else (squash, 1.0, 1.0),
            material=CERAMIC,
        ),
        *_lead_pieces(body),
    ]


def _film_pieces(body: _WorldBody) -> list[_Piece]:
    """A box film capacitor: a slab with ROUNDED ENDS, which is what a dipped case is.

    A bare cuboid was the worst model in the library -- an orange brick sitting on the
    board with nothing about it that said capacitor. The ends are half-round in plan, so
    the case is a stadium prism: one box and two upright cylinders.
    """
    surface = body.surface
    fill = _rgb(body.style.fill)
    radius = body.across / 2
    middle = max(body.along - 2 * radius, body.along * 0.1)
    pieces = [
        _Piece(
            source=(
                _moulded_box(middle, body.across, body.height)
                if body.axis == "x"
                else _moulded_box(body.across, middle, body.height)
            ),
            rgb=fill,
            position=(body.x, body.y, body.height / 2 + _LIFT),
            material=_material_of(surface),
        )
    ]
    for end in (-1.0, 1.0):
        pieces.append(
            _Piece(
                source=_cylinder(radius, body.height, resolution=20),
                rgb=fill,
                position=_offset_along(
                    body, end * (body.along / 2 - radius), body.height / 2 + _LIFT
                ),
                orientation=_ALONG_Z,
                material=_material_of(surface),
            )
        )
    return pieces + _lead_pieces(body)


def _dip_pieces(body: _WorldBody) -> list[_Piece]:
    """A plastic package with a pin-1 dot, which is the only thing telling you which way
    round the chip goes."""
    pieces = [
        _Piece(
            source=_moulded_box(body.size_x, body.size_y, body.height),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, body.height / 2 + _LIFT),
            material=MOULDED,
        )
    ]
    if body.polarity is not None:
        dot_r = min(body.size_x, body.size_y) * 0.055
        # Pulled in from the corner so the dot sits on the package rather than over its edge.
        dot_x = body.x + (body.polarity[0] - body.x) * 0.62
        dot_y = body.y + (body.polarity[1] - body.y) * 0.62
        pieces.append(
            _Piece(
                # A DIMPLE pressed into the plastic, which is what it is: the accent
                # colour at nearly a tenth of the package made it a headlamp, and the one
                # marking on the part came out looking like a component of its own.
                source=_cylinder(dot_r, 0.24, resolution=14),
                rgb=_lit(body.style.fill, 0.55),
                position=(dot_x, dot_y, body.height + _LIFT - 0.06),
                orientation=_ALONG_Z,
                material=MOULDED,
            )
        )
        # AND the notch at the pin-1 end, which is the marking people actually use: the
        # dot goes under a label often enough that a chip is oriented by the semicircle
        # moulded into the end of the package. Cut into the end rather than printed on it,
        # so it reads from the side as well as from above.
        notch_r = min(body.across * 0.22, body.along * 0.12)
        pieces.append(
            _Piece(
                source=_cylinder(notch_r, body.height * 0.9, resolution=18),
                # Darker than the package, or a notch cut into black plastic is invisible
                # against black plastic -- which is what the first attempt drew.
                rgb=_lit(body.style.fill, 0.45),
                position=_offset_along(
                    body,
                    _towards(body, body.polarity) * body.along / 2,
                    body.height / 2 + _LIFT,
                ),
                orientation=_ALONG_Z,
                material=MOULDED,
            )
        )
    # From half way up the package, because a DIP's rows are wider than its body: the pins
    # run down the OUTSIDE of the two long sides, which is what they do on the real part
    # and what tells you at a glance which way the package is turned. Flat, because a DIP's
    # pins are stamped from sheet and a round one reads as a model of a chip.
    blade = (0.5, 0.26) if body.axis == "x" else (0.26, 0.5)
    return pieces + _through_hole_pieces(body, body.height / 2 + _LIFT, blade=blade)


def _to92_pieces(body: _WorldBody) -> list[_Piece]:
    """The D-shaped case, with the flat face the legs are read against.

    It was a squashed cylinder, which is an ellipse: no flat, so nothing on the part said
    which way round it goes -- and getting a transistor round the wrong way is the classic
    way to spend an evening.

    The D is ``bodies.flat_face_profile``, the one the 2D view draws, and the flat faces
    ``body.flat``: local +y, where the borrowed KiCad model has it. It used to be chosen from
    the pin axis alone, which put it on the wrong side at 0 and 270 degrees -- a fallback
    drawn backwards from the mesh it stands in for.
    """
    profile = flat_face_profile(body.size_x, body.size_y)
    towards_x, towards_y = body.flat if body.flat is not None else FLAT_FACE_LOCAL
    return [
        _Piece(
            source=_d_prism(profile.radius, profile.flat, body.height),
            rgb=_rgb(body.style.fill),
            position=(
                body.x + profile.shift * towards_x,
                body.y + profile.shift * towards_y,
                body.height / 2 + _LIFT,
            ),
            # The profile is built with its flat towards +y; this turns +y onto ``flat``.
            orientation=(0.0, 0.0, math.degrees(math.atan2(-towards_x, towards_y))),
            material=MOULDED,
        ),
        *_lead_pieces(body),
    ]


def _to220_pieces(body: _WorldBody) -> list[_Piece]:
    """Plastic case with the metal tab above it -- the tab is what decides whether the part
    clears its neighbours and whether it can be bolted to a heatsink."""
    plastic_h = body.height * 0.62
    tab_h = body.height - plastic_h
    # The tab is a sheet of metal the plastic is moulded AROUND, so it is thin and it is
    # flush with the back face -- not a slab the width of the package sitting on top of it,
    # which is what this was and what made a TO-220 read as a two-tone brick. Which face is
    # the back does not matter electrically; that it has one does, because that is the side
    # a heatsink bolts to.
    tab_thickness = min(body.across * 0.22, 1.4)
    back = (body.across - tab_thickness) / 2
    offset_x, offset_y = (0.0, back) if body.axis == "x" else (back, 0.0)
    hole_r = min(body.across, body.along) * 0.16
    return [
        _Piece(
            source=_moulded_box(body.size_x, body.size_y, plastic_h),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, plastic_h / 2 + _LIFT),
            material=MOULDED,
        ),
        _Piece(
            source=(
                _box(body.size_x, tab_thickness, tab_h)
                if body.axis == "x"
                else _box(tab_thickness, body.size_y, tab_h)
            ),
            rgb=_rgb(body.style.accent),
            position=(body.x + offset_x, body.y + offset_y, plastic_h + tab_h / 2 + _LIFT),
            material=STEEL,
        ),
        # The bolt hole, as a dark disc through the tab rather than a hole cut in it: this
        # is a 3 mm feature on a vertical face, where the board's own holes are the surface
        # you spend the whole time looking at. It says the part can be bolted down, which
        # is the fact a height check cares about.
        _Piece(
            source=_cylinder(hole_r, tab_thickness * 1.4, resolution=16),
            rgb=_lit(body.style.accent, 0.3),
            position=(
                body.x + offset_x,
                body.y + offset_y,
                plastic_h + tab_h * 0.62 + _LIFT,
            ),
            orientation=_ALONG_Y if body.axis == "x" else _ALONG_X,
            material=STEEL,
        ),
        *_through_hole_pieces(body, _LIFT + 0.15),
    ]


def _led_pieces(body: _WorldBody) -> list[_Piece]:
    """A cylindrical lens with a domed top, lit like a lens rather than a case."""
    radius = min(body.size_x, body.size_y) / 2
    barrel_h = max(body.height - radius, radius * 0.4)
    lens = _rgb(body.style.fill)
    # From ``style.lens`` rather than from numbers written here: the flag was documented as
    # a shading hint for both views and read by neither, so a lens was lit like a slightly
    # glossy plastic case. A LED that does not look lit does not look like a LED.
    surface = body.surface
    pieces = [
        _Piece(
            source=_cylinder(radius, barrel_h, resolution=36),
            rgb=lens,
            position=(body.x, body.y, barrel_h / 2 + _LIFT),
            orientation=_ALONG_Z,
            material=_material_of(surface),
        ),
        _Piece(
            source=_sphere(radius),
            rgb=lens,
            position=(body.x, body.y, barrel_h + _LIFT),
            material=_material_of(surface),
        ),
        # The flange at the base is the flat that marks the cathode on a real LED.
        _Piece(
            source=_cylinder(radius * 1.12, radius * 0.22, resolution=24),
            rgb=lens,
            position=(body.x, body.y, radius * 0.11 + _LIFT),
            orientation=_ALONG_Z,
            material=_material_of(surface),
        ),
    ]
    return pieces + _lead_pieces(body)


def _header_pieces(body: _WorldBody) -> list[_Piece]:
    """Black moulding with a gold pin standing up over each hole.

    The pins are INSTANCED into one glyph rather than given an actor each. A 2x20 header has
    forty of them, and a board with a few such headers would otherwise add more actors than
    the entire 2400-pad grid does -- the grid is instanced for exactly this reason.
    """
    moulding_h = min(body.height * 0.3, 2.6)
    pin_h = body.height - moulding_h
    return [
        _Piece(
            source=_moulded_box(body.size_x, body.size_y, moulding_h),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, moulding_h / 2 + _LIFT),
            material=MOULDED,
        ),
        _Piece(
            source=_box(0.64, 0.64, pin_h),
            rgb=_rgb(body.style.accent),
            position=(0.0, 0.0, 0.0),
            material=PLATED,
            instances=tuple(
                (pin_x, pin_y, moulding_h + pin_h / 2 + _LIFT) for pin_x, pin_y in body.pins
            ),
        ),
        # The same pin continues below the moulding and through the board, which is what
        # is soldered -- the part standing above it is only the half you can see. Square,
        # because that is what the pin above the moulding already is.
        *_through_hole_pieces(body, _LIFT + 0.15, blade=(0.64, 0.64)),
    ]


#: A female header's mouth, and the depth its black is drawn at on the face it opens in.
SOCKET_MOUTH_MM = 1.0
_MOUTH_SKIN_MM = 0.06
#: A header's pin, square, as stamped.
_HEADER_PIN_MM = 0.64


def _socket_pieces(body: _WorldBody) -> list[_Piece]:
    """A female header standing: all moulding, the whole height, with a square mouth over
    every pin and the contact a glint of gold down in it. Built as a pin header, it was a
    third of the plastic with gold pins standing out of it -- the one thing a socket is not.
    """
    top = body.height + _LIFT
    glint = SOCKET_MOUTH_MM * 0.34
    return [
        _Piece(
            source=_moulded_box(body.size_x, body.size_y, body.height),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, body.height / 2 + _LIFT),
            material=MOULDED,
        ),
        _Piece(
            source=_box(SOCKET_MOUTH_MM, SOCKET_MOUTH_MM, _MOUTH_SKIN_MM),
            rgb=(0.02, 0.02, 0.025),
            position=(0.0, 0.0, 0.0),
            material=MOULDED,
            instances=tuple((x, y, top + _MOUTH_SKIN_MM / 2) for x, y in body.pins),
        ),
        _Piece(
            source=_box(glint, glint, _MOUTH_SKIN_MM),
            rgb=_rgb(body.style.accent),
            position=(0.0, 0.0, 0.0),
            material=PLATED,
            instances=tuple((x, y, top + _MOUTH_SKIN_MM * 1.5) for x, y in body.pins),
        ),
        *_through_hole_pieces(body, _LIFT + 0.15, blade=(_HEADER_PIN_MM, _HEADER_PIN_MM)),
    ]


def right_angle_direction(body: _WorldBody) -> tuple[float, float]:
    """Which way a right-angle part lies, as a world axis: from its pins towards its body.

    Read off the body rather than the part's rotation, because ``body_extent`` already put
    the body past the last row however the part is turned or mirrored -- the same box DRC
    measures -- so the direction from the pins' middle to the body's middle is the answer
    for every placement, on either face.
    """
    if not body.pins:
        return (0.0, -1.0)
    mid_x = sum(x for x, _ in body.pins) / len(body.pins)
    mid_y = sum(y for _, y in body.pins) / len(body.pins)
    dx, dy = body.x - mid_x, body.y - mid_y
    if abs(dx) >= abs(dy):
        return (1.0 if dx >= 0 else -1.0, 0.0)
    return (0.0, 1.0 if dy >= 0 else -1.0)


def _right_angle_pieces(body: _WorldBody, *, female: bool) -> list[_Piece]:
    """A right-angle header or socket: its legs up out of their holes and bent over, the
    moulding lying on its side past the last row, and a header's pins on through it.

    Each row of legs bends at its own level -- the row nearest the moulding lowest, a
    pitch apart, as the strip is moulded -- so a 2-row part's back row arches over the
    front one. The lengths come from ``RIGHT_ANGLE_REACH_MM``, the numbers DRC's body is
    made of, so the solid and the box agree.
    """
    if not body.pins:
        return []
    body_from, body_to, pin_reach = RIGHT_ANGLE_REACH_MM["pin-socket-ra" if female else "pin-header-ra"]
    ux, uy = right_angle_direction(body)

    def along(x: float, y: float) -> float:
        return x * ux + y * uy

    along_x = ux != 0.0
    last = max(along(x, y) for x, y in body.pins)
    rows = sorted({round(along(x, y), 6) for x, y in body.pins}, reverse=True)
    level_h = body.height / len(rows)
    across_size = body.size_y if along_x else body.size_x
    across_centre = body.y if along_x else body.x

    def at(along_at: float, across_at: float, z: float) -> tuple[float, float, float]:
        sign = ux if along_x else uy
        a = along_at * sign
        return (a, across_at, z) if along_x else (across_at, a, z)

    def sized(along_len: float, across_len: float, height: float) -> Any:
        return _box(along_len, across_len, height) if along_x else _box(across_len, along_len, height)

    moulding_len = body_to - body_from
    moulding = _moulded_box(
        moulding_len if along_x else across_size,
        across_size if along_x else moulding_len,
        body.height,
    )
    pieces = [
        _Piece(
            source=moulding,
            rgb=_rgb(body.style.fill),
            position=at(last + (body_from + body_to) / 2, across_centre, body.height / 2 + _LIFT),
            material=MOULDED,
        )
    ]
    pin = _HEADER_PIN_MM
    gold = _rgb(body.style.accent)
    end = last + (pin_reach if not female else body_from + pin)
    for level, row in enumerate(rows):
        z = (level + 0.5) * level_h
        here = [(x, y) for x, y in body.pins if abs(along(x, y) - row) < 1e-3]
        acrosses = [y if along_x else x for x, y in here]
        # Up out of the hole to the bend.
        pieces.append(
            _Piece(
                source=_box(pin, pin, z + pin / 2),
                rgb=gold,
                position=(0.0, 0.0, 0.0),
                material=PLATED,
                instances=tuple((x, y, (z + pin / 2) / 2 + _LIFT) for x, y in here),
            )
        )
        # Over from the bend, into the moulding -- and, for a header, out the far side.
        length = end - (row - pin / 2)
        centre = (row - pin / 2 + end) / 2
        pieces.append(
            _Piece(
                source=sized(length, pin, pin),
                rgb=gold,
                position=(0.0, 0.0, 0.0),
                material=PLATED,
                instances=tuple(at(centre, a, z + _LIFT) for a in acrosses),
            )
        )
        if female:
            face = last + body_to + _MOUTH_SKIN_MM / 2
            pieces.append(
                _Piece(
                    source=sized(_MOUTH_SKIN_MM, SOCKET_MOUTH_MM, SOCKET_MOUTH_MM),
                    rgb=(0.02, 0.02, 0.025),
                    position=(0.0, 0.0, 0.0),
                    material=MOULDED,
                    instances=tuple(at(face, a, z + _LIFT) for a in acrosses),
                )
            )
    pieces.extend(_through_hole_pieces(body, _LIFT + 0.15, blade=(pin, pin)))
    return pieces


def _box_header_pieces(body: _WorldBody) -> list[_Piece]:
    """A shroud of four walls on a floor, gold pins standing in it, and the key slot.

    The slot is the part's whole reason to exist next to a plain header, so it is CUT: the
    wall on the pin-1 row is two pieces with a gap between them. Which wall that is comes
    from the pins themselves -- pin 1 and pin 2 are the pair in the first column, so the
    direction from pin 2 to pin 1 points at the keyed wall however the part is turned.
    """
    floor_h = 1.2
    wall = min(body.size_x, body.size_y) * 0.12
    slot = 4.5
    pieces: list[_Piece] = [
        _Piece(
            source=_moulded_box(body.size_x, body.size_y, floor_h),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, floor_h / 2 + _LIFT),
            material=MOULDED,
        )
    ]
    wall_h = body.height - floor_h
    z = floor_h + wall_h / 2 + _LIFT
    keyed_axis, keyed_sign = "y", -1.0
    if len(body.pins) >= 2:
        dx = body.pins[0][0] - body.pins[1][0]
        dy = body.pins[0][1] - body.pins[1][1]
        keyed_axis = "x" if abs(dx) > abs(dy) else "y"
        keyed_sign = (1.0 if dx > 0 else -1.0) if keyed_axis == "x" else (1.0 if dy > 0 else -1.0)
    for axis in ("x", "y"):
        for sign in (-1.0, 1.0):
            # A wall along the part's other axis, at this side.
            length = body.size_y if axis == "x" else body.size_x
            cx = body.x + (sign * (body.size_x - wall) / 2 if axis == "x" else 0.0)
            cy = body.y + (sign * (body.size_y - wall) / 2 if axis == "y" else 0.0)
            keyed = axis == keyed_axis and sign == keyed_sign
            spans = (
                ((-length / 2, -slot / 2), (slot / 2, length / 2)) if keyed else ((-length / 2, length / 2),)
            )
            for start, end in spans:
                piece_len = end - start
                middle = (start + end) / 2
                size = (wall, piece_len) if axis == "x" else (piece_len, wall)
                offset = (0.0, middle) if axis == "x" else (middle, 0.0)
                pieces.append(
                    _Piece(
                        source=_moulded_box(size[0], size[1], wall_h),
                        rgb=_rgb(body.style.fill),
                        position=(cx + offset[0], cy + offset[1], z),
                        material=MOULDED,
                    )
                )
    pin_h = body.height - 1.5
    pieces.append(
        _Piece(
            source=_box(0.64, 0.64, pin_h),
            rgb=_rgb(body.style.accent),
            position=(0.0, 0.0, 0.0),
            material=PLATED,
            instances=tuple((pin_x, pin_y, pin_h / 2 + _LIFT) for pin_x, pin_y in body.pins),
        )
    )
    return pieces + _through_hole_pieces(body, _LIFT + 0.15, blade=(0.64, 0.64))


def _screw_terminal_pieces(body: _WorldBody) -> list[_Piece]:
    """A block with a screw head per way, so the wire entries are where they look."""
    pieces = [
        _Piece(
            source=_moulded_box(body.size_x, body.size_y, body.height),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, body.height / 2 + _LIFT),
            material=GLOSS,
        )
    ]
    head_r = min(body.across * 0.28, 1.6)
    for pin_x, pin_y in body.pins:
        pieces.append(
            _Piece(
                source=_cylinder(head_r, 0.5, resolution=14),
                rgb=_rgb(body.style.accent),
                # Standing PROUD of the top by _DECAL_PROUD_MM. It used to sit with its top
                # exactly in the block's top face, and two coplanar faces are drawn in
                # whichever order the depth buffer happens to resolve them -- the grey and
                # white blotches a real board showed on every generated terminal. Rendering
                # only: the height rule and the case check read the footprint, not this.
                position=(pin_x, pin_y, body.height + _LIFT - 0.25 + _DECAL_PROUD_MM),
                orientation=_ALONG_Z,
                material=STEEL,
            )
        )
    pieces += _wire_entry_pieces(body)
    return pieces + _through_hole_pieces(body, _LIFT + 0.15)


#: The openings on a generated terminal's entry face: how wide along the row, how deep into
#: the block, how tall, and where their centre sits. From the Phoenix MKDS mesh the borrowed
#: terminals use, whose wire channel runs in at 2.4-5.1 mm on a 13.8 mm block -- so a
#: terminal drawn without a mesh points its mouth the same way, at about the same height,
#: as one drawn with it.
_ENTRY_WIDTH_MM = 1.6
_ENTRY_DEPTH_MM = 0.8
_ENTRY_HEIGHT_MM = 2.4
_ENTRY_CENTRE_Z_MM = 3.75

#: How far a mark drawn on a generated body -- a screw head, a wire opening -- stands out of
#: the face it is on. Not a hair: with the view's near plane pulled in close the depth
#: buffer cannot tell 0.02 mm from coplanar, and a mark it cannot separate from its face
#: comes out as blotches that change as the view turns. A tenth and a half of a millimetre
#: is invisible as a step at any zoom this view reaches and is always resolved.
_DECAL_PROUD_MM = 0.15


def _wire_entry_pieces(body: _WorldBody) -> list[_Piece]:
    """A dark opening per way, on the face ``footprints.wire_entry`` says the wires use.

    Standing ``_DECAL_PROUD_MM`` out of the face rather than a hair (0.02 mm, which the
    depth buffer could not separate from the face), so it does not fight the block's own
    face for the same pixels.
    """
    if body.entry is None:
        return []
    ex, ey = body.entry
    along_x = abs(ex) < abs(ey)  # the openings run along the pin row, across the entry
    size = (
        (_ENTRY_WIDTH_MM, _ENTRY_DEPTH_MM, _ENTRY_HEIGHT_MM)
        if along_x
        else (_ENTRY_DEPTH_MM, _ENTRY_WIDTH_MM, _ENTRY_HEIGHT_MM)
    )
    half_across = (body.size_y if along_x else body.size_x) / 2
    reach = half_across - _ENTRY_DEPTH_MM / 2 + _DECAL_PROUD_MM
    z = min(_ENTRY_CENTRE_Z_MM, body.height * 0.4) + _LIFT
    return [
        _Piece(
            source=_moulded_box(*size),
            rgb=_rgb("#121212"),
            position=(pin_x + ex * reach, pin_y + ey * reach, z),
            material=GLOSS,
        )
        for pin_x, pin_y in body.pins
    ]


#: Which long face of a vertical terminal's plug its screws are on, in the footprint's frame:
#: the face a side-entry terminal's mouth is on (``footprints.WIRE_ENTRY_BY_ARCHETYPE``), so a
#: terminal swapped for the other kind keeps its working side where it was -- turned to face
#: clear board for its wires, it now faces clear board for a screwdriver. The document does
#: not say which way the plug was put in; this is a convention, and the only rule anything
#: checks about the part (its envelope) is the same either way.
VERTICAL_TERMINAL_SCREW_FACE: tuple[float, float] = (0.0, 1.0)

# THE HEADER, measured on KiCad's Phoenix MSTBVA 2,5/N-G-5,08 model -- the slices
# ``partmodels.vertical_header_models`` draw, and the sizes the fallback is drawn from. In the
# plug's own frame: ``c`` runs across the row towards the screw face, so the model's +y (the
# side with the locking lip) is -c.
#: Its top, where the plug's body comes to rest.
_VERTICAL_HEADER_HEIGHT_MM = 12.0
#: Its outside across the row, lip included, and how far it reaches past the end pins.
_VERTICAL_HEADER_BACK_MM = -4.8
_VERTICAL_HEADER_FRONT_MM = 3.8
_VERTICAL_HEADER_END_MM = 3.54
#: The pocket the plug's foot goes into: across, past the end pins, and its floor.
_VERTICAL_CAVITY_BACK_MM = -3.1
_VERTICAL_CAVITY_FRONT_MM = 2.8
_VERTICAL_CAVITY_END_MM = 2.74
_VERTICAL_CAVITY_FLOOR_MM = 3.5

# THE PLUG, from Phoenix's MSTB 2,5/..-ST-5,08: a way every 5.08 mm, 18.3 mm from the face
# that mates to the face the wires go in at, 15 mm from the screw face to the back. Its foot
# fills the header's pocket and its body rests on the header's rim, so the two together stand
# 12 + (18.3 - 8.5) mm -- the 22 the footprint's envelope estimates. Across, 15 mm does not
# fit the envelope's 12, and the envelope is what DRC and the placer measure, so the body is
# drawn as wide as the envelope allows and no wider.
#: The groove between one way and the next, across the top, and how deep it is.
_PLUG_GROOVE_MM = 0.5
_PLUG_CAP_MM = 1.0
#: A wire entry: along the row, across it, and the funnel round its mouth. (Scalars, not a
#: pair: an upper-case pair of floats in this module is a MATERIAL, and a test says so.)
_PLUG_ENTRY_ALONG_MM = 3.4
_PLUG_ENTRY_ACROSS_MM = 3.2
_PLUG_FUNNEL_MM = 0.35
#: How far down the entry the clamp's cage is, and the wall of it seen from above.
_PLUG_CAGE_DEPTH_MM = 0.85
_PLUG_CAGE_WALL_MM = 0.5
#: The grip ribs on the back: how far they stand out and how tall each one is.
_PLUG_RIB_OUT_MM = 0.4
_PLUG_RIB_HEIGHT_MM = 0.6
#: A screw in the plug's face: the round pocket it sits in, its head, and how far up the
#: plug's body its axis is.
_PLUG_POCKET_RADIUS_MM = 1.75
_PLUG_SCREW_RADIUS_MM = 1.4
_PLUG_SCREW_HEIGHT = 0.45
#: The metal of a clamp and its screw: the grey KiCad's MKDS terminal block is drawn in, so a
#: vertical terminal and a side-entry one beside it are one family.
_TERMINAL_METAL_RGB = _hex_rgb("#a5a392", LEAD_RGB)
#: How far the screw face stands back from the envelope's edge: the marks on it (pocket, head,
#: slot) stand proud of the face, and the face is set back by what they stand out, so nothing
#: drawn passes the envelope.
_PLUG_FACE_SETBACK_MM = 0.45


def _framed_cap(
    outer: tuple[float, float],
    hole: tuple[float, float],
    hole_offset: float,
    height: float,
    chamfer: float,
    funnel: float,
    along_x: bool,
) -> vtk.vtkPolyData:
    """A block with a rectangular hole straight down through it -- one way of a plug's top,
    round its wire entry -- its outer top edge broken and the mouth of the hole funnelled.

    Built as six rings joined into one closed solid, because a box cannot be bored and the
    hole has to be one: a dark square printed on a face is what the entries were, and an
    entry with walls you see down into, and the clamp at the bottom of it, is what the eye
    reads as a terminal. ``outer`` and ``hole`` are (along the row, across it); the hole is
    ``hole_offset`` across from the block's centre. Centred on the origin like a box.
    """
    oa, oc = outer[0] / 2, outer[1] / 2
    ha, hc = hole[0] / 2, hole[1] / 2
    top, bottom = height / 2, -height / 2

    def ring(half_a: float, half_c: float, centre_c: float, z: float) -> list[tuple[float, float, float]]:
        corners = ((half_a, half_c), (-half_a, half_c), (-half_a, -half_c), (half_a, -half_c))
        out = []
        for a, c in corners:
            c += centre_c
            out.append((a, c, z) if along_x else (c, a, z))
        return out

    rings = [
        ring(oa, oc, 0.0, bottom),
        ring(oa, oc, 0.0, top - chamfer),
        ring(oa - chamfer, oc - chamfer, 0.0, top),
        ring(ha + funnel, hc + funnel, hole_offset, top),
        ring(ha, hc, hole_offset, top - funnel),
        ring(ha, hc, hole_offset, bottom),
    ]
    mesh = _Mesh()
    for index, low in enumerate(rings):
        high = rings[(index + 1) % len(rings)]
        for corner in range(4):
            nxt = (corner + 1) % 4
            mesh.polygon([low[corner], low[nxt], high[nxt], high[corner]])
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(mesh.data())
    normals.SetFeatureAngle(30.0)
    normals.ConsistencyOn()
    normals.AutoOrientNormalsOn()
    normals.SplittingOn()
    normals.Update()
    result: vtk.vtkPolyData = normals.GetOutput()
    return result


def _baked(source: Any, rotate_z: float) -> vtk.vtkPolyData:
    """``source`` turned about z once, into its own polydata: an instanced piece has no actor
    of its own to turn (see ``_upright_cylinder``)."""
    if hasattr(source, "Update"):
        source.Update()
        data = source.GetOutput()
    else:
        data = source
    turn = vtk.vtkTransform()
    turn.RotateZ(rotate_z)
    baked = vtk.vtkTransformFilter()
    baked.SetTransform(turn)
    baked.SetInputData(data)
    baked.Update()
    result: vtk.vtkPolyData = baked.GetOutput()
    return result


def _vertical_terminal_pieces(
    body: _WorldBody,
    comp: Any = None,
    header: tuple[PartModel, PartModel, PartModel] | None = None,
) -> list[_Piece]:
    """A pluggable terminal on a vertical header: KiCad's header, with the screw plug
    standing in it -- the wires go in from ABOVE, and the screws that clamp them are in the
    plug's side.

    It was one green box, then a box on a narrower box, and neither was a part anybody can
    buy. On a vertical header the plug stands on end: its foot fills the header's open
    pocket and its body rests on the header's rim, so there is no gap between the two and
    the header shows round the plug's foot. The plug's top is one framed cap per way with a
    groove between them; each wire entry is a real hole with a funnelled mouth and the
    clamp's metal cage down in it, as the side-entry block's entries are drawn; the screws
    are slotted heads in round pockets in the face; and the back carries the grip ribs a
    plug is pulled out by. Metal is the grey the side-entry block's clamps and screws are,
    the nylon the same table's green, so the two kinds read as one family on a board.

    The header is KiCad's (``header``, cut into ways like ``_terminal_block_pieces``); without
    the meshes it is drawn from the same measured sizes. Everything stays inside the
    envelope the footprint gives DRC: the marks on the screw face stand proud of a face set
    back by as much as they stand out.
    """
    count = len(body.pins)
    along_x = body.axis == "x"
    ua = (1.0, 0.0) if along_x else (0.0, 1.0)
    normal = body.screws if body.screws is not None else ((0.0, 1.0) if along_x else (1.0, 0.0))
    nx, ny = normal
    cx = sum(x for x, _y in body.pins) / count
    cy = sum(y for _x, y in body.pins) / count
    # Each pin's place along the row, from the row's centre.
    rows = sorted((px - cx) * ua[0] + (py - cy) * ua[1] for px, py in body.pins)
    pitch = (rows[-1] - rows[0]) / (count - 1) if count > 1 else 5.08

    def at(a: float, c: float, z: float) -> tuple[float, float, float]:
        return (cx + a * ua[0] + c * nx, cy + a * ua[1] + c * ny, z)

    def box(along: float, across: float, height: float, chamfer: float | None = None) -> Any:
        size = (along, across, height) if along_x else (across, along, height)
        if chamfer is None:
            return _box(*size)
        return _moulded_box(*size, chamfer=chamfer)

    fill = _rgb(body.style.fill)
    shade = _lit(body.style.fill, 0.22)
    groove_rgb = _lit(body.style.fill, 0.55)
    pieces: list[_Piece] = []

    # -- the header ------------------------------------------------------------------
    if header is not None and comp is not None and count >= 2:
        pieces += _terminal_block_pieces(body, header, comp)
        pieces += _through_hole_pieces(body, 0.0)
        rest = _VERTICAL_HEADER_HEIGHT_MM
    else:
        rest = min(_VERTICAL_HEADER_HEIGHT_MM, body.height * 0.55)
        length = rows[-1] - rows[0] + 2 * _VERTICAL_HEADER_END_MM
        inner = rows[-1] - rows[0] + 2 * _VERTICAL_CAVITY_END_MM
        header_rgb = _lit(body.style.fill, 0.86)
        floor = min(_VERTICAL_CAVITY_FLOOR_MM, rest / 2)
        walls = (
            # floor, back wall with its lip, front wall, two ends
            (0.0, _VERTICAL_HEADER_BACK_MM, _VERTICAL_HEADER_FRONT_MM, length, 0.0, floor),
            (0.0, _VERTICAL_HEADER_BACK_MM, _VERTICAL_CAVITY_BACK_MM, length, floor, rest),
            (0.0, _VERTICAL_CAVITY_FRONT_MM, _VERTICAL_HEADER_FRONT_MM, length, floor, rest),
        )
        for a, c0, c1, along, z0, z1 in walls:
            pieces.append(
                _Piece(
                    source=box(along, c1 - c0, z1 - z0, chamfer=CHAMFER_MM),
                    rgb=header_rgb,
                    position=at(a, (c0 + c1) / 2, (z0 + z1) / 2 + _LIFT),
                    material=GLOSS,
                )
            )
        for end in (-1.0, 1.0):
            pieces.append(
                _Piece(
                    source=box(_VERTICAL_HEADER_END_MM - _VERTICAL_CAVITY_END_MM,
                               _VERTICAL_CAVITY_FRONT_MM - _VERTICAL_CAVITY_BACK_MM, rest - floor),
                    rgb=header_rgb,
                    position=at(
                        end * (inner + length) / 4,
                        (_VERTICAL_CAVITY_FRONT_MM + _VERTICAL_CAVITY_BACK_MM) / 2,
                        (floor + rest) / 2 + _LIFT,
                    ),
                    material=GLOSS,
                )
            )
        pieces += _through_hole_pieces(body, _LIFT + 0.15)
        rest += _LIFT

    # -- the plug ---------------------------------------------------------------------
    top = body.height + (0.0 if header is not None and comp is not None else _LIFT)
    half = body.across / 2
    front = half - _PLUG_FACE_SETBACK_MM
    back = -half + _PLUG_RIB_OUT_MM
    plug_along = count * pitch - _PLUG_GROOVE_MM
    across = front - back
    middle = (front + back) / 2
    cap_z = top - _PLUG_CAP_MM

    # The foot, down in the header's pocket: hidden once it is in, and the reason the header
    # shows round the plug rather than under a slab standing on it.
    cavity_along = rows[-1] - rows[0] + 2 * _VERTICAL_CAVITY_END_MM - 0.3
    foot_across = _VERTICAL_CAVITY_FRONT_MM - _VERTICAL_CAVITY_BACK_MM - 0.3
    foot_low = min(_VERTICAL_CAVITY_FLOOR_MM + 0.5, rest - 1.0)
    pieces.append(
        _Piece(
            source=box(cavity_along, foot_across, rest - foot_low),
            rgb=fill,
            position=at(
                0.0,
                (_VERTICAL_CAVITY_FRONT_MM + _VERTICAL_CAVITY_BACK_MM) / 2,
                (foot_low + rest) / 2,
            ),
            material=GLOSS,
        )
    )
    # The body, from the header's rim to under the caps.
    pieces.append(
        _Piece(
            source=box(plug_along, across, cap_z - rest, chamfer=0.4),
            rgb=fill,
            position=at(0.0, middle, (rest + cap_z) / 2),
            material=GLOSS,
        )
    )
    entry_a, entry_c = _PLUG_ENTRY_ALONG_MM, _PLUG_ENTRY_ACROSS_MM
    caps = tuple(at(a, middle, cap_z + _PLUG_CAP_MM / 2) for a in rows)
    pieces.append(
        _Piece(
            source=_framed_cap(
                (pitch - _PLUG_GROOVE_MM, across),
                (entry_a, entry_c),
                # From the cap's centre to the entry's, in the world's own sign: the cap is
                # built along +x/+y, and the screw face may be either way along it.
                -middle * (ny if along_x else nx),
                _PLUG_CAP_MM,
                0.4,
                _PLUG_FUNNEL_MM,
                along_x,
            ),
            rgb=fill,
            position=(0.0, 0.0, 0.0),
            material=GLOSS,
            instances=caps,
        )
    )
    # Down each entry, the clamp's cage: a metal rim round the dark channel the wire goes in.
    cage_top = top - _PLUG_CAGE_DEPTH_MM
    cage_h = cage_top - (cap_z - 0.6)
    pieces.append(
        _Piece(
            source=box(entry_a - 0.1, entry_c - 0.1, cage_h),
            rgb=_TERMINAL_METAL_RGB,
            position=(0.0, 0.0, 0.0),
            material=STEEL,
            instances=tuple(at(a, 0.0, cage_top - cage_h / 2) for a in rows),
        )
    )
    channel = 2 * _PLUG_CAGE_WALL_MM
    pieces.append(
        _Piece(
            source=box(entry_a - channel, entry_c - channel, 0.1),
            rgb=_rgb("#121212"),
            position=(0.0, 0.0, 0.0),
            material=GLOSS,
            instances=tuple(at(a, 0.0, cage_top + 0.05) for a in rows),
        )
    )

    # The screws, in the face: a pocket in shadow, the head standing in it, the slot upright
    # -- a screwdriver meets a screw it can only reach sideways with its blade upright.
    screw_z = rest + (top - rest) * _PLUG_SCREW_HEIGHT
    turn = 90.0 if abs(nx) > abs(ny) else 0.0  # a cylinder's own axis is y
    for radius, depth, rgb, material in (
        (_PLUG_POCKET_RADIUS_MM, 0.0, shade, GLOSS),
        (_PLUG_SCREW_RADIUS_MM, _DECAL_PROUD_MM, _TERMINAL_METAL_RGB, STEEL),
    ):
        pieces.append(
            _Piece(
                source=_baked(_cylinder(radius, 0.3, resolution=24), turn),
                rgb=rgb,
                position=(0.0, 0.0, 0.0),
                material=material,
                instances=tuple(at(a, front + depth, screw_z) for a in rows),
            )
        )
    slot = (0.4, 0.3, _PLUG_SCREW_RADIUS_MM * 1.8)  # along the row, out of the face, up
    pieces.append(
        _Piece(
            source=box(*slot),
            rgb=_lit("#a5a392", 0.35),
            position=(0.0, 0.0, 0.0),
            material=STEEL,
            instances=tuple(at(a, front + _DECAL_PROUD_MM + 0.12, screw_z) for a in rows),
        )
    )
    # Between ways: a groove down the screw face, where the caps' grooves come down to it.
    if count > 1:
        pieces.append(
            _Piece(
                source=box(_PLUG_GROOVE_MM * 0.7, 0.1, cap_z - rest - 0.8),
                rgb=groove_rgb,
                position=(0.0, 0.0, 0.0),
                material=GLOSS,
                instances=tuple(
                    at((a + b) / 2, front + 0.05, (rest + cap_z) / 2)
                    for a, b in pairwise(rows)
                ),
            )
        )
    # The grip ribs across the back, low on the body where a thumb and finger take it.
    rib_out, rib_h = _PLUG_RIB_OUT_MM, _PLUG_RIB_HEIGHT_MM
    for step in range(3):
        pieces.append(
            _Piece(
                source=box(plug_along - 1.6, rib_out, rib_h, chamfer=0.15),
                rgb=fill,
                position=at(0.0, back - rib_out / 2, rest + 1.4 + step * 1.3),
                material=GLOSS,
            )
        )
    return pieces


def _pot_pieces(body: _WorldBody) -> list[_Piece]:
    """A rotary potentiometer as it comes for a board: the moulded housing, the steel cover
    crimped over it, the threaded bushing, and the knurled shaft with its screwdriver slot.

    It was a disc with a peg on it. What says "potentiometer" is the top half -- a thread
    somebody puts a panel nut on and a knurl somebody puts a knob on -- so that half gets
    the detail, in the proportions of the common 16 mm part: an M7 bushing and a 6 mm shaft,
    scaled from the footprint's own diameter so a smaller pot keeps its shape. The four
    tabs down the side are how the cover is held on, and the one feature of the silhouette
    that is not round.
    """
    radius = min(body.size_x, body.size_y) / 2
    height = body.height
    housing = height * 0.40
    cover = max(0.3, height * 0.04)
    bushing = height * 0.22
    shaft = height - housing - cover - bushing
    bushing_r = radius * 0.44
    shaft_r = radius * 0.375
    housing_top = _LIFT + housing
    cover_top = housing_top + cover
    shaft_base = cover_top + bushing
    metal = _rgb(body.style.accent)

    pieces = [
        _Piece(
            source=_lathe(
                [
                    (0.0, 0.0),
                    (radius - 0.3, 0.0),
                    (radius, 0.3),
                    (radius, housing),
                    (0.0, housing),
                ],
                resolution=64,
            ),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, _LIFT),
            material=_material_of(body.surface),
        ),
        _Piece(
            source=_lathe(
                [
                    (0.0, 0.0),
                    (radius * 0.985, 0.0),
                    (radius * 0.985, cover * 0.6),
                    (radius * 0.94, cover),
                    (0.0, cover),
                ],
                resolution=64,
            ),
            rgb=metal,
            position=(body.x, body.y, housing_top),
            material=STEEL,
        ),
        # The thread: a crest every 0.75 mm, which is an M7's fine pitch, ending in a
        # chamfer where a nut starts on.
        _Piece(
            source=_lathe(_threaded_profile(bushing_r, bushing), resolution=40),
            rgb=metal,
            position=(body.x, body.y, cover_top),
            material=STEEL,
        ),
        _Piece(
            source=_knurled_prism(shaft_r, shaft),
            rgb=metal,
            position=(body.x, body.y, shaft_base),
            material=STEEL,
        ),
        # The slot across the end of the shaft, which reads on its sides as well as on top.
        _Piece(
            source=_box(shaft_r * 2 + 0.04, shaft_r * 0.26, shaft * 0.3),
            rgb=_lit(body.style.accent, 0.3),
            position=(body.x, body.y, shaft_base + shaft * 0.85 + 0.01),
            material=STEEL,
        ),
    ]
    # The crimp tabs, one to each quarter: bent down over the housing from the cover.
    for quarter in range(4):
        angle = math.pi / 4 + quarter * math.pi / 2
        pieces.append(
            _Piece(
                source=_box(1.2, 0.3, housing * 0.8),
                rgb=metal,
                position=(
                    body.x + (radius + 0.12) * math.cos(angle),
                    body.y + (radius + 0.12) * math.sin(angle),
                    housing_top - housing * 0.4 + 0.02,
                ),
                orientation=(0.0, 0.0, math.degrees(angle) + 90.0),
                material=STEEL,
            )
        )
    printed = _printed(body.marking, radius * 0.17, (radius - bushing_r) * 1.7)
    if printed is not None:
        # Stamped into the cover in front of the bushing, where the default view reads it.
        pieces.append(
            _Piece(
                source=printed,
                rgb=_lit(body.style.accent, 0.35),
                position=(body.x, body.y - (bushing_r + radius) / 2, cover_top + 0.01),
                material=INK,
            )
        )
    pieces.extend(_through_hole_pieces(body, _LIFT + 0.15))
    return pieces


def _threaded_profile(radius: float, height: float) -> list[tuple[float, float]]:
    """A bushing's ``(radius, z)`` profile: a thread of 0.75 mm pitch, chamfered at the top."""
    root = radius * 0.9
    chamfer = min(0.35, height * 0.2)
    profile = [(0.0, 0.0), (radius, 0.0)]
    z = 0.375
    while z < height - chamfer - 0.2:
        profile += [(root, z), (radius, z + 0.375)]
        z += 0.75
    profile += [(radius, height - chamfer), (radius - chamfer, height), (0.0, height)]
    return profile


def _switch_pieces(body: _WorldBody) -> list[_Piece]:
    """A case with the button proud of it, so its travel is visible in a height check."""
    case_h = body.height * 0.7
    button_h = body.height - case_h
    return [
        _Piece(
            source=_moulded_box(body.size_x, body.size_y, case_h),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, case_h / 2 + _LIFT),
            material=MOULDED,
        ),
        _Piece(
            source=_cylinder(min(body.size_x, body.size_y) * 0.22, button_h, resolution=18),
            rgb=_rgb(body.style.accent),
            position=(body.x, body.y, case_h + button_h / 2 + _LIFT),
            orientation=_ALONG_Z,
            material=GLOSS,
        ),
        *_through_hole_pieces(body, _LIFT + 0.15),
    ]


def _crystal_pieces(body: _WorldBody) -> list[_Piece]:
    """An HC-49 can: a flattened metal cylinder, shaded as metal.

    The shading comes from ``style.metallic`` via ``body.surface`` rather than from numbers
    written here. It used to be hardcoded, which meant the one archetype in the registry
    that is literally a metal can was ignoring its own metallic flag -- two sources of
    truth for one fact, and the sort of drift bodies.py exists to prevent.
    """
    radius = max(body.size_x, body.size_y) / 2
    squash = min(body.size_x, body.size_y) / max(body.size_x, body.size_y)
    scale = (1.0, squash, 1.0) if body.size_x >= body.size_y else (squash, 1.0, 1.0)
    surface = body.surface
    # The can is drawn short of its full height and domed over, because a real HC-49 is
    # closed with a pressed cap and a flat-topped tube reads as a slug of metal. The lip
    # near the base is where the can is welded to its header, and it is the detail that
    # says which way up the part goes.
    # Shallow: a can closed with a pressed cap has a rounded shoulder, and a dome the
    # height of its own radius turns the part into a bullet.
    dome = min(radius * squash * 0.55, body.height * 0.16)
    barrel = body.height - dome
    return [
        _Piece(
            source=_cylinder(radius, barrel, resolution=24),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, barrel / 2 + _LIFT),
            orientation=_ALONG_Z,
            scale=_upright_scale(scale),
            material=_material_of(surface),
        ),
        _Piece(
            source=_sphere(radius, resolution=24),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, barrel + _LIFT),
            scale=(scale[0], scale[1], dome / radius),
            material=_material_of(surface),
        ),
        _Piece(
            source=_cylinder(radius * 1.06, 0.35, resolution=24),
            rgb=_lit(body.style.fill, 0.8),
            position=(body.x, body.y, 0.35 / 2 + _LIFT),
            orientation=_ALONG_Z,
            scale=_upright_scale(scale),
            material=_material_of(surface),
        ),
        *_lead_pieces(body),
    ]


def _box_pieces(body: _WorldBody) -> list[_Piece]:
    """Plain case: film capacitors, relays, and anything without its own archetype."""
    surface = body.surface
    return [
        _Piece(
            source=_moulded_box(body.size_x, body.size_y, body.height),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, body.height / 2 + _LIFT),
            material=_material_of(surface),
        ),
        *_lead_pieces(body),
    ]


#: How far a relay's case stands off the board on its moulded feet. Enough to show as the
#: dark line under the case that says it is standing on something.
RELAY_STANDOFF_MM = 0.5
#: The radius of a relay case's vertical edges -- see ``_rounded_case``.
RELAY_CORNER_MM = 1.0


def _relay_pieces(body: _WorldBody) -> list[_Piece]:
    """A sealed relay: a moulded case standing on four feet, with its part number printed
    across the top.

    It was the plain box a film capacitor gets. The print is most of what a relay is to
    look at -- every one carries its coil voltage and its contact rating where a person
    reads them -- and the document knows the one line of it that matters, the value.
    Printed along the case's long side, reading from the front as the parts on a board do.
    """
    standoff = min(RELAY_STANDOFF_MM, body.height * 0.05)
    case = body.height - standoff
    pieces = [
        _Piece(
            source=_rounded_case(body.size_x, body.size_y, case, RELAY_CORNER_MM),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, _LIFT + standoff + case / 2),
            material=_material_of(body.surface),
        )
    ]
    foot = min(1.2, body.size_x / 6, body.size_y / 6)
    for sx in (-1, 1):
        for sy in (-1, 1):
            pieces.append(
                _Piece(
                    source=_box(foot, foot, standoff + 0.02),
                    rgb=_lit(body.style.fill, 0.5),
                    position=(
                        body.x + sx * (body.size_x / 2 - foot),
                        body.y + sy * (body.size_y / 2 - foot),
                        _LIFT + standoff / 2,
                    ),
                    material=MOULDED,
                )
            )
    printed = _printed(body.marking, min(body.size_x, body.size_y) * 0.11, body.along * 0.8)
    if printed is not None:
        pieces.append(
            _Piece(
                source=printed,
                rgb=LEGEND_RGB,
                position=(body.x, body.y, _LIFT + body.height + 0.01),
                orientation=(0.0, 0.0, 0.0 if body.axis == "x" else 90.0),
                material=INK,
            )
        )
    pieces.extend(_through_hole_pieces(body, _LIFT + standoff + 0.15))
    return pieces


_BUILDERS: dict[str, Any] = {
    "axial-cylinder": _axial_pieces,
    "radial-electrolytic": _can_pieces,
    "disc-ceramic": _disc_pieces,
    "box-film": _film_pieces,
    "dip": _dip_pieces,
    "to92": _to92_pieces,
    "to220": _to220_pieces,
    "led-round": _led_pieces,
    "pin-header": _header_pieces,
    "pin-socket": _socket_pieces,
    "pin-header-ra": lambda body: _right_angle_pieces(body, female=False),
    "pin-socket-ra": lambda body: _right_angle_pieces(body, female=True),
    "screw-terminal": _screw_terminal_pieces,
    "potentiometer": _pot_pieces,
    "tactile-switch": _switch_pieces,
    "crystal-hc49": _crystal_pieces,
    "relay-box": _relay_pieces,
    "generic-box": _box_pieces,
    "box-header": _box_header_pieces,
    # A housing with no mesh of its own -- the meshes are KiCad's -- is its box.
    "wire-to-board": _box_pieces,
    "screw-terminal-vertical": _vertical_terminal_pieces,
    # Drawn by ``_module_pieces`` from ``_pieces_for``, because its pin names are the
    # PART's and a builder here sees only the body. The box is the fallback's fallback.
    "module-board": _box_pieces,
    # Drawn by ``_flying_lead_pieces`` from ``build_component``, because its wires leave for
    # the BOARD's edge and are their nets' colours, and a builder here sees only the body.
    # Its leads alone, should anything ask for it here.
    "flying-leads": lambda body: _through_hole_pieces(body, 0.15, radius=WIRE_CORE_RADIUS_MM),
    # Drawn by ``_adapter_pieces`` from ``_pieces_for``, because the chip on it is in the
    # footprint's ``dims`` and a builder here sees only the body.
    "smd-adapter": _box_pieces,
    "axial-upright": _axial_upright_pieces,
}


def _towards(body: _WorldBody, point: tuple[float, float]) -> float:
    """+1 or -1: which way along the body's axis ``point`` lies."""
    delta = point[0] - body.x if body.axis == "x" else point[1] - body.y
    return 1.0 if delta >= 0 else -1.0


def _offset_along(body: _WorldBody, offset: float, z: float) -> tuple[float, float, float]:
    if body.axis == "x":
        return (body.x + offset, body.y, z)
    return (body.x, body.y + offset, z)


def _mesh(
    path: str,
    mirrored: bool = False,
    turn_deg: float = 0.0,
    offset: tuple[float, float] = (0.0, 0.0),
) -> vtk.vtkPolyData:
    """One borrowed mesh -- see ``_read_mesh`` -- reflected for a part on the solder side.

    ``turn_deg`` and ``offset`` place it in the model's own frame first, for an entry that is
    another one turned (``partmodels.PartModel.turn_deg``): turned and shifted, THEN
    reflected, the order a part is made, flipped and fitted -- so a mirrored part's turned
    model is reflected about the part's own anchor like every other.

    Not cached itself: ``lru_cache`` keys ``_mesh(p)`` and ``_mesh(p, False)`` apart, and a
    mesh that is two objects defeats every comparison by identity made of it. The caches
    behind it each hold one object per file and placement.
    """
    if turn_deg == 0.0 and offset == (0.0, 0.0):
        return _reflected_mesh(path) if mirrored else _read_mesh(path)
    return _placed_mesh(path, mirrored, turn_deg, offset)


@lru_cache(maxsize=64)
def _placed_mesh(
    path: str, mirrored: bool, turn_deg: float, offset: tuple[float, float]
) -> vtk.vtkPolyData:
    """``_read_mesh`` turned about z and shifted, then reflected if ``mirrored``. A turn is
    a rotation, so it keeps the winding and needs nothing put back; the reflection after it
    is ``_reflected_x``'s."""
    turn = vtk.vtkTransform()
    turn.Translate(offset[0], offset[1], 0.0)
    turn.RotateZ(turn_deg)  # VTK pre-multiplies: the turn is applied first, then the shift.
    placed = vtk.vtkTransformFilter()
    placed.SetTransform(turn)
    placed.SetInputData(_read_mesh(path))
    placed.Update()
    out = vtk.vtkPolyData()
    out.DeepCopy(placed.GetOutput())
    return _reflected_x(out) if mirrored else out


@lru_cache(maxsize=128)
def _reflected_mesh(path: str) -> vtk.vtkPolyData:
    """``_read_mesh`` reflected about x, once per file: see ``_reflected_x``."""
    return _reflected_x(_read_mesh(path))


@lru_cache(maxsize=128)
def _read_mesh(path: str) -> vtk.vtkPolyData:
    """One borrowed mesh, read once and shared by every part that uses it.

    Cached because a board is mostly the same twenty parts over and over and the whole
    scene is rebuilt on every edit -- re-reading a DIP-8 forty times per keystroke is the
    same mistake the pad grid exists not to make. ``SetInputData`` downstream then takes a
    real reference, so nothing here can be collected out from under a mapper.

    NORMALS ARE COMPUTED HERE, because the files carry none, and without them every
    triangle is shaded flat: an LED's dome came out as facets and a can's side as stripes,
    which reads as a low-polygon model however fine the mesh is. The feature angle keeps a
    real edge -- a DIP's shoulder, the rim of a can -- a crease rather than smearing it into
    the faces either side, the same judgement ``_moulded_box`` makes. Once per file, cached.
    """
    reader = vtk.vtkPLYReader()
    reader.SetFileName(path)
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputConnection(reader.GetOutputPort())
    normals.SetFeatureAngle(_MESH_FEATURE_ANGLE_DEG)
    normals.SplittingOn()
    normals.Update()
    data = vtk.vtkPolyData()
    data.DeepCopy(normals.GetOutput())
    return data


def _reflected_x(data: vtk.vtkPolyData) -> vtk.vtkPolyData:
    """A solid reflected about x, and still a solid seen from OUTSIDE.

    A MIRRORED PART WAS DRAWN INSIDE OUT. It was an actor scaled by -1 in x, and a
    reflection reverses the winding of every triangle, so each face the camera saw was a
    back face: the renderer's two-sided lighting turned its normal round, and the part was
    lit as if from inside -- a mirrored TO-92 measured 23 grey levels against 64 for the same
    part unmirrored, under the same lamp. So the reflection is made here, to the points and
    the normals, and the winding is put back; the actor is never given a scale that
    reflects.
    """
    flip = vtk.vtkTransform()
    flip.Scale(-1.0, 1.0, 1.0)
    placed = vtk.vtkTransformFilter()
    placed.SetTransform(flip)
    placed.SetInputData(data)
    placed.Update()
    rewound = vtk.vtkReverseSense()
    rewound.SetInputData(placed.GetOutput())
    rewound.ReverseCellsOn()
    rewound.ReverseNormalsOff()
    rewound.Update()
    out = vtk.vtkPolyData()
    out.DeepCopy(rewound.GetOutput())
    return out


#: Where a borrowed mesh's smooth shading stops and a crease begins. 40 degrees keeps a
#: 24- or 32-sided can round and a moulded package's shoulders sharp.
_MESH_FEATURE_ANGLE_DEG = 40.0


#: Where a borrowed package's polarity does not show from above, and the 2D's own mark is
#: painted onto the case where it does (:func:`_painted_from_above`): a can's minus stripe
#: is down its side, and an LED's cathode flat is a sliver of its flange.
PAINTED_FROM_ABOVE: frozenset[str] = frozenset({"radial-electrolytic", "led-round"})
#: How near level a face must be to take that paint: a can's shoulder and an LED's flange,
#: never the slope of a dome -- at 0.3 the paint ran up an LED's lens in white teeth.
FLAT_TOP_NZ = 0.85

_FROM_ABOVE: dict[tuple[str, bool, float, tuple[float, float], str, float], tuple[Any, Any]] = {}


def _painted_from_above(
    path: str,
    mirrored: bool,
    turn_deg: float,
    offset: tuple[float, float],
    footprint: Footprint,
    pitch: float,
) -> tuple[vtk.vtkPolyData | None, vtk.vtkPolyData]:
    """One piece of a borrowed package, cut in two: the level faces looking up whose centre
    lies in the 2D's polarity mark (``topview.TopView.polarity``), and the rest.

    ONE ANSWER, TWO ASKERS. The 2D view inks the mark over the measured top view so it
    reads at the opening zoom -- a reversed electrolytic can burst -- and from above the 3D
    can is mostly its aluminium top too, with the stripe down a side the camera may not
    see. So the same region is painted where it lands on the case: the sleeve's shoulder
    over the minus sector, the flange on the cathode side. Cached per mesh and placement,
    since the view is rebuilt after every command.
    """
    key = (path, mirrored, turn_deg, offset, footprint.id, pitch)
    cached = _FROM_ABOVE.get(key)
    if cached is not None:
        return cached
    from PySide6.QtCore import QPointF

    from .topview import top_view

    region = top_view(footprint, pitch).polarity
    source = _mesh(path, mirrored, turn_deg, offset)
    result: tuple[Any, Any] = (None, source)
    if not region.isEmpty():
        # The mesh is in the footprint's frame with y up, and reflected in x on the solder
        # side (``_mesh``); the region is the footprint's own, y down and unreflected.
        sign = -1.0 if mirrored else 1.0
        normals = vtk.vtkPolyDataNormals()
        normals.SetInputData(source)
        normals.ComputeCellNormalsOn()
        normals.ComputePointNormalsOff()
        normals.SplittingOff()
        normals.ConsistencyOff()
        normals.Update()
        mesh = normals.GetOutput()
        cell_normals = mesh.GetCellData().GetNormals()
        centres = vtk.vtkCellCenters()
        centres.SetInputData(mesh)
        centres.Update()
        painted, kept = vtk.vtkIdList(), vtk.vtkIdList()
        for index in range(mesh.GetNumberOfCells()):
            x, y, _z = centres.GetOutput().GetPoint(index)
            level = cell_normals.GetTuple3(index)[2] > FLAT_TOP_NZ
            inside = level and region.contains(QPointF(sign * x, -y))
            (painted if inside else kept).InsertNextId(index)
        if painted.GetNumberOfIds():
            result = (_cells_of(mesh, painted), _cells_of(mesh, kept))
    _FROM_ABOVE[key] = result
    return result


def _cells_of(mesh: vtk.vtkPolyData, ids: Any) -> vtk.vtkPolyData:
    """The cells ``ids`` of ``mesh``, as polydata of their own -- their points copied once
    each, normals left to the mapper, as every borrowed mesh's are."""
    points = vtk.vtkPoints()
    polys = vtk.vtkCellArray()
    index_of: dict[int, int] = {}
    for n in range(ids.GetNumberOfIds()):
        corners = mesh.GetCell(ids.GetId(n)).GetPointIds()
        polys.InsertNextCell(corners.GetNumberOfIds())
        for k in range(corners.GetNumberOfIds()):
            old = corners.GetId(k)
            new = index_of.get(old)
            if new is None:
                new = points.InsertNextPoint(mesh.GetPoint(old))
                index_of[old] = new
            polys.InsertCellPoint(new)
    out = vtk.vtkPolyData()
    out.SetPoints(points)
    out.SetPolys(polys)
    return out


def _model_pieces(
    body: _WorldBody,
    model: PartModel,
    comp: Any,
    board: Board,
    polarity_mark: tuple[ModelPiece, str] | None = None,
    from_above: Footprint | None = None,
) -> list[_Piece]:
    """A borrowed package, placed on its holes.

    NOTHING IS MEASURED HERE, and that is the point: a KiCad through-hole model's origin is
    pin 1 and its axes run the way this world does -- x with the column, y against the row --
    so the mesh goes down at the anchor and the placement is the component's own rotation.
    Both conventions follow the footprint, and this project's is written down as "the anchor
    is pin 1, at grid offset (0, 0)".

    A quarter turn of a component is a quarter turn CLOCKWISE seen from above, which is
    minus a quarter turn about world z: the footprint frame counts rows downward and the
    world counts them up-negative, and the sign is the difference between the two.

    The body piece is painted from ``bodies.BODY_STYLES`` rather than from the colour the
    model was drawn with -- see ``partmodels`` for why -- and every piece takes one of this
    module's own materials. ``polarity_mark``, when given, is the one piece printed on the
    case that our table has an opinion about -- a diode's band, an electrolytic's minus
    stripe -- and the colour the 2D view draws it in (see ``_polarity_mark``).
    ``from_above``, when given, is the footprint whose 2D polarity mark is painted onto the
    case's level faces in that same colour (:func:`_painted_from_above`).
    """
    x, y = _xy(board, comp.anchor)
    turn = (0.0, 0.0, -float(comp.rotation))
    # A mirrored part is reflected about the anchor's vertical axis, the same rule
    # ``geometry.transform_offset`` states for its pins: the mesh is reflected in x in its
    # own frame, before the actor turns it -- the order a part is physically flipped and
    # then turned -- by ``_mesh`` rather than by the actor (see ``_reflected_x``).
    pieces = []
    for piece in model.pieces:
        if piece.is_body:
            colour = body.style.fill
        elif polarity_mark is not None and piece is polarity_mark[0]:
            colour = polarity_mark[1]
        else:
            colour = piece.color
        material = MODEL_MATERIALS.get(piece.material, MOULDED)
        source = _mesh(str(piece.path), comp.mirrored, model.turn_deg, model.offset)
        if from_above is not None and piece.material not in _LEAD_MATERIALS:
            painted, source = _painted_from_above(
                str(piece.path), comp.mirrored, model.turn_deg, model.offset, from_above, board.pitch
            )
            if painted is not None:
                pieces.append(
                    _Piece(
                        source=painted,
                        rgb=_rgb(body.style.accent),
                        position=(x, y, 0.0),
                        orientation=turn,
                        material=material,
                    )
                )
        pieces.append(
            _Piece(
                source=source,
                rgb=_rgb(colour),
                position=(x, y, 0.0),
                orientation=turn,
                material=material,
            )
        )
    return pieces


#: The materials a model's LEADS and bare metal are made of. A piece that is neither the
#: body nor one of these is something printed or moulded onto the case.
_LEAD_MATERIALS = frozenset({"tinned", "steel", "plated"})


def _is_marking(piece: ModelPiece) -> bool:
    return not piece.is_body and piece.material not in _LEAD_MATERIALS


def _polarity_mark(model: PartModel) -> ModelPiece | None:
    """The biggest thing printed on the case, which on a polarised part is what says which
    way round it goes: a diode's cathode band, an electrolytic's minus stripe.

    The BIGGEST, because the stripe is not the only print on a can -- KiCad draws the minus
    signs down it too, and painting those the stripe's colour would erase them. Measured
    by the piece's own bounds.
    """
    marks = [piece for piece in model.pieces if _is_marking(piece) and len(piece.bounds) == 6]

    def volume(piece: ModelPiece) -> float:
        x0, y0, z0, x1, y1, z1 = piece.bounds
        return (x1 - x0) * (y1 - y0) * (z1 - z0)

    return max(marks, key=volume, default=None)


def _header_model_pieces(body: _WorldBody, model: PartModel) -> list[_Piece]:
    """A header, as one borrowed pin drawn at every hole.

    THE ONE PACKAGE THAT IS A REPETITION. KiCad ships a model per length -- forty of them
    per row count -- and they are the same pin over and over, so one mesh glyphed at the
    holes is the same picture for a fortieth of the library. It is also what lets a header
    of a length nobody shipped a model for be drawn at all, which matters because this
    application generates header footprints on demand.

    The pin is square and its shroud is square, so a turned header needs no turn here: the
    positions already carry it.
    """
    return [
        _Piece(
            source=_mesh(str(piece.path)),
            rgb=_rgb(body.style.fill if piece.is_body else piece.color),
            position=(0.0, 0.0, 0.0),
            material=MODEL_MATERIALS.get(piece.material, MOULDED),
            instances=tuple((px, py, 0.0) for px, py in body.pins),
        )
        for piece in model.pieces
    ]


def _wire_to_board_mark(
    body: _WorldBody, footprint: Any, comp: Any, board: Board
) -> list[_Piece]:
    """Pin 1 of a wire-to-board header: a dimple in the housing's top, where the footprint's
    ``markX``/``markY`` put it -- the housing takes its plug one way round, so it is soldered
    in one way round, and the meshes mark nothing. A DIP's dimple, pressed into its plastic."""
    dims = footprint.body.dims
    if footprint.body.archetype != "wire-to-board" or "markX" not in dims:
        return []
    tx, ty = transform_offset(dims["markX"], dims["markY"], comp.rotation, comp.mirrored)
    return [
        _Piece(
            source=_cylinder(0.35, 0.24, resolution=14),
            rgb=_lit(body.style.fill, 0.55),
            position=(
                comp.anchor.col * board.pitch + tx,
                -(comp.anchor.row * board.pitch + ty),
                footprint.body_height + _LIFT - 0.06,
            ),
            orientation=_ALONG_Z,
            material=MOULDED,
        )
    ]


def _terminal_block_pieces(
    body: _WorldBody, blocks: tuple[PartModel, PartModel, PartModel], comp: Any
) -> list[_Piece]:
    """A screw terminal of any length, as a head at pin 1, a way at every pin between and a
    tail at the last -- see ``partmodels.terminal_block_models``.

    Each slice was cut with its own pin at the origin, so each goes down at its pin and
    takes the component's own turn and mirror, exactly as ``_model_pieces`` does for a
    whole package at pin 1. Turning and mirroring every way about its own pin, at pin
    positions that are already turned and mirrored, is the same block as turning and
    mirroring the whole of it about pin 1 -- the pins say where, the slices say what.
    """
    head, way, tail = blocks
    turn = (0.0, 0.0, -float(comp.rotation))
    placed = [(head, body.pins[0])]
    placed += [(way, pin) for pin in body.pins[1:-1]]
    placed.append((tail, body.pins[-1]))
    return [
        _Piece(
            # Reflected by the mesh, not the actor, as ``_model_pieces`` does.
            source=_mesh(str(piece.path), comp.mirrored),
            rgb=_rgb(body.style.fill if piece.is_body else piece.color),
            position=(pin_x, pin_y, 0.0),
            orientation=turn,
            material=MODEL_MATERIALS.get(piece.material, MOULDED),
        )
        for model, (pin_x, pin_y) in placed
        for piece in model.pieces
    ]


def build_component(
    lookup: FootprintLookup,
    comp: Any,
    board: Board,
    lead_rgbs: dict[str, tuple[float, float, float]] | None = None,
) -> list[vtk.vtkActor]:
    """Every solid making up one placed component.

    A list rather than a single actor because real parts are not one colour: a TO-220 is
    black plastic with a bright metal tab, a pin header is black moulding with gold pins, and
    an electrolytic has a printed stripe. Collapsing those into one actor is what made the
    3D view look like a board full of identical blocks.

    ``lead_rgbs`` colours the wires of a part off the board, pin by pin -- its nets' colours,
    which only the caller holding the document knows.

    A part on the solder side is the same part TURNED OVER: built as it stands on the
    component side, unmirrored, and given half a turn about the line through its anchor, in
    the board's middle plane, that runs along its own rows. That reflects its pins as
    ``mirrored`` does and puts its body below the board, leads up through it -- and it is a
    rotation, so the mesh keeps its winding and is lit from outside, which a reflection of
    the actor is not (see ``_reflected_x``). Applied as each actor's user transform, last,
    so an exploded view's lift turns over with it and drops the part away from the board.
    """
    if getattr(comp, "side", "top") == "bottom":
        upright = dataclasses.replace(comp, mirrored=False, side="top")
        turned = build_component(lookup, upright, board, lead_rgbs)
        over = turned_over(comp, board)
        for actor in turned:
            actor.SetUserTransform(over)
        return turned
    body = _world_body(lookup, comp, board)
    if body is None:
        return []
    footprint = lookup(comp.footprint_id)
    assert footprint is not None  # _world_body already returned None otherwise.
    if footprint.body.archetype == "flying-leads":
        pieces = _flying_lead_pieces(body, footprint, comp, board, lead_rgbs or {})
        actors = [_actor_for(piece) for piece in pieces]
        return actors + _flying_lead_markers(body, footprint, comp, board)
    pieces = _pieces_for(body, footprint, comp, board)
    return [_actor_for(piece) for piece in pieces]


def turned_over(comp: Any, board: Board) -> vtk.vtkTransform:
    """Half a turn about the line through ``comp``'s anchor, in the board's middle plane,
    along the part's own rows (``build_component``): what puts a part built on the component
    side onto the solder side."""
    x, y = _xy(board, comp.anchor)
    angle = math.radians(comp.rotation)
    over = vtk.vtkTransform()
    over.PostMultiply()
    over.Translate(-x, -y, board.thickness / 2)
    # A quarter turn of the part is minus a quarter turn about world z (``_model_pieces``),
    # which carries the world's y axis -- its rows, upwards -- to (sin, cos).
    over.RotateWXYZ(180.0, math.sin(angle), math.cos(angle), 0.0)
    over.Translate(x, y, -board.thickness / 2)
    return over


#: How high a part off the board's wires rise before turning for the edge, and how far past
#: the edge they are drawn, drooping, before the picture lets them go.
FLYING_LEAD_RISE_MM = 2.5
FLYING_LEAD_OUT_MM = 12.0
FLYING_LEAD_DROOP_MM = 4.0
#: The stripped end standing clear of the pad before the jacket starts -- the tinned wire the
#: 2D view shows between the pad and the sleeve, so the two views show one wire.
FLYING_LEAD_BARE_MM = 1.0
#: How far a wire runs on flat past the edge before it drops away -- long enough to carry
#: its marker (``FLYING_LEAD_MARKER_MM`` out, as in 2D) on a straight piece of wire.
FLYING_LEAD_FLAT_MM = 4.5
#: The marker sleeve: a white heat-shrink band a little fatter than the jacket, with where
#: the wire goes printed on its top.
FLYING_LEAD_MARKER_RGB = (0.92, 0.91, 0.88)
FLYING_LEAD_MARKER_INK_RGB = (0.07, 0.08, 0.09)
FLYING_LEAD_MARKER_TEXT_MM = 0.75


def _flying_lead_paths(
    body: _WorldBody, footprint: Footprint, comp: Any, board: Board
) -> list[tuple[str, list[tuple[float, float, float]]]]:
    """Each wire's centreline, pin by pin: up out of its pad, along the route
    ``geometry.flying_lead_routes`` gives the 2D view as well -- to the edge, in lanes where
    a row points at it -- and down off the board past the edge.

    ``body`` is not read: the routes come from the part and the board, which is what keeps
    this and the 2D wire one wire.
    """
    del body
    rise = FLYING_LEAD_RISE_MM
    paths: list[tuple[str, list[tuple[float, float, float]]]] = []
    for number, points in flying_lead_routes(comp, footprint, board, FLYING_LEAD_OUT_MM):
        # The world counts rows up-negative; the routes are in the board's own frame.
        world = [(point.x, -point.y) for point in points]
        (edge_x, edge_y), (end_x, end_y) = world[-2], world[-1]
        run = math.hypot(end_x - edge_x, end_y - edge_y) or 1.0
        dx, dy = (end_x - edge_x) / run, (end_y - edge_y) / run
        path = [(world[0][0], world[0][1], FLYING_LEAD_BARE_MM)]
        path += [(x, y, rise) for x, y in world[:-1]]
        # On flat for the marker, then away.
        path.append((edge_x + dx * FLYING_LEAD_FLAT_MM, edge_y + dy * FLYING_LEAD_FLAT_MM, rise))
        path.append((end_x, end_y, rise - FLYING_LEAD_DROOP_MM))
        paths.append((number, path))
    return paths


def _flying_lead_markers(
    body: _WorldBody, footprint: Footprint, comp: Any, board: Board
) -> list[vtk.vtkActor]:
    """The marker on each wire, where the 2D view puts it: a sleeve ``FLYING_LEAD_MARKER_MM``
    past the edge, with ``guide.lead_marker``'s text -- "RV1·2" -- printed along its top.

    The sleeves are solids and are always drawn. The print is a Qt decal, so a bare engine
    test with no Qt application gets the sleeves alone, as it gets pin names as glyphs.
    """
    names = {pin.number: pin_name_of(comp, pin) for pin in footprint.pins}
    rise = FLYING_LEAD_RISE_MM
    actors: list[vtk.vtkActor] = []
    for number, path in _flying_lead_paths(body, footprint, comp, board):
        (edge_x, edge_y, _z), (flat_x, flat_y, _z2) = path[-3], path[-2]
        run = math.hypot(flat_x - edge_x, flat_y - edge_y) or 1.0
        dx, dy = (flat_x - edge_x) / run, (flat_y - edge_y) / run
        x = edge_x + dx * FLYING_LEAD_MARKER_MM
        y = edge_y + dy * FLYING_LEAD_MARKER_MM
        along_x = abs(dx) >= abs(dy)
        text = lead_marker(comp.ref, number, names.get(number))
        decal = _label_decal(
            text,
            FLYING_LEAD_MARKER_TEXT_MM,
            ink=FLYING_LEAD_MARKER_INK_RGB,
            ground=None,
            bold=True,
        )
        text_mm = decal[1] if decal is not None else 2.5
        radius = INSULATED_RADIUS_MM + 0.2
        sleeve = _Piece(
            source=_cylinder(radius, text_mm + 0.8, 24),
            rgb=FLYING_LEAD_MARKER_RGB,
            position=(x, y, rise),
            orientation=_ALONG_X if along_x else _ALONG_Y,
            material=SLEEVE,
        )
        actors.append(_actor_for(sleeve))
        if decal is None:
            continue
        texture, width, height = decal
        plane = vtk.vtkPlaneSource()
        plane.SetOrigin(-width / 2, -height / 2, 0.0)
        plane.SetPoint1(width / 2, -height / 2, 0.0)
        plane.SetPoint2(-width / 2, height / 2, 0.0)
        frame = vtk.vtkTransform()
        frame.Translate(x, y, rise + radius + _DECAL_PROUD_MM)
        if not along_x:
            frame.RotateZ(90.0)
        placed = vtk.vtkTransformFilter()
        placed.SetTransform(frame)
        placed.SetInputConnection(plane.GetOutputPort())
        placed.Update()
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputData(placed.GetOutput())
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        actor.SetTexture(texture)
        actor.GetProperty().LightingOff()
        actors.append(actor)
    return actors


def _flying_lead_pieces(
    body: _WorldBody,
    footprint: Footprint,
    comp: Any,
    board: Board,
    lead_rgbs: dict[str, tuple[float, float, float]],
) -> list[_Piece]:
    """The wires to a part that is not on the board, along ``_flying_lead_paths``.

    There is no body: the part is on the panel, and the board's half of it is the tinned
    end in each hole and the jacket leaving. Each wire is its net's colour, as the cut list
    and the 2D view give it.
    """
    pieces: list[_Piece] = [
        _Piece(
            source=_tube_source(_rounded(path, WIRE_BEND_RADIUS_MM * 2), INSULATED_RADIUS_MM),
            rgb=lead_rgbs.get(number, _insulation_rgb(None, 0)),
            position=(0.0, 0.0, 0.0),
            material=INSULATION,
        )
        for number, path in _flying_lead_paths(body, footprint, comp, board)
    ]
    # The stripped, tinned end of each wire: out of the jacket, down its hole and trimmed on
    # the solder side.
    pieces.extend(
        _through_hole_pieces(body, FLYING_LEAD_BARE_MM + 0.1, radius=WIRE_CORE_RADIUS_MM)
    )
    return pieces


def _tube_source(centreline: list[tuple[float, float, float]], radius: float) -> Any:
    """A capped tube along ``centreline``, as a filter the piece holds -- not a connection to
    a local that dies here (see ``_upright_cylinder``)."""
    points = vtk.vtkPoints()
    line = vtk.vtkPolyLine()
    line.GetPointIds().SetNumberOfIds(len(centreline))
    for i, (x, y, z) in enumerate(centreline):
        points.InsertNextPoint(x, y, z)
        line.GetPointIds().SetId(i, i)
    cells = vtk.vtkCellArray()
    cells.InsertNextCell(line)
    poly = vtk.vtkPolyData()
    poly.SetPoints(points)
    poly.SetLines(cells)
    tube = vtk.vtkTubeFilter()
    tube.SetInputData(poly)
    tube.SetRadius(radius)
    tube.SetNumberOfSides(TUBE_SIDES)
    tube.CappingOn()
    tube.Update()
    return tube


def _barrel_of(model: PartModel) -> tuple[float, float, float] | None:
    """A lying cylinder's radius, height off the board and length, measured off the mesh.

    From the BODY piece rather than the whole model, because the leads run out past both
    ends and would give a barrel three times too long.
    """
    piece = model.body
    if piece is None or len(piece.bounds) != 6:
        return None
    x0, _y0, z0, x1, _y1, z1 = piece.bounds
    return ((z1 - z0) / 2, (z0 + z1) / 2, x1 - x0)


def _standing_barrel_of(model: PartModel) -> tuple[float, float, float] | None:
    """A standing cylinder's radius, centre height and length, measured off the mesh: the
    BODY piece's box, which on a standing part is as wide as it is deep and runs up z."""
    piece = model.body
    if piece is None or len(piece.bounds) != 6:
        return None
    x0, _y0, z0, x1, _y1, z1 = piece.bounds
    return ((x1 - x0) / 2, (z0 + z1) / 2, z1 - z0)


def _pieces_for(
    body: _WorldBody, footprint: Any, comp: Any, board: Board
) -> list[_Piece]:
    """The solids of one part: a borrowed package where there is one, generated otherwise.

    THE GENERATED BODY IS STILL THE ANSWER FOR EVERYTHING ELSE and it is still the fallback
    here -- a footprint nobody mapped, a part asked for by a generated id (but a standing
    axial one that IS a KiCad package: ``partmodels``), a build that shipped without the
    meshes. Nothing depends on a model existing, which is what lets the borrowed ones be an
    improvement rather than a requirement.

    Leads are ours either way. A model is cut off at the board surface by the converter, and
    what goes through the hole and stands trimmed on the solder side is drawn from the
    board's own thickness -- see ``_through_hole_pieces``.
    """
    if footprint.body.archetype == "module-board":
        return _module_pieces(body, footprint, comp, board)
    if footprint.body.archetype == "smd-adapter":
        return _adapter_pieces(body, footprint)
    if footprint.body.archetype == "screw-terminal-vertical":
        # The header is KiCad's, sliced like a terminal block; the plug is ours. Without the
        # slices the header is drawn from its measured sizes, and the plug is the same.
        return _vertical_terminal_pieces(body, comp=comp, header=vertical_header_models())
    if footprint.body.archetype == "pin-header":
        header = header_pin_model()
        if header is not None:
            # The borrowed pin is cut at the board surface like every model, so the part of
            # it that goes through the board is ours, square like the pin above it. Without
            # it a header was the one part with nothing showing on the solder side.
            return [
                *_header_model_pieces(body, header),
                *_through_hole_pieces(body, 0.0, blade=(_MODULE_PIN_MM, _MODULE_PIN_MM)),
            ]
    if footprint.body.archetype == "generic-box":
        standing = fit_standing_board(footprint, comp, board.pitch)
        if standing is not None:
            return [*_standing_board_pieces(standing, comp, board), *_through_hole_pieces(body, 0.0)]
    model = _model_for(comp.footprint_id)
    if model is None and footprint.body.archetype == "screw-terminal" and len(body.pins) >= 2:
        # A terminal with no model of its own -- every length the library does not have,
        # which is every length but two and three -- is assembled from the three slices.
        blocks = terminal_block_models()
        if blocks is not None:
            return [
                *_terminal_block_pieces(body, blocks, comp),
                *_through_hole_pieces(body, 0.0),
            ]
    if model is None and footprint.body.archetype == "wire-to-board" and len(body.pins) >= 2:
        # A KK 254 of any length, from the three slices of the 3-pin one, as a terminal is.
        slices = wire_to_board_slices(comp.footprint_id)
        if slices is not None:
            return [
                *_terminal_block_pieces(body, slices, comp),
                *_wire_to_board_mark(body, footprint, comp, board),
                *_through_hole_pieces(body, 0.0, blade=(_MODULE_PIN_MM, _MODULE_PIN_MM)),
            ]
    if model is not None:
        archetype = footprint.body.archetype
        # A borrowed polarised part already carries its mark where the real part has it --
        # a diode's band, a can's stripe -- so ours is not added (on a diode it made two
        # bands) and the model's is painted in the style's accent, the colour 2D draws it.
        mark = _polarity_mark(model) if body.polarity is not None else None
        markings: list[_Piece] = list(_plus_mark_pieces(footprint, comp, board, model))
        markings += _wire_to_board_mark(body, footprint, comp, board)
        # A relay's case carries its value, as the generated one did, on the borrowed top.
        printed = (
            _printed(body.marking, min(body.size_x, body.size_y) * 0.11, body.along * 0.8)
            if body.marking and model.body is not None and len(model.body.bounds) == 6
            else None
        )
        if printed is not None and model.body is not None:
            markings.append(
                _Piece(
                    source=printed,
                    rgb=LEGEND_RGB,
                    position=(body.x, body.y, model.body.bounds[5] + 0.01),
                    orientation=(0.0, 0.0, 0.0 if body.axis == "x" else 90.0),
                    material=INK,
                )
            )
        if archetype == "axial-cylinder":
            markings = _axial_markings(body, _barrel_of(model), polarity_band=mark is None)
        elif archetype == "axial-upright" and (barrel := _standing_barrel_of(model)) is not None:
            markings = _upright_markings(body, barrel, polarity_band=mark is None)
        return [
            *_model_pieces(
                body,
                model,
                comp,
                board,
                polarity_mark=(mark, body.style.accent) if mark is not None else None,
                from_above=(
                    footprint
                    if body.polarity is not None and archetype in PAINTED_FROM_ABOVE
                    else None
                ),
            ),
            *markings,
            *_through_hole_pieces(body, 0.0),
        ]
    builder = _BUILDERS.get(footprint.body.archetype, _box_pieces)
    generated: list[_Piece] = builder(body)
    return generated


#: An ultrasonic transducer's mesh, as the front of its can is seen.
_TRANSDUCER_MESH_RGB = (0.22, 0.22, 0.21)


def _standing_board_pieces(placed: PlacedStanding, comp: Any, board: Board) -> list[_Piece]:
    """A board standing on its edge (``moduleart.fit_standing_board``): the board up off
    this one on its right-angle header, the header's plastic behind it with the pins down
    through it, and what stands out of its front -- an HC-SR04's two cans, its mesh-faced
    transducers, lying out across this board, its crystal along the top edge and a hole in
    each corner. Built in the footprint's frame and put down through the part's own turn
    and flip, as a module's art is."""
    turned = int(comp.rotation) in (90, 270)
    pitch = board.pitch

    def at(x: float, y: float, z: float) -> tuple[float, float, float]:
        tx, ty = transform_offset(x, y, comp.rotation, comp.mirrored)
        return (comp.anchor.col * pitch + tx, -(comp.anchor.row * pitch + ty), z)

    def block(
        span: tuple[float, float, float, float, float, float],
        rgb: tuple[float, float, float],
        material: tuple[float, float],
    ) -> _Piece:
        x0, x1, y0, y1, z0, z1 = span
        size_x, size_y = (y1 - y0, x1 - x0) if turned else (x1 - x0, y1 - y0)
        return _Piece(
            source=_box(size_x, size_y, z1 - z0),
            rgb=rgb,
            position=at((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2),
            material=material,
        )

    # A cylinder's own axis is y: out of the board's face, turned with the part.
    across = (0.0, 0.0, 90.0) if turned else (0.0, 0.0, 0.0)
    pieces = [
        block(placed.board, _hex_rgb(placed.board_colour, BODY_RGB), MASK),
        block(placed.header, _HEADER_PLASTIC_RGB, MOULDED),
    ]
    _hx0, _hx1, hy0, hy1, _hz0, hz1 = placed.header
    row = (hy0 + hy1) / 2
    for pin in placed.pins:
        pieces.append(
            block((pin - 0.32, pin + 0.32, row - 0.32, row + 0.32, 0.0, hz1 - 0.4), LEAD_RGB, TINNED)
        )
    for part in placed.parts:
        out = part.y1 - part.y0
        if part.kind == "transducer":
            radius = part.length / 2
            # The can stops a twentieth short of its front, and the mesh fills that: inside
            # the box, and never two faces in one plane.
            mesh = 0.05
            pieces.append(
                _Piece(
                    source=_cylinder(radius, out - mesh, resolution=40),
                    rgb=_ART_SHIELD_RGB,
                    position=at(part.x, part.y0 + (out - mesh) / 2, part.z),
                    orientation=across,
                    material=STEEL,
                )
            )
            pieces.append(
                _Piece(
                    source=_cylinder(radius * 0.8, mesh, resolution=40),
                    rgb=_TRANSDUCER_MESH_RGB,
                    position=at(part.x, part.y1 - mesh / 2, part.z),
                    orientation=across,
                    material=MOULDED,
                )
            )
        elif part.kind == "crystal":
            radius = part.height / 2
            straight = max(part.length - part.height, 0.0)
            pieces.append(
                block(
                    (part.x - straight / 2, part.x + straight / 2, part.y0, part.y1,
                     part.z - radius, part.z + radius),
                    _ART_SHIELD_RGB,
                    STEEL,
                )
            )
            for end in (-1.0, 1.0):
                pieces.append(
                    _Piece(
                        source=_cylinder(radius, out, resolution=28),
                        rgb=_ART_SHIELD_RGB,
                        position=at(part.x + end * straight / 2, part.y0 + out / 2, part.z),
                        orientation=across,
                        material=STEEL,
                    )
                )
        elif part.kind == "hole":
            pieces.append(
                _Piece(
                    source=_cylinder(part.length / 2, 0.04, resolution=24),
                    rgb=DRILL_RGB,
                    position=at(part.x, placed.board[3] + 0.02, part.z),
                    orientation=across,
                    material=LAMINATE,
                )
            )
    return pieces


def _plus_mark_pieces(footprint: Any, comp: Any, board: Board, model: PartModel) -> list[_Piece]:
    """A buzzer's "+" on top of its can, beside its + leg, where 2D prints it
    (``bodies.plus_mark``): two strokes a hair proud of the borrowed mesh's top."""
    at_local = plus_mark(footprint, board.pitch)
    if at_local is None or model.body is None or len(model.body.bounds) != 6:
        return []
    top = model.body.bounds[5]
    tx, ty = transform_offset(at_local[0], at_local[1], comp.rotation, comp.mirrored)
    x, y = comp.anchor.col * board.pitch + tx, -(comp.anchor.row * board.pitch + ty)
    rgb = _hex_rgb(PLUS_MARK_INK, LEGEND_RGB)
    return [
        _Piece(
            source=_box(size_x, size_y, _DECAL_PROUD_MM),
            rgb=rgb,
            position=(x, y, top + _DECAL_PROUD_MM / 2),
            material=INK,
        )
        for size_x, size_y in (
            (PLUS_MARK_MM, PLUS_MARK_STROKE_MM),
            (PLUS_MARK_STROKE_MM, PLUS_MARK_MM),
        )
    ]


#: The plastic of a header strip, under a module or holding its pins.
_HEADER_PLASTIC_RGB = (0.11, 0.12, 0.14)
#: How far a module's header pins stand out of the top of its board.
_MODULE_PIN_TIP_MM = 1.6
#: A header pin's section.
_MODULE_PIN_MM = 0.64


def _module_pieces(body: _WorldBody, footprint: Any, comp: Any, board: Board) -> list[_Piece]:
    """A module: its own board up on its seat, the header under it, its pins through it,
    and a block for what is on it. Its pin names are printed by ``build_pin_names``, which
    the View menu can turn off.

    THE HEADER IS WHAT HOLDS IT UP and what is actually soldered to this board: a female
    strip as tall as the seat (8.5 mm is a standard socket) or, soldered straight in, the
    plastic spacer of the module's own male pins. One strip per unbroken run of pins along
    a header row, so a 2 x 19 devkit stands on two strips and a module with pins three holes
    apart on single posts.

    WHAT IS ON THE MODULE is not in the id -- it carries its tallest part's height and no
    more. For a module the part's VALUE names and whose board the layout fits (an LM2596
    buck, an SN65HVD230 breakout, and the catalog's devkits, Nano, Pico and D1 mini:
    ``moduleart``), the parts themselves are drawn, none taller than that height; for every
    other one it is one dark block that tall in the middle of the board: an honest envelope
    rather than a guessed chip, and the height DRC measures either way.
    """
    dims = footprint.body.dims
    seat = float(dims.get("seat", MODULE_SEAT_SOCKETED_MM))
    top = float(dims.get("top", 2.0))
    pcb_top = seat + MODULE_PCB_MM
    pitch = board.pitch
    pieces: list[_Piece] = [
        _Piece(
            source=_box(body.size_x, body.size_y, MODULE_PCB_MM),
            # The module's own board colour where it has one -- a Pico is green -- or the
            # style's, as the 2D view and the STEP export have it.
            rgb=_rgb(board_colour_for(footprint, comp, pitch) or body.style.fill),
            position=(body.x, body.y, seat + MODULE_PCB_MM / 2),
            material=MASK,
        )
    ]

    # The header rows, in world axes: a part turned a quarter turns its rows with it.
    along_x = _module_rows_along_world_x(footprint, comp)
    rows: dict[float, list[float]] = {}
    for px, py in body.pins:
        across, along = (py, px) if along_x else (px, py)
        rows.setdefault(round(across, 3), []).append(along)
    for across, positions in rows.items():
        positions.sort()
        run = [positions[0]]
        for position in [*positions[1:], math.inf]:
            if position - run[-1] <= pitch * 1.05:
                run.append(position)
                continue
            length = run[-1] - run[0] + pitch
            middle = (run[0] + run[-1]) / 2
            size = (length, pitch, seat) if along_x else (pitch, length, seat)
            where = (middle, across) if along_x else (across, middle)
            pieces.append(
                _Piece(
                    source=_box(*size),
                    rgb=_HEADER_PLASTIC_RGB,
                    position=(where[0], where[1], seat / 2),
                    material=MOULDED,
                )
            )
            run = [position]

    # The pins, through the module's board and a little out of the top of it.
    stand = MODULE_PCB_MM + _MODULE_PIN_TIP_MM
    pieces.append(
        _Piece(
            source=_box(_MODULE_PIN_MM, _MODULE_PIN_MM, stand),
            rgb=LEAD_RGB,
            position=(0.0, 0.0, 0.0),
            material=TINNED,
            instances=tuple((px, py, seat + stand / 2) for px, py in body.pins),
        )
    )

    # The tinned pad each pin comes up through on the module's own board.
    pieces.append(
        _Piece(
            source=_cylinder(_MODULE_PAD_RADIUS_MM, 0.06, resolution=20),
            rgb=LEAD_RGB,
            position=(0.0, 0.0, 0.0),
            orientation=_ALONG_Z,
            material=TINNED,
            instances=tuple((px, py, pcb_top + 0.03) for px, py in body.pins),
        )
    )

    # What is on the module: the parts themselves, for a module the art table knows by
    # name and whose board it fits -- otherwise one block as tall as its tallest part.
    art = fit_module_art(footprint, comp, pitch)
    if art is not None:
        for placed in art:
            pieces.extend(_art_pieces(_art_solid(placed, comp, board, pcb_top)))
    else:
        block_x, block_y = module_block_size(body.size_x, body.size_y)
        pieces.append(
            _Piece(
                source=_box(block_x, block_y, top),
                rgb=_MODULE_BLOCK_RGB,
                position=(body.x, body.y, pcb_top + top / 2),
                material=MOULDED,
            )
        )

    return pieces + _through_hole_pieces(body, 0.0, blade=(_MODULE_PIN_MM, _MODULE_PIN_MM))


def _adapter_pieces(body: _WorldBody, footprint: Any) -> list[_Piece]:
    """A chip on its DIP adapter: two header strips, the adapter's board on them, the pins
    through it, and the chip -- its moulding, its gull-wing legs and its pin-1 dot.

    Built as a module is built, because it IS one: a small board standing on a male
    header's plastic. The chip is drawn from the footprint's ``dims``, the JEDEC outline
    the 2D view reads too, so the two views draw one chip.
    """
    dims = footprint.body.dims
    seat = float(dims.get("seat", MODULE_SEAT_SOLDERED_MM))
    pcb_top = seat + MODULE_PCB_MM
    along_x = body.axis == "x"

    def at(along: float, across: float, z: float) -> tuple[float, float, float]:
        return (body.x + along, body.y + across, z) if along_x else (body.x + across, body.y + along, z)

    def size(along: float, across: float, z: float) -> Any:
        return _box(along, across, z) if along_x else _box(across, along, z)

    pieces: list[_Piece] = [
        _Piece(
            source=_box(body.size_x, body.size_y, MODULE_PCB_MM),
            rgb=_rgb(body.style.fill),
            position=(body.x, body.y, seat + MODULE_PCB_MM / 2),
            material=MASK,
        )
    ]

    # One header strip under each row, as long as the row: the plastic that holds it up.
    rows: dict[float, list[float]] = {}
    for px, py in body.pins:
        across, along = (py - body.y, px - body.x) if along_x else (px - body.x, py - body.y)
        rows.setdefault(round(across, 3), []).append(along)
    pitch = body.along / max(1, len(body.pins) // 2)
    for across, positions in rows.items():
        middle = (min(positions) + max(positions)) / 2
        length = max(positions) - min(positions) + pitch
        pieces.append(
            _Piece(
                source=size(length, pitch, seat),
                rgb=_HEADER_PLASTIC_RGB,
                position=at(middle, across, seat / 2),
                material=MOULDED,
            )
        )
    # The header's short tails, through the adapter and as far past it as the footprint's
    # height allows for -- the same number, so the envelope DRC measures is the one drawn.
    pieces.append(
        _Piece(
            source=_box(_MODULE_PIN_MM, _MODULE_PIN_MM, ADAPTER_PIN_TAIL_MM),
            rgb=LEAD_RGB,
            position=(0.0, 0.0, 0.0),
            material=TINNED,
            instances=tuple((px, py, seat + ADAPTER_PIN_TAIL_MM / 2) for px, py in body.pins),
        )
    )
    pieces.append(
        _Piece(
            source=_cylinder(_MODULE_PAD_RADIUS_MM, 0.06, resolution=20),
            rgb=LEAD_RGB,
            position=(0.0, 0.0, 0.0),
            orientation=_ALONG_Z,
            material=TINNED,
            instances=tuple((px, py, pcb_top + 0.03) for px, py in body.pins),
        )
    )

    length = float(dims.get("chipLength", body.along * 0.5))
    width = float(dims.get("chipWidth", body.across * 0.4))
    span = float(dims.get("chipSpan", width * 1.5))
    height = float(dims.get("chipHeight", 1.5))
    leg_pitch = float(dims.get("chipPitch", 1.27))
    standoff = 0.1
    # The dot is printed proud of the moulding, so the moulding stops that much short of the
    # outline's height and the dot's top is the envelope's -- not 0.05 mm over it.
    dot_proud = 0.03
    moulding = height - standoff - dot_proud
    pieces.append(
        _Piece(
            source=_moulded_box(length, width, moulding) if along_x else _moulded_box(width, length, moulding),
            rgb=_ART_EPOXY_RGB,
            position=at(0.0, 0.0, pcb_top + standoff + moulding / 2),
            material=MOULDED,
        )
    )
    # Each leg in three straight runs, as ``_art_soic8`` draws an SO-8's: out of the body,
    # down, and the foot on its pad -- one instanced actor per run for every leg.
    per_side = max(1, len(footprint.pins) // 2)
    legs = [(index - (per_side - 1) / 2) * leg_pitch for index in range(per_side)]
    reach = (span - width) / 2
    leg = leg_pitch * 0.33
    shoulder = standoff + moulding * 0.45
    for run, out, z, tall in (
        (reach * 0.5, width / 2 + reach * 0.2, shoulder, 0.2),
        (reach * 0.2, width / 2 + reach * 0.45, (shoulder + 0.1) / 2, shoulder),
        (reach * 0.6, width / 2 + reach * 0.7, 0.1, 0.2),
    ):
        pieces.append(
            _Piece(
                source=size(leg, run, tall),
                rgb=LEAD_RGB,
                position=(0.0, 0.0, 0.0),
                material=TINNED,
                instances=tuple(
                    at(along, side * out, pcb_top + z) for side in (-1.0, 1.0) for along in legs
                ),
            )
        )
    if body.polarity is not None:
        # The dot in the chip's pin-1 corner: towards pin 1's row and pin 1's end.
        px, py = body.polarity
        pin_along, pin_across = (px - body.x, py - body.y) if along_x else (py - body.y, px - body.x)
        dot = min(0.4, width * 0.1)
        pieces.append(
            _Piece(
                source=_cylinder(dot, 0.05, resolution=16),
                rgb=_ART_DOT_RGB,
                position=at(
                    math.copysign(length / 2 - dot * 2.2, pin_along),
                    math.copysign(width / 2 - dot * 2.2, pin_across),
                    pcb_top + height - 0.025,
                ),
                orientation=_ALONG_Z,
                material=MOULDED,
            )
        )
    return pieces + _through_hole_pieces(body, 0.0, blade=(_MODULE_PIN_MM, _MODULE_PIN_MM))


#: The block standing for what is on a module nobody wrote a layout for.
_MODULE_BLOCK_RGB = (0.106, 0.114, 0.133)
#: The tinned pad round each of a module's pins, on the module's own board.
_MODULE_PAD_RADIUS_MM = 0.9


# ---------------------------------------------------------------------------
# What stands on a recognised module (``moduleart``)
# ---------------------------------------------------------------------------
#
# Small parts, each drawn from the few solids that make it read as itself at this view's
# zoom: a can's rolled rim and vent, a regulator's tab and legs, a trimmer's brass screw, a
# radio module's shield and antenna, a chip turned on its corner.
# They are not packages anybody solders here -- they are on somebody else's board -- so they
# need neither leads through a hole nor a footprint, only to be the right size in the right
# place. Their colours are what the parts are made of, named here once, because no
# archetype in ``bodies.BODY_STYLES`` is a ferrite or a chip resistor; a can takes the
# electrolytic's own colours from that table, so the two cans on a buck module are the
# colour of the one beside it on the board.

_ELECTROLYTIC_STYLE = BODY_STYLES["radial-electrolytic"]
_MODULE_STYLE = BODY_STYLES["module-board"]
_ART_FERRITE_RGB = _hex_rgb(ART_COLOURS["ferrite"], BODY_RGB)
_ART_FERRITE_TOP_RGB = _hex_rgb(ART_COLOURS["ferrite-top"], BODY_RGB)
_ART_EPOXY_RGB = _hex_rgb(ART_COLOURS["epoxy"], BODY_RGB)
_ART_TRIMMER_RGB = _hex_rgb(ART_COLOURS["trimmer"], BODY_RGB)
_ART_BRASS_RGB = _hex_rgb(ART_COLOURS["brass"], LEAD_RGB)
_ART_SLOT_RGB = _hex_rgb(ART_COLOURS["slot"], BODY_RGB)
_ART_RESISTOR_RGB = _hex_rgb(ART_COLOURS["resistor"], BODY_RGB)
_ART_MLCC_RGB = _hex_rgb(ART_COLOURS["mlcc"], BODY_RGB)
_ART_BAND_RGB = _hex_rgb(ART_COLOURS["band"], LEAD_RGB)
_ART_INK_RGB = _hex_rgb(ART_COLOURS["ink"], LEGEND_RGB)
_ART_DOT_RGB = _hex_rgb(ART_COLOURS["dot"], BODY_RGB)


@dataclass(frozen=True, slots=True)
class _ArtSolid:
    """One recognised part in the world: its centre on the module's board, its own axis
    as a world axis, and which way along it its feature faces."""

    kind: str
    x: float
    y: float
    #: The top of the module's board, which the part stands on.
    z: float
    length: float
    width: float
    height: float
    axis: str
    facing: float
    text: str
    #: For a part turned on its corner (``PlacedArt.diagonal``): the world angle, in degrees,
    #: of the corner its feature is at. ``axis`` and ``facing`` say nothing about it.
    corner: float | None = None
    antenna: float = 0.0
    inset: float = 0.0
    colour: str = ""
    pitch: float = 0.0
    #: Which side of its own axis a chip's pin 1 is on, as a world sign along the other axis
    #: (``PlacedArt.across``, turned with the part); 0 draws no dot.
    across: float = 0.0

    def at(self, along: float, across: float, z: float) -> tuple[float, float, float]:
        """A point ``along`` the part's own axis and ``across`` it from its centre, ``z``
        above the module's board."""
        if self.axis == "x":
            return (self.x + along, self.y + across, self.z + z)
        return (self.x + across, self.y + along, self.z + z)

    def box(self, along: float, across: float, height: float, *, moulded: bool = False) -> Any:
        """A box ``along`` x ``across`` x ``height`` in the part's own axes."""
        size_x, size_y = (along, across) if self.axis == "x" else (across, along)
        return _moulded_box(size_x, size_y, height) if moulded else _box(size_x, size_y, height)

    def printed(
        self, text: str, height: float, max_width: float, across: bool = False
    ) -> tuple[vtk.vtkPolyData | None, tuple[float, float, float]]:
        """``text`` laid flat, and the orientation that runs it along the part's own axis
        (or across it): along world x or world y, reading upright from the front."""
        along_x = (self.axis == "x") != across
        return _printed(text, height, max_width), (0.0, 0.0, 0.0 if along_x else 90.0)


def _art_solid(placed: PlacedArt, comp: Any, board: Board, base: float) -> _ArtSolid:
    """A part of a module's art, from the footprint's frame to the world -- the turn and
    the flip ``_world_body`` gives the module's own board."""
    tx, ty = transform_offset(placed.x, placed.y, comp.rotation, comp.mirrored)
    local = (float(placed.facing), 0.0) if placed.axis == "x" else (0.0, float(placed.facing))
    fx, fy = transform_offset(local[0], local[1], comp.rotation, comp.mirrored)
    fy = -fy  # rows run down, the world's y runs up
    along_x = abs(fx) > abs(fy)
    turned = int(comp.rotation) in (90, 270)
    size_x, size_y = (placed.size_y, placed.size_x) if turned else (placed.size_x, placed.size_y)
    # Turned on its corner (``moduleart.outline``), a part has a corner where its own axis
    # meets its edge, and that corner is its feature's.
    corner = math.degrees(math.atan2(fy, fx)) if placed.diagonal else None
    # What is across the part turns as its axis does: the same transform on the other axis.
    side = (0.0, float(placed.across)) if placed.axis == "x" else (float(placed.across), 0.0)
    sx, sy = transform_offset(side[0], side[1], comp.rotation, comp.mirrored)
    sy = -sy
    across = sy if along_x else sx
    return _ArtSolid(
        kind=placed.kind,
        x=comp.anchor.col * board.pitch + tx,
        y=-(comp.anchor.row * board.pitch + ty),
        z=base,
        length=size_x if along_x else size_y,
        width=size_y if along_x else size_x,
        height=placed.height,
        axis="x" if along_x else "y",
        facing=(1.0 if fx > 0 else -1.0) if along_x else (1.0 if fy > 0 else -1.0),
        text=placed.text,
        corner=corner,
        antenna=placed.antenna,
        inset=placed.inset,
        colour=placed.colour,
        pitch=placed.pitch,
        across=math.copysign(1.0, across) if across else 0.0,
    )


def _art_pieces(solid: _ArtSolid) -> list[_Piece]:
    """The solids of one part on a module's board."""
    return _ART_BUILDERS[solid.kind](solid)


def _art_can(s: _ArtSolid) -> list[_Piece]:
    """An electrolytic standing on the module: the sleeve rolled over the top and bottom of
    the can, a crimp groove above the seal, the aluminium top with its vent, and the stripe
    on the negative side -- ``_can_pieces`` in the round, because it is turned, not boxed."""
    r = min(s.length, s.width) / 2
    h = s.height
    recess = min(0.15, h * 0.05)
    profile = [
        (0.0, 0.0),
        (r - 0.4, 0.0),
        (r, 0.4),
        (r, 0.9),
        (r - 0.3, 1.1),
        (r, 1.3),
        (r, h - 0.5),
        (r - 0.15, h - 0.15),
        (r - 0.5, h),
        (r - 0.7, h),
        (r - 0.75, h - recess),
        (0.0, h - recess),
    ]
    pieces = [
        _Piece(
            source=_lathe(profile),
            rgb=_rgb(_ELECTROLYTIC_STYLE.fill),
            position=(s.x, s.y, s.z),
            material=SLEEVE,
        ),
        _Piece(
            source=_cylinder(r - 0.75, 0.04, resolution=40),
            rgb=_lit(_ELECTROLYTIC_STYLE.accent, 0.85),
            position=(s.x, s.y, s.z + h - recess + 0.02),
            orientation=_ALONG_Z,
            material=STEEL,
        ),
    ]
    for along_x in (True, False):
        size = (r * 1.3, 0.12, 0.05) if along_x else (0.12, r * 1.3, 0.05)
        pieces.append(
            _Piece(
                source=_box(*size),
                rgb=_lit(_ELECTROLYTIC_STYLE.accent, 0.4),
                position=(s.x, s.y, s.z + h - recess + 0.05),
                material=STEEL,
            )
        )
    # The stripe: thin radially, sitting just inside the sleeve, so it reads as printing.
    thickness = r * 0.2
    pieces.append(
        _Piece(
            source=s.box(thickness, r * 1.0, (h - 1.6) * 0.92),
            rgb=_rgb(_ELECTROLYTIC_STYLE.accent),
            position=s.at(s.facing * (r - thickness * 0.42), 0.0, 1.35 + (h - 1.6) / 2),
            material=INK,
        )
    )
    return pieces


def _art_inductor(s: _ArtSolid) -> list[_Piece]:
    """A shielded power inductor: a square ferrite case with rounded corners, and the round
    top of the drum core inside it, which is what tells it from a black box."""
    size = min(s.length, s.width)
    return [
        _Piece(
            source=_rounded_case(size, size, s.height, min(1.6, size * 0.14)),
            rgb=_ART_FERRITE_RGB,
            position=(s.x, s.y, s.z + s.height / 2),
            material=MOULDED,
        ),
        _Piece(
            source=_cylinder(size * 0.36, 0.05, resolution=40),
            rgb=_ART_FERRITE_TOP_RGB,
            position=(s.x, s.y, s.z + s.height + 0.02),
            orientation=_ALONG_Z,
            material=MOULDED,
        ),
    ]


#: A D2PAK's tab behind its body, and how far its legs reach out in front.
_TO263_TAB_MM = 1.3
_TO263_LEGS_MM = 2.5
#: TO-263-5: five legs 1.7 mm apart.
_TO263_LEG_PITCH_MM = 1.7


def _art_to263(s: _ArtSolid) -> list[_Piece]:
    """A D2PAK lying on the module: the moulded body, the metal tab it is soldered down by
    showing behind it, and five gull-wing legs out of the front, with its part number on
    top. The legs are what make it a regulator rather than a black tile."""
    half = s.length / 2
    body = s.length - _TO263_TAB_MM - _TO263_LEGS_MM
    body_mid = (-half + _TO263_TAB_MM + half - _TO263_LEGS_MM) / 2
    f = s.facing
    pieces = [
        _Piece(
            source=s.box(body, s.width, s.height, moulded=True),
            rgb=_ART_EPOXY_RGB,
            position=s.at(f * body_mid, 0.0, s.height / 2),
            material=MOULDED,
        ),
        _Piece(
            source=s.box(_TO263_TAB_MM + 0.6, s.width * 0.86, 0.5),
            rgb=LEAD_RGB,
            position=s.at(f * (-half + (_TO263_TAB_MM + 0.6) / 2), 0.0, 0.25),
            material=TINNED,
        ),
    ]
    front = half - _TO263_LEGS_MM  # where the legs leave the body
    for index in range(5):
        across = (index - 2) * _TO263_LEG_PITCH_MM
        for along, length, z, height in (
            (front + 0.45, 0.9, 1.5, 0.4),  # out of the body
            (front + 1.05, 0.4, 0.85, 1.7),  # bent down
            (half - 0.65, 1.3, 0.17, 0.34),  # the foot soldered to the pad
        ):
            pieces.append(
                _Piece(
                    source=s.box(length, 0.8, height),
                    rgb=LEAD_RGB,
                    position=s.at(f * along, across, z),
                    material=TINNED,
                )
            )
    if s.text:
        glyphs, orientation = s.printed(s.text, body * 0.13, s.width * 0.8, across=True)
        if glyphs is not None:
            pieces.append(
                _Piece(
                    source=glyphs,
                    rgb=_ART_INK_RGB,
                    position=s.at(f * body_mid, 0.0, s.height + 0.02),
                    orientation=orientation,
                    material=INK,
                )
            )
    return pieces


def _art_trimpot(s: _ArtSolid) -> list[_Piece]:
    """A multi-turn trimmer standing on edge: the blue case and the slotted brass screw at
    one end of its top, which is the part of a buck module anybody touches."""
    screw_r = min(1.1, s.width * 0.25)
    screw_h = 0.8
    along = s.facing * (s.length / 2 - screw_r - 0.45)
    case = s.height - screw_h
    return [
        _Piece(
            source=s.box(s.length, s.width, case, moulded=True),
            rgb=_ART_TRIMMER_RGB,
            position=s.at(0.0, 0.0, case / 2),
            material=GLOSS,
        ),
        _Piece(
            source=_cylinder(screw_r, screw_h, resolution=24),
            rgb=_ART_BRASS_RGB,
            position=s.at(along, 0.0, case + screw_h / 2),
            orientation=_ALONG_Z,
            material=PLATED,
        ),
        _Piece(
            source=s.box(0.35, screw_r * 1.9, 0.3),
            rgb=_ART_SLOT_RGB,
            position=s.at(along, 0.0, case + screw_h - 0.15),
            material=MOULDED,
        ),
    ]


_ART_TRIMMER_BASE_RGB = _hex_rgb(ART_COLOURS["trimmer-base"], BODY_RGB)
_ART_ROTOR_RGB = _hex_rgb(ART_COLOURS["rotor"], LEAD_RGB)


def _art_trimmer(s: _ArtSolid) -> list[_Piece]:
    """A single-turn SMD trimmer: its square base, the round metal rotor on it, and the
    slot a screwdriver turns it by -- the rotor's top is the part's height."""
    radius = min(s.length, s.width) * 0.4
    base = s.height * 0.45
    rotor = s.height - base
    return [
        _Piece(
            source=s.box(s.length, s.width, base, moulded=True),
            rgb=_ART_TRIMMER_BASE_RGB,
            position=s.at(0.0, 0.0, base / 2),
            material=MOULDED,
        ),
        _Piece(
            source=_cylinder(radius, rotor, resolution=24),
            rgb=_ART_ROTOR_RGB,
            position=s.at(0.0, 0.0, base + rotor / 2),
            orientation=_ALONG_Z,
            material=PLATED,
        ),
        _Piece(
            source=s.box(radius * 1.4, 0.3, 0.2),
            rgb=_ART_SLOT_RGB,
            position=s.at(0.0, 0.0, s.height - 0.1),
            material=MOULDED,
        ),
    ]


def _art_gull_wing(s: _ArtSolid) -> list[_Piece]:
    """A TSSOP or an SSOP: the body on its stand-off, gull-wing legs down each long side as
    ``_art_soic8`` draws an SO-8's -- as many, as far apart and reaching as far as
    ``moduleart.GULL_WING_LEGS`` says for the kind -- and the pin-1 dot."""
    count, pitch, reach = GULL_WING_LEGS[s.kind]
    body_w = s.width - 2 * reach
    standoff = 0.1
    body_h = s.height - standoff
    pieces = [
        _Piece(
            source=s.box(s.length, body_w, body_h, moulded=True),
            rgb=_ART_EPOXY_RGB,
            position=s.at(0.0, 0.0, standoff + body_h / 2),
            material=MOULDED,
        )
    ]
    legs = [(index - (count - 1) / 2) * pitch for index in range(count)]
    shoulder_z = standoff + body_h * 0.45
    for run, across, z, height in (
        (reach * 0.5, body_w / 2 + reach * 0.2, shoulder_z, 0.15),
        (reach * 0.2, body_w / 2 + reach * 0.45, (shoulder_z + 0.08) / 2, shoulder_z),
        (reach * 0.6, body_w / 2 + reach * 0.7, 0.08, 0.15),
    ):
        pieces.append(
            _Piece(
                source=s.box(0.3, run, height),
                rgb=LEAD_RGB,
                position=(0.0, 0.0, 0.0),
                material=TINNED,
                instances=tuple(s.at(along, side * across, z) for side in (-1.0, 1.0) for along in legs),
            )
        )
    if s.across:
        end, side, radius = gull_wing_dot(body_w / 2)
        pieces.append(
            _Piece(
                source=_cylinder(radius, 0.05, resolution=16),
                rgb=_ART_DOT_RGB,
                position=s.at(
                    s.facing * (s.length / 2 - end), s.across * (body_w / 2 - side), s.height - 0.025
                ),
                orientation=_ALONG_Z,
                material=MOULDED,
            )
        )
    return pieces


def _art_shield(s: _ArtSolid) -> list[_Piece]:
    """A metal can soldered onto the module's board, with what its maker etches on it."""
    pieces = [
        _Piece(
            source=s.box(s.length, s.width, s.height),
            rgb=_ART_SHIELD_RGB,
            position=s.at(0.0, 0.0, s.height / 2),
            material=STEEL,
        )
    ]
    if s.text:
        glyphs, orientation = s.printed(s.text, min(1.3, s.width * 0.09), s.width * 0.85, across=True)
        if glyphs is not None:
            pieces.append(
                _Piece(
                    source=glyphs,
                    rgb=_ART_ETCH_RGB,
                    position=s.at(0.0, 0.0, s.height + 0.02),
                    orientation=orientation,
                    material=INK,
                )
            )
    return pieces


def _art_ufl(s: _ArtSolid) -> list[_Piece]:
    """A U.FL socket: its square base and the gold ring standing on it, a pin in the middle."""
    base = min(0.3, s.height * 0.3)
    ring = min(s.length, s.width) * 0.38
    rise = s.height - base
    return [
        _Piece(
            source=s.box(s.length, s.width, base),
            rgb=_ART_PACKAGE_RGB,
            position=s.at(0.0, 0.0, base / 2),
            material=MOULDED,
        ),
        _Piece(
            source=_cylinder(ring, rise, resolution=24),
            rgb=_ART_BRASS_RGB,
            position=s.at(0.0, 0.0, base + rise / 2),
            orientation=_ALONG_Z,
            material=PLATED,
        ),
        _Piece(
            source=_cylinder(ring * 0.6, 0.06, resolution=20),
            rgb=_ART_MOUTH_RGB,
            position=s.at(0.0, 0.0, s.height - 0.03),
            orientation=_ALONG_Z,
            material=MOULDED,
        ),
    ]


#: An SO-8's legs: how far they reach out from the body each side, and where along it.
_SOIC_REACH_MM = 1.05
_SOIC_LEGS_MM = (-1.905, -0.635, 0.635, 1.905)


def _art_soic8(s: _ArtSolid) -> list[_Piece]:
    """An SO-8: the body on its stand-off, four gull-wing legs down each long side, the
    pin-1 dot and the part's own marking."""
    body_w = s.width - 2 * _SOIC_REACH_MM
    standoff = 0.1
    body_h = s.height - standoff
    pieces = [
        _Piece(
            source=s.box(s.length, body_w, body_h, moulded=True),
            rgb=_ART_EPOXY_RGB,
            position=s.at(0.0, 0.0, standoff + body_h / 2),
            material=MOULDED,
        )
    ]
    # Each leg in three straight runs -- out of the body, down, and the foot on its pad --
    # one instanced actor per run for all eight legs.
    shoulder_z = standoff + body_h * 0.45
    for reach, across, z, height in (
        (0.55, body_w / 2 + 0.2, shoulder_z, 0.2),
        (0.2, body_w / 2 + 0.45, (shoulder_z + 0.1) / 2, shoulder_z),
        (0.65, body_w / 2 + _SOIC_REACH_MM - 0.32, 0.1, 0.2),
    ):
        pieces.append(
            _Piece(
                source=s.box(0.42, reach, height),
                rgb=LEAD_RGB,
                position=(0.0, 0.0, 0.0),
                material=TINNED,
                instances=tuple(
                    s.at(along, side * across, z)
                    for side in (-1.0, 1.0)
                    for along in _SOIC_LEGS_MM
                ),
            )
        )
    if s.across:
        pieces.append(
            _Piece(
                source=_cylinder(0.32, 0.05, resolution=16),
                rgb=_ART_DOT_RGB,
                position=s.at(
                    s.facing * (s.length / 2 - 0.75), s.across * (body_w / 2 - 0.7), s.height + 0.02
                ),
                orientation=_ALONG_Z,
                material=MOULDED,
            )
        )
    if s.text:
        glyphs, orientation = s.printed(s.text, body_w * 0.24, s.length * 0.7)
        if glyphs is not None:
            pieces.append(
                _Piece(
                    source=glyphs,
                    rgb=_ART_INK_RGB,
                    position=s.at(0.0, 0.2, s.height + 0.02),
                    orientation=orientation,
                    material=INK,
                )
            )
    return pieces


def _art_sma(s: _ArtSolid) -> list[_Piece]:
    """A moulded SMD diode: the black body, the grey cathode band, the tinned tabs -- or,
    given a colour, a tantalum moulded in it, its + band a darker shade (as 2D has it)."""
    body = _hex_rgb(s.colour, _ART_EPOXY_RGB) if s.colour else _ART_EPOXY_RGB
    shade = 100 / TANTALUM_BAND_SHADE
    band = (body[0] * shade, body[1] * shade, body[2] * shade) if s.colour else _ART_BAND_RGB
    pieces = [
        _Piece(
            source=s.box(s.length, s.width, s.height, moulded=True),
            rgb=body,
            position=s.at(0.0, 0.0, s.height / 2),
            material=MOULDED,
        ),
        _Piece(
            source=s.box(0.7, s.width + 0.04, s.height + 0.04),
            rgb=band,
            position=s.at(s.facing * (s.length / 2 - 0.75), 0.0, s.height / 2),
            material=INK,
        ),
    ]
    for end in (-1.0, 1.0):
        pieces.append(
            _Piece(
                source=s.box(0.6, s.width * 0.55, 0.22),
                rgb=LEAD_RGB,
                position=s.at(end * (s.length / 2 + 0.15), 0.0, 0.11),
                material=TINNED,
            )
        )
    return pieces


def _art_chip(s: _ArtSolid, rgb: tuple[float, float, float], material: tuple[float, float]) -> list[_Piece]:
    """A 0805 part: its body between two tinned end caps."""
    cap = min(0.4, s.length * 0.2)
    pieces = [
        _Piece(
            source=s.box(s.length - 2 * cap, s.width, s.height),
            rgb=rgb,
            position=s.at(0.0, 0.0, s.height / 2),
            material=material,
        )
    ]
    for end in (-1.0, 1.0):
        pieces.append(
            _Piece(
                source=s.box(cap, s.width + 0.02, s.height + 0.02),
                rgb=LEAD_RGB,
                position=s.at(end * (s.length / 2 - cap / 2), 0.0, s.height / 2),
                material=TINNED,
            )
        )
    return pieces


def _art_silk(s: _ArtSolid) -> list[_Piece]:
    """Printing on the module's own board, in its silkscreen's colour."""
    glyphs, orientation = s.printed(s.text, s.width, s.length)
    if glyphs is None:
        return []
    return [
        _Piece(
            source=glyphs,
            rgb=_rgb(_MODULE_STYLE.accent),
            position=s.at(0.0, 0.0, _DECAL_PROUD_MM),
            orientation=orientation,
            material=INK,
        )
    ]


#: A radio module's own board, its shield can, the antenna trace printed past the can,
#: and what is etched on the can.
_ART_RF_BOARD_RGB = _hex_rgb(ART_COLOURS["rf-board"], BODY_RGB)
_ART_RF_BOARD_MM = 0.8
_ART_SHIELD_RGB = _hex_rgb(ART_COLOURS["shield"], LEAD_RGB)
_ART_ANTENNA_RGB = _hex_rgb(ART_COLOURS["antenna"], PAD_RGB)
_ART_ETCH_RGB = _hex_rgb(ART_COLOURS["etch"], BODY_RGB)
#: A USB socket's shell, and the dark of its mouth.
_ART_USB_RGB = _hex_rgb(ART_COLOURS["usb"], LEAD_RGB)
_ART_MOUTH_RGB = _hex_rgb(ART_COLOURS["mouth"], BODY_RGB)
#: A tactile switch with nothing said about its colour: a black body under a steel frame.
_ART_SWITCH_RGB = _hex_rgb(ART_COLOURS["switch"], BODY_RGB)
_ART_FRAME_RGB = _hex_rgb(ART_COLOURS["frame"], LEAD_RGB)
#: A chip LED with nothing said about its lens: water-clear over a white package.
_ART_LENS_RGB = _hex_rgb(ART_COLOURS["lens"], BODY_RGB)
_ART_PACKAGE_RGB = _hex_rgb(ART_COLOURS["package"], BODY_RGB)
#: A crystal's ceramic base under its lid.
_ART_CERAMIC_RGB = _hex_rgb(ART_COLOURS["ceramic"], BODY_RGB)


def _art_rf_module(s: _ArtSolid) -> list[_Piece]:
    """A radio module: its own dark board, the shield can over all of it but the antenna,
    the antenna's meander printed on what the can leaves bare, and the module's name
    etched across the can -- the can and the antenna are what tell a WROOM from a chip."""
    board = min(_ART_RF_BOARD_MM, s.height / 3)
    f = s.facing
    pieces = [
        _Piece(
            source=s.box(s.length, s.width, board),
            rgb=_ART_RF_BOARD_RGB,
            position=s.at(0.0, 0.0, board / 2),
            material=MASK,
        )
    ]
    # The can, from the far end's inset to where the antenna starts.
    can_length = s.length - s.antenna - s.inset
    can_width = s.width - 2 * s.inset
    can_height = s.height - board
    can_mid = f * (s.inset - s.antenna) / 2
    pieces.append(
        _Piece(
            source=s.box(can_length, can_width, can_height, moulded=True),
            rgb=_ART_SHIELD_RGB,
            position=s.at(can_mid, 0.0, board + can_height / 2),
            material=STEEL,
        )
    )
    # The antenna: a row of teeth standing on a feed line across the bare end, printed
    # copper under the mask.
    teeth = 5
    trace = 0.35
    reach = s.width * 0.8
    depth = s.antenna * 0.55
    near = f * (s.length / 2 - s.antenna / 2 - depth / 2)  # the feed line
    far = near + f * depth
    step = reach / (2 * teeth - 1)
    proud = board + 0.02
    pieces.append(
        _Piece(
            source=s.box(trace, reach, 0.03),
            rgb=_ART_ANTENNA_RGB,
            position=s.at(near, 0.0, proud),
            material=MASK,
        )
    )
    for index in range(2 * teeth):
        across = -reach / 2 + index * step
        pieces.append(
            _Piece(
                source=s.box(depth, trace, 0.03),
                rgb=_ART_ANTENNA_RGB,
                position=s.at((near + far) / 2, across, proud),
                material=MASK,
            )
        )
        if index % 2 == 0:
            pieces.append(
                _Piece(
                    source=s.box(trace, step, 0.03),
                    rgb=_ART_ANTENNA_RGB,
                    position=s.at(far, across + step / 2, proud),
                    material=MASK,
                )
            )
    if s.text:
        glyphs, orientation = s.printed(
            s.text, min(1.3, can_width * 0.09), can_width * 0.85, across=True
        )
        if glyphs is not None:
            pieces.append(
                _Piece(
                    source=glyphs,
                    rgb=_ART_ETCH_RGB,
                    position=s.at(can_mid, 0.0, s.height + 0.02),
                    orientation=orientation,
                    material=INK,
                )
            )
    return pieces


def _art_usb(s: _ArtSolid) -> list[_Piece]:
    """A USB socket: its metal shell, and the dark of its mouth at the end a cable goes in.
    The mouth is inside the part's length, so a socket flush with the module's edge does
    not stand past it."""
    mouth = 0.08
    return [
        _Piece(
            source=s.box(s.length - mouth, s.width, s.height, moulded=True),
            rgb=_ART_USB_RGB,
            position=s.at(-s.facing * mouth / 2, 0.0, s.height / 2),
            material=STEEL,
        ),
        _Piece(
            source=s.box(mouth, s.width * 0.82, s.height * 0.62),
            rgb=_ART_MOUTH_RGB,
            position=s.at(s.facing * (s.length / 2 - mouth / 2), 0.0, s.height / 2),
            material=MOULDED,
        ),
    ]


def _art_button(s: _ArtSolid) -> list[_Piece]:
    """A tactile switch pressed from above: its body, and its round cap. A switch whose
    colour is not said is black under a steel frame; one that is (a Pico's white BOOTSEL)
    is that colour all over."""
    body_h = s.height * 0.6
    cap_h = s.height - body_h
    coloured = bool(s.colour)
    cap_rgb = _hex_rgb(s.colour, _ART_SWITCH_RGB)
    body_rgb = (cap_rgb[0] * 0.88, cap_rgb[1] * 0.88, cap_rgb[2] * 0.88) if coloured else cap_rgb
    pieces = [
        _Piece(
            source=s.box(s.length, s.width, body_h, moulded=True),
            rgb=body_rgb,
            position=s.at(0.0, 0.0, body_h / 2),
            material=MOULDED,
        ),
        _Piece(
            source=_cylinder(min(s.length, s.width) * 0.3, cap_h, resolution=28),
            rgb=cap_rgb,
            position=s.at(0.0, 0.0, body_h + cap_h / 2),
            orientation=_ALONG_Z,
            material=MOULDED,
        ),
    ]
    if not coloured:
        pieces.append(
            _Piece(
                source=s.box(s.length - 0.5, s.width - 0.5, 0.06),
                rgb=_ART_FRAME_RGB,
                position=s.at(0.0, 0.0, body_h + 0.03),
                material=STEEL,
            )
        )
    return pieces


def _art_side_button(s: _ArtSolid) -> list[_Piece]:
    """A tactile switch pressed from the side: a steel-framed body and its cap standing
    out of the ``facing`` end, which is the module's edge."""
    cap = min(0.6, s.length / 3)
    body = s.length - cap
    return [
        _Piece(
            source=s.box(body, s.width, s.height, moulded=True),
            rgb=_ART_FRAME_RGB,
            position=s.at(-s.facing * cap / 2, 0.0, s.height / 2),
            material=STEEL,
        ),
        _Piece(
            source=s.box(cap, s.width * 0.4, s.height * 0.55),
            rgb=_ART_SWITCH_RGB,
            position=s.at(s.facing * (s.length / 2 - cap / 2), 0.0, s.height / 2),
            material=MOULDED,
        ),
    ]


def _art_led(s: _ArtSolid) -> list[_Piece]:
    """A chip LED: its lens between two tinned ends, in the colour it is said to be. A
    square one is an RGB LED: a white package with its round, clear cup on top."""
    if abs(s.length - s.width) < 0.3:
        return [
            _Piece(
                source=s.box(s.length, s.width, s.height * 0.8, moulded=True),
                rgb=_ART_PACKAGE_RGB,
                position=s.at(0.0, 0.0, s.height * 0.4),
                material=MOULDED,
            ),
            _Piece(
                source=_cylinder(min(s.length, s.width) * 0.36, s.height * 0.2, resolution=28),
                rgb=_hex_rgb(s.colour, _ART_LENS_RGB),
                position=s.at(0.0, 0.0, s.height * 0.9),
                orientation=_ALONG_Z,
                material=LENS,
            ),
        ]
    cap = min(0.3, s.length * 0.2)
    die = min(s.width, s.length) * 0.3
    pieces = [
        _Piece(
            source=s.box(s.length - 2 * cap, s.width, s.height),
            rgb=_hex_rgb(s.colour, _ART_LENS_RGB),
            position=s.at(0.0, 0.0, s.height / 2),
            material=LENS,
        ),
        # The die under the lens, which is what tells an LED from a capacitor its size.
        _Piece(
            source=s.box(die, die, 0.03),
            rgb=_ART_DOT_RGB,
            position=s.at(0.0, 0.0, s.height + 0.015),
            material=MOULDED,
        ),
    ]
    for end in (-1.0, 1.0):
        pieces.append(
            _Piece(
                source=s.box(cap, s.width, s.height * 0.7),
                rgb=LEAD_RGB,
                position=s.at(end * (s.length / 2 - cap / 2), 0.0, s.height * 0.35),
                material=TINNED,
            )
        )
    return pieces


def _art_qfn_on_corner(s: _ArtSolid) -> list[_Piece]:
    """A leadless chip turned on its corner, as the Pro Micro's ATmega32U4 is: the same body,
    pad ends, pin-1 dot and marking as ``_art_qfn``, built in the chip's own frame and turned
    as one, so the pad ends are one mesh and not a hundred actors."""
    body = s.length
    turn = s.corner - 45.0 if s.corner is not None else 0.0
    corner = math.radians(s.corner if s.corner is not None else 45.0)
    pad = 0.28
    pitch = 0.5
    show = 0.05 - pad / 2
    count = max(int((body - 1.0) / pitch), 1)
    ends = _Mesh()
    for sign in (-1.0, 1.0):
        for index in range(count):
            offset = (index - (count - 1) / 2) * pitch
            _mesh_box(ends, (offset, sign * (body / 2 + show), 0.08), (pad, pad, 0.16))
            _mesh_box(ends, (sign * (body / 2 + show), offset, 0.08), (pad, pad, 0.16))
    pieces = [
        _Piece(
            source=_moulded_box(body, body, s.height),
            rgb=_ART_EPOXY_RGB,
            position=(s.x, s.y, s.z + s.height / 2),
            orientation=(0.0, 0.0, turn),
            material=MOULDED,
        ),
        _Piece(
            source=ends.data(),
            rgb=LEAD_RGB,
            position=(s.x, s.y, s.z),
            orientation=(0.0, 0.0, turn),
            material=TINNED,
        ),
    ]
    # Its feature is the corner on the axis: the dot sits in from that corner.
    dot = min(0.35, body * 0.1)
    reach = (body / 2 - dot * 2.2) * math.sqrt(2.0)
    pieces.append(
        _Piece(
            source=_cylinder(dot, 0.05, resolution=16),
            rgb=_ART_DOT_RGB,
            position=(
                s.x + reach * math.cos(corner),
                s.y + reach * math.sin(corner),
                s.z + s.height + 0.02,
            ),
            orientation=_ALONG_Z,
            material=MOULDED,
        )
    )
    if s.text:
        glyphs = _printed(s.text, body * 0.11, body * 0.8)
        if glyphs is not None:
            # Along a side, and the way up that reads from the front.
            upright = turn + 180.0 if math.cos(math.radians(turn)) < -1e-9 else turn
            pieces.append(
                _Piece(
                    source=glyphs,
                    rgb=_ART_INK_RGB,
                    position=(s.x, s.y, s.z + s.height + 0.02),
                    orientation=(0.0, 0.0, upright),
                    material=INK,
                )
            )
    return pieces


def _art_qfn(s: _ArtSolid) -> list[_Piece]:
    """A leadless chip: the flat body, the ends of its pads showing round the bottom edge,
    the pin-1 dot and its marking."""
    if s.corner is not None:
        return _art_qfn_on_corner(s)
    pad = 0.28
    pitch = 0.5
    pieces = [
        _Piece(
            source=s.box(s.length, s.width, s.height, moulded=True),
            rgb=_ART_EPOXY_RGB,
            position=s.at(0.0, 0.0, s.height / 2),
            material=MOULDED,
        )
    ]
    # Showing a twentieth of a millimetre past the body, which is all of a pad anybody sees.
    show = 0.05 - pad / 2
    ends: list[tuple[float, float, float]] = []
    for along_side, span in ((False, s.width), (True, s.length)):
        count = max(int((span - 1.0) / pitch), 1)
        for sign in (-1.0, 1.0):
            for index in range(count):
                offset = (index - (count - 1) / 2) * pitch
                if along_side:
                    ends.append(s.at(offset, sign * (s.width / 2 + show), 0.08))
                else:
                    ends.append(s.at(sign * (s.length / 2 + show), offset, 0.08))
    pieces.append(
        _Piece(
            source=_box(pad, pad, 0.16),
            rgb=LEAD_RGB,
            position=(0.0, 0.0, 0.0),
            material=TINNED,
            instances=tuple(ends),
        )
    )
    dot = min(0.35, min(s.length, s.width) * 0.1)
    if s.across:
        pieces.append(
            _Piece(
                source=_cylinder(dot, 0.05, resolution=16),
                rgb=_ART_DOT_RGB,
                position=s.at(
                    s.facing * (s.length / 2 - dot * 2.2),
                    s.across * (s.width / 2 - dot * 2.2),
                    s.height + 0.02,
                ),
                orientation=_ALONG_Z,
                material=MOULDED,
            )
        )
    if s.text:
        glyphs, orientation = s.printed(s.text, s.width * 0.16, s.length * 0.75)
        if glyphs is not None:
            pieces.append(
                _Piece(
                    source=glyphs,
                    rgb=_ART_INK_RGB,
                    position=s.at(0.0, 0.0, s.height + 0.02),
                    orientation=orientation,
                    material=INK,
                )
            )
    return pieces


def _mesh_box(mesh: _Mesh, centre: tuple[float, float, float], size: tuple[float, float, float]) -> None:
    """A box's six faces, outward, into ``mesh``: for the many small solids of one part that
    turn together, where an actor each would cost more than the part."""
    (cx, cy, cz), (sx, sy, sz) = centre, size
    x0, x1, y0, y1, z0, z1 = cx - sx / 2, cx + sx / 2, cy - sy / 2, cy + sy / 2, cz - sz / 2, cz + sz / 2
    for ring in (
        [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)],
        [(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)],
        [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)],
        [(x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)],
        [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)],
        [(x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)],
    ):
        mesh.polygon(ring)


def _art_block(s: _ArtSolid) -> list[_Piece]:
    """A moulded block standing on the module: a pin header's plastic, a jumper's cap."""
    return [
        _Piece(
            source=s.box(s.length, s.width, s.height),
            rgb=_hex_rgb(s.colour, BODY_RGB),
            position=s.at(0.0, 0.0, s.height / 2),
            material=MOULDED,
        )
    ]


def _art_quad(s: _ArtSolid, kind: str) -> list[_Piece]:
    """A TQFP-32 or an LQFP-48: the thin body on its stand-off and its gull-wing legs down each side,
    turned on its corner when the module has it so (a Nano's ATmega). Built in the chip's
    own frame and turned as one: thirty-two legs are one actor, not ninety-six."""
    count, pitch, leg = QUAD_LEGS[kind]
    body = TQFP32_BODY_MM
    reach = (s.length - body) / 2
    standoff = 0.1
    body_h = s.height - standoff
    if s.corner is not None:
        # The chip's sides at an eighth of a turn from its corner, which is its feature.
        turn = s.corner - 45.0
        towards = (math.cos(math.radians(s.corner)), math.sin(math.radians(s.corner)))
    else:
        turn = 0.0 if s.axis == "x" else 90.0
        # Square on the board, its pin-1 corner: at ``facing`` along it and ``across``.
        towards = (s.facing, s.across) if s.axis == "x" else (s.across, s.facing)
    legs = _Mesh()
    shoulder = standoff + body_h * 0.45
    for side in range(4):
        for index in range(count):
            offset = (index - (count - 1) / 2) * pitch
            for out, length, z, height in (
                (body / 2 + reach * 0.25, reach * 0.5, shoulder, 0.15),  # out of the body
                (body / 2 + reach * 0.55, 0.15, (shoulder + 0.05) / 2, shoulder),  # down
                (body / 2 + reach * 0.8, reach * 0.4, 0.06, 0.12),  # the foot on its pad
            ):
                if side == 0:
                    legs_at, size = (out, offset), (length, leg)
                elif side == 1:
                    legs_at, size = (-out, offset), (length, leg)
                elif side == 2:
                    legs_at, size = (offset, out), (leg, length)
                else:
                    legs_at, size = (offset, -out), (leg, length)
                _mesh_box(legs, (legs_at[0], legs_at[1], z), (size[0], size[1], height))
    pieces = [
        _Piece(
            source=_moulded_box(body, body, body_h, chamfer=0.2),
            rgb=_ART_EPOXY_RGB,
            position=(s.x, s.y, s.z + standoff + body_h / 2),
            orientation=(0.0, 0.0, turn),
            material=MOULDED,
        ),
        _Piece(
            source=legs.data(),
            rgb=LEAD_RGB,
            position=(s.x, s.y, s.z),
            orientation=(0.0, 0.0, turn),
            material=TINNED,
        ),
    ]
    # The pin-1 dot, in from the corner its feature is at.
    dot = (body / 2 - 1.0) * math.sqrt(2.0) if s.corner is not None else body / 2 - 1.0
    if s.corner is not None or s.across:
        pieces.append(
            _Piece(
                source=_cylinder(0.4, 0.05, resolution=16),
                rgb=_ART_DOT_RGB,
                position=(s.x + towards[0] * dot, s.y + towards[1] * dot, s.z + s.height + 0.02),
                orientation=_ALONG_Z,
                material=MOULDED,
            )
        )
    if s.text:
        glyphs = _printed(s.text, body * 0.11, body * 0.8)
        if glyphs is not None:
            # Along a side, and the way up that reads from the front.
            upright = turn + 180.0 if math.cos(math.radians(turn)) < -1e-9 else turn
            pieces.append(
                _Piece(
                    source=glyphs,
                    rgb=_ART_INK_RGB,
                    position=(s.x, s.y, s.z + s.height + 0.02),
                    orientation=(0.0, 0.0, upright),
                    material=INK,
                )
            )
    return pieces


#: A SOT-223's body across its own axis, how far its tab and legs reach out of it, and its
#: three legs' width and pitch.
_SOT223_BODY_MM = 3.5
_SOT223_LEG_MM = 0.7
_SOT223_LEG_PITCH_MM = 2.3


def _art_sot223(s: _ArtSolid) -> list[_Piece]:
    """A SOT-223 regulator lying flat: its body, the wide tab out of one side and three
    legs out of the other, each bent down to its pad."""
    f = s.facing
    reach = (s.length - _SOT223_BODY_MM) / 2
    pieces = [
        _Piece(
            source=s.box(_SOT223_BODY_MM, s.width, s.height, moulded=True),
            rgb=_ART_EPOXY_RGB,
            position=s.at(0.0, 0.0, s.height / 2),
            material=MOULDED,
        )
    ]
    edge = _SOT223_BODY_MM / 2
    # Three legs on the ``facing`` side, and the tab on the other.
    leads = [(f, index * _SOT223_LEG_PITCH_MM, _SOT223_LEG_MM) for index in (-1, 0, 1)]
    leads.append((-f, 0.0, s.width * 0.47))
    for side, where, wide in leads:
        for along, length, z, height in (
            (edge + reach * 0.2, reach * 0.4, s.height * 0.45, 0.25),  # out of the body
            (edge + reach * 0.45, 0.25, s.height * 0.24, s.height * 0.45),  # down
            (edge + reach * 0.75, reach * 0.5, 0.12, 0.24),  # the foot
        ):
            pieces.append(
                _Piece(
                    source=s.box(length, wide, height),
                    rgb=LEAD_RGB,
                    position=s.at(side * along, where, z),
                    material=TINNED,
                )
            )
    return pieces


def _art_sot23(s: _ArtSolid) -> list[_Piece]:
    """A SOT-23: the small body, two legs out of one long side and one out of the other --
    or a SOT-23-5's three and two (``moduleart.SOT23_LEGS``)."""
    f = s.facing
    back, front = SOT23_LEGS[s.kind]
    body = s.length * 0.55
    standoff = 0.08
    body_h = s.height - standoff
    reach = (s.length - body) / 2
    pieces = [
        _Piece(
            source=s.box(body, s.width, body_h, moulded=True),
            rgb=_ART_EPOXY_RGB,
            position=s.at(0.0, 0.0, standoff + body_h / 2),
            material=MOULDED,
        )
    ]
    shoulder = standoff + body_h * 0.4
    legs = [(-f, s.width * at) for at in back] + [(f, s.width * at) for at in front]
    for side, across in legs:
        for along, length, z, height in (
            (body / 2 + reach * 0.25, reach * 0.5, shoulder, 0.12),
            (body / 2 + reach * 0.55, 0.12, shoulder / 2, shoulder),
            (body / 2 + reach * 0.8, reach * 0.4, 0.05, 0.1),
        ):
            pieces.append(
                _Piece(
                    source=s.box(length, 0.4, height),
                    rgb=LEAD_RGB,
                    position=s.at(side * along, across, z),
                    material=TINNED,
                )
            )
    return pieces


def _art_crystal(s: _ArtSolid) -> list[_Piece]:
    """A crystal in an SMD package: the ceramic base and the metal lid sealed on it."""
    base = min(0.25, s.height * 0.4)
    lid = s.height - base
    return [
        _Piece(
            source=s.box(s.length, s.width, base),
            rgb=_ART_CERAMIC_RGB,
            position=s.at(0.0, 0.0, base / 2),
            material=CERAMIC,
        ),
        _Piece(
            source=s.box(s.length - 0.3, s.width - 0.3, lid, moulded=True),
            rgb=_ART_SHIELD_RGB,
            position=s.at(0.0, 0.0, base + lid / 2),
            material=STEEL,
        ),
    ]


#: An unfitted header's tinned ring and the hole in it.
_ART_PAD_RING_MM = 0.85
_ART_PAD_HOLE_MM = 0.5


def _art_pads(s: _ArtSolid) -> list[_Piece]:
    """An unfitted header: a tinned ring round an empty hole at every 2.54 mm of the part."""
    along_count = max(round(s.length / 2.54), 1)
    across_count = max(round(s.width / 2.54), 1)
    where = tuple(
        s.at((a - (along_count - 1) / 2) * 2.54, (b - (across_count - 1) / 2) * 2.54, 0.0)
        for a in range(along_count)
        for b in range(across_count)
    )
    return [
        _Piece(
            source=_upright_cylinder(_ART_PAD_RING_MM, 0.04, resolution=24),
            rgb=LEAD_RGB,
            position=(0.0, 0.0, 0.0),
            material=TINNED,
            instances=tuple((x, y, z + 0.02) for x, y, z in where),
        ),
        _Piece(
            source=_upright_cylinder(_ART_PAD_HOLE_MM, 0.05, resolution=20),
            rgb=DRILL_RGB,
            position=(0.0, 0.0, 0.0),
            material=LAMINATE,
            instances=tuple((x, y, z + 0.025) for x, y, z in where),
        ),
    ]


def _art_hole(s: _ArtSolid) -> list[_Piece]:
    """A mounting hole through the module's board: its bare cut edge, and the dark of the
    hole, a hair proud of the board so it is not lost in it."""
    radius = min(s.length, s.width) / 2
    ring = s.inset or HOLE_EDGE_MM
    return [
        _Piece(
            source=_upright_cylinder(radius, 0.03, resolution=32),
            rgb=_hex_rgb(s.colour or ART_COLOURS["hole-edge"], BODY_RGB),
            position=s.at(0.0, 0.0, 0.015),
            material=TINNED if s.colour else LAMINATE,
        ),
        _Piece(
            source=_upright_cylinder(radius - ring, 0.04, resolution=32),
            rgb=_hex_rgb(ART_COLOURS["hole"], DRILL_RGB),
            position=s.at(0.0, 0.0, 0.02),
            material=LAMINATE,
        ),
    ]


def _art_plate(s: _ArtSolid) -> list[_Piece]:
    """An exposed flat of metal on the module's board, a hair proud of it."""
    return [
        _Piece(
            source=s.box(s.length, s.width, s.height),
            rgb=_hex_rgb(s.colour or ART_COLOURS["plate"], BODY_RGB),
            position=s.at(0.0, 0.0, s.height / 2),
            material=GLOSS if s.colour else TINNED,
        )
    ]


def _art_capsule(s: _ArtSolid) -> list[_Piece]:
    """An electret microphone capsule standing on the module: a turned metal can with its
    top edge rounded off, and its face -- bare mesh or the black foam over it, at
    ``colour`` -- a hair proud of the rim."""
    r = min(s.length, s.width) / 2
    h = s.height
    profile = [(0.0, 0.0), (r, 0.0), (r, h - 0.3), (r - 0.3, h), (0.0, h)]
    return [
        _Piece(
            source=_lathe(profile),
            rgb=_ART_SHIELD_RGB,
            position=(s.x, s.y, s.z),
            material=STEEL,
        ),
        _Piece(
            source=_cylinder(r - 0.6, 0.05, resolution=40),
            rgb=_hex_rgb(s.colour, LEAD_RGB) if s.colour else _ART_SHIELD_RGB,
            position=(s.x, s.y, s.z + h + 0.0),
            orientation=_ALONG_Z,
            material=LAMINATE if s.colour else STEEL,
        ),
    ]


_ART_SHAFT_RGB = _hex_rgb(ART_COLOURS["shaft"], BODY_RGB)


def _art_encoder(s: _ArtSolid) -> list[_Piece]:
    """A 12 mm rotary encoder standing on the module (``moduleart.ENCODER_MM``, Top-Up's
    EC12P), its pin rows at the ends of its length: the moulded base, the steel bracket over
    it with a leg down each side, the M9 bushing threaded as a pot's is, and the clear
    knurled shaft up to the part's height."""
    frame = min(ENCODER_MM["frame"], s.height)
    plate = 0.4
    base = frame - plate
    along = min(ENCODER_MM["bracket"], s.length)
    leg_out, leg_wide = ENCODER_MM["leg-out"], ENCODER_MM["leg-wide"]
    bushing = max(min(ENCODER_MM["bushing-tall"], s.height - frame), 0.0)
    shaft = s.height - frame - bushing
    pieces = [
        _Piece(
            source=s.box(s.length, s.width, base, moulded=True),
            rgb=_ART_EPOXY_RGB,
            position=s.at(0.0, 0.0, base / 2),
            material=MOULDED,
        ),
        _Piece(
            source=s.box(along, s.width, plate),
            rgb=_ART_SHIELD_RGB,
            position=s.at(0.0, 0.0, base + plate / 2),
            material=STEEL,
        ),
    ]
    for end in (-1.0, 1.0):
        pieces.append(
            _Piece(
                source=s.box(leg_wide, leg_out, frame),
                rgb=_ART_SHIELD_RGB,
                position=s.at(0.0, end * (s.width + leg_out) / 2, frame / 2),
                material=STEEL,
            )
        )
    if bushing > 0:
        pieces.append(
            _Piece(
                source=_lathe(_threaded_profile(ENCODER_MM["bushing"] / 2, bushing), resolution=40),
                rgb=_ART_SHIELD_RGB,
                position=s.at(0.0, 0.0, frame),
                material=STEEL,
            )
        )
    if shaft > 0:
        pieces.append(
            _Piece(
                source=_knurled_prism(ENCODER_MM["shaft"] / 2, shaft, teeth=24),
                rgb=_ART_SHAFT_RGB,
                position=s.at(0.0, 0.0, frame + bushing),
                material=GLOSS,
            )
        )
    return pieces


def _art_terminal(s: _ArtSolid) -> list[_Piece]:
    """A screw terminal block on the module: the moulded block, per way a slotted steel
    screw head standing its decal's tenth and a half proud of the top over its pin, the
    test slot behind it, and the dark of the wire mouth in the face at ``facing``, inside the
    part's length so a block flush with the module's edge does not stand past it (4UCON's
    drawing 19963, ``moduleart.TERMINAL_MOUTH_MM``)."""
    ways = max(round(s.width / s.pitch), 1) if s.pitch else 1
    step = s.width / ways
    mouth_wide, mouth_low, mouth_high = TERMINAL_MOUTH_MM
    mouth_high = min(mouth_high, s.height * 0.6)
    radius = min(TERMINAL_SCREW_MM, step * 0.86) / 2
    rgb = _hex_rgb(s.colour or ART_COLOURS["terminal"], BODY_RGB)
    screw = _hex_rgb(ART_COLOURS["screw"], LEAD_RGB)
    face = 0.08
    acrosses = [(way - (ways - 1) / 2) * step for way in range(ways)]
    top = s.height + _DECAL_PROUD_MM
    return [
        _Piece(
            source=s.box(s.length - face, s.width, s.height, moulded=True),
            rgb=rgb,
            position=s.at(-s.facing * face / 2, 0.0, s.height / 2),
            material=GLOSS,
        ),
        _Piece(
            source=s.box(face, mouth_wide, mouth_high - mouth_low),
            rgb=_ART_MOUTH_RGB,
            position=(0.0, 0.0, 0.0),
            material=MOULDED,
            instances=tuple(
                s.at(s.facing * (s.length / 2 - face / 2), across, (mouth_low + mouth_high) / 2)
                for across in acrosses
            ),
        ),
        _Piece(
            source=s.box(0.4, mouth_wide, _DECAL_PROUD_MM),
            rgb=_ART_MOUTH_RGB,
            position=(0.0, 0.0, 0.0),
            material=MOULDED,
            instances=tuple(
                s.at(-s.facing * (s.length / 2 - 1.0), across, s.height + _DECAL_PROUD_MM / 2 - 0.02)
                for across in acrosses
            ),
        ),
        _Piece(
            source=_cylinder(radius, 0.4, resolution=20),
            rgb=screw,
            position=(0.0, 0.0, 0.0),
            orientation=_ALONG_Z,
            material=STEEL,
            instances=tuple(s.at(-s.facing * 0.1, across, top - 0.23) for across in acrosses),
        ),
        _Piece(
            source=s.box(radius * 1.4, 0.3, 0.05),
            rgb=_ART_MOUTH_RGB,
            position=(0.0, 0.0, 0.0),
            material=MOULDED,
            instances=tuple(s.at(-s.facing * 0.1, across, top - 0.026) for across in acrosses),
        ),
    ]


def _art_jst_sh(s: _ArtSolid) -> list[_Piece]:
    """A JST SH socket lying down: the nylon housing, the dark of its mouth in the face at
    ``facing``, and its four contacts' tails, tinned, out of the back past the housing onto
    their pads (``moduleart.JST_SH_TAILS_MM``)."""
    tails = JST_SH_TAILS_MM + 0.2
    face = 0.08
    return [
        _Piece(
            source=s.box(s.length - face, s.width, s.height, moulded=True),
            rgb=_hex_rgb(s.colour or ART_COLOURS["jst"], BODY_RGB),
            position=s.at(-s.facing * face / 2, 0.0, s.height / 2),
            material=MOULDED,
        ),
        _Piece(
            source=s.box(face, s.width * 0.68, s.height * 0.5),
            rgb=_ART_MOUTH_RGB,
            position=s.at(s.facing * (s.length / 2 - face / 2), 0.0, s.height * 0.45),
            material=MOULDED,
        ),
        _Piece(
            source=s.box(tails, 0.3, 0.15),
            rgb=LEAD_RGB,
            position=(0.0, 0.0, 0.0),
            material=TINNED,
            instances=tuple(
                s.at(-s.facing * (s.length / 2 + tails / 2 - 0.2), (index - 1.5) * JST_SH_PITCH_MM, 0.075)
                for index in range(4)
            ),
        ),
    ]


def _art_fresnel(s: _ArtSolid) -> list[_Piece]:
    """A PIR's Fresnel lens: the square foot, and the dome on it, its top ``height`` above the
    module's board -- a sphere of few facets, as the moulding is."""
    radius = min(FRESNEL_DOME_MM, s.length, s.width) / 2
    foot = max(s.height - radius, 0.5)
    dome = _sphere(radius, 18)
    dome.SetEndPhi(90.0)
    rgb = _hex_rgb(ART_COLOURS["fresnel"], BODY_RGB)
    return [
        _Piece(
            source=s.box(s.length, s.width, foot, moulded=True),
            rgb=rgb,
            position=s.at(0.0, 0.0, foot / 2),
            material=MOULDED,
        ),
        _Piece(source=dome, rgb=rgb, position=s.at(0.0, 0.0, foot), material=MOULDED),
    ]


def _art_oled(s: _ArtSolid) -> list[_Piece]:
    """An OLED panel: its glass, and the viewing area black on it short of the ledge at the
    ``facing`` end (``moduleart.oled_view``)."""
    (view_across, view_along), ledge = oled_view(s.length)
    return [
        _Piece(
            source=s.box(s.length, s.width, s.height),
            rgb=_hex_rgb(ART_COLOURS["glass"], BODY_RGB),
            position=s.at(0.0, 0.0, s.height / 2),
            material=LENS,
        ),
        _Piece(
            source=s.box(view_along, view_across, 0.02),
            rgb=_hex_rgb(ART_COLOURS["oled-view"], BODY_RGB),
            position=s.at(-s.facing * ledge / 2, 0.0, s.height + 0.01),
            material=LENS,
        ),
    ]


def _art_pcb_antenna(s: _ArtSolid) -> list[_Piece]:
    """An antenna printed on the module's board: the meander 2D draws, in bare copper laid
    a hair proud of the board."""
    pitch = s.pitch or 1.0
    turns = max(int(s.length // pitch), 1)
    start = -s.length / 2 + (s.length - turns * pitch) / 2
    edge = s.width / 2 - PCB_ANTENNA_TRACE_MM
    rgb = _hex_rgb(ART_COLOURS["antenna"], PAD_RGB)
    pieces = []
    for index in range(turns + 1):
        at = start + index * pitch
        pieces.append(
            _Piece(
                source=s.box(PCB_ANTENNA_TRACE_MM, 2 * edge + PCB_ANTENNA_TRACE_MM, 0.04),
                rgb=rgb,
                position=s.at(at, 0.0, 0.02),
                material=PLATED,
            )
        )
        if index < turns:
            end = edge if index % 2 == 0 else -edge
            pieces.append(
                _Piece(
                    source=s.box(pitch, PCB_ANTENNA_TRACE_MM, 0.04),
                    rgb=rgb,
                    position=s.at(at + pitch / 2, end, 0.02),
                    material=PLATED,
                )
            )
    return pieces


def _art_hc49(s: _ArtSolid) -> list[_Piece]:
    """An HC-49/US crystal standing on the module: a steel can with round ends -- two
    cylinders and the box between them -- as tall as it stands."""
    radius = s.width / 2
    straight = max(s.length - s.width, 0.0)
    steel = _ART_SHIELD_RGB
    pieces = [
        _Piece(
            source=s.box(straight, s.width, s.height),
            rgb=steel,
            position=s.at(0.0, 0.0, s.height / 2),
            material=STEEL,
        )
    ]
    for end in (-1.0, 1.0):
        pieces.append(
            _Piece(
                source=_upright_cylinder(radius, s.height, resolution=28),
                rgb=steel,
                position=s.at(end * straight / 2, 0.0, s.height / 2),
                material=STEEL,
            )
        )
    return pieces


#: How far a micro SD socket's shell stops short of its mouth, the card's slot showing there.
_MICROSD_LIP_MM = 0.08


def _art_microsd(s: _ArtSolid) -> list[_Piece]:
    """A push-push micro SD socket (``moduleart.MICROSD_TAILS``, ``MICROSD_LATCH_MM``): the
    steel shell, the dark of its mouth at ``facing`` and of the latch's window by it on the
    ``across`` side, and its contacts' tails out of the back onto their pads."""
    count, pitch, reach, offset = MICROSD_TAILS
    start, long, wide = MICROSD_LATCH_MM
    middle = -s.across * offset
    pieces = [
        # The shell stops short of the mouth by its lip, so the dark of the mouth shows under
        # it and nothing reaches past the socket's own outline.
        _Piece(
            source=s.box(s.length - _MICROSD_LIP_MM, s.width, s.height),
            rgb=_ART_SHIELD_RGB,
            position=s.at(-s.facing * _MICROSD_LIP_MM / 2, 0.0, s.height / 2),
            material=STEEL,
        ),
        _Piece(
            source=s.box(2 * _MICROSD_LIP_MM, s.width * 0.9, s.height * 0.6),
            rgb=_ART_MOUTH_RGB,
            position=s.at(s.facing * (s.length / 2 - _MICROSD_LIP_MM), 0.0, s.height * 0.3),
            material=MOULDED,
        ),
        _Piece(
            source=s.box(reach + 0.2, 0.45, 0.12),
            rgb=LEAD_RGB,
            position=(0.0, 0.0, 0.0),
            material=TINNED,
            instances=tuple(
                s.at(
                    -s.facing * (s.length / 2 + reach / 2 - 0.1),
                    middle + (index - (count - 1) / 2) * pitch,
                    0.06,
                )
                for index in range(count)
            ),
        ),
    ]
    if s.across:
        pieces.append(
            _Piece(
                source=s.box(long, wide, 0.04),
                rgb=_ART_MOUTH_RGB,
                position=s.at(
                    s.facing * (s.length / 2 - start - long / 2),
                    s.across * (s.width / 2 - 0.15 - wide / 2),
                    s.height + 0.01,
                ),
                material=MOULDED,
            )
        )
    return pieces


def _art_camera(s: _ArtSolid) -> list[_Piece]:
    """A camera module lying on what is under it (``moduleart.CAMERA_MM``): its holder, the
    lens barrel up out of it and the glass in the barrel, the top at the part's height."""
    tall = min(CAMERA_MM["tall"], s.height)
    base = s.height - tall
    holder = tall * 0.45
    barrel_r = min(CAMERA_MM["barrel"], s.length, s.width) / 2
    return [
        _Piece(
            source=s.box(s.length, s.width, holder, moulded=True),
            rgb=_hex_rgb(ART_COLOURS["camera"], BODY_RGB),
            position=s.at(0.0, 0.0, base + holder / 2),
            material=MOULDED,
        ),
        _Piece(
            source=_cylinder(barrel_r, tall - holder, resolution=36),
            rgb=_hex_rgb(ART_COLOURS["barrel"], BODY_RGB),
            position=s.at(0.0, 0.0, base + holder + (tall - holder) / 2),
            orientation=_ALONG_Z,
            material=MOULDED,
        ),
        _Piece(
            source=_cylinder(min(CAMERA_MM["glass"] / 2, barrel_r), 0.04, resolution=32),
            rgb=_hex_rgb(ART_COLOURS["lens-glass"], BODY_RGB),
            position=s.at(0.0, 0.0, s.height + 0.02),
            orientation=_ALONG_Z,
            material=LENS,
        ),
    ]


def _art_fpc(s: _ArtSolid) -> list[_Piece]:
    """A flip-lock FPC connector (``moduleart.FPC_MM``): the cream housing, the dark actuator
    along its face at ``facing``, and the contacts' tails out of the back, ``pitch`` apart."""
    actuator = min(FPC_MM["actuator"], s.length * 0.5)
    step = s.pitch or 0.5
    count = max(int((s.width - 4.0) / step), 1)
    tails = FPC_MM["tails"] + 0.2
    return [
        _Piece(
            source=s.box(s.length - actuator, s.width, s.height * 0.8, moulded=True),
            rgb=_hex_rgb(ART_COLOURS["fpc"], BODY_RGB),
            position=s.at(-s.facing * actuator / 2, 0.0, s.height * 0.4),
            material=MOULDED,
        ),
        _Piece(
            source=s.box(actuator, s.width - 1.2, s.height, moulded=True),
            rgb=_hex_rgb(ART_COLOURS["actuator"], BODY_RGB),
            position=s.at(s.facing * (s.length - actuator) / 2, 0.0, s.height / 2),
            material=MOULDED,
        ),
        _Piece(
            source=s.box(tails, step * 0.5, 0.1),
            rgb=LEAD_RGB,
            position=(0.0, 0.0, 0.0),
            material=TINNED,
            instances=tuple(
                s.at(-s.facing * (s.length / 2 + tails / 2 - 0.2), (index - (count - 1) / 2) * step, 0.05)
                for index in range(count)
            ),
        ),
    ]


def _art_flex(s: _ArtSolid) -> list[_Piece]:
    """A flex circuit lying on the module: a panel's, the polyimide with its stiffener on it;
    a camera's, the bare polyimide with what is printed on it (its ``text``)."""
    if s.text:
        pieces = [
            _Piece(
                source=s.box(s.length, s.width, s.height),
                rgb=_hex_rgb(ART_COLOURS["flex"], BODY_RGB),
                position=s.at(0.0, 0.0, s.height / 2),
                material=GLOSS,
            )
        ]
        glyphs, orientation = s.printed(s.text, min(0.9, s.width * 0.16), s.length * 0.9)
        if glyphs is not None:
            pieces.append(
                _Piece(
                    source=glyphs,
                    rgb=_ART_INK_RGB,
                    position=s.at(0.0, 0.0, s.height + _DECAL_PROUD_MM),
                    orientation=orientation,
                    material=INK,
                )
            )
        return pieces
    return [
        _Piece(
            source=s.box(s.length, s.width, s.height * 0.5),
            rgb=_hex_rgb(ART_COLOURS["flex"], BODY_RGB),
            position=s.at(0.0, 0.0, s.height * 0.25),
            material=GLOSS,
        ),
        _Piece(
            source=s.box(s.length, s.width * 0.8, s.height * 0.5),
            rgb=_hex_rgb(ART_COLOURS["flex-stiffener"], BODY_RGB),
            position=s.at(0.0, 0.0, s.height * 0.75),
            material=MOULDED,
        ),
    ]


_ART_BUILDERS: dict[str, Callable[[_ArtSolid], list[_Piece]]] = {
    "can": _art_can,
    "inductor": _art_inductor,
    "to263": _art_to263,
    "sot223": _art_sot223,
    "sot23": _art_sot23,
    "sot23-5": _art_sot23,
    "sot363": _art_sot23,
    "trimpot": _art_trimpot,
    "trimmer": _art_trimmer,
    "soic8": _art_soic8,
    "tssop28": _art_gull_wing,
    "ssop24": _art_gull_wing,
    "tssop24": _art_gull_wing,
    "so16": _art_gull_wing,
    "sot23-8": _art_gull_wing,
    "msop10": _art_gull_wing,
    "capsule": _art_capsule,
    "plate": _art_plate,
    "qfn": _art_qfn,
    "tqfp32": lambda s: _art_quad(s, "tqfp32"),
    "lqfp48": lambda s: _art_quad(s, "lqfp48"),
    "block": _art_block,
    "rf-module": _art_rf_module,
    "shield": _art_shield,
    "ufl": _art_ufl,
    "usb": _art_usb,
    "button": _art_button,
    "side-button": _art_side_button,
    "led": _art_led,
    "crystal": _art_crystal,
    "sma": _art_sma,
    "chip-r": lambda s: _art_chip(s, _ART_RESISTOR_RGB, MOULDED),
    "chip-c": lambda s: _art_chip(s, _ART_MLCC_RGB, CERAMIC),
    "pads": _art_pads,
    "silk": _art_silk,
    "hole": _art_hole,
    "oled": _art_oled,
    "fresnel": _art_fresnel,
    "terminal": _art_terminal,
    "encoder": _art_encoder,
    "microsd": _art_microsd,
    "camera": _art_camera,
    "fpc": _art_fpc,
    "jst-sh": _art_jst_sh,
    "flex": _art_flex,
    "pcb-antenna": _art_pcb_antenna,
    "hc49": _art_hc49,
}


def _module_rows_along_world_x(footprint: Any, comp: Any) -> bool:
    """Whether a module's header rows lie along world x: along its own columns when it has
    as many columns as rows (``bodies.pin_labels`` asks the same), swapped by a quarter
    turn."""
    columns = {pin.d_col for pin in footprint.pins}
    rows = {pin.d_row for pin in footprint.pins}
    along_local_x = len(columns) >= len(rows)
    turned = int(comp.rotation) in (90, 270)
    return along_local_x != turned


#: A label on the board in 3D: the 2D view's warm white ink on its dark tag.
BOARD_NOTE_INK_RGB = (0.97, 0.95, 0.87)
BOARD_NOTE_TAG_RGB = (0.08, 0.10, 0.13)


def _label_decal(
    text: str,
    height_mm: float,
    *,
    ink: tuple[float, float, float] = BOARD_NOTE_INK_RGB,
    ground: tuple[float, float, float] | None = BOARD_NOTE_TAG_RGB,
    bold: bool = True,
    pad_mm: float | None = None,
    tag_height_mm: float | None = None,
    pill_alpha: float = 0.82,
) -> tuple[Any, float, float] | None:
    """A label drawn by Qt -- every character the font has, a Turkish one included -- on
    its own tag, as a texture, with the millimetres it spans.

    NOT ``vtkVectorText``, which knows ASCII and nothing else: "ALT YÜZ" came out "ALT YZ"
    and an arrow came out as nothing, on the one kind of text in the view that a person
    typed in their own language. ``None`` when there is no Qt application to draw with --
    a bare engine test -- and the caller falls back to the vector glyphs.

    ``ground`` ``None`` leaves the tag clear, for ink printed straight onto something
    (a module's own board, or a dark IC package). ``pad_mm`` and ``tag_height_mm`` size
    the tag in millimetres where it has to match one drawn elsewhere; left out, it is
    sized from the letters.
    """
    from PySide6.QtGui import QFont, QGuiApplication

    if QGuiApplication.instance() is None:
        return None
    data, width_mm, height_mm = _label_pixels(
        text, height_mm, ink, ground, bold, pad_mm, tag_height_mm, pill_alpha, QFont().toString()
    )
    # The pixels are shared, the texture is not: a texture belongs to one window's GL context.
    texture = vtk.vtkTexture()
    texture.SetInputData(data)
    texture.InterpolateOn()
    texture.EdgeClampOn()
    return texture, width_mm, height_mm


#: About 0.2 MB a label, so 26 MB at the most; a board of modules has some sixty.
@lru_cache(maxsize=128)
def _label_pixels(
    text: str,
    height_mm: float,
    ink: tuple[float, float, float],
    ground: tuple[float, float, float] | None,
    bold: bool,
    pad_mm: float | None,
    tag_height_mm: float | None,
    pill_alpha: float,
    _app_font: str,
) -> tuple[vtk.vtkImageData, float, float]:
    """``_label_decal``'s picture and the millimetres it spans. Kept, because the names on a
    board are drawn again at every edit and at every step of a guide, and are the same
    names; ``_app_font`` is in the key since it is what an unnamed ``QFont`` comes out as."""
    import numpy
    from PySide6.QtCore import QPointF as _Point
    from PySide6.QtCore import QRectF as _Rect
    from PySide6.QtCore import Qt as _Qt
    from PySide6.QtGui import (
        QColor,
        QFont,
        QFontMetricsF,
        QImage,
        QPainter,
        QPen,
    )

    font = QFont()
    font.setPixelSize(96)
    font.setWeight(QFont.Weight.Bold if bold else QFont.Weight.DemiBold)
    metrics = QFontMetricsF(font)
    cap = metrics.capHeight() or 96 * 0.7
    px_per_mm = cap / height_mm
    pad = cap * 0.35 if pad_mm is None else pad_mm * px_per_mm
    width = max(1, math.ceil(metrics.horizontalAdvance(text) + 2 * pad))
    height = max(1, math.ceil(cap * 1.8 if tag_height_mm is None else tag_height_mm * px_per_mm))
    image = QImage(width, height, QImage.Format.Format_RGBA8888)
    image.fill(_Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    if ground is not None:
        pill_rect = _Rect(2.0, 2.0, max(1.0, width - 4.0), max(1.0, height - 4.0))
        pill_radius = min(pill_rect.height() * 0.34, cap * 0.42)
        bg = QColor.fromRgbF(*ground)
        bg.setAlphaF(pill_alpha)
        painter.setBrush(bg)
        painter.setPen(QPen(QColor(255, 255, 255, 48), max(1.5, height * 0.028)))
        painter.drawRoundedRect(pill_rect, pill_radius, pill_radius)
    painter.setFont(font)
    painter.setPen(QColor.fromRgbF(*ink))
    painter.drawText(_Point(pad, (height + cap) / 2), text)
    painter.end()
    raw = bytes(image.constBits())[: image.sizeInBytes()]
    rows = numpy.frombuffer(raw, dtype="uint8").reshape(
        height, image.bytesPerLine()
    )[:, : width * 4]
    # VTK counts image rows from the bottom.
    pixels = numpy.ascontiguousarray(rows[::-1]).reshape(-1, 4)
    data = vtk.vtkImageData()
    data.SetDimensions(width, height, 1)
    scalars = numpy_support.numpy_to_vtk(  # type: ignore[no-untyped-call]
        pixels, deep=True, array_type=vtk.VTK_UNSIGNED_CHAR
    )
    scalars.SetNumberOfComponents(4)
    data.GetPointData().SetScalars(scalars)
    per_px = height_mm / cap
    return data, width * per_px, height * per_px


def _board_note_frame(note: Any, board: Board) -> tuple[Any, bool]:
    """The transform from a label's own frame -- text along +x, up +y -- to the board:
    turned clockwise as seen from its own face, reflected for the underside."""
    centre = board_note_centre_mm(note, board)
    bottom = note.side == "bottom"
    frame = vtk.vtkTransform()
    frame.Translate(
        centre.x,
        -centre.y,
        -board.thickness - PAD_LIFT_MM - _DECAL_PROUD_MM if bottom else PAD_LIFT_MM + _DECAL_PROUD_MM,
    )
    if bottom:
        frame.Scale(-1.0, 1.0, 1.0)
    frame.RotateZ(-float(note.rotation))
    return frame, bottom


def build_board_notes(doc: PerfDocument) -> list[vtk.vtkActor]:
    """Every label written on the board, on the face it is written on, reading the right
    way round from that face -- this is the one view where a label is a thing on the board
    being looked at rather than an annotation over a picture.

    Each is a flat decal with its tag baked in (``_label_decal``), unlit, as ink is. Without
    a Qt application the text falls back to vector glyphs on a separate tag.
    """
    board = doc.board
    actors: list[vtk.vtkActor] = []
    fallback_text = vtk.vtkAppendPolyData()
    fallback_tags = vtk.vtkAppendPolyData()
    fallen_back = False
    for note in doc.board_notes:
        frame, bottom = _board_note_frame(note, board)
        decal = _label_decal(note.text, note.size_mm)
        if decal is not None:
            texture, width, height = decal
            plane = vtk.vtkPlaneSource()
            plane.SetOrigin(-width / 2, -height / 2, 0.0)
            plane.SetPoint1(width / 2, -height / 2, 0.0)
            plane.SetPoint2(-width / 2, height / 2, 0.0)
            placed = vtk.vtkTransformFilter()
            placed.SetTransform(frame)
            placed.SetInputConnection(plane.GetOutputPort())
            placed.Update()
            mapper = vtk.vtkPolyDataMapper()
            mapper.SetInputData(placed.GetOutput())
            actor = vtk.vtkActor()
            actor.SetMapper(mapper)
            actor.SetTexture(texture)
            actor.GetProperty().LightingOff()
            actors.append(actor)
            continue
        fallen_back = True
        vector = vtk.vtkVectorText()
        vector.SetText(note.text)
        vector.Update()
        bounds = vector.GetOutput().GetBounds()
        text_w = max(bounds[1] - bounds[0], 1e-6) * note.size_mm
        tag = vtk.vtkCubeSource()
        tag.SetXLength(text_w + 0.8)
        tag.SetYLength(note.size_mm * 1.8)
        tag.SetZLength(0.02)
        placed_tag = vtk.vtkTransformFilter()
        placed_tag.SetTransform(frame)
        placed_tag.SetInputConnection(tag.GetOutputPort())
        placed_tag.Update()
        fallback_tags.AddInputData(placed_tag.GetOutput())
        glyphs = vtk.vtkTransform()
        glyphs.DeepCopy(frame)
        # Proud of its tag, on whichever side of the board the tag faces out from.
        glyphs.Translate(0.0, 0.0, -_DECAL_PROUD_MM if bottom else _DECAL_PROUD_MM)
        glyphs.Scale(note.size_mm, note.size_mm, note.size_mm)
        glyphs.Translate(-(bounds[0] + bounds[1]) / 2, -(bounds[2] + bounds[3]) / 2, 0.0)
        placed = vtk.vtkTransformFilter()
        placed.SetTransform(glyphs)
        placed.SetInputData(vector.GetOutput())
        placed.Update()
        fallback_text.AddInputData(placed.GetOutput())
    if fallen_back:
        for append, rgb in ((fallback_tags, BOARD_NOTE_TAG_RGB), (fallback_text, BOARD_NOTE_INK_RGB)):
            append.Update()
            mapper = vtk.vtkPolyDataMapper()
            mapper.SetInputData(append.GetOutput())
            actor = vtk.vtkActor()
            actor.SetMapper(mapper)
            actor.GetProperty().SetColor(*rgb)
            _finish(actor.GetProperty(), INK)
            actors.append(actor)
    return actors


#: The tag a pin name on this board is printed on: the 2D view's, nearly black.
PIN_NAME_TAG_RGB = (0.08, 0.10, 0.13)


def build_pin_names(
    lookup: FootprintLookup,
    comp: Any,
    board: Board,
    labels: tuple[PinLabel, ...] | None = None,
) -> list[vtk.vtkActor]:
    """One part's pin names, where ``labels`` puts them -- ``bodies.lay_out_pin_names``'s
    answer for the part, or, left out, ``bodies.pin_labels``'s as if it stood alone: on a
    module's own board, or on this board beside the part. Laid out in world axes rather
    than turned with the part, so each reads upright from above however the part is turned
    or flipped -- the same place the 2D view prints them.

    Each name is a decal Qt draws (``_label_decal``), for the reason a board label is: a
    name somebody typed in their own language -- GİRİŞ, ÇIKIŞ -- has to come out as typed,
    and ``vtkVectorText`` drops every letter that is not ASCII. Without a Qt application,
    vector glyphs stand in.
    """
    footprint = lookup(comp.footprint_id)
    if footprint is None:
        return []
    if labels is None:
        labels = pin_labels(footprint, comp, board.pitch)
    if not labels:
        return []
    body = _world_body(lookup, comp, board)
    if body is None:
        return []
    groups = sorted({(label.on_module, label.on_body) for label in labels}, reverse=True)
    if len(groups) > 1:
        # A module's outer header row prints on this board, the rest on the module, and a
        # DIP's name with no room beside it on the chip's top: each group at its own height
        # and in its own ink.
        return [
            actor
            for group in groups
            for actor in build_pin_names(
                lookup,
                comp,
                board,
                tuple(label for label in labels if (label.on_module, label.on_body) == group),
            )
        ]
    where = {pin.number: xy for pin, xy in zip(footprint.pins, body.pins, strict=False)}
    on_module = labels[0].on_module
    backed = labels[0].backed
    if backed:
        # Over the parts: on the tallest of them, which is the module's ``top``, on a tag.
        seat = float(footprint.body.dims.get("seat", MODULE_SEAT_SOCKETED_MM))
        top = float(footprint.body.dims.get("top", 0.0))
        lift = seat + MODULE_PCB_MM + top + _DECAL_PROUD_MM
        ink = LEGEND_RGB
    elif on_module:
        seat = float(footprint.body.dims.get("seat", MODULE_SEAT_SOCKETED_MM))
        lift = seat + MODULE_PCB_MM + _DECAL_PROUD_MM
        ink = _rgb(body.style.accent)
    elif labels[0].on_body:
        # On the part's own top, where its value is printed (``bodies._on_its_own_top``).
        lift = _LIFT + body.height + _DECAL_PROUD_MM
        ink = LEGEND_RGB
    else:
        # On its tag, above the pad rings a name runs across.
        lift = PAD_LIFT_MM + _DECAL_PROUD_MM
        ink = LEGEND_RGB

    fill_rgb = _rgb(body.style.fill)
    body_lum = 0.2126 * fill_rgb[0] + 0.7152 * fill_rgb[1] + 0.0722 * fill_rgb[2]
    on_dark_body = labels[0].on_body and body_lum < 0.35

    actors: list[vtk.vtkActor] = []
    pad = PIN_NAME_TAG_PAD_MM
    for label in labels:
        decal = _label_decal(
            label.name,
            PIN_NAME_HEIGHT_MM,
            ink=ink,
            # A module's names and silkscreen on dark IC packages need no backing tag;
            # names printed over the board's pad rings or light parts sit on a frosted pill.
            ground=None if (on_module or on_dark_body) and not backed else PIN_NAME_TAG_RGB,
            bold=False,
            pad_mm=pad,
            tag_height_mm=PIN_NAME_TAG_HEIGHT_MM,
        )
        if decal is None:
            return _vector_pin_names(labels, where, comp, on_module and not backed, lift, ink)
        texture, width, height = decal
        # Narrowed to the room it was given, the tag with it.
        shown = min(max(width - 2 * pad, 1e-6), label.room)
        frame = _pin_name_frame(label, where[label.number], comp, shown, lift)
        plane = vtk.vtkPlaneSource()
        plane.SetOrigin(-pad, -height / 2, 0.0)
        plane.SetPoint1(shown + pad, -height / 2, 0.0)
        plane.SetPoint2(-pad, height / 2, 0.0)
        placed = vtk.vtkTransformFilter()
        placed.SetTransform(frame)
        placed.SetInputConnection(plane.GetOutputPort())
        placed.Update()
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputData(placed.GetOutput())
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        actor.SetTexture(texture)
        actor.GetProperty().LightingOff()
        actors.append(actor)
    return actors


def _pin_name_frame(
    label: PinLabel, pin_xy: tuple[float, float], comp: Any, shown: float, lift: float
) -> vtk.vtkTransform:
    """The transform from a pin name's own frame -- text from the origin along +x, centred
    on y -- to the world, where it starts ``label.start`` from its pin and reads upright."""
    px, py = pin_xy
    turned_x, turned_y = transform_offset(label.dx, label.dy, comp.rotation, comp.mirrored)
    wx, wy = turned_x, -turned_y  # rows run down, the world's y runs up
    frame = vtk.vtkTransform()
    if abs(wx) > abs(wy):
        # Kept upright: a name to the LEFT of its pin ends there rather than being turned
        # over to start there and read upside down.
        start = px + label.start if wx > 0 else px - label.start - shown
        frame.Translate(start, py, lift)
    else:
        frame.Translate(px, py + (label.start if wy > 0 else -label.start), lift)
        frame.RotateZ(90.0 if wy > 0 else -90.0)
    return frame


def _vector_pin_names(
    labels: tuple[PinLabel, ...],
    where: dict[str, tuple[float, float]],
    comp: Any,
    on_module: bool,
    lift: float,
    ink: tuple[float, float, float],
) -> list[vtk.vtkActor]:
    """``build_pin_names`` with no Qt to draw with: vector glyphs on a separate tag, ASCII
    only. One actor for the glyphs and one for the tags, whatever the count."""
    text_append = vtk.vtkAppendPolyData()
    tag_append = vtk.vtkAppendPolyData()
    for label in labels:
        vector = vtk.vtkVectorText()
        vector.SetText(label.name)
        vector.Update()
        bounds = vector.GetOutput().GetBounds()
        text_width = max(bounds[1] - bounds[0], 1e-6)
        scale = min(PIN_NAME_HEIGHT_MM, label.room / text_width)
        frame = _pin_name_frame(label, where[label.number], comp, text_width * scale, 0.0)
        if not on_module:
            tag = vtk.vtkCubeSource()
            tag.SetXLength(text_width * scale + 2 * PIN_NAME_TAG_PAD_MM)
            tag.SetYLength(PIN_NAME_TAG_HEIGHT_MM)
            tag.SetZLength(0.02)
            tag.SetCenter(text_width * scale / 2, 0.0, 0.0)
            placed_tag = vtk.vtkTransformFilter()
            placed_tag.SetTransform(frame)
            placed_tag.SetInputConnection(tag.GetOutputPort())
            placed_tag.Update()
            tag_append.AddInputData(placed_tag.GetOutput())
        glyphs = vtk.vtkTransform()
        glyphs.DeepCopy(frame)
        glyphs.Scale(scale, scale, scale)
        glyphs.Translate(-bounds[0], -(bounds[2] + bounds[3]) / 2, 0.0)
        placed = vtk.vtkTransformFilter()
        placed.SetTransform(glyphs)
        placed.SetInputData(vector.GetOutput())
        placed.Update()
        text_append.AddInputData(placed.GetOutput())
    text_append.Update()
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(text_append.GetOutput())
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    actor.GetProperty().SetColor(*ink)
    _finish(actor.GetProperty(), INK)
    actors = [actor]
    if on_module:
        actor.SetPosition(0.0, 0.0, lift)
        return actors
    # The glyphs proud of their tag.
    actor.SetPosition(0.0, 0.0, lift + _DECAL_PROUD_MM)
    tag_append.Update()
    tag_mapper = vtk.vtkPolyDataMapper()
    tag_mapper.SetInputData(tag_append.GetOutput())
    tag_actor = vtk.vtkActor()
    tag_actor.SetMapper(tag_mapper)
    tag_actor.SetPosition(0.0, 0.0, lift)
    tag_actor.GetProperty().SetColor(*PIN_NAME_TAG_RGB)
    _finish(tag_actor.GetProperty(), INK)
    actors.append(tag_actor)
    return actors


def _attach(mapper: Any, source: Any, *, glyph: bool = False) -> None:
    """Hand a mapper either a VTK source or a finished polydata.

    Most pieces are sources with a pipeline behind them, and a few are polydata built here
    -- the D-shaped TO-92 profile, the punched tile -- which have no output port to
    connect. One place knows the difference rather than every builder.
    """
    if hasattr(source, "GetOutputPort"):
        if glyph:
            mapper.SetSourceConnection(source.GetOutputPort())
        else:
            mapper.SetInputConnection(source.GetOutputPort())
    elif glyph:
        mapper.SetSourceData(source)
    else:
        mapper.SetInputData(source)


def _instanced_source(piece: _Piece) -> Any:
    """What an instanced piece glyphs at each of its positions: its source, scaled and
    turned exactly as an actor would scale and turn it.

    A glyph mapper places its copies and does nothing else, so the piece's ``scale`` and
    ``orientation`` were silently dropped -- and the tinned pad under every pin of a module
    and an SMD adapter, a cylinder turned ``_ALONG_Z``, stood on its edge instead: a coin
    half buried in the module's board, which read as a white mushroom round each pin with
    nothing in the 2D view to match it. The matrix is taken from an actor given the same
    scale and orientation, so a piece means the same solid instanced or not, in VTK's own
    order of rotations rather than a restatement of it.
    """
    if piece.scale == (1.0, 1.0, 1.0) and piece.orientation == (0.0, 0.0, 0.0):
        return piece.source
    turned = vtk.vtkActor()
    turned.SetScale(*piece.scale)
    turned.SetOrientation(*piece.orientation)
    transform = vtk.vtkTransform()
    transform.SetMatrix(turned.GetMatrix())
    placed = vtk.vtkTransformFilter()
    placed.SetTransform(transform)
    if hasattr(piece.source, "GetOutputPort"):
        placed.SetInputConnection(piece.source.GetOutputPort())
    else:
        placed.SetInputData(piece.source)
    return placed


def _actor_for(piece: _Piece) -> vtk.vtkActor:
    actor = vtk.vtkActor()
    if piece.instances:
        points = vtk.vtkPoints()
        for x, y, z in piece.instances:
            points.InsertNextPoint(x, y, z)
        data = vtk.vtkPolyData()
        data.SetPoints(points)
        glyph = vtk.vtkGlyph3DMapper()
        glyph.SetInputData(data)
        _attach(glyph, _instanced_source(piece), glyph=True)
        glyph.SetOrient(False)
        glyph.SetScaling(False)
        actor.SetMapper(glyph)
    else:
        mapper = vtk.vtkPolyDataMapper()
        _attach(mapper, piece.source)
        actor.SetMapper(mapper)
        actor.SetScale(*piece.scale)
        actor.SetOrientation(*piece.orientation)
        actor.SetPosition(*piece.position)
    prop = actor.GetProperty()
    prop.SetColor(*piece.rgb)
    _finish(prop, piece.material)
    prop.SetOpacity(piece.opacity)
    return actor


def _segment_hits_aabb(
    ax: float,
    ay: float,
    bx: float,
    by: float,
    xmin: float,
    ymin: float,
    xmax: float,
    ymax: float,
) -> bool:
    """Liang-Barsky 2D segment-vs-AABB intersection test."""
    dx = bx - ax
    dy = by - ay
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, ax - xmin), (dx, xmax - ax), (-dy, ay - ymin), (dy, ymax - ay)):
        if p == 0.0:
            if q < 0.0:
                return False
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


def _top_wire_clearance_mm(
    cond: Conductor,
    doc: PerfDocument,
    lookup: FootprintLookup,
    cells: Mapping[str, FingerCell] | None = None,
) -> float:
    """Height above the top pad plane needed for a component-side wire to clear every
    intervening top-side component body along its path."""
    if cond.side != "top" or contacts_every_path_hole(cond) or len(cond.path) < 2:
        return 0.0
    pts = [_place_xy(doc.board, h, cells) for h in cond.path]
    end_pts = (pts[0], pts[-1])
    radius = conductor_radius(cond)
    pad = radius + 0.35
    clearance = 0.0
    for comp in doc.components:
        if comp.side != "top":
            continue
        wb = _world_body(lookup, comp, doc.board)
        if wb is None:
            continue
        if any(
            math.hypot(px - ex, py - ey) < 0.05
            for px, py in wb.pins
            for ex, ey in end_pts
        ):
            continue
        xmin = wb.x - wb.size_x / 2 - pad
        xmax = wb.x + wb.size_x / 2 + pad
        ymin = wb.y - wb.size_y / 2 - pad
        ymax = wb.y + wb.size_y / 2 + pad
        if any(
            _segment_hits_aabb(a[0], a[1], b[0], b[1], xmin, ymin, xmax, ymax)
            for a, b in pairwise(pts)
        ):
            clearance = max(clearance, wb.height + 0.85 + radius)
    return clearance


def _conductor_centreline(
    cond: Conductor,
    board: Board,
    run_z: float,
    joint_z: float,
    is_trace: bool,
    cells: Mapping[str, FingerCell] | None = None,
    clearance_mm: float = 0.0,
) -> list[tuple[float, float, float]]:
    """The path a conductor's tube actually follows, in board mm.

    A SOLDER RUN LIES FLAT. It is fused to the copper along its whole length, so its
    centreline is the hole centres at one height and nothing else.

    A WIRE GOES INTO ITS HOLES. It was drawn as a stick floating parallel to the board and
    stopping in mid-air above each pad, with the fillet drawn at the stick's height rather
    than at the pad -- so a wire neither entered the board nor touched what it was soldered
    to. Real wire is bent down at each end and the joint is made where it meets the copper.
    So each end drops from the run height to the pad, over a short horizontal run-in: long
    enough to read as a bend rather than a staple, and never more than a fraction of the
    segment it is bending within, so a two-hole link does not turn into a V.

    This is also what keeps a wire lifted over an obstacle attached to the board at all --
    at one stacking level its ends are more than a bead's width above the pads.
    """
    if clearance_mm > 0.0 and not is_trace and cond.side == "top":
        base_z = joint_z + conductor_radius(cond) + WIRE_LIFT_MM
        extra_stack = max(0.0, run_z - base_z)
        run_z = max(run_z, joint_z + clearance_mm + extra_stack)
    flat = [(*_place_xy(board, hole, cells), run_z) for hole in cond.path]
    if is_trace:
        # A point at every pad and TRACE_SAMPLES_PER_STEP - 1 between each pair, so
        # `_trace_swell` can bring the radius down and back up smoothly. Nothing else about
        # a run's path moves: it is fused to the copper along its whole length and goes
        # exactly where the pads are.
        if len(flat) < 2:
            return flat
        woven: list[tuple[float, float, float]] = [flat[0]]
        for previous, point in pairwise(flat):
            for step in range(1, TRACE_SAMPLES_PER_STEP):
                t = step / TRACE_SAMPLES_PER_STEP
                woven.append(
                    (
                        previous[0] + (point[0] - previous[0]) * t,
                        previous[1] + (point[1] - previous[1]) * t,
                        run_z,
                    )
                )
            woven.append(point)
        return woven
    if len(flat) < 2:
        return flat

    # Straight down out of each hole to the height the wire runs at, round the corner at
    # the top (gentle arch when lifted high, tight over pliers when low) and along the path.
    first, last = flat[0], flat[-1]
    waypoints = [
        (first[0], first[1], joint_z),
        *flat,
        (last[0], last[1], joint_z),
    ]
    end_bend = min(5.5, max(WIRE_BEND_END_MM, abs(run_z - joint_z) * 0.48))
    radii = [0.0, end_bend, *([WIRE_BEND_MID_MM] * (len(flat) - 2)), end_bend, 0.0]
    line = _densify(_rounded(waypoints, radii, steps=8), WIRE_SAMPLE_MM)
    return _bowed(cond, line)


#: Spacing of the points on a hand-bent wire, so a gentle arc is a curve and not a few
#: straight facets.
WIRE_SAMPLE_MM = 0.8


def _densify(
    points: list[tuple[float, float, float]], step: float
) -> list[tuple[float, float, float]]:
    """``points`` with extra points on any leg longer than ``step``."""
    out = [points[0]]
    for a, b in pairwise(points):
        count = max(1, int(math.dist(a, b) / step))
        for index in range(1, count + 1):
            t = index / count
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t))
    return out


def _bowed(cond: Conductor, line: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """A wire's centreline bowed up off the face it is on: zero at each end, highest in
    the middle, by a share of its length -- more for a top jumper, which goes over things.
    The heights at the ends are untouched, so it still reaches its pad."""
    share, limit = (
        (JUMPER_ARC, JUMPER_ARC_MAX_MM) if cond.kind == "top-jumper" else (WIRE_ARC, WIRE_ARC_MAX_MM)
    )
    along = [0.0]
    for a, b in pairwise(line):
        along.append(along[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    total = along[-1]
    if total <= 0.0:
        return line
    rise = min(limit, share * total)
    up = -1.0 if cond.side == "bottom" else 1.0
    return [
        (x, y, z + up * rise * math.sin(math.pi * s / total))
        for (x, y, z), s in zip(line, along, strict=True)
    ]


def _rounded(
    points: list[tuple[float, float, float]],
    radius: float | Sequence[float],
    steps: int = 5,
) -> list[tuple[float, float, float]]:
    """A polyline with every corner bent round, as wire is: each corner replaced by a curve
    from ``radius`` before it to ``radius`` after it -- less where a leg is too short to
    give that much, never more than half a leg, so two bends cannot overlap. The ends stay
    exactly where they were: that is where the wire is soldered."""
    if len(points) < 3:
        return points
    out = [points[0]]
    for index, (a, corner, b) in enumerate(zip(points, points[1:], points[2:], strict=False), 1):
        bend = radius if isinstance(radius, int | float) else radius[index]
        into = [corner[i] - a[i] for i in range(3)]
        out_of = [b[i] - corner[i] for i in range(3)]
        len_in, len_out = math.hypot(*into), math.hypot(*out_of)
        if len_in == 0 or len_out == 0:
            continue
        cos = sum(into[i] * out_of[i] for i in range(3)) / (len_in * len_out)
        if cos > 0.999:
            out.append(corner)
            continue
        reach = min(bend, len_in / 2, len_out / 2)
        start = tuple(corner[i] - into[i] / len_in * reach for i in range(3))
        end = tuple(corner[i] + out_of[i] / len_out * reach for i in range(3))
        for step in range(steps + 1):
            t = step / steps
            # A quadratic curve with the corner as its control point: tangent to both legs.
            out.append(
                tuple(  # type: ignore[arg-type]
                    (1 - t) ** 2 * start[i] + 2 * (1 - t) * t * corner[i] + t**2 * end[i]
                    for i in range(3)
                )
            )
    out.append(points[-1])
    return out


def _trace_swell(cond: Conductor, centreline: list[tuple[float, float, float]]) -> list[float]:
    """How wide the run is at each point of its centreline, as a multiple of the ridge.

    ``_conductor_centreline`` gives a solder run one point per pad, and a tube through
    those is a constant ridge with no joints in it. The midpoints inserted here are what
    lets the radius come back DOWN between pads: full width where it is soldered, drawn in
    between, which is the silhouette of a run of solder along a row of pads and the reason
    somebody can count the joints on one.
    """
    del cond
    joint = 1.0 / TRACE_WAIST_RATIO
    swell = []
    for index in range(len(centreline)):
        # Full at a pad (phase 0), narrowest halfway to the next (phase 1/2), and a cosine
        # between -- the rounded outline of solder drawn from one joint into the next.
        phase = (index % TRACE_SAMPLES_PER_STEP) / TRACE_SAMPLES_PER_STEP
        swell.append(1.0 + (joint - 1.0) * (1.0 + math.cos(2 * math.pi * phase)) / 2)
    return swell


def build_conductor(
    cond: Conductor,
    board: Board,
    stack: int = 0,
    net_class: NetClass | None = None,
    signal_index: int = 0,
    cells: Mapping[str, FingerCell] | None = None,
    reveal: float = 1.0,
    clearance_mm: float = 0.0,
) -> list[vtk.vtkActor]:
    """One conductor's solids.

    ``reveal`` is how much of it is laid, from its first hole: the Play animation draws a
    run or a wire end to end by asking for it again with a larger number. Below 1 only the
    first joint is there, the far end is in mid-air and has no joint or core yet -- they
    belong to the end that has been reached -- and at 1 this is exactly the ordinary
    drawing. Nothing is laid at 0 or less.

    ``stack`` separates conductors that share a layer. Everything on the solder side used
    to sit at one z per ``layer_z``, so two bare wires crossing were drawn INTERSECTING --
    occupying the same space, which is not a thing wire does and looked like a modelling
    error because it was one. A small per-conductor offset makes one pass over the other,
    which is what the board actually looks like.
    """
    if reveal <= 0:
        return []
    drawing = reveal < 1.0
    breadboard = is_breadboard(board)
    is_trace = contacts_every_path_hole(cond)
    z = conductor_z(cond, board, stack)
    joint_z = pad_z(board, cond.side)
    centreline = _conductor_centreline(
        cond, board, z, joint_z, is_trace, cells, clearance_mm=clearance_mm
    )
    if drawing:
        centreline = _laid_part(centreline, reveal)
    swell = _trace_swell(cond, centreline) if is_trace else None

    insulated = cond.kind in ("insulated-wire", "top-jumper")
    radius = conductor_radius(cond)
    # A wire's core goes on down into its holes, through the board, past the pad where the
    # solder is -- or on a breadboard, straight down into the plastic socket's spring clip.
    into_hole = centreline
    if not is_trace and len(centreline) > 1:
        down = 1.0 if cond.side == "bottom" else -1.0
        depth = CLIP_DEPTH_MM if breadboard else WIRE_IN_HOLE_MM
        (x0, y0, _z0), (x1, y1, _z1) = centreline[0], centreline[-1]
        into_hole = [
            (x0, y0, joint_z + down * depth),
            *centreline,
            *(() if drawing else ((x1, y1, joint_z + down * depth),)),
        ]
    if insulated:
        # The sleeve stops short of each end and the pin/core runs on into the hole:
        # the sleeve along the trimmed centreline, the core along all of it. On a breadboard
        # the jacket runs closer to the socket and the exposed pin is tinned wire pushed into
        # the clip rather than stripped bare copper awaiting solder.
        length = sum(math.dist(a, b) for a, b in pairwise(centreline))
        strip_mm = 1.05 if breadboard else WIRE_STRIP_MM
        sleeve = _trimmed(centreline, min(strip_mm, WIRE_STRIP_SHARE * length))
        body = _tube_actor(sleeve, radius) if len(sleeve) > 1 else None
        core = _tube_actor(into_hole, WIRE_CORE_RADIUS_MM)
        if breadboard:
            core.GetProperty().SetColor(0.78, 0.80, 0.82)
            _finish(core.GetProperty(), BRIGHT_TIN)
        else:
            core.GetProperty().SetColor(*WIRE_CORE_RGB)
            _finish(core.GetProperty(), WIRE_CORE_MAT)
        actors = [core]
        if body is not None:
            rgb = wire_rgb(cond, net_class, signal_index)
            body.GetProperty().SetColor(*rgb)
            _finish(body.GetProperty(), INSULATION)
            actors.append(body)
    else:
        actor = _tube_actor(centreline if is_trace else into_hole, radius, swell)
        if swell is not None:
            # Squashed about the copper, for TRACE_FLATTEN's reason.
            _flatten_about(actor, joint_z, _buildup(cond)[1])
        rgb = (_own_rgb(cond) or SOLDER_RGB) if is_trace else wire_rgb(cond, net_class, signal_index)
        actor.GetProperty().SetColor(*rgb)
        # Solder is metal and it is ROUGH metal -- a broad soft sheen rather than the tight
        # glint tinned wire gives. Making it smooth is what once made a run look like wire,
        # which is the one thing it must not look like; leaving it matte is what made it
        # look like grey plumbing, which is not better. The difference is one number now.
        _finish(actor.GetProperty(), SOLDER_MAT if is_trace else BRIGHT_TIN)
        actors = [actor]

    # The distinction that matters: a trace is soldered at EVERY pad it crosses, a wire
    # only at its two ends. Render exactly that -- driven by the same
    # `contacts_every_path_hole` predicate the connectivity engine itself uses.
    #
    # A run's joints ALONG its length are in the tube above, because a run of solder is one
    # piece of metal. Its two ENDS still need a solid: a tube's cap is a flat disc, which at
    # a corner shows as a sliced-off face. At exactly the radius the tube already has there
    # and squashed as the run is, a sphere is tangent to it and the seam does not exist.
    #
    # A wire's two ends are fillets on a soldered board; on a solderless breadboard the wire
    # simply plugs straight into the plastic socket holes with no solder at all.
    if not breadboard:
        ends = vtk.vtkPoints()
        for hole in (cond.path[0],) if drawing else (cond.path[0], cond.path[-1]):
            x, y = _place_xy(board, hole, cells)
            # AT THE PAD, not at the conductor. A fillet is centred on the copper and wicks
            # into the hole; drawn at a lifted wire's own height it would hang in the air above
            # the pad it is supposedly made on.
            ends.InsertNextPoint(x, y, joint_z)
        end_data = vtk.vtkPolyData()
        end_data.SetPoints(ends)
        if is_trace:
            sphere = vtk.vtkSphereSource()
            sphere.SetRadius(radius)
            sphere.SetThetaResolution(BEAD_RESOLUTION)
            sphere.SetPhiResolution(BEAD_RESOLUTION)
            sphere.Update()
            cap: vtk.vtkPolyData = sphere.GetOutput()
        else:
            cap = _fillet_source(radius if not insulated else WIRE_CORE_RADIUS_MM, cond.side)
        glyph = vtk.vtkGlyph3DMapper()
        glyph.SetInputData(end_data)
        glyph.SetSourceData(cap)
        glyph.SetOrient(False)
        glyph.SetScaling(False)
        beads = vtk.vtkActor()
        beads.SetMapper(glyph)
        if is_trace:
            _flatten_about(beads, joint_z, _buildup(cond)[1])
        beads.GetProperty().SetColor(*SOLDER_RGB)
        # The same material as the run it swells out of -- a joint and the solder leading into
        # it are one piece of metal, and two finishes would draw a seam that is not there.
        _finish(beads.GetProperty(), SOLDER_MAT)
        actors.append(beads)
    if cond.kind == "solder-trace-wired" and not drawing:
        spine = _spine_actor(cond, board, joint_z, cells)
        if spine is not None:
            actors.append(spine)
    return actors


def _laid_part(
    points: list[tuple[float, float, float]], fraction: float
) -> list[tuple[float, float, float]]:
    """The first ``fraction`` of a polyline by length: the points it has passed and then
    the one on the segment it has got to, so the point INDICES of what was laid are those
    of the whole line (``_trace_swell`` reads the phase from them) and the tip is the only
    new point."""
    if len(points) < 2 or fraction >= 1.0:
        return points
    lengths = [math.dist(a, b) for a, b in pairwise(points)]
    left = sum(lengths) * max(0.0, fraction)
    laid = [points[0]]
    for index, length in enumerate(lengths):
        if length >= left:
            a, b = points[index], points[index + 1]
            t = left / length if length else 1.0
            laid.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t))
            return laid
        left -= length
        laid.append(points[index + 1])
    return laid


def _spine_actor(
    cond: Conductor,
    board: Board,
    joint_z: float,
    cells: Mapping[str, FingerCell] | None = None,
) -> vtk.vtkActor | None:
    """The wire a wired run is laid over: a tube along its pads, lying in the solder on the
    face the run is on and carried a little past each end -- where it shows in the run's
    waists and beyond its last joint, and nowhere else."""
    if len(cond.path) < 2:
        return None
    spec = getattr(cond, "spine", None)
    radius = min(max(spec.gauge / 2, 0.2), 0.4) if spec is not None else SPINE_DEFAULT_RADIUS_MM
    # Sized against THIS run's own joint and bridge, so a light run's thin solder does not
    # leave the wire standing proud and a heavy run's buries it to the same degree.
    width, height = _buildup(cond)
    dome = TRACE_JOINT_RADIUS_MM * width * TRACE_FLATTEN * height
    bridge = dome * TRACE_WAIST_RATIO
    top = bridge + SPINE_SHOWS * (dome - bridge)
    radius = min(radius, top)
    up = -1.0 if cond.side == "bottom" else 1.0
    z = joint_z + up * (top - radius)
    pads = [_place_xy(board, hole, cells) for hole in cond.path]

    def beyond(inner: tuple[float, float], end: tuple[float, float]) -> tuple[float, float, float]:
        dx, dy = end[0] - inner[0], end[1] - inner[1]
        length = math.hypot(dx, dy) or 1.0
        return (end[0] + dx / length * SPINE_PAST_END_MM, end[1] + dy / length * SPINE_PAST_END_MM, z)

    line = [beyond(pads[1], pads[0]), *((x, y, z) for x, y in pads), beyond(pads[-2], pads[-1])]
    actor = _tube_actor(line, radius)
    actor.GetProperty().SetColor(*SPINE_RGB)
    _finish(actor.GetProperty(), SPINE_MAT)
    return actor


#: A via, the way 3D draws it: a solder plug standing in the bore and a copper rim round it,
#: on each face. Round numbers from the candidates Sinan chose between (2026-11-11): the
#: plug a little under the pad's radius, the rim just outside it, both small enough that a
#: run arriving at the hole still reads as a run.
VIA_PLUG_RADIUS_MM = 0.60
VIA_PLUG_HEIGHT_MM = 0.42
#: The rim is a tube along a circle of this radius, so its OUTER edge is the radius plus
#: the tube's.
VIA_RIM_RADIUS_MM = 0.78
VIA_RIM_TUBE_MM = 0.15
VIA_RIM_RGB = (0.78, 0.47, 0.20)
VIA_RIM_SEGMENTS = 72


def _via_glyph_actor(source: vtk.vtkPolyData, points: list[tuple[float, float, float]]) -> vtk.vtkActor:
    data = vtk.vtkPolyData()
    pts = vtk.vtkPoints()
    for point in points:
        pts.InsertNextPoint(*point)
    data.SetPoints(pts)
    glyph = vtk.vtkGlyph3DMapper()
    glyph.SetInputData(data)
    glyph.SetSourceData(source)
    glyph.SetOrient(False)
    glyph.SetScaling(False)
    actor = vtk.vtkActor()
    actor.SetMapper(glyph)
    return actor


def build_via_marks(
    board: Board,
    holes: Sequence[HoleCoord],
    cells: Mapping[str, FingerCell] | None = None,
) -> list[vtk.vtkActor]:
    """The mark of every via, on both faces: ONE actor for the plugs and one for the rims.

    A via is a pinless hole where a component-side run meets other copper, so the hole has
    solder in it from both sides. ``holes`` comes from ``wiringstats.vias`` -- the guide and
    2D ask the same function, so what is marked is what the engine calls a via, and a run
    that merely ends at a pad gets no mark. Nothing here decides what a via is.
    """
    if not holes:
        return []
    plug = vtk.vtkCylinderSource()
    plug.SetRadius(VIA_PLUG_RADIUS_MM)
    plug.SetHeight(VIA_PLUG_HEIGHT_MM)
    plug.SetResolution(BEAD_RESOLUTION * 2)
    # A cylinder source stands along y; the board's thickness is z.
    turn = vtk.vtkTransform()
    turn.RotateX(90)
    standing = vtk.vtkTransformFilter()
    standing.SetInputConnection(plug.GetOutputPort())
    standing.SetTransform(turn)
    standing.Update()
    circle = vtk.vtkPoints()
    for i in range(VIA_RIM_SEGMENTS + 1):
        angle = 2 * math.pi * i / VIA_RIM_SEGMENTS
        circle.InsertNextPoint(VIA_RIM_RADIUS_MM * math.cos(angle), VIA_RIM_RADIUS_MM * math.sin(angle), 0.0)
    line = vtk.vtkPolyLine()
    line.GetPointIds().SetNumberOfIds(VIA_RIM_SEGMENTS + 1)
    for i in range(VIA_RIM_SEGMENTS + 1):
        line.GetPointIds().SetId(i, i)
    lines = vtk.vtkCellArray()
    lines.InsertNextCell(line)
    ring = vtk.vtkPolyData()
    ring.SetPoints(circle)
    ring.SetLines(lines)
    tube = vtk.vtkTubeFilter()
    tube.SetInputData(ring)
    tube.SetRadius(VIA_RIM_TUBE_MM)
    tube.SetNumberOfSides(16)
    tube.Update()
    plugs: list[tuple[float, float, float]] = []
    rims: list[tuple[float, float, float]] = []
    for hole in holes:
        x, y = _place_xy(board, hole, cells)
        for side in ("top", "bottom"):
            face = 0.0 if side == "top" else -board.thickness
            up = 1.0 if side == "top" else -1.0
            plugs.append((x, y, face + up * VIA_PLUG_HEIGHT_MM / 2))
            rims.append((x, y, pad_z(board, side)))
    plug_actor = _via_glyph_actor(standing.GetOutput(), plugs)
    plug_actor.GetProperty().SetColor(*SOLDER_RGB)
    _finish(plug_actor.GetProperty(), SOLDER_MAT)
    rim_actor = _via_glyph_actor(tube.GetOutput(), rims)
    rim_actor.GetProperty().SetColor(*VIA_RIM_RGB)
    _finish(rim_actor.GetProperty(), PLATED)
    return [plug_actor, rim_actor]


def build_wire_shadows(
    doc: PerfDocument,
    layers: dict[str, int] | None = None,
    lookup: FootprintLookup | None = None,
    cells: Mapping[str, FingerCell] | None = None,
) -> vtk.vtkActor | None:
    """The soft feathered contact shadow of every wire on the board, as ONE actor: a
    per-vertex RGBA gradient ribbon on each face directly under each wire, fading cleanly
    to zero at its edges and ends so it reads as ambient occlusion rather than a hard grey
    clone strip.

    Not under a solder run: that is on the copper and throws nothing.
    """
    board = doc.board
    levels = layers if layers is not None else {}
    profile_u = (-1.0, -0.45, 0.0, 0.45, 1.0)
    profile_a = (0.0, 0.52, 1.0, 0.52, 0.0)
    cols = len(profile_u)

    vtk_pts = vtk.vtkPoints()
    polys = vtk.vtkCellArray()
    rgba = vtk.vtkUnsignedCharArray()
    rgba.SetName("shadow_rgba")
    rgba.SetNumberOfComponents(4)
    count = 0

    for cond in doc.conductors:
        if contacts_every_path_hole(cond) or len(cond.path) < 2:
            continue
        joint_z = pad_z(board, cond.side)
        up = -1.0 if cond.side == "bottom" else 1.0
        clearance = (
            _top_wire_clearance_mm(cond, doc, lookup, cells)
            if lookup is not None
            else 0.0
        )
        line = _conductor_centreline(
            cond,
            board,
            conductor_z(cond, board, levels.get(cond.id, cond.layer_z)),
            joint_z,
            False,
            cells,
            clearance_mm=clearance,
        )
        if len(line) < 2:
            continue
        radius = conductor_radius(cond)
        proj: list[tuple[float, float, float, float]] = []
        for x, y, z in line:
            height = abs(z - joint_z)
            shift_scale = min(height, 2.2)
            proj.append(
                (
                    x + WIRE_SHADOW_THROW_X * shift_scale,
                    y + WIRE_SHADOW_THROW_Y * shift_scale,
                    joint_z + up * 0.018,
                    height,
                )
            )
        n = len(proj)
        base_idx = vtk_pts.GetNumberOfPoints()
        for i, (sx, sy, sz, height) in enumerate(proj):
            if i == 0:
                tx, ty = proj[1][0] - sx, proj[1][1] - sy
            elif i == n - 1:
                tx, ty = sx - proj[i - 1][0], sy - proj[i - 1][1]
            else:
                tx, ty = proj[i + 1][0] - proj[i - 1][0], proj[i + 1][1] - proj[i - 1][1]
            tlen = math.hypot(tx, ty)
            if tlen < 1e-6:
                nx, ny = 0.0, 1.0
            else:
                nx, ny = -ty / tlen, tx / tlen
            half_w = radius * (1.65 + 0.35 * min(height, 3.0))
            att = max(0.0, 1.0 - height / 5.5) ** 1.4
            end_fade = min(1.0, i / 2.0, (n - 1 - i) / 2.0)
            row_alpha = WIRE_SHADOW_OPACITY * att * end_fade
            for u, w_alpha in zip(profile_u, profile_a, strict=True):
                offset = u * half_w
                vtk_pts.InsertNextPoint(sx + nx * offset, sy + ny * offset, sz)
                alpha_byte = round(255.0 * row_alpha * w_alpha)
                rgba.InsertNextTuple4(0, 0, 0, max(0, min(255, alpha_byte)))
        for i in range(n - 1):
            r0 = base_idx + i * cols
            r1 = r0 + cols
            for j in range(cols - 1):
                a, b, c, d = r0 + j, r0 + j + 1, r1 + j + 1, r1 + j
                polys.InsertNextCell(3)
                polys.InsertCellPoint(a)
                polys.InsertCellPoint(b)
                polys.InsertCellPoint(c)
                polys.InsertNextCell(3)
                polys.InsertCellPoint(a)
                polys.InsertCellPoint(c)
                polys.InsertCellPoint(d)
        count += 1

    if count == 0:
        return None
    poly = vtk.vtkPolyData()
    poly.SetPoints(vtk_pts)
    poly.SetPolys(polys)
    poly.GetPointData().SetScalars(rgba)
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(poly)
    mapper.ScalarVisibilityOn()
    mapper.SetColorModeToDirectScalars()
    mapper.SetScalarModeToUsePointData()
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    prop = actor.GetProperty()
    prop.SetOpacity(1.0)
    prop.LightingOff()
    actor.PickableOff()
    return actor


def _polyline(points: list[tuple[float, float, float]]) -> vtk.vtkPolyData:
    """A single polyline through ``points``, as polydata."""
    vtk_points = vtk.vtkPoints()
    line = vtk.vtkPolyLine()
    line.GetPointIds().SetNumberOfIds(len(points))
    for index, (x, y, z) in enumerate(points):
        vtk_points.InsertNextPoint(x, y, z)
        line.GetPointIds().SetId(index, index)
    cells = vtk.vtkCellArray()
    cells.InsertNextCell(line)
    poly = vtk.vtkPolyData()
    poly.SetPoints(vtk_points)
    poly.SetLines(cells)
    return poly


def _tube_actor(
    centreline: list[tuple[float, float, float]], radius: float, swell: list[float] | None = None
) -> vtk.vtkActor:
    """A tube along ``centreline``: ``radius`` throughout, or -- with ``swell`` -- that
    radius at the narrowest point and each point's multiple of it elsewhere."""
    points = vtk.vtkPoints()
    line = vtk.vtkPolyLine()
    line.GetPointIds().SetNumberOfIds(len(centreline))
    for i, (x, y, pz) in enumerate(centreline):
        points.InsertNextPoint(x, y, pz)
        line.GetPointIds().SetId(i, i)
    cells = vtk.vtkCellArray()
    cells.InsertNextCell(line)
    poly = vtk.vtkPolyData()
    poly.SetPoints(points)
    poly.SetLines(cells)
    if swell is not None:
        widths = vtk.vtkDoubleArray()
        widths.SetName("swell")
        for value in swell:
            widths.InsertNextValue(value)
        poly.GetPointData().SetScalars(widths)

    tube = vtk.vtkTubeFilter()
    tube.SetInputData(poly)
    # VTK scales the radius by scalar/min(scalar), so the radius set here is the value at
    # the NARROWEST point -- the bridge between two pads, for a run.
    tube.SetRadius(radius * TRACE_WAIST_RATIO if swell is not None else radius)
    tube.SetNumberOfSides(TUBE_SIDES)
    tube.CappingOn()
    if swell is not None:
        # ONE SURFACE for a solder run, swelling at each pad and drawing in between it.
        # The joints used to be spheres dropped on top of a constant tube, which meets it
        # in a hard crease all the way round and reads as a bead threaded on a wire -- two
        # objects where the board has one. A run of solder is a single fillet, and varying
        # the tube's own radius is what says so.
        tube.SetVaryRadiusToVaryRadiusByScalar()
        tube.SetRadiusFactor(1.0 / TRACE_WAIST_RATIO)

    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(tube.GetOutputPort())
    # The swell scalars are geometry, not data. Left visible, VTK colour-maps them and a
    # run of solder comes out as a blue-to-cyan rainbow.
    mapper.ScalarVisibilityOff()
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    return actor


def _flatten_about(actor: vtk.vtkActor, plane_z: float, height: float = 1.0) -> None:
    """Squash an actor by ``TRACE_FLATTEN`` (times ``height``, a run's buildup) towards the
    plane ``z = plane_z`` -- the copper a run of solder is fused to -- leaving it where it
    is in x and y."""
    actor.SetOrigin(0.0, 0.0, plane_z)
    actor.SetScale(1.0, 1.0, TRACE_FLATTEN * height)


def _trimmed(
    centreline: list[tuple[float, float, float]], strip: float
) -> list[tuple[float, float, float]]:
    """``centreline`` with ``strip`` millimetres of its length taken off each end: where an
    insulated wire's sleeve stops and the stripped core begins. Empty when there is not
    that much wire."""
    lengths = [math.dist(a, b) for a, b in pairwise(centreline)]
    if sum(lengths) <= 2 * strip:
        return []

    def cut(points: list[tuple[float, float, float]], steps: list[float]) -> list[tuple[float, float, float]]:
        remaining = strip
        for index, length in enumerate(steps):
            if length > remaining:
                a, b = points[index], points[index + 1]
                t = remaining / length
                start = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)
                return [start, *points[index + 1 :]]
            remaining -= length
        return []

    front = cut(centreline, lengths)
    back = cut(front[::-1], [math.dist(a, b) for a, b in pairwise(front[::-1])])
    return back[::-1]


@functools.lru_cache(maxsize=16)
def _fillet_source(lead_radius: float, side: BoardSide) -> vtk.vtkPolyData:
    """The solder round a lead where it comes through a pad on ``side``: a cone with a
    concave flank from ``SOLDER_FILLET_BASE_MM`` on the copper up to just over the lead,
    standing off the face it is made on -- down from the solder side, up from the top.

    Built once per size and face and shared: every wire end and every lead on a board is
    one of three or four of these, and each is a lathe, a sweep and a normals pass. Only
    ever handed to a glyph mapper as SOURCE DATA, which reads it and never changes it.
    """
    rise = -1.0 if side == "bottom" else 1.0
    # Ending AT the lead, so the lead or the wire running out of it closes the top: a
    # fillet that stopped wider than its lead showed a flat disc there, a stump with
    # something stuck in it.
    top = lead_radius
    base = SOLDER_FILLET_BASE_MM
    steps = 10
    profile = [(0.0, 0.0)]
    for index in range(steps + 1):
        t = index / steps
        profile.append((top + (base - top) * (1.0 - t) ** 2, rise * SOLDER_FILLET_HEIGHT_MM * t))
    profile.append((0.0, rise * SOLDER_FILLET_HEIGHT_MM))
    return _lathe(profile, resolution=BEAD_RESOLUTION + 8)


#: What the solder fillets' one actor is called, so a test can count them.
JOINTS_ACTOR_NAME = "solder-joints"


def build_joints(
    doc: PerfDocument, lookup: FootprintLookup, *, unsoldered: str | None = None
) -> list[vtk.vtkActor]:
    """A fillet of solder round every lead where it comes through the solder side, in one
    instanced actor.

    ``unsoldered`` is a component id whose leads get none: the part that is still on its
    way down in the Play animation has not touched the board, and a fillet under it would
    say it had.

    The leads came out of bare rings: a board with every part fitted and nothing soldered,
    on the one view whose job is to show the solder side. Not drawn on a hole a mounting
    bore has taken or a finger that was never drilled -- a lead there is DRC's error to
    report, and a joint drawn on it would say it had been made.
    """
    board = doc.board
    dead = unusable_holes(doc)
    z = pad_z(board, "bottom")
    points = vtk.vtkPoints()
    radius = LEAD_RADIUS_MM
    for comp in doc.components:
        footprint = lookup(comp.footprint_id)
        if footprint is None:
            continue
        radius = max(radius, footprint.lead_diameter / 2 if footprint.lead_diameter else 0.0)
        if comp.id == unsoldered:
            continue
        for _pin, hole in all_pin_holes(comp, footprint):
            if not (0 <= hole.col < board.cols and 0 <= hole.row < board.rows):
                continue
            if hole_key(hole) in dead:
                continue
            x, y = _xy(board, hole)
            points.InsertNextPoint(x, y, z)
    if points.GetNumberOfPoints() == 0:
        return []
    data = vtk.vtkPolyData()
    data.SetPoints(points)
    glyph = vtk.vtkGlyph3DMapper()
    glyph.SetInputData(data)
    glyph.SetSourceData(_fillet_source(min(radius, 0.4), "bottom"))
    glyph.SetOrient(False)
    glyph.SetScaling(False)
    actor = vtk.vtkActor()
    actor.SetMapper(glyph)
    actor.GetProperty().SetColor(*SOLDER_RGB)
    _finish(actor.GetProperty(), SOLDER_MAT)
    actor.SetObjectName(JOINTS_ACTOR_NAME)
    return [actor]


def _own_rgb(cond: Conductor) -> tuple[float, float, float] | None:
    """A conductor's own colour, read by the 2D view's reader (``view2d.explicit_colour``),
    or None. Reading it here as ``#rrggbb`` alone drew a wire the document called "red" in
    its net's colour while the 2D view drew it red."""
    from .view2d import explicit_colour

    colour = explicit_colour(getattr(cond, "color", None))
    return None if colour is None else (colour.redF(), colour.greenF(), colour.blueF())


def _insulation_rgb(net_class: NetClass | None, signal_index: int) -> tuple[float, float, float]:
    """An insulated wire's colour, from the same convention the 2D view and the cut list
    use -- so a wire is the same colour on screen, in 3D and on the list someone works
    from."""
    from .view2d import insulation_color

    colour = insulation_color(net_class, signal_index)
    return (colour.redF(), colour.greenF(), colour.blueF())


def wire_rgb(
    cond: Conductor, net_class: NetClass | None, signal_index: int
) -> tuple[float, float, float]:
    """The colour one wire is: its own if it names one, its sleeve's by the net's class if
    it wears one, bare tin otherwise. The STEP export asks this too
    (``ui/export_step``), so a wire is the same red in the view and in the CAD program."""
    own = _own_rgb(cond)
    if own is not None:
        return own
    if cond.kind in ("insulated-wire", "top-jumper"):
        return _insulation_rgb(net_class, signal_index)
    return BARE_RGB


def _flying_lead_colours(
    doc: PerfDocument, lookup: FootprintLookup
) -> dict[str, dict[str, tuple[float, float, float]]]:
    """Component id -> pin -> the colour of the wire to it, for every part off the board:
    its net's sleeve colour, the convention the cut list and the 2D view use."""
    net_class_by_id, signal_index = net_colouring(doc)
    net_by_pin = {(node.component_ref, node.pin): net for net in doc.nets for node in net.nodes}
    colours: dict[str, dict[str, tuple[float, float, float]]] = {}
    for comp in doc.components:
        footprint = lookup(comp.footprint_id)
        if footprint is None or footprint.body.archetype != "flying-leads":
            continue
        colours[comp.id] = {
            pin.number: _insulation_rgb(
                net_class_by_id.get(net.id), signal_index.get(net.id, 0)
            )
            for pin in footprint.pins
            if (net := net_by_pin.get((comp.ref, pin.number))) is not None
        }
    return colours


def net_colouring(doc: PerfDocument) -> tuple[dict[str, NetClass], dict[str, int]]:
    """Each net's class, and each signal net's place in the colour cycle -- what
    :func:`wire_rgb` needs to know about the net a wire is on, worked out once a board.
    The place is ``guide.signal_colour_index``'s, the cut list's own count."""
    net_class_by_id = {net.id: net.net_class for net in doc.nets}
    return net_class_by_id, signal_colour_index(doc)


# --------------------------------------------------------------------------- scene


#: How far a part rises off the board in the exploded view, in mm. Well clear of the
#: tallest thing in the registry (a 20 mm TO-220), so no part floats inside its
#: neighbour, and the leads stay pointing at the holes they came out of.
EXPLODED_LIFT_MM: float = 26.0

#: What a dimmed actor's colour is multiplied by. Enough that the part a step is about is
#: unmistakable in a thumbnail; not so far that the rest of the board stops being legible
#: context, because a step image that does not show WHERE is not worth printing.
DIM_FACTOR: float = 0.42


#: Leader lines in the exploded view: thin, unlit, and darker than any part, so they
#: read as annotation rather than as wire.
LEADER_RGB: tuple[float, float, float] = (0.42, 0.45, 0.50)


def build_drop_lines(
    lookup: FootprintLookup, doc: PerfDocument, lift: float
) -> vtk.vtkActor | None:
    """A line from every lifted part down to the holes it drops into.

    Without these a vertical explosion is ambiguous, and measurably so: a part over the
    MIDDLE of the board projects onto the board from the standard three-quarter viewpoint
    and reads as sitting on it, while one near an edge reads as floating. Same lift, two
    different apparent meanings, decided by nothing but where the part happens to be.

    Lines fix it at any lift, and they are what the view is for (PLAN.md D7): the question
    an exploded view answers is not "what is on this board" — the assembled view answers
    that — but "which holes does THIS go in", and a leader line is the answer drawn.

    One actor for every line on the board. A part with no known footprint contributes
    nothing, as everywhere else.
    """
    if lift <= 0:
        return None

    points = vtk.vtkPoints()
    lines = vtk.vtkCellArray()
    for comp in doc.components:
        footprint = lookup(comp.footprint_id)
        if footprint is None:
            continue
        for _pin, hole in all_pin_holes(comp, footprint):
            x, y = _xy(doc.board, hole)
            first = points.InsertNextPoint(x, y, 0.0)
            second = points.InsertNextPoint(x, y, lift)
            lines.InsertNextCell(2)
            lines.InsertCellPoint(first)
            lines.InsertCellPoint(second)

    if points.GetNumberOfPoints() == 0:
        return None

    data = vtk.vtkPolyData()
    data.SetPoints(points)
    data.SetLines(lines)
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(data)
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    prop = actor.GetProperty()
    prop.SetColor(*LEADER_RGB)
    prop.SetLineWidth(1.0)
    # A leader is an ANNOTATION, not an object: it is drawn at its own colour whatever the
    # room is doing. ``SetLighting(False)`` says that in one call and keeps saying it under
    # PBR, where the ambient/diffuse pair this used to set is simply ignored.
    prop.SetLighting(False)
    return actor


def _lift(actor: vtk.vtkActor, dz: float) -> vtk.vtkActor:
    """Raise one actor off the board. Added to its position rather than assigned: a
    glyphed piece bakes its instances into the points and leaves the actor at the origin,
    while a solid piece has already been positioned."""
    if dz:
        x, y, z = actor.GetPosition()
        actor.SetPosition(x, y, z + dz)
    return actor


def _dim(actor: vtk.vtkActor) -> vtk.vtkActor:
    """Push an actor back so something else can come forward.

    Keeps its hue -- a dimmed resistor still reads as a resistor -- and ROUGHENS it, which
    is how a material is taken out of the foreground now that the parts are shaded as
    materials: a highlight on something that is not the subject is exactly where the eye
    goes, and roughness is the number that takes the highlight away without taking the
    shape with it.
    """
    prop = actor.GetProperty()
    prop.SetColor(*(channel * DIM_FACTOR for channel in prop.GetColor()))
    prop.SetRoughness(min(1.0, prop.GetRoughness() + DIM_ROUGHEN))
    return actor


#: What the subject of a step is tinted towards. A fixed colour rather than "the part's
#: own, but brighter": raising the brightness of a BLACK DIP against parts dimmed to
#: near-black leaves the two indistinguishable, which is exactly what the first attempt
#: produced. A step image has one job, and it cannot depend on the part having a light
#: colour to begin with.
HIGHLIGHT_RGB: tuple[float, float, float] = (0.44, 0.72, 1.0)

#: How far towards it. Short of 1 so the shape still shades and reads as a solid object
#: rather than a flat silhouette.
HIGHLIGHT_MIX: float = 0.75


def _pick_out(actor: vtk.vtkActor) -> vtk.vtkActor:
    """The one thing this step is about. The caption names the part; this says WHERE."""
    prop = actor.GetProperty()
    # Mixed in LINEAR light, because that is what the actor's colour already is by the
    # time this runs (``_finish`` converted it) -- mixing an sRGB constant into a linear
    # colour tints towards something much brighter than the constant names.
    prop.SetColor(
        *(
            channel * (1 - HIGHLIGHT_MIX) + _to_linear(target) * HIGHLIGHT_MIX
            for channel, target in zip(prop.GetColor(), HIGHLIGHT_RGB, strict=True)
        )
    )
    # Polished as well as tinted, for the opposite reason ``_dim`` roughens: the subject
    # of a step is the one thing in the picture allowed to catch the light.
    prop.SetRoughness(PICK_OUT_ROUGHNESS)
    return actor



#: What Play rings the two ends of a conductor with while it is being laid: where it starts
#: and where it will land, so a viewer sees WHAT is being joined and not only a line growing.
#: Amber, against the blue the subject of a step is tinted towards, so the ring is never read
#: as part of the wire. A flat ring round the pad, lit by nothing (like a leader), pulsing a
#: little while the conductor is drawn and fading when it has landed.
END_MARK_RGB: tuple[float, float, float] = (1.0, 0.78, 0.25)
#: The ring's inside and outside edge, in mm beyond the pad's own edge.
END_MARK_GAP_MM = 0.18
END_MARK_WIDTH_MM = 0.7
#: How much the ring swells and shrinks as it pulses, as a share of its radius.
END_MARK_PULSE = 0.12
END_MARK_SEGMENTS = 40
END_MARK_MIN_OPACITY = 0.01
#: How far off the copper it floats, so it is not in the pad's own plane.
END_MARK_LIFT_MM = 0.06


def _ring_polydata(inner: float, outer: float) -> vtk.vtkPolyData:
    n = END_MARK_SEGMENTS
    angles = [2 * math.pi * i / n for i in range(n)]
    return _annulus(
        [(outer * math.cos(a), outer * math.sin(a)) for a in angles],
        [(inner * math.cos(a), inner * math.sin(a)) for a in angles],
    )


def build_end_marks(
    points: Sequence[tuple[float, float, float]],
    board: Board,
    phase: float = 0.0,
    opacity: float = 1.0,
) -> list[vtk.vtkActor]:
    """A glowing ring round each of ``points`` (board mm, at the copper), one actor each.

    ``phase`` is how far through a pulse it is, in turns; ``opacity`` is 1 while the
    conductor is being laid and runs to 0 as the mark fades. Nothing once it is too faint to
    see (below ``END_MARK_MIN_OPACITY``), which is also what keeps a fade that ends a rounding
    error short of zero from leaving two invisible rings in the scene."""
    if opacity < END_MARK_MIN_OPACITY:
        return []
    extent_x, extent_y = pad_extent_mm(board)
    swell = 1.0 + END_MARK_PULSE * math.sin(2 * math.pi * phase)
    pad_r = max(extent_x, extent_y) / 2
    inner = (pad_r + END_MARK_GAP_MM) * swell
    outer = (pad_r + END_MARK_GAP_MM + END_MARK_WIDTH_MM) * swell
    actors: list[vtk.vtkActor] = []
    for x, y, z in points:
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputData(_ring_polydata(inner, outer))
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        actor.SetPosition(x, y, z + (END_MARK_LIFT_MM if z >= -board.thickness / 2 else -END_MARK_LIFT_MM))
        prop = actor.GetProperty()
        prop.SetColor(*END_MARK_RGB)
        prop.SetLighting(False)
        prop.SetOpacity(min(1.0, opacity))
        actors.append(actor)
    return actors


@dataclass(frozen=True, slots=True)
class DrawOn:
    """A conductor that can be laid end to end: ``build(reveal)`` is its solids with that
    much of it laid, picked out as the step's subject; ``actors`` are the whole thing as
    ``populate_renderer`` already added it, which the animation takes out when it starts;
    ``length_mm`` is how far it runs, which is how long drawing it takes. ``marks(phase,
    opacity)``, when there is one, is the ring round each of its two end holes
    (:func:`build_end_marks`), which the animation shows while it draws and fades after."""

    build: Callable[[float], list[vtk.vtkActor]]
    actors: list[vtk.vtkActor]
    length_mm: float
    marks: Callable[[float, float], list[vtk.vtkActor]] | None = None


def _laid_conductor(
    cond: Conductor,
    board: Board,
    reveal: float,
    *,
    stack: int,
    net_class: NetClass | None,
    signal_index: int,
    cells: Mapping[str, FingerCell] | None,
    clearance_mm: float = 0.0,
) -> list[vtk.vtkActor]:
    actors = build_conductor(
        cond,
        board,
        stack=stack,
        net_class=net_class,
        signal_index=signal_index,
        cells=cells,
        reveal=reveal,
        clearance_mm=clearance_mm,
    )
    for actor in actors:
        _pick_out(actor)
    return actors


class BareBoard:
    """The empty board's own actors, kept while the empty board stays the same.

    A guide of 83 steps draws one board 83 times, and the bare board -- its laminate, its
    pads and bores, the printed legend -- was most of what each picture took to build.
    Built from the document with nothing on it, so that what is kept cannot depend on what
    is not in the comparison.
    """

    def __init__(self) -> None:
        self._built_from: tuple[PerfDocument, bool] | None = None
        self._actors: list[vtk.vtkActor] = []

    def actors(self, doc: PerfDocument, notes: bool) -> list[vtk.vtkActor]:
        empty = PerfDocument(
            meta=_NO_META,
            board=doc.board,
            cuts=doc.cuts,
            mounting_holes=doc.mounting_holes,
            edge_connectors=doc.edge_connectors,
            board_notes=doc.board_notes,
        )
        if self._built_from != (empty, notes):
            self._actors = _bare_board_actors(empty, notes)
            self._built_from = (empty, notes)
        return self._actors


#: The bare board is the same whatever the document is called and whenever it was saved.
_NO_META = DocumentMeta(name="", created="", modified="")


def _bare_board_actors(doc: PerfDocument, notes: bool) -> list[vtk.vtkActor]:
    """Everything of the board that is there before anything is fitted to it."""
    board = doc.board
    made: list[vtk.vtkActor] = []
    # A breadboard is plastic with holes and print: no substrate, copper, legend, fingers,
    # bores or solder joints, all of which the document refuses on one anyway.
    breadboard = is_breadboard(board)
    for actor in build_breadboard(doc) if breadboard else build_substrate(doc):
        made.append(actor)
    # The board's own copper goes down before the pads, so a stripboard reads as strips
    # with holes in them rather than as a grid of islands that happen to line up.
    for actor in () if breadboard else build_strips(doc):
        made.append(actor)
    # Copper face by face, because a single-sided board genuinely has none on top: the
    # component side is bare phenolic with drilled holes, which is most of what makes
    # those boards look and solder differently.
    for face in () if breadboard else ("top", "bottom"):
        if board.single_sided and face == "top":
            continue
        made.append(
            build_pads(
                board,
                face,
                holes_without_grid_pad(doc, face) | cut_holes(doc) | holeless_positions(board),
            )
        )
    # A finger has no bore, so it gets no wall either -- and neither does a hole a mounting
    # bore has opened into itself.
    if not breadboard:
        made.append(
            build_drills(
                board, holes_in_bores(doc) | undrilled_holes(doc) | holeless_positions(board)
            )
        )
    for actor in () if breadboard else (*build_legend(doc), *build_board_text(doc)):
        made.append(actor)
    if is_solderable_breadboard(board):
        # The breadboard's print in silkscreen, where a perfboard carries its legend.
        for actor in build_pattern_print(board, LEGEND_RGB, 0.02):
            made.append(actor)
    if notes:
        for actor in build_board_notes(doc):
            made.append(actor)
    for actor in build_edge_connectors(doc):
        made.append(actor)
    for actor in build_mounting_holes(doc):
        made.append(actor)
    return made


def populate_renderer(
    ren: vtk.vtkRenderer,
    doc: PerfDocument,
    lookup: FootprintLookup,
    *,
    exploded_mm: float = 0.0,
    highlight: str | None = None,
    pin_names: bool = True,
    board_notes: bool = True,
    xray: bool = False,
    show_ceiling: bool = False,
    spotlight_nets: frozenset[str] = frozenset(),
    subject_actors: list[vtk.vtkActor] | None = None,
    arriving: list[vtk.vtkActor] | None = None,
    drawing: list[DrawOn] | None = None,
    owners: dict[vtk.vtkActor, ActorOwner] | None = None,
    bare: BareBoard | None = None,
) -> dict[str, int]:
    """Rebuild the board's actors in an EXISTING renderer, leaving the camera alone.

    ``exploded_mm`` lifts every part off the board, so the holes each one drops into are
    visible at once (PLAN.md D7). ``highlight`` is a component or conductor id — the value
    ``guide.step_focus`` returns — and dims everything else, which is what turns a frame
    of the assembly sequence into an illustration of one step. ``subject_actors``, if
    given, is filled with the highlighted thing's own solids, which is what
    :func:`frame_step` frames on: where a part IS is what was just drawn, not a second
    answer worked out from the footprint. ``owners``, if given, is filled with the part or
    conductor each of their solids belongs to, which is how a click in the interactive
    view finds what it landed on (:func:`owner_at`).

    ``arriving``, if given, is filled with everything that moves when the highlighted PART
    is lowered into its holes (``ui/arrival.py``): its solids and the names printed on its
    own module, which rise with it. The part has no solder fillets then -- it has not
    reached the board -- so they appear when it lands and the view is drawn again.
    ``drawing``, if given, is filled with how to lay the highlighted CONDUCTOR end to end
    (:class:`DrawOn`); its full drawing is in the renderer as always, and the animation
    takes it out when it starts.

    ``bare``, if given, keeps the empty board's actors from one call to the next, for a
    caller that draws the same board again and again with different things on it.

    The BOARD is never dimmed, only the other parts and the copper. A step card says which
    holes a part goes in, and a reader who cannot see the holes has been given a picture
    of the answer with the question rubbed out.

    This separation is the whole point. The interactive view is refreshed after every
    command, and refreshing used to mean constructing a fresh renderer -- which meant
    ``ResetCamera`` plus a fixed elevation and azimuth. So the 3D viewpoint silently
    snapped back to its default the moment the user did anything: rotate the board, nudge a
    part, and the rotation was gone. The camera belongs to the person looking through it,
    and only an explicit request (opening the view, flipping the board, "Reset View") may
    move it -- see :func:`apply_default_camera`.
    """
    board = doc.board
    # Actors and 2D props only. Lights are not view props, so they survive -- which is what
    # makes this safe to call repeatedly without re-adding a light every time.
    ren.RemoveAllViewProps()

    breadboard = is_breadboard(board)
    for actor in (bare if bare is not None else BareBoard()).actors(doc, board_notes):
        ren.AddActor(actor)
    if exploded_mm <= 0 and not breadboard:
        # Not in an exploded view: the parts are off the board there, and a joint round a
        # lead that is not in its hole is solder on nothing. Nor on a breadboard, which is
        # not soldered.
        for actor in build_joints(
            doc, lookup, unsoldered=highlight if arriving is not None else None
        ):
            ren.AddActor(actor)
    leaders = build_drop_lines(lookup, doc, exploded_mm)
    if leaders is not None:
        ren.AddActor(leaders)
    # Laid out for the whole board, as the 2D view lays them out: where one part's names
    # go depends on what stands beside it (bodies.lay_out_pin_names). Measured with the
    # 2D view's own measure, imported here as Qt is everywhere else in this module.
    printed = None
    if pin_names:
        from .scenetext import pin_name_width_mm

        printed = lay_out_pin_names(doc, lookup, pin_name_width_mm)
    lead_colours = _flying_lead_colours(doc, lookup)
    spot_active = bool(spotlight_nets)
    spot_refs: set[str] = set()
    if spot_active:
        for net in doc.nets:
            if net.id in spotlight_nets:
                for node in net.nodes:
                    spot_refs.add(node.component_ref)
    for comp in doc.components:
        subject = highlight is not None and comp.id == highlight
        in_spot = (not spot_active) or (comp.ref in spot_refs)
        for actor in build_component(lookup, comp, board, lead_colours.get(comp.id)):
            _lift(actor, exploded_mm)
            if highlight is not None:
                (_pick_out if subject else _dim)(actor)
            elif not in_spot:
                actor.GetProperty().SetOpacity(0.26)
            if xray:
                actor.GetProperty().SetOpacity(min(actor.GetProperty().GetOpacity(), 0.22))
            if subject and subject_actors is not None:
                subject_actors.append(actor)
            if subject and arriving is not None:
                arriving.append(actor)
            if owners is not None:
                owners[actor] = ("component", comp.id)
            ren.AddActor(actor)
        if printed is not None:
            # A module's names are on its own board and rise with it, as do a DIP's printed
            # on the chip; a part's names on this board stay on this board -- and so do a
            # module's outer header row's.
            names = printed.labels.get(comp.id, ())
            for rides in (True, False):
                group = tuple(
                    label for label in names if (label.on_module or label.on_body) is rides
                )
                if not group:
                    continue
                for actor in build_pin_names(lookup, comp, board, group):
                    _lift(actor, exploded_mm if rides else 0.0)
                    if highlight is not None:
                        (_pick_out if subject else _dim)(actor)
                    if subject and rides and arriving is not None:
                        arriving.append(actor)
                    if owners is not None:
                        owners[actor] = ("component", comp.id)
                    ren.AddActor(actor)
    net_class_by_id, signal_index = net_colouring(doc)
    # How high each conductor has to sit to clear what it crosses -- from the engine, so
    # 2D and 3D cannot disagree about which wire passes over which. Not a running index:
    # see occupancy.stacking_layers.
    layers = stacking_layers(doc, lookup=lookup)
    cells = finger_cells(doc)
    for cond in doc.conductors:
        subject = highlight is not None and cond.id == highlight
        in_spot = (not spot_active) or (cond.net_id in spotlight_nets)
        clearance = _top_wire_clearance_mm(cond, doc, lookup, cells)
        laid_actors: list[vtk.vtkActor] = []
        for actor in build_conductor(
            cond,
            board,
            stack=layers.get(cond.id, cond.layer_z),
            net_class=net_class_by_id.get(cond.net_id or ""),
            signal_index=signal_index.get(cond.net_id or "", 0),
            cells=cells,
            clearance_mm=clearance,
        ):
            if highlight is not None:
                (_pick_out if subject else _dim)(actor)
            elif not in_spot:
                actor.GetProperty().SetOpacity(0.18)
            if subject and subject_actors is not None:
                subject_actors.append(actor)
            if subject and drawing is not None:
                laid_actors.append(actor)
            if owners is not None:
                owners[actor] = ("conductor", cond.id)
            ren.AddActor(actor)
        if subject and drawing is not None:
            drawing.append(
                DrawOn(
                    build=functools.partial(
                        _laid_conductor,
                        cond,
                        board,
                        stack=layers.get(cond.id, cond.layer_z),
                        net_class=net_class_by_id.get(cond.net_id or ""),
                        signal_index=signal_index.get(cond.net_id or "", 0),
                        cells=cells,
                        clearance_mm=clearance,
                    ),
                    actors=laid_actors,
                    marks=functools.partial(
                        build_end_marks,
                        [
                            (
                                *_place_xy(board, hole, cells),
                                pad_z(board, cond.side),
                            )
                            for hole in (cond.path[0], cond.path[-1])
                        ],
                        board,
                    ),
                    length_mm=sum(
                        math.dist(_place_xy(board, a, cells), _place_xy(board, b, cells))
                        for a, b in pairwise(cond.path)
                    ),
                )
            )
    for actor in build_via_marks(board, board_vias(doc, build_occupancy(doc, lookup)), cells):
        if highlight is not None:
            _dim(actor)
        ren.AddActor(actor)
    shadows = build_wire_shadows(doc, layers, lookup=lookup, cells=cells)
    if shadows is not None:
        ren.AddActor(shadows)
    if show_ceiling and doc.height_limit_mm is not None:
        for actor in build_height_limit_ceiling(doc, lookup):
            ren.AddActor(actor)

    ren.ResetCameraClippingRange()
    return {"actors": ren.GetActors().GetNumberOfItems(), "pads": board.cols * board.rows}


type CameraPreset = Literal["iso", "top", "bottom", "front", "side"]


def build_height_limit_ceiling(
    doc: PerfDocument, lookup: FootprintLookup
) -> list[vtk.vtkActor]:
    """Translucent enclosure-ceiling plane and border at ``board.thickness + height_limit_mm``."""
    limit = doc.height_limit_mm
    if limit is None or limit <= 0:
        return []
    x0, y0, x1, y1 = board_outline_rect(doc.board)
    z = doc.board.thickness + limit
    exceeded = any(
        (fp := lookup(c.footprint_id)) is not None and fp.body_height > limit
        for c in doc.components
    )
    colour = (0.94, 0.35, 0.35) if exceeded else (0.30, 0.72, 1.0)

    plane = vtk.vtkPlaneSource()
    plane.SetOrigin(x0, y0, z)
    plane.SetPoint1(x1, y0, z)
    plane.SetPoint2(x0, y1, z)
    plane.Update()
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(plane.GetOutputPort())
    surface = vtk.vtkActor()
    surface.SetMapper(mapper)
    surface.GetProperty().SetColor(*colour)
    surface.GetProperty().SetOpacity(0.14)
    surface.GetProperty().LightingOff()
    surface.PickableOff()

    pts = vtk.vtkPoints()
    pts.InsertNextPoint(x0, y0, z)
    pts.InsertNextPoint(x1, y0, z)
    pts.InsertNextPoint(x1, y1, z)
    pts.InsertNextPoint(x0, y1, z)
    pts.InsertNextPoint(x0, y0, z)
    line = vtk.vtkPolyLine()
    line.GetPointIds().SetNumberOfIds(5)
    for i in range(5):
        line.GetPointIds().SetId(i, i)
    cells_vtk = vtk.vtkCellArray()
    cells_vtk.InsertNextCell(line)
    poly = vtk.vtkPolyData()
    poly.SetPoints(pts)
    poly.SetLines(cells_vtk)
    edge_mapper = vtk.vtkPolyDataMapper()
    edge_mapper.SetInputData(poly)
    edge = vtk.vtkActor()
    edge.SetMapper(edge_mapper)
    edge.GetProperty().SetColor(*colour)
    edge.GetProperty().SetLineWidth(1.8)
    edge.GetProperty().LightingOff()
    edge.PickableOff()
    return [surface, edge]


def apply_camera_preset(ren: vtk.vtkRenderer, preset: CameraPreset) -> None:
    """Orient and fit the 3D camera to a named inspection angle."""
    if preset == "iso":
        apply_default_camera(ren, flipped=False)
        return
    cam = ren.GetActiveCamera()
    cam.SetPosition(0.0, 0.0, 1.0)
    cam.SetFocalPoint(0.0, 0.0, 0.0)
    cam.SetViewUp(0.0, 1.0, 0.0)
    if preset == "bottom":
        cam.Elevation(180)
    elif preset == "front":
        cam.Elevation(-82)
    elif preset == "side":
        cam.Elevation(-82)
        cam.Azimuth(90)
    cam.OrthogonalizeViewUp()
    cables = [actor for actor in _actors(ren) if actor.GetObjectName() == CABLE_ACTOR_NAME]
    shown = [actor for actor in cables if actor.GetVisibility()]
    if len(shown) < len(_actors(ren)):
        for actor in shown:
            actor.VisibilityOff()
    else:
        shown = []
    ren.ResetCamera()
    if _has_viewport(ren):
        ren.ResetCameraScreenSpace(_FRAME_FILL)
    for actor in shown:
        actor.VisibilityOn()
    ren.ResetCameraClippingRange()


# ---------------------------------------------------------------------------
# The System: every board in the row, and the cables between them
# ---------------------------------------------------------------------------

#: How far a cable's wire leaves its connector straight -- out of the shell or the mouth, which
#: is where a wire is held -- before it is free to hang.
CABLE_LEAD_MM = 6.0

#: How tight a harness wire bends on its own: the length the hanging rope is smoothed over,
#: so it turns over a few millimetres where it leaves a lead or comes off a part's edge
#: rather than kinking there.
CABLE_BEND_MM = 4.0

#: What a cable's actors are called, so the camera can frame the boards without them: a
#: long cable's slack lies far out on the bench, and fitting it would shrink the boards.
CABLE_ACTOR_NAME = "system-cable"

#: A crimped DuPont shell, the female end a harness wire has on a pin header: 2.54 mm square
#: and 14 mm long, slid over the pin down to the moulding.
DUPONT_SHELL_MM = 2.5
DUPONT_SHELL_LENGTH_MM = 14.0
DUPONT_RGB = (0.08, 0.08, 0.09)

def populate_system_renderer(
    ren: vtk.vtkRenderer,
    doc: PerfDocument,
    lookup: FootprintLookup,
    *,
    exploded_mm: float = 0.0,
    pin_names: bool = True,
    board_notes: bool = True,
    owners: dict[vtk.vtkActor, ActorOwner] | None = None,
) -> dict[str, int]:
    """Every board of ``doc`` in the System view's row (``system.board_row``) and the cables
    between them, in an EXISTING renderer, leaving the camera alone as
    :func:`populate_renderer` does.

    Each board is :func:`populate_renderer`'s own drawing of that board alone, built in a
    renderer of its own and moved into place: one way to draw a board, so it looks the same
    in front and beside another.

    ``owners``, if given, is filled with whose each solid is, as the System picks: the board
    for every solid of a board, its parts included -- on the System a board is what is
    picked, and its parts are edited with the board in front -- and the cable for each wire
    and shell of a cable. Each board also gets a stand-in there (:func:`_board_stand_in`),
    which is never drawn and is what a click on its plate lands on.
    """
    ren.RemoveAllViewProps()
    offsets = _world_offsets(doc)
    scratch = vtk.vtkRenderer()
    pads = 0
    obstacles: list[Bounds] = []
    for board_id in board_ids(doc):
        alone = board_document(doc, board_id)
        pads += populate_renderer(
            scratch,
            alone,
            lookup,
            exploded_mm=exploded_mm,
            pin_names=pin_names,
            board_notes=board_notes,
        )["pads"]
        dx, dy = offsets[board_id]
        if owners is not None:
            owners[_board_stand_in(alone.board, dx, dy)] = ("board", board_id)
        props = scratch.GetViewProps()
        props.InitTraversal()
        for _ in range(props.GetNumberOfItems()):
            prop = props.GetNextProp()
            # By its position, which is how every actor here is placed: none carries a user
            # matrix that would turn the offset with it.
            prop.AddPosition(dx, dy, 0.0)
            ren.AddViewProp(prop)
            if owners is not None and isinstance(prop, vtk.vtkActor):
                owners[prop] = ("board", board_id)
            bounds = prop.GetBounds()
            if bounds is not None and bounds[0] <= bounds[1]:
                obstacles.append(tuple(bounds))
        scratch.RemoveAllViewProps()
    for actor in build_cables(
        doc, lookup, exploded_mm=exploded_mm, obstacles=obstacles, owners=owners
    ):
        ren.AddActor(actor)
    ren.ResetCameraClippingRange()
    return {"actors": ren.GetActors().GetNumberOfItems(), "pads": pads}


#: The object name of a board's stand-in on the System (:func:`_board_stand_in`).
BOARD_STAND_IN_NAME = "system-board-stand-in"


def _board_stand_in(board: Board, dx: float, dy: float) -> vtk.vtkActor:
    """A plain slab the size of ``board``'s substrate at ``(dx, dy)``, for picking only: it
    goes into the owners and never into the renderer.

    THE PLATE ITSELF CANNOT BE PICKED. It is glyphed -- one tile per hole, and a pad on each
    (``build_substrate``) -- and a glyph mapper's input is the points it stamps at, with no
    cell for a ray to cross, so :func:`owner_at`'s ray cast passed through every board on
    the System to the room behind it and a click on a board picked nothing. On a board's own
    view that is what a click on the bare board means anyway; on the System the board is
    the thing being clicked. The slab is solid where the plate has holes, so a click
    through a hole picks the board it went through as well.
    """
    x0, y0, x1, y1 = board_outline_rect(board)
    slab = vtk.vtkCubeSource()
    slab.SetBounds(x0 + dx, x1 + dx, y0 + dy, y1 + dy, -board.thickness, 0.0)
    slab.Update()
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(slab.GetOutput())
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    actor.SetObjectName(BOARD_STAND_IN_NAME)
    return actor


def _world_offsets(doc: PerfDocument) -> dict[BoardId, tuple[float, float]]:
    """``system.board_row`` in this view's world, where a row further down is a smaller y."""
    return {board_id: (x, -y) for board_id, (x, y) in board_row(doc).items()}


@dataclass(frozen=True, slots=True)
class _Socket:
    """Where a cable's wire leaves one pin of its connector, which way, and the DuPont shell
    it leaves from when the connector is a pin header."""

    at: tuple[float, float, float]
    out: tuple[float, float, float]
    shell: _Piece | None = None


def build_cables(
    doc: PerfDocument,
    lookup: FootprintLookup,
    *,
    exploded_mm: float = 0.0,
    obstacles: Collection[Bounds] | None = None,
    owners: dict[vtk.vtkActor, ActorOwner] | None = None,
) -> list[vtk.vtkActor]:
    """Every cable of ``doc`` as its wires, in the System's row: a tube per wire from its pin to
    its pin, hanging between them as long as the cable is (``_rope``) over ``obstacles`` --
    the boxes of everything else in the scene -- in the colour the harness cuts it in: its
    own, else its net's (``wirecolour``), through the table the board's own wires are drawn
    from.

    A crossed cable is drawn as it is wired. This shows what will be built; the System view
    and the checks say what is wrong with it. ``owners``, if given, gets each actor's cable.
    """
    from .view2d import named_insulation

    offsets = _world_offsets(doc)
    ground = _ground(doc, obstacles)
    colours = net_colours(doc)
    net_of = {(node.component_ref, node.pin): net.id for net in doc.nets for node in net.nodes}
    pieces: list[_Piece] = []
    whose: list[str] = []
    for cable in doc.cables:
        a = _sockets(doc, lookup, cable.a, offsets, exploded_mm)
        b = _sockets(doc, lookup, cable.b, offsets, exploded_mm)
        if a is None or b is None:
            continue
        (a_ref, a_sockets), (b_ref, b_sockets) = a, b
        for wire in cable.wires:
            start, end = a_sockets.get(wire.a_pin), b_sockets.get(wire.b_pin)
            if start is None or end is None:
                # A pin its part does not have: ERC's pin-not-on-part says so.
                continue
            net_id = net_of.get((a_ref, wire.a_pin)) or net_of.get((b_ref, wire.b_pin))
            colour = named_insulation(
                wire.colour or (colours.get(net_id, "grey") if net_id is not None else "grey")
            )
            pieces.append(
                _Piece(
                    source=_tube_source(
                        _rope(start, end, cable.length_mm, ground), INSULATED_RADIUS_MM
                    ),
                    rgb=(colour.redF(), colour.greenF(), colour.blueF()),
                    position=(0.0, 0.0, 0.0),
                    material=INSULATION,
                )
            )
            pieces.extend(socket.shell for socket in (start, end) if socket.shell is not None)
            whose.extend([cable.id] * (len(pieces) - len(whose)))
    actors = [_actor_for(piece) for piece in pieces]
    for actor, cable_id in zip(actors, whose, strict=True):
        actor.SetObjectName(CABLE_ACTOR_NAME)
        if owners is not None:
            owners[actor] = ("cable", cable_id)
    return actors


def _sockets(
    doc: PerfDocument,
    lookup: FootprintLookup,
    end: CableEnd,
    offsets: dict[BoardId, tuple[float, float]],
    lift: float,
) -> tuple[str, dict[str, _Socket]] | None:
    """The reference of the part a cable end is fitted to, and where a wire leaves each of its
    pins: out of a DuPont shell over a pin header's pin, out of a side-entry terminal's mouth
    where ``_wire_entry_pieces`` draws it, sideways out of a right-angle part
    (:func:`_right_angle_socket`), and out of the top of anything else. ``lift`` is the
    exploded view's, which the part rises by."""
    part = connector_of(doc, end)
    footprint = lookup(part.footprint_id) if part is not None else None
    if part is None or footprint is None:
        return None
    board = board_document(doc, end.board).board
    body = _world_body(lookup, part, board)
    if body is None:
        return None
    dx, dy = offsets[end.board]
    archetype = footprint.body.archetype
    up = (0.0, 0.0, 1.0)
    sockets: dict[str, _Socket] = {}
    for pin, hole in all_pin_holes(part, footprint):
        x, y = _xy(board, hole)
        x, y = x + dx, y + dy
        if archetype == "screw-terminal" and body.entry is not None:
            ex, ey = body.entry
            half_across = (body.size_y if abs(ex) < abs(ey) else body.size_x) / 2
            z = min(_ENTRY_CENTRE_Z_MM, body.height * 0.4) + _LIFT + lift
            sockets[pin.number] = _Socket(
                (x + ex * half_across, y + ey * half_across, z), (ex, ey, 0.0)
            )
        elif archetype == "pin-header":
            seat = min(body.height * 0.3, 2.6) + _LIFT + lift
            shell = _Piece(
                source=_moulded_box(DUPONT_SHELL_MM, DUPONT_SHELL_MM, DUPONT_SHELL_LENGTH_MM),
                rgb=DUPONT_RGB,
                position=(x, y, seat + DUPONT_SHELL_LENGTH_MM / 2),
                material=MOULDED,
            )
            sockets[pin.number] = _Socket((x, y, seat + DUPONT_SHELL_LENGTH_MM), up, shell)
        elif archetype in ("pin-header-ra", "pin-socket-ra"):
            sockets[pin.number] = _right_angle_socket(
                body, (x - dx, y - dy), (dx, dy), female=archetype == "pin-socket-ra", lift=lift
            )
        else:
            sockets[pin.number] = _Socket((x, y, body.height + _LIFT + lift), up)
    return part.ref, sockets


def _right_angle_socket(
    body: _WorldBody,
    pin: tuple[float, float],
    offset: tuple[float, float],
    *,
    female: bool,
    lift: float,
) -> _Socket:
    """Where a cable leaves one pin of a right-angle part: sideways, the way the part points.

    A right-angle part lies on its side (:func:`_right_angle_pieces`), so the top of its
    body is no place for a wire: a header's pin comes out of the moulding's far face and
    takes a DuPont shell lying along it, and a socket's mouth is in that face. Each at the
    level its row bends at -- the row nearest the moulding lowest -- so a two-row part's
    wires leave one above the other, as the pins they are on do. ``pin`` is in the board's
    own frame, as ``body`` is, and ``offset`` moves the result to the board's place in the
    row.
    """
    _body_from, body_to, _pin_reach = RIGHT_ANGLE_REACH_MM["pin-socket-ra" if female else "pin-header-ra"]
    ux, uy = right_angle_direction(body)
    alongs = sorted({round(px * ux + py * uy, 6) for px, py in body.pins}, reverse=True)
    here = pin[0] * ux + pin[1] * uy
    level = min(range(len(alongs)), key=lambda i: abs(alongs[i] - here))
    z = (level + 0.5) * body.height / len(alongs) + _LIFT + lift
    reach = alongs[0] + body_to - here
    fx, fy = pin[0] + ux * reach + offset[0], pin[1] + uy * reach + offset[1]
    out = (ux, uy, 0.0)
    if female:
        return _Socket((fx, fy, z), out)
    length = DUPONT_SHELL_LENGTH_MM
    along_x = ux != 0.0
    shell = _Piece(
        source=_moulded_box(
            length if along_x else DUPONT_SHELL_MM,
            DUPONT_SHELL_MM if along_x else length,
            DUPONT_SHELL_MM,
        ),
        rgb=DUPONT_RGB,
        position=(fx + ux * length / 2, fy + uy * length / 2, z),
        material=MOULDED,
    )
    return _Socket((fx + ux * length, fy + uy * length, z), out, shell)


#: Nodes of a wire's free span, between its two lead-outs, and of each lead-out: enough that
#: the wire is a curve at the size the System is framed at.
_ROPE_NODES = 96
_LEAD_NODES = 4

#: Halvings to find the sag -- or the bow -- that makes a wire its length: well under a
#: tenth of a millimetre on any cable a bench holds.
_ROPE_HALVINGS = 30

#: Times the rope is lifted where smoothing pulled it into a part, and smoothed again.
_ROPE_LIFTS = 40


@dataclass(frozen=True, slots=True)
class _Ground:
    """What a hanging wire can come to rest on: the top of every box in the scene and the
    bench under all of them -- and the substrates, which a loose wire leaves by the shortest
    way."""

    boxes: Any  # numpy (n, 6)
    bench: float
    boards: Any  # numpy (m, 4): x0, x1, y0, y1

    def under(self, xy: Any) -> Any:
        """How low a wire's CENTRE can come over each of ``xy``: the top of the highest box
        within a wire's radius of it, else the bench, plus that radius -- so the tube rests
        on a part it passes over and does not graze into the side of one it passes beside."""
        import numpy

        x, y = xy[:, 0:1], xy[:, 1:2]
        b, r = self.boxes, INSULATED_RADIUS_MM
        inside = (x >= b[:, 0] - r) & (x <= b[:, 1] + r) & (y >= b[:, 2] - r) & (y <= b[:, 3] + r)
        tops = numpy.where(inside, b[:, 5], self.bench).max(axis=1, initial=self.bench)
        return tops + r

    def on_bench(self, xy: Any) -> Any:
        """Whether each of ``xy`` has nothing under it but the bench."""
        return self.under(xy) <= self.bench + INSULATED_RADIUS_MM + 1e-6

    def off_board(self, xy: Any) -> Any:
        """The nearest point off the substrate ``xy`` is over, past its edge by a little more
        than a wire -- or ``xy`` itself, over no board."""
        import numpy

        margin = INSULATED_RADIUS_MM + 1.0
        for x0, x1, y0, y1 in self.boards:
            if x0 <= xy[0] <= x1 and y0 <= xy[1] <= y1:
                ways = [
                    (xy[0] - x0, (x0 - margin, xy[1])),
                    (x1 - xy[0], (x1 + margin, xy[1])),
                    (xy[1] - y0, (xy[0], y0 - margin)),
                    (y1 - xy[1], (xy[0], y1 + margin)),
                ]
                return numpy.array(min(ways, key=lambda way: way[0])[1], dtype=float)
        return numpy.array(xy, dtype=float)


def _ground(doc: PerfDocument, obstacles: Collection[Bounds] | None) -> _Ground:
    """``obstacles``, or the substrates alone where the scene's boxes were not handed over
    (a bare call, as the tests make): a wire then rests on the boards and the bench under
    them, not on their parts."""
    import numpy

    offsets = _world_offsets(doc)
    substrates = []
    for board_id in board_ids(doc):
        board = board_document(doc, board_id).board
        outline = board_outline_mm(board)
        dx, dy = offsets[board_id]
        substrates.append(
            (
                outline.x + dx,
                outline.x + outline.width + dx,
                -(outline.y + outline.height) + dy,
                -outline.y + dy,
                -board.thickness,
                0.0,
            )
        )
    boxes = numpy.array(list(substrates if obstacles is None else obstacles), dtype=float)
    boxes = boxes.reshape(-1, 6)
    bench = float(boxes[:, 4].min()) if len(boxes) else 0.0
    return _Ground(boxes, bench, numpy.array(substrates, dtype=float).reshape(-1, 6)[:, :4])


def _hang(za: float, zb: float, floor: Any, g: float) -> Any:
    """The heights of a rope hung between ``za`` and ``zb`` over evenly spaced nodes, each one
    pulled down by ``g`` and held up by its two neighbours, and none of them under ``floor``
    (whose first and last entries, the ends, are ignored).

    Not relaxed node by node, which takes thousands of passes to settle: with ``w = z - g i^2``
    a free stretch of rope is straight, so the rope is the least CONCAVE ``w`` over the floor
    shifted the same way -- the upper hull of those points, which one pass finds.
    """
    import numpy

    n = len(floor)
    i = numpy.arange(n, dtype=float)
    w = floor - g * i * i
    w[0], w[-1] = za, zb - g * (n - 1) ** 2
    hull: list[int] = []
    for k in range(n):
        while len(hull) >= 2:
            o, a = hull[-2], hull[-1]
            # Drop the middle point when it sits on or under the chord to the new one.
            if (a - o) * (w[k] - w[o]) - (w[a] - w[o]) * (k - o) >= 0:
                hull.pop()
            else:
                break
        hull.append(k)
    return numpy.interp(i, numpy.array(hull, dtype=float), w[hull]) + g * i * i


def _stiffness(nodes: int, held: int, kappa: float) -> Any:
    """The matrix that bends a rope of ``nodes`` points the way a wire bends: the nearest
    curve whose second differences are small, with ``held`` points at either end -- the
    lead-outs -- kept where they are, so the wire leaves its socket straight and turns after
    it. One solve per wire instead of thousands of smoothing passes."""
    import numpy

    second = numpy.zeros((nodes - 2, nodes))
    for j in range(nodes - 2):
        second[j, j : j + 3] = (1.0, -2.0, 1.0)
    bending = kappa * second.T @ second
    free = numpy.arange(held, nodes - held)
    fixed = numpy.r_[numpy.arange(held), numpy.arange(nodes - held, nodes)]
    a = numpy.eye(len(free)) + bending[numpy.ix_(free, free)]
    inverse = numpy.linalg.inv(a)
    matrix = numpy.eye(nodes)
    matrix[free] = 0.0
    matrix[numpy.ix_(free, free)] = inverse
    matrix[numpy.ix_(free, fixed)] = -inverse @ bending[numpy.ix_(free, fixed)]
    return matrix


def _runs(flags: Any) -> list[tuple[int, int]]:
    """Each stretch of three or more consecutive true ``flags``, by its first and last index."""
    runs: list[tuple[int, int]] = []
    first: int | None = None
    for i, flag in enumerate([*map(bool, flags), False]):
        if flag and first is None:
            first = i
        elif not flag and first is not None:
            if i - first >= 3:
                runs.append((first, i - 1))
            first = None
    return runs


def _resampled(corners: list[Any], count: int) -> Any:
    """``count`` points evenly spaced along the polyline through ``corners``."""
    import numpy

    array = numpy.array(corners, dtype=float)
    along = numpy.r_[0.0, numpy.cumsum(numpy.linalg.norm(numpy.diff(array, axis=0), axis=1))]
    wanted = numpy.linspace(0.0, along[-1], count)
    return numpy.column_stack([numpy.interp(wanted, along, array[:, i]) for i in range(array.shape[1])])


def _half_wave(count: int, first: int, last: int) -> Any:
    """Half a sine over nodes ``first`` to ``last`` of ``count``, and nothing elsewhere."""
    import numpy

    node = numpy.arange(count, dtype=float)
    inside = (node >= first) & (node <= last)
    return numpy.where(inside, numpy.sin(numpy.pi * (node - first) / max(last - first, 1)), 0.0)


def _over_boards(xy: Any, ground: _Ground) -> float:
    """How much of the path ``xy`` runs over something rather than the bench."""
    import numpy

    middles = (xy[1:] + xy[:-1]) / 2
    steps = numpy.linalg.norm(numpy.diff(xy, axis=0), axis=1)
    return float(steps[~ground.on_bench(middles)].sum())


def _length(points: Any) -> float:
    import numpy

    return float(numpy.linalg.norm(numpy.diff(points, axis=0), axis=1).sum())


def _rope(
    start: _Socket, end: _Socket, length_mm: float | None, ground: _Ground
) -> list[tuple[float, float, float]]:
    """A wire's centreline from socket to socket, as the wire hangs: straight out of each
    socket for ``CABLE_LEAD_MM``, then down under its own weight onto whatever is beneath --
    the parts, the boards, the bench -- and drawn exactly ``length_mm`` long.

    How far it sags is found, not chosen: the sag whose wire is that long. A wire longer than
    hanging can use up lies on the bench and the rest of it bows out sideways there, as a
    loose wire does. A wire shorter than the straight way between its ends is drawn taut
    along it, in its own colours: the System's row is a picture, not where the boards will
    be (see ``system.cables_short_in_row``). With no length -- cut to fit -- it hangs a
    span's depth, down onto the bench.
    """
    import numpy

    p0, p3 = numpy.array(start.at), numpy.array(end.at)
    a = p0 + numpy.array(start.out) * CABLE_LEAD_MM
    b = p3 + numpy.array(end.out) * CABLE_LEAD_MM
    n, k = _ROPE_NODES, _LEAD_NODES
    t = numpy.linspace(0.0, 1.0, n)[:, None]
    line = a[:2] * (1 - t) + b[:2] * t
    span = math.dist(a, b)
    step = max(span, 1.0) / (n - 1)
    smooth = _stiffness(n + 2 * k, k, (CABLE_BEND_MM / step) ** 4)
    lead_a = [p0 + (a - p0) * j / k for j in range(k)]
    lead_b = [b + (p3 - b) * j / k for j in range(1, k + 1)]

    leads_a, leads_b = numpy.array(lead_a), numpy.array(lead_b)

    def drawn(g: float, xy: Any) -> Any:
        # The plan is smoothed first and the floor taken under it, so the height is hung and
        # bent over the very points it is drawn at: smoothed together, a node slid along the
        # wire off the part it had been held up by, and the wire dropped there in a step.
        plan = smooth @ numpy.vstack([leads_a[:, :2], xy, leads_b[:, :2]])
        floor = ground.under(plan[k : k + n])
        rope = numpy.r_[leads_a[:, 2], _hang(float(a[2]), float(b[2]), floor, g), leads_b[:, 2]]
        height = smooth @ rope
        # Smoothing rounds a wire over a part's edge by pulling it into the part. Where it
        # does, the rope it is smoothed from is lifted by as much and smoothed again, so the
        # wire comes over the edge in a curve rather than being cut off flat at it.
        for _ in range(_ROPE_LIFTS):
            lift = numpy.maximum(floor - height[k : k + n], 0.0)
            if lift.max() < 0.01:
                break
            rope[k : k + n] += lift
            height = smooth @ rope
        height[k : k + n] = numpy.maximum(height[k : k + n], floor)
        return numpy.column_stack([plan, height])

    def matched(shape: Callable[[float], Any], low: float, high: float, want: float) -> Any:
        # Halved toward ``want``, keeping the closest seen: where the wire comes to lie over
        # another part's edge its length steps, and the step is as near as it gets.
        best = shape(low)
        for _ in range(_ROPE_HALVINGS):
            middle = (low + high) / 2
            points = shape(middle)
            if abs(_length(points) - want) < abs(_length(best) - want):
                best = points
            low, high = (middle, high) if _length(points) < want else (low, middle)
        return best

    # Deep enough that the free span is all lying down: the drop to the bench, many times over.
    drop = max(float(a[2]), float(b[2])) - ground.bench + span + 1.0
    deepest = 8.0 * 100.0 * drop / (n - 1) ** 2
    if length_mm is None:
        points = drawn(8.0 * max(span, 1.0) / (n - 1) ** 2, line)
    elif _length(points := drawn(0.0, line)) >= length_mm:
        pass  # Too short to hang: taut.
    elif _length(drawn(deepest, line)) <= length_mm:
        # Longer than hanging uses: the rest of it bows out sideways on the bench.
        path, bulge = _slack(line, a[:2], b[:2], length_mm, ground, lambda xy: drawn(deepest, xy))
        points = matched(
            lambda amplitude: drawn(deepest, path + bulge * amplitude), 0.0, length_mm, length_mm
        )
    else:
        points = matched(
            lambda log_g: drawn(math.exp(log_g), line),
            math.log(deepest * 1e-7),
            math.log(deepest),
            length_mm,
        )
    return [(float(x), float(y), float(z)) for x, y, z in points]


def _slack(
    line: Any, a: Any, b: Any, length_mm: float, ground: _Ground, lying: Callable[[Any], Any]
) -> tuple[Any, Any]:
    """Where a wire too long to hang puts the rest of itself: the path it lies along from
    ``a`` to ``b``, and how far each node of it moves sideways per millimetre of bow.

    Tried, not assumed. The path is the straight one; or off each board by its nearest edge
    and straight between; or off each board by its back edge, along the bench behind the
    whole row and in again -- or the same in front of it. The bow is half a wave over one
    stretch of the path that is on the bench, to either side. Each is bowed as deep as the
    slack needs, roughly, and the one with the least wire over a board wins: the slack lies
    in the gap between two boards when that is where the wire already is, and beside or
    behind them when it is not, never across their parts.
    """
    import numpy

    best: tuple[float, float, Any, Any] | None = None
    margin = INSULATED_RADIUS_MM + 1.0
    behind = float(ground.boards[:, 3].max()) + margin if len(ground.boards) else a[1]
    before = float(ground.boards[:, 2].min()) - margin if len(ground.boards) else a[1]
    paths = [line] + [
        _resampled(corners, len(line))
        for corners in (
            [a, ground.off_board(a), ground.off_board(b), b],
            [a, (a[0], behind), (b[0], behind), b],
            [a, (a[0], before), (b[0], before), b],
        )
    ]
    for path in paths:
        spare = length_mm - _length(lying(path))
        if spare < 0.0:
            continue
        for first, last in _runs(ground.on_bench(path)) or [(0, len(path) - 1)]:
            chord = path[last] - path[first]
            width = float(numpy.linalg.norm(chord))
            normal = (
                numpy.array([-chord[1], chord[0]]) / width if width else numpy.array([0.0, 1.0])
            )
            # Half a wave ``depth`` deep over ``width`` is about sqrt(width^2 + 4 depth^2) long.
            depth = math.sqrt((width + spare) ** 2 - width**2) / 2
            wave = _half_wave(len(path), first, last)[:, None]
            for side in (normal, -normal):
                bulge = wave * side
                over = _over_boards(path + bulge * depth, ground)
                if best is None or (over, -width) < best[:2]:
                    best = (over, -width, path, bulge)
    if best is None:
        return line, numpy.zeros_like(line)
    return best[2], best[3]


# ---------------------------------------------------------------------------
# What a click lands on, and what is selected
# ---------------------------------------------------------------------------
#
# THE 3D VIEW WAS ONLY EVER LOOKED AT. The board and the sheet cross-probe -- a symbol
# clicked selects its part on the board, a wire lights its net -- and with the three views
# side by side, a part found in 3D had to be found again in 2D by eye. A click here goes
# through the same doors the sheet's does, and what is selected anywhere is tinted here.

#: What a solid belongs to: a part or a conductor, by id.
#: Whose a solid is, for a click in 3D: a part or a conductor on a board's own view, and on
#: the System's a board (every solid of it, parts and all) or a cable (its wires and shells).
type ActorOwner = tuple[Literal["component", "conductor", "board", "cable"], str]


def owner_at(
    ren: vtk.vtkRenderer, owners: dict[vtk.vtkActor, ActorOwner], x: int, y: int
) -> ActorOwner | None:
    """The part or conductor drawn at display position ``(x, y)`` -- VTK's, from the bottom
    left -- or ``None`` for the board, the room or nothing at all. On the System, the board
    or the cable there (see :func:`populate_system_renderer`).

    Uses a two-stage ray cast so thin wires are effortless to click without ever stealing
    picks from neighbouring components."""
    picker = vtk.vtkCellPicker()
    picker.SetTolerance(0.0012)
    hit = owners.get(picker.GetActor()) if picker.Pick(x, y, 0, ren) else None
    if hit is None:
        conductors = [actor for actor, (kind, _id) in owners.items() if kind == "conductor"]
        if conductors:
            wire_picker = vtk.vtkCellPicker()
            wire_picker.SetTolerance(0.0055)
            wire_picker.PickFromListOn()
            for actor in conductors:
                wire_picker.AddPickList(actor)
            if wire_picker.Pick(x, y, 0, ren):
                hit = owners.get(wire_picker.GetActor())
    stand_ins = [actor for actor in owners if actor.GetObjectName() == BOARD_STAND_IN_NAME]
    if not stand_ins:
        return hit
    # The boards' plates, which the cast above cannot see (``_board_stand_in``): the nearer
    # of the two along the ray is what the click landed on.
    plates = vtk.vtkCellPicker()
    plates.SetTolerance(0.0005)
    plates.PickFromListOn()
    for actor in stand_ins:
        plates.AddPickList(actor)
    if not plates.Pick(x, y, 0, ren):
        return hit
    if hit is not None:
        eye = ren.GetActiveCamera().GetPosition()
        if math.dist(eye, picker.GetPickPosition()) <= math.dist(eye, plates.GetPickPosition()):
            return hit
    return owners.get(plates.GetActor())


#: Start (emerald) and End (amber) ring colours for 3D selected-wire tracing.
TRACE_START_RGB: tuple[float, float, float] = (0.10, 0.88, 0.56)
TRACE_END_RGB: tuple[float, float, float] = (1.0, 0.76, 0.18)
#: Opaque matte charcoal-grey for unselected wires when tracing a selected wire.
#: Avoids VTK alpha-blended transparency artefacts across overlapping tubes.
TRACE_DIM_CONDUCTOR_RGB: tuple[float, float, float] = (0.11, 0.13, 0.15)
TRACE_DIM_CONDUCTOR_ROUGHNESS = 0.92


def focus_camera_on_holes(
    ren: vtk.vtkRenderer,
    doc: PerfDocument,
    holes: Sequence[HoleCoord],
    *,
    flipped: bool = False,
) -> None:
    """Zoom and frame the 3D camera directly onto ``holes`` at a crisp 3/4 bench angle."""
    if not holes:
        apply_default_camera(ren, flipped=flipped)
        return
    board = doc.board
    cells = finger_cells(doc)
    pts = [_place_xy(board, h, cells) for h in holes]
    cx = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2
    cy = (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2
    cz = pad_z(board, "bottom") if flipped else pad_z(board, "top")
    span = max(
        (max(p[0] for p in pts) - min(p[0] for p in pts)) * 1.15,
        (max(p[1] for p in pts) - min(p[1] for p in pts)) * 1.35,
        board.pitch * 8.5,
    )
    cam = ren.GetActiveCamera()
    dist = max(36.0, span * 2.85)
    cam.SetFocalPoint(cx, cy, cz)
    cam.SetPosition(cx, cy, cz + (-dist if flipped else dist))
    cam.SetViewUp(0.0, 1.0, 0.0)
    cam.Elevation(-28.0 if not flipped else 28.0)
    cam.Azimuth(12.0 if not flipped else -12.0)
    cam.OrthogonalizeViewUp()
    ren.ResetCameraClippingRange()


def build_conductor_trace_marks(
    document: PerfDocument, conductor_ids: Collection[str]
) -> list[vtk.vtkActor]:
    """Build glowing start/end rings on both faces for each selected conductor."""
    if not conductor_ids:
        return []
    wanted = set(conductor_ids)
    board = document.board
    cells = finger_cells(document)
    extent_x, extent_y = pad_extent_mm(board)
    pad_r = max(extent_x, extent_y) / 2
    inner = pad_r + END_MARK_GAP_MM
    outer = pad_r + END_MARK_GAP_MM + END_MARK_WIDTH_MM * 1.15
    ring = _ring_polydata(inner, outer)
    z_top = pad_z(board, "top") + END_MARK_LIFT_MM * 2.2
    z_bot = pad_z(board, "bottom") - END_MARK_LIFT_MM * 2.2
    actors: list[vtk.vtkActor] = []
    for cond in document.conductors:
        if cond.id not in wanted or not cond.path:
            continue
        ends = ((cond.path[0], TRACE_START_RGB), (cond.path[-1], TRACE_END_RGB))
        for hole, rgb in ends:
            x, y = _place_xy(board, hole, cells)
            for z in (z_top, z_bot):
                mapper = vtk.vtkPolyDataMapper()
                mapper.SetInputData(ring)
                actor = vtk.vtkActor()
                actor.SetMapper(mapper)
                actor.SetPosition(x, y, z)
                prop = actor.GetProperty()
                prop.SetColor(*rgb)
                prop.SetLighting(False)
                prop.SetOpacity(0.98)
                actors.append(actor)
    return actors


def show_selection(
    owners: dict[vtk.vtkActor, ActorOwner],
    selected: Collection[str],
    tinted: dict[vtk.vtkActor, tuple[tuple[float, float, float], float]],
    *,
    dim_other_conductors: bool = False,
    dimmed: dict[vtk.vtkActor, tuple[tuple[float, float, float], float, float]] | None = None,
) -> bool:
    """Tint the solids of whatever is selected and give the rest their own colour back,
    in the actors already built.

    When ``dim_other_conductors`` is True and ``dimmed`` is supplied, unrelated conductor
    solids switch to opaque matte charcoal-grey (``TRACE_DIM_CONDUCTOR_RGB``) instead of
    transparent ghosts, while the selected wire keeps its own vivid hue lifted cleanly."""
    changed = False
    for actor, (kind, ident) in owners.items():
        wanted = ident in selected
        if wanted and actor not in tinted:
            prop = actor.GetProperty()
            orig_color = prop.GetColor()
            orig_rough = prop.GetRoughness()
            orig_amb = prop.GetAmbient()
            tinted[actor] = (orig_color, orig_rough)
            if dim_other_conductors and kind == "conductor":
                # Keep the wire's own hue vivid and glossy instead of washing it pale cyan.
                if dimmed is not None:
                    dimmed[actor] = (orig_color, orig_rough, orig_amb)
                prop.SetColor(*(min(1.0, c * 1.18 + 0.14) for c in orig_color))
                prop.SetRoughness(0.18)
                prop.SetAmbient(0.42)
                prop.SetOpacity(1.0)
            else:
                _pick_out(actor)
            changed = True
        elif not wanted and actor in tinted:
            colour, roughness = tinted.pop(actor)
            prop = actor.GetProperty()
            prop.SetColor(*colour)
            prop.SetRoughness(roughness)
            if dimmed is not None and actor in dimmed:
                _c, _r, amb = dimmed.pop(actor)
                prop.SetAmbient(amb)
            changed = True

        if dimmed is not None and not wanted:
            want_dim = dim_other_conductors and kind == "conductor"
            if want_dim and actor not in dimmed:
                prop = actor.GetProperty()
                dimmed[actor] = (prop.GetColor(), prop.GetRoughness(), prop.GetAmbient())
                prop.SetColor(*TRACE_DIM_CONDUCTOR_RGB)
                prop.SetRoughness(TRACE_DIM_CONDUCTOR_ROUGHNESS)
                prop.SetAmbient(0.0)
                prop.SetOpacity(1.0)
                changed = True
            elif not want_dim and actor in dimmed:
                colour, roughness, amb = dimmed.pop(actor)
                prop = actor.GetProperty()
                prop.SetColor(*colour)
                prop.SetRoughness(roughness)
                prop.SetAmbient(amb)
                changed = True
    return changed


def apply_default_camera(
    ren: vtk.vtkRenderer, flipped: bool = False, across: bool = False
) -> None:
    """Frame the board from the standard three-quarter viewpoint.

    Called when the view is first shown, when the board is flipped, and by "Reset Camera" --
    never as a side effect of the document changing.

    The orientation is set ABSOLUTELY before the three-quarter tilt is applied, because
    ``Elevation`` and ``Azimuth`` are relative and ``ResetCamera`` preserves the current
    direction of view. Without the reset to a known axis, calling this after the user had
    orbited would re-frame the board while keeping their accumulated rotation and then tilt
    a further 32 degrees from wherever that left it -- so "Reset Camera" would move the view
    without resetting it, and would land somewhere different every time it was pressed.
    These three values are vtkCamera's own defaults, so a first call is unaffected.

    THE BOARD IS FITTED ON SCREEN, AFTER THE TILT, IN THE WINDOW'S OWN SHAPE. It used to be
    ``ResetCamera`` and then a fixed ``Zoom(1.35)``: that fits a bounding SPHERE by the
    vertical view angle alone, the zoom then cuts it to three quarters, and the tilt brings
    the near edge of a tall board towards the camera -- so every portrait board had its
    near edge off the bottom of the frame (atmega328-relay: corners at y -87..914 in a
    950 px window) and its far edge off the top when flipped. ``ResetCameraScreenSpace``
    fits what is actually drawn, as projected, to ``_FRAME_FILL`` of the viewport.

    It needs the viewport's size to do that, so a renderer with no window yet is only
    ``ResetCamera``-ed, which VTK leaves alone rather than guessing. Every caller that
    shows a picture therefore calls this once the window has its size: ``render_offscreen``
    and ``render_step_images`` after ``SetSize``, and the panel on its first real resize.

    ``across`` lays the board's columns up the screen instead of its rows, for a picture of
    a tall board in a wide frame: a 2 x 8 cm strip framed upright fills a fifth of a
    landscape animation and leaves the rest of it dark.
    """
    cam = ren.GetActiveCamera()
    cam.SetPosition(0.0, 0.0, 1.0)
    cam.SetFocalPoint(0.0, 0.0, 0.0)
    cam.SetViewUp(*((-1.0, 0.0, 0.0) if across else (0.0, 1.0, 0.0)))

    if flipped:
        cam.Elevation(180)
    cam.Elevation(-32)
    cam.Azimuth(18)
    cam.OrthogonalizeViewUp()
    # The System's cables are left out of the fit: the boards are what is framed, and the
    # slack of a long cable may run off the frame. Shown again before the clipping range is
    # set, so nothing of them is clipped away.
    cables = [actor for actor in _actors(ren) if actor.GetObjectName() == CABLE_ACTOR_NAME]
    shown = [actor for actor in cables if actor.GetVisibility()]
    if len(shown) < len(_actors(ren)):
        for actor in shown:
            actor.VisibilityOff()
    else:
        shown = []
    ren.ResetCamera()
    if _has_viewport(ren):
        ren.ResetCameraScreenSpace(_FRAME_FILL)
    for actor in shown:
        actor.VisibilityOn()
    ren.ResetCameraClippingRange()


type Vec3 = tuple[float, float, float]


class CameraPose(NamedTuple):
    """Where a camera stands, in the terms a move between two of them is eased in: what it
    looks at, the way back from that to the eye, how far, which way is up, and the lens."""

    focal: Vec3
    direction: Vec3  # unit, from the focal point towards the eye
    distance: float
    view_up: Vec3
    view_angle: float


def _unit(v: Vec3) -> Vec3:
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (0.0, 0.0, 1.0) if n < 1e-12 else (v[0] / n, v[1] / n, v[2] / n)


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _mix(a: Vec3, b: Vec3, wa: float, wb: float) -> Vec3:
    return (wa * a[0] + wb * b[0], wa * a[1] + wb * b[1], wa * a[2] + wb * b[2])


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _spun(v: Vec3, axis: Vec3, angle: float) -> Vec3:
    """``v`` turned by ``angle`` about the unit ``axis``, by the right-hand rule."""
    cos, sin = math.cos(angle), math.sin(angle)
    along = _dot(axis, v) * (1.0 - cos)
    return _mix(_mix(v, _cross(axis, v), cos, sin), axis, 1.0, along)


def _turn_between(start: CameraPose, end: CameraPose) -> tuple[Vec3, float]:
    """The one turn, as (unit axis, angle), that takes the start's view to the end's:
    direction and up together, as a thing held in the hand is turned.

    Eased apart, the two disagreed halfway through turning the board over. The two views of
    a flip look from opposite sides with the SAME up, so the eye went over the top while up
    stayed where it was, and the picture spun half round in one frame as they passed -- after
    a pass straight under the lamp, where every pad and the mask flashed white (8.5 % of the
    board, 0.2 % now). One turn about their common up has neither.

    A half turn may go either way round: over the top of the screen where it tumbles, and
    otherwise to the right.
    """
    frames = []
    for pose in (start, end):
        up = _unit(_mix(pose.view_up, pose.direction, 1.0, -_dot(pose.view_up, pose.direction)))
        frames.append((_cross(up, pose.direction), up, pose.direction))
    before, after = frames
    # The rotation matrix, row by row: each axis of the first frame carried to the second's.
    m = [[sum(after[k][r] * before[k][c] for k in range(3)) for c in range(3)] for r in range(3)]
    cos = max(-1.0, min(1.0, (m[0][0] + m[1][1] + m[2][2] - 1.0) / 2.0))
    if cos > 1.0 - 1e-12:
        return (0.0, 0.0, 1.0), 0.0
    if cos > -0.999999:
        axis = _unit((m[2][1] - m[1][2], m[0][2] - m[2][0], m[1][0] - m[0][1]))
        return axis, math.acos(cos)
    # Half a turn: the matrix is symmetric and its axis is the longest column of m + 1.
    columns: list[Vec3] = [
        (m[0][c] + (c == 0), m[1][c] + (c == 1), m[2][c] + (c == 2)) for c in range(3)
    ]
    axis = _unit(max(columns, key=lambda column: _dot(column, column)))
    right, up, direction = before
    halfway = _spun(direction, axis, math.pi / 2)
    over = _dot(halfway, up)
    if (over if abs(over) > 1e-6 else _dot(halfway, right)) < 0.0:
        axis = _mix(axis, axis, -1.0, 0.0)
    return axis, math.pi


def _vec3(values: Sequence[float]) -> Vec3:
    return (float(values[0]), float(values[1]), float(values[2]))


def camera_pose(cam: vtk.vtkCamera) -> CameraPose:
    focal = _vec3(cam.GetFocalPoint())
    eye = _vec3(cam.GetPosition())
    offset = _mix(eye, focal, 1.0, -1.0)
    return CameraPose(
        focal=focal,
        direction=_unit(offset),
        distance=math.sqrt(_dot(offset, offset)),
        view_up=_unit(_vec3(cam.GetViewUp())),
        view_angle=float(cam.GetViewAngle()),
    )


def set_camera_pose(cam: vtk.vtkCamera, pose: CameraPose) -> None:
    cam.SetFocalPoint(*pose.focal)
    cam.SetPosition(*_mix(pose.focal, pose.direction, 1.0, pose.distance))
    cam.SetViewUp(*pose.view_up)
    cam.SetViewAngle(pose.view_angle)
    cam.OrthogonalizeViewUp()


def pose_between(start: CameraPose, end: CameraPose, t: float) -> CameraPose:
    """The camera ``t`` (0..1) of the way from ``start`` to ``end``: round the subject, not
    through it. The focal point slides, the eye swings on a sphere about it and up turns with
    it (``_turn_between``), and the distance changes by the same ratio every frame, so a
    zoom feels even. ``t`` = 0 and 1 are the two poses exactly."""
    if t <= 0.0:
        return start
    if t >= 1.0:
        return end
    axis, angle = _turn_between(start, end)
    direction = _unit(_spun(start.direction, axis, angle * t))
    up = _spun(start.view_up, axis, angle * t)
    # Up stays perpendicular to the line of sight, as vtkCamera keeps it.
    up = _unit(_mix(up, direction, 1.0, -_dot(up, direction)))
    if start.distance > 1e-9 and end.distance > 1e-9:
        distance = start.distance * (end.distance / start.distance) ** t
    else:
        distance = start.distance + (end.distance - start.distance) * t
    return CameraPose(
        focal=_mix(start.focal, end.focal, 1.0 - t, t),
        direction=direction,
        distance=distance,
        view_up=up,
        view_angle=start.view_angle + (end.view_angle - start.view_angle) * t,
    )


def _actors(ren: vtk.vtkRenderer) -> list[vtk.vtkActor]:
    collection = ren.GetActors()
    collection.InitTraversal()
    return [collection.GetNextActor() for _ in range(collection.GetNumberOfItems())]


#: How much of the viewport the board fills once framed: enough margin that the orbit
#: handle is not the board's own corner, little enough that the parts are worth looking at.
_FRAME_FILL = 0.9


def _has_viewport(ren: vtk.vtkRenderer) -> bool:
    """Whether ``ren`` is in a window that has been given a size."""
    window = ren.GetRenderWindow()
    if window is None:
        return False
    width, height = window.GetSize()
    return bool(width > 1 and height > 1)


# ---------------------------------------------------------------------------
# The room, generated rather than shipped
# ---------------------------------------------------------------------------
#
# A PBR MATERIAL WITH NOTHING TO REFLECT IS A FLAT COLOUR. That is the half of the change
# that is easy to leave out: metallic/roughness describe how a surface answers its
# surroundings, and a scene lit only by two lamps has no surroundings -- so a tinned can
# comes back darker than it was under Phong rather than looking like metal. Image-based
# lighting gives every surface a whole environment to answer, and it is what puts the long
# soft highlight down a capacitor and the sheen across a solder-masked board.
#
# THE ENVIRONMENT IS BUILT, NOT DOWNLOADED, which is PLAN.md D6 applied to lighting rather
# than to geometry: no asset, no licence to inherit, nothing to ship and nothing to go
# missing from a frozen build. What it describes is the only room this view is ever set
# in -- somebody at a bench with a lamp over it -- so six small faces of gradient plus one
# bright rectangle overhead say all of it. The rectangle is the part that matters: a
# cylinder under a POINT light has a round dot on it and a cylinder under a softbox has a
# long streak, and the streak is what the eye reads as "photograph".
#
# Values run past 1.0 on purpose. The lamp has to be brighter than the room or there is
# nothing for a smooth surface to pick out, which is what an HDR environment is for, so
# the faces are float and not bytes.

#: Face size. IBL blurs this heavily to build its roughness mip chain, so detail here is
#: wasted; what matters is that the gradient is smooth and the lamp has soft edges.
_ENV_FACE_PX = 64

#: The room, in the texture's own frame: +Y is up, and ``SetEnvironmentUp`` below tells the
#: renderer that our world's up is +Z instead.
_ENV_SKY = (1.12, 1.16, 1.28)
_ENV_HORIZON = (0.64, 0.67, 0.74)
_ENV_FLOOR = (0.34, 0.36, 0.40)
#: The bench lamp. Wide and shallow, like a real softbox, so a can gets a streak.
_ENV_LAMP = 9.2
_ENV_LAMP_WIDE = 0.85
_ENV_LAMP_DEEP = 0.30

#: How finely VTK works out the DIFFUSE light from the room, which it does on the GPU before
#: a renderer's first frame. Its defaults -- 256 px a face, a sample every 0.05 rad, some
#: four thousand samples a pixel -- are sized for a photographed HDR environment, and this
#: room is 64 px of smooth gradient with one soft lamp in it. Diffuse light is the most
#: blurred thing in the scene; nothing it produces changes at a finer scale than this.
#:
#: MEASURED, AND IT WAS THE WHOLE OF THE SLOWDOWN ON A MACHINE WITHOUT A GPU. On llvmpipe the
#: first frame of ``dense.perf`` took 12.7 s at VTK's defaults and 0.5 s with no environment
#: at all; with these two it takes 1.4 s, and the guide's 33 step images 8.2 s instead of
#: 41.6. The macOS CI runner has no GPU either, and the same step images took it 820 s.
#: Rendered on a real GPU at 1400 x 950, the two settings differ from the defaults by at
#: most 3 levels in 255 on any pixel -- the same picture. The contact-shadow pass was
#: measured too and is not the cost.
_IRRADIANCE_PX = 32
_IRRADIANCE_STEP_RAD = 0.1

#: The other table VTK fills before the first frame: how a rough surface spreads light,
#: indexed by angle and roughness. It describes no room at all, only the shading model,
#: and 512 x 512 at 1024 samples a texel was most of what the irradiance change above left
#: behind. It is pure arithmetic, which llvmpipe vectorises and Apple's software renderer
#: does not: 2.6 s to 1.2 s for the first frame on single-threaded llvmpipe, but 102 s to
#: 24 s on the macOS CI runner. The table is a smooth function read with linear filtering,
#: and at 128 the rendered board is within 1 level in 255 of the one at 512 on every pixel.
_BRDF_TABLE_PX = 128


def _env_colour(x: float, y: float, z: float) -> tuple[float, float, float]:
    """What the room looks like in one direction. ``y`` is up in the texture's own frame."""
    length = math.sqrt(x * x + y * y + z * z) or 1.0
    x, y, z = x / length, y / length, z / length
    if y >= 0.0:
        # Smoothstep from the horizon to the sky, so the gradient has no visible band in it.
        t = y * y * (3.0 - 2.0 * y)
        base = [h + (s - h) * t for h, s in zip(_ENV_HORIZON, _ENV_SKY, strict=True)]
    else:
        t = (-y) ** 0.6
        base = [h + (f - h) * t for h, f in zip(_ENV_HORIZON, _ENV_FLOOR, strict=True)]
    if y > 0.25:
        # Main overhead warm-daylight key softbox, offset slightly for crisp form.
        d = math.sqrt(((x + 0.22) / _ENV_LAMP_WIDE) ** 2 + ((z - 0.18) / _ENV_LAMP_DEEP) ** 2)
        if d < 1.0:
            glow = (1.0 - d) ** 2 * _ENV_LAMP * min(1.0, (y - 0.25) / 0.35)
            base[0] += glow * 1.02
            base[1] += glow * 0.99
            base[2] += glow * 0.95
    if y > 0.08 and x > 0.15:
        # Secondary cool side/rim softbox to carve highlights on pins, cans and solder.
        d_rim = math.sqrt(
            ((x - 0.70) / 0.55) ** 2
            + ((y - 0.42) / 0.40) ** 2
            + ((z + 0.28) / 0.55) ** 2
        )
        if d_rim < 1.0:
            rim = (1.0 - d_rim) ** 2 * 3.4
            base[0] += rim * 0.86
            base[1] += rim * 0.94
            base[2] += rim * 1.08
    if y < -0.25:
        # Lower bench bounce softbox so flipped solder-side metal gleams richly.
        d_low = math.sqrt((x / 0.95) ** 2 + (z / 0.65) ** 2)
        if d_low < 1.0:
            bounce = (1.0 - d_low) ** 2 * 2.4 * min(1.0, (-y - 0.25) / 0.35)
            base[0] += bounce * 0.95
            base[1] += bounce * 0.97
            base[2] += bounce * 1.02
    return (base[0], base[1], base[2])


#: OpenGL's cube-map convention: +X, -X, +Y, -Y, +Z, -Z, and each face's own axes.
_ENV_FACES = (
    ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, -1.0, 0.0)),
    ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0)),
    ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
    ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),
    ((0.0, 0.0, -1.0), (-1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),
)

_environment: vtk.vtkTexture | None = None


def environment_texture() -> vtk.vtkTexture:
    """The cube map above, built once and shared by every renderer in the process.

    Built once because it is the same room every time and filling six faces in Python is
    the one part of a rebuild that would be worth noticing -- a refresh happens on every
    edit, and this does not change between them.
    """
    global _environment
    if _environment is not None:
        return _environment
    texture = vtk.vtkTexture()
    texture.CubeMapOn()
    texture.InterpolateOn()
    texture.MipmapOn()
    # THE ONE CALL WITHOUT WHICH THIS IS A RAINBOW. A vtkTexture's default colour mode maps
    # scalars through a lookup table, and VTK's default table is the jet colormap -- so the
    # room came back as a spectrum and every metal part on the board reflected it. Direct
    # scalars says "these ARE the colours", which is the only reading a float environment
    # map has.
    texture.SetColorModeToDirectScalars()
    half = (_ENV_FACE_PX - 1) / 2.0
    for index, (forward, right, up) in enumerate(_ENV_FACES):
        image = vtk.vtkImageData()
        image.SetDimensions(_ENV_FACE_PX, _ENV_FACE_PX, 1)
        image.AllocateScalars(vtk.VTK_FLOAT, 3)
        for row in range(_ENV_FACE_PX):
            v = (row - half) / half
            for col in range(_ENV_FACE_PX):
                u = (col - half) / half
                rgb = _env_colour(
                    forward[0] + right[0] * u + up[0] * v,
                    forward[1] + right[1] * u + up[1] * v,
                    forward[2] + right[2] * u + up[2] * v,
                )
                for channel in range(3):
                    image.SetScalarComponentFromFloat(col, row, 0, channel, rgb[channel])
        texture.SetInputDataObject(index, image)
    _environment = texture
    return texture


#: The 3D viewport's default dark background (also used by offscreen build-guide renders).
DEFAULT_BACKGROUND: tuple[float, float, float] = (0.09, 0.09, 0.11)


def hex_to_rgb(colour: str) -> tuple[float, float, float]:
    """A ``#rrggbb`` token as VTK's normalised (r, g, b) triple."""
    value = colour.lstrip("#")
    return (
        int(value[0:2], 16) / 255.0,
        int(value[2:4], 16) / 255.0,
        int(value[4:6], 16) / 255.0,
    )


def set_background_hex(ren: vtk.vtkRenderer, colour: str | None) -> None:
    """Set ``ren``'s background to a subtle radial studio vignette derived from ``colour``
    (``#rrggbb``), or :data:`DEFAULT_BACKGROUND`."""
    rgb = DEFAULT_BACKGROUND if colour is None else hex_to_rgb(colour)
    lum = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]
    if lum < 0.5:
        center = (min(1.0, rgb[0] + 0.065), min(1.0, rgb[1] + 0.072), min(1.0, rgb[2] + 0.090))
        edge = (rgb[0] * 0.68, rgb[1] * 0.68, rgb[2] * 0.74)
    else:
        center = (min(1.0, rgb[0] + 0.03), min(1.0, rgb[1] + 0.03), min(1.0, rgb[2] + 0.03))
        edge = (rgb[0] * 0.88, rgb[1] * 0.89, rgb[2] * 0.92)
    ren.SetBackground(*center)
    ren.SetBackground2(*edge)
    ren.GradientBackgroundOn()
    ren.SetGradientMode(
        vtk.vtkRenderer.GradientModes.VTK_GRADIENT_RADIAL_VIEWPORT_FARTHEST_CORNER
    )


def build_renderer(
    doc: PerfDocument,
    lookup: FootprintLookup,
    flipped: bool = False,
    *,
    exploded_mm: float = 0.0,
    highlight: str | None = None,
    pin_names: bool = True,
    board_notes: bool = True,
    xray: bool = False,
    show_ceiling: bool = False,
    spotlight_nets: frozenset[str] = frozenset(),
    owners: dict[vtk.vtkActor, ActorOwner] | None = None,
    background: str | None = None,
) -> tuple[vtk.vtkRenderer, dict[str, int]]:
    """A renderer with the board in it, framed and lit. For a first build or a one-off
    offscreen render; an interactive view refreshes with :func:`populate_renderer`."""
    ren = vtk.vtkRenderer()
    set_background_hex(ren, background)
    stats = populate_renderer(
        ren,
        doc,
        lookup,
        exploded_mm=exploded_mm,
        highlight=highlight,
        pin_names=pin_names,
        board_notes=board_notes,
        xray=xray,
        show_ceiling=show_ceiling,
        spotlight_nets=spotlight_nets,
        owners=owners,
    )
    apply_default_camera(ren, flipped)

    apply_default_lighting(ren)
    apply_environment(ren)
    apply_contact_shadows(ren)
    return ren, stats


#: The environment variable that turns the two GPU-heavy parts of this view off.
#:
#: IMAGE-BASED LIGHTING AND THE AMBIENT-OCCLUSION PASS ARE THE ONLY THINGS HERE THAT ASK
#: THE DRIVER FOR ANYTHING UNUSUAL -- a float cube map with a prefiltered mip chain, and a
#: second render pass with its own framebuffers. Everything else in this module is
#: triangles and a colour. VTK does not raise when a driver cannot do something: it ends
#: the process (see ``offscreen_gl_available``, which exists for exactly that), so the one
#: honest thing to offer somebody whose machine goes down is a way to run without them.
#:
#: What is lost is the room and the contact shadows. What is kept is every material, every
#: borrowed package and both lamps, which is still a great deal more than the flat shading
#: this replaced.
#:
#:     PERFBOARD_STUDIO_SIMPLE_3D=1 perfboard-studio
SIMPLE_3D_ENV = "PERFBOARD_STUDIO_SIMPLE_3D"


def rich_shading_wanted() -> bool:
    """Whether to ask the driver for image-based lighting and contact shadows.

    Read from the environment on every call rather than cached, so a person can answer the
    question "is it this?" by setting a variable and starting the application again, which
    is the only tool somebody has for a crash that happens before anything is logged.
    """
    return os.environ.get(SIMPLE_3D_ENV, "").strip() not in ("1", "true", "yes", "on")


def apply_environment(ren: vtk.vtkRenderer) -> None:
    """Give the materials a room to reflect.

    Without this the PBR shading above is a downgrade rather than an upgrade: metallic and
    roughness describe how a surface answers its SURROUNDINGS, and two lamps in the void
    are not surroundings -- a tinned can under them comes back darker than it was under
    Phong, because a mirror pointed at nothing is black.

    ``SetEnvironmentUp`` is the call it is easy to leave out and hard to see the absence
    of: VTK's default frame is Y-up and this application's world is Z-up, so without it the
    bench lamp sits somewhere off to the side of the board and every part is lit from the
    wrong place -- consistently, which is what makes it look merely odd rather than broken.
    """
    if not rich_shading_wanted():
        return
    ren.SetEnvironmentTexture(environment_texture())
    ren.SetEnvironmentUp(0.0, 0.0, 1.0)
    ren.SetEnvironmentRight(1.0, 0.0, 0.0)
    ren.UseImageBasedLightingOn()
    # Sized for this room rather than for a photograph -- see _IRRADIANCE_PX.
    irradiance = ren.GetEnvMapIrradiance()
    irradiance.SetIrradianceSize(_IRRADIANCE_PX)
    irradiance.SetIrradianceStep(_IRRADIANCE_STEP_RAD)
    ren.GetEnvMapLookupTable().SetLUTSize(_BRDF_TABLE_PX)
    # VTK cannot project a FLOAT cube map onto spherical harmonics and says so, once per
    # render, on stderr. It falls back to the irradiance texture, which is what this wants
    # anyway -- so ask for that rather than let it warn its way there. The environment has
    # to be float: the bench lamp is brighter than white, and that is the whole point of it.
    ren.UseSphericalHarmonicsOff()


def apply_contact_shadows(ren: vtk.vtkRenderer) -> bool:
    """Darken the creases where one solid meets another. Says whether it took.

    THE THING THAT MAKES A PART SIT ON THE BOARD. Every solid here is lit as though nothing
    else were in the scene, so a DIP and the board under it were two objects at the same
    brightness meeting at a line -- which reads as a sticker, however good the material is.
    Screen-space ambient occlusion costs one pass and puts a soft shadow in every corner:
    under each part, inside each bore, along each solder fillet.

    The radius is in WORLD units, so it is millimetres here, and it is the whole setting:
    much under a pitch and the shadow hugs the outline too tightly to read, much over and
    a dense board turns into a grey wash. One hole's width is what a part actually casts
    onto a bench.

    Returns False rather than raising if the driver cannot do it: this is the one piece of
    the render that is a luxury, and a machine whose OpenGL is too old for it should get a
    board that looks slightly flatter rather than no board at all.

    THE SAME PASS CHAIN ENDS IN TONE MAPPING, because the room is brighter than a screen on
    purpose (``_ENV_SKY`` runs past 1.0 so that a smooth surface has a lamp to pick out)
    and nothing brought it back into range: a crystal can or a TO-220's tab seen from the
    side clipped to a flat white slab -- 17 861 pixels of it in a 480 x 360 close-up of an
    HC-49. An exponential curve at ``TONE_EXPOSURE`` takes that to none while moving the
    whole board's mean colour by under two levels in 255; Reinhard and the filmic curves
    were tried and darken the midtones -- the colours ``bodies.BODY_STYLES`` shares with
    the 2D view -- by 6 to 10 per cent. It rides with the occlusion because it is the same
    kind of luxury, a pass with its own framebuffer, and ``PERFBOARD_STUDIO_SIMPLE_3D``
    turns both off together.
    """
    if not rich_shading_wanted():
        return False
    try:
        occlusion = vtk.vtkSSAOPass()
        occlusion.SetDelegatePass(vtk.vtkRenderStepsPass())
        occlusion.SetRadius(CONTACT_SHADOW_MM)
        occlusion.SetBias(CONTACT_SHADOW_BIAS_MM)
        occlusion.SetKernelSize(CONTACT_SHADOW_SAMPLES)
        occlusion.BlurOn()
        tone = vtk.vtkToneMappingPass()
        tone.SetToneMappingType(vtk.vtkToneMappingPass.Exponential)
        tone.SetExposure(TONE_EXPOSURE)
        tone.SetDelegatePass(occlusion)
        ren.SetPass(tone)
    except (AttributeError, TypeError):  # pragma: no cover - driver-dependent
        return False
    return True


#: The exposure of the exponential tone curve -- see ``apply_contact_shadows``. Chosen so the
#: board's mean colour lands where it was without tone mapping (atmega328-relay: 64/76/70
#: before, 65/77/72 after), so what changes is the highlights and nothing else.
TONE_EXPOSURE = 1.18


def apply_default_lighting(ren: vtk.vtkRenderer) -> None:
    """Two lights, and they travel WITH THE CAMERA.

    They used to be nailed to world positions, one above the board and one below. That
    was already the second attempt -- with only the upper one, flipping to the solder side
    showed an almost black board -- and it was still wrong in the same way, just less
    obviously: the lower light was the deliberately dimmer FILL, so the face you turn the
    board over to inspect was the one lit by the weaker lamp, at a fixed angle that no
    longer had anything to do with where you were looking from. Solder came out a flat
    dark grey with no highlight on it, which is why a run of it read as grey plumbing
    rather than as metal, and why turning the board could take a conductor into shadow for
    no reason a viewer could see.

    A camera light is positioned relative to the viewpoint, so whichever face is towards
    you is the lit one, at a constant angle, however the board is turned -- which is also
    what somebody bent over a board with a lamp on the bench actually has. The key is
    offset up and to the left rather than dead-on: a headlight flattens everything it
    lights, and the shape of a solder fillet is the thing this view is for.
    """
    for existing in list(ren.GetLights()):
        ren.RemoveLight(existing)

    key = vtk.vtkLight()
    key.SetLightTypeToCameraLight()
    key.SetPosition(-0.55, 0.62, 0.92)  # relative to the camera, in its own frame
    key.SetFocalPoint(0.0, 0.0, 0.0)
    key.SetColor(1.0, 0.985, 0.96)
    # Dimmer than they were, and deliberately: with ``apply_environment`` there is now a
    # whole room doing the general lighting, and lamps left at their old strength on top of
    # it blow out every light-coloured part. What these two are still for is DIRECTION --
    # the shape of a solder fillet, which an environment lights evenly and therefore
    # flattens.
    key.SetIntensity(0.86)
    ren.AddLight(key)

    fill = vtk.vtkLight()
    fill.SetLightTypeToCameraLight()
    fill.SetPosition(0.72, -0.38, 0.58)
    fill.SetFocalPoint(0.0, 0.0, 0.0)
    fill.SetColor(0.88, 0.93, 1.0)
    fill.SetIntensity(0.36)
    ren.AddLight(fill)


def trackball_style() -> vtk.vtkInteractorStyleTrackballCamera:
    """Drag-to-orbit, and stop when the pointer stops.

    Set explicitly because VTK's default is ``vtkInteractorStyleSwitch``, which can start in
    joystick mode: there, holding the button keeps the camera turning at a speed set by how
    far the pointer is from centre, so a small drag sends the board spinning. That reads as a
    broken control rather than a different one, and it is not something a user would think
    to go looking for a setting to change.
    """
    return vtk.vtkInteractorStyleTrackballCamera()


# ---------------------------------------------------------------------------
# Is there anything to render into
# ---------------------------------------------------------------------------

#: The argv flag that turns a run of this application into the probe below. It is not a
#: user-facing option and is not documented as one: it exists because a frozen build has
#: no separate Python to spawn, so the only interpreter available to ask the question in
#: a *different process* is this application itself.
PROBE_FLAG = "--probe-offscreen-gl"


def probe_offscreen_gl() -> int:
    """Open an offscreen window, render one frame, and report by exit status.

    Called in the child process; ``main`` routes ``PROBE_FLAG`` here before it touches
    Qt. The parent never calls this directly, because the failure it is looking for
    cannot be caught in the process it happens in.
    """
    win = vtk.vtkRenderWindow()
    win.SetOffScreenRendering(1)
    win.SetSize(16, 16)
    win.AddRenderer(vtk.vtkRenderer())
    win.Render()
    return 0


@functools.cache
def offscreen_gl_available() -> bool:
    """Whether this machine can render offscreen at all -- asked in a child process.

    VTK DOES NOT RAISE WHEN THERE IS NO USABLE OpenGL BEHIND AN OFFSCREEN WINDOW. It
    ends the process: on Windows an access violation, elsewhere an abort. So the
    ``except Exception`` around every render in this application, and the promise it
    encodes -- that a guide with no pictures is still a complete guide -- is unreachable
    in exactly the case it was written for. A virtual machine, a remote desktop session
    or an old driver does not raise; it takes the whole application down mid-export.

    The only way to catch that is to spend the crash somewhere it costs nothing, which
    means another process, which is what this is. One spawn per run, cached: the answer
    cannot change while the application is open.

    Timeouts and OSErrors answer False. A machine slow enough to take three minutes over
    a 16x16 frame is not one to render 29 step images on either.
    """
    if getattr(sys, "frozen", False):
        # A frozen build IS the interpreter, so it probes by running itself. sys.argv[0]
        # is not usable here -- it is the launcher script under some spawn methods.
        command = [sys.executable, PROBE_FLAG]
    else:
        command = [sys.executable, "-m", "perfboard_studio.ui.main", PROBE_FLAG]
    try:
        completed = subprocess.run(command, capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired):  # pragma: no cover - machine-specific
        return False
    return completed.returncode == 0


def render_offscreen(
    doc: PerfDocument,
    lookup: FootprintLookup,
    path: str,
    width: int = 1400,
    height: int = 950,
    flipped: bool = False,
    *,
    exploded_mm: float = 0.0,
    highlight: str | None = None,
    focus_holes: Sequence[HoleCoord] | None = None,
    trace_conductor: str | None = None,
) -> dict[str, int]:
    """Headless render. This is the path the build guide's step images take.

    Pair it with ``guide.document_at_step`` and ``guide.step_focus`` and one call is one
    step card's illustration: the board as it stands at that point in the build, with the
    thing that step asks for picked out of it.
    """
    owners: dict[vtk.vtkActor, ActorOwner] = {}
    ren, stats = build_renderer(
        doc, lookup, flipped=flipped, exploded_mm=exploded_mm, highlight=highlight, owners=owners
    )
    if trace_conductor is not None:
        tinted: dict[vtk.vtkActor, tuple[tuple[float, float, float], float]] = {}
        dimmed: dict[vtk.vtkActor, tuple[tuple[float, float, float], float, float]] = {}
        show_selection(
            owners, {trace_conductor}, tinted, dim_other_conductors=True, dimmed=dimmed
        )
        for actor in build_conductor_trace_marks(doc, {trace_conductor}):
            ren.AddActor(actor)
    win = vtk.vtkRenderWindow()
    win.SetOffScreenRendering(1)
    win.AddRenderer(ren)
    win.SetSize(width, height)
    if focus_holes:
        focus_camera_on_holes(ren, doc, focus_holes, flipped=flipped)
    else:
        apply_default_camera(ren, flipped)
    win.Render()

    w2i = vtk.vtkWindowToImageFilter()
    w2i.SetInput(win)
    w2i.Update()
    writer = vtk.vtkPNGWriter()
    writer.SetFileName(path)
    writer.SetInputConnection(w2i.GetOutputPort())
    writer.Write()
    return stats


def step_is_solder_side(doc: PerfDocument, focus: str) -> bool:
    """Which face a step's work happens on, given what it is about.

    A part goes in from the component side. A connection is made on whichever face its
    conductor lies on, which for everything except a top jumper is the solder side --
    so this is the difference between illustrating a step and photographing the back of
    the board it is behind.
    """
    for conductor in doc.conductors:
        if conductor.id == focus:
            return conductor.side == "bottom"
    return False


#: JPEG quality for the step images, measured on ``dense.perf`` at 560x370 (33 steps):
#:
#:     PNG        135.6 KB/image   guide.html 6378 KB
#:     JPEG q90    61.8 KB/image
#:     JPEG q82    47.0 KB/image   guide.html 2070 KB
#:     JPEG q70    35.6 KB/image
#:
#: The guide is one self-contained file meant to open on a phone, so its size is a
#: feature and not a detail -- and these are photographs of a lit 3D scene, the exact
#: content PNG is worst at. q82 keeps the pin-1 marks and the highlight colour clean;
#: below about q70 the JPEG rings around the thin leader lines in the exploded shots.
#: JPEG rather than WebP because this has to survive PyInstaller: vtkJPEGWriter is
#: linked into VTK, while Qt's WebP writer is an image-format plugin that has to be
#: collected into the bundle, and a missing plugin fails at the user's machine.
STEP_IMAGE_JPEG_QUALITY = 82


#: The least board a step picture shows round its subject, in millimetres along each side:
#: about a dozen holes at 2.54 mm, enough to count from a neighbour -- or from the legend
#: printed along the edge -- to the hole the card names. A part on its own fills the frame
#: and says nothing about WHERE it goes.
STEP_CONTEXT_MM = 30.0

#: VTK's bounds: ``(xmin, xmax, ymin, ymax, zmin, zmax)``.
type Bounds = tuple[float, float, float, float, float, float]


def step_frame_bounds(subject: Bounds, context_mm: float = STEP_CONTEXT_MM) -> Bounds:
    """The box a step picture is framed on: its subject, widened about its own centre to at
    least ``context_mm`` along each side of the board. Height is the subject's own, so a
    tall part is not cut off at the top.

    CENTRED EVEN AT AN EDGE, where part of the picture is then past the board. That strip
    is where the edge IS, and the edge is the other landmark counting starts from. Sliding
    the picture back over the board was tried -- each corner's ray cast to the board's
    plane and the camera moved until all four landed on board -- and it pushed a screw
    terminal standing on the top edge out of its own picture: a tall part's body projects
    past the patch of board under it, which is exactly the part such a slide cannot see.
    """
    framed = list(subject)
    for axis in (0, 1):
        lo, hi = subject[2 * axis], subject[2 * axis + 1]
        centre, half = (lo + hi) / 2, max(hi - lo, context_mm) / 2
        framed[2 * axis], framed[2 * axis + 1] = centre - half, centre + half
    return (framed[0], framed[1], framed[2], framed[3], framed[4], framed[5])


def frame_step(
    ren: vtk.vtkRenderer, whole_board: vtk.vtkCamera, subject: list[vtk.vtkActor]
) -> None:
    """Point the camera at one step: from ``whole_board``'s direction, close on ``subject``.

    The DIRECTION is the face's, worked out once on the finished board, so every step on a
    face is seen from the same place; only the distance and the aim change. Nothing to
    frame on, or a subject that would need the camera further off than the whole board,
    gets the whole board -- the camera never backs out past it.
    """
    camera = ren.GetActiveCamera()
    camera.DeepCopy(whole_board)
    boxes = [actor.GetBounds() for actor in subject]
    boxes = [box for box in boxes if box[0] <= box[1]]
    if boxes:
        union: Bounds = (
            min(box[0] for box in boxes),
            max(box[1] for box in boxes),
            min(box[2] for box in boxes),
            max(box[3] for box in boxes),
            min(box[4] for box in boxes),
            max(box[5] for box in boxes),
        )
        ren.ResetCameraScreenSpace(*step_frame_bounds(union), _FRAME_FILL)
        if camera.GetDistance() >= whole_board.GetDistance():
            camera.DeepCopy(whole_board)
    ren.ResetCameraClippingRange()


def _step_jpeg(win: vtk.vtkRenderWindow) -> bytes:
    """What ``win`` shows, as one step's picture."""
    grab = vtk.vtkWindowToImageFilter()
    grab.SetInput(win)
    grab.Update()
    writer = vtk.vtkJPEGWriter()
    writer.SetQuality(STEP_IMAGE_JPEG_QUALITY)
    writer.WriteToMemoryOn()
    writer.SetInputConnection(grab.GetOutputPort())
    writer.Write()
    jpeg = numpy_support.vtk_to_numpy(writer.GetResult())  # type: ignore[no-untyped-call]
    return bytes(jpeg.tobytes())


def render_step_images(
    doc: PerfDocument,
    guide: Guide,
    lookup: FootprintLookup,
    width: int = 560,
    height: int = 370,
    progress: Callable[[int, int], bool] | None = None,
) -> dict[str, bytes]:
    """One picture per build step (PLAN.md §7.2), keyed by ``guide.step_focus``.

    JPEG bytes rather than files, because that is what ``guide_export.guide_to_html``
    takes: it base64s them into the document, so the finished guide cannot acquire a
    dependency on a folder beside it. Base64 costs a third on top, which is the other
    reason the format matters here (see ``STEP_IMAGE_JPEG_QUALITY``).

    FROM THE SIDE THE WORK IS DONE ON. Most connections are made on the solder side, and
    photographed from the component side they are behind 1.6 mm of board -- the first
    version of this produced fourteen pictures of a board with nothing happening in them.
    So there are two cameras, and a step is shot from whichever face its subject is on,
    which is also the face the builder is looking at when they do it.

    CLOSE ON THE SUBJECT, FROM ONE DIRECTION PER FACE (:func:`frame_step`). The camera
    used to be framed on the finished board and left alone, so that flipping through the
    guide would read as one board being built rather than unrelated photographs -- and on
    a 9 x 15 cm board a resistor was then a few pixels of highlight, a picture that said
    nothing a builder could act on. The direction is still the face's, worked out once on
    the finished board, which is what kept the pages reading as one board; only the
    distance and the aim follow the step, with at least ``STEP_CONTEXT_MM`` round it
    (:func:`step_frame_bounds`).

    ONE render window, re-actored per step -- which is what ``populate_renderer`` exists
    for, and is the difference between half a second and a minute -- with the two face
    cameras worked out on the finished board up front and each step aimed from one of
    them. It used to be a window
    per face, and each window is a renderer that works out the room's lighting again
    before its first frame (see ``_IRRADIANCE_PX``), and again after the other one has
    drawn. That is cheap on a GPU and was most of the cost without one: ``dense.perf``'s 33
    steps took the macOS CI runner 181 s that way and take it 85 s this way. The drift was
    a bug as well as a cost -- a component-side step after the first flip came out up to 23
    levels in 255 away from the same step drawn on its own.

    ``progress`` is told ``(done, total)`` after every picture, and returning False stops:
    the set then comes back EMPTY rather than as some of the pictures, because a guide
    illustrated up to step 30 of 83 reads as a guide whose last steps went wrong.
    It is how the window keeps somebody informed through the minute a big board takes --
    the render stays on the thread that owns the GL context, which is the only one it can
    run on, and the caller pumps its events from here.
    """
    steps = all_steps(guide)
    if not steps:
        return {}

    ren, _stats = build_renderer(doc, lookup)
    win = vtk.vtkRenderWindow()
    win.SetOffScreenRendering(1)
    win.AddRenderer(ren)
    win.SetSize(width, height)
    try:
        # The window first: the cameras are fitted to its shape (see apply_default_camera).
        cameras: dict[bool, vtk.vtkCamera] = {}
        for flipped in (False, True):
            apply_default_camera(ren, flipped)
            camera = vtk.vtkCamera()
            camera.DeepCopy(ren.GetActiveCamera())
            cameras[flipped] = camera

        images: dict[str, bytes] = {}
        bare = BareBoard()
        for index, step in enumerate(steps):
            focus = step_focus(step)
            subject: list[vtk.vtkActor] = []
            populate_renderer(
                ren,
                document_at_step(doc, guide, index),
                lookup,
                highlight=focus,
                subject_actors=subject,
                bare=bare,
            )
            frame_step(ren, cameras[step_is_solder_side(doc, focus)], subject)
            win.Render()
            images[focus] = _step_jpeg(win)
            if progress is not None and not progress(index + 1, len(steps)):
                return {}
        return images
    finally:
        ren.ReleaseGraphicsResources(win)
        win.Finalize()
