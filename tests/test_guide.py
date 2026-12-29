"""Tests for the soldering guide (src/perfboard_studio/guide.py, guide_export.py).

The guide is the output the project exists to produce, and it is the one place where an
engine mistake reaches a person holding a soldering iron. So the tests here are less
about "the function returns something" and more about the three claims PLAN.md Sec 3
makes on its behalf:

  IT SAYS WHERE          -- every placed part and every conductor gets exactly one step,
                            and no step is silently dropped.
  IT SAYS WHICH WAY ROUND -- polarity comes from the registry's own pin NAMES, because no
                            single convention about pin 1 covers an electrolytic (+), an
                            LED (anode) and a diode (cathode) at once. Getting this
                            backwards is the commonest way a finished board is dead, so
                            test_polarity_is_read_from_the_pin_name_not_a_convention
                            pins all three against the real registry.
  IT SAYS HOW TO CHECK    -- every R5' proximity warning DRC raises becomes a specific
                            isolation measurement. That join is the differentiator, and
                            test_every_proximity_risk_becomes_a_measurement is what makes
                            it a fact rather than an intention.

Plus the arithmetic nobody would notice being wrong: the wire cut formula, the trace
resistance quoted back as an expectation, and the phase a check lands in.
"""

from __future__ import annotations

import base64
import csv
import dataclasses
import io
import json
from html import escape
from pathlib import Path

import pytest

from perfboard_studio import persist
from perfboard_studio.autoroute import plan_autoroute
from perfboard_studio.catalog import catalog_part
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import create_document_id_generator, create_standard_registry
from perfboard_studio.connectivity import FootprintLookup, PhysicalPinRef
from perfboard_studio.drc import run_drc, trace_electrical
from perfboard_studio.footprints import footprint_lookup, standard_footprints
from perfboard_studio.geometry import all_pin_holes, format_hole
from perfboard_studio.guide import (
    BARE_WIRE_COLOUR,
    COLOR_BY_NET_CLASS,
    DEFAULT_GUIDE_OPTIONS,
    PHASE_BY_ARCHETYPE,
    PHASE_BY_CONDUCTOR,
    PHASE_TITLES,
    SIGNAL_COLORS,
    TEMPLATE_PAGE_WIDTH_MM,
    ConductorStep,
    Guide,
    GuideOptions,
    PartStep,
    all_checkpoints,
    all_steps,
    build_guide,
    describe,
    document_at_step,
    net_colours,
    step_focus,
    wire_template,
)
from perfboard_studio.guide_export import bom_to_csv, cut_list_to_csv, guide_to_html, guide_to_json
from perfboard_studio.model import (
    Board,
    BodyArchetype,
    ComponentInstance,
    Conductor,
    DocumentMeta,
    HoleCoord,
    MountingHole,
    Net,
    NetClass,
    NetNode,
    PerfDocument,
    SchematicPart,
    SolderTraceConductor,
    SpineSpec,
    WireConductor,
)

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "tools" / "diffcheck" / "golden"
EXAMPLES = Path(__file__).parent.parent / "examples"
REGISTRY: FootprintLookup = footprint_lookup()

BOARD = Board(
    type="pad-per-hole",
    cols=24,
    rows=16,
    pitch=2.54,
    thickness=1.6,
    material="FR4",
    pad_diameter=1.9,
    drill_diameter=0.8,
)


def golden(name: str) -> PerfDocument:
    result = persist.deserialize_document((GOLDEN_DIR / f"{name}.perf").read_text(encoding="utf-8"))
    assert result.ok, result.message
    return result.document


def hole(col: int, row: int) -> HoleCoord:
    return HoleCoord(col=col, row=row)


def component(ref: str, footprint_id: str, anchor: HoleCoord, value: str = "") -> ComponentInstance:
    return ComponentInstance(
        id=f"cmp-{ref}", ref=ref, value=value, footprint_id=footprint_id, anchor=anchor
    )


def net(net_id: str, name: str, net_class: NetClass, pins: tuple[tuple[str, str], ...]) -> Net:
    return Net(
        id=net_id,
        name=name,
        nodes=tuple(NetNode(component_ref=ref, pin=pin) for ref, pin in pins),
        net_class=net_class,
    )


def make_doc(
    components: tuple[ComponentInstance, ...] = (),
    conductors: tuple[Conductor, ...] = (),
    nets: tuple[Net, ...] = (),
    board: Board = BOARD,
    name: str = "test-board",
) -> PerfDocument:
    return PerfDocument(
        meta=DocumentMeta(
            name=name, created="2024-01-01T00:00:00.000Z", modified="2024-01-01T00:00:00.000Z"
        ),
        board=board,
        components=components,
        conductors=conductors,
        nets=nets,
    )


def routed_ne555() -> PerfDocument:
    """The NE555 fixture with the autorouter's output committed.

    A guide for an unrouted board is a legitimate thing to produce and says so in its
    warnings, but it exercises none of the conductor half. This is the realistic input.
    """
    doc = golden("ne555")
    plan = plan_autoroute(doc, REGISTRY)
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    result = bus.dispatch("conductor.addMany", plan.payload())
    assert result.ok, result.message
    return bus.document


# ---------------------------------------------------------------------------
# Nothing is dropped
# ---------------------------------------------------------------------------


def test_every_placed_part_and_every_conductor_gets_exactly_one_step() -> None:
    """A build guide that silently omits a connection is worse than no guide: the user
    follows it to the end and has a board that does not work, with nothing to say which
    part was never covered."""
    doc = routed_ne555()
    guide = build_guide(doc, REGISTRY)

    part_refs = sorted(step.ref for step in all_steps(guide) if isinstance(step, PartStep))
    known = sorted(c.ref for c in doc.components if REGISTRY(c.footprint_id) is not None)
    assert part_refs == known

    conductor_ids = sorted(
        step.conductor_id for step in all_steps(guide) if isinstance(step, ConductorStep)
    )
    assert conductor_ids == sorted(c.id for c in doc.conductors)


def test_a_part_with_an_unknown_footprint_is_named_rather_than_skipped_silently() -> None:
    doc = make_doc(components=(component("X9", "no-such-footprint", hole(3, 3)),))

    guide = build_guide(doc, REGISTRY)

    assert not [step for step in all_steps(guide) if isinstance(step, PartStep)]
    codes = {warning.code for warning in guide.warnings}
    assert "unknown-footprint" in codes
    assert any("X9" in warning.message for warning in guide.warnings)


def test_a_part_still_waiting_in_the_design_is_named_in_the_guide() -> None:
    """A 555 circuit whose 555 was not placed made a guide that looked finished: the chip was in no
    step and not in the parts list, and LVS asks only after the pins that are on the board."""
    doc = routed_ne555()
    assert "not-placed" not in {warning.code for warning in build_guide(doc, REGISTRY).warnings}
    chip = next(c for c in doc.components if c.ref == "U1")
    waiting = SchematicPart(id=chip.id, ref="U1", value=chip.value, footprint_id=chip.footprint_id)
    doc = dataclasses.replace(
        doc, components=tuple(c for c in doc.components if c is not chip), parts=(waiting,))
    guide = build_guide(doc, REGISTRY)
    (said,) = [warning.message for warning in guide.warnings if warning.code == "not-placed"]
    assert "U1" in said
    assert "U1" not in bom_to_csv(guide)


@pytest.mark.parametrize(("board", "strips"), [
    ("nano-relay", "2 × 1x15"), ("ne555-astable", None),
])
def test_the_strips_a_module_plugs_into_are_on_the_list_of_what_to_have(board: str, strips: str | None) -> None:
    doc = persist.parse_document_or_throw((EXAMPLES / f"{board}.perf").read_text(encoding="utf-8"))
    said = [tool for tool in build_guide(doc, REGISTRY).tools if tool.startswith("Female header strips")]
    assert said == ([f"Female header strips for the modules to plug into: {strips}"] if strips else [])


def test_building_the_same_board_twice_gives_the_same_guide() -> None:
    doc = routed_ne555()
    assert build_guide(doc, REGISTRY) == build_guide(doc, REGISTRY)


def test_an_empty_document_produces_a_guide_that_says_so() -> None:
    guide = build_guide(make_doc(), REGISTRY)

    assert guide.total_steps == 0
    codes = {warning.code for warning in guide.warnings}
    assert "no-netlist" in codes
    assert "no-conductors" in codes


# ---------------------------------------------------------------------------
# It says which way round
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("footprint_id", "pin", "must_contain"),
    [
        # The registry names pin 1 '+' here, so the guide says positive at pin 1's hole.
        ("c-elec-d5-p2", "1", "Positive"),
        ("c-elec-d5-p2", "2", "Negative"),
        # ...and names an LED's pin 1 'A', the ANODE -- the opposite meaning for the same
        # pin number. Any rule of the form "pin 1 is the cathode" gets this backwards.
        ("led-5mm", "1", "Anode"),
        ("led-5mm", "2", "Cathode"),
    ],
)
def test_polarity_is_read_from_the_pin_name_not_a_convention(
    footprint_id: str, pin: str, must_contain: str
) -> None:
    doc = make_doc(components=(component("P1", footprint_id, hole(4, 4)),))
    step = next(s for s in all_steps(build_guide(doc, REGISTRY)) if isinstance(s, PartStep))

    assert step.polarity is not None
    at = dict(step.pin_holes)[pin]
    fragment = f"{must_contain}"
    assert fragment in step.polarity
    # The claim is about a specific hole, and the hole has to be the right one.
    section = next(part for part in step.polarity.split("; ") if fragment in part)
    assert format_hole(at) in section


