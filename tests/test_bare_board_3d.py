"""The empty board is built once and kept (``view3d.BareBoard``), and nobody can tell."""

from __future__ import annotations

import dataclasses
import itertools
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from perfboard_studio.model import PerfDocument
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui import view3d

from .test_gl import requires_offscreen_gl

EXAMPLES = Path(__file__).parent.parent / "examples"


def _example(name: str) -> PerfDocument:
    return parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))


def test_the_kept_board_is_built_again_only_when_the_board_changes() -> None:
    """A part moved or a net renamed leaves the empty board as it was; a screw hole, a
    printed note or another solder mask does not."""
    doc = _example("nano-relay")
    kept = view3d.BareBoard()
    first = kept.actors(doc, True)
    emptied = dataclasses.replace(doc, components=(), conductors=(), nets=())
    renamed = dataclasses.replace(doc, meta=dataclasses.replace(doc.meta, name="other"))
    for same in (doc, emptied, renamed):
        assert kept.actors(same, True) is first
    changed = [
        (dataclasses.replace(doc, mounting_holes=doc.mounting_holes[1:]), True),
        (dataclasses.replace(doc, board_notes=()), True),
        (dataclasses.replace(doc, board=dataclasses.replace(doc.board, mask="blue")), True),
        (doc, False),
    ]
    assert doc.mounting_holes and doc.board_notes and doc.board.mask != "blue"
    for other, notes in changed:
        before = kept.actors(doc, True)
        assert kept.actors(other, notes) is not before


@requires_offscreen_gl
def test_a_kept_board_draws_what_a_fresh_one_draws() -> None:
    """One ``BareBoard`` through a run of edits, against the same documents drawn with
    nothing kept: pixel for pixel the same picture, from both faces, up to how a renderer
    rounds a shade (macOS's drew three of 115 200 values one step off)."""
    import numpy as np
    import vtkmodules.all as vtk
    from vtkmodules.util import numpy_support

    from perfboard_studio.footprints import footprint_lookup

    doc = _example("atmega328-relay")
    lookup = footprint_lookup()
    documents = [
        doc,
        dataclasses.replace(doc, components=doc.components[2:], conductors=doc.conductors[5:]),
        dataclasses.replace(doc, mounting_holes=doc.mounting_holes[:-1]),
        doc,
    ]

    def pictures(bare: view3d.BareBoard | None) -> list[np.ndarray]:
        ren, _stats = view3d.build_renderer(doc, lookup)
        win = vtk.vtkRenderWindow()
        win.SetOffScreenRendering(1)
        win.AddRenderer(ren)
        win.SetSize(240, 160)
        shots = []
        for index, document in enumerate(documents):
            view3d.populate_renderer(ren, document, lookup, bare=bare)
            view3d.apply_default_camera(ren, bool(index % 2))
            win.Render()
            grab = vtk.vtkWindowToImageFilter()
            grab.SetInput(win)
            grab.Update()
            scalars = grab.GetOutput().GetPointData().GetScalars()
            shots.append(numpy_support.vtk_to_numpy(scalars).astype(int))
        ren.ReleaseGraphicsResources(win)
        win.Finalize()
        return shots

    def apart(one: np.ndarray, other: np.ndarray) -> int:
        return int(np.abs(one - other).max())

    fresh = pictures(None)
    # Or the comparison below says little: one screw hole fewer is far more than a rounding.
    assert min(apart(a, b) for a, b in itertools.combinations(fresh, 2)) > 40
    kept = pictures(view3d.BareBoard())
    assert max(apart(a, b) for a, b in zip(kept, fresh, strict=True)) <= 1
