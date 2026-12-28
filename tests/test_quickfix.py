"""Unit tests for deterministic DRC/LVS/ERC quick fixes and net.swapPins."""

from __future__ import annotations

import pytest

from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    AddConductorPayload,
    AddNetPayload,
    AddPartPayload,
    NewSolderTraceConductor,
    NewWireConductor,
    PlaceComponentPayload,
    SwapPinsPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.erc import run_erc
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import DocumentMeta, HoleCoord, NetNode
from perfboard_studio.quickfix import QuickFix, suggest_quick_fixes
from perfboard_studio.system import circuit_parts

LOOKUP = footprint_lookup()


def _make_bus():
    doc = create_empty_document(DocumentMeta(name="QF", created="2026-01-01", modified="2026-01-01"))
    return CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))


def test_reinforce_trace_and_insulate_wire_quick_fixes() -> None:
    bus = _make_bus()
    bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewSolderTraceConductor(
                path=(HoleCoord(1, 1), HoleCoord(1, 2), HoleCoord(1, 3), HoleCoord(1, 4))
            )
        ),
    )
    trace_id = bus.document.conductors[0].id
    fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="drc", rule="solder-trace-too-long", conductor_ids=(trace_id,)
    )
    assert len(fixes) == 1
    assert fixes[0].label_key == "Reinforce with Wire Spine"
    res = bus.dispatch(fixes[0].command_type, fixes[0].payload)
    assert res.ok
    assert bus.document.conductors[0].kind == "solder-trace-wired"

    bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewWireConductor(path=(HoleCoord(2, 2), HoleCoord(5, 2)), kind="bare-wire")
        ),
    )
    wire_id = bus.document.conductors[-1].id
    wfixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="drc", rule="conductor-crossing", conductor_ids=(wire_id,)
    )
    assert len(wfixes) == 1
    assert wfixes[0].label_key == "Convert to Insulated Wire"
    wres = bus.dispatch(wfixes[0].command_type, wfixes[0].payload)
    assert wres.ok
    assert bus.document.conductors[-1].kind == "insulated-wire"


def test_erc_and_lvs_quick_fixes_and_swap_pins() -> None:
    bus = _make_bus()
    # Floating conductor
    bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewWireConductor(path=(HoleCoord(1, 1), HoleCoord(3, 1)), kind="insulated-wire")
        ),
    )
    cid = bus.document.conductors[0].id
    lvs_fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="lvs", rule="floating-conductor", conductor_ids=(cid,)
    )
    assert lvs_fixes and lvs_fixes[0].label_key == "Delete Floating Copper"
    assert bus.dispatch(lvs_fixes[0].command_type, lvs_fixes[0].payload).ok
    assert not bus.document.conductors

    # Polarity reversed on LED -> net.swapPins
    bus.dispatch("part.add", AddPartPayload(ref="D1", footprint_id="led-5mm", value="Red", pin_names=(("1", "A"), ("2", "K"))))
    bus.dispatch("net.add", AddNetPayload(name="GND", net_class="ground", nodes=(NetNode("D1", "1"),)))
    bus.dispatch("net.add", AddNetPayload(name="+5V", net_class="power", nodes=(NetNode("D1", "2"),)))
    pol_fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="erc", rule="polarity-reversed", refs=("D1",)
    )
    assert pol_fixes and pol_fixes[0].command_type == "net.swapPins"
    assert isinstance(pol_fixes[0].payload, SwapPinsPayload)
    assert bus.dispatch(pol_fixes[0].command_type, pol_fixes[0].payload).ok
    gnd = next(n for n in bus.document.nets if n.name == "GND")
    v5 = next(n for n in bus.document.nets if n.name == "+5V")
    assert gnd.nodes == (NetNode("D1", "2"),)
    assert v5.nodes == (NetNode("D1", "1"),)

    # Single-pin net deletion
    assert bus.dispatch("net.add", AddNetPayload(name="DANGLING", nodes=())).ok
    dangling_id = bus.document.nets[-1].id
    sn_fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="erc", rule="single-pin-net", net_id=dangling_id
    )
    assert sn_fixes and bus.dispatch(sn_fixes[0].command_type, sn_fixes[0].payload).ok
    assert all(n.id != dangling_id for n in bus.document.nets)

    # Unconnected placed component removal
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(ref="R9", footprint_id="r-axial-4", value="10k", anchor=HoleCoord(4, 4)),
    )
    un_fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="erc", rule="part-unconnected", refs=("R9",)
    )
    assert un_fixes and bus.dispatch(un_fixes[0].command_type, un_fixes[0].payload).ok
    assert all(c.ref != "R9" for c in bus.document.components)


