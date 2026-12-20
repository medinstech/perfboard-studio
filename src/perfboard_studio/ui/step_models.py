"""Each part's own 3D model as the closed solids a STEP file carries (``step_export``).

**WHY THIS IS NOT JUST THE VIEW'S MESHES.** The 3D view draws a part as a dozen actors,
one per colour -- a terminal block's body, its screws, its clamps -- and none of them is
closed on its own: the body is open where a screw sits in it. A mesh that is not closed
imports into a mechanical CAD program as a SURFACE, and an enclosure check works on solids:
a terminal block written as its actors stood 15 mm tall in Inventor's picture and 0 mm in
its interference check. So the actors of one part are welded into one mesh, split into the
pieces that touch, and every piece is written as a solid:

* **A piece that closes** -- nearly every one, once its colours are welded back together --
  is written as drawn, thinned (``vtkQuadricDecimation``) when it is heavier than
  ``DECIMATE_ABOVE`` triangles, and only if the thinned piece is still closed and its box
  within ``BOX_TOLERANCE_MM`` of the drawn one. A board of a dozen parts is a few
  megabytes then rather than thirteen, and takes seconds rather than tens to import.
* **A piece that does not** -- a model with a hole in it, two boxes sharing an edge -- is
  written as its convex hull, and a flat one (a printed marking) as a box
  ``THIN_BOX_MM`` thick, as is a piece whose hull comes back short of its own box: never
  smaller than drawn, which is the side a clearance check has to err on.

A part the view has no meshes for is left out of the map, and the engine writes its
envelope. Everything here is in the file's frame (``step_export.board_model``): the view
draws with the first hole at the origin and y up the screen, the file with the board's
corner at the origin and the solder side on z = 0.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from vtkmodules import (
    vtkCommonCore,
    vtkCommonDataModel,
    vtkCommonTransforms,
    vtkFiltersCore,
    vtkFiltersGeneral,
    vtkFiltersGeometry,
    vtkRenderingCore,
)
from vtkmodules.util import numpy_support

from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.geometry import board_outline_mm, hole_to_mm
from perfboard_studio.model import Board, HoleCoord, PerfDocument
from perfboard_studio.step_export import Mesh, Rgb, Solid, Vec

from .view3d import build_component

#: How close two vertices of one part are welded, in millimetres: far under anything a
#: model draws, far over the rounding a transform leaves where two actors meet.
WELD_MM = 1e-4
#: Twice the area, in square millimetres, under which a triangle is a sliver whose plane a
#: reading program cannot be sure of. A piece with one is not written as drawn.
MIN_CROSS_MM2 = 1e-10
#: A closed piece heavier than this many triangles is thinned.
DECIMATE_ABOVE = 400
#: How far a thinned piece's box may move from the drawn one before it is kept as drawn.
BOX_TOLERANCE_MM = 0.05
#: A piece thinner than this is flat, and is written as a box rather than a hull.
FLAT_MM = 0.02
#: How thick a flat piece's box is.
THIN_BOX_MM = 0.05

type _Tri = tuple[int, int, int]


def part_models(doc: PerfDocument, lookup: FootprintLookup) -> dict[str, tuple[Solid, ...]]:
    """Every part the 3D view draws, by component id, as solids in the file's frame."""
    to_file = _to_file_frame(doc.board)
    models: dict[str, tuple[Solid, ...]] = {}
    for comp in doc.components:
        if lookup(comp.footprint_id) is None:
            continue
        points: list[np.ndarray] = []
        triangles: list[np.ndarray] = []
        colours: list[Rgb] = []
        count = 0
        for actor in build_component(lookup, comp, doc.board):
            drawn = _actor_mesh(actor)
            if drawn is None:
                continue
            pts, tris = drawn
            points.append(to_file(pts))
            triangles.append(tris + count)
            colours.extend([_srgb(actor.GetProperty())] * len(tris))
            count += len(pts)
        if not triangles:
            continue
        models[comp.id] = _solids(np.vstack(points), np.vstack(triangles), colours)
    return models


def _to_file_frame(board: Board) -> Callable[[np.ndarray], np.ndarray]:
    outline = board_outline_mm(board)
    first = hole_to_mm(HoleCoord(0, 0), board)
    # The view's y runs up from the first hole and the file's up from the board's far edge:
    # two reflections of y, so a translation, and the winding is kept.
    shift = np.array(
        [first.x - outline.x, outline.y + outline.height - first.y, board.thickness]
    )
    return lambda pts: pts + shift


def _srgb(prop: Any) -> Rgb:
    """The actor's colour as sRGB. A physically shaded actor holds albedo (``view3d._finish``
    converted it), which read as sRGB is every part darker and redder than it is."""
    rgb = tuple(float(channel) for channel in prop.GetColor())
    if prop.GetInterpolation() != vtkRenderingCore.VTK_PBR:
        return (rgb[0], rgb[1], rgb[2])
    out = [
        12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055 for c in rgb
    ]
    return (out[0], out[1], out[2])


