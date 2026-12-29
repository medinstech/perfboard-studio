"""What a KiCad netlist's components are, on a perfboard (``parsers.kicad_parts``).

What is pinned: a KiCad footprint name is read for the package it measures; a value names a
catalog part when its package agrees; a netlist's pin numbers are renumbered to the real
part's where the names say they differ -- KiCad's LED (pin 1 = K), a generic EBC transistor
given a BC547's value -- and left alone where the names cannot settle it; and an import,
from the window or over MCP, places each part with its value and names beside what it
connects to.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from perfboard_studio.commands import create_empty_document
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.mcp.session import BoardSession, new_board
from perfboard_studio.model import DocumentMeta, SchematicPart
from perfboard_studio.parsers.kicad import KicadNetlistImport, parse_kicad_netlist
from perfboard_studio.parsers.kicad_parts import (
    NetlistPlan,
    catalog_part_for,
    import_notes,
    kicad_footprint_ids,
    pin_renumbering,
    plan_import,
    plan_refresh,
)

LOOKUP = footprint_lookup()


def _first(kicad_footprint: str) -> str | None:
    ids, _note = kicad_footprint_ids(kicad_footprint)
    return next((fid for fid in ids if LOOKUP(fid) is not None), None)


@pytest.mark.parametrize(
    ("kicad", "expected"),
    [
        ("Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal", "r-axial-4"),
        ("Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal", "r-axial-3"),
        ("Resistor_THT:R_Axial_DIN0414_L11.9mm_D4.5mm_P20.32mm_Horizontal", "axial-8h-11.9x4.5"),
        # The body is the DIN size, not the span (#16): a 1/8 W 0204 is not the registry's
        # 0207 on any span, and a 0207 on six holes is not the registry's 0309.
        ("Resistor_THT:R_Axial_DIN0204_L3.6mm_D1.6mm_P5.08mm_Horizontal", "axial-2h-3.6x1.6"),
        ("Resistor_THT:R_Axial_DIN0204_L3.6mm_D1.6mm_P7.62mm_Horizontal", "axial-3h-3.6x1.6"),
        ("Resistor_THT:R_Axial_DIN0204_L3.6mm_D1.6mm_P10.16mm_Horizontal", "axial-4h-3.6x1.6"),
        ("Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P15.24mm_Horizontal", "axial-6h-6.5x2.5"),
        ("Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P12.70mm_Horizontal", "r-axial-5"),
        ("Resistor_THT:R_Axial_DIN0309_L9.0mm_D3.2mm_P15.24mm_Horizontal", "r-axial-6"),
        ("Resistor_THT:R_Axial_DIN0309_L9.0mm_D3.2mm_P12.70mm_Horizontal", "axial-5h-9x3.6"),
        # A 0309 on a span shorter than its body is not believed: the registry's resistor
        # for the span, as before sizes were read, not a body past both holes.
        ("Resistor_THT:R_Axial_DIN0309_L9.0mm_D3.2mm_P7.62mm_Horizontal", "r-axial-3"),
        ("Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal", "d-do41"),
        ("Diode_THT:D_DO-35_SOD27_P7.62mm_Horizontal", "d-do35"),
        ("Diode_THT:D_DO-201AD_P15.24mm_Horizontal", "axial-6h-9.5x5.3-pol"),
        ("Capacitor_THT:CP_Radial_D6.3mm_P2.50mm", "c-elec-d6.3-p1-h11"),
        ("Capacitor_THT:CP_Radial_D5.0mm_P2.00mm", "c-elec-d5-p1-h11"),
        ("Capacitor_THT:CP_Radial_D10.0mm_P5.00mm", "c-elec-d10-p2-h12.5"),
        ("Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm", "c-disc-d5-p2-t2.5"),
        ("Capacitor_THT:C_Rect_L7.2mm_W2.5mm_P5.00mm_FKS2_FKP2_MKS2_MKP2", "c-film-7.2x2.5x5-p2"),
        ("Package_DIP:DIP-8_W7.62mm", "dip-8"),
        ("Package_DIP:DIP-16_W7.62mm_Socket", "dip-16"),
        ("Package_DIP:DIP-40_W15.24mm", "dip-40-wide"),
        ("Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical", "hdr-1x4"),
        # A socket is a female header, and a _Horizontal strip is right-angle.
        ("Connector_PinSocket_2.54mm:PinSocket_2x08_P2.54mm_Vertical", "skt-2x8"),
        ("Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Horizontal", "hdr-1x4-ra"),
        ("Connector_PinSocket_2.54mm:PinSocket_1x06_P2.54mm_Horizontal", "skt-1x6-ra"),
        ("Connector_PinHeader_2.54mm:PinHeader_2x05_P2.54mm_Horizontal", "hdr-2x5-ra-std"),
        ("Connector_IDC:IDC-Header_2x05_P2.54mm_Vertical", "idc-2x5-std"),
        (
            "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal",
            "screw-terminal-2",
        ),
        (
            "TerminalBlock_Phoenix:PhoenixContact_MSTBVA_2,5_3-G-5,08_1x03_P5.08mm_Vertical",
            "screw-terminal-3-v",
        ),
        ("TerminalBlock:TerminalBlock_bornier-4_P5.08mm", "screw-terminal-4"),
        ("LED_THT:LED_D5.0mm", "led-5mm"),
        ("LED_THT:LED_D3.0mm_Clear", "led-3mm"),
        ("Package_TO_SOT_THT:TO-92_Inline", "to92"),
        ("Package_TO_SOT_THT:TO-220-3_Vertical", "to220"),
        ("Crystal:Crystal_HC49-4H_Vertical", "xtal-hc49"),
        ("Button_Switch_THT:SW_PUSH_6mm", "sw-tactile-6x6"),
        ("Button_Switch_THT:SW_PUSH_6mm_H5mm", "sw-tactile-6x6"),
        ("Button_Switch_THT:SW_PUSH-12mm_Wuerth-430476085716", "sw-tactile-12x12"),
    ],
)
def test_a_kicad_footprint_name_is_read_for_its_package(kicad: str, expected: str) -> None:
    assert _first(kicad) == expected


@pytest.mark.parametrize(
    ("kicad", "says"),
    [
        # A SOIC now goes on a DIP adapter (test_smd_adapter.py); a chip resistor still has
        # nothing to go on.
        ("Resistor_SMD:R_0805_2012Metric", "surface-mount"),
        ("Package_TO_SOT_SMD:SOT-23", "surface-mount"),
        # Every relay but the measured SRD (relay-srd) still says why it was not mapped.
        ("Relay_THT:Relay_DPDT_Finder_30.22", "relay"),
        ("Button_Switch_THT:SW_PUSH_1P1T_6x3.5mm_H4.3_APEM_MJTP1243", "push button"),
        ("Module:Arduino_Nano", "module"),
        ("Package_TO_SOT_THT:TO-220-3_Horizontal_TabDown", "upright"),
        # Stood on end is mapped (test_axial_upright.py) -- unless the second lead lands
        # between two holes, which no hole on this board is.
        ("Resistor_THT:R_Axial_DIN0204_L3.6mm_D1.6mm_P1.90mm_Vertical", "laid flat"),
        ("Diode_THT:D_DO-35_SOD27_P3.81mm_Vertical_AnodeUp", "laid flat"),
    ],
)
def test_what_is_not_mapped_says_why(kicad: str, says: str) -> None:
    ids, note = kicad_footprint_ids(kicad)
    assert ids == [] and says in note


def test_an_unknown_name_maps_to_nothing_and_says_nothing() -> None:
    assert kicad_footprint_ids("MyLibrary:WeirdThing") == ([], "")


@pytest.mark.parametrize(
    ("value", "lib_part", "expected"),
    [
        ("BC547B", None, "bc547"),
        ("NE555P", None, "ne555"),
        ("L7805CV", None, "7805"),
        ("LM7805", None, "7805"),
        ("1N4007", None, "1n4007"),
        ("IRF9540NPBF", None, "irf9540n"),
        ("ATmega328P-PU", None, "atmega328p"),
        ("", "Timer:NE555P", "ne555"),
        ("LM350T", None, None),  # an LM350 is not an LM35
        ("10k", None, None),
        ("100nF", None, None),
        ("LED", None, None),
    ],
)
def test_a_value_names_a_catalog_part(value: str, lib_part: str | None, expected: str | None) -> None:
    part = catalog_part_for(value, lib_part)
    assert (part.id if part else None) == expected


def test_names_renumber_only_when_they_settle_it() -> None:
    led = (("1", "A"), ("2", "K"))
    assert pin_renumbering((("1", "K"), ("2", "A")), led, {"1", "2"}) == {"1": "2", "2": "1"}
    assert pin_renumbering((("1", "A"), ("2", "K")), led, {"1", "2"}) == {}
    # A name on two pins of the part is one node on it -- a module's two GNDs -- so either
    # will do, and it is the first.
    assert pin_renumbering((("1", "GND"),), (("1", "X"), ("4", "GND"), ("8", "GND")), {"1"}) == {
        "1": "4"
    }
    # A name the schematic has more of than the part does is not settled.
    assert pin_renumbering((("1", "GND"), ("2", "GND")), (("4", "GND"),), {"1", "2"}) == {}
    # Moving pin 1 onto pin 3 while the schematic still uses pin 3 as itself would join them.
    assert pin_renumbering((("1", "C"),), (("3", "C"),), {"1", "3"}) == {}


# ------------------------------------------------------------------- a whole netlist

NETLIST = """(export (version "E")
  (design (source "t.kicad_sch") (tool "Eeschema 8.0.4"))
  (components
    (comp (ref "Q1") (value "BC547")
      (footprint "Package_TO_SOT_THT:TO-92_Inline")
      (libsource (lib "Device") (part "Q_NPN_EBC")))
    (comp (ref "Q2") (value "2N4401")
      (footprint "Package_TO_SOT_THT:TO-92_Inline")
      (libsource (lib "Device") (part "Q_NPN_EBC")))
    (comp (ref "D1") (value "RED")
      (footprint "LED_THT:LED_D5.0mm") (libsource (lib "Device") (part "LED")))
    (comp (ref "D2") (value "GREEN")
      (footprint "LED_THT:LED_D3.0mm") (libsource (lib "Device") (part "LED")))
    (comp (ref "U1") (value "NE555P")
      (footprint "Package_DIP:DIP-8_W7.62mm") (libsource (lib "Timer") (part "NE555P")))
    (comp (ref "U2") (value "L7805")
      (footprint "Package_TO_SOT_THT:TO-220-3_Vertical")
      (libsource (lib "Regulator_Linear") (part "L7805")))
    (comp (ref "U3") (value "LM358")
      (footprint "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm")
      (libsource (lib "Amplifier_Operational") (part "LM358")))
    (comp (ref "C1") (value "100u")
      (footprint "Capacitor_THT:CP_Radial_D6.3mm_P2.50mm")
      (libsource (lib "Device") (part "C_Polarized")))
    (comp (ref "R1") (value "4k7")
      (footprint "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal")
      (libsource (lib "Device") (part "R")))
    (comp (ref "K1") (value "SRD-05VDC")
      (footprint "Relay_THT:Relay_SPDT_SANYOU_SRD_Series_Form_C")
      (libsource (lib "Relay") (part "SANYOU_SRD_Form_C")))
    (comp (ref "J1") (value "PWR")
      (footprint "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical")
      (libsource (lib "Connector_Generic") (part "Conn_01x02"))))
  (nets
    (net (code "1") (name "GND")
      (node (ref "Q1") (pin "1") (pinfunction "E") (pintype "passive"))
      (node (ref "Q2") (pin "1") (pinfunction "E") (pintype "passive"))
      (node (ref "D1") (pin "1") (pinfunction "K") (pintype "passive"))
      (node (ref "D2") (pin "1"))
      (node (ref "U1") (pin "1") (pinfunction "GND") (pintype "power_in"))
      (node (ref "U2") (pin "2") (pinfunction "GND") (pintype "power_in"))
      (node (ref "U3") (pin "4") (pinfunction "V-") (pintype "power_in"))
      (node (ref "C1") (pin "2") (pinfunction "~") (pintype "passive"))
      (node (ref "K1") (pin "2"))
      (node (ref "J1") (pin "2") (pinfunction "Pin_2") (pintype "passive")))
    (net (code "2") (name "COLL")
      (node (ref "Q1") (pin "3") (pinfunction "C") (pintype "passive"))
      (node (ref "Q2") (pin "3") (pinfunction "C") (pintype "passive"))
      (node (ref "K1") (pin "1"))
      (node (ref "R1") (pin "1") (pinfunction "~") (pintype "passive")))
    (net (code "3") (name "BASE")
      (node (ref "Q1") (pin "2") (pinfunction "B") (pintype "input"))
      (node (ref "Q2") (pin "2") (pinfunction "B") (pintype "input"))
      (node (ref "U1") (pin "3") (pinfunction "Q") (pintype "output")))
    (net (code "4") (name "+5V")
      (node (ref "U2") (pin "3") (pinfunction "VO") (pintype "power_out"))
      (node (ref "U1") (pin "8") (pinfunction "VCC") (pintype "power_in"))
      (node (ref "U3") (pin "8") (pinfunction "V+") (pintype "power_in"))
      (node (ref "D1") (pin "2") (pinfunction "A") (pintype "passive"))
      (node (ref "D2") (pin "2"))
      (node (ref "R1") (pin "2") (pinfunction "~") (pintype "passive"))
      (node (ref "C1") (pin "1") (pinfunction "+") (pintype "passive")))
    (net (code "5") (name "VIN")
      (node (ref "U2") (pin "1") (pinfunction "VI") (pintype "power_in"))
      (node (ref "J1") (pin "1") (pinfunction "Pin_1") (pintype "passive")))))
