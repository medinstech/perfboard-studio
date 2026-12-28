"""The case a build goes in: what fits where, the holes' layout and the page to drill through."""

from __future__ import annotations

import dataclasses
import re

import pytest

from perfboard_studio import enclosure as enc
from perfboard_studio import persist
from perfboard_studio.boardbus import BoardBus
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    AddPartPayload,
    SetEnclosurePayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.enclosure_export import drill_template_svg, folded_out
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import CaseSize, DocumentMeta, Enclosure, PanelHole, PerfDocument
from perfboard_studio.system import board_document, circuit_parts, merge_board

LOOKUP = footprint_lookup()

PEDAL: tuple[tuple[str, str, str, str | None, tuple[str, ...]], ...] = (
    ("J1", "9V DC IN", "wire-2", "jack", ()),
    ("J2", "Jack 6.35 mm IN", "wire-2", None, ("T", "S")),
    ("J3", "Jack 6.35 mm OUT", "wire-2", None, ("T", "S")),
    ("RV1", "A100K", "wire-3", "potentiometer", ("CW", "W", "CCW")),
    ("RV2", "C500K", "wire-3", "potentiometer", ("CW", "W", "CCW")),
    ("SW1", "3PDT", "wire-9", "switch", ()),
    ("D1", "Red LED", "led-5mm", "led", ()),
)


def _bus(kind: type[CommandBus] = CommandBus) -> CommandBus:
    doc = create_empty_document(DocumentMeta(name="Pedal", created="", modified=""))
    bus = kind(doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc)))
    for ref, value, footprint, symbol, names in PEDAL:
        assert bus.dispatch(
            "part.add",
            AddPartPayload(
                ref=ref, value=value, footprint_id=footprint, symbol=symbol,  # type: ignore[arg-type]
                pin_names=tuple((str(i), name) for i, name in enumerate(names, 1)),
            ),
        ).ok
    return bus


def _id(doc: PerfDocument, ref: str) -> str:
    return next(part.id for part in circuit_parts(doc) if part.ref == ref)


def _kinds(doc: PerfDocument, enclosure: Enclosure) -> set[str]:
    return {problem.kind for problem in enc.fit(doc, LOOKUP, enclosure).problems}


def test_a_pedals_parts_are_known_by_what_they_are() -> None:
    doc = _bus().document
    assert {one.part.ref: one.kind for one in enc.panel_parts(doc, LOOKUP)} == {
        "D1": "led", "J1": "dc-jack", "J2": "jack-6m35", "J3": "jack-6m35",
        "RV1": "pot", "RV2": "pot", "SW1": "footswitch",
    }


@pytest.mark.parametrize("case", enc.CASES, ids=lambda case: case.id)
def test_the_layout_of_a_pedal_has_nothing_wrong_with_it(case: enc.Case) -> None:
    """In every listed case but the smallest, which is too narrow for two jacks and a
    footswitch, each part has its hole and nothing wants another's room."""
    doc = _bus().document
    laid = enc.arrange(doc, LOOKUP, case.id)
    assert laid.case == case.id and laid.turned == case.wide
    assert _kinds(doc, laid) == set()
    if case.id != "1590a":
        assert len(laid.holes) == len(PEDAL)
        sides = {hole.part: hole.side for hole in laid.holes}
        assert sides[_id(doc, "J1")] == "top"
        assert (sides[_id(doc, "J2")], sides[_id(doc, "J3")]) == ("right", "left")


def test_the_smallest_case_that_takes_everything_is_chosen() -> None:
    doc = _bus().document
    volume = {case.id: case.length * case.width * case.depth for case in enc.CASES}
    chosen = enc.arrange(doc, LOOKUP)
    for case in enc.CASES:
        if volume[case.id] < volume[chosen.case]:
            assert len(enc.arrange(doc, LOOKUP, case.id).holes) < len(PEDAL)


def test_the_same_circuit_gets_the_same_holes() -> None:
    assert enc.arrange(_bus().document, LOOKUP) == enc.arrange(_bus().document, LOOKUP)