def _actor_mesh(actor: Any) -> tuple[np.ndarray, np.ndarray] | None:
    """The actor's triangles where the view draws them, wound to face out."""
    mapper = actor.GetMapper()
    if isinstance(mapper, vtkRenderingCore.vtkGlyph3DMapper):
        glyphs = vtkFiltersCore.vtkGlyph3D()
        glyphs.SetInputData(mapper.GetInput())
        glyphs.SetSourceConnection(mapper.GetInputConnection(1, 0))
        glyphs.ScalingOff()
        glyphs.OrientOff()
        glyphs.Update()
        data = glyphs.GetOutput()
    else:
        mapper.Update()
        data = mapper.GetInput()
    matrix = actor.GetMatrix()
    transform = vtkCommonTransforms.vtkTransform()
    transform.SetMatrix(matrix)
    moved = vtkFiltersGeneral.vtkTransformFilter()
    moved.SetTransform(transform)
    moved.SetInputData(data)
    triangulated = vtkFiltersCore.vtkTriangleFilter()
    triangulated.SetInputConnection(moved.GetOutputPort())
    triangulated.PassLinesOff()
    triangulated.PassVertsOff()
    triangulated.Update()
    mesh = triangulated.GetOutput()
    if mesh.GetNumberOfPolys() == 0:
        return None
    pts = _array(mesh.GetPoints().GetData()).astype(float)
    tris = (
        _array(mesh.GetPolys().GetConnectivityArray())
        .reshape(-1, 3)
        .astype(np.int64)
    )
    linear = np.array([[matrix.GetElement(i, j) for j in range(3)] for i in range(3)])
    if np.linalg.det(linear) < 0:
        # A reflection turns the triangles inside out; turning them back is a reflection too.
        tris = tris[:, [0, 2, 1]]
    return pts, tris


def _solids(points: np.ndarray, triangles: np.ndarray, colours: Sequence[Rgb]) -> tuple[Solid, ...]:
    pts, tris, kept = _weld(points, triangles)
    colour_of = [colours[i] for i in kept]
    solids: list[Solid] = []
    for piece in _pieces(tris):
        rgb = Counter(colour_of[i] for i in piece).most_common(1)[0][0]
        used, local = np.unique(tris[piece], return_inverse=True)
        p, t = pts[used], local.reshape(-1, 3)
        if _sound(p, t):
            p, t = _thinned(p, t)
        else:
            p, t = _hull(p)
        if _signed_volume(p, t) < 0:
            t = t[:, [0, 2, 1]]
        solids.append(Solid(_mesh(p, t), rgb))
    return tuple(solids)


