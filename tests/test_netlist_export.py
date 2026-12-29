"""Tests for KiCad (.net) and SPICE (.cir) netlist exporters."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from perfboard_studio.boardbus import BoardBus
from perfboard_studio.catalog import CATALOG
from perfboard_studio.command import CommandContext
from perfboard_studio.commands import (
    AddBoardPayload,
    AddPartPayload,
    ImportNetlistPayload,
    PlaceComponentPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.footprints import footprint_lookup, get_footprint, standard_footprints
from perfboard_studio.model import (
    ComponentInstance,
    DocumentMeta,
    HoleCoord,
    Net,
    NetNode,
    PartSymbol,
    PerfDocument,
    PinNames,
)
from perfboard_studio.netlist_export import (
    export_kicad_netlist,
    export_spice_netlist,
    kicad_footprint_name,
    spice_value,
)
from perfboard_studio.parsers.kicad import parse_kicad_netlist
from perfboard_studio.parsers.kicad_parts import kicad_footprint_ids, plan_import
from perfboard_studio.system import FIRST_BOARD

KICAD = Path("C:/Program Files/KiCad/10.0/share/kicad/footprints")


def _sample_circuit() -> PerfDocument:
    """Build a small mixed-part circuit spanning two boards plus one unplaced part."""
    doc = create_empty_document(DocumentMeta(name='Amp "Rev 1"', created="", modified=""))
    bus = BoardBus(
        doc,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(doc)),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="R1", footprint_id="r-axial-4", anchor=HoleCoord(1, 1), value="4k7"
        ),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="R10", footprint_id="r-axial-3", anchor=HoleCoord(1, 3), value="1MΩ"
        ),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="D1", footprint_id="d-do41", anchor=HoleCoord(1, 5), value="1N4007"
        ),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="LED1", footprint_id="led-5mm", anchor=HoleCoord(7, 5), value="RED"
        ),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="Q1",
            footprint_id="to92-s",
            anchor=HoleCoord(7, 1),
            value="2N3904",
            pin_names=(("1", "E"), ("2", "B"), ("3", "C")),
            symbol="npn",
        ),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="U1",
            footprint_id="dip-8",
            anchor=HoleCoord(12, 2),
            value="NE555",
            pin_names=(
                ("1", "GND"),
                ("2", "TRIG"),
                ("3", "OUT"),
                ("4", "RESET"),
                ("5", "CTRL"),
                ("6", "THRES"),
                ("7", "DISCH"),
                ("8", "VCC"),
            ),
        ),
    )
    # Add a second board with a decoupling capacitor so multi-board export is verified.
    bus.dispatch("board.add", AddBoardPayload(board=doc.board, name="Power"))
    second_id = bus.system_document.boards[0].id
    bus.show(second_id)
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="C1", footprint_id="c-elec-d5-p1", anchor=HoleCoord(2, 2), value="100µF"
        ),
    )
    bus.show(FIRST_BOARD)
    # Add an unplaced schematic part too.
    bus.dispatch(
        "part.add",
        AddPartPayload(ref="R2", footprint_id="axial-1h-6.3x2.5-v", value="10k"),
    )
    nets = (
        Net(
            id="net-vcc",
            name="+5V",
            net_class="power",
            nodes=(
                NetNode("R1", "1"),
                NetNode("U1", "8"),
                NetNode("C1", "1"),
                NetNode("D1", "1"),
            ),
        ),
        Net(
            id="net-gnd",
            name="GND",
            net_class="ground",
            nodes=(
                NetNode("Q1", "1"),
                NetNode("U1", "1"),
                NetNode("C1", "2"),
                NetNode("LED1", "2"),
                NetNode("R10", "2"),
            ),
        ),
        Net(
            id="net-base",
            name="BASE",
            net_class="signal",
            nodes=(
                NetNode("R1", "2"),
                NetNode("Q1", "2"),
                NetNode("R2", "1"),
            ),
        ),
        Net(
            id="net-col",
            name="COL",
            net_class="signal",
            nodes=(
                NetNode("Q1", "3"),
                NetNode("LED1", "1"),
                NetNode("D1", "2"),
                NetNode("R2", "2"),
                NetNode("R10", "1"),
            ),
        ),
    )
    bus.dispatch("netlist.import", ImportNetlistPayload(nets=nets))
    return bus.system_document


def test_kicad_netlist_round_trips_all_boards_parts_footprints_and_nets() -> None:
    doc = _sample_circuit()
    lookup = footprint_lookup()
    text = export_kicad_netlist(doc, lookup)

    # Deterministic and LF-only.
    assert "\r" not in text
    assert text == export_kicad_netlist(doc, lookup)
    # Natural reference ordering puts R2 before R10.
    assert text.index('(comp (ref "R2")') < text.index('(comp (ref "R10")')
    # Quotes in document title are properly escaped.
    assert '(source "Amp \\"Rev 1\\"")' in text

    parsed = parse_kicad_netlist(text)
    assert parsed.warnings == ()

    by_ref = {c.ref: c for c in parsed.components}
    assert set(by_ref) == {"C1", "D1", "LED1", "Q1", "R1", "R2", "R10", "U1"}
    assert by_ref["Q1"].footprint == "Package_TO_SOT_THT:TO-92_HandSolder"
    assert by_ref["D1"].footprint == "Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal"
    assert by_ref["U1"].footprint == "Package_DIP:DIP-8_W7.62mm"
    assert dict(by_ref["Q1"].pin_functions) == {"1": "E", "2": "B", "3": "C"}
    assert dict(by_ref["U1"].pin_functions)["1"] == "GND"
    assert dict(by_ref["U1"].pin_functions)["8"] == "VCC"

    nets_by_name = {n.name: n for n in parsed.nets}
    assert set(nets_by_name) == {"GND", "+5V", "BASE", "COL"}
    assert nets_by_name["GND"].net_class == "ground"
    assert nets_by_name["+5V"].net_class == "power"
    assert nets_by_name["BASE"].net_class == "signal"
    assert set(nets_by_name["BASE"].nodes) == {
        NetNode("R1", "2"),
        NetNode("Q1", "2"),
        NetNode("R2", "1"),
    }

    # Re-planning through kicad_parts into a fresh board recovers footprints cleanly.
    empty = create_empty_document(DocumentMeta(name="Empty", created="", modified=""))
    plan = plan_import(parsed, empty, lookup)
    assert plan.suggestions["Q1"].footprint_id == "to92-s"
    assert plan.suggestions["D1"].footprint_id == "d-do41"
    assert plan.suggestions["U1"].footprint_id == "dip-8"
    assert plan.suggestions["LED1"].footprint_id == "led-5mm"


def _pads_of(text: str, ref: str) -> dict[str, str]:
    """Each pad of ``ref`` in an exported netlist, and the net on it."""
    return {
        node.pin: net.name
        for net in parse_kicad_netlist(text).nets for node in net.nodes if node.component_ref == ref
    }


@pytest.mark.parametrize("names", [(), (("1", "K"), ("2", "A"))])
def test_an_led_reaches_kicad_with_its_cathode_on_pad_1(names: PinNames) -> None:
    """KiCad's LED is pad 1 = cathode, the square pad; the library's is pin 1 = anode. Its pads were
    given the pins' numbers, so a board laid out from the netlist had every LED in backwards."""
    doc = dataclasses.replace(
        _sample_circuit(),
        components=(_led(names),), parts=(),
        nets=(
            Net(id="n1", name="ANODE", net_class="signal", nodes=(NetNode("LED1", "2" if names else "1"),)),
            Net(id="n2", name="GND", net_class="ground", nodes=(NetNode("LED1", "1" if names else "2"),)),
        ),
    )
    text = export_kicad_netlist(doc, footprint_lookup())
    assert '(footprint "LED_THT:LED_D5.0mm")' in text
    assert _pads_of(text, "LED1") == {"1": "GND", "2": "ANODE"}
    # And back: whatever its leads are called, the anode is on the anode's net.
    plan = plan_import(
        parse_kicad_netlist(text),
        create_empty_document(DocumentMeta(name="Empty", created="", modified="")), footprint_lookup())
    assert {(net.name, node.pin) for net in plan.nets for node in net.nodes} == {("ANODE", "1"), ("GND", "2")}


