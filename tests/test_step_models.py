"""Each part's own model in the STEP file (``ui/step_models``): closed solids, where the 3D
view draws the part, over its own holes, and the same file every time."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

vtk = pytest.importorskip("vtk")

from perfboard_studio import persist  # noqa: E402
from perfboard_studio.footprints import footprint_lookup  # noqa: E402
from perfboard_studio.geometry import (  # noqa: E402
    all_pin_holes,
    board_outline_mm,
    hole_to_mm,
)
from perfboard_studio.model import HoleCoord, PerfDocument  # noqa: E402
from perfboard_studio.step_export import (  # noqa: E402
    Mesh,
    board_model,
    document_to_step,
)
from perfboard_studio.ui.step_models import (  # noqa: E402
    BOX_TOLERANCE_MM,
    _actor_mesh,
    is_closed,
    part_models,
)
from perfboard_studio.ui.view3d import build_component  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
STAMP = "2026-10-06T12:00:00"
#: A terminal block, a TO-92, LEDs, a diode, a relay, a Nano: the parts whose models are
#: the most actors, and the most open ones.
BOARDS = ("nano-relay", "lm317-supply")


def _example(name: str) -> PerfDocument:
    return persist.parse_document_or_throw(
        (ROOT / "examples" / f"{name}.perf").read_text(encoding="utf-8")
    )


def _arrays(mesh: Mesh) -> tuple[np.ndarray, np.ndarray]:
    return np.array(mesh.points), np.array(mesh.triangles, dtype=np.int64)


def _bounds(solids: tuple) -> tuple[np.ndarray, np.ndarray]:
    points = np.vstack([np.array(s.shape.points) for s in solids])
    return points.min(0), points.max(0)


@pytest.fixture(scope="module", params=BOARDS)
def board(request: pytest.FixtureRequest) -> tuple[PerfDocument, dict]:
    doc = _example(request.param)
    return doc, part_models(doc, footprint_lookup())


def test_every_drawn_part_has_a_model(board) -> None:
    doc, models = board
    lookup = footprint_lookup()
    drawn = {c.id for c in doc.components if lookup(c.footprint_id) is not None}
    assert set(models) == drawn


def test_every_model_is_closed_and_faces_out(board) -> None:
    """Closed and wound the same way all round is what a CAD program reads as a solid and
    not a surface; a positive volume is that way being outward."""
    _doc, models = board
    for comp_id, solids in models.items():
        assert solids, comp_id
        for solid in solids:
            assert isinstance(solid.shape, Mesh)
            pts, tris = _arrays(solid.shape)
            assert is_closed(tris), comp_id
            a, b, c = pts[tris[:, 0]], pts[tris[:, 1]], pts[tris[:, 2]]
            assert np.einsum("ij,ij->i", a, np.cross(b, c)).sum() > 0, comp_id


def test_a_model_is_where_the_view_draws_the_part(board) -> None:
    """The model's box is the view's to within what thinning may move it, put in the file's
    frame by the board's own geometry: the first hole from the board's corner, y running
    the other way, the solder side on z = 0."""
    doc, models = board
    lookup = footprint_lookup()
    outline = board_outline_mm(doc.board)
    first = hole_to_mm(HoleCoord(0, 0), doc.board)
    for comp in doc.components:
        if comp.id not in models:
            continue
        boxes = [
            actor.GetBounds()
            for actor in build_component(lookup, comp, doc.board)
            if _actor_mesh(actor) is not None
        ]
        low = np.array([min(b[0] for b in boxes), min(b[2] for b in boxes), min(b[4] for b in boxes)])
        high = np.array([max(b[1] for b in boxes), max(b[3] for b in boxes), max(b[5] for b in boxes)])
        shift = np.array([first.x - outline.x, outline.y + outline.height - first.y, doc.board.thickness])
        got_low, got_high = _bounds(models[comp.id])
        assert np.abs(got_low - (low + shift)).max() <= BOX_TOLERANCE_MM + 1e-6, comp.ref
        assert np.abs(got_high - (high + shift)).max() <= BOX_TOLERANCE_MM + 1e-6, comp.ref


def test_a_model_stands_over_its_own_holes(board) -> None:
    """Measured against the envelope the engine places by itself: every hole of the part is
    under its model, so the two frames agree about where the part is."""
    doc, models = board
    lookup = footprint_lookup()
    outline = board_outline_mm(doc.board)
    for comp in doc.components:
        footprint = lookup(comp.footprint_id)
        if footprint is None or comp.id not in models:
            continue
        low, high = _bounds(models[comp.id])
        for _pin, hole in all_pin_holes(comp, footprint):
            centre = hole_to_mm(hole, doc.board)
            x, y = centre.x - outline.x, outline.y + outline.height - centre.y
            assert low[0] - 1e-6 <= x <= high[0] + 1e-6, (comp.ref, hole)
            assert low[1] - 1e-6 <= y <= high[1] + 1e-6, (comp.ref, hole)


def test_a_modelled_part_takes_the_place_of_its_envelope_and_leads() -> None:
    doc = _example("nano-relay")
    lookup = footprint_lookup()
    models = part_models(doc, lookup)
    plain = {p.name: p for p in board_model(doc, lookup)}
    modelled = {p.name: p for p in board_model(doc, lookup, models=models)}
    assert list(plain) == list(modelled)
    for comp in doc.components:
        name = comp.ref or comp.id
        if comp.id in models:
            assert modelled[name].solids == models[comp.id]
        else:
            assert modelled[name] == plain[name]
    assert modelled["Board"] == plain["Board"]


def _cube(at: tuple[float, float, float]) -> tuple[np.ndarray, np.ndarray]:
    pts = np.array([[x, y, z] for x in (0.0, 1.0) for y in (0.0, 1.0) for z in (0.0, 1.0)])
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))])
    return pts + np.array(at), tris


@pytest.mark.parametrize(
    "offset", [(1.0, 1.0, 1.0), (1.0, 1.0, 0.0)], ids=["at-a-corner", "along-an-edge"]
)
def test_shells_that_only_touch_are_separate_solids(offset) -> None:
    """A chip package's two blocks touched at a corner and went out as one shell, which a
    CAD program split into two solids of its own. Each closed shell is its own solid."""
    from perfboard_studio.ui import step_models

    (pa, ta), (pb, tb) = _cube((0.0, 0.0, 0.0)), _cube(offset)
    pts, tris = np.r_[pa, pb], np.r_[ta, tb + len(pa)]

    solids = step_models._solids(pts, tris, [(0.5, 0.5, 0.5)] * len(tris))

    assert len(solids) == 2
    for solid in solids:
        mesh = solid.shape
        assert len(mesh.triangles) == 12
        assert is_closed(np.array(mesh.triangles))


def test_a_hull_that_falls_short_of_its_points_is_written_as_their_box(monkeypatch) -> None:
    """VTK's Delaunay once closed a terminal block's open body round part of it, 2.9 mm
    short: sound, and smaller than the part. Whatever the hull, the solid is never smaller
    than what was drawn."""
    from perfboard_studio.ui import step_models

    cube = np.array(
        [[x, y, z] for x in (0.0, 2.0) for y in (0.0, 3.0) for z in (0.0, 4.0)]
    )
    # A sound tetrahedron in one corner, the way a short hull comes back.
    corner = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
    short = (corner, np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]))
    monkeypatch.setattr(step_models, "_delaunay_hull", lambda pts: short)

    pts, tris = step_models._hull(cube)

    assert is_closed(tris)
    assert pts.min(0).tolist() == [0.0, 0.0, 0.0]
    assert pts.max(0).tolist() == [2.0, 3.0, 4.0]


def _entities(text: str) -> dict[int, str]:
    data = text.split("DATA;\n", 1)[1].split("ENDSEC;", 1)[0]
    return {
        int(m[1]): m[2]
        for line in data.splitlines()
        for m in [re.fullmatch(r"#(\d+)=(.*);", line)]
        if m
    }


def _refs(entity: str) -> list[int]:
    return [int(n) for n in re.findall(r"#(\d+)", entity)]


def test_a_model_is_written_as_a_closed_faceted_solid() -> None:
    """Every faceted shell's triangles run each of their edges once each way, and a faceted
    solid sits in a faceted representation and nowhere else -- AP214 keeps the two kinds of
    B-rep apart, and a reader is entitled to refuse a file that mixes them."""
    doc = _example("nano-relay")
    lookup = footprint_lookup()
    entities = _entities(
        document_to_step(doc, lookup, timestamp=STAMP, models=part_models(doc, lookup))
    )
    kind = {n: e.split("(", 1)[0] for n, e in entities.items()}
    breps = [n for n, k in kind.items() if k == "FACETED_BREP"]
    assert breps
    for brep in breps:
        [shell] = _refs(entities[brep])
        directed: Counter[tuple[int, int]] = Counter()
        for face in _refs(entities[shell]):
            assert kind[face] == "FACE_SURFACE"
            bound = _refs(entities[face])[0]
            loop = _refs(entities[bound])[0]
            corners = _refs(entities[loop])
            assert len(corners) == 3
            for a, b in zip(corners, corners[1:] + corners[:1], strict=True):
                directed[(a, b)] += 1
        assert all(n == 1 and directed[(b, a)] == 1 for (a, b), n in directed.items())
    for n, k in kind.items():
        if k.endswith("SHAPE_REPRESENTATION") and k != "SHAPE_REPRESENTATION":
            inside = {kind[r] for r in _refs(entities[n])}
            if k == "FACETED_BREP_SHAPE_REPRESENTATION":
                assert "MANIFOLD_SOLID_BREP" not in inside
            else:
                assert "FACETED_BREP" not in inside


def test_the_same_board_is_the_same_file_with_its_models() -> None:
    doc = _example("lm317-supply")
    lookup = footprint_lookup()
    once = document_to_step(doc, lookup, timestamp=STAMP, models=part_models(doc, lookup))
    again = document_to_step(doc, lookup, timestamp=STAMP, models=part_models(doc, lookup))
    assert once == again


def test_opencascade_reads_every_model_as_a_valid_solid(tmp_path: Path) -> None:
    """Skipped unless ``cadquery-ocp`` is installed, as for the envelopes."""
    pytest.importorskip("OCP")
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    doc = _example("nano-relay")
    lookup = footprint_lookup()
    models = part_models(doc, lookup)
    target = tmp_path / "board.step"
    target.write_text(
        document_to_step(doc, lookup, timestamp=STAMP, models=models), "ascii"
    )
    reader = STEPControl_Reader()
    assert reader.ReadFile(str(target)) == IFSelect_RetDone
    reader.TransferRoots()
    shape = reader.OneShape()
    assert BRepCheck_Analyzer(shape).IsValid()
    solids = 0
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(explorer.Current(), props)
        assert props.Mass() > 0
        solids += 1
        explorer.Next()
    shells = 0
    explorer = TopExp_Explorer(shape, TopAbs_SHELL)
    while explorer.More():
        shells += 1
        explorer.Next()
    # A shell is a solid's: none was read as a loose surface.
    assert solids == shells > len(models)