def test_what_is_wrong_is_said_about_the_right_hole() -> None:
    doc = _bus().document
    knob, foot = _id(doc, "RV1"), _id(doc, "SW1")

    def wrong(*holes: PanelHole) -> list[tuple[str, tuple[int, ...]]]:
        found = enc.fit(doc, LOOKUP, Enclosure("1590n1", holes=holes)).problems
        return [(problem.kind, problem.holes) for problem in found]

    fine = PanelHole("face", 0.0, -20.0, 7.5, knob)
    assert wrong(fine) == []
    assert wrong(dataclasses.replace(fine, x=31.0)) == [("edge", (0,))]
    assert wrong(dataclasses.replace(fine, x=23.0)) == [("wall", (0,))]
    assert wrong(fine, PanelHole("face", 0.0, -5.0, 12.5, foot)) == [("room", (0, 1))]
    # Turned about, its lugs are out of the footswitch's way.
    assert wrong(dataclasses.replace(fine, turn=2), PanelHole("face", 0.0, -2.0, 12.5, foot)) == []
    assert wrong(fine, PanelHole("face", 6.0, -20.0, 5.0)) == [("holes", (0, 1))]
    assert wrong(PanelHole("right", 0.0, 28.0, 9.2, _id(doc, "J2"), turn=2)) == [("lid", (0,))]
    assert wrong(PanelHole("face", 0.0, 0.0, 7.5, "nobody")) == [("gone", (0,))]
    assert [p.kind for p in enc.fit(doc, LOOKUP, Enclosure("9999")).problems] == ["case"]


def test_parts_on_two_sides_are_kept_apart_inside() -> None:
    """A jack reaches in behind the face, so a footswitch over it is in its way though their
    holes are on different sides."""
    doc = _bus().document
    jack = PanelHole("right", 0.0, 12.0, 9.2, _id(doc, "J2"))
    assert _kinds(doc, Enclosure("1590n1", holes=(jack, PanelHole("face", 12.0, 0.0, 12.5, _id(doc, "SW1"))))) == {"room"}
    assert _kinds(doc, Enclosure("1590n1", holes=(jack, PanelHole("face", -12.0, 0.0, 12.5, _id(doc, "SW1"))))) == set()


def test_a_body_turns_the_way_it_is_seen_on_the_page() -> None:
    """The room inside and the outline on the template are one body: folded out, the two
    cover the same stretch of every side."""
    case = next(case for case in enc.CASES if case.id == "1590n1")
    shape = enc.PanelShape(7.0, (-1.0, -2.0, 3.0, 5.0), 9.0, "")
    across, down = enc.face_size(case, False)
    for side in enc.SIDES:
        for turn in range(4):
            hole = PanelHole(side, 4.0, 15.0, 7.0, "x", turn)
            room = enc.room_of(hole, shape, case, False)
            left, top, right, bottom = enc.turned_body(shape, turn)
            u, v = folded_out(side, hole.x, hole.y, across, down)
            if side == "face":
                corners = [(room.x0, room.y0), (room.x1, room.y1)]
            else:
                along = (room.x0, room.x1) if side in ("top", "bottom") else (room.y0, room.y1)
                corners = [(along[0], room.z0 + case.face), (along[1], room.z1 + case.face)]
            flat = [folded_out(side, *corner, across, down) for corner in corners]
            assert min(x for x, _ in flat) == pytest.approx(u + left)
            assert max(x for x, _ in flat) == pytest.approx(u + right)
            assert min(y for _, y in flat) == pytest.approx(v + top)
            assert max(y for _, y in flat) == pytest.approx(v + bottom)


def test_boards_go_beside_what_is_in_the_way() -> None:
    case = next(case for case in enc.CASES if case.id == "1590n1")
    board = enc.BoardRoom("main", 60.0, 40.0, 15.0)
    assert enc.place_boards([board], case, False, []) is not None
    low = enc.Room(-10.0, -10.0, 0.0, 10.0, 10.0, 20.0)
    assert enc.place_boards([board], case, False, [low]) is not None
    deep = dataclasses.replace(low, z1=30.0)
    beside = enc.place_boards([board], case, False, [deep])
    assert beside is not None and not beside["main"].meets(deep)
    assert enc.place_boards([dataclasses.replace(board, height=36.0)], case, False, []) is None
    assert enc.place_boards([dataclasses.replace(board, across=130.0)], case, False, []) is None
    second = enc.BoardRoom("b2", 55.0, 55.0, 15.0)
    both = enc.place_boards([board, second], case, False, [])
    assert both is not None and not both["main"].meets(both["b2"])
    assert enc.place_boards([board, second, dataclasses.replace(second, id="b3")], case, False, []) is None