"""


def _plan():
    imported = parse_kicad_netlist(NETLIST)
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    return plan_import(imported, document, LOOKUP)


def _pins(plan, net_name: str) -> set[tuple[str, str]]:
    net = next(n for n in plan.nets if n.name == net_name)
    return {(node.component_ref, node.pin) for node in net.nodes}


def test_the_parser_keeps_what_each_pin_is_called() -> None:
    imported = parse_kicad_netlist(NETLIST)
    q1 = next(c for c in imported.components if c.ref == "Q1")
    assert q1.pin_functions == (("1", "E"), ("2", "B"), ("3", "C"))
    d2 = next(c for c in imported.components if c.ref == "D2")
    assert d2.pin_functions == ()


def test_each_part_is_read_for_what_it_is() -> None:
    plan = _plan()
    got = {ref: (s.footprint_id, s.source, s.part_id, s.value) for ref, s in plan.suggestions.items()}
    assert got["Q1"] == ("to92", "catalog", "bc547", "BC547")
    assert got["Q2"] == ("to92", "kicad", None, "2N4401")
    assert got["D1"] == ("led-5mm", "kicad", None, "RED")
    assert got["U1"] == ("dip-8", "catalog", "ne555", "NE555P")
    assert got["U2"] == ("to220", "catalog", "7805", "L7805")
    # Surface-mount in the schematic, the catalog's LM358 on a DIP adapter here -- and said.
    assert got["U3"] == ("adp-soic-8", "catalog", "lm358", "LM358")
    assert any("DIP adapter" in line for line in plan.notes["U3"])
    assert got["C1"] == ("c-elec-d6.3-p1-h11", "kicad", None, "100u")
    assert got["R1"] == ("r-axial-4", "kicad", None, "4k7")
    # KiCad's SANYOU SRD is the one relay whose legs are measured, numbered as KiCad
    # numbers it -- so the netlist's pins land as drawn, and nothing needs saying.
    assert got["K1"] == ("relay-srd", "kicad", None, "SRD-05VDC")
    assert "K1" not in plan.notes
    assert got["J1"] == ("hdr-1x2", "kicad", None, "PWR")


def test_a_generic_ebc_symbol_given_a_bc547s_value_is_wired_for_the_real_bc547() -> None:
    """The symbol says pin 1 is the emitter; a BC547's pin 1 is its collector. The emitter's
    net goes to the BC547's emitter, pin 3."""
    plan = _plan()
    assert ("Q1", "3") in _pins(plan, "GND") and ("Q1", "1") in _pins(plan, "COLL")
    assert ("Q1", "2") in _pins(plan, "BASE")
    assert any("renumbered" in line for line in plan.notes["Q1"])
    # A 2N4401 is not in the catalog: nothing to renumber against, and its names printed.
    assert ("Q2", "1") in _pins(plan, "GND")
    assert dict(plan.suggestions["Q2"].pin_names) == {"1": "E", "2": "B", "3": "C"}