def _led(names: PinNames) -> ComponentInstance:
    return ComponentInstance(
        id="c1", ref="LED1", footprint_id="led-5mm", anchor=HoleCoord(2, 2), value="RED", pin_names=names)


def test_a_buttons_joined_legs_are_one_pad_in_kicad() -> None:
    """KiCad's push button has two pads 1 and two pads 2; pins 3 and 4 named pads it does not have, and
    what was wired to them was left out of the layout."""
    button = ComponentInstance(
        id="c1", ref="SW1", footprint_id="sw-tactile-6x6", anchor=HoleCoord(2, 2), value="RESET")

    def exported(*nets: tuple[str, ...]) -> str:
        return export_kicad_netlist(dataclasses.replace(
            _sample_circuit(), components=(button,), parts=(), nets=tuple(
                Net(id=f"n{n}", name=f"N{n}", net_class="signal", nodes=tuple(NetNode("SW1", p) for p in pins))
                for n, pins in enumerate(nets, 1))), footprint_lookup())

    assert _pads_of(exported(("1",), ("4",)), "SW1") == {"1": "N1", "2": "N2"}
    both = exported(("1", "3"), ("2", "4"))
    assert _pads_of(both, "SW1") == {"1": "N1", "2": "N2"}
    assert both.count('(node (ref "SW1")') == 2
    # Its joined legs on two nets cannot be said with KiCad's pads, and nothing is dropped.
    apart = exported(("1",), ("3",))
    assert _pads_of(apart, "SW1") == {"1": "N1", "3": "N2"}
    assert "PerfboardStudio:sw-tactile-6x6" in apart


