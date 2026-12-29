"""Tests for the MCP surface (src/perfboard_studio/mcp/).

Almost all of it exercises ``BoardSession`` directly rather than through a client. That
is deliberate and is why the session exists as its own module: a test that stands up a
stdio server is testing the transport, and every failure worth catching here is about
what the tools DO -- whether an agent's edit really went through the command bus,
whether a refusal comes back as data instead of an exception, whether the board an agent
is told about is the board it has.

The three claims this file is organised around:

  EVERY MUTATION GOES THROUGH THE BUS (PLAN.md Sec 8.1). If a tool wrote to the document
  directly, undo would silently stop working for the agent while still working for the
  user, and the two would be editing different histories of the same board.

  A REFUSAL IS AN ANSWER. Locked parts, off-board holes, diagonal solder traces: an
  agent has to be able to try something and be told no, with a code it can branch on.
  Only genuinely malformed input (an unparseable hole, an unknown ref) raises.

  THE WHOLE WORKFLOW WORKS. test_an_agent_can_take_a_blank_board_to_a_build_guide is the
  M6 exit criterion, and it is the test that would notice if any of the pieces stopped
  fitting together.

The one test that touches the protocol layer checks the two things only it can: that the
tools are registered and that the module logs to stderr, since a stray byte on stdout
corrupts the stdio protocol and produces a baffling, unrelated error at the client.
"""

from __future__ import annotations

import dataclasses
import errno
import itertools
import json
import os
from pathlib import Path

import pytest

from perfboard_studio.autoroute import holes_to_avoid
from perfboard_studio.geometry import format_hole, holes_under_line, parse_hole
from perfboard_studio.mcp.session import BoardSession, SessionError, new_board
from perfboard_studio.model import ComponentInstance, HoleCoord, WireConductor

from .test_gl import requires_offscreen_gl

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN = REPO_ROOT / "tools" / "diffcheck" / "golden" / "ne555.perf"

#: The first four bytes of every PNG file.
PNG_MAGIC = bytes.fromhex("89504e47")
NETLIST = REPO_ROOT / "examples" / "ne555-astable.net"


@pytest.fixture
def session() -> BoardSession:
    return BoardSession(document=new_board(cols=24, rows=16))


@pytest.fixture
def loaded() -> BoardSession:
    board = BoardSession()
    assert board.open_document(str(GOLDEN))["ok"]
    return board


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def test_status_answers_where_the_board_stands(loaded: BoardSession) -> None:
    status = loaded.get_status()

    assert status["components"] == 8
    assert status["schematic_nets"] == 7
    assert status["drc"]["errors"] == 0
    assert status["unrouted_connections"] > 0
    assert status["undo_depth"] == 0


def test_board_info_gives_the_corner_addresses(session: BoardSession) -> None:
    """An agent reasoning about where to put things needs the extents in the same
    language every other tool speaks."""
    info = session.get_board_info()
    assert info["top_left_hole"] == "A1"
    assert info["bottom_right_hole"] == "X16"


def test_a_component_reports_the_hole_each_pin_sits_in(loaded: BoardSession) -> None:
    part = loaded.get_component("U1")
    assert part["ref"] == "U1"
    assert len(part["pins"]) == 8
    assert all(isinstance(pin["hole"], str) for pin in part["pins"])


def test_asking_for_a_part_that_is_not_there_says_which_ones_are(loaded: BoardSession) -> None:
    with pytest.raises(SessionError) as err:
        loaded.get_component("R99")
    assert "R99" in str(err.value)
    assert "U1" in str(err.value)


def test_schematic_nets_and_board_connections_are_different_questions(
    loaded: BoardSession,
) -> None:
    """The whole basis of LVS. An API that conflated them would make the tool unable to
    answer the only question that matters before soldering."""
    assert len(loaded.get_nets()) == 7

    connections = loaded.get_net_connections("GND")
    assert connections["net"] == "GND"
    assert connections["connected"] is False  # Nothing is routed on the fixture.
    assert connections["remaining_connections"]


def test_the_footprint_library_is_searchable(session: BoardSession) -> None:
    assert len(session.list_footprints()) > 50
    dips = session.list_footprints("dip")
    assert dips and all("dip" in str(entry["id"]) for entry in dips)


# ---------------------------------------------------------------------------
# Editing, through the bus
# ---------------------------------------------------------------------------


def test_every_edit_lands_on_the_undo_stack(session: BoardSession) -> None:
    """If a tool wrote to the document directly this would still "work" -- and undo
    would silently stop working for the agent while still working for the user."""
    session.place_component(ref="R1", footprint_id="r-axial-4", hole="C3")
    session.move_component("R1", "F5")
    session.rotate_component("R1", 90)

    assert len(session.history()) == 3
    session.undo()
    assert session.get_component("R1")["rotation"] == 0
    session.undo()
    assert session.get_component("R1")["anchor"] == "C3"


def test_redo_puts_it_back(session: BoardSession) -> None:
    session.place_component(ref="R1", footprint_id="r-axial-4", hole="C3")
    session.move_component("R1", "F5")
    session.undo()
    assert session.get_component("R1")["anchor"] == "C3"
    assert session.redo()["ok"]
    assert session.get_component("R1")["anchor"] == "F5"


def test_undo_on_an_empty_stack_is_refused_rather_than_raising(session: BoardSession) -> None:
    result = session.undo()
    assert result["ok"] is False
    assert result["code"] == "nothing-to-undo"


def test_an_off_board_placement_comes_back_as_a_refusal(session: BoardSession) -> None:
    """dispatch()'s contract is that it never raises for bad input, and this surface
    depends on it: an agent has to be able to try something and be told no."""
    result = session.place_component(ref="R1", footprint_id="r-axial-4", hole="Z14")

    assert result["ok"] is False
    assert result["code"]
    assert session.get_status()["components"] == 0


def test_a_locked_part_refuses_to_move(session: BoardSession) -> None:
    session.place_component(ref="J1", footprint_id="hdr-1x2", hole="C3")
    session.set_component_locked("J1", True)

    result = session.move_component("J1", "H8")

    assert result["ok"] is False
    assert result["code"] == "component-locked"


def test_a_diagonal_solder_trace_is_refused(session: BoardSession) -> None:
    """Solder spans the 0.6 mm orthogonal pad gap and not the 1.7 mm diagonal one. The
    command knows that; the tool must not be able to talk it out of it."""
    result = session.add_solder_trace(["C3", "D4"])
    assert result["ok"] is False


def test_an_orthogonal_solder_trace_is_accepted_with_a_spine(session: BoardSession) -> None:
    result = session.add_solder_trace(["C3", "D3", "E3", "F3"], spine_gauge_mm=0.6)
    assert result["ok"], result
    conductor = session.document.conductors[0]
    assert conductor.kind == "solder-trace-wired"
    assert conductor.spine is not None and conductor.spine.gauge == 0.6


def test_an_unparseable_hole_says_what_one_looks_like(session: BoardSession) -> None:
    with pytest.raises(SessionError) as err:
        session.place_component(ref="R1", footprint_id="r-axial-4", hole="banana")
    assert "A1" in str(err.value)


def test_an_unknown_footprint_points_at_the_library(session: BoardSession) -> None:
    with pytest.raises(SessionError) as err:
        session.place_component(ref="R1", footprint_id="not-a-part", hole="C3")
    assert "list_footprints" in str(err.value)


def test_an_invalid_rotation_is_rejected(session: BoardSession) -> None:
    session.place_component(ref="R1", footprint_id="r-axial-4", hole="C3")
    with pytest.raises(SessionError):
        session.rotate_component("R1", 45)


@pytest.mark.parametrize("entry", ["R1", {"ref": "R1", "at": "C7", "rotation": "a quarter"},
                                   {"ref": "R1", "at": "C7", "rotation": 90.9},
                                   {"ref": "R1", "at": "C7", "rotation": None}])
def test_a_placement_that_is_not_one_says_what_one_looks_like(session: BoardSession, entry: object) -> None:
    """The placements are plain objects no schema checks, so what is in them is looked at here:
    a rotation in words came back as Python's own complaint about int(), and 90.9 as 90."""
    assert session.add_part("R1", "r-axial-5")["ok"]
    with pytest.raises(SessionError, match=r"placement needs|Rotation must be"):
        session.place_parts([entry])  # type: ignore[list-item]


def test_naming_a_net_that_does_not_exist_lists_the_ones_that_do(loaded: BoardSession) -> None:
    with pytest.raises(SessionError) as err:
        loaded.add_wire("C3", "C7", net="NOT_A_NET")
    assert "GND" in str(err.value)


def test_a_wire_bends_where_it_is_told_and_comes_back_with_its_id(loaded: BoardSession) -> None:
    """`via` is where a wire TURNS, not where it is soldered: the path is the two ends and
    the corners between, which is what the router lays along the grid. The id comes back
    with the result, and get_board_info lists the wire by it -- before this a wire joining
    no pin appeared in no tool's output at all."""
    added = loaded.add_wire("A1", "D5", via=["A5"], net="GND")
    assert added["ok"], added
    wire = next(c for c in loaded.document.conductors if c.id == added["id"])
    assert wire.path == (HoleCoord(0, 0), HoleCoord(0, 4), HoleCoord(3, 4))
    assert wire.side == "bottom"

    listed = next(c for c in loaded.get_board_info()["conductors"] if c["id"] == added["id"])
    assert listed == {
        "id": added["id"],
        "kind": "insulated-wire",
        "net": "GND",
        "side": "bottom",
        "path": ["A1", "A5", "D5"],
    }

    trace = loaded.add_solder_trace(["A10", "A11"])
    assert trace["ok"] and trace["id"] in {c.id for c in loaded.document.conductors}
    # Two-hole wires are what they always were.
    assert loaded.add_wire("B1", "B4")["ok"]


def test_a_corner_repeated_by_mistake_is_refused_rather_than_laid(loaded: BoardSession) -> None:
    """A hole that follows itself is a segment of no length -- a `via` that repeated an end
    -- and the command says so instead of storing a wire with a bend that is not there."""
    refused = loaded.add_wire("A1", "A5", via=["A1"])
    assert refused["ok"] is False and refused["code"] == "repeated-hole"
    assert "A1" in refused["message"]


def test_a_top_jumper_and_every_wire_on_a_solderless_breadboard_go_on_top() -> None:
    """The window's own rule. A wire left on the default bottom of a solderless breadboard
    was a not-on-breadboard error the moment an agent laid it, whatever its kind; a
    solderable breadboard IS soldered underneath, so its wires keep the bottom."""
    from perfboard_studio.breadboard import breadboard, hole_name, pattern_board

    perfboard = BoardSession(document=new_board(cols=24, rows=16))
    jumper = perfboard.add_wire("C3", "C9", kind="top-jumper")
    assert next(c for c in perfboard.document.conductors if c.id == jumper["id"]).side == "top"

    for board, side in (
        (breadboard("400"), "top"),
        (pattern_board("solderable-breadboard", 30, 20), "bottom"),
    ):
        on = BoardSession(document=dataclasses.replace(new_board(cols=30, rows=20), board=board))
        start, end = hole_name(board, HoleCoord(2, 4)), hole_name(board, HoleCoord(8, 6))
        assert start is not None and end is not None
        wire = on.add_wire(start, end)
        assert wire["ok"], wire
        assert next(c for c in on.document.conductors if c.id == wire["id"]).side == side
        assert not [v for v in on.run_drc()["violations"] if v["rule"] == "not-on-breadboard"]


def test_conductors_are_deleted_by_id_all_or_none_in_one_undo_step(loaded: BoardSession) -> None:
    first = loaded.add_wire("A1", "A5")["id"]
    second = loaded.add_solder_trace(["A10", "A11", "A12"])["id"]
    depth = len(loaded.history())

    refused = loaded.delete_conductors([first, "cond-nowhere"])
    assert refused["ok"] is False and refused["code"] == "conductor-not-found"
    assert {first, second} <= {c.id for c in loaded.document.conductors}

    assert loaded.delete_conductors([first, second])["ok"]
    assert not {first, second} & {c.id for c in loaded.document.conductors}
    assert len(loaded.history()) == depth + 1
    loaded.undo()
    assert {first, second} <= {c.id for c in loaded.document.conductors}

    with pytest.raises(SessionError):
        loaded.delete_conductors([])