def test_an_unnamed_polarised_part_falls_back_to_the_stated_convention() -> None:
    """A DO-41 diode's pins are unnamed, so the convention has to carry it -- pin 1 is the
    cathode, as this registry and KiCad's own DO-41 both have it. Stated in one place and
    tested, rather than assumed in three."""
    doc = make_doc(components=(component("D1", "d-do41", hole(4, 4)),))
    step = next(s for s in all_steps(build_guide(doc, REGISTRY)) if isinstance(s, PartStep))

    assert step.polarity is not None
    assert "Cathode" in step.polarity
    assert format_hole(dict(step.pin_holes)["1"]) in step.polarity


def test_a_dip_is_oriented_by_pin_one() -> None:
    doc = make_doc(components=(component("U1", "dip-8", hole(3, 3)),))
    step = next(s for s in all_steps(build_guide(doc, REGISTRY)) if isinstance(s, PartStep))

    assert step.polarity is not None and "Pin 1" in step.polarity
    assert "8 pins" in step.span  # Not "pin 1 to pin 8 is N holes apart", which is a diagonal.


@pytest.mark.parametrize(
    ("part", "note"),
    [
        # The LED is what the two-legged meanings were written for, and keeps them.
        ("led-5mm", "Anode (long lead) in C3; Cathode (short lead, flat on the rim) in D3"),
        # A diode's leads are the same length and it has no rim: its band says it.
        ("1n4148", "Cathode (the banded end) in C3; Anode in F3"),
        # Pin 1's notch, not "Anode (long lead)" for an optocoupler's LED or a shift
        # register's input A.
        ("6n137", "Pin 1 (the notched end, marked with a dot) in C3"),
        ("74hc165", "Pin 1 (the notched end, marked with a dot) in C3"),
        ("tl431", "REF in C3; A (anode) in D3; K (cathode) in E3 — check against the part's "
                  "datasheet"),
        # A backlight's A and K, and one side of a switch's contact, are not LED leads.
        ("lcd-1602", None),
        ("tact-6x6", None),
        # + and - without the electrolytic's long lead and stripe.
        ("buzzer-active-12mm", "Positive lead in C3; Negative lead in F3"),
        # A servo plugs in on a cable, and its pin-by-pin list says where + and - go
        # (tests/test_cabled_modules.py): a header pin is not a polarised lead.
        ("servo-header", None),
    ],
)
def test_a_lead_name_means_what_the_part_is(part: str, note: str | None) -> None:
    """"A" is an LED's long lead and also a 74HC165's first input, a tactile switch's
    contact and an LCD's backlight; "Anode (long lead)" was said of every one of them, and
    the DIPs among them were never told where their notch goes."""
    from perfboard_studio.mcp.session import BoardSession, new_board

    session = BoardSession(document=new_board(cols=40, rows=30, name="names"))
    assert session.place_component("", "", "C3", part=part)["ok"]
    step = next(
        s for s in all_steps(build_guide(session.document, REGISTRY)) if isinstance(s, PartStep)
    )
    assert step.polarity == note


def test_a_resistor_has_no_polarity_note() -> None:
    doc = make_doc(components=(component("R1", "r-axial-5", hole(4, 4)),))
    step = next(s for s in all_steps(build_guide(doc, REGISTRY)) if isinstance(s, PartStep))
    assert step.polarity is None


def test_an_axial_part_gets_a_lead_bend_template() -> None:
    doc = make_doc(components=(component("R1", "r-axial-4", hole(4, 4)),))
    step = next(s for s in all_steps(build_guide(doc, REGISTRY)) if isinstance(s, PartStep))

    assert step.bend_template_mm == pytest.approx(4 * BOARD.pitch)
    assert "4 holes apart" in step.span


def test_only_a_part_on_two_wires_is_bent_to_a_pitch() -> None:
    """A two-pin header and a screw terminal were told to have their legs bent to the pitch they come in."""
    bent: dict[str, set[bool]] = {}
    for one in standard_footprints().values():
        if len(one.pins) == 2:
            doc = make_doc(components=(component("X1", one.id, hole(12, 12)),))
            for step in all_steps(build_guide(doc, REGISTRY)):
                if isinstance(step, PartStep):
                    bent.setdefault(one.body.archetype, set()).add(step.bend_template_mm is not None)
    assert {archetype for archetype, said in bent.items() if True in said} == {
        "axial-cylinder", "crystal-hc49", "disc-ceramic", "box-film", "radial-electrolytic", "led-round"}
    assert {"pin-header", "screw-terminal"} <= {archetype for archetype, said in bent.items() if said == {False}}


def test_a_photoresistor_and_a_thermistor_are_bent_and_a_tilt_switch_goes_in_as_it_is() -> None:
    bent = {}
    for known in ("gl5528", "ntc-mf52", "sw-520d"):
        found = catalog_part(known)
        assert found is not None
        doc = make_doc(components=(component("X1", found.footprint_id, hole(4, 4)),))
        (step,) = [s for s in all_steps(build_guide(doc, REGISTRY)) if isinstance(s, PartStep)]
        bent[known] = step.bend_template_mm
    assert bent == {"gl5528": pytest.approx(BOARD.pitch), "ntc-mf52": pytest.approx(BOARD.pitch), "sw-520d": None}


def test_a_multi_pin_part_has_nothing_to_bend_to() -> None:
    doc = make_doc(components=(component("Q1", "to92", hole(4, 4)),))
    step = next(s for s in all_steps(build_guide(doc, REGISTRY)) if isinstance(s, PartStep))
    assert step.bend_template_mm is None


# ---------------------------------------------------------------------------
# Ordering (PLAN.md Sec 7.1)
# ---------------------------------------------------------------------------


def test_parts_are_ordered_shortest_first() -> None:
    """A tall part fitted early stops the board lying flat, and a part that cannot be
    pressed down solders at an angle. That is the whole reason for the phase order."""
    doc = make_doc(
        components=(
            component("J1", "screw-terminal-2", hole(2, 12)),
            component("R1", "r-axial-4", hole(2, 2)),
            component("C1", "c-elec-d8-p3", hole(2, 8)),
            component("U1", "dip-8", hole(10, 2)),
        )
    )
    guide = build_guide(doc, REGISTRY)

    phase_of = {
        step.ref: phase.number
        for phase in guide.phases
        for step in phase.steps
        if isinstance(step, PartStep)
    }
    assert phase_of["R1"] < phase_of["U1"] < phase_of["C1"] < phase_of["J1"]


def test_every_archetype_has_a_phase() -> None:
    """A body type with no phase would fall through to the default and land among the
    connectors, which is a silent way to produce a build order nobody can follow."""
    from typing import get_args

    for archetype in get_args(BodyArchetype):
        assert archetype in PHASE_BY_ARCHETYPE, archetype


def test_every_conductor_kind_has_a_phase() -> None:
    from typing import get_args

    from perfboard_studio.model import ConductorKind

    for kind in get_args(ConductorKind):
        assert kind in PHASE_BY_CONDUCTOR, kind


def test_solder_side_work_comes_after_every_part_and_wires_after_that() -> None:
    doc = routed_ne555()
    guide = build_guide(doc, REGISTRY)

    part_phases = {
        phase.number
        for phase in guide.phases
        for step in phase.steps
        if isinstance(step, PartStep)
    }
    trace_phases = {
        phase.number
        for phase in guide.phases
        for step in phase.steps
        if isinstance(step, ConductorStep) and step.conductor_kind.startswith("solder-trace")
    }
    wire_phases = {
        phase.number
        for phase in guide.phases
        for step in phase.steps
        if isinstance(step, ConductorStep) and step.conductor_kind == "insulated-wire"
    }

    assert max(part_phases) < min(trace_phases)
    assert max(trace_phases) < min(wire_phases)


def test_phase_titles_and_summaries_exist_for_every_phase() -> None:
    guide = build_guide(routed_ne555(), REGISTRY)
    assert [phase.number for phase in guide.phases] == sorted(PHASE_TITLES)
    assert all(phase.title and phase.summary for phase in guide.phases)