def test_kicad_footprint_name_maps_common_packages() -> None:
    assert kicad_footprint_name("to92") == "Package_TO_SOT_THT:TO-92_Inline"
    assert kicad_footprint_name("to92-s") == "Package_TO_SOT_THT:TO-92_HandSolder"
    assert kicad_footprint_name("to220") == "Package_TO_SOT_THT:TO-220-3_Vertical"
    assert kicad_footprint_name("dip-28-wide") == "Package_DIP:DIP-28_W15.24mm"
    assert (
        kicad_footprint_name("hdr-1x6")
        == "Connector_PinHeader_2.54mm:PinHeader_1x06_P2.54mm_Vertical"
    )
    assert (
        kicad_footprint_name("skt-2x4-ra")
        == "Connector_PinSocket_2.54mm:PinSocket_2x04_P2.54mm_Horizontal"
    )
    assert (
        kicad_footprint_name("axial-1h-4x2-pol-v")
        == "Diode_THT:D_DO-35_SOD27_P2.54mm_Vertical_AnodeUp"
    )
    assert kicad_footprint_name("mod-custom") == "PerfboardStudio:mod-custom"


@pytest.mark.parametrize(("ours", "kicad"), [
    ("r-axial-3", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal"),
    ("r-axial-5", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal"),
    ("axial-1h-6.3x2.5-v", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P2.54mm_Vertical"),
    ("axial-4h-5.2x2.7-pol", "Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal"),
    ("c-elec-d5-p2", "Capacitor_THT:CP_Radial_D5.0mm_P2.50mm"),
    ("c-elec-d10-p3", "Capacitor_THT:CP_Radial_D10.0mm_P7.50mm"),
    ("c-disc-p2", "Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm"),
    ("c-film-p2", "Capacitor_THT:C_Rect_L7.2mm_W3.5mm_P5.00mm"),
    ("wire-3", "Connector_Wire:SolderWire-0.5sqmm_1x03_P4.6mm_D0.9mm_OD2.1mm"),
])
def test_a_package_goes_by_a_name_kicads_library_has(ours: str, kicad: str) -> None:
    """The name was put together from this board's own spacing and body, and no resistor, can or disc
    of an exported netlist was found in KiCad."""
    assert kicad_footprint_name(ours, get_footprint(ours)) == kicad


def test_every_package_handed_to_kicad_comes_back_as_one_with_its_pins() -> None:
    for id_ in {*standard_footprints(), *(part.footprint_id for part in CATALOG)}:
        ours = get_footprint(id_)
        assert ours is not None
        name = kicad_footprint_name(id_, ours)
        if name.startswith("PerfboardStudio:"):
            continue
        back = [get_footprint(candidate) for candidate in kicad_footprint_ids(name)[0]]
        found = next((footprint for footprint in back if footprint is not None), None)
        assert found is not None, (id_, name)
        assert (id_, len(found.pins), found.body.archetype) == (id_, len(ours.pins), ours.body.archetype)


@pytest.mark.skipif(not KICAD.is_dir(), reason="KiCad's own library is not on this machine")
def test_kicad_has_every_name_in_the_tables() -> None:
    ids = [*(f"axial-{h}h-{b}{e}" for b in ("3.6x1.6", "6.5x2.5", "9x3.6", "11.9x4.5", "14.3x5.7", "17x6")
             for h, e in ((1, "-v"), (2, "-v"), (3, ""), (5, ""), (7, ""), (10, ""))),
           *(f"axial-{h}h-{b}-pol{e}" for b in ("4x2", "5.2x2.7", "7.6x3.6", "9.5x5.3", "9.1x9.1")
             for h, e in ((1, "-v"), (2, "-v2"), (4, ""), (6, ""))),
           *(f"c-elec-d{d}-p{p}" for d in (4, 5, 6.3, 8, 10, 12.5, 16, 18) for p in (1, 2, 3)),
           *(f"c-disc-d{d}-p{p}-t{t}" for d in (3, 4, 5, 6, 8, 10, 12, 16) for p in (1, 2, 3, 4) for t in (2, 5)),
           *(f"c-film-{long}x{thick}x9-p{p}" for long in (5, 7, 10, 13, 18) for thick in (2, 4, 7) for p in range(1, 7)),
           *(f"wire-{n}" for n in range(2, 7))]
    for id_ in ids:
        library, name = kicad_footprint_name(id_).split(":")
        assert (KICAD / f"{library}.pretty" / f"{name}.kicad_mod").is_file(), (id_, name)


def test_spice_value_normalises_rkm_units_and_megaohms() -> None:
    assert spice_value("4k7", "R") == "4.7k"
    assert spice_value("2R2", "R") == "2.2"
    assert spice_value("1M", "R") == "1meg"
    assert spice_value("1M5", "R") == "1.5meg"
    assert spice_value("10MΩ", "R") == "10meg"
    assert spice_value("470Ω", "R") == "470"
    assert spice_value("100µF", "C") == "100u"
    assert spice_value("100nF", "C") == "100n"
    assert spice_value("22pF", "C") == "22p"
    assert spice_value("10F", "C") == "10"
    assert spice_value("10mH", "L") == "10m"
    assert spice_value("", "R") == "1k"


def test_spice_netlist_maps_ground_orders_semiconductors_and_emits_stubs() -> None:
    doc = _sample_circuit()
    cir = export_spice_netlist(doc, footprint_lookup())
    lines = cir.splitlines()

    assert lines[0].startswith('* Amp "Rev 1"')
    assert "* Ground net 'GND' mapped to SPICE node 0" in lines
    assert lines[-1] == ".end"

    # Passive values normalised: 4k7 -> 4.7k, 1MΩ -> 1meg, 100µF -> 100u.
    assert "R1 +5V BASE 4.7k" in lines
    assert "R2 BASE COL 10k" in lines
    assert "R10 COL 0 1meg" in lines
    assert "C1 +5V 0 100u" in lines

    # Diode polarity: D1 (d-do41) has pin 1 = K (+5V) and pin 2 = A (COL) -> anode first!
    assert "D1 COL +5V 1N4007" in lines
    # LED polarity: LED1 (led-5mm) has pin 1 = A (COL) and pin 2 = K (GND -> 0) -> anode first!
    assert "D_LED1 COL 0 RED" in lines

    # BJT C-B-E ordering from pin names (1=E -> 0, 2=B -> BASE, 3=C -> COL).
    assert "Q1 COL BASE 0 2N3904" in lines

    # IC subcircuit call includes unconnected pins as unique NC_* nodes and pin comments.
    u1_line = next(ln for ln in lines if ln.startswith("X_U1 "))
    assert " 0 NC_U1_2 NC_U1_3 NC_U1_4 NC_U1_5 NC_U1_6 NC_U1_7 +5V NE555" in u1_line
    assert "1=GND" in u1_line and "8=VCC" in u1_line

    # Stub comments are emitted for referenced models and subcircuits.
    assert "* .model 1N4007 D()" in lines
    assert "* .model 2N3904 NPN()" in lines
    assert "* .subckt NE555 GND TRIG OUT RESET CTRL THRES DISCH VCC" in lines
    assert "* .ends NE555" in lines


def test_spice_netlist_keeps_secondary_ground_separate_and_handles_mosfet() -> None:
    doc = create_empty_document(DocumentMeta(name="FET", created="", modified=""))
    lookup = footprint_lookup()
    bus = BoardBus(
        doc,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(doc)),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="M1",
            footprint_id="to220",
            anchor=HoleCoord(2, 2),
            value="IRLZ44N",
            pin_names=(("1", "G"), ("2", "D"), ("3", "S")),
            symbol="nmos",
        ),
    )
    bus.dispatch(
        "netlist.import",
        ImportNetlistPayload(
            nets=(
                Net(id="n-gnd", name="GND", nodes=(NetNode("M1", "3"),), net_class="ground"),
                Net(id="n-agnd", name="AGND", nodes=(NetNode("M1", "1"),), net_class="ground"),
            )
        ),
    )
    cir = export_spice_netlist(bus.system_document, lookup)
    lines = cir.splitlines()
    # D=NC_M1_2, G=AGND, S=0, Bulk=0 (tied to S).
    assert "M1 NC_M1_2 AGND 0 0 IRLZ44N" in lines
    assert "* .model IRLZ44N NMOS()" in lines


def test_a_jfet_is_a_j_card_with_its_leads_in_spices_order() -> None:
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    bus = BoardBus(document, create_standard_registry(), CommandContext(next_id=create_document_id_generator(document)))
    legs = (("1", "D"), ("2", "S"), ("3", "G"))
    bus.dispatch("component.place", PlaceComponentPayload(
        ref="Q1", footprint_id="to92", anchor=HoleCoord(2, 2), value="J201", pin_names=legs, symbol="njf"))
    bus.dispatch("netlist.import", ImportNetlistPayload(nets=(
        Net(id="n-gnd", name="GND", nodes=(NetNode("Q1", "2"),), net_class="ground"),
        Net(id="n-in", name="IN", nodes=(NetNode("Q1", "3"),), net_class="signal"),
        Net(id="n-out", name="OUT", nodes=(NetNode("Q1", "1"),), net_class="signal"))))
    lines = export_spice_netlist(bus.system_document, footprint_lookup()).splitlines()
    assert "J_Q1 OUT IN 0 J201" in lines and "* .model J201 NJF()" in lines


def test_a_battery_is_a_source_and_not_a_stub() -> None:
    """Every circuit drawn with its battery came out with no source in it. The voltage is the
    one its value or its net states; nobody's guess is written as if it were known."""
    doc = create_empty_document(DocumentMeta(name="Lamp", created="", modified=""))
    bus = BoardBus(
        doc,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(doc)),
    )
    for ref, value in (("BT1", "9V"), ("BT2", "AA holder"), ("BT3", "AA holder")):
        assert bus.dispatch(
            "part.add",
            AddPartPayload(
                ref=ref, footprint_id="wire-2", value=value, symbol="battery",
                # The second one's plus is its pin 2: the names say which, not the order.
                pin_names=(("1", "+"), ("2", "-")) if ref != "BT2" else (("1", "-"), ("2", "+")),
            ),
        ).ok
    ends = (("VBAT", None, NetNode("BT1", "1")), ("VLOGIC", 3.0, NetNode("BT2", "2")),
            ("VSPARE", None, NetNode("BT3", "1")))
    grounds = (NetNode("BT1", "2"), NetNode("BT2", "1"), NetNode("BT3", "2"))
    nets = [Net(id=f"n{i}", name=name, nodes=(node,), voltage_v=volts)
            for i, (name, volts, node) in enumerate(ends)]
    nets.append(Net(id="g", name="GND", nodes=grounds, net_class="ground"))
    assert bus.dispatch("netlist.import", ImportNetlistPayload(nets=tuple(nets))).ok

    lines = export_spice_netlist(bus.system_document, footprint_lookup()).splitlines()
    assert "V_BT1 VBAT 0 DC 9" in lines
    assert "V_BT2 VLOGIC 0 DC 3" in lines
    assert any(line.startswith("X_BT3 VSPARE 0 AA_holder") for line in lines)
    assert [line for line in lines if "nobody has said" in line and line.startswith("* BT3")]


