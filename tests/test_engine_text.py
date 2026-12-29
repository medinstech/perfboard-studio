"""Tests for the engine's sentences said in the window's language (ui/engine_text.py).

The load-bearing test is the session: a real document, a real run of nearly every command
and every planner, and every sentence they produced read back in Turkish. A ``describe``
added without a template is exactly a sentence that comes back unchanged, so that is what
fails -- the same drift ``test_i18n`` guards against for the interface's own strings.
"""

from __future__ import annotations

import ast
import dataclasses
import re
from collections.abc import Iterator
from dataclasses import replace
from itertools import product
from pathlib import Path

import pytest

from perfboard_studio import persist
from perfboard_studio.autoroute import describe as describe_route
from perfboard_studio.autoroute import describe_reroute, plan_autoroute, plan_reroute
from perfboard_studio.boardfamily import STANDARD_PRESETS, board_from_preset
from perfboard_studio.breadboard import breadboard
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    AddBoardNotePayload,
    AddConductorPayload,
    AddEdgeConnectorPayload,
    AddMountingHolePayload,
    AddNetPayload,
    AddPartPayload,
    AddPartsPayload,
    AddSheetNotePayload,
    AddSheetPortPayload,
    AlignSheetPayload,
    ApplyBoardPresetPayload,
    ArrangeSheetPayload,
    AutoSymbolsPayload,
    ConnectPinsPayload,
    CutSheetWiresPayload,
    DeleteBoardNotesPayload,
    DeleteComponentPayload,
    DeleteConductorPayload,
    DeleteConductorsPayload,
    DeleteNetPayload,
    DeletePartPayload,
    DeletePartsPayload,
    DeleteSheetNotesPayload,
    DeleteSheetPortsPayload,
    DeleteSheetWiresPayload,
    DisconnectPinsPayload,
    DrawSheetWirePayload,
    ImportNetlistPayload,
    LinkSheetPortPayload,
    LockComponentsPayload,
    MirrorComponentPayload,
    MirrorComponentsPayload,
    MoveComponentPayload,
    MoveSheetPortPayload,
    MoveSymbolsPayload,
    PartPlacement,
    PlaceOffBoardPayload,
    PlacePartsPayload,
    ReconnectSheetWirePayload,
    RefreshPartsPayload,
    RenameDocumentPayload,
    ReshapeSheetWirePayload,
    RotateComponentPayload,
    RotateComponentsPayload,
    SetBoardPayload,
    SetConductorPathPayload,
    SetHeightLimitPayload,
    UnplaceComponentPayload,
    UpdateComponentPayload,
    UpdateComponentsPayload,
    UpdateNetPayload,
    UpdatePartPayload,
    create_document_id_generator,
    create_standard_registry,
)
from perfboard_studio.footprints import footprint_lookup, off_board_mount
from perfboard_studio.model import (
    HoleCoord,
    NetNode,
    PerfDocument,
    Point2,
    PortLink,
    SheetWire,
    SymbolPlacement,
)
from perfboard_studio.placer import PlacementOptions, plan_placement
from perfboard_studio.placer import describe as describe_placement
from perfboard_studio.ui.engine_text import TEMPLATES, say
from perfboard_studio.ui.i18n import CATALOGUES, language, set_language, t

#: A realistic board to run the session on. Any example with an R1 does; this one because
#: its stock board (4 x 6 cm) has a border a finger can reach its hole across -- the NE555
#: moved to a 2 x 8 cm strip whose borders are too wide for the finger the session adds.
SRC = Path(__file__).resolve().parents[1] / "src" / "perfboard_studio"
EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "lm317-supply.perf"
LOOKUP = footprint_lookup()


@pytest.fixture
def turkish() -> Iterator[None]:
    before = language()
    set_language("tr")
    try:
        yield
    finally:
        set_language(before)


@pytest.fixture(params=sorted(CATALOGUES))
def translated(request: pytest.FixtureRequest) -> Iterator[str]:
    """Each language the window can be in besides English, for a test that holds the engine's
    words to being said and asserts no word of any one language."""
    before = language()
    set_language(request.param)
    try:
        yield request.param
    finally:
        set_language(before)