# ---------------------------------------------------------------------------
# It says how to check -- the differentiator (PLAN.md Sec 7.5)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fixture", ["dense", "random-07"])
def test_every_proximity_risk_becomes_a_measurement(fixture: str) -> None:
    """PLAN.md Sec 7.5's central claim, as an assertion.

    R5' is the 0.6 mm gap between a solder trace and a neighbouring PIN of another net --
    the commonest way a perfboard build fails. DRC predicts each one; the guide has to
    turn each one into a specific probe, so that the risk the tool foresaw and the
    measurement the user performs come off the same list and cannot drift apart.

    ``random-02`` used to be the second fixture here and is no longer: its one proximity
    finding was two solder runs lying side by side, which the rule stopped reporting --
    see the rule's own docstring, and DIVERGES_FROM_TYPESCRIPT in test_drc.py. random-07
    has four, all of them runs passing pins, which is the case this claim is about.
    """
    doc = golden(fixture)
    proximity = [v for v in run_drc(doc, REGISTRY) if v.rule == "solder-trace-proximity"]
    assert proximity, f"{fixture} was chosen because it has proximity risks"

    guide = build_guide(doc, REGISTRY)
    risk_pairs = {
        (risk.hole, risk.neighbour)
        for step in all_steps(guide)
        if isinstance(step, ConductorStep)
        for risk in step.risks
    }
    check_pairs = {
        check.holes
        for check in all_checkpoints(guide)
        if check.kind == "isolation" and len(check.holes) == 2
    }

    for violation in proximity:
        pair = (violation.holes[0], violation.holes[1])
        assert pair in risk_pairs, f"DRC flagged {pair} and the guide did not mention it"
        assert pair in check_pairs, f"{pair} was mentioned but never turned into a measurement"


def test_a_continuity_check_lands_in_the_phase_that_finishes_its_net() -> None:
    """Checked earlier it would fail for a reason that is not a fault; checked later it is
    buried among a dozen others."""
    doc = routed_ne555()
    guide = build_guide(doc, REGISTRY)

    last_conductor_phase: dict[str, int] = {}
    for phase in guide.phases:
        for step in phase.steps:
            if isinstance(step, ConductorStep):
                last_conductor_phase[step.net_name] = max(
                    last_conductor_phase.get(step.net_name, 0), phase.number
                )

    seen = 0
    for phase in guide.phases:
        for check in phase.checkpoints:
            if check.kind != "continuity":
                continue
            seen += 1
            net_name = check.expected.rsplit(" ", 1)[-1].rstrip(".")
            assert phase.number == last_conductor_phase[net_name]
    assert seen > 0


def test_a_long_trace_gets_a_resistance_expectation_that_matches_drc() -> None:
    """The guide quotes a number back as something to measure, so it had better be the
    same number DRC would print two lines above it."""
    trace = SolderTraceConductor(
        id="cond-1",
        path=tuple(hole(2 + n, 6) for n in range(10)),
        spine=SpineSpec(material="tinned-copper", gauge=0.6),
        kind="solder-trace-wired",
        net_id="n1",
    )
    doc = make_doc(
        components=(component("R1", "r-axial-4", hole(2, 6)),),
        conductors=(trace,),
        nets=(net("n1", "GND", "ground", (("R1", "1"), ("R1", "2"))),),
    )

    guide = build_guide(doc, REGISTRY)
    step = next(s for s in all_steps(guide) if isinstance(s, ConductorStep))
    expected = trace_electrical(trace, BOARD)

    assert step.resistance_ohm == pytest.approx(expected.resistance_ohm)
    check = next(c for c in all_checkpoints(guide) if c.kind == "resistance")
    # Quoted where it lands: this run is 1.2 milliohms, far under what the meter the
    # guide asks for can resolve, so the number belongs in the expectation as context
    # rather than in the title as a target. See test_a_run_below... below.
    assert f"{expected.resistance_ohm * 1000:.1f}" in check.expected


def test_a_run_below_the_meters_resolution_is_asked_for_as_a_short() -> None:
    """The dogfood finding, and the reason `meter_resolution_ohm` exists.

    Every resistance checkpoint the four shipped example boards produce lands between 5.1
    and 6.4 milliohms. The guide's own tool list asks the reader for "a multimeter with a
    continuity buzzer", which resolves 0.1 ohm -- ten to forty times the whole expected
    value. So the tool printed a target and a tolerance band that were both inside the
    instrument's noise, in the list of verification steps that is the entire reason this
    application exists.

    What that meter CAN do is tell a dead short from a joint that is not one, which is
    exactly the failure the check is for: a cold joint reads in ohms, three orders of
    magnitude away, and is unmissable on anything.
    """
    trace = SolderTraceConductor(
        id="cond-1",
        path=tuple(hole(2 + n, 6) for n in range(10)),
        spine=SpineSpec(material="tinned-copper", gauge=0.6),
        kind="solder-trace-wired",
        net_id="n1",
    )
    doc = make_doc(
        components=(component("R1", "r-axial-4", hole(2, 6)),),
        conductors=(trace,),
        nets=(net("n1", "GND", "ground", (("R1", "1"), ("R1", "2"))),),
    )

    guide = build_guide(doc, REGISTRY)
    step = next(s for s in all_steps(guide) if isinstance(s, ConductorStep))
    check = next(c for c in all_checkpoints(guide) if c.kind == "resistance")

    assert step.resistance_ohm is not None
    assert step.resistance_ohm < DEFAULT_GUIDE_OPTIONS.meter_resolution_ohm
    assert "dead short" in check.title
    assert "accept" not in check.expected  # no band inside the noise
    assert "cold joint" in check.expected


def test_a_run_the_meter_can_resolve_still_gets_its_number() -> None:
    """The other branch, and it has to stay reachable: a long PURE solder run -- one where
    a wire spine was declined -- gets into ohms the meter can read, and then the value is
    worth quoting because a run reading well over it is one to go back to."""
    doc = make_doc(
        components=(component("R1", "r-axial-4", hole(0, 6)),),
        conductors=(
            SolderTraceConductor(
                id="cond-1",
                path=tuple(hole(n, 6) for n in range(60)),
                buildup="light",
                net_id="n1",
            ),
        ),
        nets=(net("n1", "GND", "ground", (("R1", "1"), ("R1", "2"))),),
        board=dataclasses.replace(BOARD, cols=60),
    )

    guide = build_guide(doc, REGISTRY)
    step = next(s for s in all_steps(guide) if isinstance(s, ConductorStep))
    check = next(c for c in all_checkpoints(guide) if c.kind == "resistance")

    assert step.resistance_ohm is not None
    assert step.resistance_ohm >= DEFAULT_GUIDE_OPTIONS.meter_resolution_ohm
    assert "end to end" in check.title
    assert "accept" in check.expected


def test_a_short_trace_is_not_worth_probing() -> None:
    """Not every run earns a checkpoint at all. A two-pad trace has nothing to go wrong
    along its length, and a step that always passes is one more thing to read."""
    doc = make_doc(
        components=(component("R1", "r-axial-4", hole(2, 6)),),
        conductors=(
            SolderTraceConductor(id="cond-1", path=(hole(2, 6), hole(3, 6)), net_id="n1"),
        ),
        nets=(net("n1", "GND", "ground", (("R1", "1"), ("R1", "2"))),),
    )
    guide = build_guide(doc, REGISTRY)
    assert not [c for c in all_checkpoints(guide) if c.kind == "resistance"]


def test_the_last_phase_gates_power_on() -> None:
    guide = build_guide(routed_ne555(), REGISTRY)
    closing = guide.phases[-1]

    power = [check for check in closing.checkpoints if check.kind == "power-on"]
    assert len(power) == 1
    assert power[0].blocking
    assert all(check.blocking for check in closing.checkpoints if check.kind == "polarity")


def test_polarised_parts_are_swept_before_power() -> None:
    doc = make_doc(
        components=(
            component("C1", "c-elec-d5-p2", hole(4, 4)),
            component("R1", "r-axial-4", hole(10, 4)),
        )
    )
    guide = build_guide(doc, REGISTRY)

    sweep = next(c for c in all_checkpoints(guide) if c.kind == "polarity")
    assert "C1" in sweep.instruction
    assert "R1" not in sweep.instruction


def test_a_board_with_no_netlist_gets_no_continuity_checks_and_is_told_so() -> None:
    doc = make_doc(
        components=(component("R1", "r-axial-4", hole(2, 2)),),
        conductors=(WireConductor(id="cond-1", path=(hole(2, 2), hole(8, 8))),),
    )
    guide = build_guide(doc, REGISTRY)

    assert not [c for c in all_checkpoints(guide) if c.kind == "continuity"]
    assert "no-netlist" in {w.code for w in guide.warnings}


def test_an_unroutable_board_is_reported_rather_than_described_as_finished() -> None:
    doc = golden("ne555")  # Imported, nothing routed.
    guide = build_guide(doc, REGISTRY)
    assert "lvs-open" in {w.code for w in guide.warnings}


# ---------------------------------------------------------------------------
# The cut list (PLAN.md Sec 7.3)
# ---------------------------------------------------------------------------


def test_cut_length_is_the_path_plus_both_ends() -> None:
    """path + 2 x (board thickness + bend allowance) + 2 x strip. The thickness is in
    there because the wire goes THROUGH the board and turns over on the far side;
    leaving it out is how a cut list produces wires that are each 4 mm short."""
    doc = make_doc(
        components=(component("R1", "r-axial-4", hole(2, 2)),),
        conductors=(
            WireConductor(id="cond-1", path=(hole(2, 2), hole(2, 6)), kind="insulated-wire"),
        ),
    )
    options = GuideOptions(bend_allowance_mm=3.0, strip_length_mm=5.0)
    guide = build_guide(doc, REGISTRY, options)

    cut = guide.cut_list[0]
    assert cut.path_mm == pytest.approx(4 * BOARD.pitch)
    assert cut.cut_mm == pytest.approx(4 * BOARD.pitch + 2 * (1.6 + 3.0) + 2 * 5.0)