def _circuit_of(parts: list[AddPartPayload], nets: dict[str, tuple[NetNode, ...]]) -> list[str]:
    doc = create_empty_document(DocumentMeta(name="Parts", created="", modified=""))
    bus = BoardBus(
        doc, create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(doc)),
    )
    for part in parts:
        assert bus.dispatch("part.add", part).ok
    made = tuple(Net(id=f"n{i}", name=name, nodes=nodes) for i, (name, nodes) in enumerate(nets.items()))
    assert bus.dispatch("netlist.import", ImportNetlistPayload(nets=made)).ok
    return export_spice_netlist(bus.system_document, footprint_lookup()).splitlines()


def test_a_potentiometer_is_its_two_halves_and_not_a_stub() -> None:
    """The wiper is the pin that says so, else the middle one; the turn can be set."""
    lines = _circuit_of(
        [
            AddPartPayload(ref="RV1", footprint_id="wire-3", value="B10K", symbol="potentiometer"),
            AddPartPayload(ref="RV2", footprint_id="wire-3", value="50k", symbol="potentiometer",
                           pin_names=(("1", "W"), ("2", "A"), ("3", "B"))),
            AddPartPayload(ref="RV3", footprint_id="wire-3", value="volume", symbol="potentiometer"),
        ],
        {name: tuple(NetNode(f"RV{n}", pin) for n in (1, 2, 3))
         for name, pin in (("ONE", "1"), ("TWO", "2"), ("THREE", "3"))},
    )
    assert ".param turn_RV1=0.5" in lines
    assert "RV1_1 ONE TWO {10000*turn_RV1}" in lines
    assert "RV1_2 TWO THREE {10000*(1-turn_RV1)}" in lines
    assert "RV2_1 TWO ONE {50000*turn_RV2}" in lines
    assert "RV2_2 ONE THREE {50000*(1-turn_RV2)}" in lines
    # Nothing in its value is a resistance, so none is made up.
    assert "X_RV3 ONE TWO THREE volume" in lines