def _fields(template: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", template))


def test_every_template_is_in_the_catalogue_with_the_same_fields() -> None:
    """A template without a translation is a sentence that stays English; one whose
    translation dropped a field is a sentence that raises when it is shown."""
    for template in TEMPLATES:
        for code, catalogue in CATALOGUES.items():
            assert template in catalogue, f"no {code} for {template!r}"
            assert _fields(catalogue[template]) == _fields(template), (code, template)


def test_no_two_templates_are_the_same() -> None:
    assert len(set(TEMPLATES)) == len(TEMPLATES)


def test_english_is_left_alone() -> None:
    before = language()
    set_language("en")
    try:
        assert say("Add R1 10k to the schematic") == "Add R1 10k to the schematic"
    finally:
        set_language(before)


def test_a_field_is_only_what_it_may_be(turkish: None) -> None:
    """"Add R1 10k to the schematic" is also "Add {kind} {start} to {end}" with a conductor
    called R1 -- unless a kind can only be one of the six, which is what keeps them apart."""
    assert say("Add R1 10k to the schematic") == "Şemaya R1 10k ekle"
    assert say("Add R1 to the schematic") == "Şemaya R1 ekle"
    assert say("Delete R1 and its 2 connections") == "R1 parçasını ve 2 bağlantısını sil"
    assert say("Delete R1 and its 1 connection") == "R1 parçasını ve 1 bağlantısını sil"
    assert say("Add ground net GND with 1 pin") == "1 pinli toprak neti GND ekle"
    assert say("Re-route 3 nets") == "3 neti yeniden kablola"
    assert say("Re-route GND") == "GND netini yeniden kablola"
    assert say("Autoroute stripboard: 1 cut, 4 links") == (
        "Şeritli kartı otomatik kablola: 1 kesim, 4 köprü"
    )
    assert say("Autoroute breadboard: 1 jumper") == "Breadboard'u otomatik kablola: 1 jumper"
    assert say("Delete R1") == "R1 parçasını sil"
    assert say("Place R4 at C7") == "R4 parçasını C7 deliğine yerleştir"


def test_a_sentence_starts_with_a_capital_whatever_field_it_starts_with(turkish: None) -> None:
    """"sol kenara ..." opened a sentence in the undo menu. A clause inside a summary is
    left as it is: it follows a comma."""
    assert say("Add 4-finger edge connector on the left edge").startswith("Sol kenara")
    assert say("3 parts placed, about the same connection length").endswith(
        ", bağlantı uzunluğu hemen hemen aynı"
    )


def test_a_conductor_is_named_in_the_guides_own_words(turkish: None) -> None:
    """One vocabulary: the guide calls a bare wire "çıplak tel", and so does the undo menu."""
    from perfboard_studio.guide import conductor_word

    said = say("Add bare-wire C7 to C11")
    assert conductor_word("bare-wire", "tr") in said
    assert "C7" in said and "C11" in said


def test_copper_reshaped_or_deleted_is_named_by_its_ends_not_its_id(turkish: None) -> None:
    """"Undo Reroute conductor cond-8" named an id no person had seen; the menu now says
    which copper by where it runs, as Add always did, and the more specific template wins
    over the id one and over a part's "Delete {ref}"."""
    assert say("Reshape bare-wire C7 to C11") == "C7 → C11 iletkenini (çıplak tel) yeniden biçimlendir"
    # As the commands say it now, in words; the reinforced trace is not read as a trace.
    assert say("Reshape bare wire C7 to C11") == "C7 → C11 iletkenini (çıplak tel) yeniden biçimlendir"
    assert say("Add reinforced solder trace C7 to C11") == say("Add solder-trace-wired C7 to C11")
    assert say("Add reinforced solder trace C7 to C11") != say("Add solder-trace C7 to C11")
    assert say("Delete solder-trace C7 to C11").startswith("C7 → C11 iletkenini (")
    assert say("Delete bare-wire cond-3") == "Cond-3 iletkenini (çıplak tel) sil"


def test_a_summary_is_translated_clause_by_clause(turkish: None) -> None:
    said = say("14 connections wired across 7/7 nets, 2 needed an insulated wire or jumper")
    assert said == "7/7 nette 14 bağlantı kablolandı, 2 tanesi izoleli tel ya da jumper istedi"
    # ...and a clause nobody has a template for stays as it came, beside the ones that do.
    assert say("3 parts placed, something new") == "3 parça yerleşti, something new"


def test_the_window_fills_a_chinese_template_without_a_space_between_chinese() -> None:
    """Every window string with fields is filled as ``t(...).format(...)``; in Chinese that
    format drops the space beside a field holding Chinese words, as the guide's does."""
    before = language()
    set_language("zh")
    try:
        assert t("Suggested for {step}").format(step=t("Build")) == "为搭建推荐"
        assert t("Suggested for {step}").format(step="NE555") == "为 NE555 推荐"
    finally:
        set_language(before)
    # In every other language a translated string is a plain str, filled as it always was.
    set_language("tr")
    try:
        assert type(t("Suggested for {step}")) is str
    finally:
        set_language(before)


def test_chinese_joins_its_clauses_with_its_own_comma() -> None:
    """A line said clause by clause is joined the way its language joins clauses: "，" in
    Chinese, where ", " left an English comma between two Chinese clauses."""
    before = language()
    set_language("zh")
    try:
        said = say("14 connections wired across 7/7 nets, 2 needed an insulated wire or jumper")
    finally:
        set_language(before)
    assert "，" in said and ", " not in said, said


# ---------------------------------------------------------------------------
# The session
# ---------------------------------------------------------------------------


def _session() -> list[str]:
    """What a working session says, in the engine's own English, command by command."""
    document = persist.deserialize_document(EXAMPLE.read_text(encoding="utf-8")).document
    bus = CommandBus(
        document,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(document)),
    )
    said: list[str] = []

    def run(kind: str, payload: object) -> None:
        result = bus.dispatch(kind, payload)
        assert result.ok, (kind, result.code, result.message)
        said.append(result.description)

    def component(ref: str):
        return next(c for c in bus.document.components if c.ref == ref)

    def part(ref: str):
        return next(p for p in bus.document.parts if p.ref == ref)

    def net(name: str):
        return next(n for n in bus.document.nets if n.name == name)

    # Copper, planned and committed the way the window does it.
    conductors = bus.document.conductors
    run("conductor.delete", DeleteConductorPayload(id=conductors[0].id))
    run(
        "conductor.deleteMany",
        DeleteConductorsPayload(ids=tuple(c.id for c in bus.document.conductors)),
    )
    routed = plan_autoroute(bus.document, LOOKUP)
    said.append(describe_route(routed))
    first = routed.conductors[0]
    run("conductor.add", AddConductorPayload(conductor=first))
    laid = bus.document.conductors[-1]
    run("conductor.setPath", SetConductorPathPayload(id=laid.id, path=tuple(reversed(laid.path))))
    run("conductor.delete", DeleteConductorPayload(id=laid.id))
    run("conductor.addMany", routed.payload())
    rerouted = plan_reroute(bus.document, LOOKUP)
    said.append(describe_reroute(rerouted))
    run("conductor.replace", rerouted.payload())
    placed = plan_placement(bus.document, LOOKUP, PlacementOptions(seed=0, iterations=200, restarts=1))
    said.append(describe_placement(placed))

    # Parts on the board. T6 on the right of the example's landscape 3 x 7 cm board is free.
    r1 = component("R1")
    run("component.move", MoveComponentPayload(id=r1.id, anchor=HoleCoord(19, 5)))
    run("component.rotate", RotateComponentPayload(id=r1.id, rotation=90))
    run("component.mirror", MirrorComponentPayload(id=r1.id, mirrored=True))
    run("component.mirror", MirrorComponentPayload(id=r1.id, mirrored=False))
    run("component.update", UpdateComponentPayload(id=r1.id, value="22k"))
    # A group: one command each, and the labels the window gives a lock.
    run("component.rotateMany", RotateComponentsPayload(rotations=(RotateComponentPayload(id=r1.id, rotation=0),)))
    run("component.mirrorMany", MirrorComponentsPayload(mirrors=(MirrorComponentPayload(id=r1.id, mirrored=True),)))
    run("component.updateMany", UpdateComponentsPayload(updates=(UpdateComponentPayload(id=r1.id, value="1k"),)))
    for locked in (True, False):
        run("component.lockMany", LockComponentsPayload(ids=(r1.id,), locked=locked))
    run("component.unplace", UnplaceComponentPayload(id=r1.id))
    run(
        "part.place",
        PlacePartsPayload(placements=(PartPlacement(id=r1.id, anchor=HoleCoord(19, 5), rotation=0),)),
    )
    # The thing on the end of a part's wires, dragged beside the board and let go again --
    # only a part on wires has one, so R1 goes on the panel first and comes back after.
    on_board = component("R1")
    package = LOOKUP(on_board.footprint_id)
    assert package is not None
    panel = off_board_mount(on_board, package)
    run(
        "component.update",
        UpdateComponentPayload(
            id=r1.id, footprint_id=panel.footprint_id, pin_names=panel.pin_names, symbol=panel.symbol
        ),
    )
    run("component.placeOffBoard", PlaceOffBoardPayload(id=r1.id, at=Point2(-30.0, 12.5)))
    run("component.placeOffBoard", PlaceOffBoardPayload(id=r1.id, at=None))
    for _ in range(3):
        bus.undo()
    assert component("R1") == on_board

    # The design.
    run("part.add", AddPartPayload(ref="R9", footprint_id="r-axial-3", value="1k"))
    run("part.add", AddPartPayload(ref="R10", footprint_id="r-axial-3"))
    run(
        "part.addMany",
        AddPartsPayload(
            parts=(
                AddPartPayload(ref="R11", footprint_id="r-axial-3"),
                AddPartPayload(ref="R12", footprint_id="r-axial-3"),
            )
        ),
    )
    run("part.update", UpdatePartPayload(id=part("R9").id, value="2k"))
    run(
        "part.refreshMany",
        RefreshPartsPayload(
            components=(UpdateComponentPayload(id=component("R1").id, value="4.7k"),),
            parts=(UpdatePartPayload(id=part("R9").id, value="3.3k"),),
            label="Update 2 parts from netlist",
        ),
    )
    run(
        "part.refreshMany",
        RefreshPartsPayload(
            parts=(UpdatePartPayload(id=part("R9").id, value="2k"),),
        ),
    )
    run(
        "net.add",
        AddNetPayload(
            name="SENSE",
            nodes=(NetNode(component_ref="R9", pin="1"), NetNode(component_ref="R10", pin="1")),
        ),
    )
    run("net.add", AddNetPayload(name="SPARE"))
    run("net.connect", ConnectPinsPayload(id=net("SENSE").id, nodes=(NetNode("R11", "1"),)))
    run(
        "net.connect",
        ConnectPinsPayload(id=net("SENSE").id, nodes=(NetNode("R11", "2"), NetNode("R12", "1"))),
    )
    run("net.disconnect", DisconnectPinsPayload(id=net("SENSE").id, nodes=(NetNode("R11", "2"),)))
    run(
        "net.disconnect",
        DisconnectPinsPayload(
            id=net("SENSE").id, nodes=(NetNode("R10", "1"), NetNode("R11", "1"))
        ),
    )
    run("net.update", UpdateNetPayload(id=net("SENSE").id, name="SENSE2"))
    run("net.update", UpdateNetPayload(id=net("SENSE2").id, net_class="power"))
    run("net.delete", DeleteNetPayload(id=net("SPARE").id))
    run("part.delete", DeletePartPayload(id=part("R12").id))
    run("part.delete", DeletePartPayload(id=part("R10").id))
    for ref in ("R20", "R21"):
        run("part.add", AddPartPayload(ref=ref, footprint_id="r-axial-4"))
    run("part.deleteMany", DeletePartsPayload(ids=(part("R20").id, part("R21").id)))
    run(
        "symbol.move",
        MoveSymbolsPayload(
            placements=(
                SymbolPlacement(id=part("R9").id, at=Point2(10.16, 10.16)),
                SymbolPlacement(id=part("R11").id, at=Point2(40.64, 10.16)),
            )
        ),
    )
    run(
        "symbol.move",
        MoveSymbolsPayload(placements=(SymbolPlacement(id=part("R9").id, at=Point2(12.7, 10.16)),)),
    )
    wire = SheetWire(
        a=NetNode("R9", "2"),
        b=NetNode("R11", "2"),
        path=(Point2(30.48, 15.24), Point2(40.64, 15.24)),
    )
    run("sheet.wire", DrawSheetWirePayload(wire=wire))
    run(
        "sheet.wire.reshape",
        ReshapeSheetWirePayload(
            a=wire.a,
            b=wire.b,
            path=(
                Point2(30.48, 15.24),
                Point2(33.02, 15.24),
                Point2(33.02, 20.32),
                Point2(40.64, 20.32),
                Point2(40.64, 15.24),
            ),
        ),
    )
    run(
        "sheet.wire.reconnect",
        ReconnectSheetWirePayload(
            a=wire.a,
            b=wire.b,
            end=wire.b,
            to=NetNode("R11", "1"),
            path=(Point2(30.48, 15.24), Point2(30.48, 20.32), Point2(50.8, 20.32)),
        ),
    )
    run("sheet.wire.delete", DeleteSheetWiresPayload(wires=bus.document.sheet_wires))
    run("sheet.wire", DrawSheetWirePayload(wire=wire))
    run("sheet.wire.cut", CutSheetWiresPayload(wires=bus.document.sheet_wires))
    run("symbol.auto", AutoSymbolsPayload(ids=(part("R9").id,)))
    run("symbol.auto", AutoSymbolsPayload())
    run("sheet.arrange", ArrangeSheetPayload())
    run("sheet.arrange", ArrangeSheetPayload(refs=("R9",)))
    run("sheet.arrange", ArrangeSheetPayload(refs=("R9", "R11")))
    run(
        "sheet.note.add",
        AddSheetNotePayload(kind="rectangle", at=Point2(0.0, 0.0), to=Point2(10.0, 10.0)),
    )
    run(
        "sheet.note.add",
        AddSheetNotePayload(kind="text", at=Point2(0.0, 0.0), to=Point2(0.0, 0.0), text="Input"),
    )
    run(
        "sheet.note.delete",
        DeleteSheetNotesPayload(ids=tuple(n.id for n in bus.document.sheet_notes)),
    )
    # A ground on a pin, a supply and a name put down on bare sheet, a pin wired to one,
    # each moved and taken off: every way a port is described.
    def stub(ref: str, pin: str) -> PortLink:
        return PortLink(
            pin=NetNode(ref, pin), path=(Point2(10.16, 10.16), Point2(10.16, 15.24))
        )

    run("part.add", AddPartPayload(ref="R20", footprint_id="r-axial-3"))
    run("part.add", AddPartPayload(ref="R21", footprint_id="r-axial-3"))
    run(
        "sheet.port.add",
        AddSheetPortPayload(
            kind="ground", name="GND", at=Point2(10.16, 15.24), links=(stub("R20", "1"),)
        ),
    )
    run(
        "sheet.port.add",
        AddSheetPortPayload(
            kind="supply",
            name="+5V",
            at=Point2(20.32, 5.08),
            links=(stub("R21", "1"), stub("R21", "2")),
        ),
    )
    run("sheet.port.add", AddSheetPortPayload(kind="label", name="CLK", at=Point2(30.48, 5.08)))
    ports = {port.kind: port.id for port in bus.document.sheet_ports}
    run("sheet.port.link", LinkSheetPortPayload(id=ports["label"], link=stub("R20", "2")))
    run("sheet.port.move", MoveSheetPortPayload(id=ports["ground"], at=Point2(12.7, 17.78)))
    run("sheet.port.move", MoveSheetPortPayload(id=ports["supply"], at=Point2(22.86, 5.08)))
    run("sheet.port.move", MoveSheetPortPayload(id=ports["label"], at=Point2(33.02, 5.08)))
    run("sheet.port.delete", DeleteSheetPortsPayload(ids=(ports["label"],)))
    run("sheet.port.delete", DeleteSheetPortsPayload(ids=(ports["ground"],), cut=True))
    run("sheet.port.add", AddSheetPortPayload(kind="ground", name="GND", at=Point2(5.08, 5.08)))
    run(
        "sheet.port.delete",
        DeleteSheetPortsPayload(ids=tuple(port.id for port in bus.document.sheet_ports)),
    )

    # The board itself.
    run("board.note.add", AddBoardNotePayload(text="IN", at=HoleCoord(1, 1)))
    run("board.note.delete", DeleteBoardNotesPayload(ids=tuple(n.id for n in bus.document.board_notes)))
    corner = bus.document.board
    run("mounting-hole.add", AddMountingHolePayload(at=HoleCoord(corner.cols - 1, corner.rows - 2)))
    run("height-limit.set", SetHeightLimitPayload(height_limit_mm=20.0))
    run("height-limit.set", SetHeightLimitPayload(height_limit_mm=None))
    run("document.rename", RenameDocumentPayload(name="Blinker"))
    board = bus.document.board
    run("board.set", SetBoardPayload(board=dataclasses.replace(board, material="FR2")))
    preset = next(p for p in STANDARD_PRESETS if p.cols >= board.cols and p.rows >= board.rows)
    run(
        "board.applyPreset",
        ApplyBoardPresetPayload(board=board_from_preset(preset, board)),
    )
    run(
        "edge-connector.add",
        AddEdgeConnectorPayload(edge="left", start=2, count=4),
    )
    run("netlist.import", ImportNetlistPayload(nets=bus.document.nets))
    return said