def test_a_part_goes_to_the_solder_side_and_a_locked_one_refuses(session: BoardSession) -> None:
    session.place_component(ref="R1", footprint_id="r-axial-4", hole="C3")
    assert session.set_component_side("R1")["ok"]
    r1 = session.get_component("R1")
    assert (r1["side"], r1["mirrored"]) == ("bottom", True)
    assert session.set_component_side("R1", "top")["ok"]
    r1 = session.get_component("R1")
    assert (r1["side"], r1["mirrored"]) == ("top", False)
    with pytest.raises(SessionError):
        session.set_component_side("R1", "under")

    session.set_component_locked("R1", True)
    refused = session.set_component_side("R1")
    assert refused["ok"] is False and refused["code"] == "component-locked"
    assert session.get_component("R1")["side"] == "top"


def test_parts_can_be_placed_on_the_solder_side(session: BoardSession) -> None:
    assert session.place_component(ref="R1", footprint_id="r-axial-4", hole="C3", side="bottom")["ok"]
    r1 = session.get_component("R1")
    assert (r1["side"], r1["mirrored"]) == ("bottom", True)
    # Mirrored alone is the original engine's meaning: the pins reflected, the body on top.
    assert session.place_component(ref="R5", footprint_id="r-axial-4", hole="C16", mirrored=True)["ok"]
    r5 = session.get_component("R5")
    assert (r5["side"], r5["mirrored"]) == ("top", True)

    session.add_part("R2", "r-axial-4")
    session.add_part("R3", "r-axial-4")
    placed = session.place_parts(
        [{"ref": "R2", "at": "C8", "side": "bottom"}, {"ref": "R3", "at": "C12"}]
    )
    assert placed["ok"], placed
    r2, r3 = session.get_component("R2"), session.get_component("R3")
    assert (r2["side"], r2["mirrored"]) == ("bottom", True)
    assert (r3["side"], r3["mirrored"]) == ("top", False)

    session.add_part("R4", "r-axial-4")
    with pytest.raises(SessionError):
        # "false" is a non-empty string; read as truthy it would mirror the part.
        session.place_parts([{"ref": "R4", "at": "J3", "mirrored": "false"}])


def test_a_drc_finding_names_the_parts_and_the_copper_it_is_about(session: BoardSession) -> None:
    """A finding is only useful to an agent if it can act on it: the parts by the reference
    every tool takes, the copper by the id delete_conductors takes."""
    session.place_component(ref="R1", footprint_id="r-axial-4", hole="C3")
    session.place_component(ref="R2", footprint_id="r-axial-4", hole="C3")
    trace = session.add_solder_trace(["J1", "J2"])["id"]
    session.add_wire("I1", "K2", kind="bare-wire")

    violations = session.run_drc()["violations"]
    overlap = next(v for v in violations if set(v.get("components", [])) == {"R1", "R2"})
    assert overlap["severity"] in ("error", "warning")
    assert any(trace in v.get("conductor_ids", []) for v in violations)
    # Absent rather than empty when a rule names nothing, like every optional field here.
    assert all(v.get("components", ["x"]) and v.get("conductor_ids", ["x"]) for v in violations)


# ---------------------------------------------------------------------------
# The planners
# ---------------------------------------------------------------------------


def test_autoroute_commits_as_one_undo_step_and_never_hides_a_failure(
    loaded: BoardSession,
) -> None:
    result = loaded.autoroute()

    assert result["ok"] and result["committed"]
    assert result["routed"] > 0
    assert "unrouted_detail" in result  # Present even when empty: PLAN.md Sec 13.
    assert len(result["unrouted_detail"]) == result["unrouted"]
    assert len(loaded.history()) == 1

    loaded.undo()
    assert loaded.get_status()["conductors"] == 0


def test_autoroute_without_a_netlist_is_refused_with_a_reason(session: BoardSession) -> None:
    result = session.autoroute()
    assert result["ok"] is False
    assert result["code"] == "no-netlist"


def test_autoroute_clears_stale_copper_first_exactly_as_the_gui_does(
    session: BoardSession,
) -> None:
    """An agent that leaves stranded copper and re-routes has to get the same board a
    user does -- the GUI clears strays before planning, so this must too.

    Stale is a claim test, not a geometry one: a conductor is stale when the island it
    sits in no longer holds two pins of the net it says it implements. The wire below
    says VCC and reaches one VCC pin, which is exactly the shape of what a moved part
    leaves behind.
    """
    session.import_netlist(str(NETLIST))
    session.place_component(ref="R1", footprint_id="r-axial-4", hole="C3")
    added = session.add_wire("C3", "I3", kind="bare-wire", net="VCC")
    assert added["ok"]
    stranded = session.document.conductors[0].id
    assert session.get_status()["stale_conductors"] == 1

    result = session.autoroute()

    assert result["stale_removed"] == 1
    assert stranded not in {c.id for c in session.document.conductors}


def test_removing_stale_copper_counts_it_in_words(session: BoardSession) -> None:
    """The undo label read "Remove 1 stale conductor(s)": it says one or several as English
    does, and the window says either in Turkish."""
    from perfboard_studio.ui.engine_text import say
    from perfboard_studio.ui.i18n import language, set_language

    session.import_netlist(str(NETLIST))
    session.place_component(ref="R1", footprint_id="r-axial-4", hole="C3")
    assert session.add_wire("C3", "I3", kind="bare-wire", net="VCC")["ok"]
    session.remove_stale_conductors()
    label = session.undo()["undone"]
    assert label == "Remove 1 stale conductor"
    before = language()
    set_language("tr")
    try:
        assert say(label) == "Eskimiş 1 iletkeni kaldır"
        assert say("Remove 3 stale conductors") == "Eskimiş 3 iletkeni kaldır"
    finally:
        set_language(before)


def test_optimize_placement_can_report_without_touching_the_board(
    loaded: BoardSession,
) -> None:
    before = [c["anchor"] for c in loaded.list_components()]

    result = loaded.optimize_placement(seed=3, apply=False)

    assert result["committed"] is False
    assert result["moves"]
    assert [c["anchor"] for c in loaded.list_components()] == before


def test_optimize_placement_applies_as_one_undo_step(loaded: BoardSession) -> None:
    before = [c["anchor"] for c in loaded.list_components()]

    result = loaded.optimize_placement(seed=3)

    assert result["committed"] and result["ok"]
    assert [c["anchor"] for c in loaded.list_components()] != before
    assert len(loaded.history()) == 1
    loaded.undo()
    assert [c["anchor"] for c in loaded.list_components()] == before


# ---------------------------------------------------------------------------
# Verification and output
# ---------------------------------------------------------------------------


def test_drc_and_lvs_come_back_as_data_not_prose(loaded: BoardSession) -> None:
    drc = loaded.run_drc()
    assert set(drc) == {"ok", "errors", "warnings", "violations"}
    assert all({"rule", "severity", "message", "holes"} <= set(v) for v in drc["violations"])

    lvs = loaded.run_lvs()
    assert lvs["schematic_nets"] == 7
    assert lvs["opens"] > 0  # Nothing routed yet, and it says so rather than pretending.


def test_an_agent_is_told_its_circuit_is_wrong_before_anything_is_placed(
    session: BoardSession,
) -> None:
    """A 555 from the catalog with VCC on nothing: LVS has nothing to say about a design
    with no board, and would pass it once placed. ERC answers here, in the design."""
    assert session.add_part("U1", "", part="ne555")["ok"]
    assert session.add_part("R1", "r-axial-3", "1k")["ok"]
    assert session.add_part("C1", "c-disc-p2", "100n")["ok"]
    session.create_net("OUT", "signal", ["U1.3", "R1.1"])
    session.create_net("GND", "ground", ["U1.1", "C1.2", "R1.2"])

    erc = session.run_erc()
    assert erc["ok"] is True
    # One error, and warnings that nothing brings power onto this board and that C1's other leg
    # is open with it -- true of this circuit, and not what this test is about.
    assert erc["errors"] == 1 and erc["warnings"] == 2
    assert [f["rule"] for f in erc["findings"] if f["severity"] == "warning"] == ["no-power-entry", "leg-open"]
    (finding,) = [f for f in erc["findings"] if f["rule"] == "supply-unconnected"]
    assert finding == {
        "rule": "supply-unconnected",
        "severity": "error",
        "message": "U1 pin 8 (VCC) is connected to nothing, so the chip is not powered.",
        "parts": ["U1"],
        "pins": ["U1.8"],
        "nets": [],
    }
    assert session.get_status()["erc"] == {"errors": 1, "warnings": 2}

    session.create_net("+9V", "power", ["U1.8", "U1.4", "C1.1"])
    erc = session.run_erc()
    assert erc["errors"] == 0
    assert [f["rule"] for f in erc["findings"]] == ["no-power-entry"]


def test_ok_means_the_call_ran_and_never_the_verdict(loaded: BoardSession) -> None:
    """``ok: false`` is this API's word for "refused", matching CommandBus.dispatch. It
    read on ``run_lvs`` as "the board matches the schematic", so an unrouted board came
    back looking like a tool that had failed -- and an agent that branches on ``ok`` would
    stop rather than read the opens it asked for. The verdict has its own name now.
    """
    lvs = loaded.run_lvs()
    assert lvs["ok"] is True
    assert lvs["matches_schematic"] is False  # nothing is routed yet
    assert lvs["opens"] > 0

    assert loaded.run_drc()["ok"] is True

    loaded.autoroute()
    routed = loaded.run_lvs()
    assert routed["ok"] is True
    assert routed["matches_schematic"] is True


def test_generating_a_guide_writes_nothing_unless_asked(loaded: BoardSession) -> None:
    """Asking "is this buildable" should not scatter four files through a project."""
    result = loaded.generate_guide()
    assert result["ok"] and result["written"] == []
    assert result["part_steps"] == 8
    assert any(w["code"] == "lvs-open" for w in result["warnings"])


def test_an_agent_can_ask_for_the_guide_in_turkish(loaded: BoardSession) -> None:
    """The language is the BUILDER's, and the builder is not necessarily whoever is driving
    the agent. Codes stay codes -- an agent branches on them -- and the words are Turkish."""
    result = loaded.generate_guide(language="tr")
    assert result["ok"]
    assert "adım" in result["summary"]
    assert result["phases"][0]["title"] == "En alçak parçalar"
    assert any(w["code"] == "lvs-open" for w in result["warnings"])
    assert all("net" in w["message"] for w in result["warnings"] if w["code"] == "lvs-open")


def test_an_agent_can_ask_for_the_guide_in_chinese(loaded: BoardSession) -> None:
    """The same, in Chinese: the codes stay codes, the words are Chinese, and the summary's
    counts are joined with Chinese commas rather than ", "."""
    result = loaded.generate_guide(language="zh")
    assert result["ok"]
    assert "个步骤" in result["summary"]
    assert "，" in result["summary"] and ", " not in result["summary"], result["summary"]
    assert result["phases"][0]["title"] == "最矮的元件"
    assert any(w["code"] == "lvs-open" for w in result["warnings"])


def test_a_guide_language_nobody_wrote_is_refused_not_guessed(loaded: BoardSession) -> None:
    """An agent that asked for German and got English without a word would pass it on as
    German."""
    result = loaded.generate_guide(language="de")
    assert result == {
        "ok": False,
        "code": "unknown-language",
        "message": "A guide can be written in en, tr, zh; 'de' is not one of them.",
    }


@requires_offscreen_gl  # writes step images, so it puts the board through VTK
def test_generating_a_guide_with_a_directory_writes_all_four_files(
    loaded: BoardSession, tmp_path: Path
) -> None:
    loaded.autoroute()

    result = loaded.generate_guide(str(tmp_path / "out"))

    written = sorted(Path(p).name for p in result["written"])
    assert written == ["bom.csv", "cut_list.csv", "guide.html", "guide.json"]
    assert "<!doctype html>" in (tmp_path / "out" / "guide.html").read_text(encoding="utf-8")