def test_wire_too_thick_quick_fix() -> None:
    bus = _make_bus()
    bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewWireConductor(
                path=(HoleCoord(1, 1), HoleCoord(4, 1)),
                kind="insulated-wire",
                gauge_awg=12,
            )
        ),
    )
    wid = bus.document.conductors[0].id
    fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="drc", rule="wire-too-thick-for-hole", conductor_ids=(wid,)
    )
    assert fixes and fixes[0].label_key == "Fit Wire to Hole Size"
    assert bus.dispatch(fixes[0].command_type, fixes[0].payload).ok
    cond = bus.document.conductors[0]
    assert cond.gauge_awg is not None and cond.gauge_awg > 12


def test_an_led_with_no_resistor_is_given_one() -> None:
    from perfboard_studio.erc import run_erc

    for supply, volts, value in (
        ("+5V", None, "330"), ("+9V", None, "680"), ("+12V", None, "1k"), ("VIN", 24.0, "2.2k"),
        ("VBAT", None, "1k"), ("+48V", None, None),
    ):
        bus = _make_bus()
        bus.dispatch("part.add", AddPartPayload(ref="D1", footprint_id="led-5mm", value="Red"))
        bus.dispatch("part.add", AddPartPayload(ref="J1", footprint_id="hdr-1x2"))
        bus.dispatch("net.add", AddNetPayload(name="GND", net_class="ground", nodes=(NetNode("D1", "2"), NetNode("J1", "2"))))
        bus.dispatch("net.add", AddNetPayload(name=supply, net_class="power", voltage_v=volts, nodes=(NetNode("D1", "1"), NetNode("J1", "1"))))
        found = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "led-no-resistor"]
        assert len(found) == 1
        fixes = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="led-no-resistor", refs=found[0].refs)
        if value is None:
            assert fixes == ()
            continue
        before = bus.document
        result = bus.dispatch(fixes[0].command_type, fixes[0].payload)
        assert result.ok and result.description == f"Put R1 {value} in line with D1.1"
        nets = {net.name: set(net.nodes) for net in bus.document.nets}
        assert nets == {
            "GND": {NetNode("D1", "2"), NetNode("J1", "2")}, supply: {NetNode("J1", "1"), NetNode("R1", "1")}, "N1": {NetNode("R1", "2"), NetNode("D1", "1")}}
        assert not [one for one in run_erc(bus.document, LOOKUP) if one.rule == "led-no-resistor"]
        bus.undo()
        assert bus.document == before


def test_a_one_wire_sensor_is_given_its_pull_up() -> None:
    from perfboard_studio.catalog import catalog_part
    from perfboard_studio.erc import run_erc

    bus = _make_bus()
    for ref, id_ in (("A1", "arduino-nano"), ("U1", "ds18b20")):
        part = catalog_part(id_)
        assert part is not None
        assert bus.dispatch("part.add", AddPartPayload(
            ref=ref, footprint_id=part.footprint_id, value=part.placed_value, pin_names=part.pin_names,
            symbol=part.symbol, pin_roles=part.pin_roles)).ok
    for name, net_class, nodes in (
        ("DATA", "signal", (NetNode("A1", "9"), NetNode("U1", "2"))),
        ("+5V", "power", (NetNode("A1", "8"), NetNode("U1", "3"))),
        ("GND", "ground", (NetNode("A1", "7"), NetNode("U1", "1"))),
    ):
        assert bus.dispatch("net.add", AddNetPayload(name=name, net_class=net_class, nodes=nodes)).ok
    before = bus.document
    fixes = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="no-pull-up", refs=("U1",))
    assert [fix.id for fix in fixes] == ["add-pull-up"]
    assert bus.dispatch(fixes[0].command_type, fixes[0].payload).ok
    nets = {net.name: set(net.nodes) for net in bus.document.nets}
    assert NetNode("R1", "1") in nets["+5V"] and NetNode("R1", "2") in nets["DATA"]
    assert bus.document.parts[-1].value == "4.7k"
    assert not [one for one in run_erc(bus.document, LOOKUP) if one.rule == "no-pull-up"]
    bus.undo()
    assert bus.document == before


def test_two_crossed_i2c_wires_are_swapped_in_one_step() -> None:
    from .test_powerup import LOOKUP as lookup
    from .test_testcode import wired

    def fix(*nets: tuple[str, ...]) -> tuple[CommandBus, tuple[QuickFix, ...]]:
        bus = wired({"A1": "arduino-nano", "U1": "gy-521"}, *nets)
        (one,) = [f for f in run_erc(bus.document, lookup) if f.rule == "i2c-pins"]
        return bus, suggest_quick_fixes(bus.document, lookup, group="erc", rule=one.rule, refs=one.refs)

    bus, (swap,) = fix(("A1.A5", "U1.SDA"), ("A1.A4", "U1.SCL"))
    assert swap.label_key == "Swap SDA and SCL"
    assert bus.dispatch(swap.command_type, swap.payload).ok
    assert not [f for f in run_erc(bus.document, lookup) if f.rule == "i2c-pins"]
    # On other pins a swap mends nothing, and what is on A4 and A5 is not ours to move.
    assert fix(("A1.D2", "U1.SDA"), ("A1.D3", "U1.SCL"))[1] == ()


