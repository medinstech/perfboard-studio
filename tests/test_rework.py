"""What has to come out of a half built board (``rework.py``)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from perfboard_studio import persist
from perfboard_studio.autoroute import plan_autoroute
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import create_document_id_generator, create_standard_registry
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.guide import WIRE_INK, GuideOptions, all_steps, build_guide, step_focus
from perfboard_studio.model import (
    ComponentInstance,
    Conductor,
    HoleCoord,
    LeadBendConductor,
    PerfDocument,
    SolderTraceConductor,
    SpineSpec,
    TrackCut,
    WireConductor,
)
from perfboard_studio.phrasebook import GuideLanguage
from perfboard_studio.rework import (
    Change,
    Fitted,
    as_it_was,
    carried,
    changes,
    cut_focus,
    dump,
    fitted,
    load,
    soldered_at,
)

from .test_gl import requires_offscreen_gl
from .test_guide import BOARD, component, hole, make_doc

LOOKUP = footprint_lookup()
EXAMPLES = sorted((Path(__file__).resolve().parents[1] / "examples").glob("*.perf"))

R = "r-axial-4"
LED = "led-5mm"


def guide_of(doc: PerfDocument, language: GuideLanguage = "en"):  # type: ignore[no-untyped-def]
    return build_guide(doc, LOOKUP, GuideOptions(language=language))


def built_of(doc: PerfDocument, *only: str) -> dict[str, Fitted]:
    guide = guide_of(doc)
    every = [step_focus(step) for step in all_steps(guide)] + [cut_focus(cut.at) for cut in guide.track_cuts]
    kept = {focus: fitted(doc, guide, focus) for focus in only or every}
    assert all(kept.values())
    # Through the text they are kept as, so that every case below is one of that too.
    return load(dump({focus: one for focus, one in kept.items() if one is not None}))


def after(was: PerfDocument, now: PerfDocument, *only: str, language: GuideLanguage = "en") -> tuple[Change, ...]:
    return changes(now, guide_of(now, language), built_of(was, *only))


def why(was: PerfDocument, now: PerfDocument, *only: str) -> list[tuple[str, str]]:
    return [(one.focus, one.why) for one in after(was, now, *only)]


def part(doc: PerfDocument, ref: str, /, **new: object) -> PerfDocument:
    return replace(doc, components=tuple(
        replace(one, **new) if one.ref == ref else one for one in doc.components))  # type: ignore[arg-type]


def without(doc: PerfDocument, *ids: str) -> PerfDocument:
    return replace(doc, components=tuple(one for one in doc.components if one.id not in ids),
                   conductors=tuple(one for one in doc.conductors if one.id not in ids))


def wired(doc: PerfDocument, *conductors: Conductor) -> PerfDocument:
    return replace(doc, conductors=conductors)


def moved(doc: PerfDocument, cols: int, rows: int = 0, keep: tuple[str, ...] = ()) -> PerfDocument:
    def go(at: HoleCoord) -> HoleCoord:
        return hole(at.col + cols, at.row + rows)

    return replace(
        doc, board=replace(doc.board, cols=doc.board.cols + cols, rows=doc.board.rows + rows),
        components=tuple(one if one.ref in keep else replace(one, anchor=go(one.anchor)) for one in doc.components),
        conductors=tuple(replace(one, path=tuple(map(go, one.path))) for one in doc.conductors),
        cuts=tuple(replace(one, at=go(one.at)) for one in doc.cuts))


def bench() -> PerfDocument:
    return make_doc(components=(
        component("R1", R, hole(2, 6), "10k"), component("R2", R, hole(2, 8), "330"),
        component("LED1", LED, hole(9, 6), "red"), component("U1", "dip-8", hole(12, 6), "NE555")))


def test_nothing_is_said_of_a_board_that_is_as_it_was() -> None:
    assert after(bench(), bench()) == ()
    assert carried(bench(), guide_of(bench()), built_of(bench())) == {}


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_every_example_is_kept_and_read_back_and_nothing_in_it_has_changed(path: Path) -> None:
    result = persist.deserialize_document(path.read_text(encoding="utf-8"))
    assert result.ok
    doc = result.document
    built = built_of(doc)
    assert load(dump(built)) == built and changes(doc, guide_of(doc), built) == ()
    # The whole of it moved up a board that got larger is still the same board.
    larger = moved(doc, 2, 1)
    assert changes(larger, guide_of(larger), built) == ()


# -- what is a change ----------------------------------------------------------


@pytest.mark.parametrize(("ref", "new", "reason", "out", "in_"), [
    ("R1", {"value": "1M"}, "value", "Take out: R1 10k, C7 – G7", "Fit: R1 1M, C7 – G7"),
    ("R1", {"anchor": hole(2, 4)}, "moved", "Take out: R1 10k, C7 – G7", "Fit: R1 10k, C5 – G5"),
    ("LED1", {"value": "green"}, "value", "Take out: LED1 red, J7 – K7", None),
])
def test_a_part_that_is_another_one_now_comes_out(ref, new, reason, out, in_) -> None:  # type: ignore[no-untyped-def]
    [one] = after(bench(), part(bench(), ref, **new))
    assert (one.focus, one.why, one.take_out) == (f"cmp-{ref}", reason, out)
    assert in_ is None or one.put_in == in_
    assert one.now is not None and one.now.name == ref


def test_a_part_taken_out_of_the_design_comes_out_and_nothing_goes_in() -> None:
    [one] = after(bench(), without(bench(), "cmp-R2"))
    assert (one.why, one.now, one.take_out, one.put_in) == ("gone", None, "Take out: R2 330, C9 – G9", "")


def test_a_led_turned_round_says_which_lead_goes_where() -> None:
    led = next(one for one in bench().components if one.ref == "LED1")
    footprint = LOOKUP(LED)
    assert footprint is not None
    [_, far] = [at for _, at in all_pin_holes(led, footprint)]
    turned = part(bench(), "LED1", anchor=far, rotation=180)
    [one] = after(bench(), turned)
    assert one.why == "turned" and one.was.holes == one.now.holes[::-1]
    assert "in K7" in one.put_in and "in J7" in one.put_in and "athode" in one.put_in
    [said] = after(bench(), turned, language="tr")
    assert said.take_out == "Sök: LED1 red, J7 – K7" and said.put_in.startswith("Tak: LED1 red, J7 – K7. ")
    assert "Katot" in said.put_in


def test_a_part_put_on_the_other_side_says_where_its_first_pin_is() -> None:
    [one] = after(bench(), part(bench(), "R1", side="bottom", mirrored=True, anchor=hole(6, 6)))
    assert one.why == "side" and one.put_in == "Fit on the solder side: R1 10k, C7 – G7. Pin 1 in G7."


def test_another_package_is_named() -> None:
    [one] = after(bench(), part(bench(), "R1", footprint_id="r-axial-3"))
    old, new = (LOOKUP(one) for one in (R, "r-axial-3"))
    assert old is not None and new is not None and old.name != new.name
    assert (one.why, one.take_out) == ("package", f"Take out: R1 10k, {old.name}, C7 – G7")
    assert new.name in one.put_in


# -- what is not ---------------------------------------------------------------


@pytest.mark.parametrize(("ref", "new"), [
    ("R1", {"ref": "R9"}), ("R1", {"value": "10K"}), ("R1", {"value": "10 kΩ"}), ("R1", {"value": "10000"}),
    ("R1", {"anchor": hole(6, 6), "rotation": 180}), ("R1", {"note": "a word"}), ("R1", {"locked": True}),
    ("U1", {"value": "ne555"}), ("R1", {"value": ""}),
])
def test_what_is_the_same_part_in_the_same_holes_stays(ref, new) -> None:  # type: ignore[no-untyped-def]
    assert after(bench(), part(bench(), ref, **new)) == ()


def test_a_value_is_compared_as_what_it_is_worth() -> None:
    def cap(value: str, footprint: str = "c-disc-p2") -> PerfDocument:
        return make_doc(components=(component("C1", footprint, hole(3, 3), value),))

    assert LOOKUP("c-disc-p2") is not None
    for one, other, same in (("4n7", "4.7nF", True), ("100n", "0.1uF", True), ("100nF 50V", "100nF 400V", False),
                             ("10nF", "100nF", False), ("", "100nF", True)):
        assert (after(cap(one), cap(other)) == ()) is same, (one, other)
    r = bench()
    for one, other, same in (("4K7", "4.7k", True), ("10M", "10mΩ", False), ("4K7", "47k", False), ("1k", "1k 1%", False)):
        assert (after(part(r, "R1", value=one), part(r, "R1", value=other)) == ()) is same, (one, other)


def test_two_equal_parts_that_changed_places_are_left_alone() -> None:
    was = part(bench(), "R2", value="10k")
    now = part(part(was, "R1", anchor=hole(2, 8)), "R2", anchor=hole(2, 6))
    assert after(was, now) == ()
    assert carried(now, guide_of(now), built_of(was)) == {"cmp-R1": "cmp-R2", "cmp-R2": "cmp-R1"}


def test_a_step_that_was_never_kept_is_unknown_and_not_in_the_list() -> None:
    now = part(part(bench(), "R1", value="1M"), "R2", value="47")
    assert why(bench(), now, "cmp-R2") == [("cmp-R2", "value")]
    assert fitted(bench(), guide_of(bench()), "cable:W1") is None
    assert fitted(bench(), guide_of(bench()), "check:8:Measure") is None


def test_a_part_the_guide_cannot_place_is_not_said_to_be_gone() -> None:
    assert after(bench(), part(bench(), "R1", footprint_id="no-such-package")) == ()


# -- the whole design moves ----------------------------------------------------


def test_a_column_added_on_the_left_moves_nothing_on_the_bench() -> None:
    assert after(bench(), moved(bench(), 1)) == () == after(bench(), moved(bench(), 3, 2), "cmp-R1")
    # And one that is another part besides is named by the holes as they are called now.
    [one] = after(bench(), part(moved(bench(), 1), "R1", value="1M"))
    assert (one.why, one.take_out) == ("value", "Take out: R1 10k, D7 – H7")


def test_most_of_the_parts_dragged_aside_are_in_the_wrong_holes() -> None:
    """Whatever stayed, soldered or not, is what they are in the wrong place for."""
    now = moved(bench(), 2, keep=("U1",))
    assert {focus for focus, _ in why(bench(), now)} == {"cmp-R1", "cmp-R2", "cmp-LED1"}
    assert why(bench(), now, "cmp-R1") == [("cmp-R1", "moved")]


# -- wires and solder ----------------------------------------------------------


def wire(id_: str = "w1", *path: tuple[int, int], **more: object) -> WireConductor:
    more.setdefault("kind", "insulated-wire")
    return WireConductor(id=id_, path=tuple(hole(*at) for at in path or ((2, 11), (6, 11), (6, 14))), **more)  # type: ignore[arg-type]


def trace(id_: str = "t1", cols: range = range(2, 7), **more: object) -> SolderTraceConductor:
    return SolderTraceConductor(id=id_, path=tuple(hole(col, 12) for col in cols), **more)  # type: ignore[arg-type]


@pytest.mark.parametrize(("was", "now", "reason"), [
    (wire(), wire(color="green"), None),
    (wire(), wire("w1", (6, 14), (6, 11), (2, 11)), None),
    (wire(), wire("w1", (2, 11), (2, 14), (6, 14)), None),
    (wire(kind="bare-wire"), wire("w1", (2, 11), (2, 14), (6, 14), kind="bare-wire"), "route"),
    (wire(kind="bare-wire"), wire("w1", (2, 11), (4, 11), (6, 11), (6, 14), kind="bare-wire"), None),
    (wire(), wire("w1", (2, 11), (6, 15)), "moved"),
    (wire(), wire(kind="bare-wire"), "kind"),
    (wire(), wire(side="top"), "side"),
    (wire(gauge_awg=24), wire(gauge_awg=20), "gauge"),
    (wire(gauge_awg=20), wire(gauge_awg=24), None),
    (trace(), replace(trace(), path=trace().path[::-1]), None),
    (trace(), trace(cols=range(2, 5)), "moved"),
])
def test_a_wire_comes_out_where_it_is_another_wire(was: Conductor, now: Conductor, reason: str | None) -> None:
    found = after(wired(bench(), was), wired(bench(), now))
    assert [one.why for one in found] == ([] if reason is None else [reason])
    if reason == "gauge":
        assert (found[0].take_out, found[0].put_in) == (
            "Take out: insulated wire, AWG 24, C12 – G12 – G15", "Make: insulated wire, AWG 20, C12 – G12 – G15")


def test_solder_that_only_goes_further_stays_where_it_is() -> None:
    [one] = after(wired(bench(), trace()), wired(bench(), trace(cols=range(2, 9))))
    assert (one.why, one.take_out, one.put_in) == ("moved", "", "Make: solder trace, C13 – I13")
    spine = SpineSpec(material="tinned-copper", gauge=0.8)
    [one] = after(wired(bench(), trace()), wired(bench(), trace(kind="solder-trace-wired", spine=spine)))
    assert (one.why, one.take_out) == ("kind", "") and one.put_in.startswith("Make: reinforced solder trace")
    [one] = after(wired(bench(), trace()), wired(bench()), language="tr")
    assert (one.why, one.take_out) == ("gone", "Lehimi al: C13 – G13")


def test_a_wire_laid_again_in_the_same_holes_takes_its_tick_with_it() -> None:
    was, now = wired(bench(), wire("old"), trace()), wired(bench(), trace(), wire("new"))
    assert after(was, now) == () == after(now, was)
    assert carried(now, guide_of(now), built_of(was)) == {"old": "new"}
    assert carried(was, guide_of(was), built_of(now)) == {"new": "old"}
    other = wired(bench(), trace(), wire("new", (2, 11), (8, 11)))
    assert why(was, other) == [("old", "gone")] and carried(other, guide_of(other), built_of(was)) == {}


def test_auto_wire_run_again_leaves_what_it_laid_as_before() -> None:
    result = persist.deserialize_document(
        (EXAMPLES[0].parents[1] / "tools/diffcheck/golden/ne555.perf").read_text(encoding="utf-8"))
    assert result.ok

    def routed(first: PerfDocument) -> PerfDocument:
        bus = CommandBus(first, create_standard_registry(),
                         CommandContext(next_id=create_document_id_generator(first)))
        done = bus.dispatch("conductor.addMany", plan_autoroute(first, LOOKUP).payload())
        assert done.ok
        return bus.document

    once = routed(result.document)
    again = replace(once, conductors=tuple(
        replace(one, id=f"again-{k}") for k, one in enumerate(reversed(once.conductors))))
    assert len(once.conductors) > 5 and after(once, again) == ()
    moves = carried(again, guide_of(again), built_of(once))
    assert set(moves) == {one.id for one in once.conductors} and set(moves.values()) == {
        one.id for one in again.conductors}


def test_what_stands_where_another_belongs_is_that_one_and_the_other_comes_out() -> None:
    """R1 is put where R2 is, and R2 is gone: R2 stays, as R1, and R1 has to come out."""
    was = part(bench(), "R2", value="10k")
    now = part(without(was, "cmp-R2"), "R1", anchor=hole(2, 8))
    built = built_of(was)
    [one] = changes(now, guide_of(now), built)
    assert (one.focus, one.why, one.take_out, one.put_in) == ("cmp-R1", "gone", "Take out: R1 10k, C7 – G7", "")
    moves = carried(now, guide_of(now), built)
    assert moves == {"cmp-R2": "cmp-R1", "cmp-R1": "out:cmp-R1"}
    kept = load(dump({moves.get(focus, focus): one for focus, one in built.items()}))
    [still] = changes(now, guide_of(now), kept)
    assert (still.focus, still.take_out) == ("out:cmp-R1", one.take_out)
    assert carried(now, guide_of(now), kept) == {}


def test_what_went_on_last_comes_off_first() -> None:
    was = wired(bench(), wire(), trace())
    order = [step_focus(step) for step in all_steps(guide_of(was))]
    bare = wired(replace(was, components=()))
    assert [one.focus for one in after(was, bare)] == order[::-1]


# -- track cuts ----------------------------------------------------------------


def strips(*cuts: tuple[int, int]) -> PerfDocument:
    return replace(bench(), board=replace(BOARD, type="stripboard", strip_axis="horizontal"),
                   cuts=tuple(TrackCut(id=f"cut-{k}", at=hole(*at)) for k, at in enumerate(cuts)))


def test_a_cut_that_is_not_wanted_any_more_is_bridged() -> None:
    assert after(strips((4, 6)), strips((4, 6), (4, 8))) == ()
    [one] = after(strips((4, 6), (4, 8)), strips((4, 6)))
    assert (one.focus, one.why, one.put_in) == ("cut:4,8", "gone", "")
    assert "The cut at E9" in one.take_out and "bridge D9 to F9" in one.take_out
    [said] = after(strips((4, 8)), strips(), language="tr")
    assert said.take_out.startswith("E9 deliğindeki kesik") and "D9 ile F9" in said.take_out
    # A cut is kept under where it is, so on a board that got a column its name goes with it.
    now = moved(strips((4, 6)), 1)
    assert after(strips((4, 6)), now) == ()
    assert carried(now, guide_of(now), built_of(strips((4, 6)))) == {"cut:4,6": "cut:5,6"}


# -- kept ----------------------------------------------------------------------


def _spoilt(change: Callable[[dict[str, list[object]]], object]) -> str:
    data = json.loads(dump(built_of(wired(bench(), wire()))))
    change(data["built"])
    return json.dumps(data)


@pytest.mark.parametrize("text", [
    "", "{", "null", "[]", "3", '"text"', "{}", '{"format":1}', '{"format":2,"built":{},"layouts":[]}',
    '{"format":1,"built":{"a":[]},"layouts":[]}', '{"format":1,"built":[],"layouts":[]}', pytest.param("[" * 100_000, id="deep"),
    _spoilt(lambda built: built["cmp-R1"].__setitem__(4, [["x", 1]])),
    _spoilt(lambda built: built["cmp-R1"].__setitem__(4, [[1, 1]])),
    _spoilt(lambda built: built["w1"].__setitem__(3, "string")),
    _spoilt(lambda built: built["cmp-R1"].__setitem__(12, 9)),
    _spoilt(lambda built: built["cmp-R1"].__setitem__(5, "left")),
    _spoilt(lambda built: built["cmp-R1"].__setitem__(13, 45)),
    _spoilt(lambda built: built["cmp-R1"].append(1)),
])
def test_what_cannot_be_read_is_nothing_kept(text: str) -> None:
    assert load(text) == {}


def test_things_ticked_off_together_share_where_everything_was() -> None:
    built = built_of(bench())
    assert len(json.loads(dump(built))["layouts"]) == 1 and dump({}) == '{"format":1,"built":{},"layouts":[]}'
    assert load(dump({})) == {}


def test_a_renamed_part_that_changed_is_called_what_it_is_called_now() -> None:
    [one] = after(bench(), part(bench(), "R1", ref="R7", value="1M"))
    assert one.was.name == "R1" and one.take_out.startswith("Take out: R7 10k")
    assert isinstance(bench().components[0], ComponentInstance)


# -- where it is soldered, and how it stood ------------------------------------


def test_a_wire_is_soldered_at_its_ends_and_a_trace_all_along() -> None:
    kept = built_of(wired(strips((4, 6)), wire(), trace(), wire("round", (8, 2), (8, 4), (8, 2))))
    assert soldered_at(kept["w1"]) == (hole(2, 11), hole(6, 14))
    assert soldered_at(kept["t1"]) == trace().path and soldered_at(kept["round"]) == (hole(8, 2),)
    assert soldered_at(kept["cmp-R1"]) == kept["cmp-R1"].holes and soldered_at(kept["cut:4,6"]) == ()


#: A module, whose row of pins is in the same holes with its board on either side of them.
OLED = "mod-4x1-p1-r1-27.3x27.8x2.1-s8.5-o0x12.45"


@pytest.mark.parametrize("package", [R, LED, "dip-8", "to92", OLED])
@pytest.mark.parametrize("way", [(turn, over) for turn in (0, 90, 180, 270) for over in (False, True)])
@pytest.mark.parametrize("new", [{"anchor": hole(3, 3)}, {"value": "another"}, {"footprint_id": "r-axial-3"}, None])
def test_the_picture_has_the_part_as_it_was_soldered_in(package, way, new) -> None:  # type: ignore[no-untyped-def]
    turn, over = way
    one = replace(component("X1", package, hole(12, 10), "as it was"), rotation=turn, mirrored=over)
    was = replace(bench(), components=(*bench().components, one))
    now = without(was, one.id) if new is None else part(was, "X1", **new)
    found = [change for change in after(was, now) if change.focus == one.id]
    if not found:
        return  # The very package it is changed to.
    shown = as_it_was(now, found[0])
    assert next(part for part in shown.components if part.id == one.id) == one
    assert [part for part in shown.components if part.id != one.id] == list(bench().components)
    # From before the way it stood was kept, its pins still say where it was.
    old = as_it_was(now, replace(found[0], was=replace(found[0].was, rotation=None, mirrored=None)))
    [stood] = [part for part in old.components if part.id == one.id]
    footprint = LOOKUP(package)
    assert footprint is not None
    assert {pin.number: at for pin, at in all_pin_holes(stood, footprint)} == {
        pin.number: at for pin, at in all_pin_holes(one, footprint)}


def test_the_picture_has_the_wire_as_it_was_laid() -> None:
    was = wired(bench(), wire(color="red", gauge_awg=22), trace())
    now = wired(bench(), wire("w1", (2, 11), (9, 11), color="green"))
    route, solder = sorted(after(was, now), key=lambda one: one.focus)[::-1]
    [laid] = as_it_was(now, route).conductors
    assert (laid.id, laid.path, laid.gauge_awg) == ("w1", wire().path, 22)
    assert laid.color == WIRE_INK["red"]
    assert as_it_was(now, solder).conductors == (*now.conductors, trace())
    spine = SpineSpec(material="tinned-copper", gauge=0.8)
    thick = trace(kind="solder-trace-wired", spine=spine)
    [gone] = after(wired(bench(), thick), wired(bench()))
    assert as_it_was(wired(bench()), gone).conductors == (thick,)


def test_a_part_on_a_board_that_got_a_column_is_drawn_where_it_is_now() -> None:
    now = part(moved(bench(), 2), "R1", value="1M")
    [one] = after(bench(), now)
    [drawn] = [part for part in as_it_was(now, one).components if part.id == "cmp-R1"]
    assert (drawn.value, drawn.anchor) == ("10k", hole(4, 6))


def test_a_cut_leaves_the_picture_alone() -> None:
    [one] = after(strips((4, 6)), strips())
    assert as_it_was(strips(), one) is not None and as_it_was(strips(), one) == strips()


def test_a_record_from_before_the_way_a_part_stood_was_kept_is_read() -> None:
    built = built_of(wired(bench(), wire()))
    data = json.loads(dump(built))
    data["built"] = {focus: row[:13] for focus, row in data["built"].items()}
    old = load(json.dumps(data))
    assert old == {focus: replace(one, rotation=None, mirrored=None, colour=None, net=None)
                   for focus, one in built.items()}
    assert changes(wired(bench(), wire()), guide_of(wired(bench(), wire())), old) == ()


def _pictured() -> list[PerfDocument]:
    """Boards with something on them the document would refuse: two of one name, in the same holes,
    a lead of no part, and what is past the edge."""
    was = wired(bench(), wire(color="red"), trace(), LeadBendConductor(
        "bend", (hole(2, 6), hole(2, 7)), component_id="cmp-R1", pin_number="1"))
    bare = replace(wired(was), components=(component("R9", R, hole(2, 6), "1M"), component("R1", R, hole(1, 1))),
                   board=replace(BOARD, cols=8, rows=8))
    found = after(was, bare)
    assert len(found) == 7
    return [as_it_was(bare, one) for one in found]


def test_every_picture_is_drawn_in_2d(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from perfboard_studio.ui.view2d import BoardScene

    app = QApplication.instance() or QApplication(["perfboard-studio-tests"])
    assert app is not None
    for doc in _pictured():
        for side in ("top", "bottom"):
            assert BoardScene(doc, LOOKUP, side=side).items()


@requires_offscreen_gl
def test_every_picture_is_drawn_in_3d(tmp_path: Path) -> None:
    from perfboard_studio.ui.view3d import render_offscreen

    for number, doc in enumerate(_pictured()):
        render_offscreen(doc, LOOKUP, tmp_path / f"{number}.png", 200, 140)
        assert (tmp_path / f"{number}.png").stat().st_size > 0
