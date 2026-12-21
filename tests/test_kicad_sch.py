"""Unit tests for the direct KiCad schematic (.kicad_sch) importer."""

from __future__ import annotations

import pytest

from perfboard_studio.parsers import parse_kicad_schematic

_SIMPLE_SCH = """(kicad_sch (version 20231120) (generator eeschema)
  (lib_symbols
    (symbol "Device:R"
      (symbol "R_1_1"
        (pin passive line (at 0 3.81 270) (length 1.27) (name "~") (number "1"))
        (pin passive line (at 0 -3.81 90) (length 1.27) (name "~") (number "2"))
      )
    )
    (symbol "power:+5V"
      (symbol "+5V_1_1"
        (pin power_in line (at 0 0 90) (length 0) (name "+5V") (number "1"))
      )
    )
    (symbol "power:GND"
      (symbol "GND_1_1"
        (pin power_in line (at 0 0 270) (length 0) (name "GND") (number "1"))
      )
    )
    (symbol "Device:LED"
      (symbol "LED_1_1"
        (pin passive line (at -3.81 0 0) (length 1.27) (name "K") (number "1"))
        (pin passive line (at 3.81 0 180) (length 1.27) (name "A") (number "2"))
      )
    )
  )
  (symbol (lib_id "power:+5V") (at 100 40 0)
    (property "Reference" "#PWR01")
    (property "Value" "+5V")
    (property "Footprint" "")
  )
  (symbol (lib_id "Device:R") (at 100 50 0)
    (property "Reference" "R1")
    (property "Value" "330")
    (property "Footprint" "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm")
  )
  (symbol (lib_id "Device:LED") (at 100 60 90)
    (property "Reference" "D1")
    (property "Value" "Red")
    (property "Footprint" "LED_THT:LED_D5.0mm")
  )
  (symbol (lib_id "power:GND") (at 100 70 0)
    (property "Reference" "#PWR02")
    (property "Value" "GND")
    (property "Footprint" "")
  )
  (wire (pts (xy 100 40) (xy 100 46.19)))
  (wire (pts (xy 100 53.81) (xy 100 56.19)))
  (wire (pts (xy 100 63.81) (xy 100 70)))
)
"""


def test_parse_simple_schematic_extracts_parts_and_power_rails() -> None:
    imp = parse_kicad_schematic(_SIMPLE_SCH)
    assert [c.ref for c in imp.components] == ["R1", "D1"]
    d1 = next(c for c in imp.components if c.ref == "D1")
    assert dict(d1.pin_functions) == {"1": "K", "2": "A"}
    by_name = {n.name: n for n in imp.nets}
    assert by_name["+5V"].net_class == "power"
    assert {(n.component_ref, n.pin) for n in by_name["+5V"].nodes} == {("R1", "1")}
    assert by_name["GND"].net_class == "ground"
    assert {(n.component_ref, n.pin) for n in by_name["GND"].nodes} == {("D1", "1")}
    anon = [n for n in imp.nets if n.name.startswith("N$")]
    assert len(anon) == 1
    assert {(n.component_ref, n.pin) for n in anon[0].nodes} == {("R1", "2"), ("D1", "2")}


def test_labels_and_t_junction_connect_separate_wires() -> None:
    sch = """(kicad_sch (version 20231120)
      (lib_symbols
        (symbol "Device:R"
          (symbol "R_1_1"
            (pin passive line (at 0 2.54 270) (length 0) (name "~") (number "1"))
            (pin passive line (at 0 -2.54 90) (length 0) (name "~") (number "2"))
          )
        )
      )
      (symbol (lib_id "Device:R") (at 50 50 0) (mirror x)
        (property "Reference" "R1") (property "Value" "10k") (property "Footprint" "")
      )
      (symbol (lib_id "Device:R") (at 80 50 0)
        (property "Reference" "R2") (property "Value" "10k") (property "Footprint" "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm")
      )
      (wire (pts (xy 50 40) (xy 50 49)))
      (label "SIG" (at 50 40 0))
      (global_label "SIG" (at 80 47.46 0))
    )
    """
    imp = parse_kicad_schematic(sch)
    sig = next(n for n in imp.nets if n.name == "SIG")
    # With mirror x on R1, pin 2 (local y=-2.54 -> mirrored +2.54 -> sheet y=47.46) lies on the wire.
    assert {(n.component_ref, n.pin) for n in sig.nodes} == {("R1", "2"), ("R2", "1")}
    assert any("no footprint" in w for w in imp.warnings)


def test_rejects_non_schematic_sexpr() -> None:
    with pytest.raises(ValueError, match="kicad_sch"):
        parse_kicad_schematic("(export (version D))")


