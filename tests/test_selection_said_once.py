"""One change of the selection is said once (``BoardScene._selection_said_once``)."""

from __future__ import annotations

import os
import pathlib
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui.view2d import BoardScene

EXAMPLE = pathlib.Path(__file__).resolve().parent.parent / "examples" / "relay-and-supply.perf"


@pytest.fixture
def scene():
    app = QApplication.instance() or QApplication(["perfboard-studio-tests"])
    assert app is not None
    made = BoardScene(
        parse_document_or_throw(EXAMPLE.read_text(encoding="utf-8")), footprint_lookup()
    )
    made.said = []
    made.selectionNetsChanged.connect(lambda _nets: made.said.append(made.selected_component_ids()))
    return made


def test_picking_everything_is_said_once_with_everything_picked(scene) -> None:
    scene.select_all()
    assert scene.said == [tuple(c.id for c in scene.document.components)]
    scene.select_all()
    assert len(scene.said) == 1, "nothing changed"


def test_a_rebuild_puts_the_selection_back_in_one_go(scene) -> None:
    scene.select_all()
    scene.said.clear()
    scene.set_document(replace(scene.document))
    assert scene.said == [tuple(c.id for c in scene.document.components)]


def test_a_rebuild_with_nothing_picked_says_nothing(scene) -> None:
    scene.set_document(scene.document)
    assert scene.said == []


def test_a_picked_part_that_is_gone_after_the_rebuild_is_said_to_be_gone(scene) -> None:
    gone = scene.document.components[0]
    scene.select_components([gone.id])
    scene.said.clear()
    scene.set_document(replace(scene.document, components=scene.document.components[1:]))
    assert scene.said == [()]


def test_copper_picked_together_is_said_once_with_its_handles_right(scene) -> None:
    ids = [c.id for c in scene.document.conductors[:3]]
    scene.select_conductors(ids)
    assert scene.said == [()] and set(scene.selected_conductor_ids()) == set(ids)
    assert not scene._handles, "handles are for one conductor"
    scene.select_conductors(ids[:1])
    assert scene._handles


def test_a_pick_inside_a_pick_is_the_outer_ones_to_say(scene) -> None:
    first, second = (c.id for c in scene.document.components[:2])
    with scene._selection_said_once():
        scene.select_components([first])
        scene.select_components([second])
        assert scene.said == []
    assert scene.said == [(second,)]


def test_a_rebuild_that_fails_does_not_leave_the_scene_silent(scene, monkeypatch) -> None:
    def broken() -> None:
        raise ValueError("no")

    with monkeypatch.context() as patch, pytest.raises(ValueError, match="no"):
        patch.setattr(scene, "_rebuild", broken)
        scene.set_document(scene.document)
    scene.select_components([scene.document.components[0].id])
    assert len(scene.said) == 1