def test_the_case_is_a_command_and_survives_the_file() -> None:
    bus = _bus()
    before = persist.serialize_document(bus.document)
    assert "enclosure" not in before
    laid = enc.arrange(bus.document, LOOKUP)
    own = Enclosure("custom", turned=True, size=CaseSize(120.0, 80.0, 40.0, 2.5),
                    holes=(PanelHole("left", 3.5, 12.0, 4.0, label="Vent"),))
    for case in (laid, own):
        assert bus.dispatch("enclosure.set", SetEnclosurePayload(case)).ok
        text = persist.serialize_document(bus.document)
        again = persist.parse_document_or_throw(text)
        assert again.enclosure == case and persist.serialize_document(again) == text
    assert bus.dispatch("enclosure.set", SetEnclosurePayload(None)).ok
    assert persist.serialize_document(bus.document) == before


@pytest.mark.parametrize("bad", [
    Enclosure("1590b", holes=(PanelHole("face", 0.0, 0.0, 0.0),)),
    Enclosure("1590b", holes=(PanelHole("face", 0.0, 0.0, float("nan")),)),
    Enclosure("1590b", holes=(PanelHole("face", float("inf"), 0.0, 5.0),)),
    Enclosure("1590b", holes=(PanelHole("face", 0.0, 0.0, 5.0, turn=4),)),
    Enclosure("1590b", holes=(PanelHole("face", 0.0, 0.0, 5.0, "nobody"),)),
    Enclosure("custom"),
    Enclosure("custom", size=CaseSize(100.0, 50.0, 30.0, 25.0)),
    Enclosure("1590b", size=CaseSize(100.0, 50.0, 30.0, 2.0)),
])
def test_what_is_no_case_is_refused(bad: Enclosure) -> None:
    bus = _bus()
    before = bus.document
    assert not bus.dispatch("enclosure.set", SetEnclosurePayload(bad)).ok
    assert bus.document is before


def test_a_file_with_a_hole_of_no_size_does_not_open() -> None:
    bus = _bus()
    assert bus.dispatch("enclosure.set", SetEnclosurePayload(enc.arrange(bus.document, LOOKUP))).ok
    text = persist.serialize_document(bus.document)
    broken = re.sub(r'"diameter": [0-9.]+', '"diameter": 0', text, count=1)
    assert broken != text
    with pytest.raises(ValueError, match="invalid-enclosure"):
        persist.parse_document_or_throw(broken)
    # A case a later version knows is no reason not to open the board.
    later = persist.parse_document_or_throw(text.replace(bus.document.enclosure.case, "1590zz"))  # type: ignore[union-attr]
    assert later.enclosure is not None and enc.case_of(later.enclosure) is None


def test_the_case_is_the_systems_and_no_boards_own() -> None:
    bus = _bus(BoardBus)
    laid = enc.arrange(bus.document, LOOKUP)
    assert bus.dispatch("enclosure.set", SetEnclosurePayload(laid)).ok
    doc = bus.document
    seen = board_document(doc)
    assert seen.enclosure is None
    assert merge_board(doc, "main", seen).enclosure == laid


@pytest.mark.parametrize("language", ["en", "tr", "zh"])
def test_the_template_is_true_to_size(language: str) -> None:
    doc = _bus().document
    laid = enc.arrange(doc, LOOKUP, "1590n1")
    svg = drill_template_svg(doc, LOOKUP, enclosure=laid, language=language)  # type: ignore[arg-type]
    assert 'width="210mm" height="297mm" viewBox="0 0 210 297"' in svg
    circles = [tuple(map(float, found)) for found in re.findall(r'<circle cx="([-\d.]+)" cy="([-\d.]+)" r="([-\d.]+)"', svg)]
    assert sorted(r * 2 for _x, _y, r in circles) == sorted(hole.diameter for hole in laid.holes)
    case = enc.case_of(laid)
    assert case is not None
    across, down = enc.face_size(case, laid.turned)
    flat = [folded_out(hole.side, hole.x, hole.y, across, down) for hole in laid.holes]
    for (x, y, _r), (u, v) in zip(circles[1:], flat[1:], strict=True):
        assert x - circles[0][0] == pytest.approx(u - flat[0][0], abs=0.002)
        assert y - circles[0][1] == pytest.approx(v - flat[0][1], abs=0.002)


def test_there_is_no_page_without_a_case() -> None:
    doc = _bus().document
    with pytest.raises(ValueError):
        drill_template_svg(doc, LOOKUP)