def test_everything_a_session_says_comes_out_translated(translated: str) -> None:
    said = _session()
    assert len(said) >= 40, "the session stopped short of what it is here to exercise"
    untranslated = [
        sentence
        for sentence in said
        if any(say(clause) == clause for clause in sentence.split(", ")) and say(sentence) == sentence
    ]
    assert untranslated == [], untranslated
    # ...and clause by clause, for the planners' summaries.
    leftover = [
        (sentence, clause)
        for sentence in said
        if say(sentence) != sentence
        for clause in say(sentence).split(", ")
        if clause in sentence.split(", ")
    ]
    assert leftover == [], leftover


def _explanations() -> list[str]:
    """What the planners and the router say about what they could NOT do, produced by
    running them on boards where they cannot -- not typed out, so a reworded message
    without a template fails here rather than reaching a Turkish window in English."""
    from perfboard_studio.breadroute import plan_breadboard
    from perfboard_studio.placer import summarize_changes
    from perfboard_studio.router import route_connection

    from .test_breadroute import FULL, TIMER, _part

    said: list[str] = []
    # Two nets in one clip, and a signal down the + rail.
    clipped = dataclasses.replace(
        TIMER, components=(_part("U1", "dip-8", "e11", rotation=0), *TIMER.components[1:])
    )
    said += [p.message for p in plan_breadboard(clipped, LOOKUP).problems]
    railed = dataclasses.replace(
        TIMER, components=(*TIMER.components[:2], _part("R2", "r-axial-4", "T+21"))
    )
    said += [p.message for p in plan_breadboard(railed, LOOKUP).problems]
    assert {"cannot-separate", "wrong-rail"} <= {
        p.code for d in (clipped, railed) for p in plan_breadboard(d, LOOKUP).problems
    }

    # Two pins sharing a strip with no hole between them to cut.
    doc = persist.deserialize_document(EXAMPLE.read_text(encoding="utf-8")).document
    strips = dataclasses.replace(doc.board, type="stripboard", strip_axis="horizontal")
    from perfboard_studio.striproute import plan_stripboard

    stripped = dataclasses.replace(doc, board=strips, conductors=(), cuts=(), edge_connectors=(), mounting_holes=())
    said += [p.message for p in plan_stripboard(stripped, LOOKUP).problems]

    # The placement dialog's list of moves, one turned and one not, and the "more" line.
    import types

    from perfboard_studio.placer import PlacementChange

    moves = types.SimpleNamespace(
        changes=[
            PlacementChange("c1", "C1", HoleCoord(0, 18), HoleCoord(4, 28), 0, 270),
            PlacementChange("r1", "R1", HoleCoord(1, 12), HoleCoord(3, 12), 90, 90),
            PlacementChange("r2", "R2", HoleCoord(2, 12), HoleCoord(5, 12), 90, 90),
        ]
    )
    said += summarize_changes(moves, limit=2, board=FULL)  # type: ignore[arg-type]

    # Two connections the router refuses outright.
    from perfboard_studio.router import RouteRequest

    said.append(route_connection(doc, LOOKUP, RouteRequest(from_=HoleCoord(1, 1), to=HoleCoord(1, 1))).reason or "")
    said.append(route_connection(doc, LOOKUP, RouteRequest(from_=HoleCoord(-1, 0), to=HoleCoord(1, 1))).reason or "")
    return [line for line in said if line]


def test_what_the_planners_could_not_do_comes_out_translated(translated: str) -> None:
    said = _explanations()
    assert len(said) >= 5, said
    untranslated = [line for line in said if say(line) == line]
    assert untranslated == [], untranslated



def test_the_refusals_a_person_meets_are_translated(translated: str) -> None:
    """A refusal reached the status bar as "[two-nets] U1.8 is on N1 ..." -- English in a
    Turkish window, behind a code nobody reading it has a use for. Each refusal here is
    produced by the real command, so a sentence reworded in the engine shows up as one that
    no longer matches its template, rather than as English nobody noticed."""
    result = persist.deserialize_document(EXAMPLE.read_text(encoding="utf-8"))
    bus = CommandBus(
        result.document,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(result.document)),
    )
    document = bus.document
    first, second = document.components[0], document.components[1]
    net_a, net_b = document.nets[0], document.nets[1]
    a, b = net_a.nodes[0], net_b.nodes[0]
    path = (Point2(x=0, y=0), Point2(x=5, y=0))
    refusals = [
        # A wire between two nets joins them now (``_DrawSheetWire``); a pin to itself is
        # still refused.
        bus.dispatch("sheet.wire", DrawSheetWirePayload(wire=SheetWire(a=a, b=a, path=path))),
        bus.dispatch("part.add", AddPartPayload(ref=first.ref, footprint_id="r-axial-3")),
        bus.dispatch(
            "component.move", MoveComponentPayload(id=first.id, anchor=HoleCoord(col=500, row=2))
        ),
        bus.dispatch("net.connect", ConnectPinsPayload(id=net_a.id, nodes=(b,))),
        bus.dispatch("net.add", AddNetPayload(name=net_b.name)),
        bus.dispatch("net.update", UpdateNetPayload(id=net_a.id, name=net_b.name)),
    ]
    assert bus.dispatch(
        "component.update", UpdateComponentPayload(id=second.id, locked=True)
    ).ok
    refusals.append(
        bus.dispatch(
            "component.move", MoveComponentPayload(id=second.id, anchor=HoleCoord(col=1, row=1))
        )
    )
    for refusal in refusals:
        assert not refusal.ok
        assert say(refusal.message) != refusal.message, refusal.message


def _variants(node: ast.AST) -> list[str]:
    """Every sentence an expression can build, with ``{}`` where a value goes."""
    if isinstance(node, ast.Constant):
        return [str(node.value)]
    if isinstance(node, ast.IfExp):
        return _variants(node.body) + _variants(node.orelse)
    if isinstance(node, ast.BinOp):
        return [a + b for a, b in product(_variants(node.left), _variants(node.right))]
    if isinstance(node, ast.FormattedValue) and isinstance(node.value, ast.IfExp):
        return _variants(node.value)
    if isinstance(node, ast.JoinedStr):
        return ["".join(parts) for parts in product(*(_variants(value) for value in node.values))]
    return ["{}"]


def _skeleton(sentence: str) -> str:
    # "{ref}.{pin}" in the engine is one field, "{pin}", in a template.
    return re.sub(r"\{\w*\}", "{}", sentence).replace("{}.{}", "{}")