def test_an_led_is_wired_anode_to_this_librarys_pin_1() -> None:
    """KiCad's LED is pin 1 = K. D1 says so in its names; D2 says nothing and is read by
    KiCad's own numbering of LED_D3.0mm."""
    plan = _plan()
    for ref in ("D1", "D2"):
        assert (ref, "2") in _pins(plan, "GND") and (ref, "1") in _pins(plan, "+5V"), ref
        assert any("renumbered" in line for line in plan.notes[ref])
    # Two legs and a polarity mark: no names printed beside them.
    assert plan.suggestions["D1"].pin_names == ()


def test_what_needs_no_renumbering_is_left_exactly_as_it_was() -> None:
    plan = _plan()
    assert ("U1", "1") in _pins(plan, "GND") and ("U1", "8") in _pins(plan, "+5V")
    assert ("U2", "1") in _pins(plan, "VIN") and ("U2", "3") in _pins(plan, "+5V")
    for ref in ("U1", "U2", "C1", "R1", "J1"):
        assert not any("renumbered" in line for line in plan.notes.get(ref, ())), ref


def test_a_part_already_on_the_board_is_renumbered_by_its_own_names() -> None:
    """A re-import after the parts are placed reads the board's parts, not a guess."""
    session = BoardSession(document=new_board(cols=30, rows=20))
    session.place_component("D1", "led-5mm", "C3")
    imported = parse_kicad_netlist(NETLIST)
    plan = plan_import(imported, session.document, session.lookup)
    assert "D1" not in plan.suggestions
    assert ("D1", "2") in _pins(plan, "GND")


# ------------------------------------------------------------------- over MCP


def test_an_agent_imports_and_places_in_one_call(tmp_path: Path) -> None:
    path = tmp_path / "t.net"
    path.write_text(NETLIST, encoding="utf-8")
    session = BoardSession(document=new_board(cols=40, rows=30))
    result = session.import_netlist(str(path), place_missing=True)
    assert result["ok"], result
    assert "Q1" in result["notes"]
    assert {entry["ref"] for entry in result["suggested_parts"]} == {
        "Q1", "Q2", "D1", "D2", "U1", "U2", "U3", "C1", "R1", "K1", "J1"
    }
    assert result["missing_components"] == []
    q1 = next(c for c in session.document.components if c.ref == "Q1")
    assert q1.value == "BC547" and dict(q1.pin_names)["1"] == "C"
    # One undo takes every placed part back, and its label counts them in words.
    placed = len(session.document.components)
    assert session.undo()["undone"] == f"Place {placed} imported parts"
    assert session.document.components == ()


def test_without_place_missing_nothing_is_placed(tmp_path: Path) -> None:
    path = tmp_path / "t.net"
    path.write_text(NETLIST, encoding="utf-8")
    session = BoardSession(document=new_board(cols=40, rows=30))
    result = session.import_netlist(str(path))
    assert result["ok"] and "placed" not in result
    assert len(result["missing_components"]) == 11


def test_a_push_button_is_wired_across_its_switched_pair() -> None:
    """KiCad's switch symbol is two pins, and they are the pair pressing it joins. On the
    button as made they land on pins 1 and 2, one side of it, 4.5 mm apart -- where the old
    guess put them on sw-tactile's pins 1 and 2, which that footprint calls one node."""
    footprint = LOOKUP("sw-tactile-6x6")
    assert footprint is not None
    where = {pin.number: (pin.d_col, pin.d_row, pin.name) for pin in footprint.pins}
    assert where == {"1": (0, 0, "A"), "2": (0, 2, "B"), "3": (3, 0, "A"), "4": (3, 2, "B")}
    netlist = NETLIST.replace(
        '(comp (ref "J1")',
        '(comp (ref "SW1") (value "RESET") (footprint "Button_Switch_THT:SW_PUSH_6mm")'
        ' (libsource (lib "Switch") (part "SW_Push"))) (comp (ref "J1")',
    ).replace(
        '(node (ref "J1") (pin "1") (pinfunction "Pin_1") (pintype "passive"))',
        '(node (ref "J1") (pin "1") (pinfunction "Pin_1") (pintype "passive"))'
        ' (node (ref "SW1") (pin "1") (pinfunction "1") (pintype "passive"))',
    )
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(parse_kicad_netlist(netlist), document, LOOKUP)
    switch = plan.suggestions["SW1"]
    assert (switch.footprint_id, switch.source) == ("sw-tactile-6x6", "kicad")
    assert "SW1" not in plan.notes


def test_the_catalog_has_the_buttons_as_made() -> None:
    from perfboard_studio.catalog import catalog_part, search_catalog

    for part_id, footprint in (("tact-6x6", "sw-tactile-6x6"), ("tact-12x12", "sw-tactile-12x12")):
        part = catalog_part(part_id)
        assert part is not None and part.footprint_id == footprint
        assert LOOKUP(footprint) is not None
    assert [p.id for p in search_catalog("push button")] == ["tact-6x6", "tact-12x12", "push-button-panel"]


NANO_NETLIST = """(export (version "E")
  (components
    (comp (ref "A1") (value "Arduino_Nano_v3.x") (footprint "Module:Arduino_Nano")
      (libsource (lib "MCU_Module") (part "Arduino_Nano_v3.x")))
    (comp (ref "R1") (value "1k")
      (footprint "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal")
      (libsource (lib "Device") (part "R"))))
  (nets
    (net (code "1") (name "GND")
      (node (ref "A1") (pin "4") (pinfunction "GND") (pintype "power_in"))
      (node (ref "A1") (pin "29") (pinfunction "GND") (pintype "power_in"))
      (node (ref "R1") (pin "2") (pinfunction "~") (pintype "passive")))
    (net (code "2") (name "LED")
      (node (ref "A1") (pin "5") (pinfunction "D2") (pintype "bidirectional"))
      (node (ref "R1") (pin "1") (pinfunction "~") (pintype "passive")))
    (net (code "3") (name "/RST")
      (node (ref "A1") (pin "3") (pinfunction "~{RESET}") (pintype "input"))
      (node (ref "A1") (pin "19") (pinfunction "A0") (pintype "input")))))
"""