def test_bare_wire_is_not_charged_a_stripping_allowance() -> None:
    doc = make_doc(
        conductors=(WireConductor(id="cond-1", path=(hole(2, 2), hole(2, 6)), kind="bare-wire"),),
    )
    guide = build_guide(doc, REGISTRY)

    cut = guide.cut_list[0]
    assert cut.strip_mm == 0.0
    assert cut.insulated is False
    assert cut.cut_mm == pytest.approx(4 * BOARD.pitch + 2 * (1.6 + 3.0))


def _wire_steps(guide: Guide) -> list[ConductorStep]:
    return [step for step in all_steps(guide) if isinstance(step, ConductorStep)]


def test_a_wire_template_is_the_cut_list_length_bent_where_the_holes_are() -> None:
    """The drawing IS the wire: tip to tip it is the cut list's length, its bends are a
    pitch apart where the holes are, and the straightened marks are read off the same
    points. From the solder side it is the mirror image, because that is what a bent wire
    is when it is turned over."""
    import itertools
    import math

    path = (hole(2, 2), hole(6, 2), hole(6, 5))
    for side, sign in (("top", 1), ("bottom", -1)):
        doc = make_doc(
            conductors=(WireConductor(id="cond-1", path=path, kind="insulated-wire", side=side),)
        )
        guide = build_guide(doc, REGISTRY)
        step = _wire_steps(guide)[0]
        template = wire_template(step, guide.board)
        assert template is not None and step.cut is not None
        shape = template.shape
        assert len(shape) == len(path) + 2
        assert sum(math.dist(a, b) for a, b in itertools.pairwise(shape)) == pytest.approx(
            step.cut.cut_mm
        )
        assert template.length_mm == pytest.approx(step.cut.cut_mm)
        assert shape[2][0] - shape[1][0] == pytest.approx(sign * 4 * BOARD.pitch)
        assert template.seen_from == side and not template.turned
        assert template.bends == (1, 2, 3)
        leg = (step.cut.cut_mm - step.cut.path_mm) / 2
        assert [(mark.kind, mark.at_mm) for mark in template.marks] == [
            ("strip", pytest.approx(step.cut.strip_mm)),
            ("through", pytest.approx(leg)),
            ("turn", pytest.approx(leg + 4 * BOARD.pitch)),
            ("through", pytest.approx(leg + 7 * BOARD.pitch)),
            ("strip", pytest.approx(step.cut.cut_mm - step.cut.strip_mm)),
        ]
        inside = [
            0 <= x <= template.width_mm and 0 <= y <= template.height_mm
            for x, y in (*shape, *template.holes)
        ]
        assert all(inside) and template.holes


def test_a_point_a_wire_passes_straight_through_is_not_a_bend() -> None:
    """A hand-laid wire can hold a hole it runs straight through. Marking it would send
    somebody to bend a straight wire; a U-turn, though, is a bend."""
    straight = (hole(2, 2), hole(4, 2), hole(4, 2), hole(7, 2))
    back = (hole(2, 2), hole(6, 2), hole(4, 2))
    doc = make_doc(
        conductors=(
            WireConductor(id="cond-1", path=straight),
            WireConductor(id="cond-2", path=back),
        )
    )
    guide = build_guide(doc, REGISTRY)
    templates = {step.conductor_id: wire_template(step, guide.board) for step in _wire_steps(guide)}
    run, u_turn = templates["cond-1"], templates["cond-2"]
    assert run is not None and u_turn is not None
    assert [mark.kind for mark in run.marks] == ["through", "through"]
    assert len(run.bends) == 2
    assert [mark.kind for mark in u_turn.marks] == ["through", "turn", "through"]


def test_a_wire_template_too_wide_for_the_page_is_turned_and_a_trace_has_none() -> None:
    import dataclasses

    wide = dataclasses.replace(BOARD, cols=90)
    doc = make_doc(
        board=wide,
        conductors=(
            WireConductor(id="cond-1", path=(hole(1, 2), hole(85, 2)), kind="insulated-wire"),
            SolderTraceConductor(id="cond-2", path=(hole(1, 5), hole(2, 5))),
        ),
    )
    guide = build_guide(doc, REGISTRY)
    steps = {step.conductor_id: step for step in _wire_steps(guide)}
    template = wire_template(steps["cond-1"], guide.board)
    assert template is not None and template.turned
    assert template.width_mm < TEMPLATE_PAGE_WIDTH_MM < template.height_mm
    assert wire_template(steps["cond-2"], guide.board) is None


def test_the_guide_ends_with_every_wire_at_one_to_one() -> None:
    """After the lists, one template per wire to cut, each drawn in millimetres of paper
    -- its width in mm IS its viewBox width -- with the ruler that proves the printer kept
    them. And only on screen may a template shrink to fit: printed, it would lie."""
    import re

    from perfboard_studio.guide_export import _STYLE, RULER_MM

    guide = build_guide(routed_ne555(), REGISTRY)
    page = guide_to_html(guide)
    sheet = page[page.index('class="phase templates"'):]
    assert page.index(">Lists<") < page.index('class="phase templates"')
    assert sheet.count('class="tpl"') == len(guide.cut_list)
    assert f'width="{RULER_MM + 2}mm"' in sheet
    drawings = re.findall(r'<svg width="([\d.]+)mm" [^>]*viewBox="[-\d.]+ [-\d.]+ ([\d.]+)', sheet)
    assert len(drawings) == 2 * len(guide.cut_list)
    assert all(width == box for width, box in drawings)
    off_screen = re.sub(r"@media screen \{[^{}]*\{[^{}]*\}\s*\}", "", _STYLE)
    assert off_screen != _STYLE
    assert not re.search(r"\.tpl[^{]*\{[^}]*max-width", off_screen)


def test_every_wire_colour_the_guide_names_has_ink_that_is_called_by_that_name() -> None:
    """One table, two questions: what a stocked colour looks like on paper, and which
    stocked colour a document's own hex is called. Each ink must be called its own name, or
    a wire given exactly our blue would be cut from some other reel."""
    from perfboard_studio.guide import WIRE_INK, stocked_colour

    named = {*COLOR_BY_NET_CLASS.values(), *SIGNAL_COLORS, BARE_WIRE_COLOUR}
    assert named <= WIRE_INK.keys()
    for name, ink in WIRE_INK.items():
        if name != BARE_WIRE_COLOUR:
            assert stocked_colour(ink) == name, (name, ink)


def test_a_wire_s_own_colour_is_the_reel_it_is_cut_from() -> None:
    """The document may give a wire its own colour, which both views draw; the cut list
    named the net's colour instead, so the screen said blue and the bench was told black.
    A hex is the stocked colour it would be called -- CSS orange is orange, though the
    nearest ink to it by RGB is yellow -- a stocked name is itself, any other word is
    printed as written, and a '#' that is no colour is no choice."""
    from perfboard_studio.guide import stocked_colour

    assert stocked_colour(None) is None and stocked_colour("  ") is None
    assert stocked_colour("#ffa500") == "orange"
    assert stocked_colour("#1e90ff") == "blue"
    assert stocked_colour("#8b4513") == "brown"
    assert stocked_colour("#fff") == "white"
    assert stocked_colour(" Red ") == "red"
    assert stocked_colour("gray") == "grey"
    assert stocked_colour("pink") == "pink"
    assert stocked_colour("#12") is None

    insulated = "insulated-wire"
    doc = make_doc(
        components=(component("R1", "r-axial-4", hole(2, 2)),),
        conductors=(
            WireConductor(
                id="cond-1", path=(hole(2, 2), hole(6, 2)), net_id="n-gnd", kind=insulated,
                color="#1e90ff",
            ),
            WireConductor(
                id="cond-2", path=(hole(2, 4), hole(6, 4)), net_id="n-gnd", kind=insulated
            ),
            WireConductor(id="cond-3", path=(hole(2, 6), hole(6, 6)), color="red"),
        ),
        nets=(net("n-gnd", "GND", "ground", (("R1", "1"), ("R1", "2"))),),
    )
    guide = build_guide(doc, REGISTRY)
    colours = {cut.conductor_id: cut.colour for cut in guide.cut_list}
    assert colours == {"cond-1": "blue", "cond-2": "black", "cond-3": BARE_WIRE_COLOUR}
    hookup = next(tool for tool in guide.tools if tool.startswith("Hookup wire"))
    assert "black, blue" in hookup