@pytest.mark.parametrize(("other", "mends"), [("gy-521", True), ("ds3231-rtc", True), ("adafruit-ads1115", None)])
def test_one_of_two_parts_at_one_address_is_moved(other: str, mends: bool | None) -> None:
    """Powered and joined from the menu, told of, moved in one step, and both found by the test."""
    from perfboard_studio.powerup import bus_choices

    from .test_boardtester import said
    from .test_powerup import LOOKUP as lookup
    from .test_powerup import bench, power

    bus = bench(("A1", "arduino-nano"), ("U1", "gy-521"), ("U2", other))
    for ref in ("U1", "U2"):
        power(bus, ref, "+5V")
        assert bus.dispatch("part.power", bus_choices(bus.document, lookup, ref)[0].payload).ok
    found = [f for f in run_erc(bus.document, lookup) if f.rule == "i2c-same-address"]
    assert bool(found) is (mends is not None)
    if not found:
        return
    (fix,) = suggest_quick_fixes(bus.document, lookup, group="erc", rule=found[0].rule, refs=found[0].refs)
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert not [f for f in run_erc(bus.document, lookup) if f.rule == "i2c-same-address"]
    answers = [line for line in said(bus, 1.5) if line[:2] in ("U1", "U2")]
    # Each where it is, and not the first of the two for both.
    assert {line[:2]: line[-4:] for line in answers[:2]} == {"U1": "0x68", "U2": "0x69"} if other == "gy-521" else {
        "U1": "0x69", "U2": "0x68"}


def test_two_displays_with_no_address_pin_are_told_and_left_to_a_soldering_iron() -> None:
    from .test_powerup import LOOKUP as lookup
    from .test_testcode import wired

    bus = wired({"U1": "ssd1306-i2c-gnd-vcc", "U2": "ssd1306-i2c-gnd-vcc"}, ("U1.SDA", "U2.SDA"), ("U1.SCL", "U2.SCL"))
    (one,) = [f for f in run_erc(bus.document, lookup) if f.rule == "i2c-same-address"]
    assert suggest_quick_fixes(bus.document, lookup, group="erc", rule=one.rule, refs=one.refs) == ()


def test_a_coil_is_given_its_diode_the_right_way_round() -> None:
    from perfboard_studio.catalog import catalog_part

    bus = _make_bus()
    for ref, id_ in (("SOL1", "solenoid-lock-12v"), ("Q1", "irlz44n")):
        part = catalog_part(id_)
        assert part is not None
        assert bus.dispatch("part.add", AddPartPayload(
            ref=ref, footprint_id=part.footprint_id, value=part.placed_value, pin_names=part.pin_names,
            symbol=part.symbol, pin_roles=part.pin_roles)).ok
    for name, net_class, nodes in (
        ("+12V", "power", (NetNode("SOL1", "2"),)), ("LOW", "signal", (NetNode("SOL1", "1"), NetNode("Q1", "2"))),
        ("GND", "ground", (NetNode("Q1", "3"),)),
    ):
        assert bus.dispatch("net.add", AddNetPayload(name=name, net_class=net_class, nodes=nodes)).ok
    before = bus.document
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="coil-no-diode", refs=("SOL1", "Q1"))
    assert fix.id == "add-diode" and bus.dispatch(fix.command_type, fix.payload).ok
    nets = {net.name: set(net.nodes) for net in bus.document.nets}
    diode = bus.document.parts[-1]
    assert diode.value == "1N4007" and dict(diode.pin_names) == {"1": "K", "2": "A"}
    assert NetNode(diode.ref, "1") in nets["+12V"] and NetNode(diode.ref, "2") in nets["LOW"]
    assert not [one for one in run_erc(bus.document, LOOKUP) if one.rule == "coil-no-diode"]
    bus.undo()
    assert bus.document == before
    bus.redo()
    # Turned round it is a short circuit, and one click puts it right again.
    (diode,) = (part.ref for part in circuit_parts(bus.document) if part.value == "1N4007")
    assert bus.dispatch("net.swapPins", SwapPinsPayload(ref=diode, pin_a="1", pin_b="2")).ok
    (wrong,) = (one for one in run_erc(bus.document, LOOKUP) if one.rule == "polarity-reversed")
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=wrong.rule, refs=wrong.refs)
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert not [one for one in run_erc(bus.document, LOOKUP) if one.rule in ("polarity-reversed", "coil-no-diode")]


def test_a_supply_pin_alone_on_a_wire_is_not_taken_off_it() -> None:
    """It would then be a part with no supply, which is no better."""
    from .test_pinload import wired

    bus = wired({"U1": "arduino-nano", "U2": "dht22"}, {"DATA": ("signal", "U2.VDD"), "D3": ("signal", "U1.D3")})
    fixes = {net.name: suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="single-pin-net", net_id=net.id)
             for net in bus.document.nets}
    assert not fixes["DATA"]
    assert [fix.id for fix in fixes["D3"]] == ["delete-single-pin-net"]