def test_a_kicad_module_is_renumbered_across_its_rows() -> None:
    """KiCad numbers an Arduino Nano down one side and up the other; the catalog's Nano is
    numbered across its rows. Every pin is found by name -- ``~{RESET}`` is RESET, and the
    two GNDs, one net, go to the Nano's two GNDs in order -- and the module note that the
    footprint alone would give is not said, since the catalog part answers it."""
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(parse_kicad_netlist(NANO_NETLIST), document, LOOKUP)
    nano = plan.suggestions["A1"]
    assert (nano.source, nano.part_id) == ("catalog", "arduino-nano")
    names = dict(nano.pin_names)
    pins = {
        net.name: {node.pin for node in net.nodes if node.component_ref == "A1"}
        for net in plan.nets
    }
    assert {names[p] for p in pins["GND"]} == {"GND"} and len(pins["GND"]) == 2
    assert {names[p] for p in pins["LED"]} == {"D2"}
    assert {names[p] for p in pins["/RST"]} == {"RESET", "A0"}
    assert not any("module" in line for line in plan.notes["A1"])
    assert any("renumbered" in line for line in plan.notes["A1"])


def test_two_pins_of_one_name_in_different_nets_are_not_guessed_at() -> None:
    """Two "+" inputs of a dual op-amp are not interchangeable: matched in order they could
    swap its channels. Nothing moves."""
    part = (("3", "+"), ("5", "+"))
    schematic = (("5", "+"), ("7", "+"))
    assert pin_renumbering(schematic, part, {"5", "7"}, {"5": "a", "7": "b"}) == {}
    assert pin_renumbering(schematic, part, {"5", "7"}, {"5": "a", "7": "a"}) == {"5": "3", "7": "5"}


REFRESH_NETLIST = """(export (version "E")
  (components
    (comp (ref "R1") (value "4.7k")
      (footprint "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P15.24mm_Horizontal")
      (libsource (lib "Device") (part "R")))
    (comp (ref "R2") (value "10k")
      (footprint "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal")
      (libsource (lib "Device") (part "R")))
    (comp (ref "R3") (value "330")
      (footprint "Custom:Unmapped_Resistor")
      (libsource (lib "Device") (part "R")))
    (comp (ref "U1") (value "NE555P")
      (footprint "Package_DIP:DIP-8_W7.62mm")
      (libsource (lib "Timer") (part "NE555P"))))
  (nets
    (net (code "1") (name "GND")
      (node (ref "R1") (pin "1") (pinfunction "~") (pintype "passive"))
      (node (ref "R2") (pin "1") (pinfunction "~") (pintype "passive"))
      (node (ref "R3") (pin "1") (pinfunction "~") (pintype "passive"))
      (node (ref "U1") (pin "1") (pinfunction "GND") (pintype "power_in")))))
"""


def test_plan_refresh_detects_value_and_footprint_diffs_and_skips_guesses() -> None:
    from perfboard_studio.command import CommandBus, CommandContext
    from perfboard_studio.commands import (
        AddPartPayload,
        PlaceComponentPayload,
        create_document_id_generator,
        create_standard_registry,
    )
    from perfboard_studio.model import HoleCoord
    from perfboard_studio.parsers.kicad_parts import plan_refresh

    doc = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    bus = CommandBus(
        doc,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(doc)),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="R1", footprint_id="r-axial-4", anchor=HoleCoord(2, 2), value="10k"
        ),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="R2", footprint_id="r-axial-4", anchor=HoleCoord(2, 5), value="10k"
        ),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="R3", footprint_id="r-axial-5", anchor=HoleCoord(2, 8), value="220"
        ),
    )
    bus.dispatch(
        "part.add",
        AddPartPayload(ref="U1", footprint_id="dip-8", value="LM555"),
    )

    refreshes = {
        r.ref: r
        for r in plan_refresh(parse_kicad_netlist(REFRESH_NETLIST), bus.document, LOOKUP)
    }
    # R2 is unchanged; omitted.
    assert "R2" not in refreshes
    # R1 changed value AND footprint (DIN0207 on 6 holes -> axial-6h-6.5x2.5).
    assert refreshes["R1"].placed is True
    assert refreshes["R1"].new_value == "4.7k"
    assert refreshes["R1"].new_footprint_id == "axial-6h-6.5x2.5"
    # R3 has an unmapped KiCad footprint (guess) -> value updates, existing footprint stays untouched.
    assert refreshes["R3"].new_value == "330"
    assert refreshes["R3"].new_footprint_id is None
    # U1 is an unplaced schematic part matched in catalog -> value, pin names and roles update.
    assert refreshes["U1"].placed is False
    assert refreshes["U1"].new_value == "NE555P"
    assert refreshes["U1"].new_pin_names is not None and refreshes["U1"].new_pin_roles is not None


def test_refresh_parts_command_is_one_undo_step_and_respects_locks() -> None:
    from perfboard_studio.command import CommandBus, CommandContext
    from perfboard_studio.commands import (
        AddBoardPayload,
        AddConductorPayload,
        AddPartPayload,
        NewLeadBendConductor,
        NewWireConductor,
        OnBoardPayload,
        PlaceComponentPayload,
        RefreshPartsPayload,
        UpdateComponentPayload,
        UpdatePartPayload,
        create_document_id_generator,
        create_standard_registry,
    )
    from perfboard_studio.model import HoleCoord

    doc = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    bus = CommandBus(
        doc,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(doc)),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="R1", footprint_id="r-axial-4", anchor=HoleCoord(2, 2), value="10k"
        ),
    )
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref="R2", footprint_id="r-axial-4", anchor=HoleCoord(2, 6), value="1k"
        ),
    )
    bus.dispatch("part.add", AddPartPayload(ref="R3", footprint_id="r-axial-4", value="220"))
    r1 = next(c for c in bus.document.components if c.ref == "R1")
    r2 = next(c for c in bus.document.components if c.ref == "R2")
    r3 = next(p for p in bus.document.parts if p.ref == "R3")
    bus.dispatch("component.update", UpdateComponentPayload(id=r2.id, locked=True))

    # Give R1 a lead bend (removed when footprint changes) and a wire (kept for DRC/LVS).
    assert bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            id="lb1",
            conductor=NewLeadBendConductor(
                component_id=r1.id,
                pin_number="1",
                path=(HoleCoord(2, 2), HoleCoord(2, 3)),
            ),
        ),
    ).ok
    assert bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            id="w1",
            conductor=NewWireConductor(
                kind="insulated-wire",
                side="bottom",
                path=(HoleCoord(2, 2), HoleCoord(5, 2)),
            ),
        ),
    ).ok

    # All-or-nothing: a locked component with a footprint change refuses the whole batch.
    refused = bus.dispatch(
        "part.refreshMany",
        RefreshPartsPayload(
            components=(
                UpdateComponentPayload(id=r1.id, value="4.7k", footprint_id="axial-6h-6.5x2.5"),
                UpdateComponentPayload(id=r2.id, footprint_id="r-axial-6"),
            ),
            parts=(UpdatePartPayload(id=r3.id, value="330"),),
        ),
    )
    assert not refused.ok and refused.code == "component-locked"
    assert next(c for c in bus.document.components if c.ref == "R1").value == "10k"
    assert next(p for p in bus.document.parts if p.ref == "R3").value == "220"

    # Secondary board component is also updated in the same batch.
    bus.dispatch(
        "board.add",
        AddBoardPayload(board=doc.board, name="Aux", id="aux"),
    )
    bus.dispatch(
        "board.on",
        OnBoardPayload(
            board="aux",
            type="component.place",
            payload=PlaceComponentPayload(
                ref="R4", footprint_id="r-axial-4", anchor=HoleCoord(1, 1), value="100"
            ),
        ),
    )
    r4 = next(c for c in bus.document.boards[0].components if c.ref == "R4")

    # Value-only change on locked R2 + footprint change on R1 + unplaced R3 + secondary-board R4.
    applied = bus.dispatch(
        "part.refreshMany",
        RefreshPartsPayload(
            components=(
                UpdateComponentPayload(id=r1.id, value="4.7k", footprint_id="axial-6h-6.5x2.5"),
                UpdateComponentPayload(id=r2.id, value="2.2k"),
                UpdateComponentPayload(id=r4.id, value="470"),
            ),
            parts=(UpdatePartPayload(id=r3.id, value="330"),),
            label="Update 4 parts from netlist",
        ),
    )
    assert applied.ok
    r1_after = next(c for c in bus.document.components if c.ref == "R1")
    assert (r1_after.value, r1_after.footprint_id) == ("4.7k", "axial-6h-6.5x2.5")
    assert next(c for c in bus.document.components if c.ref == "R2").value == "2.2k"
    assert next(p for p in bus.document.parts if p.ref == "R3").value == "330"
    assert next(c for c in bus.document.boards[0].components if c.ref == "R4").value == "470"
    # Lead bend went with R1's old package; wire stayed.
    assert [c.id for c in bus.document.conductors] == ["w1"]

    # Single Undo step restores all four parts AND R1's lead bend.
    bus.undo()
    assert next(c for c in bus.document.components if c.ref == "R1").value == "10k"
    assert next(c for c in bus.document.components if c.ref == "R2").value == "1k"
    assert next(p for p in bus.document.parts if p.ref == "R3").value == "220"
    assert next(c for c in bus.document.boards[0].components if c.ref == "R4").value == "100"
    assert sorted(c.id for c in bus.document.conductors) == ["lb1", "w1"]