def _weld(points: np.ndarray, triangles: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One vertex where the actors meet, and the triangles that are still triangles:
    the welded points, the welded triangles and which of the given triangles they are."""
    cells = np.round(points / WELD_MM).astype(np.int64)
    _, first, index = np.unique(cells, axis=0, return_index=True, return_inverse=True)
    welded = index.reshape(-1)[triangles]
    kept = np.flatnonzero(
        (welded[:, 0] != welded[:, 1])
        & (welded[:, 1] != welded[:, 2])
        & (welded[:, 0] != welded[:, 2])
    )
    return points[first], welded[kept], kept


def _pieces(triangles: np.ndarray) -> list[np.ndarray]:
    """The triangles in sets joined across edges, in the order they first appear.

    Two triangles are of one piece when they are the only two on an edge. Shells that
    meet only at a vertex, or along an edge four triangles share, are separate pieces:
    written as one, a CAD program reads one shell and splits it into two solids, which is
    what a chip package's two touching blocks did.
    """
    parent = list(range(len(triangles)))

    def root(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    faces: dict[tuple[int, int], list[int]] = {}
    for i, (a, b, c) in enumerate(triangles.tolist()):
        for u, v in ((a, b), (b, c), (c, a)):
            faces.setdefault((min(u, v), max(u, v)), []).append(i)
    for pair in faces.values():
        if len(pair) == 2:
            parent[root(pair[1])] = root(pair[0])
    groups: dict[int, list[int]] = {}
    for i in range(len(triangles)):
        groups.setdefault(root(i), []).append(i)
    return [np.array(group) for group in groups.values()]


def is_closed(triangles: np.ndarray) -> bool:
    """Whether every edge is two triangles' and the two run it opposite ways: a closed,
    consistently wound shell, which is the one thing a CAD program reads as a solid."""
    directed = Counter(
        (u, v)
        for a, b, c in triangles.tolist()
        for u, v in ((a, b), (b, c), (c, a))
    )
    return all(n == 1 and directed.get((v, u)) == 1 for (u, v), n in directed.items())


def _sound(pts: np.ndarray, tris: np.ndarray) -> bool:
    """Closed, and no triangle so thin that the plane it lies in is a guess."""
    cross = np.cross(pts[tris[:, 1]] - pts[tris[:, 0]], pts[tris[:, 2]] - pts[tris[:, 0]])
    return bool(np.all(np.linalg.norm(cross, axis=1) > MIN_CROSS_MM2)) and is_closed(tris)


def _signed_volume(pts: np.ndarray, tris: np.ndarray) -> float:
    a, b, c = pts[tris[:, 0]], pts[tris[:, 1]], pts[tris[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def _array(data: Any) -> np.ndarray:
    """A VTK array as numpy, sharing its memory."""
    return numpy_support.vtk_to_numpy(data)  # type: ignore[no-untyped-call,no-any-return]


def _poly_data(pts: np.ndarray, tris: np.ndarray) -> Any:
    points = vtkCommonCore.vtkPoints()
    points.SetData(numpy_support.numpy_to_vtk(np.ascontiguousarray(pts), deep=1))  # type: ignore[no-untyped-call]
    cells = vtkCommonDataModel.vtkCellArray()
    offsets = np.arange(0, 3 * len(tris) + 1, 3, dtype=np.int64)
    cells.SetData(
        numpy_support.numpy_to_vtk(offsets, deep=1),  # type: ignore[no-untyped-call]
        numpy_support.numpy_to_vtk(np.ascontiguousarray(tris.reshape(-1)), deep=1),  # type: ignore[no-untyped-call]
    )
    poly = vtkCommonDataModel.vtkPolyData()
    poly.SetPoints(points)
    poly.SetPolys(cells)
    return poly


def _thinned(pts: np.ndarray, tris: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    if len(tris) <= DECIMATE_ABOVE:
        return pts, tris
    thin = vtkFiltersCore.vtkQuadricDecimation()
    thin.SetInputData(_poly_data(pts, tris))
    thin.SetTargetReduction(1.0 - DECIMATE_ABOVE / len(tris))
    thin.VolumePreservationOn()
    thin.Update()
    out = thin.GetOutput()
    if out.GetNumberOfPolys() == 0:
        return pts, tris
    p = _array(out.GetPoints().GetData()).astype(float)
    t = _array(out.GetPolys().GetConnectivityArray()).reshape(-1, 3)
    t = t.astype(np.int64)
    moved = np.max(np.abs(np.r_[p.min(0) - pts.min(0), p.max(0) - pts.max(0)]))
    if moved > BOX_TOLERANCE_MM or not _sound(p, t):
        return pts, tris
    return p, t


def _hull(pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    low, high = pts.min(0), pts.max(0)
    if np.min(high - low) >= FLAT_MM:
        hull = _delaunay_hull(pts)
        if hull is not None:
            p, t = hull
            # Delaunay on points that are nearly coplanar or nearly coincident can close a
            # shell round only some of them: sound, and smaller than the part (a terminal
            # block's body came back 2.9 mm short). A hull that does not reach the points'
            # own box is not the hull, and the box is.
            short = np.max(np.abs(np.r_[p.min(0) - low, p.max(0) - high]))
            if short <= BOX_TOLERANCE_MM and _sound(p, t):
                return p, t
    return _box(low, np.maximum(high, low + THIN_BOX_MM))


def _delaunay_hull(pts: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """The outer surface of VTK's tetrahedralisation of the points, or None for none."""
    hull = vtkFiltersCore.vtkDelaunay3D()
    hull.SetInputData(_poly_data(pts, np.zeros((0, 3), dtype=np.int64)))
    surface = vtkFiltersGeometry.vtkDataSetSurfaceFilter()
    surface.SetInputConnection(hull.GetOutputPort())
    surface.Update()
    out = surface.GetOutput()
    if out.GetNumberOfPolys() < 4:
        return None
    p = _array(out.GetPoints().GetData()).astype(float)
    t = _array(out.GetPolys().GetConnectivityArray())
    return p, t.reshape(-1, 3).astype(np.int64)


def _box(low: np.ndarray, high: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    (x0, y0, z0), (x1, y1, z1) = low.tolist(), high.tolist()
    pts = np.array(
        [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
         [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]]
    )
    tris = np.array(
        [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
         [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]]
    )
    return pts, tris


def _mesh(pts: np.ndarray, tris: np.ndarray) -> Mesh:
    used, local = np.unique(tris, return_inverse=True)
    points: tuple[Vec, ...] = tuple(
        (float(x), float(y), float(z)) for x, y, z in pts[used].tolist()
    )
    triangles = tuple((int(a), int(b), int(c)) for a, b, c in local.reshape(-1, 3).tolist())
    return Mesh(points, triangles)


__all__ = ["is_closed", "part_models"]