def test_wire_colours_follow_the_convention_and_are_stable() -> None:
    insulated = "insulated-wire"
    doc = make_doc(
        components=(component("R1", "r-axial-4", hole(2, 2)),),
        conductors=(
            WireConductor(
                id="cond-1", path=(hole(2, 2), hole(6, 2)), net_id="n-gnd", kind=insulated
            ),
            WireConductor(
                id="cond-2", path=(hole(2, 4), hole(6, 4)), net_id="n-vcc", kind=insulated
            ),
            WireConductor(
                id="cond-3", path=(hole(2, 6), hole(6, 6)), net_id="n-sig", kind=insulated
            ),
        ),
        nets=(
            net("n-gnd", "GND", "ground", (("R1", "1"), ("R1", "2"))),
            net("n-vcc", "VCC", "power", (("R1", "1"), ("R1", "2"))),
            net("n-sig", "OUT", "signal", (("R1", "1"), ("R1", "2"))),
        ),
    )
    colors = {cut.net_name: cut.colour for cut in build_guide(doc, REGISTRY).cut_list}

    assert colors["GND"] == "black"
    assert colors["VCC"] == "red"
    assert colors["OUT"] not in ("black", "red")
    assert build_guide(doc, REGISTRY).cut_list == build_guide(doc, REGISTRY).cut_list


def eleven_signal_nets_in_the_order_they_were_made() -> PerfDocument:
    """Eleven signal nets, an insulated wire on each, held in the order they were made:
    net-1 ... net-11. The file writes nets sorted by id -- net-1, net-10, net-11, net-2 --
    so the two orders part at the second net, and the ninth colour of the cycle wraps."""
    return make_doc(
        components=(component("R1", "r-axial-4", hole(10, 2)),),
        conductors=tuple(
            WireConductor(
                id=f"cond-{i}",
                path=(hole(2, i), hole(6, i)),
                net_id=f"net-{i}",
                kind="insulated-wire",
            )
            for i in range(1, 12)
        ),
        nets=tuple(
            net(f"net-{i}", f"S{i}", "signal", (("R1", "1"), ("R1", "2"))) for i in range(1, 12)
        ),
    )


def reopened(doc: PerfDocument) -> PerfDocument:
    """``doc`` as it comes back from its own .perf."""
    result = persist.deserialize_document(persist.serialize_document(doc))
    assert result.ok
    return result.document


def test_a_wire_is_the_colour_the_saved_board_calls_it() -> None:
    """A board built and guided in one session named its wires differently once saved and
    opened again: the colour cycle walked the nets in the order they were made, and the file
    writes them sorted by id. On a 22-net board the cut list printed before saving said
    brown for the OSC1 wire, and the same board reopened said blue."""
    doc = eleven_signal_nets_in_the_order_they_were_made()
    again = reopened(doc)
    assert [n.id for n in again.nets] != [n.id for n in doc.nets], "the orders no longer differ"

    def cut_colours(board: PerfDocument) -> dict[str, str]:
        return {cut.conductor_id: cut.colour for cut in build_guide(board, REGISTRY).cut_list}

    assert cut_colours(doc) == cut_colours(again)
    assert net_colours(doc) == net_colours(again)


def test_bare_wire_is_the_metal_whatever_net_it_is_on_and_its_own_reel() -> None:
    """A bare ground run was cut as "19 mm of black AWG 24": the net's colour is an
    insulation colour, and there is no black bare wire to cut. And the bench list asked for
    "hookup wire in black, red, ..." for colours only the bare runs had been given."""
    doc = make_doc(
        components=(component("R1", "r-axial-4", hole(2, 2)),),
        conductors=(
            WireConductor(id="cond-1", path=(hole(2, 2), hole(6, 2)), net_id="n-gnd"),
            WireConductor(
                id="cond-2", path=(hole(2, 4), hole(6, 4)), net_id="n-sig", kind="insulated-wire"
            ),
        ),
        nets=(
            net("n-gnd", "GND", "ground", (("R1", "1"), ("R1", "2"))),
            net("n-sig", "OUT", "signal", (("R1", "1"), ("R1", "2"))),
        ),
    )
    guide = build_guide(doc, REGISTRY)
    colors = {cut.net_name: cut.colour for cut in guide.cut_list}
    assert colors["GND"] == BARE_WIRE_COLOUR
    assert colors["OUT"] == SIGNAL_COLORS[0]

    hookup = [tool for tool in guide.tools if tool.startswith("Hookup wire")]
    bare = [tool for tool in guide.tools if tool.startswith("Bare tinned copper wire")]
    assert len(hookup) == len(bare) == 1
    assert SIGNAL_COLORS[0] in hookup[0] and "black" not in hookup[0]
    assert "Wire strippers" in guide.tools

    only_bare = make_doc(conductors=(WireConductor(id="cond-1", path=(hole(2, 2), hole(6, 2))),))
    tools = build_guide(only_bare, REGISTRY).tools
    assert not any(tool.startswith("Hookup wire") for tool in tools)
    assert "Wire strippers" not in tools


def test_a_spine_is_listed_as_wire_to_cut_too() -> None:
    doc = make_doc(
        conductors=(
            SolderTraceConductor(
                id="cond-1",
                path=tuple(hole(2 + n, 6) for n in range(8)),
                kind="solder-trace-wired",
                spine=SpineSpec(material="tinned-copper", gauge=0.6),
            ),
        ),
    )
    guide = build_guide(doc, REGISTRY)

    assert len(guide.spine_list) == 1
    assert guide.spine_list[0].pads == 8
    assert any("Tinned copper wire" in tool for tool in guide.tools)


def test_the_tool_list_only_mentions_what_the_board_needs() -> None:
    no_wire = build_guide(
        make_doc(components=(component("R1", "r-axial-4", hole(2, 2)),)), REGISTRY
    )
    assert not any("Wire strippers" in tool for tool in no_wire.tools)

    with_wire = build_guide(
        make_doc(
            conductors=(
                WireConductor(id="cond-1", path=(hole(2, 2), hole(8, 2)), kind="insulated-wire"),
            )
        ),
        REGISTRY,
    )
    assert any("Wire strippers" in tool for tool in with_wire.tools)


def test_the_iron_runs_cooler_on_phenolic_board() -> None:
    """FR-2's pads lift under sustained heat, which is the same fact DRC rule R5'' exists
    for. The guide has to say so where someone will read it."""
    fr4 = build_guide(make_doc(board=BOARD), REGISTRY)
    fr2 = build_guide(make_doc(board=dataclasses.replace(BOARD, material="FR2")), REGISTRY)

    assert fr2.iron.temperature_c < fr4.iron.temperature_c
    assert fr2.iron.max_dwell_s < fr4.iron.max_dwell_s
    assert "lift" in fr2.iron.note


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


def test_html_is_self_contained() -> None:
    """It has to open from a USB stick, on a phone, in a room with no wifi, in five
    years. Every external reference is a way for that to stop being true."""
    html = guide_to_html(build_guide(routed_ne555(), REGISTRY))

    for forbidden in ("http://", "https://", "<script src", "<link ", "@import", "url("):
        assert forbidden not in html, f"guide HTML reaches outside itself: {forbidden}"


def test_html_carries_every_step_and_check_as_a_tickable_item() -> None:
    guide = build_guide(routed_ne555(), REGISTRY)
    html = guide_to_html(guide)

    boxes = html.count('type="checkbox"')
    # Phase 0's own checks and tasks are rendered too, so the count is steps + checks +
    # tasks exactly.
    tasks = sum(len(phase.tasks) for phase in guide.phases)
    assert tasks == 2  # cut the board, mark A1
    assert boxes == guide.total_steps + guide.checkpoint_count + tasks
    assert "localStorage" in html


def test_a_printed_guide_has_boxes_to_tick_and_no_heading_left_alone() -> None:
    """The sheet beside the iron: its boxes were hidden on paper, a phase's heading could be
    the last line of a page, and every picture stood under its words with half the page bare."""
    html = guide_to_html(build_guide(routed_ne555(), REGISTRY))
    paper = html[html.index("@media print") : html.index("/* Wire templates.")]
    hidden = next(line for line in paper.splitlines() if "display: none" in line)
    assert ".progress" in hidden
    assert "checkbox" not in hidden
    assert 'input[type=checkbox]:checked::after { content: "\\2713"' in paper
    assert "h2, h3, h2 + p { break-after: avoid; }" in paper
    assert ".body > .shot { position: absolute; top: 0; right: 0;" in paper


def test_a_guide_on_a_phone_gives_its_width_to_the_words_and_the_pictures() -> None:
    html = guide_to_html(build_guide(routed_ne555(), REGISTRY))
    assert '<meta name="viewport"' in html
    # Paper is narrow as well, and has its own rules.
    phone = html[html.index("@media screen and (max-width: 34rem)") : html.index("@media print")]
    assert ".step > .tag, .check > .tag { grid-area: 1 / 2;" in phone
    assert ".shot { width: calc(100% + 1.95rem);" in phone


def test_html_says_one_hole_for_leads_one_hole_apart() -> None:
    """An LED's step said to bend its leads to "2.54 mm (1 holes)"."""
    guide = build_guide(_example("led-heart-555"), REGISTRY)
    html = guide_to_html(guide)
    assert "(1 hole)." in html and "(1 holes)" not in html and " holes)." in html