#: What a command refuses only from a journal, a script or an agent: an id nothing has, an
#: empty batch, a payload of the wrong kind. The window builds every payload from what is on
#: the screen, so a person never meets one.
AGENTS_CODES = {
    "component-not-found", "conductor-not-found", "cut-not-found", "duplicate-component",
    "duplicate-id", "duplicate-net-id", "edge-connector-not-found", "empty-batch",
    "id-count-mismatch", "invalid-conductor-kind", "invalid-hole", "invalid-net-class",
    "invalid-note", "invalid-payload", "invalid-pin", "invalid-pin-names", "invalid-pin-roles",
    "invalid-rotation", "invalid-side", "invalid-symbol", "invalid-value", "invalid-voltage",
    "invalid-wire", "loose-wire-two-ends", "loose-wire-two-starts", "diagonal-wire",
    "mounting-hole-not-found", "net-not-found", "not-an-end", "nothing-to-add",
    "nothing-to-apply", "nothing-to-delete", "nothing-to-move", "nothing-to-place",
    "offset-count-mismatch", "part-not-found", "path-too-short", "unknown-board",
    "unknown-cable", "unknown-command", "unknown-component", "unknown-conductor",
    "unknown-kind", "unknown-label", "unknown-loose-wire", "unknown-note", "unknown-part",
    "unknown-port", "unknown-ref", "empty-footprint", "repeated-hole", "not-stripboard",
}
#: And single sentences of the codes a person does meet: either an agent's too, or put
#: together from another function's sentence, which has its own template.
AGENTS_SENTENCES = {
    "{}",
    "{} Take {} off it first.",
    "{}{} would fall outside a {}x{} board.",
    "{} {} is outside the {}x{} board.",
    "A breadboard has no {}.",
    "A component with ref \"{}\" is {}.",
    "\"{}\" would name two things in the system: {}.",
    "\"{}\" is a schematic part waiting to be placed. Use part.place to put that one on the board "
    "rather than creating a second part with its name.",
    "A port is wired to each pin once.",
    "{} is listed twice in the same request.",
    "A printed row label cannot be narrower than one digit.",
    "Board must have at least 1 column and 1 row.",
    "{} is not a pad finish. Use one of: {}.",
    "{} is not a solder mask. Use one of: {}.",
    "{} is not a finger shape. Use one of: {}.",
    "outside is true or false.",
    "A body clearance is a number of millimetres or null; got {}.",
    "conductor.replace needs something to remove or something to add.",
    "part.deleteMany needs at least one part.",
    "part.refreshMany needs at least one part; an empty batch would put a no-op on the undo stack.",
    "{} needs at least one part; an empty group would put a no-op on the undo stack.",
    "{} is a {} net, so it is not {}: put a label with its name there instead.",
    "{} is on {}, a {} net: a {} called {} would make it something else. Take the pin off {} first.",
    # The grammar of one and of several, crossed by the reader below.
    "{} reach this board; take it off first.",
    "{} reaches this board; take them off first.",
}


def test_every_refusal_a_person_can_meet_has_a_template() -> None:
    """Read out of the source, so a new refusal is either given a template or said to be an
    agent's. 222 of 267 had none, and pressing Align with nothing selected answered a Turkish
    window in English."""
    from perfboard_studio import commands

    known = {_skeleton(template) for template in TEMPLATES}
    tree = ast.parse(Path(commands.__file__).read_text(encoding="utf-8"))
    said = {
        (node.args[0].value if isinstance(node.args[0], ast.Constant) else "", _skeleton(sentence))
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "CommandError"
        for sentence in _variants(node.args[1])
    }
    assert len(said) > 200
    missing = sorted(
        sentence
        for code, sentence in said
        if sentence not in known and code not in AGENTS_CODES and sentence not in AGENTS_SENTENCES
    )
    assert missing == []
    # ...and nothing stays excused once it is gone or has a template.
    assert {code for code, _ in said} >= AGENTS_CODES
    assert {sentence for _, sentence in said} - known >= AGENTS_SENTENCES


def test_refusals_put_together_from_facts_are_translated(translated: str) -> None:
    """The ones a comparison of the sources cannot vouch for: a field may hold something its
    pattern does not take. From the real commands, on the boards that refuse them."""
    doc = persist.deserialize_document(EXAMPLE.read_text(encoding="utf-8")).document
    said: list[str] = []

    def refuse(document: PerfDocument, type_: str, payload: object) -> None:
        bus = CommandBus(
            document,
            create_standard_registry(),
            CommandContext(next_id=create_document_id_generator(document)),
        )
        result = bus.dispatch(type_, payload)
        assert not result.ok, type_
        said.append(result.message)

    for mode in ("left", "right", "top", "bottom", "distribute-h", "distribute-v"):
        refuse(doc, "sheet.align", AlignSheetPayload(mode=mode))  # type: ignore[arg-type]
    sheetless = dataclasses.replace(doc, components=(), parts=(), nets=(), conductors=())
    refuse(sheetless, "sheet.arrange", ArrangeSheetPayload())
    note = AddBoardNotePayload(text="IN", at=HoleCoord(0, 0), offset_x_mm=-20.0, offset_y_mm=1.5)
    refuse(doc, "board.note.add", note)
    refuse(doc, "board.note.add", dataclasses.replace(note, at=HoleCoord(500, 0)))
    refuse(doc, "height-limit.set", SetHeightLimitPayload(height_limit_mm=0.0))
    refuse(doc, "mounting-hole.add", AddMountingHolePayload(at=HoleCoord(1, 1), head_diameter=1.0))
    plain = dataclasses.replace(sheetless, edge_connectors=(), mounting_holes=())
    finger = AddEdgeConnectorPayload(edge="left", start=0, count=3)
    refuse(plain, "edge-connector.add", dataclasses.replace(finger, count=500))
    refuse(plain, "edge-connector.add", dataclasses.replace(finger, finger_width=9.0))
    refuse(plain, "edge-connector.add", dataclasses.replace(finger, finger_length=90.0))
    flush = dataclasses.replace(
        plain, board=dataclasses.replace(plain.board, border_x_mm=0.0, border_y_mm=0.0)
    )
    refuse(flush, "edge-connector.add", dataclasses.replace(finger, outside=True))
    plastic = dataclasses.replace(plain, board=breadboard("400"))
    refuse(plastic, "mounting-hole.add", AddMountingHolePayload(at=HoleCoord(1, 1)))
    refuse(plastic, "edge-connector.add", finger)
    refuse(doc, "board.set", SetBoardPayload(board=dataclasses.replace(doc.board, cols=3, rows=3)))

    assert [line for line in said if say(line) == line] == []


def test_what_a_cable_could_not_pair_is_translated(translated: str) -> None:
    """The cable window lists each pin its nets leave open, and why."""
    from perfboard_studio.model import Cable, CableEnd, CableWire, ComponentInstance, Net, NetNode
    from perfboard_studio.system import FIRST_BOARD, pair_by_net

    doc = persist.deserialize_document(EXAMPLE.read_text(encoding="utf-8")).document

    def header(id_: str, ref: str, col: int) -> ComponentInstance:
        return ComponentInstance(
            id=id_, ref=ref, value="", footprint_id="header-1x4", anchor=HoleCoord(col, 1), rotation=0
        )

    def net(name: str, *pins: str) -> Net:
        nodes = tuple(NetNode(*pin.split(".")) for pin in pins)
        return Net(id=name, name=name, nodes=nodes)

    doc = dataclasses.replace(
        doc,
        components=(header("a", "J1", 1), header("b", "J101", 9)),
        nets=(
            net("+12V", "J1.1"), net("SDA", "J1.2", "J1.3"), net("SCL", "J101.4"),
            net("GND", "J1.4", "J101.1", "J101.2"),
        ),
    )
    ends = CableEnd(FIRST_BOARD, "a"), CableEnd(FIRST_BOARD, "b")
    said = pair_by_net(doc, *ends).unpaired + pair_by_net(doc, *reversed(ends)).unpaired
    assert len(said) == 8
    assert [line for line in said if say(line) == line] == []

    # A part a cable is on cannot leave its board: two sentences, each said.
    cable = Cable(id="w", ref="W1", a=ends[0], b=ends[1], wires=(CableWire(a_pin="4", b_pin="1"),))
    cabled = dataclasses.replace(doc, cables=(cable,))
    bus = CommandBus(
        cabled, create_standard_registry(), CommandContext(next_id=create_document_id_generator(cabled))
    )
    refused = bus.dispatch("component.delete", DeleteComponentPayload(id="a"))
    assert not refused.ok and refused.code == "cable-end"
    assert "Take" not in say(refused.message) and "W1" in say(refused.message)


def test_what_a_file_said_on_the_way_in_is_translated(translated: str) -> None:
    """A KiCad import and a hand-edited board open with a list of what was read differently
    from how it was written, and the list was English in a Turkish window. From the real
    readers, so a sentence reworded there is noticed here."""
    import json

    from perfboard_studio.parsers.kicad import parse_kicad_netlist
    from perfboard_studio.parsers.kicad_sch import parse_kicad_schematic

    netlist = """(export (version "E") (components
        (comp (ref "R1") (value "10k")) (comp (value "1k")))
      (nets (net (code "1") (name "A") (node (ref "R1") (pin "1")) (node (pin "2")))
            (net (code "1") (name "B") (node (ref "R1") (pin "2")) (node (ref "R1") (pin "1")))
            (net (name "C") (node (ref "R1") (pin "1")) (node (ref "R1") (pin "2")))))"""
    sheet = """(kicad_sch (version 20231120) (lib_symbols)
      (symbol (lib_id "Device:R") (at 0 0 0) (property "Reference" "R1") (property "Value" "1k"))
      (symbol (lib_id "Device:C") (at 9 0 0) (property "Value" "1u"))
      (sheet (at 0 0) (size 9 9) (property "Sheetname" "S") (property "Sheetfile" "gone.kicad_sch")))"""
    said = [
        *parse_kicad_netlist(netlist).warnings,
        *parse_kicad_schematic(sheet, sheet_loader=lambda _name: None).warnings,
    ]
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    raw["colour"] = "red"
    raw["components"][1]["ref"] = raw["components"][0]["ref"]
    opened = persist.deserialize_document(json.dumps(raw))
    assert opened.ok
    said += opened.warnings
    assert len(said) >= 9, said
    for sentence in said:
        assert say(sentence) != sentence, sentence