def test_a_stub_has_one_number_of_pins_and_no_nets_name() -> None:
    """ngspice loaded nothing of the ATmega example: its RESET button on the RESET net was
    taken for the chip's own subcircuit. Two parts of one value and unlike pins do the same."""
    lines = _circuit_of(
        [
            AddPartPayload(ref="SW1", footprint_id="wire-2", value="RESET"),
            AddPartPayload(ref="J1", footprint_id="wire-2", value="POWER"),
            AddPartPayload(ref="J2", footprint_id="wire-3", value="POWER"),
            AddPartPayload(ref="J3", footprint_id="wire-3", value="POWER"),
        ],
        {"RESET": (NetNode("SW1", "1"), NetNode("J1", "1"))},
    )
    assert "X_SW1 RESET NC_SW1_2 RESET_2pin" in lines
    assert "X_J1 RESET NC_J1_2 POWER" in lines
    assert "X_J2 NC_J2_1 NC_J2_2 NC_J2_3 POWER_3pin" in lines
    assert "X_J3 NC_J3_1 NC_J3_2 NC_J3_3 POWER_3pin" in lines
    assert [line for line in lines if line.startswith("* .subckt ")] == [
        "* .subckt POWER 1 2", "* .subckt POWER_3pin 1 2 3", "* .subckt RESET_2pin 1 2",
    ]