def test_html_escapes_document_content() -> None:
    doc = make_doc(
        components=(component("<script>x</script>", "r-axial-4", hole(2, 2)),),
        name='evil "quoted" <b>name</b>',
    )
    html = guide_to_html(build_guide(doc, REGISTRY))

    assert "<script>x</script>" not in html
    assert "&lt;script&gt;" in html
    assert "<b>name</b>" not in html


def test_html_names_holes_by_address() -> None:
    doc = make_doc(components=(component("R1", "r-axial-4", hole(2, 2)),))
    html = guide_to_html(build_guide(doc, REGISTRY))
    assert format_hole(hole(2, 2)) in html


def test_json_round_trips_and_carries_hole_addresses_with_the_numbers() -> None:
    guide = build_guide(routed_ne555(), REGISTRY)
    data = json.loads(guide_to_json(guide))

    assert data["document"] == guide.document_name
    assert len(data["phases"]) == len(guide.phases)
    assert data["totals"]["part_steps"] == guide.part_steps
    assert data["totals"]["checkpoints"] == guide.checkpoint_count

    first_part = next(
        step
        for phase in data["phases"]
        for step in phase["steps"]
        if step["kind"] == "part"
    )
    _number, at = first_part["pin_holes"][0]
    assert set(at) == {"col", "row", "ref"}


def test_json_names_the_generator_version() -> None:
    from perfboard_studio.version import __version__

    data = json.loads(guide_to_json(build_guide(make_doc(), REGISTRY)))
    assert __version__ in data["generator"]


def test_csv_has_one_row_per_wire_and_per_spine() -> None:
    guide = build_guide(routed_ne555(), REGISTRY)
    rows = list(csv.reader(io.StringIO(cut_list_to_csv(guide))))

    assert rows[0][0] == "type"
    assert len(rows) == 1 + len(guide.cut_list) + len(guide.spine_list)


def test_bom_csv_groups_identical_parts() -> None:
    doc = make_doc(
        components=(
            component("R1", "r-axial-4", hole(2, 2), value="10k"),
            component("R2", "r-axial-4", hole(2, 4), value="10k"),
            component("R3", "r-axial-4", hole(2, 6), value="1k"),
        )
    )
    rows = list(csv.reader(io.StringIO(bom_to_csv(build_guide(doc, REGISTRY)))))

    assert rows[0] == ["quantity", "value", "footprint", "references"]
    by_value = {row[1]: row for row in rows[1:]}
    assert by_value["10k"][0] == "2"
    assert by_value["10k"][3] == "R1, R2"
    assert by_value["1k"][0] == "1"


def test_describe_is_a_one_liner_with_the_counts_in_it() -> None:
    guide = build_guide(routed_ne555(), REGISTRY)
    line = describe(guide)

    assert str(guide.total_steps) in line
    assert "check" in line
    assert "\n" not in line


def test_default_options_are_the_documented_ones() -> None:
    assert DEFAULT_GUIDE_OPTIONS.strip_length_mm == 5.0
    assert DEFAULT_GUIDE_OPTIONS.bend_allowance_mm == 3.0
    assert DEFAULT_GUIDE_OPTIONS.resistance_check_min_pads == 5


# ---------------------------------------------------------------------------
# What the two rules only 3D can see change about the BUILD
# ---------------------------------------------------------------------------


def test_a_jumper_trapped_under_a_part_is_soldered_before_that_part() -> None:
    """A top jumper is normally phase 7, soldered to pins already fitted. One running
    under a part cannot be: by phase 7 the part is on the board. Left alone, the guide
    would hand somebody an order they physically cannot follow."""
    doc = make_doc(
        components=(component("U1", "dip-8", hole(10, 10)),),
        conductors=(
            WireConductor(id="j1", path=(hole(5, 11), hole(20, 11)), kind="top-jumper", side="top"),
        ),
    )

    guide = build_guide(doc, REGISTRY)
    phase_of = {
        step.conductor_id: phase.number
        for phase in guide.phases
        for step in phase.steps
        if isinstance(step, ConductorStep)
    }

    assert phase_of["j1"] == 1


def test_an_ordinary_jumper_stays_where_soldering_to_a_fitted_pin_is_easier() -> None:
    doc = make_doc(
        components=(component("U1", "dip-8", hole(10, 10)),),
        conductors=(
            WireConductor(id="j1", path=(hole(2, 2), hole(2, 20)), kind="top-jumper", side="top"),
        ),
    )

    guide = build_guide(doc, REGISTRY)
    phase_of = {
        step.conductor_id: phase.number
        for phase in guide.phases
        for step in phase.steps
        if isinstance(step, ConductorStep)
    }

    assert phase_of["j1"] == 7


def test_the_part_over_a_trapped_jumper_is_told_to_check_it_is_down() -> None:
    doc = make_doc(
        components=(component("U1", "dip-8", hole(10, 10)),),
        conductors=(
            WireConductor(id="j1", path=(hole(5, 11), hole(20, 11)), kind="top-jumper", side="top"),
        ),
    )

    guide = build_guide(doc, REGISTRY)
    step = _part_step_for(guide, "U1")

    # Named by where it RUNS, not by "j1": a conductor id is a document-internal handle
    # and there is nothing at the bench to look one up in.
    note = next(n for n in step.notes if "jumper" in n)
    assert "from F12 to U12" in note
    assert "j1" not in note
    assert "phase 1" in note


def test_an_electrolytic_next_to_a_to220_is_told_which_capacitor_to_reach_for() -> None:
    """The note goes on the part it is advice about, and it is advice that can still be
    acted on with the board laid out: fit the higher-rated part."""
    doc = make_doc(
        components=(
            component("Q1", "to220", hole(10, 10)),
            component("C1", "c-elec-d5-p2", hole(12, 10)),
        )
    )

    guide = build_guide(doc, REGISTRY)

    assert any("105" in note for note in _part_step_for(guide, "C1").notes)
    assert not any("105" in note for note in _part_step_for(guide, "Q1").notes)


def test_a_declared_height_limit_replaces_the_guides_own_guess() -> None:
    """Without a limit the guide guesses at 10 mm and says "check it clears anything".
    With one it stops guessing and says what will not fit."""
    components = (component("C1", "c-elec-d6.3-p2", hole(4, 4)),)

    guessed = _part_step_for(build_guide(make_doc(components=components), REGISTRY), "C1")
    assert any("check it clears" in note for note in guessed.notes)

    doc = dataclasses.replace(make_doc(components=components), height_limit_mm=8.0)
    told = _part_step_for(build_guide(doc, REGISTRY), "C1")
    assert any("will not fit" in note for note in told.notes)
    assert not any("check it clears" in note for note in told.notes)


def _part_step_for(guide: Guide, ref: str) -> PartStep:
    for phase in guide.phases:
        for step in phase.steps:
            if isinstance(step, PartStep) and step.ref == ref:
                return step
    raise AssertionError(f"no part step for {ref}")


# ---------------------------------------------------------------------------
# The board part-way through being built (assembly animation, step images)
# ---------------------------------------------------------------------------


def test_the_board_gains_exactly_one_thing_per_step() -> None:
    """The sequence an assembly animation plays and a step image samples. Each step adds
    the one thing its card describes, so a frame can never be ahead of its caption."""
    doc = routed_ne555()
    guide = build_guide(doc, REGISTRY)
    steps = all_steps(guide)

    previous = document_at_step(doc, guide, -1)
    assert previous.components == () and previous.conductors == ()

    for index, step in enumerate(steps):
        current = document_at_step(doc, guide, index)
        gained = (len(current.components) - len(previous.components)) + (
            len(current.conductors) - len(previous.conductors)
        )
        assert gained == 1, f"step {index} added {gained} things"

        focus = step_focus(step)
        present = {c.id for c in current.components} | {c.id for c in current.conductors}
        assert focus in present, f"step {index} is about {focus}, which is not on the board yet"
        previous = current


def test_the_last_step_is_the_document_you_started_with() -> None:
    """Nothing is lost on the way through, and nothing is added. The finished frame of the
    animation is the board itself, not a reconstruction of it."""
    doc = routed_ne555()
    guide = build_guide(doc, REGISTRY)

    assert document_at_step(doc, guide, len(all_steps(guide)) - 1) == doc


def test_the_step_index_is_clamped_at_both_ends() -> None:
    """A caller rendering a "before" frame and a "done" frame needs no special cases."""
    doc = routed_ne555()
    guide = build_guide(doc, REGISTRY)
    last = len(all_steps(guide)) - 1

    assert document_at_step(doc, guide, -50).components == ()
    assert document_at_step(doc, guide, 9999) == document_at_step(doc, guide, last)