def test_an_imported_parts_pin_note_is_translated_pin_by_pin(turkish: None) -> None:
    """The one line of an import that says a board would not work."""
    wrong = (
        "pin 1 is C in the schematic but E on the part; pin 3 is E in the schematic but C on "
        "the part -- the board would be wired for the wrong pinout"
    )
    assert say(wrong) == (
        "1. pin şemada C, parçada E; 3. pin şemada E, parçada C. "
        "Kart yanlış pin dizilimine göre kablolanır"
    )
    assert say("pins renumbered to the part's own: 1 (C) is its pin 3, 3 (E) is its pin 1") == (
        "Pinler parçanın kendi numaralarına çevrildi: "
        "1 (C) → parçanın 3. pini, 3 (E) → parçanın 1. pini"
    )
    assert "14 pin" in say("14 pins renumbered to the part's own numbers, by their names")
    assert say("pins numbered here, with their names on the part: R is pin 1, S is pin 2") == (
        "Pinlere burada numara verildi, adları parçanın üzerinde: R → 1. pin, S → 2. pin"
    )
    assert "14 pin" in say("14 pins numbered here, with their names on the part")


def test_the_pin_notes_the_import_writes_are_the_ones_translated() -> None:
    """The three sentences above as ``kicad_parts`` spells them."""
    source = (SRC / "parsers" / "kicad_parts.py").read_text(encoding="utf-8")
    for spelled in (
        "pins renumbered to the part's own: {what}",
        "{pin} ({name_of[pin]}) is its pin {to}",
        " pins renumbered to the part's own numbers, by their names",
        "pins numbered here, with their names on the part: {where}",
        "{by_number[number]} is pin {number}",
        " pins numbered here, with their names on the part",
        "pin {pin} is {name} in the schematic but {part_says[pin]} on the part",
        '" -- the board would be wired for the wrong pinout"',
    ):
        assert spelled in source, spelled


def test_what_an_import_says_of_a_footprint_is_translated(translated: str) -> None:
    """Why a part was not mapped is the line a builder acts on, and it came out in English."""
    from perfboard_studio.parsers import kicad_parts

    notes = [
        kicad_parts._SMD_NOTE, kicad_parts._ADAPTER_NOTE, kicad_parts._NOT_A_PART_NOTE,
        kicad_parts._NO_FOOTPRINT_NOTE,
        *(why for _pattern, why in kicad_parts._UNMAPPED),
    ]
    assert [note for note in notes if say(note).casefold() == note.casefold()] == []


def test_a_finding_names_copper_by_its_ends() -> None:
    """"Top jumper cond-14 (d27 to c33) ... [axis-aligned bounding-box check]": the id is
    the document's handle and the bracket is the checker talking about itself. The panel
    shows the ends, and only for the ids the finding carries."""
    from perfboard_studio.ui.engine_text import finding_text

    said = finding_text(
        "Top jumper cond-14 (d27 to c33) passes under J1, which is 10 mm tall and covers c27 "
        "[axis-aligned bounding-box check]. Solder the jumper before fitting J1.",
        {"cond-14": "d27\u2013c33"},
    )
    assert said == (
        "Top jumper d27\u2013c33 passes under J1, which is 10 mm tall and covers c27. "
        "Solder the jumper before fitting J1."
    )
    # A bare id gets its ends, and an id that only starts the same is another conductor.
    assert finding_text("Solder trace cond-2 meets cond-21.", {"cond-2": "C1\u2013C4"}) == (
        "Solder trace C1\u2013C4 meets cond-21."
    )



def test_every_finding_template_is_in_the_catalogue_with_the_same_fields() -> None:
    from perfboard_studio.ui.engine_text import FINDING_TEMPLATES

    assert len(set(FINDING_TEMPLATES)) == len(FINDING_TEMPLATES)
    for template in FINDING_TEMPLATES:
        for code, catalogue in CATALOGUES.items():
            assert template in catalogue, f"no {code} for {template!r}"
            assert _fields(catalogue[template]) == _fields(template), (code, template)


def test_every_finding_on_every_board_is_translated(translated: str) -> None:
    """Every DRC and LVS finding on every board in the repository, as the panel shows it:
    with its copper named by its ends, in each language the window speaks. A rule added, or
    a message reworded, without its template shows up here as the English it would have
    shown."""
    from perfboard_studio.drc import run_drc
    from perfboard_studio.lvs import run_lvs
    from perfboard_studio.ui.engine_text import finding_text, names_in

    root = Path(__file__).resolve().parents[1]
    boards = sorted((root / "tools" / "diffcheck" / "golden").glob("*.perf"))
    boards += sorted((root / "examples").rglob("*.perf"))
    untranslated: dict[str, str] = {}
    seen: set[str] = set()
    for path in boards:
        document = persist.deserialize_document(path.read_text(encoding="utf-8")).document
        for bare in (False, True):
            # And unrouted, where the findings are the ones a board just placed has.
            doc = dataclasses.replace(document, conductors=()) if bare else document
            drc = run_drc(doc, LOOKUP)
            violations = drc.violations if hasattr(drc, "violations") else drc
            lvs = run_lvs(doc, LOOKUP)
            found = [(v.rule, v.message, v.conductor_ids) for v in violations]
            found += [(i.kind, i.message, i.conductor_ids) for i in lvs.issues]
            for rule, message, conductor_ids in found:
                seen.add(rule)
                names = names_in(doc, message, conductor_ids)
                shown = finding_text(message, names)
                set_language("en")
                english = finding_text(message, names)
                set_language(translated)
                assert not re.search(r"\bcond-\d+|\bcmp-\d+", english), english
                if shown == english:
                    untranslated.setdefault(rule, english)
    assert not untranslated, untranslated
    # The boards reach most rules; the ones no board reaches are pinned by the template test.
    assert {"pin-not-connected", "solder-trace-proximity", "unrouted-net"} <= seen


def test_a_finding_on_one_board_of_a_system_is_said_with_its_board(turkish: None) -> None:
    """A system's LVS puts the board before a board's own finding ("On Supply: ..."), and
    that whole line used to match no template, so a Turkish window showed every such
    finding in English. The finding is said, the board with it -- by its place when nobody
    named it -- and a line whose finding is unknown still comes as it came."""
    from perfboard_studio.ui.engine_text import say_finding

    finding = (
        "Net '+12V' is unrouted: all 5 of its pins are present on the board but none of them "
        "are connected to each other yet."
    )
    alone = say_finding(finding)
    assert alone != finding
    assert say_finding(f"On Relay driver: {finding}") == f"Relay driver üzerinde: {alone}"
    assert say_finding(f"On Board 2: {finding}") == f"Kart 2 üzerinde: {alone}"
    unknown = "On Supply: something no rule says."
    assert say_finding(unknown) == unknown


def test_an_open_and_a_short_are_said_without_their_english_joins() -> None:
    """The release walk found a Turkish window saying "{C3.1, J1.1} near AY19" and
    "'DISCH' and 'LED_A' netlerini": the sentence was translated, and the words joining the
    pieces inside its fields were not. Every place an open's piece can be said, and the
    names a short joins, come out in the window's language."""
    from perfboard_studio.ui.engine_text import finding_text

    before = language()
    set_language("tr")
    try:
        open_net = finding_text(
            "Net 'GND' is open: its pins are split across 3 separate physical connections "
            "instead of one -- {C1.2, C2.2} near AV9; {U1.1} not connected to any other pin "
            "in this net; {J2.3} an unaddressable connection.",
            {},
        )
        short = finding_text(
            "SHORT: the physical connection at AN5 ties together schematic nets 'OUT' and "
            "'THRESH' -- pins RV1.3, U1.3, U1.6. This is almost certainly a solder bridge; "
            "separate the pads and re-measure isolation before applying power.",
            {},
        )
    finally:
        set_language(before)
    assert "{C1.2, C2.2} AV9 yakınında" in open_net, open_net
    assert "{U1.1} bu netteki başka hiçbir pine bağlı değil" in open_net, open_net
    assert "{J2.3} adreslenemeyen bir bağlantı" in open_net, open_net
    assert "'OUT' ve 'THRESH'" in short, short
    set_language("tr")
    try:
        plated = finding_text(
            "SHORT: schematic nets 'GND' and 'VOUT' are joined through the plating of E9 -- "
            "pins C2.1, C2.2. A plated hole is one piece of copper, so solder of one net on one "
            "face and of another on the other face meet in it; take one of them out of that "
            "hole and re-measure isolation before applying power.",
            {},
        )
    finally:
        set_language(before)
    assert plated.startswith("KISA DEVRE: şemadaki 'GND' ve 'VOUT' netleri"), plated
    assert "(E9)" in plated, plated
    for said in (open_net, short):
        assert " near " not in said and "' and '" not in said, said


#: English that a finding said in Turkish must not still have: the words its sentences are
#: made of. A part's reference, a net's name and a footprint id are names and stay, and
#: "pin" and "net" are Turkish words too.
_ENGLISH_WORDS = re.compile(
    r"\b(?:the|is|are|and|of|on|pins|which|nothing|connected|supply|ground|names|"
    r"reaches|lead|anode|so|has|no|value|board|wire|while|module|chip|regulator)\b"
)