@pytest.mark.parametrize(("value", "kind", "said"), [
    ("10 kΩ", "R", "10k"), ("1 M", "R", "1meg"), ("4,7k", "R", "4.7k"), ("4m7", "R", "4.7meg"), ("10 000", "R", "10k"),
    ("10k 1%", "R", "10k"), ("0R1", "R", "100m"), ("0", "R", "0"),
    ("100 nF", "C", "100n"), ("104", "C", "100n"), ("470 µF 16V", "C", "470u"), ("0,1uF", "C", "100n"),
    ("100 µH", "L", "100u"),
    ("100uH", "R", None), ("1N4148", "R", None), ("500mA", "R", None), ("22", "C", None),
])
def test_a_value_is_what_the_apps_own_simulation_reads(value: str, kind: str, said: str | None) -> None:
    """The first word was taken as it stood: ten ohms for "10 kΩ", a hundred farads for "100 nF"."""
    assert spice_value(value, kind) == said


def test_a_part_with_no_value_or_not_a_number_says_so_in_the_file() -> None:
    lines = _circuit_of([
        AddPartPayload(ref="R1", footprint_id="r-axial-3", value=""),
        AddPartPayload(ref="R2", footprint_id="r-axial-3", value="NTC 10k"),
    ], {"A": (NetNode("R1", "1"), NetNode("R2", "1"))})
    assert "* R1 has no value: 1k stands in for it." in lines and "R1 A NC_R1_2 1k" in lines
    assert "* R2: its value is not one SPICE has a number for, so it is a stub." in lines
    assert "X_R2 A NC_R2_2 NTC_10k" in lines