def test_the_board_itself_is_never_part_way_built() -> None:
    """The substrate, its mechanical features and the schematic intent are what you
    started with — only the parts and the copper arrive over time."""
    doc = dataclasses.replace(routed_ne555(), height_limit_mm=25.0)
    guide = build_guide(doc, REGISTRY)

    half = document_at_step(doc, guide, len(all_steps(guide)) // 2)

    assert half.board == doc.board
    assert half.nets == doc.nets
    assert half.cuts == doc.cuts
    assert half.mounting_holes == doc.mounting_holes
    assert half.edge_connectors == doc.edge_connectors
    assert half.height_limit_mm == doc.height_limit_mm


def test_a_part_the_guide_could_not_describe_is_never_drawn() -> None:
    """It has no step, so there is no moment at which it arrives. A picture must not show
    a part in a hole the guide declined to name — the warning is the honest answer."""
    doc = routed_ne555()
    doc = dataclasses.replace(
        doc,
        components=(
            *doc.components,
            dataclasses.replace(doc.components[0], id="cmp-x", ref="X1", footprint_id="nope"),
        ),
    )
    guide = build_guide(doc, REGISTRY)

    finished = document_at_step(doc, guide, len(all_steps(guide)))

    assert "cmp-x" not in {c.id for c in finished.components}
    assert any(w.code == "unknown-footprint" for w in guide.warnings)


# ---------------------------------------------------------------------------
# Step illustrations (PLAN.md §7.2)
# ---------------------------------------------------------------------------


def test_a_step_picture_is_carried_in_the_file_rather_than_linked() -> None:
    """The guide has to open from a USB stick on a phone in five years. A caller hands
    over IMAGE BYTES and this module base64s them, so there is no way to give the finished
    document a dependency on a server or on the folder it was written into."""
    doc = routed_ne555()
    guide = build_guide(doc, REGISTRY)
    first = all_steps(guide)[0]
    png = b"\x89PNG\r\n\x1a\n-not-really-a-png-but-bytes-are-bytes"

    html = guide_to_html(guide, {step_focus(first): png})

    encoded = base64.b64encode(png).decode("ascii")
    assert f'src="data:image/png;base64,{encoded}"' in html
    assert "http://" not in html and "https://" not in html


def test_a_step_with_no_picture_is_still_a_complete_step() -> None:
    """Illustrations are worth having and not worth failing an export over: on a machine
    with no usable VTK every word of the guide is still correct."""
    guide = build_guide(routed_ne555(), REGISTRY)

    plain = guide_to_html(guide)

    assert "<img" not in plain
    # ...and the steps themselves are untouched by their absence.
    assert plain.count('class="step"') == guide.total_steps


def test_only_the_steps_that_were_rendered_get_a_picture() -> None:
    doc = routed_ne555()
    guide = build_guide(doc, REGISTRY)
    steps = all_steps(guide)
    some = {step_focus(s): b"\x89PNG fake" for s in steps[:3]}

    html = guide_to_html(guide, some)

    assert html.count("<img") == 3


@pytest.mark.parametrize(
    ("magic", "media"),
    [
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF", "image/jpeg"),
        (b"RIFF\x24\x00\x00\x00WEBPVP8 ", "image/webp"),
    ],
)
def test_a_picture_is_announced_as_what_it_actually_is(magic: bytes, media: str) -> None:
    """A data URI carries its own media type and there is no network behind it to
    re-fetch from, so a JPEG announced as image/png is a broken picture in the one place
    it cannot be fixed. The renderer's format is its own decision -- it writes JPEG now
    and wrote PNG before -- so the type is read off the bytes rather than agreed."""
    guide = build_guide(routed_ne555(), REGISTRY)
    first = all_steps(guide)[0]

    html = guide_to_html(guide, {step_focus(first): magic + b"...pretend pixels..."})

    assert f'src="data:{media};base64,' in html


def test_bytes_that_are_not_a_picture_are_not_labelled_as_one() -> None:
    """The failure this rules out is a silent one: label anything image/png and a caller
    that handed over the wrong thing gets a broken <img> with no clue why."""
    guide = build_guide(routed_ne555(), REGISTRY)
    first = all_steps(guide)[0]

    html = guide_to_html(guide, {step_focus(first): b"not a picture at all"})

    assert 'src="data:application/octet-stream;base64,' in html


def test_the_picture_is_labelled_with_what_to_do_not_with_what_it_is() -> None:
    """Printed, read aloud, or opened where images do not load, the sentence that
    survives has to be the instruction."""
    doc = routed_ne555()
    guide = build_guide(doc, REGISTRY)
    first = all_steps(guide)[0]

    html = guide_to_html(guide, {step_focus(first): b"\x89PNG fake"})

    assert f'alt="{escape(first.title)}"' in html


def test_a_wire_laid_along_the_grid_is_soldered_at_its_two_ends() -> None:
    """A wire's path records its ends AND the corners it bends round, and the guide counted
    every point as a pad: a grid wire with two bends said "4 pads" on the step card. A wire
    is soldered at its ends and nowhere else -- a joint at a corner would short whatever the
    wire is lying across -- so it has two, however many times it turns."""
    from perfboard_studio.guide import ConductorStep, all_steps

    path = Path(__file__).resolve().parents[1] / "examples" / "atmega328-relay.perf"
    doc = persist.deserialize_document(path.read_text(encoding="utf-8")).document
    guide = build_guide(doc, footprint_lookup())

    wires = [
        step for step in all_steps(guide)
        if isinstance(step, ConductorStep)
        and step.conductor_kind in ("bare-wire", "insulated-wire", "top-jumper")
    ]
    bent = [step for step in wires if len(step.path) > 2]
    assert bent, "the example no longer has a wire laid along the grid"
    assert {step.pads for step in wires} == {2}
    # ...and its card says so: the corners are the Path, never a pad count.
    from perfboard_studio.guide_export import _html_conductor_step

    for step in bent:
        card = _html_conductor_step(step, "s1", board=None)
        assert " pads" not in card and "Path:" in card, card


def _every_board() -> list:
    from pathlib import Path

    from perfboard_studio import persist

    repo = Path(__file__).resolve().parents[1]
    paths = sorted({*repo.glob("examples/**/*.perf"), *repo.glob("tools/diffcheck/golden/*.perf")})
    return [(path.name, persist.parse_document_or_throw(path.read_text(encoding="utf-8")))
            for path in paths]


def test_a_bench_check_is_exactly_what_the_guide_makes_a_check_of() -> None:
    """The window counts ``is_bench_check`` findings apart from the problems; the guide makes
    an isolation check of each. Both directions, on every board in the repository: a
    finding counted apart that the guide never checks would be a fault hidden, and a check
    the window counts as a problem is the orange "Problems 1" this replaced."""
    from perfboard_studio.drc import run_drc
    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.guide import all_checkpoints, build_guide, is_bench_check

    lookup = footprint_lookup()
    seen = 0
    for name, doc in _every_board():
        violations = run_drc(doc, lookup)
        counted_apart = {
            frozenset(v.holes[:2]) for v in violations if is_bench_check(v)
        }
        checked = {
            frozenset(check.holes)
            for check in all_checkpoints(build_guide(doc, lookup))
            # The R5' probes: an isolation check between two named holes. The net-pair ones
            # ("GND <-> +5V must be separate") are made from the netlist, on pins.
            if check.kind == "isolation" and check.holes
        }
        assert counted_apart == checked, name
        seen += len(checked)
    assert seen, "some board in the repository carries a bench check, or this proves nothing"


# ---------------------------------------------------------------------------
# Phase 0's tasks, and each IC fitted on its own pin 1
# ---------------------------------------------------------------------------


def test_phase_zero_lists_its_jobs_with_the_holes_they_are_about() -> None:
    """The summary SAYS cut the board and mark A1; the tasks are those jobs one at a time,
    with the corners and the hole they are about, so a bench can show and tick each."""
    guide = build_guide(routed_ne555(), REGISTRY)
    board = guide.board
    prep = guide.phases[0]
    assert [task.kind for task in prep.tasks] == ["cut-board", "mark-a1"]
    cut, mark = prep.tasks
    assert f"{board.cols} × {board.rows}" in cut.title
    assert cut.holes == (
        hole(0, 0), hole(board.cols - 1, 0), hole(0, board.rows - 1),
        hole(board.cols - 1, board.rows - 1),
    )
    assert mark.holes == (hole(0, 0),) and "A1" in mark.title
    # The summary keeps every word it had, and no other phase has a task.
    assert prep.summary == "Cut the board, mark hole A1, and get the iron and the parts ready."
    assert not any(phase.tasks for phase in guide.phases[1:])
    # In the JSON only where there are any.
    phases = json.loads(guide_to_json(guide))["phases"]
    assert [task["kind"] for task in phases[0]["tasks"]] == ["cut-board", "mark-a1"]
    assert not any("tasks" in phase for phase in phases[1:])


def test_mounting_holes_are_drilled_before_a1_is_marked() -> None:
    doc = dataclasses.replace(
        make_doc(components=(component("R1", "r-axial-4", hole(2, 2)),)),
        mounting_holes=(
            MountingHole(id="mh-2", at=hole(20, 12)),
            MountingHole(id="mh-1", at=hole(3, 12)),
        ),
    )
    prep = build_guide(doc, REGISTRY).phases[0]
    assert [task.kind for task in prep.tasks] == ["cut-board", "drill", "mark-a1"]
    drill = prep.tasks[1]
    assert drill.title == "Drill the 2 mounting holes"
    assert drill.holes == (hole(3, 12), hole(20, 12))
    assert format_hole(hole(3, 12)) in drill.instruction


def test_a_stock_board_is_taken_not_cut_and_its_own_holes_are_not_drilled() -> None:
    """A board bought at its size with its screw holes in it: "cut the board to 24 x 18"
    and "drill the 4 mounting holes" were instructions for a board it is not. A hole the
    product was not sold with is still drilled, and only that one."""
    from perfboard_studio.boardfamily import STANDARD_PRESETS
    from perfboard_studio.commands import document_on_preset

    preset = next(p for p in STANDARD_PRESETS if p.name == "5 x 7 cm" and not p.single_sided)
    doc = document_on_preset(make_doc(components=(component("R1", "r-axial-4", hole(2, 2)),)), preset)
    assert doc.mounting_holes
    prep = build_guide(doc, REGISTRY).phases[0]
    kinds = [task.kind for task in prep.tasks]
    assert kinds[0] == "stock-board" and "cut-board" not in kinds and "drill" not in kinds
    # One sign for both sizes: the product's "5 x 7 cm" is said with the hole count's ×.
    assert prep.tasks[0].title == f"Take a 5 × 7 cm board ({preset.cols} × {preset.rows} holes)"
    assert "already in it" in prep.tasks[0].instruction
    assert prep.summary.startswith("Take a 5 × 7 cm board")
    assert "Cut" not in prep.summary and "rill" not in prep.summary
    assert not any("drill" in tool.lower() for tool in build_guide(doc, REGISTRY).tools)

    extra = MountingHole(id="mh-extra", at=hole(10, 8))
    more = dataclasses.replace(doc, mounting_holes=(*doc.mounting_holes, extra))
    prep = build_guide(more, REGISTRY).phases[0]
    drill = next(task for task in prep.tasks if task.kind == "drill")
    assert drill.title == "Drill the mounting hole" and drill.holes == (hole(10, 8),)
    assert "drill the 1 mounting hole" in prep.summary
    assert any(tool.startswith("A drill and") for tool in build_guide(more, REGISTRY).tools)


def test_a_stripboard_of_a_stock_size_is_cut_not_taken() -> None:
    """The stock board is matched on its type as well as its grid: a stripboard at a stock
    perfboard's size was told to take the perfboard, its screw holes already in it."""
    from perfboard_studio.boardfamily import STANDARD_PRESETS, matching_preset
    from perfboard_studio.commands import document_on_preset

    preset = next(p for p in STANDARD_PRESETS if p.name == "5 x 7 cm" and not p.single_sided)
    doc = document_on_preset(make_doc(components=(component("R1", "r-axial-4", hole(2, 2)),)), preset)
    assert matching_preset(doc.board) == preset
    strips = dataclasses.replace(
        doc, board=dataclasses.replace(doc.board, type="stripboard", strip_axis="horizontal")
    )
    assert matching_preset(strips.board) is None
    prep = build_guide(strips, REGISTRY).phases[0]
    kinds = [task.kind for task in prep.tasks]
    assert kinds[0] == "cut-board" and "stock-board" not in kinds
    drill = next(task for task in prep.tasks if task.kind == "drill")
    assert len(drill.holes) == len(doc.mounting_holes), "every screw hole is drilled"


def test_each_ic_is_fitted_on_its_own_pin_one_between_the_checks_and_power() -> None:
    doc = make_doc(components=(
        component("U2", "dip-8", hole(12, 3), value="LM358"),
        component("U1", "dip-8", hole(3, 3), value="NE555"),
    ))
    closing = build_guide(doc, REGISTRY).phases[-1].checkpoints
    fittings = [check for check in closing if check.title.startswith("Fit ")]
    assert [check.pins for check in fittings] == [
        (PhysicalPinRef("U1", "1"),), (PhysicalPinRef("U2", "1"),),
    ]
    one = format_hole(hole(3, 3))
    assert fittings[0].title == f"Fit U1, pin 1 in hole {one}"
    assert "U1 (NE555)" in fittings[0].instruction and one in fittings[0].instruction
    assert all(check.blocking for check in fittings)
    # After everything measured with no power, and right before the power-up.
    assert closing[-1].kind == "power-on"
    assert closing[-3:-1] == tuple(fittings)


# -- the module on its header strips ----------------------------------------


def _example(name: str) -> PerfDocument:
    path = Path(__file__).resolve().parent.parent / "examples" / f"{name}.perf"
    return persist.parse_document_or_throw(path.read_text(encoding="utf-8"))


def test_a_module_that_plugs_in_last_is_told_when_to_plug_in() -> None:
    """Its own step says "plugs in last, after the power-up checks". Nothing after them said so."""
    doc = _example("nano-relay")
    guide = build_guide(doc, footprint_lookup(), GuideOptions())
    promised = {
        step.ref for phase in guide.phases for step in phase.steps
        if isinstance(step, PartStep) and any("it plugs in last" in n for n in step.notes)
    }
    checks = guide.phases[-1].checkpoints
    kinds = [check.kind for check in checks]
    after = checks[kinds.index("power-on") + 1:]
    assert promised == {"A1"}
    assert {check.pins[0].component_ref for check in after} == promised
    (plug,) = after
    # Measured where the module will stand, while it is not standing there yet.
    assert plug.instruction.index("measure its supply") < plug.instruction.index("Push A1")
    module = next(c for c in doc.components if c.ref == "A1")
    footprint = footprint_lookup()(module.footprint_id)
    assert footprint is not None
    at = {pin.number: format_hole(spot, doc.board) for pin, spot in all_pin_holes(module, footprint)}
    assert plug.title == f"Plug in A1, pin 1 at hole {at['1']}"
    assert f"A1 pin 4 (GND) in hole {at['4']}" in plug.instruction


@pytest.mark.parametrize(("supply", "said"), [("usb-c-panel", True), ("battery-9v-clip", False)])
def test_a_board_fed_where_its_usb_is_too_says_to_take_one_off(supply: str, said: bool) -> None:
    """A Nano on 5 V from a socket has it on the wire its own USB feeds; on 9 V at VIN it does not."""
    from perfboard_studio.catalog import catalog_part
    from perfboard_studio.commands import PlaceComponentPayload, create_empty_document
    from perfboard_studio.powerup import power_choices

    doc = create_empty_document(DocumentMeta(name="P", created="2026-01-01", modified="2026-01-01"))
    bus = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    for ref, id_, at in (("U1", "arduino-nano", HoleCoord(3, 3)), ("J1", supply, HoleCoord(1, 22))):
        part = catalog_part(id_)
        assert part is not None
        assert bus.dispatch("component.place", PlaceComponentPayload(
            ref=ref, value=part.placed_value, footprint_id=part.footprint_id, anchor=at,
            pin_names=part.pin_names, symbol=part.symbol, pin_roles=part.pin_roles)).ok
    assert bus.dispatch("part.power", power_choices(bus.document, REGISTRY, "U1")[0].payload).ok
    for language, words in (("en", "over its USB"), ("tr", "program yüklerken")):
        checks = build_guide(bus.document, REGISTRY, GuideOptions(language=language)).phases[-1].checkpoints
        assert any(words in check.instruction for check in checks) is said


def test_the_closing_phase_asks_only_for_what_the_board_has() -> None:
    nano = build_guide(_example("nano-relay"), footprint_lookup(), GuideOptions()).phases[-1]
    assert "ICs" not in nano.summary and "A1" in nano.summary
    chip = build_guide(_example("ne555-astable"), footprint_lookup(), GuideOptions()).phases[-1]
    assert "Fit the ICs" in chip.summary and "Plug" not in chip.summary
    assert chip.checkpoints[-1].kind == "power-on"


def test_a_pin_named_after_its_net_is_named_once() -> None:
    guide = build_guide(_example("nano-relay"), footprint_lookup(), GuideOptions())
    said = [check.instruction for phase in guide.phases for check in phase.checkpoints]
    assert not [text for text in said if "(GND) (GND)" in text or "(+5V) (+5V)" in text]
    assert any("A1 pin 4 (GND)" in text for text in said)


def test_a_battery_is_called_one_and_not_a_pair_of_wires() -> None:
    """In the parts list and at its step, in the guide's language. What the design does not say
    the kind of keeps its package."""
    path = Path(__file__).resolve().parents[1] / "examples" / "room-thermometer.perf"
    doc = persist.parse_document_or_throw(path.read_text(encoding="utf-8"))
    for language, called in (
        ("en", "Battery off the board, on 2 wires"),
        ("tr", "Pil, kart dışında, 2 telli"),
        ("zh", "电池，在板外，2 根导线"),
    ):
        guide = build_guide(doc, REGISTRY, GuideOptions(language=language))
        assert [line.footprint_name for line in guide.bom if line.refs == "BT1"] == [called]
        assert [s.footprint_name for s in all_steps(guide) if getattr(s, "ref", "") == "BT1"] == [called]
    bare = dataclasses.replace(
        doc, components=tuple(dataclasses.replace(c, symbol=None) for c in doc.components)
    )
    line = next(line for line in build_guide(bare, REGISTRY).bom if line.refs == "BT1")
    assert line.footprint_name.startswith("Flying leads, 2 wires")