def _circuits() -> list[object]:
    """One circuit for every way the circuit check speaks, from ``test_erc``'s own: each
    rule, and each sentence a rule has more than one of."""
    import dataclasses as dc

    from tests.test_clashes import CLASHING
    from tests.test_erc import _blinker, cat, circuit, plain
    from tests.test_mixups import TURNED, WRONG
    from tests.test_pinload import wired

    return [
        # Leads the wrong way round, and two on one wire that do not agree
        *(wired(parts, nets).document for parts, nets, *_rest in (*WRONG.values(), *TURNED.values(), *CLASHING.values())),
        # a Zener that lets it all through, and one straight from a supply to ground
        circuit([cat("D1", "1n4733a"), plain("R1", "r-axial-4"), plain("J1", "hdr-1x4")],
                {"+12V": ("J1.1", "R1.1"), "OUT": ("R1.2", "D1.2", "J1.3"), "GND": ("J1.2", "D1.1")}),
        circuit([cat("D1", "1n4733a"), plain("J1", "hdr-1x4")], {"+12V": ("J1.1", "D1.2"), "GND": ("J1.2", "D1.1")}),
        # value-missing, and part-unconnected
        circuit(
            [dc.replace(plain("R1", "r-axial-4"), value=""), cat("U1", "ne555"),
             plain("R2", "r-axial-4")],
            {"A": ("R1.2", "R2.1")},
        ),
        # no-power-entry, a list cut short
        circuit(
            [cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("R2", "r-axial-4"),
             plain("R3", "r-axial-4"), plain("R4", "r-axial-4")],
            {"VCC": ("U1.8", "R1.1"), "GND": ("U1.1", "R1.2"), "+5V": ("R2.1", "R3.1"),
             "+12V": ("R3.2", "R4.1"), "GNDA": ("R4.2", "R2.2")},
        ),
        _blinker(),
        # pin-not-on-part and part-not-defined
        circuit(
            [cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("R2", "r-axial-4")],
            {"X": ("U1.9", "R1.1"), "Y": ("R2.1", "Q7.1"), "Z": ("R1.2", "R2.2")},
        ),
        # single-pin-net, both ways, and supply-unconnected on a chip
        circuit(
            [cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("C1", "c-disc-p2")],
            {"OUT": ("U1.3", "R1.1"), "GND": ("U1.1", "C1.2"), "VCC": ("U1.8",),
             "Vcc": ("C1.1",), "EMPTY": ()},
        ),
        # single-pin-net where a transistor waits to be told, and where a regulator gives what nothing takes
        circuit(
            [cat("Q1", "bc547"), plain("R1", "r-axial-4"), plain("R2", "r-axial-4"), cat("U1", "7805")],
            {"TRIG": ("R1.1",), "BASE": ("R1.2", "Q1.2"), "C": ("Q1.1", "R2.1"), "GND": ("Q1.3", "U1.2"),
             "VIN": ("R2.2", "U1.1"), "+5V": ("U1.3",)},
        ),
        # single-pin-net where a timer's output leads nowhere, where a pull-up waits for its line, and a plain one
        circuit(
            [cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("R2", "r-axial-4"), plain("R3", "r-axial-4")],
            {"OUT": ("U1.3",), "SDA": ("R1.1",), "+5V": ("R1.2", "U1.8", "R3.1"), "SENSE": ("R2.1",), "GND": ("U1.1", "R2.2")},
        ),
        # supply-unconnected on a module, two pins
        circuit(
            [cat("A1", "arduino-nano"), plain("R1", "r-axial-4"), plain("LED1", "led-5mm")],
            {"D2": ("A1.9", "R1.1"), "K": ("R1.2", "LED1.2")},
        ),
        # a regulator's input, and an LM317's ADJ
        circuit(
            [cat("U1", "7805"), plain("C1", "c-disc-p2"), plain("C2", "c-disc-p2")],
            {"GND": ("U1.2", "C1.2", "C2.2"), "+5V": ("U1.3", "C2.1")},
        ),
        circuit(
            [cat("U2", "lm317t"), plain("C1", "c-disc-p2"), plain("C2", "c-disc-p2")],
            {"VIN": ("U2.3", "C1.1"), "VOUT": ("U2.2", "C2.1")},
        ),
        # supply-pin-open
        circuit(
            [cat("U1", "atmega328p"), plain("C1", "c-disc-p2"), plain("C2", "c-disc-p2")],
            {"+5V": ("U1.7", "U1.20", "C1.1"), "GND": ("U1.8", "C1.2"), "RST": ("U1.1", "C2.1")},
        ),
        # supply-on-wrong-net, both ways
        circuit(
            [cat("U1", "ne555"), plain("C1", "c-disc-p2")],
            {"+5V": ("U1.1", "C1.1"), "GND": ("U1.8", "C1.2")},
        ),
        # led-no-resistor
        circuit(
            [cat("A1", "arduino-nano"), plain("LED1", "led-5mm")],
            {"D13": ("A1.30", "LED1.1"), "GND": ("A1.7", "LED1.2")},
        ),
        # coil-no-diode
        circuit(
            [cat("SOL1", "solenoid-lock-12v"), cat("Q1", "irlz44n"), plain("J1", "hdr-1x3")],
            {"+12V": ("SOL1.2", "J1.1"), "LOW": ("SOL1.1", "Q1.2"), "GATE": ("Q1.1", "J1.2"), "GND": ("Q1.3", "J1.3")},
        ),
        # polarity-reversed: a coil's diode
        circuit(
            [cat("SOL1", "solenoid-lock-12v"), cat("Q1", "irlz44n"), cat("D1", "1n4007"), plain("J1", "hdr-1x3")],
            {"+12V": ("SOL1.2", "D1.2", "J1.1"), "LOW": ("SOL1.1", "D1.1", "Q1.2"), "GATE": ("Q1.1", "J1.2"),
             "GND": ("Q1.3", "J1.3")},
        ),
        # polarity-reversed: a regulator's diode
        circuit(
            [cat("U1", "lm317t"), cat("D1", "1n4007"), plain("J1", "hdr-1x3")],
            {"VIN": ("U1.3", "D1.2", "J1.1"), "VOUT": ("U1.2", "D1.1", "J1.2"), "ADJ": ("U1.1", "J1.3")},
        ),
        # i2c-pins, both and one
        circuit(
            [cat("A1", "arduino-nano"), cat("U1", "gy-521"), cat("U2", "gy-521")],
            {"SDA": ("A1.14", "U1.4"), "SCL": ("A1.16", "U1.3"), "D": ("A1.9", "U2.4")},
        ),
        # i2c-same-address, three of a kind
        circuit(
            [cat("U1", "gy-521"), cat("U2", "ds3231-rtc"), cat("U3", "gy-521")],
            {"SDA": ("U1.4", "U2.3", "U3.4"), "SCL": ("U1.3", "U2.4", "U3.3")},
        ),
        # i2c-address-impossible, of a character display and of an OLED
        circuit([replace(cat("J1", "lcd-1602-i2c"), value="LCD1602 I2C 0x45"),
                 replace(cat("U1", "ssd1306-i2c-gnd-vcc"), value="SSD1306 OLED 0x27")], {}),
        # spi-held
        circuit(
            [cat("U1", "arduino-nano"), cat("J1", "micro-sd-module"), cat("J2", "rc522-module")],
            {"MISO": ("U1.30", "U1.27", "U1.29", "J1.3", "J2.5")},
        ),
        # signal-too-high
        circuit(
            [cat("U1", "esp32-devkitc"), cat("J1", "ttp223-touch")],
            {"5V": ("U1.37", "J1.2"), "OUT": ("U1.13", "J1.3"), "GND": ("U1.14", "J1.1")},
        ),
        # i2c-too-high
        circuit(
            [cat("U1", "esp32-devkitc"), cat("J1", "lcd-1602-i2c")],
            {"5V": ("U1.37", "J1.2"), "GND": ("U1.14", "J1.1"), "SDA": ("U1.16", "J1.3"), "SCL": ("U1.19", "J1.4")},
        ),
        # gate-too-low
        circuit(
            [cat("U1", "esp32-devkitc"), cat("Q1", "irf540n")],
            {"3V3": ("U1.1",), "GND": ("U1.14", "Q1.3"), "GATE": ("U1.16", "Q1.1")},
        ),
        # stays-on
        circuit(
            [cat("U1", "arduino-nano"), cat("Q1", "2n2907a"), plain("R1", "r-axial-4"), plain("J1", "hdr-1x4")],
            {"+12V": ("J1.1", "Q1.1"), "D5": ("U1.15", "R1.1"), "BASE": ("R1.2", "Q1.2"), "GND": ("U1.4", "J1.2")},
        ),
        # only-pulls-down, both ways of it, and led-stays-dark for one and for more
        circuit(
            [cat("U1", "a3144"), cat("D1", "led-5mm"), plain("R1", "r-axial-4"), plain("J1", "hdr-1x4")],
            {"+5V": ("J1.1", "U1.1"), "GND": ("J1.2", "U1.2", "D1.2"), "OUT": ("U1.3", "R1.1"), "LIT": ("R1.2", "D1.1")},
        ),
        circuit(
            [cat("U1", "a3144"), cat("Q1", "2n2222a"), plain("R1", "r-axial-4"), plain("J1", "hdr-1x4")],
            {"+5V": ("J1.1", "U1.1"), "GND": ("J1.2", "U1.2", "Q1.1"), "OUT": ("U1.3", "R1.1"), "BASE": ("R1.2", "Q1.2")},
        ),
        circuit(
            [dataclasses.replace(cat("D1", "led-5mm"), value="blue"), plain("R1", "r-axial-4"),
             plain("J1", "hdr-1x4")],
            {"+2V": ("J1.1", "R1.1"), "LIT": ("R1.2", "D1.1"), "GND": ("J1.2", "D1.2")},
        ),
        circuit(
            [cat("D1", "led-5mm"), cat("D2", "led-5mm"), cat("D3", "led-5mm"), plain("R1", "r-axial-4"), plain("J1", "hdr-1x4")],
            {"+5V": ("J1.1", "R1.1"), "A": ("R1.2", "D1.1"), "B": ("D1.2", "D2.1"), "C": ("D2.2", "D3.1"),
             "GND": ("J1.2", "D3.2")},
        ),
        # output-on-supply both ways, coil-no-diode where it is a COM, and led-no-resistor in an optocoupler
        circuit([cat("U1", "ne555"), plain("J1", "hdr-1x4")],
                {"+5V": ("U1.8", "U1.7", "J1.1"), "GND": ("U1.1", "U1.3", "J1.2")}),
        circuit([cat("U1", "uln2003a"), cat("K1", "srd-12vdc-sl-c"), plain("J1", "hdr-1x4")],
                {"+12V": ("K1.5", "J1.1"), "GND": ("U1.8", "J1.2"), "COIL": ("U1.16", "K1.2"), "IN": ("U1.1", "J1.3")}),
        circuit([cat("U1", "pc817"), plain("J1", "hdr-1x4")],
                {"+5V": ("U1.1", "J1.1"), "GND": ("U1.2", "J1.2")}),
        # leg-open: a resistor, a transistor, half a bus, a knob's end, a player; and a sensor with no supply
        circuit([cat("U1", "arduino-nano"), plain("R1", "r-axial-4"), cat("Q1", "bc547"), cat("U2", "adafruit-bh1750"),
                 cat("RV1", "rv09-pot"), cat("U3", "dfplayer-mini")],
                {"+5V": ("U1.8", "RV1.1", "U3.1"), "GND": ("U1.4", "Q1.3", "U2.3", "U3.13"), "A": ("U1.24", "RV1.2"),
                 "D5": ("U1.17", "R1.1"), "D6": ("U1.18", "Q1.2"), "SDA": ("U1.20", "U2.5"), "D7": ("U1.19", "U3.5")}),
        circuit([cat("U1", "ne555"), plain("C1", "c-disc-p2"), plain("J1", "hdr-1x4")],
                {"+5V": ("U1.8", "U1.4", "J1.1"), "GND": ("U1.1", "C1.2", "J1.2"), "OUT": ("U1.3", "J1.3"), "T": ("U1.2", "C1.1")}),
        # regulator-legs both ways, timer-legs both ways, sensor-no-divider, crystal-no-capacitors, too-many-servos
        circuit([cat("U1", "7805"), cat("U2", "lm317t"), plain("J1", "hdr-1x4")],
                {"+12V": ("U1.3", "U2.1", "J1.1"), "GND": ("U1.2", "J1.2")}),
        # regulator-no-capacitor
        circuit([cat("U1", "ld1117v33"), plain("J1", "hdr-1x4")],
                {"+5V": ("U1.3", "J1.1"), "GND": ("U1.1", "J1.2"), "+3V3": ("U1.2", "J1.3")}),
        circuit([cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("C1", "c-disc-p2"), plain("J1", "hdr-1x4")],
                {"+5V": ("U1.8", "U1.4", "R1.1", "J1.1"), "GND": ("U1.1", "C1.2", "J1.2"), "T": ("U1.2", "U1.6", "R1.2", "C1.1"),
                 "OUT": ("U1.3", "J1.3")}),
        circuit([cat("U1", "ne555"), plain("J1", "hdr-1x4")],
                {"+5V": ("U1.8", "U1.4", "J1.1"), "GND": ("U1.1", "J1.2"), "OUT": ("U1.3", "J1.3"), "THR": ("U1.6", "J1.4")}),
        circuit([cat("U1", "arduino-nano"), cat("R1", "gl5528"), plain("J1", "hdr-1x4")],
                {"+5V": ("U1.8", "R1.1", "J1.1"), "GND": ("U1.4", "J1.2"), "LIGHT": ("U1.24", "R1.2")}),
        circuit([cat("U1", "atmega328p"), cat("Y1", "crystal-hc49us"), plain("J1", "hdr-1x4")],
                {"+5V": ("U1.7", "U1.20", "J1.1"), "GND": ("U1.8", "U1.22", "J1.2"), "X1": ("U1.9", "Y1.1"), "X2": ("U1.10", "Y1.2")}),
        circuit([cat("U1", "arduino-nano"), *(cat(f"M{k}", "servo-header") for k in (1, 2, 3))],
                {"+5V": ("U1.8", "M1.2", "M2.2", "M3.2"), "GND": ("U1.4", "M1.3", "M2.3", "M3.3")}),
        # wrong-display
        circuit([cat("U1", "cd4511"), cat("D1", "sa56-11"), plain("J1", "hdr-1x4")],
                {"+5V": ("U1.16", "J1.1"), "GND": ("U1.8", "J1.2"), "SEG_A": ("U1.13", "D1.7")}),
        circuit([cat("U1", "74ls47"), cat("D1", "sc56-11"), plain("J1", "hdr-1x4")],
                {"+5V": ("U1.16", "J1.1"), "GND": ("U1.8", "J1.2"), "SEG_A": ("U1.13", "D1.7")}),
        # supply-too-high, supply-too-low
        circuit(
            [cat("U1", "arduino-nano"), cat("J1", "servo-header")],
            {"+9V": ("U1.8",), "3V3": ("U1.28", "J1.2"), "GND": ("U1.4", "J1.3")},
        ),
        # load-on-pin, base-no-resistor, pin-reads-no-volts, and a button up to a supply
        circuit(
            [cat("U1", "arduino-nano"), cat("M1", "dc-motor-130"), cat("Q1", "bc547"), cat("RV1", "rv09-pot"),
             cat("SW1", "push-button-panel")],
            {"M": ("U1.11", "M1.1"), "B": ("U1.13", "Q1.2"), "W": ("U1.15", "RV1.2"), "S": ("U1.17", "SW1.1"),
             "+5V": ("U1.8", "SW1.2")},
        ),
        # pin-only-reads, pin-on-flash, and a button with no pull-up
        circuit(
            [cat("U1", "esp32-devkitc"), cat("J1", "servo-header"), cat("J2", "dht22"), cat("SW1", "push-button-panel")],
            {"P": ("U1.9", "J1.1"), "D": ("U1.35", "J2.2"), "S": ("U1.11", "SW1.1"), "GND": ("U1.14", "SW1.2")},
        ),
        # pin-at-start, high and low
        *(wired({"U1": "esp32-devkitc", "R1": "r 10k"}, {"D": ("signal", f"U1.{pin} R1.1"), "X": (side, f"R1.2 U1.{end}")}).document
          for pin, side, end in (("IO12", "power", "3V3"), ("IO0", "ground", "GND"))),
        # signal-too-high-for-part, one pin and several
        circuit(
            [cat("U1", "arduino-nano"), cat("J1", "hc-05"), cat("J2", "nokia-5110")],
            {"RXD": ("U1.9", "J1.2"), "CLK": ("U1.10", "J2.5"), "DIN": ("U1.11", "J2.4"), "CE": ("U1.12", "J2.2")},
        ),
        # part-not-joined, one pin and two
        circuit(
            [cat("U1", "esp32-devkitc"), cat("J1", "ttp223-touch"), cat("U2", "gy-521")],
            {"3V3": ("U1.1", "J1.2", "U2.1"), "GND": ("U1.14", "J1.1", "U2.2")},
        ),
        # no-pin-left: three inputs that read a voltage, and four knobs
        circuit(
            [cat("U1", "raspberry-pi-pico"), *(cat(f"RV{n}", "rv09-pot") for n in range(1, 5))],
            {"ONE": ("U1.20", "RV1.2"), "TWO": ("U1.18", "RV2.2"), "THREE": ("U1.14", "RV3.2")},
        ),
        # the same of an LED and of a button, on ground already
        circuit(
            [cat("U1", "arduino-nano"), cat("D1", "led-5mm"), cat("SW1", "tact-6x6"), plain("R1", "r-axial-4")],
            {"GND": ("U1.4", "R1.1", "SW1.2"), "LOW": ("R1.2", "D1.2")},
        ),
        # single-pin-net, where a button is to be read
        circuit(
            [cat("SW1", "tact-6x6"), plain("R1", "r-axial-4")],
            {"GND": ("R1.1", "SW1.2"), "GO": ("SW1.1",)},
        ),
        # pin-holds-it-off, high and low
        circuit(
            [cat("U1", "pololu-drv8825"), cat("U2", "adafruit-ccs811"), cat("BT1", "battery-9v-clip")],
            {"V+": ("BT1.1", "U1.2", "U2.1"), "GND": ("BT1.2", "U1.4", "U2.3")},
        ),
        # the same of a chip nothing holds those pins in, high and low
        circuit(
            [cat("U1", "74hc595"), cat("U2", "arduino-nano")],
            {"+5V": ("U2.8", "U1.16"), "GND": ("U2.4", "U1.8")},
        ),
        # no-pull-up
        circuit(
            [cat("A1", "arduino-nano"), cat("U1", "ds18b20")],
            {"DATA": ("A1.9", "U1.2"), "+5V": ("A1.8", "U1.3"), "GND": ("A1.7", "U1.1")},
        ),
        # the same of I2C: both wires, and one of them
        circuit(
            [cat("A1", "arduino-nano"), cat("U1", "ds1307")],
            {"SDA": ("A1.14", "U1.5"), "SCL": ("A1.15", "U1.6"), "+5V": ("A1.8", "U1.8"), "GND": ("A1.7", "U1.4")},
        ),
        circuit(
            [cat("A1", "arduino-nano"), cat("U1", "ds1307"), plain("R1", "r-axial-4")],
            {"SDA": ("A1.14", "U1.5", "R1.2"), "SCL": ("A1.15", "U1.6"), "+5V": ("A1.8", "U1.8", "R1.1"),
             "GND": ("A1.7", "U1.4")},
        ),
        # polarity-reversed: an electrolytic, and an LED
        circuit(
            [plain("C1", "c-elec-d5-p2"), plain("R1", "r-axial-4")],
            {"+5V": ("C1.2", "R1.1"), "GND": ("C1.1", "R1.2")},
        ),
        circuit(
            [plain("LED1", "led-5mm"), plain("R1", "r-axial-4")],
            {"+5V": ("LED1.2", "R1.1"), "GND": ("LED1.1", "R1.2")},
        ),
        # pin-roles-incomplete: a pin with no role, and a role on a pin the package lacks
        circuit(
            [dc.replace(cat("U1", "ne555"), pin_roles=_NE555_ROLES[:7]),
             plain("R1", "r-axial-4")],
            {"OUT": ("U1.3", "R1.1"), "GND": ("U1.1", "R1.2")},
        ),
        circuit(
            [dc.replace(cat("U1", "ne555"), pin_roles=(*_NE555_ROLES, ("9", "nc"))),
             plain("R1", "r-axial-4")],
            {"OUT": ("U1.3", "R1.1"), "GND": ("U1.1", "R1.2")},
        ),
        # nc-pin-connected
        circuit(
            [cat("U1", "dht11"), plain("R1", "r-axial-4")],
            {"+5V": ("U1.1", "R1.1"), "DATA": ("U1.3", "R1.2"), "GND": ("U1.4", "R1.2")},
        ),
    ]