def test_extends_derived_symbol_and_instances_reference_override() -> None:
    sch = """(kicad_sch (version 20231120)
      (lib_symbols
        (symbol "Diode:1N4007"
          (symbol "1N4007_1_1"
            (pin passive line (at -3.81 0 0) (length 1.27) (name "K") (number "1"))
            (pin passive line (at 3.81 0 180) (length 1.27) (name "A") (number "2"))
          )
        )
        (symbol "Diode:1N4148"
          (extends "1N4007")
        )
      )
      (symbol (lib_id "Diode:1N4148") (at 50 50 0)
        (property "Reference" "D?")
        (property "Value" "1N4148")
        (property "Footprint" "Diode_THT:D_DO-35_SOD27_P7.62mm_Horizontal")
        (instances
          (project "demo"
            (path "/root"
              (reference "D7")
              (unit 1)
            )
          )
        )
      )
      (label "CAT" (at 46.19 50 0))
    )
    """
    imp = parse_kicad_schematic(sch)
    assert [c.ref for c in imp.components] == ["D7"]
    assert dict(imp.components[0].pin_functions) == {"1": "K", "2": "A"}
    cat = next(n for n in imp.nets if n.name == "CAT")
    assert {(n.component_ref, n.pin) for n in cat.nodes} == {("D7", "1")}


def test_hierarchical_subsheet_isolation_and_instances() -> None:
    root_sch = """(kicad_sch (version 20231120) (uuid "root-uuid")
      (lib_symbols
        (symbol "Device:R"
          (symbol "R_1_1"
            (pin passive line (at 0 2.54 270) (length 0) (name "~") (number "1"))
            (pin passive line (at 0 -2.54 90) (length 0) (name "~") (number "2"))
          )
        )
      )
      (symbol (lib_id "Device:R") (at 20 20 0)
        (property "Reference" "R1") (property "Value" "10k")
        (property "Footprint" "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm")
      )
      (label "LOC" (at 20 17.46 0))
      (sheet (at 50 20) (size 20 20) (uuid "sub-uuid")
        (property "Sheetname" "Child")
        (property "Sheetfile" "child.kicad_sch")
        (pin "PORT_A" input (at 50 25 180))
      )
      (wire (pts (xy 20 22.54) (xy 50 25)))
    )
    """
    child_sch = """(kicad_sch (version 20231120) (uuid "child-file")
      (lib_symbols
        (symbol "Device:R"
          (symbol "R_1_1"
            (pin passive line (at 0 2.54 270) (length 0) (name "~") (number "1"))
            (pin passive line (at 0 -2.54 90) (length 0) (name "~") (number "2"))
          )
        )
      )
      (symbol (lib_id "Device:R") (at 40 40 0)
        (property "Reference" "R?") (property "Value" "4k7")
        (property "Footprint" "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm")
        (instances
          (project "demo"
            (path "/root-uuid/sub-uuid" (reference "R2") (unit 1))
          )
        )
      )
      (hierarchical_label "PORT_A" (shape input) (at 40 37.46 0))
      (label "LOC" (at 40 42.54 0))
    )
    """
    imp = parse_kicad_schematic(
        root_sch, sheet_loader=lambda name: child_sch if name == "child.kicad_sch" else None
    )
    assert [c.ref for c in imp.components] == ["R1", "R2"]
    # PORT_A connects R1.2 on root to R2.1 inside child sheet.
    port_net = next(n for n in imp.nets if n.name == "PORT_A")
    assert {(n.component_ref, n.pin) for n in port_net.nodes} == {("R1", "2"), ("R2", "1")}
    # Local label "LOC" stays isolated per sheet (does not short R1.1 to R2.2).
    loc_nets = [n for n in imp.nets if n.name.startswith("LOC")]
    assert len(loc_nets) == 2
    assert all(len(n.nodes) == 1 for n in loc_nets)


def test_bus_and_bus_entry_merge_matching_member_signals() -> None:
    sch = """(kicad_sch (version 20231120) (uuid "bus-root")
      (lib_symbols
        (symbol "Device:R"
          (symbol "R_1_1"
            (pin passive line (at 0 2.54 270) (length 0) (name "~") (number "1"))
            (pin passive line (at 0 -2.54 90) (length 0) (name "~") (number "2"))
          )
        )
      )
      (symbol (lib_id "Device:R") (at 20 20 0)
        (property "Reference" "R1") (property "Value" "1k")
        (property "Footprint" "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm")
      )
      (symbol (lib_id "Device:R") (at 80 20 0)
        (property "Reference" "R2") (property "Value" "1k")
        (property "Footprint" "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm")
      )
      (bus (pts (xy 30 30) (xy 70 30)))
      (bus_entry (at 30 30) (size -5 -5))
      (bus_entry (at 70 30) (size 5 -5))
      (wire (pts (xy 20 22.54) (xy 25 25)))
      (wire (pts (xy 75 25) (xy 80 22.54)))
      (label "D0" (at 25 25 0))
      (label "D0" (at 75 25 0))
      (label "D[0..7]" (at 50 30 0))
    )
    """
    imp = parse_kicad_schematic(sch)
    d0 = next(n for n in imp.nets if n.name == "D0")
    assert {(n.component_ref, n.pin) for n in d0.nodes} == {("R1", "2"), ("R2", "2")}
    assert all(n.name != "D[0..7]" for n in imp.nets)