def test_nets_that_differ_by_their_capitals_stay_apart_and_no_signal_is_ground() -> None:
    """SPICE tells no capitals from small letters, and ngspice reads "gnd" as node 0."""
    parts = [AddPartPayload(ref=f"R{n}", footprint_id="r-axial-3", value="1k") for n in (1, 2)]
    lines = _circuit_of(parts, {
        "Out": (NetNode("R1", "1"),), "OUT": (NetNode("R1", "2"),),
        "gnd": (NetNode("R2", "1"),), "NC_R2_2": (),
    })
    nodes = [node.lower() for line in lines if line.startswith("R") for node in line.split()[1:3]]
    assert len(set(nodes)) == 4 and not {"0", "gnd"} & set(nodes)


def test_two_references_spice_would_call_one_get_two_names() -> None:
    lines = _circuit_of([
        AddPartPayload(ref=ref, footprint_id="r-axial-3", value="1k") for ref in ("R1", "r1", "R_1", "R 1")
    ], {"A": (NetNode("R1", "1"),)})
    names = [line.split()[0].lower() for line in lines if line[:1] in "Rr"]
    assert len(names) == len(set(names)) == 4


@pytest.mark.parametrize("symbol", ["npn", "nmos", "njf"])
def test_a_transistor_nobody_named_the_leads_of_is_left_a_stub(symbol: PartSymbol) -> None:
    """Taken in pin order it was a collector, a base and an emitter: right for a BC547 and wrong for a
    2N3904, without a word."""
    lines = _circuit_of(
        [AddPartPayload(ref="Q1", footprint_id="to92", value="X1", symbol=symbol)], {"A": (NetNode("Q1", "1"),)})
    assert "X_Q1 A NC_Q1_2 NC_Q1_3 X1" in lines
    assert any(line.startswith("* Q1: nobody has said which lead is which") for line in lines)


def test_two_batteries_in_series_each_give_their_own_voltage() -> None:
    """The upper one's plus is at 3 V and it gives 1.5: the net's voltage is not the cell's."""
    doc = create_empty_document(DocumentMeta(name="Two", created="", modified=""))
    bus = BoardBus(doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc)))
    for ref in ("BT1", "BT2"):
        assert bus.dispatch("part.add", AddPartPayload(
            ref=ref, footprint_id="wire-2", value="1.5V", symbol="battery", pin_names=(("1", "+"), ("2", "-")))).ok
    assert bus.dispatch("netlist.import", ImportNetlistPayload(nets=(
        Net(id="a", name="V3", nodes=(NetNode("BT1", "1"),), net_class="power", voltage_v=3.0),
        Net(id="b", name="MID", nodes=(NetNode("BT1", "2"), NetNode("BT2", "1"))),
        Net(id="c", name="GND", nodes=(NetNode("BT2", "2"),), net_class="ground")))).ok
    lines = export_spice_netlist(bus.system_document, footprint_lookup()).splitlines()
    assert "V_BT1 V3 MID DC 1.5" in lines and "V_BT2 MID 0 DC 1.5" in lines