#: An NE555's pin roles, pin 1 to 8.
_NE555_ROLES = (
    ("1", "ground"), ("2", "in"), ("3", "out"), ("4", "in"),
    ("5", "passive"), ("6", "in"), ("7", "out"), ("8", "power"),
)

#: The sentences no circuit above produces: a cable's (a system's), a negative supply, and
#: the plural of a chip's open supplies and of the pins left wired beside one -- and of the
#: pins a part has roles for and its package lacks.
_SENTENCES = (
    "U1 has a role for pins 9 and 10, which the package does not have, so it is drawn as a "
    "numbered box.",
    "W1 lands on J2 pin 5, which hdr-1x4 does not have.",
    "U3 pin 4 (VEE) is connected to nothing, so the chip has no supply.",
    "U4 pin 1 (VM) is connected to nothing, so what it drives has no supply.",
    "U1 pins 7 and 20 (VCC) are connected to nothing, so the chip is not powered.",
    "U1 pin 22 (GND) is connected to nothing, while pins 8, 30 and 31 (GND) are. Every "
    "supply pin of a chip is meant to be connected.",
)


def test_every_finding_of_the_circuit_is_translated(translated: str) -> None:
    """The circuit's findings went into the Problems panel and onto the sheet's pin rings as
    the check wrote them, every row English in a Turkish window, while the board's beside
    them were Turkish. One circuit for every rule, and every sentence it says comes out with
    none of its English words left."""
    from perfboard_studio.erc import RULES, run_erc
    from perfboard_studio.ui.engine_text import say_finding

    seen: set[str] = set()
    english: list[str] = []
    messages = [
        (finding.rule, finding.message) for doc in _circuits()
        for finding in run_erc(doc, LOOKUP)  # type: ignore[arg-type]
    ]
    messages += [("", sentence) for sentence in _SENTENCES]
    for rule, message in messages:
        seen.add(rule)
        said = say_finding(message)
        if said == message or _ENGLISH_WORDS.search(said):
            english.append(f"{message!r} -> {said!r}")
    assert english == []
    assert set(RULES) <= seen, set(RULES) - seen