def test_hole_addresses_are_the_only_coordinate_system_on_this_surface() -> None:
    """An agent that has to convert between two hole encodings will eventually convert
    one of them wrongly, so raw col/row must not leak out of any tool."""
    board = BoardSession()
    board.open_document(str(GOLDEN))
    board.autoroute()

    blob = json.dumps(
        [
            board.get_status(),
            board.list_components(),
            board.get_component("U1"),
            board.get_net_connections("GND"),
            board.run_drc(),
        ]
    )
    assert '"col"' not in blob
    assert '"row"' not in blob


# ---------------------------------------------------------------------------
# Documents and snapshots
# ---------------------------------------------------------------------------


def test_opening_a_document_seeds_the_id_generator_past_what_is_there(
    loaded: BoardSession,
) -> None:
    """A generator starting at 1 would have the first edit refused as a duplicate id --
    which is exactly the bug the GUI hit."""
    result = loaded.place_component(ref="R9", footprint_id="r-axial-4", hole="A15")
    assert result["ok"], result


def test_a_missing_file_is_reported_rather_than_raised_as_a_traceback() -> None:
    board = BoardSession()
    with pytest.raises(SessionError) as err:
        board.open_document("no/such/board.perf")
    assert "Cannot open" in str(err.value)


def test_a_path_argument_is_expanded_the_way_a_shell_would_expand_it(
    loaded: BoardSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``~/board.perf`` is a real thing to type and ``Path("~")`` is a directory called
    "~", so the file landed somewhere nobody could find and re-opening it failed."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    assert loaded.save_document("~/board.perf")["ok"]
    assert (tmp_path / "board.perf").is_file()
    assert not Path("~").exists()

    reopened = BoardSession()
    assert reopened.open_document("~/board.perf")["ok"]


def test_a_binary_file_is_refused_with_a_message_rather_than_a_codec_error(
    tmp_path: Path,
) -> None:
    """The window already says "not UTF-8 text"; these tools raised the codec's error."""
    binary = tmp_path / "board.perf"
    binary.write_bytes(b"\xff\xfe\x00not text\x80")

    with pytest.raises(SessionError, match="not UTF-8"):
        BoardSession().open_document(str(binary))
    with pytest.raises(SessionError, match="not UTF-8"):
        BoardSession().import_netlist(str(binary))


def test_an_empty_path_is_refused_rather_than_read_as_the_current_directory() -> None:
    """``Path("")`` is ``Path(".")``, so an empty argument came back as "Cannot open .:
    Permission denied" -- a message about a directory nobody named."""
    board = BoardSession()
    with pytest.raises(SessionError) as err:
        board.open_document("")
    assert "needs a path" in str(err.value)

    with pytest.raises(SessionError) as err:
        board.save_document("   ")
    assert "needs a path" in str(err.value)


def test_save_round_trips_through_the_real_format(loaded: BoardSession, tmp_path: Path) -> None:
    target = tmp_path / "out.perf"
    assert loaded.save_document(str(target))["ok"]

    reopened = BoardSession()
    assert reopened.open_document(str(target))["ok"]
    assert reopened.get_status()["components"] == loaded.get_status()["components"]


def test_a_failed_save_leaves_the_file_it_was_replacing(
    loaded: BoardSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``write_text`` truncates before it writes, so a full disk left a truncated board."""
    target = tmp_path / "board.perf"
    target.write_text("the previous save", encoding="utf-8")

    def disk_full(_descriptor: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "fsync", disk_full)
    with pytest.raises(SessionError, match="Cannot write"):
        loaded.save_document(str(target))

    assert target.read_text(encoding="utf-8") == "the previous save"
    assert [entry.name for entry in tmp_path.iterdir()] == ["board.perf"]


def test_saving_a_never_saved_board_without_a_path_says_so(session: BoardSession) -> None:
    with pytest.raises(SessionError) as err:
        session.save_document()
    assert "needs a path" in str(err.value)


def test_importing_a_netlist_names_the_parts_the_board_does_not_have(
    session: BoardSession,
) -> None:
    result = session.import_netlist(str(NETLIST))

    assert result["ok"] and result["nets"] == 7
    assert sorted(result["missing_components"]) == ["C1", "C2", "J1", "LED1", "R1", "R2", "R3", "U1"]


def test_snapshot_and_restore_are_the_way_out_of_something_drastic(
    loaded: BoardSession,
) -> None:
    loaded.snapshot("good")
    loaded.delete_component("R1")
    assert loaded.get_status()["components"] == 7

    result = loaded.restore("good")

    assert result["ok"]
    assert loaded.get_status()["components"] == 8


def test_restoring_says_that_it_clears_the_undo_stack_and_saves_what_it_replaced(
    loaded: BoardSession,
) -> None:
    """The one surprising thing in this surface, so it is reported rather than
    discovered -- and nothing is lost, because the replaced board is snapshotted too."""
    loaded.snapshot("good")
    loaded.delete_component("R1")

    result = loaded.restore("good")

    assert result["undo_stack_cleared"] is True
    assert result["previous_state_saved_as"] == BoardSession.AUTO_SNAPSHOT
    assert loaded.undo()["ok"] is False
    assert loaded.restore(BoardSession.AUTO_SNAPSHOT)["ok"]
    assert loaded.get_status()["components"] == 7


def test_restoring_a_snapshot_that_does_not_exist_lists_the_ones_that_do(
    loaded: BoardSession,
) -> None:
    loaded.snapshot("alpha")
    result = loaded.restore("beta")
    assert result["ok"] is False
    assert "alpha" in result["message"]


# ---------------------------------------------------------------------------
# The workflow -- M6's exit criterion
# ---------------------------------------------------------------------------


@requires_offscreen_gl  # ends in generate_guide(directory), which renders a step image
def test_an_agent_can_take_a_blank_board_to_a_build_guide(tmp_path: Path) -> None:
    """PLAN.md Sec 11 M6: "a board is designed end to end and a guide produced from
    Claude Code and Antigravity". This is that path, minus the transport.

    It goes: blank board, import the netlist, place the parts the netlist names,
    optimise the placement, route, verify, generate. Every step through the same command
    bus the GUI uses.
    """
    board = BoardSession(document=new_board(cols=30, rows=20))

    imported = board.import_netlist(str(NETLIST))
    assert imported["ok"] and imported["nets"] == 7

    guesses = {"U": "dip-8", "R": "r-axial-4", "C": "c-elec-d5-p2", "J": "hdr-1x2", "L": "led-5mm"}
    for index, ref in enumerate(imported["missing_components"]):
        placed = board.place_component(
            ref=ref,
            footprint_id=guesses.get(ref[0], "r-axial-4"),
            hole=f"{chr(ord('A') + (index % 4) * 6)}{2 + (index // 4) * 6}",
        )
        assert placed["ok"], placed

    assert board.optimize_placement(seed=1)["ok"]
    routed = board.autoroute()
    assert routed["ok"] and routed["unrouted"] == 0

    lvs = board.run_lvs()
    assert lvs["opens"] == 0 and lvs["shorts"] == 0
    assert lvs["matched_nets"] == lvs["schematic_nets"] == 7
    assert board.run_drc()["errors"] == 0

    guide = board.generate_guide(str(tmp_path))
    assert guide["warnings"] == []
    assert guide["part_steps"] == 8
    assert guide["checkpoints"] > 0
    assert (tmp_path / "guide.html").exists()


# ---------------------------------------------------------------------------
# The board itself
#
# get_board_info reported mounting holes and edge connectors that nothing could add, and
# the only way to a different board was new_document, which throws the work away.
# ---------------------------------------------------------------------------


def test_an_agent_can_change_the_board_without_losing_the_work_on_it(session) -> None:
    session.place_component("R1", "r-axial-4", "B2")

    result = session.set_board(cols=30, rows=24, material="FR2")

    assert result["ok"], result
    assert session.document.board.cols == 30
    assert session.document.board.material == "FR2"
    assert [c.ref for c in session.document.components] == ["R1"]


def test_anything_left_out_of_set_board_is_left_alone(session) -> None:
    before = session.document.board

    session.set_board(material="FR2")

    after = session.document.board
    assert after.material == "FR2"
    assert (after.cols, after.rows, after.pitch) == (before.cols, before.rows, before.pitch)


def test_a_board_that_cannot_hold_what_is_on_it_is_refused_with_the_reason(session) -> None:
    """The same answer the window gets from the same command: shrinking a board out from
    under a part is refused, and the refusal names it."""
    session.place_component("R1", "r-axial-4", "T14")

    result = session.set_board(cols=6, rows=6)

    assert result["ok"] is False
    assert "R1" in result["message"]


def test_switching_to_stripboard_changes_what_is_connected(session) -> None:
    """The point of the board type, and the thing an agent cannot see any other way: on
    stripboard the board itself joins the holes along a row."""
    from perfboard_studio.connectivity import extract_physical_nets

    session.place_component("R1", "r-axial-4", "B2")
    session.place_component("R2", "r-axial-4", "H2")
    islands = len(extract_physical_nets(session.document, session.lookup))

    session.set_board(board_type="stripboard", strip_axis="horizontal")

    assert session.document.board.strip_axis == "horizontal"
    assert session.get_board_info()["type"] == "stripboard"
    # Four pins on one row: four islands before, one after, and nobody soldered anything.
    assert islands == 4
    assert len(extract_physical_nets(session.document, session.lookup)) == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [("board_type", "veroboard"), ("material", "FR9"), ("strip_axis", "sideways")],
)
def test_a_value_that_is_not_one_of_the_choices_says_what_they_are(session, field, value) -> None:
    with pytest.raises(SessionError) as err:
        session.set_board(**{field: value})

    assert value in str(err.value)


def test_an_agent_can_add_and_take_back_a_mounting_hole(session) -> None:
    result = session.add_mounting_hole("C3")

    assert result["ok"], result
    assert len(session.document.mounting_holes) == 1
    id_ = session.get_board_info()["mounting_holes"][0]["id"]

    assert session.remove_board_feature(id_)["ok"]
    assert session.document.mounting_holes == ()


def test_an_agent_can_add_an_edge_connector(session) -> None:
    result = session.add_edge_connector("bottom", start=2, count=6)

    assert result["ok"], result
    assert len(session.document.edge_connectors) == 1
    assert len(session.get_board_info()["edge_connectors"][0]["holes"]) == 6


def test_cutting_a_track_needs_a_board_with_tracks(session) -> None:
    """A refusal, not an exception: an agent has to be able to try and be told no."""
    refused = session.cut_track("C3")
    assert refused["ok"] is False
    assert refused["code"] == "not-stripboard"

    session.set_board(board_type="stripboard")
    assert session.cut_track("C3")["ok"]
    assert len(session.document.cuts) == 1


def test_one_delete_covers_all_three_kinds_of_feature(session) -> None:
    """They differ only in which list the id is in, and an agent handed an id by
    get_board_info should not have to work out which kind of thing it named."""
    session.set_board(board_type="stripboard")
    session.add_mounting_hole("C3")
    session.add_edge_connector("bottom", start=2, count=4)
    session.cut_track("F5")
    ids = [
        session.document.mounting_holes[0].id,
        session.document.edge_connectors[0].id,
        session.document.cuts[0].id,
    ]

    for id_ in ids:
        assert session.remove_board_feature(id_)["ok"], id_

    assert not session.document.mounting_holes
    assert not session.document.edge_connectors
    assert not session.document.cuts


def test_an_unknown_feature_id_comes_back_as_a_refusal_listing_the_real_ones(session) -> None:
    session.add_mounting_hole("C3")
    real = session.document.mounting_holes[0].id

    result = session.remove_board_feature("nonsense-1")

    assert result["ok"] is False
    assert result["code"] == "no-such-feature"
    assert real in result["message"]


def test_an_agent_routes_a_stripboard_by_cutting_and_linking(session) -> None:
    """The stripboard router, over MCP. Same planner the window uses, so the two cannot
    produce different boards from the same document."""
    session.set_board(board_type="stripboard", strip_axis="horizontal")
    session.place_component("R1", "r-axial-4", "B2")
    session.place_component("R2", "r-axial-4", "H2")
    session.create_net("IN", pins=["R1.1"])
    session.create_net("OUT", pins=["R2.1"])

    result = session.autoroute()

    assert result["ok"], result
    assert result["cuts"], "two nets share row 2, so the board is shorting them"
    assert result["cut_count"] == len(result["cuts"])
    assert session.run_lvs()["shorts"] == 0


def test_a_stripboard_with_nothing_to_do_reports_the_same_shape_as_one_with_work(
    session,
) -> None:
    """An empty plan used to answer ``cuts: 0, links: 0`` -- integers where a plan that
    did something returns lists. An agent reading ``cuts`` should not have to handle a
    field whose TYPE changes when there happened to be nothing to cut."""
    session.set_board(board_type="stripboard", strip_axis="horizontal")
    session.place_component("R1", "r-axial-4", "B2")
    # One net, one pin: nothing to join, so the planner has no cut and no link to make.
    session.create_net("IN", pins=["R1.1"])

    result = session.autoroute()

    assert result["ok"], result
    assert result["committed"] is False
    assert result["cuts"] == []
    assert result["links"] == []
    assert result["cut_count"] == 0
    assert result["link_count"] == 0


def test_export_pdf_without_a_directory_is_refused_rather_than_writing_two_files(
    loaded: BoardSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server's INSTRUCTIONS promise that nothing writes to disk unless a path is
    named. This wrote board_component_side.pdf and board_solder_side.pdf into whatever
    directory the process was started in, which for a stdio server is somebody's home."""
    monkeypatch.chdir(tmp_path)

    result = loaded.export_pdf()

    assert result["ok"] is False
    assert result["code"] == "no-directory"
    assert list(tmp_path.iterdir()) == []


def test_export_step_without_a_path_is_refused_rather_than_writing_a_file(
    loaded: BoardSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    result = loaded.export_step()

    assert result["ok"] is False
    assert result["code"] == "no-path"
    assert list(tmp_path.iterdir()) == []


def test_export_step_writes_the_board_as_a_named_assembly(
    loaded: BoardSession, tmp_path: Path
) -> None:
    """No GL behind it, so no marker: the engine writes the text. A name without the
    extension gets one, and the answer says what is in the file and which way up it is."""
    result = loaded.export_step(str(tmp_path / "out" / "timer"))

    assert result["ok"] is True
    target = tmp_path / "out" / "timer.step"
    assert result["written"] == [str(target)]
    text = target.read_text(encoding="ascii")
    assert text.startswith("ISO-10303-21;")
    refs = [c["ref"] for c in loaded.list_components()]
    assert result["parts"][0] == "Board"
    assert set(refs) <= set(result["parts"])
    assert result["solids"] == text.count("MANIFOLD_SOLID_BREP(") + text.count("FACETED_BREP(")
    # Every part the 3D view draws is written as its own model.
    assert result["modelled"] == sorted(refs)
    info = loaded.get_board_info()
    assert result["board_mm"][2] == pytest.approx(info["thickness_mm"])
    assert "z = 0" in result["frame"]


# ---------------------------------------------------------------------------
# The protocol layer -- only what nothing else can check
# ---------------------------------------------------------------------------


def test_the_tool_surface_is_registered_and_stays_narrow() -> None:
    """PLAN.md Sec 2 caps the tool count at "~25, deliberately narrow", and every new one
    is supposed to need a justification. A test is what turns that into a decision
    somebody has to make on purpose rather than a number that drifts."""
    import asyncio

    from perfboard_studio.mcp import server

    tools = asyncio.run(server.mcp.list_tools())
    names = {tool.name for tool in tools}

    # Raised from 34 for the netlist group (create_net, connect_pins, disconnect_pins,
    # update_net, delete_net), which is argued at length in server.py's module docstring:
    # without it an agent could place, draw and route but could not state the intent all
    # three are measured against.
    #
    # Raised again from 39 for the board itself: set_board, add_mounting_hole,
    # add_edge_connector, cut_track and one remove_board_feature that covers all three.
    # The asymmetry being fixed is the argument -- get_board_info REPORTED mounting holes
    # and edge connectors that nothing could add, and the only route to a different board
    # size, material or type was new_document, which throws the work away. The five are
    # one delete rather than three for the same reason: they differ only in which list
    # the id is in.
    #
    # And again from 44 for the design: add_part, update_part, delete_part, list_parts,
    # place_parts, unplace_component. The argument is the same shape as the netlist group
    # and is the last one of its kind -- an agent could place, wire, route and verify, and
    # could not DRAW A CIRCUIT, because every route a part had into a document ended in
    # place_component and place_component needs a hole. "Design a 555 astable" therefore
    # meant choosing a layout before the circuit was finished. Six rather than fewer
    # because add/update/delete/list is the irreducible set for a thing an agent creates,
    # place_parts is one command for the whole layout (one per part is one undo press per
    # part), and unplace_component is its inverse and lives on the board side.
    #
    # And 51, for the sheet: render_schematic. This is where PLAN.md Sec 9.2's argument
    # about pictures reaches last and hardest -- render_2d_view and render_3d_view both
    # show COPPER, which is what a circuit was turned INTO, so an agent that has just
    # called connect_pins eleven times has changed the thing this application exists to
    # build and had no way to look at it. One tool rather than a family because the sheet
    # is GENERATED: there is nothing to configure and no stored layout, and the three
    # files the GUI writes all come out of one string, so an agent needs the picture and
    # nothing else.
    #
    # And 52, for list_catalog. list_footprints answers "which packages are there" and
    # nothing about a PART: a TO-92 is a BC547 or a 2N7000 or a 78L05, and which leg is the
    # base is the fact the board depends on. An agent had to know every pinout and pass it
    # as pin_names; the catalog knows them, and placing from it is a parameter on the two
    # tools that already put parts in (part=), not two more tools.
    #
    # And 53, for add_board_label. Everything else a person can put on a board an agent
    # could; a label could not be written, and a label is the one thing on a finished board
    # that says which terminal takes the battery. Removing one is remove_board_feature,
    # which already takes back every other thing added to the board by id.
    #
    # And 54, for export_step. check_heights says how tall the build stands and
    # get_board_info how big the board is; nothing put the two together in the form the
    # enclosure is actually drawn in, which is a CAD program reading STEP. One file, one
    # verb, composed from nothing else here.
    #
    # And 55, for run_erc. run_drc and run_lvs both judge the BOARD, and LVS takes the
    # netlist as the truth: an agent that drew a 555 with its VCC on nothing got a clean
    # LVS and a guide for a dead board. Not a field on run_lvs, because it answers on a
    # design with nothing placed -- which is when an agent drawing a circuit asks -- and
    # LVS has nothing to say there but "unplaced".
    #
    # And 57, for two inverses (issue #8). delete_conductors: add_wire and add_solder_trace
    # had no way back but undo, which reaches the last step only, and reroute and
    # remove_stale_conductors take only copper that claims a net or stopped serving one.
    # mirror_component: the solder side, one key for a person and unreachable for an agent;
    # not a flag on rotate_component, which would make one call two undo steps. Everything
    # else the issue asked for was a parameter -- add_wire's via, mirrored on the two place
    # tools -- or already there: update_part sets a placed part's value. In 0.24
    # set_component_side replaced mirror_component one for one: it reflected the pins and
    # left the body on the component side.
    #
    # And 58, for set_body_clearance (#12), on set_height_limit's argument: a document
    # setting two DRC consumers read -- rule 1 and the placer -- that an agent could
    # otherwise never set, so it would see a board judged by courtyards that a person had
    # chosen to judge by bodies. Not a parameter on set_board: it is not the board, and is
    # kept on the document so that choosing a board again does not lose it.
    #
    # And 59, for update_board_feature: remove_board_feature's pair, one tool for a hole and
    # a connector as that one is. A hole's bore or a connector's start could otherwise only
    # be changed by removing and adding again -- two undo steps and a new id the agent was
    # never told -- while the window changes them in place (mounting-hole.update,
    # edge-connector.update). Not parameters on the add tools: those make a new feature.
    #
    # And 63, for several boards: select_board, add_board, add_cable, get_system_info. Four
    # rather than a `board` argument on fifty board tools, each of which would be a chance to
    # act on the wrong board: one tool puts a board in front and every board tool acts on
    # it, through the same BoardBus the window uses. add_board and add_cable are the two
    # things a system has that a board does not, and get_system_info the one reading that
    # spans the boards -- what each holds, what each cable carries, the system's LVS.
    #
    # And 67, for their inverses: rename_board, remove_board, remove_cable and move_to_board.
    # An agent could add a board and a cable and take neither back but by undo, which reaches
    # the last step only, and could not move a part between boards at all -- while the
    # window does all four, each one command (board.rename, board.delete, cable.delete,
    # component.moveToBoard). move_to_board is not delete + place: that loses the part's id,
    # leaves its copper ending in empty holes, and drops the cable fitted to it. There is no
    # update_cable, because remove_cable and add_cable compose into it.
    #
    # And 68, for add_rail: solder along a stock board's outside finger strip with its
    # bridges, as one step. add_solder_trace reaches a finger by its "A7/L" address too,
    # but a rail and its bridges are several conductors whose spines depend on the board's
    # gaps, and the window's "make this strip a rail" builds the same payload
    # (commands.rail_payload) -- an agent should not have to rebuild it by hand.
    #
    # And 69, for use_stock_board, which add_rail turned out to need: a rail goes on a
    # stock board's outside strip, the strip stands in the board's border, and set_board
    # sets no border, so an agent could lay a rail only on a board someone else had made in
    # the window. One board.applyPreset, as the board chooser dispatches it -- not a
    # parameter on set_board, because a stock board is a product, not a size (the strips and
    # screws arrive with it), and the window keeps the two apart for the same reason.
    #
    # And 70, for merge_nets: net.merge, which the window reaches by drawing a wire or a
    # label between two nets on the sheet. connect_pins refuses a pin another net holds, so
    # an agent could only take pins off one net and put them on the other -- several undo
    # steps, a circuit wrong in between, and what the net declared lost with it.
    #
    # And 72, for arrange_sheet and renumber_parts: sheet.arrange and part.renumber, the
    # two whole-sheet design operations that cannot be composed from any other MCP tools
    # (an agent that built a circuit could render it, but could neither arrange it by
    # functional blocks nor renumber references in reading order as one undo step).
    #
    # And 73, for export_netlist: KiCad (.net) and SPICE (.cir) export in one tool, so an
    # agent that designed a circuit can hand it to a simulator or PCB tool without leaving
    # the server or touching Qt/GL.
    #
    # And 74, for export_gerber: turns the placed perfboard layout into a fab-ready 2-layer
    # Gerber X2 + Excellon drill ZIP (Issue #22), needing neither Qt nor GL.
    assert len(tools) <= 74, f"{len(tools)} tools; see the note in server.py before adding more"
    for critical in ("render_2d_view", "render_3d_view", "snapshot", "restore"):
        assert critical in names, f"{critical} is named in PLAN.md Sec 9.2 as load-bearing"
    assert all(tool.description for tool in tools), "a tool with no description is unusable"


def test_an_agent_can_look_at_the_circuit_and_not_only_at_the_copper(
    loaded: BoardSession,
) -> None:
    """``render_schematic`` returns a real PNG and says what the sheet could not draw.

    The notes travel with the picture on purpose. They are where a pin the netlist names
    and the footprint does not, or a part nothing defines, is recorded -- an agent reading
    only the image would be reading a drawing of a circuit nobody has, which is the thing
    ``SchematicDrawing`` keeps the field to prevent.
    """
    png, meta = loaded.render_schematic(px_per_mm=4)

    assert png[:4] == PNG_MAGIC, "that is not a PNG"
    assert meta["parts"] > 0
    assert meta["width_px"] > 0 and meta["height_px"] > 0
    assert isinstance(meta["notes"], list)


def test_a_part_the_library_does_not_have_can_still_be_placed(loaded: BoardSession) -> None:
    """An agent holding an odd part is not stuck with the sixty-one.

    The id carries the dimensions, so nothing is installed and nothing is stored: the board
    this places the part on can be saved, mailed and opened by somebody else with the same
    part on it.
    """
    result = loaded.place_component("M1", "box-4x2-p1-r3-15x10x8", "C12", value="sensor")
    assert result["ok"], result

    placed = next(c for c in loaded.list_components() if c["ref"] == "M1")
    assert placed["footprint_id"] == "box-4x2-p1-r3-15x10x8"
    # The flag every consumer keys on: an unknown footprint is what the guide warns
    # about and the schematic dashes, and this part is not one.
    assert placed["footprint_known"] is True
    assert len(loaded.get_component("M1")["pins"]) == 8


def test_being_told_a_part_does_not_exist_says_what_to_do_instead(
    loaded: BoardSession,
) -> None:
    """The refusal carries the way out.

    An agent that has just been told a footprint does not exist is about to give up on the
    part, and "describe it by its measurements" is not something it could guess from a list
    of sixty-one names. The grammar lives in the refusal rather than in a tool description
    so it costs nothing until the moment it is the answer.
    """
    with pytest.raises(SessionError) as refusal:
        loaded.place_component("M1", "some-module-nobody-has", "C12")

    message = str(refusal.value)
    assert "list_footprints" in message
    assert "box-<cols>x<rows>" in message, message


def test_every_tool_is_named_in_the_documentation_and_nothing_else_is() -> None:
    """PLAN.md Sec 13's answer to the tool-count risk is a RULE, not a ceiling: every tool
    is tied to a group and a rationale in docs/MCP.md. Nothing measured the rule, so it
    slipped -- `reroute` was registered and undocumented, and the count read forty-four in
    the document and fifty in the plan while the server had fifty. Three numbers in three
    files is what a rule nobody checks decays into.

    Both directions, because they fail differently. A tool missing from the table is one
    nobody had to argue for, which is exactly the drift the cap above exists to prevent.
    A name in the table that no longer exists sends an agent -- the reader this document is
    written for -- after a tool that is not there.
    """
    import asyncio
    import re

    from perfboard_studio.mcp import server

    registered = {tool.name for tool in asyncio.run(server.mcp.list_tools())}

    doc = (REPO_ROOT / "docs" / "MCP.md").read_text(encoding="utf-8")
    rows = doc.split("## The tools", 1)[1].split("## Things worth knowing", 1)[0]
    documented = {
        name
        for line in rows.splitlines()
        if line.startswith("| **")
        for name in re.findall(r"`([a-z_0-9]+)`", line)
    }

    assert documented == registered, (
        f"undocumented: {sorted(registered - documented)}; "
        f"documented but gone: {sorted(documented - registered)}"
    )
    # The count is also stated in prose, in two files, and both are read here rather than
    # trusted: the sentence a person actually reads is the one that went wrong. PLAN.md
    # is kept on the maintainer's machine, out of the repository, so it is read where it is.
    assert f"{len(registered)} tools," in doc
    plan_md = REPO_ROOT / "PLAN.md"
    if plan_md.exists():
        plan = plan_md.read_text(encoding="utf-8")
        assert f"Gerçekleşen: {len(registered)} tool" in plan


def test_nothing_in_the_mcp_package_writes_to_stdout() -> None:
    """On stdio, stdout IS the protocol. One stray print corrupts the stream and the
    client reports something baffling and unrelated -- PLAN.md Sec 9.1's named trap."""
    mcp_dir = REPO_ROOT / "src" / "perfboard_studio" / "mcp"
    for source in mcp_dir.glob("*.py"):
        for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#") or "file=sys.stderr" in stripped:
                continue
            assert not stripped.startswith("print("), f"{source.name}:{number} prints to stdout"


def test_reroute_replaces_the_routing_rather_than_adding_to_it(loaded: BoardSession) -> None:
    """autoroute ADDS; after a part moves that grows the board every time, because the
    copper laid for the old position still joins the right pins and nothing flags it.
    Rerouted, the board holds what routing the moved board from bare lays -- which need not
    be what the first position took, so it is compared with that, not with the first."""
    loaded.autoroute()
    fresh = loaded.get_status()["conductors"]

    loaded.move_component("R1", "A15")
    loaded.autoroute()
    grown = loaded.get_status()["conductors"]
    assert grown > fresh

    result = loaded.reroute()

    moved = BoardSession()
    assert moved.open_document(str(GOLDEN))["ok"]
    moved.move_component("R1", "A15")
    moved.autoroute()
    assert result["ok"] and result["committed"]
    assert result["ripped_up"] > 0
    assert loaded.get_status()["conductors"] == moved.get_status()["conductors"] < grown
    assert loaded.run_lvs()["opens"] == 0


def test_reroute_is_one_undo_step(loaded: BoardSession) -> None:
    loaded.autoroute()
    before = loaded.get_status()["conductors"]
    depth = len(loaded.history())

    loaded.reroute()

    assert len(loaded.history()) == depth + 1
    loaded.undo()
    assert loaded.get_status()["conductors"] == before


def test_reroute_without_a_conductor_wires_its_net_round_the_holes_it_used(
    loaded: BoardSession,
) -> None:
    """`without`: the net of one conductor is wired again, and nothing new runs through or
    lies across the holes it did. The holes come back by address, and the rest of the
    board's copper is not touched."""
    loaded.autoroute()
    board = loaded.document.board
    longest = max(
        (c for c in loaded.document.conductors if c.net_id is not None),
        key=lambda c: len(holes_to_avoid(loaded.document, loaded.lookup, c.id)),
    )
    others = {c.id for c in loaded.document.conductors if c.net_id != longest.net_id}

    result = loaded.reroute(without=longest.id)

    assert result["ok"] and result["committed"], result
    kept = {parse_hole(ref, board) for ref in result["kept_clear"]}
    assert kept
    new = [c for c in loaded.document.conductors if c.net_id == longest.net_id]
    touched = {
        hole
        for conductor in new
        for start, stop in itertools.pairwise(conductor.path)
        for hole in holes_under_line(start, stop)
    }
    assert not touched & kept
    assert others <= {c.id for c in loaded.document.conductors}
    assert loaded.run_lvs()["opens"] == 0


def test_reroute_without_names_what_it_cannot_use(loaded: BoardSession) -> None:
    with pytest.raises(SessionError, match="No conductor 'nope'"):
        loaded.reroute(without="nope")
    added = loaded.add_wire("A1", "A5")
    with pytest.raises(SessionError, match="claims no net"):
        loaded.reroute(without=added["id"])


def test_reroute_without_a_netlist_is_refused(session: BoardSession) -> None:
    result = session.reroute()
    assert result["ok"] is False
    assert result["code"] == "no-netlist"


def test_the_routing_style_changes_which_primitive_is_used(loaded: BoardSession) -> None:
    """A judgement about the builder, per call rather than per session: an agent may want
    the power rails as solder and the signals as wire."""
    solder = BoardSession()
    solder.open_document(str(GOLDEN))
    solder.autoroute(style="solder")
    kinds = {c.kind for c in solder.document.conductors}
    assert not (kinds & {"bare-wire", "insulated-wire"}) or kinds <= {
        "solder-trace", "solder-trace-wired", "insulated-wire"
    }
    assert any(k.startswith("solder-trace") for k in kinds)

    wire = BoardSession()
    wire.open_document(str(GOLDEN))
    wire.autoroute(style="wire")
    assert not any(c.kind.startswith("solder-trace") for c in wire.document.conductors)

    del loaded


def test_an_agent_gets_wires_laid_along_the_grid_unless_it_asks_otherwise() -> None:
    """The window lays wires square to the grid, and an agent's board should come out the
    same as a person's. ``wires="straight"`` is the engine's own default, still reachable."""

    def wires_of(**kwargs: str) -> list[WireConductor]:
        board = BoardSession()
        board.open_document(str(GOLDEN))
        board.autoroute(style="wire", **kwargs)
        return [c for c in board.document.conductors if isinstance(c, WireConductor)]

    def square(conductor: WireConductor) -> bool:
        return all(a.col == b.col or a.row == b.row for a, b in itertools.pairwise(conductor.path))

    grid = wires_of()
    assert grid and all(square(c) for c in grid)
    straight = wires_of(wires="straight")
    assert any(not square(c) for c in straight)


def test_an_agent_can_ask_for_no_wire_at_all() -> None:
    """``crossings="refuse"`` is the builder who wants no wire of any kind: whatever the
    style, what a trace cannot reach comes back unrouted and NAMED, never as wire."""
    board = BoardSession()
    board.open_document(str(GOLDEN))
    result = board.reroute(style="balanced", crossings="refuse")

    assert result["ok"], result
    assert not any(isinstance(c, WireConductor) for c in board.document.conductors)
    assert result["unrouted"] > 0, "the fixture no longer needs a wire anywhere"
    assert result["unrouted"] == len(result["unrouted_detail"])
    for item in result["unrouted_detail"]:
        assert item["reason"], item


def test_an_unknown_way_to_cross_lists_the_real_ones(session: BoardSession) -> None:
    session.import_netlist(str(NETLIST))
    with pytest.raises(SessionError) as err:
        session.autoroute(crossings="tunnel")
    assert all(name in str(err.value) for name in ("hop", "wire", "refuse"))


def test_an_unknown_way_to_lay_wire_lists_the_real_ones(session: BoardSession) -> None:
    session.import_netlist(str(NETLIST))
    with pytest.raises(SessionError) as err:
        session.autoroute(wires="curvy")
    assert "grid" in str(err.value) and "straight" in str(err.value)


def test_an_unknown_routing_style_lists_the_real_ones(session: BoardSession) -> None:
    session.import_netlist(str(NETLIST))
    with pytest.raises(SessionError) as err:
        session.autoroute(style="magic")
    assert "solder" in str(err.value) and "balanced" in str(err.value)


# ---------------------------------------------------------------------------
# Heights: the question a render cannot answer
# ---------------------------------------------------------------------------


def test_check_heights_answers_before_any_limit_is_set(session: BoardSession) -> None:
    """The tallest part decides which enclosure to buy, which is a thing to know BEFORE
    there is an enclosure. So this reports whether or not a limit exists."""
    session.place_component("Q1", "to220", "C3")
    session.place_component("R1", "r-axial-4", "H3")

    heights = session.check_heights()

    assert heights["height_limit_mm"] is None
    assert heights["tallest_ref"] == "Q1"
    assert heights["tallest_mm"] == 20
    assert heights["over_limit"] == []
    assert [p["ref"] for p in heights["parts"]] == ["Q1", "R1"]


def test_check_heights_names_what_is_over_the_limit(session: BoardSession) -> None:
    session.place_component("Q1", "to220", "C3")
    session.place_component("R1", "r-axial-4", "H3")
    assert session.set_height_limit(15.0)["ok"]

    heights = session.check_heights()

    assert heights["height_limit_mm"] == 15.0
    assert heights["over_limit"] == ["Q1"]


def test_a_height_limit_reaches_drc_and_undoes_like_anything_else(
    session: BoardSession,
) -> None:
    session.place_component("Q1", "to220", "C3")
    assert not [v for v in session.run_drc()["violations"] if v["rule"] == "component-too-tall"]

    session.set_height_limit(15.0)
    flagged = [v for v in session.run_drc()["violations"] if v["rule"] == "component-too-tall"]
    assert len(flagged) == 1
    assert "Q1" in flagged[0]["message"]

    session.undo()
    assert session.get_board_info().get("height_limit_mm") is None


def test_check_heights_will_not_let_an_unmeasured_part_read_as_a_pass() -> None:
    """A component whose footprint is not in the library has no height. Saying nothing
    about it would let "over_limit is empty" mean two different things.

    The document is built rather than placed through the session, because the session
    refuses an unknown footprint outright — the only way to hold one is to open a file
    that references it, which is exactly when this matters.
    """
    document = new_board(cols=24, rows=16)
    document = dataclasses.replace(
        document,
        components=(
            ComponentInstance(
                id="cmp-1", ref="R1", value="", footprint_id="r-axial-4",
                anchor=HoleCoord(2, 2), rotation=0, mirrored=False, locked=False,
            ),
            ComponentInstance(
                id="cmp-2", ref="X1", value="", footprint_id="not-a-real-footprint",
                anchor=HoleCoord(8, 2), rotation=0, mirrored=False, locked=False,
            ),
        ),
    )

    heights = BoardSession(document=document).check_heights()

    assert heights["unknown_footprints"] == ["X1"]
    assert [p["ref"] for p in heights["parts"]] == ["R1"]


# ---------------------------------------------------------------------------
# The netlist, without KiCad
#
# Until these existed, import_netlist was the only way a net could enter a document: an
# agent could place parts, draw copper and route, but could not produce the INTENT all
# three are measured against. On a board that never had a schematic there was no
# ratsnest, so nothing for autoroute to route and nothing for run_lvs to check.
# ---------------------------------------------------------------------------


def test_an_agent_can_declare_a_net_and_fill_it(session: BoardSession) -> None:
    session.place_component("R1", "r-axial-5", "C3")
    session.place_component("R2", "r-axial-5", "C8")

    created = session.create_net("GND", "ground", ["R1.1"])
    added = session.connect_pins("GND", ["R2.2"])

    assert created["ok"] and added["ok"], (created, added)
    net = session.get_nets()[0]
    assert (net["name"], net["net_class"]) == ("GND", "ground")
    assert net["pins"] == ["R1.1", "R2.2"]


def test_a_hand_built_netlist_gives_the_ratsnest_something_to_route(
    session: BoardSession,
) -> None:
    """The point of the whole group: with no net there is nothing to route, so a board
    that never had a schematic could not be autorouted at all."""
    session.place_component("R1", "r-axial-5", "C3")
    session.place_component("R2", "r-axial-5", "C8")
    assert session.get_status()["unrouted_connections"] == 0

    session.create_net("SIG", "signal", ["R1.2", "R2.1"])

    assert session.get_status()["unrouted_connections"] == 1
    routed = session.autoroute()
    assert routed["ok"] and routed["routed"] == 1, routed
    assert session.get_status()["unrouted_connections"] == 0


def test_a_pin_that_belongs_to_another_net_is_refused_as_data(session: BoardSession) -> None:
    session.place_component("R1", "r-axial-5", "C3")
    session.create_net("GND", "ground", ["R1.1"])
    session.create_net("+5V", "power")

    result = session.connect_pins("+5V", ["R1.1"])

    assert result["ok"] is False
    assert result["code"] == "pin-in-another-net"
    assert "GND" in result["message"]


def test_a_pin_naming_a_part_that_is_not_placed_yet_is_allowed_and_reported(
    session: BoardSession,
) -> None:
    """Declaring the circuit and then placing what it asks for is a real order of work --
    it is what importing a netlist does -- but an agent that meant U1 and typed U11 needs
    to hear about it now rather than from LVS at the end."""
    result = session.create_net("GND", "ground", ["U11.8"])

    assert result["ok"], result
    assert result["unplaced_pins"] == ["U11"]


def test_a_malformed_pin_raises_rather_than_refusing(session: BoardSession) -> None:
    """The same split the hole parser makes: "did not make sense" is not "no"."""
    with pytest.raises(SessionError, match=r"U1\.8"):
        session.create_net("GND", "ground", ["U1 pin 8"])


def test_disconnecting_a_pin_takes_it_off_and_undoes_as_one_step(
    session: BoardSession,
) -> None:
    session.place_component("R1", "r-axial-5", "C3")
    session.create_net("GND", "ground", ["R1.1", "R1.2"])
    depth = len(session.history())

    removed = session.disconnect_pins("GND", ["R1.1", "R1.2"])

    assert removed["ok"], removed
    assert session.get_nets()[0]["pins"] == []
    assert len(session.history()) == depth + 1
    session.undo()
    assert session.get_nets()[0]["pins"] == ["R1.1", "R1.2"]


def test_merging_a_net_moves_its_pins_and_what_it_declared_in_one_undo_step(
    session: BoardSession,
) -> None:
    session.place_component("R1", "r-axial-5", "C3")
    session.place_component("R2", "r-axial-5", "C8")
    session.create_net("N1", "signal", ["R1.2"], current_a=0.5)
    session.create_net("RESET", "signal", ["R2.1"])
    depth = len(session.history())

    merged = session.merge_nets("N1", into="RESET")

    assert merged["ok"], merged
    assert "Join net N1 into RESET" in merged["description"]
    (net,) = session.get_nets()
    assert (net["name"], net["pins"]) == ("RESET", ["R2.1", "R1.2"])
    assert net["current_a"] == 0.5
    assert len(session.history()) == depth + 1
    session.undo()
    assert [n["name"] for n in session.get_nets()] == ["N1", "RESET"]


def test_a_supply_and_its_ground_are_not_merged(session: BoardSession) -> None:
    session.place_component("R1", "r-axial-5", "C3")
    session.create_net("GND", "ground", ["R1.1"])
    session.create_net("+5V", "power", ["R1.2"])

    result = session.merge_nets("GND", into="+5V")

    assert result["ok"] is False
    assert result["code"] == "two-supplies"
    assert len(session.get_nets()) == 2


def test_merging_into_an_unknown_net_raises_rather_than_refusing(session: BoardSession) -> None:
    """A name that is not a net did not make sense; it is not a "no"."""
    session.create_net("GND", "ground")
    with pytest.raises(SessionError, match="No net called 'VCC'"):
        session.merge_nets("GND", into="VCC")


def test_current_and_voltage_can_only_be_stated_here_and_are_not_erased_by_omission(
    session: BoardSession,
) -> None:
    """No netlist format carries either, and DRC's capacity and creepage rules and the
    guide's wire gauge are all silent without them -- so update_net is their only route
    into a document, and an agent that omits a field has not asked to erase it."""
    session.create_net("+12V", "power")

    session.update_net("+12V", current_a=2.5, voltage_v=12.0)
    assert session.get_nets()[0]["current_a"] == 2.5

    session.update_net("+12V", new_name="+12V rail")
    net = session.get_nets()[0]
    assert (net["name"], net["current_a"], net["voltage_v"]) == ("+12V rail", 2.5, 12.0)

    session.update_net("+12V rail", clear_current=True)
    net = session.get_nets()[0]
    assert net["current_a"] is None and net["voltage_v"] == 12.0


def test_deleting_a_net_keeps_the_copper_and_releases_its_claim(session: BoardSession) -> None:
    session.place_component("R1", "r-axial-5", "C3")
    session.place_component("R2", "r-axial-5", "C8")
    session.create_net("SIG", "signal", ["R1.2", "R2.1"])
    session.autoroute()
    conductors = session.get_status()["conductors"]
    assert conductors > 0

    removed = session.delete_net("SIG")

    assert removed["ok"], removed
    assert session.get_nets() == []
    assert session.get_status()["conductors"] == conductors


def test_an_unknown_net_name_raises_and_lists_the_ones_there_are(
    session: BoardSession,
) -> None:
    session.create_net("GND", "ground")

    with pytest.raises(SessionError, match="GND"):
        session.connect_pins("GROUND", ["R1.1"])


# ---------------------------------------------------------------------------
# The design, before the board
# ---------------------------------------------------------------------------


def test_an_agent_can_draw_a_whole_circuit_before_choosing_a_single_hole(
    session: BoardSession,
) -> None:
    """The thing the tool surface could not do. Every route a part had into a document
    ended in place_component, which needs a hole, so "design a 555 astable" meant choosing
    a layout before the circuit was finished."""
    assert session.add_part("U1", "dip-8", "NE555")["ok"]
    assert session.add_part("R1", "r-axial-3", "10k")["ok"]
    assert session.create_net("DISCH", "signal", ["U1.7", "R1.2"])["ok"]

    assert session.get_status()["components"] == 0
    listed = session.list_parts()["parts"]
    assert [p["ref"] for p in listed] == ["U1", "R1"]
    assert listed[0]["pins"] == [str(n) for n in range(1, 9)]
    assert session.get_nets()[0]["pins"] == ["U1.7", "R1.2"]


def test_place_parts_puts_the_design_on_the_board_in_one_undo_step(
    session: BoardSession,
) -> None:
    session.add_part("R1", "r-axial-3", "10k")
    session.add_part("R2", "r-axial-3", "4k7")

    result = session.place_parts(
        [{"ref": "R1", "at": "C3"}, {"ref": "R2", "at": "C7", "rotation": 90}]
    )

    assert result["ok"], result
    assert session.list_parts()["parts"] == []
    placed = {c["ref"]: c for c in session.list_components()}
    assert placed["R1"]["anchor"] == "C3"
    assert placed["R2"]["rotation"] == 90
    # The value came across; nothing had to be stated twice.
    assert placed["R1"]["value"] == "10k"

    assert session.undo()["ok"]
    assert len(session.list_parts()["parts"]) == 2


def test_unplacing_returns_a_part_to_the_design_with_its_wiring(
    session: BoardSession,
) -> None:
    session.add_part("R1", "r-axial-3", "10k")
    session.create_net("OUT", "signal", ["R1.2"])
    session.place_parts([{"ref": "R1", "at": "C3"}])

    result = session.unplace_component("R1")

    assert result["ok"], result
    assert [p["ref"] for p in session.list_parts()["parts"]] == ["R1"]
    assert session.get_nets()[0]["pins"] == ["R1.2"]


def test_renaming_a_part_carries_its_wiring(session: BoardSession) -> None:
    session.add_part("R1", "r-axial-3")
    session.create_net("OUT", "signal", ["R1.2"])

    assert session.update_part("R1", new_ref="R7")["ok"]

    assert session.get_nets()[0]["pins"] == ["R7.2"]


def test_deleting_a_part_takes_its_connections_and_deleting_a_component_does_not(
    session: BoardSession,
) -> None:
    """The distinction an agent has to be able to act on: off the board, or out of the
    design."""
    session.add_part("R1", "r-axial-3")
    session.add_part("R2", "r-axial-3")
    session.create_net("OUT", "signal", ["R1.2", "R2.1"])
    session.place_parts([{"ref": "R2", "at": "C7"}])

    session.delete_component("R2")
    assert session.get_nets()[0]["pins"] == ["R1.2", "R2.1"], "the schematic still asks for R2"

    session.delete_part("R1")
    assert session.get_nets()[0]["pins"] == ["R2.1"]


def test_a_part_that_is_on_the_board_says_which_tool_takes_it_off(
    session: BoardSession,
) -> None:
    """An agent that reaches for the wrong one has to be told the right one, not just no."""
    session.add_part("R1", "r-axial-3")
    session.place_parts([{"ref": "R1", "at": "C3"}])

    with pytest.raises(SessionError, match="unplace_component"):
        session.delete_part("R1")


def test_a_part_with_a_footprint_the_library_does_not_have_is_refused(
    session: BoardSession,
) -> None:
    with pytest.raises(SessionError, match="list_footprints"):
        session.add_part("R1", "r-axial-99")


def test_place_parts_needs_a_ref_and_an_address_in_every_entry(
    session: BoardSession,
) -> None:
    session.add_part("R1", "r-axial-3")

    with pytest.raises(SessionError, match="ref"):
        session.place_parts([{"ref": "R1"}])
    with pytest.raises(SessionError, match="at least one"):
        session.place_parts([])


def test_an_agent_changes_a_board_feature_in_place(session: BoardSession) -> None:
    """update_board_feature is remove_board_feature's pair: one tool for both kinds, by the
    id get_board_info gave, and only what is given changes."""
    assert session.add_mounting_hole("B2")["ok"]
    assert session.add_edge_connector("bottom", 2, 4)["ok"]
    info = session.get_board_info()
    hole_id = info["mounting_holes"][0]["id"]
    connector_id = info["edge_connectors"][0]["id"]
    assert session.update_board_feature(hole_id, hole="C3", diameter=2.5)["ok"]
    hole = session.document.mounting_holes[0]
    assert (hole.at.col, hole.at.row, hole.diameter) == (2, 2, 2.5)
    assert session.update_board_feature(connector_id, count=6)["ok"]
    assert session.document.edge_connectors[0].count == 6
    refused = session.update_board_feature(hole_id, diameter=7.0, head_diameter=1.0)
    assert refused["ok"] is False
    with pytest.raises(SessionError):
        session.update_board_feature(hole_id, edge="left")
    assert session.update_board_feature("nope")["ok"] is False


# ---------------------------------------------------------------------------
# Copper on both faces (0.25)
# ---------------------------------------------------------------------------


def test_a_nets_face_is_declared_kept_by_omission_and_cleared_explicitly(
    session: BoardSession,
) -> None:
    session.create_net("GND", "ground", preferred_side="top")
    assert session.get_nets()[0]["preferred_side"] == "top"

    session.update_net("GND", current_a=1.0)
    assert session.get_nets()[0]["preferred_side"] == "top"

    session.update_net("GND", preferred_side="bottom")
    assert session.get_nets()[0]["preferred_side"] == "bottom"

    session.update_net("GND", clear_preferred_side=True)
    assert session.get_nets()[0]["preferred_side"] is None

    with pytest.raises(SessionError, match="not a face"):
        session.update_net("GND", preferred_side="up")


def test_a_solder_trace_goes_on_the_face_asked_for_where_the_board_has_pads(
    loaded: BoardSession,
) -> None:
    board = loaded.document.board
    row = board.rows - 1
    holes = [format_hole(HoleCoord(col, row), board) for col in range(board.cols - 3, board.cols)]

    result = loaded.add_solder_trace(holes, side="top")

    assert result["ok"]
    laid = next(c for c in loaded.document.conductors if c.id == result["id"])
    assert laid.side == "top"
    with pytest.raises(SessionError, match="not a face"):
        loaded.add_solder_trace(holes, side="middle")

    loaded.undo()
    assert loaded.set_board(single_sided=True)["ok"]
    refused = loaded.add_solder_trace(holes, side="top")
    assert not refused["ok"] and refused["code"] == "no-copper-on-face"


def test_autoroute_takes_the_faces_and_names_the_vias(loaded: BoardSession) -> None:
    """On lm317-supply GND set to the component side changes face through vias; the NE555's
    goes over on jumpers since #14."""
    with pytest.raises(SessionError, match="not a choice of faces"):
        loaded.autoroute(faces="all")
    assert loaded.open_document(str(REPO_ROOT / "examples" / "lm317-supply.perf"))["ok"]
    if loaded.document.conductors:
        loaded.delete_conductors([c.id for c in loaded.document.conductors])
    loaded.update_net("GND", preferred_side="top")

    result = loaded.autoroute(style="solder")

    assert result["ok"] and result["committed"]
    on_top = [c for c in loaded.document.conductors if c.side == "top"]
    gnd = next(n.id for n in loaded.document.nets if n.name == "GND")
    assert on_top and {c.net_id for c in on_top} == {gnd}
    assert result["vias"]
    for address in result["vias"]:
        hole = parse_hole(address, loaded.document.board)
        assert {c.side for c in loaded.document.conductors if hole in c.path} == {"top", "bottom"}


def test_autoroute_says_when_a_net_is_wired_off_the_face_it_prefers() -> None:
    """Issue #14: GND set to the component side on the shield is wired mostly underneath,
    and the agent is told so, and why: one connection for a pin under J2, three for want of
    a way over the parts -- and that another of J2's pins is reached from the hole beside."""
    board = BoardSession()
    assert board.open_document(str(REPO_ROOT / "examples" / "arduino-io-shield.perf"))["ok"]
    if board.document.conductors:
        board.delete_conductors([c.id for c in board.document.conductors])
    board.update_net("GND", preferred_side="top")

    result = board.autoroute(faces="both")

    assert result["ok"] and result["committed"]
    assert result["face_notes"] == [
        {
            "net": "GND",
            "preferred_side": "top",
            "off_face": 4,
            "connections": 5,
            "reason": "mixed",
            "covered_by": ["J2"],
            "off_covered": 1,
            "reached_beside": ["J2"],
            "message": "GND prefers the component side, but 4 of its 5 connections are wired "
            "on the solder side: 1 because its pins there are under J2, 3 because no clear way "
            "was found for them there. J2.6 is under the body, so its wire ends in the free hole "
            "beside it, and a short lead offcut underneath joins that hole to the pin.",
        }
    ]


def test_autoroute_says_nothing_of_faces_where_every_net_kept_its_own(loaded: BoardSession) -> None:
    if loaded.document.conductors:
        loaded.delete_conductors([c.id for c in loaded.document.conductors])
    loaded.update_net("GND", preferred_side="bottom")
    result = loaded.autoroute(style="solder")
    assert result["ok"] and "face_notes" not in result


def test_autoroute_says_which_pins_a_net_kept_on_its_face_reached_beside_a_body(
    loaded: BoardSession,
) -> None:
    if loaded.document.conductors:
        loaded.delete_conductors([c.id for c in loaded.document.conductors])
    loaded.update_net("GND", preferred_side="top")

    result = loaded.autoroute(style="solder")

    [note] = result["face_notes"]
    assert (note["reason"], note["off_face"], note["covered_by"], note["reached_beside"]) == (
        "kept", 0, [], ["J1"],
    )
    assert note["message"] == (
        "GND is wired on the component side. J1.2 is under the body, so its wire ends in the "
        "free hole beside it, and a short lead offcut underneath joins that hole to the pin."
    )


def test_an_agent_can_put_on_a_stock_board_and_lay_a_rail_on_it(session) -> None:
    """``set_board`` sets no border, and a stock board's strips stand in it: without
    ``use_stock_board`` a rail could be read about and never laid on a board an agent made."""
    refused = session.add_rail("A3/L", "A9/L")
    assert refused["ok"] is False

    result = session.use_stock_board("5x7")
    assert result["ok"], result
    board = session.document.board
    assert (board.cols, board.rows) == (24, 18)
    assert {c.edge for c in session.document.edge_connectors} == {"left", "right"}
    assert len(session.document.mounting_holes) == 4
    fingers = [f for strip in session.get_board_info()["edge_connectors"] for f in strip["fingers"]]
    assert "A3/L" in fingers

    assert session.add_rail("A3/L", "A9/L", bridges=["A3"])["ok"]
    session.undo()
    session.undo()
    assert session.document.edge_connectors == ()


def test_a_stock_board_names_the_sizes_it_is_sold_in() -> None:
    session = BoardSession(document=new_board())
    with pytest.raises(SessionError, match="5 x 7 cm"):
        session.use_stock_board("6 x 6 cm")
    with pytest.raises(SessionError, match="double-sided-fr4"):
        session.use_stock_board("5 x 7 cm", family="plywood")


def test_an_edge_connector_may_have_copper_on_both_faces(session) -> None:
    """The stock boards' strips are plated on both faces; an agent can say so too."""
    session.set_board(single_sided=False)
    assert session.add_edge_connector("bottom", start=2, count=4, face="both")["ok"]
    assert session.document.edge_connectors[0].face == "both"


@requires_offscreen_gl  # ends in generate_guide(directory), which renders a step image
def test_one_board_with_every_face_and_rail_feature_goes_through_every_output(tmp_path) -> None:
    """The seam: a stock board an agent puts on, a net kept on the component side, Auto-wire
    on both faces, a hand-drawn component-side trace changing face at an empty hole, a rail
    with a bridge, and a header turned onto the solder side -- through every reading and
    every file. Each piece has its own tests; this is the one board that holds them all,
    and it is where a rail's ends were found printed as "(col -1, row 2)" and so shown in
    English in the Turkish window."""
    from perfboard_studio.drc import run_drc
    from perfboard_studio.ui.engine_text import finding_text, names_in
    from perfboard_studio.ui.i18n import language, set_language

    session = BoardSession(document=new_board(name="seam"))
    assert session.use_stock_board("7 x 9 cm")["ok"]
    for ref, footprint, hole, value in (
        ("U1", "dip-8", "J8", "NE555"),
        ("R1", "r-axial-3", "P4", "10k"),
        ("R2", "r-axial-3", "P11", "47k"),
        ("C1", "c-elec-d8-p3", "T15", "10u"),
        ("D1", "led-5mm", "X8", "red"),
        ("J1", "hdr-1x4", "E16", "PWR"),
    ):
        assert session.place_component(ref, footprint, hole, value=value)["ok"]
    assert session.set_component_side("J1", "bottom")["ok"]
    for name, pins, extra in (
        ("VCC", ["U1.8", "U1.4", "R1.1", "J1.1"], {"net_class": "power"}),
        ("GND", ["U1.1", "C1.2", "J1.2", "D1.2"], {"net_class": "ground", "preferred_side": "top"}),
        ("TRIG", ["U1.2", "U1.6", "C1.1", "R2.2"], {}),
        ("DIS", ["U1.7", "R1.2", "R2.1"], {}),
        ("OUT", ["U1.3", "J1.3", "D1.1"], {}),
    ):
        assert session.create_net(name, pins=pins, **extra)["ok"]
    routed = session.autoroute(faces="both")
    assert routed["ok"] and not routed.get("failed"), routed
    assert session.add_rail("A3/L", "A9/L", net="VCC", bridges=["A3"])["ok"]
    assert session.add_wire("A3", "C3", kind="insulated-wire", net="VCC")["ok"]
    assert session.add_solder_trace(["Z15", "Z16", "Z17"], side="top")["ok"]
    assert session.add_solder_trace(["Z17", "AA17", "AB17"], side="bottom")["ok"]

    doc = session.document
    assert any(c.side == "top" and c.kind.startswith("solder-trace") for c in doc.conductors)
    assert "Z17" in session._vias()
    lvs = session.run_lvs()
    assert (lvs["shorts"], lvs["opens"]) == (0, 0), lvs
    drc = session.run_drc()
    assert drc["errors"] == 0, drc
    findings = run_drc(doc, session.lookup)
    assert not [v.message for v in findings if "(col " in v.message]
    before = language()
    try:
        for v in findings:
            names = names_in(doc, v.message, v.conductor_ids)
            set_language("en")
            english = finding_text(v.message, names)
            set_language("tr")
            assert finding_text(v.message, names) != english, english
    finally:
        set_language(before)

    for lang in ("en", "tr"):
        assert session.generate_guide(str(tmp_path / lang), language=lang)["ok"]
    turkish = (tmp_path / "tr" / "guide.html").read_text(encoding="utf-8")
    assert "Z17 deliği bir via" in turkish
    assert "A3/L, sol kenarda A3 deliğinin yanındaki parmaktır" in turkish
    assert session.export_step(str(tmp_path / "seam.step"))["ok"]
    assert session.export_pdf(str(tmp_path / "pdf"))["ok"]
    for side in ("top", "bottom"):
        png, _meta = session.render_2d(side=side)
        assert png[:4] == PNG_MAGIC


def test_a_stock_board_is_the_one_the_window_puts_on(loaded: BoardSession) -> None:
    """The same command, payload and document as the window's board chooser, which puts on
    ``suggest_boards``' board through ``preset_payload`` (``MainWindow._use_board``): byte for
    byte, in one undo step -- on a document with parts on it, as the chooser's always has."""
    from perfboard_studio.command import CommandBus, CommandContext
    from perfboard_studio.commands import (
        create_document_id_generator,
        create_standard_registry,
        preset_payload,
    )
    from perfboard_studio.persist import serialize_document
    from perfboard_studio.placer import suggest_boards

    start = loaded.document
    [chosen] = [
        s
        for s in suggest_boards(start.board, [], start.nets, loaded.lookup)
        if s.preset.name == "9 x 15 cm"
    ]
    window = CommandBus(
        start, create_standard_registry(), CommandContext(next_id=create_document_id_generator(start))
    )
    assert window.dispatch("board.applyPreset", preset_payload(chosen.preset, chosen.board)).ok

    depth = len(loaded.bus.history())
    assert loaded.use_stock_board("9 x 15 cm")["ok"]
    assert len(loaded.bus.history()) == depth + 1
    assert serialize_document(loaded.document) == serialize_document(window.document)


def test_the_tool_lists_every_stock_board() -> None:
    """An agent learns the catalogue from the description, so it names every size."""
    import asyncio

    from perfboard_studio.boardfamily import STANDARD_PRESETS
    from perfboard_studio.mcp import server

    [tool] = [t for t in asyncio.run(server.mcp.list_tools()) if t.name == "use_stock_board"]
    for preset in STANDARD_PRESETS:
        assert f"{preset.family}: " in tool.description
        assert preset.name in tool.description


def test_wiring_one_net_again_says_when_it_is_off_the_face_it_prefers() -> None:
    board = BoardSession()
    assert board.open_document(str(REPO_ROOT / "examples" / "arduino-io-shield.perf"))["ok"]
    if board.document.conductors:
        board.delete_conductors([c.id for c in board.document.conductors])
    board.update_net("GND", preferred_side="top")
    first = board.autoroute(faces="both")

    again = board.reroute(nets=["GND"], faces="both")

    assert again["ok"] and again["committed"]
    assert again["face_notes"] == first["face_notes"]


# ---------------------------------------------------------------------------
# Pin roles through the part tools
# ---------------------------------------------------------------------------


def test_a_catalog_part_placed_by_an_agent_carries_its_pin_roles(session: BoardSession) -> None:
    """The roles read from the maker's table reach the part, as its names do, by either door
    into the document; and an agent reading the part back is told them."""
    from perfboard_studio.catalog import catalog_part

    entry = catalog_part("ne555")
    assert entry is not None and entry.pin_roles
    assert session.place_component("U1", "", "C5", part="ne555")["ok"]
    (component,) = session.document.components
    assert component.pin_roles == entry.pin_roles
    assert session.get_component("U1")["pin_roles"] == dict(entry.pin_roles)

    assert session.add_part("U2", "", part="ne555")["ok"]
    (part,) = session.document.parts
    assert part.pin_roles == entry.pin_roles
    assert session.list_parts()["parts"][0]["pin_roles"] == dict(entry.pin_roles)
    (row,) = [r for r in session.list_catalog("ne555") if r["id"] == "ne555"]
    assert row["pin_roles"] == dict(entry.pin_roles)


@pytest.mark.parametrize(
    ("footprint_id", "pin_names"),
    [("hdr-1x8", None), ("", {"1": "A", "2": "B"}), ("dip-8", {})],
    ids=["another-package", "names-given", "names-cleared"],
)
def test_catalog_roles_stay_behind_off_their_own_package_and_names(
    session: BoardSession, footprint_id: str, pin_names: dict[str, str] | None
) -> None:
    """Roles are read for THOSE pins under THOSE names: on another package, or under names
    the agent gave, they would describe leads the part may not have, so it is a numbered
    box -- exactly what it is with no roles at all. Naming the package it already has
    keeps them."""
    assert session.add_part("U1", footprint_id, part="ne555", pin_names=pin_names)["ok"]
    (part,) = session.document.parts
    assert part.pin_roles == ()
    assert "pin_roles" not in session.list_parts()["parts"][0]

    assert session.add_part("U2", "dip-8", part="ne555")["ok"]
    assert session.document.parts[1].pin_roles


def test_roles_an_agent_gives_win_and_are_judged_by_the_command(session: BoardSession) -> None:
    roles = {str(n): "passive" for n in range(1, 9)}
    assert session.add_part("U1", "hdr-1x8", part="ne555", pin_roles=roles)["ok"]
    assert dict(session.document.parts[0].pin_roles) == roles

    refused = session.place_component("U2", "dip-8", "C5", pin_roles={"1": "supply"})
    assert refused["ok"] is False and refused["code"] == "invalid-pin-roles"
    assert "U2" in refused["message"] and "'supply'" in refused["message"]
    with pytest.raises(SessionError, match="pin_roles is a mapping"):
        session.add_part("U3", "dip-8", pin_roles=["ground"])  # type: ignore[arg-type]

    # An explicit {} is "none", even where the catalog has some.
    assert session.place_component("U4", "", "C5", part="ne555", pin_roles={})["ok"]
    assert session.document.components[0].pin_roles == ()


def test_update_part_replaces_or_clears_the_roles_on_and_off_the_board(
    session: BoardSession,
) -> None:
    assert session.add_part("U1", "", part="ne555")["ok"]
    assert session.place_component("U2", "", "C5", part="ne555")["ok"]
    for ref in ("U1", "U2"):
        assert session.update_part(ref, pin_roles={"1": "ground"})["ok"]
        assert session.update_part(ref, value="NE555P")["ok"]  # omitted: left alone
    assert session.document.parts[0].pin_roles == (("1", "ground"),)
    assert session.document.components[0].pin_roles == (("1", "ground"),)
    for ref in ("U1", "U2"):
        assert session.update_part(ref, pin_roles={})["ok"]
    assert session.document.parts[0].pin_roles == ()
    assert session.document.components[0].pin_roles == ()


def test_the_part_tools_name_every_symbol_and_role_the_model_has() -> None:
    """add_part once listed six symbols of eighteen: the lists are written from the model's
    own types now, and this is what notices a tool that stopped saying them."""
    import asyncio
    from typing import get_args

    from perfboard_studio.mcp import server
    from perfboard_studio.model import PartSymbol, PinRole

    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    description = tools["add_part"].description or ""
    for word in (*get_args(PartSymbol), *get_args(PinRole)):
        assert f" {word}," in description or f" {word}." in description, word
    for tool in tools.values():
        assert "<symbols>" not in (tool.description or "")
        assert "<roles>" not in (tool.description or "")
    for name in ("add_part", "place_component", "update_part"):
        assert "pin_roles" in tools[name].inputSchema["properties"], name


def test_arrange_sheet_and_renumber_parts_drive_the_sheet_in_one_undo_step(
    session: BoardSession,
) -> None:
    """``arrange_sheet`` lays out the circuit by functional blocks (whole sheet or subset)
    and ``renumber_parts`` renumbers references in reading order or by explicit mapping,
    each in one undo step."""
    assert session.add_part("U1", "", part="ne555")["ok"]
    assert session.add_part("R30", "r-axial-4", value="10k")["ok"]
    assert session.add_part("R10", "r-axial-4", value="4.7k")["ok"]
    assert session.create_net("VCC")["ok"]
    assert session.connect_pins("VCC", ["U1.8", "R30.1", "R10.1"])["ok"]

    arranged = session.arrange_sheet()
    assert arranged["ok"] and arranged["symbols"] == 3
    assert len(session.system_document.sheet) == 3

    subset = session.arrange_sheet(refs=["R30", "R10"])
    assert subset["ok"]

    with pytest.raises(SessionError, match="No part or component"):
        session.arrange_sheet(refs=["NOPE"])

    # Auto reading-order renumber turns R10/R30 into R1/R2 in one undo step.
    auto = session.renumber_parts()
    assert auto["ok"]
    refs_after = {p.ref for p in session.document.parts}
    assert refs_after == {"U1", "R1", "R2"}
    assert auto["renamed"]

    # Explicit swap/rename works too and carries nets with it.
    explicit = session.renumber_parts({"R1": "R101", "R2": "R102"})
    assert explicit["ok"] and explicit["renamed"] == {"R1": "R101", "R2": "R102"}
    vcc_refs = {
        node.component_ref
        for net in session.document.nets
        if net.name == "VCC"
        for node in net.nodes
    }
    assert vcc_refs == {"U1", "R101", "R102"}

    # One undo restores R1/R2.
    assert session.undo()["ok"]
    assert {p.ref for p in session.document.parts} == {"U1", "R1", "R2"}


def test_render_schematic_supports_paper_page_size_and_title_block(
    loaded: BoardSession,
) -> None:
    """``render_schematic`` accepts ISO A4/A3 framing and an engineering title block,
    refusing unknown page sizes cleanly."""
    png, meta = loaded.render_schematic(
        px_per_mm=4, page_size="a4", title_block=True, revision="Rev B", date="2026-11-27"
    )
    assert png[:4] == PNG_MAGIC
    assert meta["page_size"] == "A4"
    assert meta["title_block"] is True
    assert meta["width_px"] > 0 and meta["height_px"] > 0

    with pytest.raises(SessionError, match="page_size"):
        loaded.render_schematic(page_size="Letter")


def test_export_netlist_returns_text_or_writes_kicad_and_spice(
    loaded: BoardSession, session: BoardSession, tmp_path: Path
) -> None:
    """``export_netlist`` exports KiCad (.net) and SPICE (.cir) either inline or to disk,
    keeps dotted version names intact, refuses empty documents, and rejects bad formats."""
    empty = session.export_netlist()
    assert empty["ok"] is False and empty["code"] == "nothing-to-export"

    kicad_inline = loaded.export_netlist("kicad")
    assert kicad_inline["ok"] is True
    assert kicad_inline["format"] == "kicad"
    assert "(export" in kicad_inline["text"]
    assert kicad_inline["parts"] == 8

    spice_inline = loaded.export_netlist("spice")
    assert spice_inline["ok"] is True
    assert spice_inline["format"] == "spice"
    assert ".end" in spice_inline["text"].lower()

    out_k = loaded.export_netlist("kicad", str(tmp_path / "ne555_v1.2"))
    assert out_k["ok"] is True
    k_path = Path(out_k["written"][0])
    assert k_path.name == "ne555_v1.2.net"
    assert "(export" in k_path.read_text(encoding="utf-8")

    out_s = loaded.export_netlist("spice", str(tmp_path / "ne555_v1.2"))
    assert out_s["ok"] is True
    s_path = Path(out_s["written"][0])
    assert s_path.name == "ne555_v1.2.cir"
    assert s_path.read_text(encoding="utf-8").strip()

    with pytest.raises(SessionError, match="format"):
        loaded.export_netlist("gerber")


def test_export_gerber_writes_fab_zip_and_validates_inputs(
    loaded: BoardSession, session: BoardSession, tmp_path: Path
) -> None:
    """``export_gerber`` refuses missing paths and empty boards, preserves dotted names,
    and writes a fab-ready Gerber X2 + Excellon drill ZIP without touching Qt or GL."""
    import zipfile

    no_path = loaded.export_gerber()
    assert no_path["ok"] is False and no_path["code"] == "no-path"

    empty = session.export_gerber(str(tmp_path / "empty.zip"))
    assert empty["ok"] is False and empty["code"] == "nothing-to-export"

    # Dotted version filename keeps its version suffix and appends .zip.
    result = loaded.export_gerber(str(tmp_path / "ne555_v1.2"))
    assert result["ok"] is True
    out = Path(result["written"][0])
    assert out.name == "ne555_v1.2.zip"
    assert out.is_file()
    assert result["pads"] == 24
    assert result["unrouted_conductors"] == 0
    assert result["bytes"] > 500
    with zipfile.ZipFile(out) as zf:
        assert zf.testzip() is None
        names = set(zf.namelist())
        assert "ne555_v1.2-F_Cu.gtl" in names
        assert "ne555_v1.2-B_Cu.gbl" in names
        assert "ne555_v1.2-Edge_Cuts.gm1" in names
        assert "ne555_v1.2-PTH.drl" in names

    # include_silkscreen=False leaves silkscreen empty.
    no_silk = loaded.export_gerber(str(tmp_path / "nosilk.zip"), include_silkscreen=False)
    assert no_silk["ok"] is True
    with zipfile.ZipFile(Path(no_silk["written"][0])) as zf:
        assert b"D01*" not in zf.read("nosilk-F_Silkscreen.gto")
