"""Every part drawn from a borrowed model is no taller than the height DRC measures.

The 3D view draws KiCad's model of a part, the STEP export writes it, and DRC measures the
footprint's ``body_height`` -- under a raised module, against a lid, in the clearance a
wire needs. So the model may not reach above that height: a part on screen that DRC
thinks is lower is a collision DRC cannot see. Most footprints already kept this; the
ones in ``MODEL_TOP_MM`` and the screw terminals did not, by up to 3.8 mm, and were raised
to their models' tops.

What has to hold, and is measured here off the pieces the 3D view builds:

* every piece of every footprint with a borrowed model, at every turn and flip, is under
  ``body_height``, with no tolerance but the float's;
* where the height was taken from the model, it is the model's top, not merely above it
  -- so a later model that stands lower shows up as a footprint that is now too tall;
* a screw terminal of any length is the 3-way model's height, because it is drawn from
  that model's slices.

The x-y extent is not this file's: a body's outline against its model is held by
``tests/test_footprints.py`` (``REAL_PACKAGES``) and the standing parts' by
``tests/test_axial_upright_meshes.py``.
"""

from __future__ import annotations

import pytest

from perfboard_studio.footprints import MODEL_TOP_MM, SCREW_TERMINAL_HEIGHT_MM, get_footprint
from perfboard_studio.ui import partmodels

from .test_axial_upright import LOOKUP, TURNS, _bus, _place

#: Generated lengths, drawn from the slices of the 3-way model (``terminal_block_models``)
#: rather than from a model of their own, beside the two the registry lists.
GENERATED_TERMINALS = ("screw-terminal-4", "screw-terminal-6", "screw-terminal-12")

MODELLED = sorted(
    {fid for fid in partmodels.known_footprints() if get_footprint(fid) is not None}
    | (set(GENERATED_TERMINALS) if partmodels.terminal_block_models() is not None else set())
)

pytestmark = pytest.mark.skipif(not MODELLED, reason="this build has no borrowed meshes")

_MARK_ON_TOP = (
    "the marking drawn on the model's top ({what}) stands {mm} mm above it, where the "
    "height is the model's; the mark wants pressing into the top, not the height raising"
)
_ID_UNDER_MODEL = (
    "the id carries the height ({said} mm) and KiCad's model of the part is {model} mm; "
    "the id is in saved files, so the height wants a field of its own, not a new id"
)

#: Footprints still above their height, by id, and why. Each is strict, so it asks to be
#: unmarked the day it is fixed. None is more than a quarter of a millimetre -- the four
#: that were (``MODEL_TOP_MM``, the terminals) are fixed -- and none is a registry id.
ABOVE_PENDING: dict[str, str] = {
    **{
        fid: _MARK_ON_TOP.format(what="the pin-1 dot", mm=0.18)
        for fid in ("jst-xh-2", "jst-xh-2-side", "jst-xh-3", "jst-xh-3-side", "jst-xh-4", "jst-xh-4-side")
    },
    "box-2x1-p3-r1-12x12x8.5": _MARK_ON_TOP.format(what="the buzzer's plus", mm=0.15),
    "box-2x1-p3-r1-12x12x9.5": _ID_UNDER_MODEL.format(said=9.5, model=9.53)
    + "; and its plus stands 0.15 mm above that",
    "box-2x5-p6-r1-19.05x12.7x8-ccw": _ID_UNDER_MODEL.format(said=8, model=8.2),
    "box-2x6-p6-r1-19x50.3x8.1-ccw": _ID_UNDER_MODEL.format(said=8.1, model=8.2),
}


def _cases() -> list[object]:
    return [
        pytest.param(fid, marks=pytest.mark.xfail(strict=True, reason=ABOVE_PENDING[fid]))
        if fid in ABOVE_PENDING
        else fid
        for fid in MODELLED
    ]


def _tops(fid: str, rotation: int = 0, mirrored: bool = False) -> tuple[float, list[float]]:
    """The footprint's ``body_height`` and every drawn piece's top, placed alone."""
    from perfboard_studio.ui import view3d

    bus = _bus()
    _place(bus, "X1", fid, 10, 8, rotation, mirrored)
    document = bus.document
    comp = document.components[0]
    footprint = LOOKUP(comp.footprint_id)
    body = view3d._world_body(LOOKUP, comp, document.board)
    assert footprint is not None and body is not None
    pieces = view3d._pieces_for(body, footprint, comp, document.board)
    assert pieces, f"{fid}: no pieces drawn"
    return footprint.body_height, [view3d._actor_for(piece).GetBounds()[5] for piece in pieces]


def test_the_heights_taken_from_models_are_ids_with_a_model() -> None:
    """A height copied from a model that the build no longer has would be a guess."""
    assert set(MODEL_TOP_MM) <= set(MODELLED)
    assert set(GENERATED_TERMINALS) <= set(MODELLED)
    assert set(ABOVE_PENDING) <= set(MODELLED)
    assert not set(ABOVE_PENDING) & set(MODEL_TOP_MM)


@pytest.mark.parametrize("fid", _cases())
@pytest.mark.parametrize(("rotation", "mirrored"), TURNS)
def test_every_piece_is_under_the_height_drc_measures(fid: str, rotation: int, mirrored: bool) -> None:
    height, tops = _tops(fid, rotation, mirrored)
    eps = 1e-6
    above = [top for top in tops if top > height + eps]
    assert not above, f"{fid} reaches {max(above):.3f} mm, DRC measures {height} mm"


@pytest.mark.parametrize("fid", sorted(MODEL_TOP_MM))
def test_a_height_taken_from_a_model_is_its_top(fid: str) -> None:
    """Rounded up to a hundredth, so within one of the drawn top."""
    height, tops = _tops(fid)
    assert height == MODEL_TOP_MM[fid]
    assert max(tops) == pytest.approx(height, abs=0.01)


@pytest.mark.parametrize("fid", ["screw-terminal-2", "screw-terminal-3", *GENERATED_TERMINALS])
def test_a_screw_terminal_of_any_length_is_the_models_height(fid: str) -> None:
    height, tops = _tops(fid)
    footprint = get_footprint(fid)
    assert footprint is not None
    assert height == SCREW_TERMINAL_HEIGHT_MM == footprint.body.dims["height"]
    assert max(tops) == pytest.approx(height, abs=0.01)