def test_p3_and_p5_sheet_commands_and_free_wire_notes_are_translated(translated: str) -> None:
    """Every loose-wire, paste/duplicate, align/distribute, renumber and label-offset
    description, plus the sheet's dangling-wire notes, translates into Turkish."""
    from perfboard_studio.commands import (
        AddLooseWirePayload,
        AlignSheetPayload,
        DeleteLooseWiresPayload,
        ExtendLooseWirePayload,
        PasteSheetPart,
        PasteSheetPayload,
        RenumberPartsPayload,
        ReshapeLooseWirePayload,
    )
    from perfboard_studio.model import SheetNote
    from perfboard_studio.schematic import build_schematic

    result = persist.deserialize_document(EXAMPLE.read_text(encoding="utf-8"))
    bus = CommandBus(
        result.document,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(result.document)),
    )
    said: list[str] = []

    def run(kind: str, payload: object) -> None:
        outcome = bus.dispatch(kind, payload)
        assert outcome.ok, f"{kind} failed: {outcome.code} {outcome.message}"
        said.append(outcome.description)

    run("part.add", AddPartPayload(ref="R30", footprint_id="r-axial-3"))
    run("part.add", AddPartPayload(ref="R31", footprint_id="r-axial-3"))
    run("part.add", AddPartPayload(ref="R32", footprint_id="r-axial-3"))
    by_ref = {p.ref: p.id for p in bus.document.parts}
    run(
        "symbol.move",
        MoveSymbolsPayload(
            placements=(
                SymbolPlacement(id=by_ref["R30"], at=Point2(10.16, 10.16)),
                SymbolPlacement(id=by_ref["R31"], at=Point2(30.48, 20.32)),
                SymbolPlacement(id=by_ref["R32"], at=Point2(50.80, 30.48)),
            )
        ),
    )
    run(
        "symbol.move",
        MoveSymbolsPayload(
            placements=(
                SymbolPlacement(
                    id=by_ref["R30"], at=Point2(10.16, 10.16), ref_offset=Point2(2.54, 0.0)
                ),
            ),
            label="Move R30 label on the sheet",
        ),
    )

    # P3 loose-wire commands + 1-wire and 2-wire drawing notes.
    run(
        "sheet.loose.add",
        AddLooseWirePayload(
            path=(Point2(10.16, 10.16), Point2(20.32, 10.16)), pin=NetNode("R30", "1")
        ),
    )
    run(
        "sheet.loose.add",
        AddLooseWirePayload(path=(Point2(40.64, 10.16), Point2(50.80, 10.16))),
    )
    loose_ids = tuple(w.id for w in bus.document.sheet_loose_wires)
    said.extend(build_schematic(bus.document, LOOKUP).notes)
    run(
        "sheet.loose.reshape",
        ReshapeLooseWirePayload(
            id=loose_ids[0], path=(Point2(10.16, 10.16), Point2(25.40, 10.16))
        ),
    )
    run(
        "sheet.loose.extend",
        ExtendLooseWirePayload(
            id=loose_ids[0], path=(Point2(10.16, 10.16), Point2(30.48, 10.16))
        ),
    )
    run("sheet.loose.delete", DeleteLooseWiresPayload(ids=(loose_ids[1],)))
    said.extend(build_schematic(bus.document, LOOKUP).notes)
    run("sheet.loose.delete", DeleteLooseWiresPayload(ids=(loose_ids[0],)))

    # P5 paste, duplicate, align/distribute, and renumber.
    pasted = PasteSheetPart(
        source_ref="R30",
        footprint_id="r-axial-3",
        value="10k",
        at=Point2(10.16, 40.64),
    )
    run("sheet.paste", PasteSheetPayload(parts=(pasted,)))
    run("sheet.paste", PasteSheetPayload(parts=(pasted, pasted)))
    run(
        "sheet.paste",
        PasteSheetPayload(
            notes=(SheetNote(id="n1", kind="text", at=Point2(0.0, 0.0), to=Point2(0.0, 0.0), text="A"),)
        ),
    )
    run("sheet.paste", PasteSheetPayload(parts=(pasted,), label="Duplicate on the sheet"))

    ids3 = (by_ref["R30"], by_ref["R31"], by_ref["R32"])
    for mode in ("left", "right", "top", "bottom", "distribute-h", "distribute-v"):
        run("sheet.align", AlignSheetPayload(mode=mode, ids=ids3))

    run("part.renumber", RenumberPartsPayload(mapping=((by_ref["R30"], "R90"),)))
    run(
        "part.renumber",
        RenumberPartsPayload(mapping=((by_ref["R30"], "R91"), (by_ref["R31"], "R92"))),
    )

    untranslated = [sentence for sentence in said if say(sentence) == sentence]
    assert untranslated == [], untranslated


def test_a_circuit_block_is_called_what_its_window_calls_it() -> None:
    """A built-in one in the window's language; one somebody saved as they typed it, even
    where the word is one the catalogue knows."""
    from perfboard_studio.snippets import BUILTIN_SNIPPETS
    from perfboard_studio.ui import i18n
    from perfboard_studio.ui.snippetsdialog import block_name

    before = i18n.language()
    try:
        for lang in ("tr", "zh"):
            i18n.set_language(lang)
            for block in BUILTIN_SNIPPETS:
                said = say(f"Insert circuit block '{block.name}' (5 parts)")
                assert block_name(block) in said
            assert "Power" in say("Insert circuit block 'Power' (2 parts)")
    finally:
        i18n.set_language(before)


def test_a_measure_has_its_decimal_comma_in_turkish_and_a_name_keeps_its_point() -> None:
    from perfboard_studio.ui.engine_text import say_finding
    from perfboard_studio.ui.i18n import language, set_language

    text = "J1 asks for at least 4.5 V at VCC, and 3.3V gives it 3.3 V: it may not work."
    was = language()
    try:
        set_language("tr")
        said = say_finding(text)
        assert "4,5 V" in said and "3,3 V" in said and "3.3V" in said
        set_language("zh")
        assert "4.5 V" in say_finding(text)
    finally:
        set_language(was)


def test_what_a_gerber_export_left_out_is_translated(translated: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from perfboard_studio import gerber_export
    from perfboard_studio.model import WireConductor

    monkeypatch.setattr(gerber_export._HalfGridBoard, "astar_route", lambda self, request: None)
    doc = persist.deserialize_document(EXAMPLE.read_text(encoding="utf-8")).document
    doc = dataclasses.replace(
        doc,
        components=(*doc.components[1:], dataclasses.replace(doc.components[0], footprint_id="nothing-9")),
        conductors=(
            WireConductor(id="w1", kind="insulated-wire", side="bottom", path=(HoleCoord(2, 2), HoleCoord(5, 7))),
            WireConductor(id="w2", kind="insulated-wire", side="bottom", path=(HoleCoord(2, 2), HoleCoord(500, 7))),
        ),
    )
    said = gerber_export.build_fab_board(doc, footprint_lookup()).warnings
    assert len(said) == 3
    assert [line for line in said if say(line) == line] == []