def test_staggered_to92_kicad_mapping_preserves_catalog_pinout() -> None:
    """KiCad's staggered TO-92 footprints (HandSolder, Wide) map to ``to92-s`` while inline
    variants stay ``to92``, and a catalog transistor on ``TO-92_HandSolder`` keeps both its
    staggered footprint and its catalog C/B/E pin names and symbol."""
    assert kicad_footprint_ids("Package_TO_SOT_THT:TO-92_Inline")[0] == ["to92"]
    assert kicad_footprint_ids("Package_TO_SOT_THT:TO-92_Inline_Wide")[0] == ["to92"]
    assert kicad_footprint_ids("Package_TO_SOT_THT:TO-92_HandSolder")[0] == ["to92-s"]
    assert kicad_footprint_ids("Package_TO_SOT_THT:TO-92_Wide")[0] == ["to92-s"]

    netlist = """(export (version "E")
      (components
        (comp (ref "Q1") (value "BC547")
          (footprint "Package_TO_SOT_THT:TO-92_HandSolder")
          (libsource (lib "Transistor_BJT") (part "BC547"))))
      (nets
        (net (code "1") (name "GND")
          (node (ref "Q1") (pin "3") (pinfunction "E") (pintype "passive")))))
    """
    doc = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(parse_kicad_netlist(netlist), doc, LOOKUP)
    q1 = plan.suggestions["Q1"]
    assert q1.footprint_id == "to92-s"
    assert q1.source == "catalog"
    assert q1.symbol == "npn"
    assert dict(q1.pin_names) == {"1": "C", "2": "B", "3": "E"}


def test_a_mounting_hole_is_not_a_part_to_connect() -> None:
    """KiCad's own valve preamp has four. Each came in as a one-pin header on no net, so the
    circuit was never done and the window went on asking for its pins to be connected."""
    comps = "".join(
        f'(comp (ref "{ref}") (value "x") (footprint "{footprint}") (libsource (lib "{lib}") (part "{part}")))'
        for ref, footprint, lib, part in (
            ("H1", "MountingHole:MountingHole_3.2mm_M3", "Mechanical", "MountingHole"),
            ("P5", "Footprints:MountingHole_3.2mm_M3_DIN965_Pad", "Connector", "CONN_1"),
            ("H2", "MountingHole:MountingHole_3.2mm_M3_Pad", "Mechanical", "MountingHole_Pad"),
            ("FID1", "Fiducial:Fiducial_1mm_Mask2mm", "Mechanical", "Fiducial"),
            ("TP1", "TestPoint:TestPoint_Pad_D1.0mm", "Connector", "TestPoint"),
            ("R1", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal", "Device", "R"),
        )
    )
    source = (
        f'(export (version "E") (components {comps}) (nets (net (code "1") (name "GND")'
        ' (node (ref "R1") (pin "1")) (node (ref "H2") (pin "1")))))'
    )
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(parse_kicad_netlist(source), document, LOOKUP)
    # A hole whose pad is wired stays: there is a wire to solder to it.
    assert sorted(plan.suggestions) == ["H2", "R1", "TP1"]
    assert all("mounting hole" in plan.notes[ref][0] for ref in ("H1", "P5", "FID1"))


@pytest.mark.parametrize(
    ("ref", "pins", "footprint"),
    [
        ("U1", ("1", "20"), "dip-20"),  # two of its pins are wired, and it was a DIP-8
        ("U2", ("1", "2", "3"), "dip-8"),
        ("J1", ("1", "2", "3", "4", "5", "6"), "hdr-1x6"),  # was a DIP-8 too
        ("P3", ("11", "12", "40"), "hdr-2x20-std"),
        ("R1", ("1", "2"), "r-axial-3"),
        ("A1", ("1", "2", "3", "4"), "dip-8"),  # was a resistor, short of two pins
        ("D1", ("1", "2", "3"), "dip-8"),
    ],
)
def test_a_guessed_part_has_every_pin_the_netlist_names(
    ref: str, pins: tuple[str, ...], footprint: str
) -> None:
    nets = "".join(
        f'(net (code "{i}") (name "N{i}") (node (ref "{ref}") (pin "{pin}")) (node (ref "TP{i}") (pin "1")))'
        for i, pin in enumerate(pins, 1)
    )
    source = f'(export (version "E") (components (comp (ref "{ref}") (value "x"))) (nets {nets}))'
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    guessed = plan_import(parse_kicad_netlist(source), document, LOOKUP).suggestions[ref]
    assert guessed.footprint_id == footprint
    built = LOOKUP(footprint)
    assert built is not None and set(pins) <= {pin.number for pin in built.pins}


@pytest.mark.parametrize(
    ("value", "footprint", "part", "polarized"),
    [
        ("100\u00b5F", "Capacitor_THT:CP_Axial_L18.0mm_D6.5mm_P25.00mm_Horizontal", "C", True),
        ("22uF/25V", "Capacitor_THT:C_Axial_L12.0mm_D6.5mm_P20.00mm_Horizontal", "C", True),
        ("1u", "", "CP", True),
        ("x", "", "C_Polarized_Small", True),
        ("1u", "", "C", False),
        ("100n", "", "C_Small", False),
        ("x", "", "C", False),
    ],
)
def test_a_guessed_capacitor_keeps_its_plus(
    value: str, footprint: str, part: str, polarized: bool
) -> None:
    source = (
        f'(export (version "E") (components (comp (ref "C1") (value "{value}") (footprint "{footprint}")'
        f' (libsource (lib "Device") (part "{part}")))) (nets'
        ' (net (code "1") (name "A") (node (ref "C1") (pin "1")) (node (ref "TP1") (pin "1")))'
        ' (net (code "2") (name "B") (node (ref "C1") (pin "2")) (node (ref "TP2") (pin "1")))))'
    )
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    guessed = plan_import(parse_kicad_netlist(source), document, LOOKUP).suggestions
    built = LOOKUP(guessed["C1"].footprint_id)
    assert built is not None and built.polarized is polarized
    assert guessed["TP1"].footprint_id == "hdr-1x1"


@pytest.mark.parametrize(
    ("ref", "kicad", "pins", "footprint"),
    [
        ("P1", "TerminalBlock_Altech:Altech_AK300_1x02_P5.00mm_45-Degree", 2, "screw-terminal-2"),
        ("J2", "TerminalBlock:TerminalBlock_MaiXu_MX126-5.0-03P_1x03_P5.00mm", 3, "screw-terminal-3"),
        ("RR1", "Resistor_THT:R_Array_SIP9", 9, "hdr-1x9"),
        ("V1", "", 2, "wire-2"),  # a SPICE source came in as a resistor
    ],
)
def test_a_guess_keeps_the_shape_the_schematic_gives(
    ref: str, kicad: str, pins: int, footprint: str
) -> None:
    nets = "".join(
        f'(net (code "{i}") (name "N{i}") (node (ref "{ref}") (pin "{i}")) (node (ref "TP{i}") (pin "1")))'
        for i in range(1, pins + 1)
    )
    source = (
        f'(export (version "E") (components (comp (ref "{ref}") (value "x") (footprint "{kicad}")))'
        f" (nets {nets}))"
    )
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    guessed = plan_import(parse_kicad_netlist(source), document, LOOKUP).suggestions[ref]
    assert (guessed.footprint_id, guessed.source) == (footprint, "guess")
    assert LOOKUP(footprint) is not None


def test_what_an_import_says_is_one_line_a_thing_and_the_worst_comes_first() -> None:
    """The window shows the first twelve lines. Six holes and eight parts with no footprint
    filled them, and the one saying the board would be wired wrong was not shown."""
    holes = "".join(
        f'(comp (ref "H{i}") (value "x") (footprint "MountingHole:MountingHole_3.2mm_M3"))'
        for i in range(1, 7)
    )
    bare = "".join(f'(comp (ref "R{i}") (value "1k"))' for i in range(1, 9))
    q1 = (
        '(comp (ref "Q1") (value "BC547") (footprint "Package_TO_SOT_THT:TO-92_Inline")'
        ' (libsource (lib "x") (part "BC547")))'
    )
    source = (
        f'(export (version "E") (components {holes}{bare}{q1}) (nets'
        ' (net (code "1") (name "A") (node (ref "Q1") (pin "1") (pinfunction "C")) (node (ref "R1") (pin "1")))'
        ' (net (code "2") (name "B") (node (ref "Q1") (pin "3") (pinfunction "C")) (node (ref "R2") (pin "1")))))'
    )
    imported = parse_kicad_netlist(source)
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    lines = import_notes(imported, plan_import(imported, document, LOOKUP))
    assert lines[0][0] == "Q1" and lines[0][1].endswith("the wrong pinout"), lines
    assert lines[-2:] == (
        ("R1, R2, R3, R4, R5, R6 +2", "no footprint in the schematic; it was guessed from the reference"),
        ("H1, H2, H3, H4, H5, H6", "left out: a mounting hole, fiducial or logo is nothing to solder"),
    )


@pytest.mark.parametrize(
    ("ref", "lib_part", "value", "said"),
    [
        ("L1", "L", "70u", ("axial-4h-7.11x2.79", "inductor", "70u", ())),  # drawn as a resistor
        ("V1", "x", "12", ("wire-2", "battery", "12V", (("1", "+"), ("2", "-")))),
        ("V2", "x", "-5V", ("wire-2", "battery", "5V", (("1", "-"), ("2", "+")))),
        ("V3", "VSIN", "dc=0 ampl=1 f=1k", ("wire-2", None, "dc=0 ampl=1 f=1k", ())),
        ("BT1", "x", "Battery", ("wire-2", "battery", "Battery", (("1", "+"), ("2", "-")))),
        ("V4", "VDC", "x", ("wire-2", "battery", "x", (("1", "+"), ("2", "-")))),
        ("V5", "VDC", "dc=3.3", ("wire-2", "battery", "3.3V", (("1", "+"), ("2", "-")))),
        ("V6", "VDC", "ac=1", ("wire-2", None, "ac=1", ())),  # a signal, not 9 V
        ("V7", "VSIN", "5", ("wire-2", None, "5", ())),
        ("B1", "Battery_Cell", "3xAA", ("wire-2", "battery", "3xAA", (("1", "+"), ("2", "-")))),
        ("J1", "Barrel_Jack", "9V", ("wire-2", "jack", "9V", (("1", "+"), ("2", "-")))),
    ],
)
def test_a_guessed_coil_or_source_says_what_it_is(
    ref: str, lib_part: str, value: str, said: tuple
) -> None:
    source = (
        f'(export (version "E") (components (comp (ref "{ref}") (value "{value}")'
        f' (libsource (lib "x") (part "{lib_part}")))) (nets'
        f' (net (code "1") (name "A") (node (ref "{ref}") (pin "1")) (node (ref "TP1") (pin "1")))'
        f' (net (code "2") (name "B") (node (ref "{ref}") (pin "2")) (node (ref "TP2") (pin "1")))))'
    )
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    got = plan_import(parse_kicad_netlist(source), document, LOOKUP).suggestions[ref]
    assert (got.footprint_id, got.symbol, got.value, got.pin_names) == said
    assert got.source == "guess" and LOOKUP(got.footprint_id) is not None


@pytest.mark.parametrize(
    ("lib_part", "description", "legs", "symbol"),
    [
        ("Q_NPN_CBE", "", "CBE", "npn"),
        ("2N4401", "0.6A Ic, 40V Vce, General Purpose PNP Transistor", "EBC", "pnp"),
        ("IRF540N", "33A Id, 100V Vds, N-Channel HEXFET Power MOSFET, TO-220", "GDS", "nmos"),
        ("Q_PMOS_GDS", "P-MOSFET transistor, gate/drain/source", "GDS", "pmos"),
        ("X", "Complementary N-Channel and P-Channel pair", "GDS", None),
        ("Q_NJFET_DSG", "N-JFET transistor, drain/source/gate", "DSG", "njf"),
        ("BF244A", "20mA Id, 25V Vgs, N-Channel JFET Transistor, TO-92", "DSG", "njf"),
        ("Q_PJFET_DSG", "P-JFET transistor, drain/source/gate", "DSG", None),
        ("X", "10mA min, 30V, P-Channel JFET, TO-92", "DSG", None),
        ("LM317", "NPN pass element", "AOI", None),  # not a transistor's legs
    ],
)
def test_a_transistor_the_catalog_does_not_know_is_drawn_as_one(
    lib_part: str, description: str, legs: str, symbol: str | None
) -> None:
    """KiCad says which it is in the symbol's name or description, and it was drawn as a box."""
    nets = "".join(
        f'(net (code "{i}") (name "N{i}") (node (ref "Q1") (pin "{i}") (pinfunction "{leg}"))'
        f' (node (ref "TP{i}") (pin "1")))'
        for i, leg in enumerate(legs, 1)
    )
    source = (
        f'(export (version "E") (components (comp (ref "Q1") (value "mine") (description "{description}")'
        f' (libsource (lib "Device") (part "{lib_part}")))) (nets {nets}))'
    )
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    got = plan_import(parse_kicad_netlist(source), document, LOOKUP).suggestions["Q1"]
    assert got.symbol == symbol
    assert [name for _pin, name in got.pin_names] == list(legs)


@pytest.mark.parametrize(("tool", "suffix"), [("Eeschema 10.0.3", True), ("Eeschema 9.0.1", False)])
def test_a_kicad_10_netlist_is_wired_like_one_from_kicad_9(tool: str, suffix: bool) -> None:
    """KiCad 10 writes a pin's name with its number, "E_1", so no name matched the part's own:
    a transistor went on back to front and an LED the wrong way round, and nothing said so."""
    parts = {"Q1": "EBC", "LED1": "KA"}
    nets = "".join(
        f'(net (code "{ref}{i}") (name "{ref}-{leg}") (node (ref "{ref}") (pin "{i}")'
        f' (pinfunction "{leg}{f"_{i}" if suffix else ""}")) (node (ref "TP{ref}{i}") (pin "1")))'
        for ref, legs in parts.items()
        for i, leg in enumerate(legs, 1)
    )
    comps = (
        '(comp (ref "Q1") (value "BC547") (footprint "Package_TO_SOT_THT:TO-92_Inline"))'
        '(comp (ref "LED1") (value "LED") (footprint "LED_SMD:LED_1206_3216Metric"))'
    )
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(
        parse_kicad_netlist(
            f'(export (version "E") (design (tool "{tool}")) (components {comps}) (nets {nets}))'
        ),
        document, LOOKUP,
    )
    assert _pins(plan, "Q1-E") == {("Q1", "3"), ("TPQ11", "1")}
    assert _pins(plan, "Q1-C") == {("Q1", "1"), ("TPQ13", "1")}
    assert plan.suggestions["LED1"].footprint_id == "led-5mm"
    assert _pins(plan, "LED1-K") == {("LED1", "2"), ("TPLED11", "1")}


def test_a_pin_called_by_its_number_keeps_its_name_from_an_older_kicad() -> None:
    source = (
        '(export (version "E") (design (tool "Eeschema 9.0.1")) (components (comp (ref "J1") (value "x")))'
        ' (nets (net (code "1") (name "A") (node (ref "J1") (pin "1") (pinfunction "IO_1"))'
        ' (node (ref "R1") (pin "1")))))'
    )
    assert parse_kicad_netlist(source).components[0].pin_functions == (("1", "IO_1"),)
    newer = source.replace("9.0.1", "10.0.3").replace("IO_1", "IO_1_1")
    assert parse_kicad_netlist(newer).components[0].pin_functions == (("1", "IO_1"),)


@pytest.mark.parametrize(
    ("ref", "value", "footprint", "expected"),
    [
        ("D1", "LED", "LED_SMD:LED_0805_2012Metric", "led-5mm"),
        ("D1", "RED-LED", "", "led-5mm"),
        ("D1", "x", "easyeda2kicad:LED0603-RD_RED", "led-5mm"),
        ("D1", "1N4001", "", "d-do41"),
        ("D1", "SLEDGE", "", "d-do41"),
        ("R1", "LED", "", "r-axial-3"),
    ],
)
def test_an_led_numbered_with_the_diodes_is_an_led(
    ref: str, value: str, footprint: str, expected: str
) -> None:
    """KiCad calls an LED D1. With no package to match it came in as a rectifier."""
    source = (
        f'(export (version "E") (components (comp (ref "{ref}") (value "{value}")'
        f' (footprint "{footprint}"))) (nets (net (code "1") (name "A") (node (ref "{ref}")'
        f' (pin "1")) (node (ref "TP1") (pin "1"))) (net (code "2") (name "B") (node (ref "{ref}")'
        ' (pin "2")) (node (ref "TP2") (pin "1")))))'
    )
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(parse_kicad_netlist(source), document, LOOKUP)
    assert plan.suggestions[ref].footprint_id == expected


@pytest.mark.parametrize(
    ("value", "legs", "symbol"),
    [
        ("MPSA42", "EBC", "npn"), ("Q2N2222", "CBE", "npn"),
        ("MPSA92", "EBC", "pnp"), ("2SC2240", "ECB", "npn"),
        ("2SA970", "ECB", "pnp"), ("BC307", "CBE", "pnp"), ("BS250", "DGS", "pmos"),
        ("2N3819", "DGS", "njf"), ("J201", "DSG", "njf"), ("MPF102", "DSG", "njf"), ("J2N3819", "DGS", "njf"),
        ("BSS138LT1G", "GSD", "nmos"), ("MYSTERY1", "EBC", None), ("BC307", "GDS", None),
    ],
)
def test_a_transistor_known_by_its_number_is_drawn_as_one(
    value: str, legs: str, symbol: str | None
) -> None:
    nets = "".join(
        f'(net (code "{i}") (name "N{leg}") (node (ref "Q1") (pin "{i}") (pinfunction "{leg}"))'
        f' (node (ref "TP{i}") (pin "1")))'
        for i, leg in enumerate(legs, 1)
    )
    source = f'(export (version "E") (components (comp (ref "Q1") (value "{value}"))) (nets {nets}))'
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(parse_kicad_netlist(source), document, LOOKUP)
    assert plan.suggestions["Q1"].symbol == symbol


def test_a_transistor_called_t_is_not_a_chip() -> None:
    """Q is KiCad's letter, T the one of much of Europe. T5 came in as a DIP-8."""
    nets = "".join(
        f'(net (code "{i}") (name "N{leg}") (node (ref "T5") (pin "{i}") (pinfunction "{leg}"))'
        f' (node (ref "TP{i}") (pin "1")))'
        for i, leg in enumerate("CBE", 1)
    )
    source = f'(export (version "E") (components (comp (ref "T5") (value "BC307"))) (nets {nets}))'
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    placed = plan_import(parse_kicad_netlist(source), document, LOOKUP).suggestions["T5"]
    assert (placed.footprint_id, placed.symbol) == ("to92", "pnp")


def test_a_pin_wired_to_nothing_keeps_its_name() -> None:
    """KiCad writes one in a net of its own, "unconnected-(U1-OSC-Pad7)", and its name went
    with the net: a chip from a netlist had blank legs where one from a schematic had names."""
    source = (
        '(export (version "E") (design (tool "Eeschema 10.0.3")) (components (comp (ref "U1")'
        ' (value "x"))) (nets (net (code "1") (name "A") (node (ref "U1") (pin "8")'
        ' (pinfunction "V+_8")) (node (ref "TP1") (pin "1"))) (net (code "2")'
        ' (name "unconnected-(U1-OSC-Pad7)") (node (ref "U1") (pin "7") (pinfunction "OSC_7")))))'
    )
    imported = parse_kicad_netlist(source)
    assert [net.name for net in imported.nets] == ["A"]
    assert imported.components[0].pin_functions == (("7", "OSC"), ("8", "V+"))
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(imported, document, LOOKUP)
    assert dict(plan.suggestions["U1"].pin_names)["7"] == "OSC"


@pytest.mark.parametrize(
    ("value", "part"),
    [("D1N4148", "1n4148"), ("Q2N3904", "2n3904"), ("D1N9999", None), ("QUAD2N", None)],
)
def test_a_part_by_its_spice_name_is_the_part(value: str, part: str | None) -> None:
    found = catalog_part_for(value)
    assert (found.id if found else None) == part


def _lettered(ref: str, pins: str, *, value: str = "x", names: str = "") -> KicadNetlistImport:
    """One part with these pins, each in a net of its own with a test point."""
    called = dict(zip(pins.split(), names.split(), strict=False))
    nets = "".join(
        f'(net (code "{i}") (name "N{pin}") (node (ref "{ref}") (pin "{pin}")'
        + (f' (pinfunction "{called[pin]}")' if pin in called else "")
        + f') (node (ref "TP{i}") (pin "1")))'
        for i, pin in enumerate(pins.split(), 1)
    )
    comp = f'(comp (ref "{ref}") (value "{value}"))'
    return parse_kicad_netlist(f'(export (version "E") (components {comp}) (nets {nets}))')


def _where(plan: NetlistPlan, ref: str) -> dict[str, str]:
    return {
        net.name[1:]: node.pin for net in plan.nets for node in net.nodes if node.component_ref == ref
    }


def test_a_jack_whose_pins_are_letters_can_be_wired() -> None:
    """KiCad calls an audio jack's pins R, S and T. It came in as a header with pins 1, 2 and
    3, none of them wired, and nothing the user could do on the board made it right."""
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(_lettered("J1", "R S T"), document, LOOKUP)
    assert _where(plan, "J1") == {"R": "1", "S": "2", "T": "3"}
    assert plan.suggestions["J1"].footprint_id == "hdr-1x3"
    assert plan.suggestions["J1"].pin_names == (("1", "R"), ("2", "S"), ("3", "T"))
    assert plan.notes["J1"][-1] == (
        "pins numbered here, with their names on the part: R is pin 1, S is pin 2, T is pin 3"
    )


def test_a_lettered_pin_takes_none_of_the_numbered_ones() -> None:
    """A connector's bracket, MP: pin 2 is the connector's own though nothing is wired to it."""
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(_lettered("J1", "1 3 MP"), document, LOOKUP)
    assert plan.suggestions["J1"].footprint_id == "hdr-1x4"
    where = _where(plan, "J1")
    assert (where["1"], where["3"]) == ("1", "3") and where["MP"] in ("2", "4")


def test_a_socket_says_what_each_lettered_pin_does() -> None:
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(
        _lettered("J1", "A1 A4 A5 A6 A7 B1 B4", names="GND VBUS CC1 D+ D- GND VBUS"), document, LOOKUP
    )
    names = dict(plan.suggestions["J1"].pin_names)
    assert names["1"] == "A1 GND" and names["3"] == "A5 CC1" and names["6"] == "B1 GND"
    assert plan.notes["J1"][-1] == "7 pins numbered here, with their names on the part"


@pytest.mark.parametrize(
    ("ref", "value", "pins", "where"),
    [
        # An LED has an A and a K of its own, and a BC547 its C, B and E.
        ("LED1", "LED", "A K", {"A": "1", "K": "2"}),
        ("Q1", "BC547", "B C E", {"C": "1", "B": "2", "E": "3"}),
        # Nobody here knows which leg of this one is which: left for the circuit check.
        ("Q1", "MYSTERY", "B C E", {"B": "B", "C": "C", "E": "E"}),
    ],
)
def test_a_lettered_pin_goes_to_the_pin_of_that_name(
    ref: str, value: str, pins: str, where: dict[str, str]
) -> None:
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    plan = plan_import(_lettered(ref, pins, value=value), document, LOOKUP)
    assert _where(plan, ref) == where


def test_importing_a_lettered_part_again_moves_none_of_its_pins() -> None:
    """R was wired to nothing at first, so S and T took pins 1 and 2. They keep them."""
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    first = plan_import(_lettered("J1", "S T 3"), document, LOOKUP)
    given = first.suggestions["J1"]
    part = SchematicPart(
        id="p1", ref="J1", footprint_id=given.footprint_id, value="x", pin_names=given.pin_names
    )
    have = dataclasses.replace(document, parts=(part,))
    again = plan_import(_lettered("J1", "S T 3"), have, LOOKUP)
    assert _where(again, "J1") == _where(first, "J1")
    assert plan_refresh(_lettered("J1", "S T 3"), have, LOOKUP) == ()
    more = _where(plan_import(_lettered("J1", "R S T"), have, LOOKUP), "J1")
    assert (more["S"], more["T"]) == (_where(first, "J1")["S"], _where(first, "J1")["T"])
    assert more["R"] not in (more["S"], more["T"])


def test_a_chip_of_more_pins_than_any_dip_has_a_pin_for_each() -> None:
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    pins = " ".join(str(n) for n in range(1, 58))
    plan = plan_import(_lettered("U1", pins), document, LOOKUP)
    footprint = LOOKUP(plan.suggestions["U1"].footprint_id)
    assert footprint is not None
    assert set(pins.split()) <= {pin.number for pin in footprint.pins}


@pytest.mark.parametrize(
    ("ref", "lib_part", "value", "kicad", "pins", "footprint", "symbol"),
    [
        ("U1", "ECC83", "ECC83", "Valve:Valve_ECC-83-1", 9, "wire-9", None),  # was a DIP-14
        ("U2", "x", "12AX7", "", 9, "wire-9", None),
        ("T1", "Transformer_1P_1S", "x", "", 4, "wire-4", None),  # was a DIP-8
        ("T5", "x", "GD241", "", 3, "to92", None),
        ("M1", "Motor_DC", "x", "", 2, "wire-2", None),  # was a resistor, as the next four
        ("LA1", "Lamp", "x", "", 2, "wire-2", None),
        ("F1", "Fuse", "1A", "", 2, "axial-4h-7.11x2.79", "fuse"),
        ("BZ1", "Buzzer", "x", "", 2, "box-2x1-p3-r1-12x12x9.5", "buzzer"),
        ("X1", "Crystal", "8MHz", "", 2, "xtal-hc49", None),
        ("RV1", "R_Potentiometer", "10k", "", 3, "pot-3", None),
        ("RV2", "Varistor", "x", "", 2, "box-2x1-p2-r1-7x4x9", None),  # was a potentiometer
        ("SW1", "SW_Push", "x", "", 2, "sw-tactile-6x6", None),
        ("SW2", "SW_SPDT", "x", "", 3, "wire-3", None),
        ("SW3", "SW_DPDT_x2", "x", "", 6, "wire-6", None),
        ("SW4", "SW_DIP_x04", "x", "", 8, "dip-8", None),
    ],
)
def test_a_guess_does_not_put_on_the_board_what_does_not_fit_there(
    ref: str, lib_part: str, value: str, kicad: str, pins: int, footprint: str, symbol: str | None
) -> None:
    nets = "".join(
        f'(net (code "{i}") (name "N{i}") (node (ref "{ref}") (pin "{i}")) (node (ref "TP{i}") (pin "1")))'
        for i in range(1, pins + 1)
    )
    source = (
        f'(export (version "E") (components (comp (ref "{ref}") (value "{value}")'
        f' (footprint "{kicad}") (libsource (lib "x") (part "{lib_part}") (description ""))))'
        f" (nets {nets}))"
    )
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    guessed = plan_import(parse_kicad_netlist(source), document, LOOKUP).suggestions[ref]
    assert (guessed.footprint_id, guessed.source, guessed.symbol) == (footprint, "guess", symbol)
    built = LOOKUP(footprint)
    assert built is not None and len(built.pins) >= pins


def test_a_battery_on_solder_wire_pads_keeps_its_poles() -> None:
    """Its footprint only says where it is wired. Read from that alone it had no plus and no
    minus, on the sheet, in the guide and for the checks."""
    root = Path(__file__).resolve().parent.parent
    imported = parse_kicad_netlist((root / "examples" / "night-light.net").read_text(encoding="utf-8"))
    plan = plan_import(
        imported, create_empty_document(DocumentMeta(name="t", created="", modified="")), LOOKUP)
    battery = plan.suggestions["BT1"]
    assert battery.footprint_id.startswith("wire-2") and battery.source == "kicad"
    assert battery.symbol == "battery" and battery.value == "9V"
    assert dict(battery.pin_names) == {"1": "+", "2": "-"}
