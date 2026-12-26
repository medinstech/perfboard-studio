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


# What follows was found by reading KiCad's own demo projects both ways, the schematic with
# this parser and the netlist KiCad made of it (``tools/compare_kicad.py``).

_LIB = """
  (lib_symbols
    (symbol "Device:R" (symbol "R_1_1"
      (pin passive line (at 0 2.54 270) (name "~") (number "1"))
      (pin passive line (at 0 -2.54 90) (name "~") (number "2"))))
    (symbol "Device:D" (symbol "D_1_1"
      (pin passive line (at -2.54 0 0) (name "K") (number "1"))
      (pin passive line (at 2.54 0 180) (name "A") (number "2"))))
    (symbol "D_1" (symbol "D_1_1_1"
      (pin passive line (at -5.08 0 0) (name "K") (number "1"))
      (pin passive line (at 5.08 0 180) (name "A") (number "2"))))
    (symbol "Logic:HC00" (symbol "HC00_1_1"
      (pin input line (at -5.08 0 0) (name "IN") (number "1"))
      (pin power_in line (at 0 5.08 270) (hide yes) (name "VCC") (number "14"))
      (pin power_in line (at 0 -5.08 90) hide (name "GND") (number "7"))))
    (symbol "power:VCC" (power) (symbol "VCC_1_1"
      (pin power_in line (at 0 0 90) (hide yes) (name "VCC") (number "1"))))
    (symbol "power:LOC" (power local) (symbol "LOC_1_1"
      (pin power_in line (at 0 0 90) (hide yes) (name "LOC") (number "1"))))
    (symbol "Logic:GATE" (symbol "GATE_1_1"
      (pin input line (at 0 0 0) (name "A") (number "1"))
      (pin output line (at 5.08 0 0) (name "Y") (number "2")))
     (symbol "GATE_1_2"
      (pin input line (at 5.08 0 0) (name "A") (number "1"))
      (pin output line (at 0 0 0) (name "Y") (number "2"))))
    (symbol "mine:PWR_FLAG" (power) (symbol "PWR_FLAG_0_0"
      (pin power_out line (at 0 0 90) (name "pwr") (number "1")))))
"""


def _part(ref: str, lib: str, at: str, extra: str = "", value: str = "x") -> str:
    return (
        f'(symbol (lib_id "{lib}") (at {at}) {extra} (property "Reference" "{ref}")'
        f' (property "Value" "{value}") (property "Footprint" "a:b"))'
    )


def _joined(body: str, sheets: dict[str, str] | None = None) -> dict[str, set[str]]:
    """Each net's pins as "R1.1", by name. ``sheets`` are the sub-sheets' bodies, by file."""
    def sheet(text: str, uuid: str) -> str:
        return f'(kicad_sch (version 20231120) (uuid "{uuid}") {_LIB} {text})'

    made = {name: sheet(text, name) for name, text in (sheets or {}).items()}
    imp = parse_kicad_schematic(sheet(body, "top"), sheet_loader=made.get)
    return {net.name: {f"{n.component_ref}.{n.pin}" for n in net.nodes} for net in imp.nets}


def test_a_symbol_is_turned_before_it_is_mirrored() -> None:
    """The other way round read a diode lying down, and mirrored, backwards."""
    nets = _joined(
        _part("D1", "Device:D", "50 50 90", "(mirror x)")
        + _part("D2", "Device:D", "80 50 90")
        + '(label "TOP1" (at 50 47.46 0)) (label "LOW1" (at 50 52.54 0))'
        + '(label "TOP2" (at 80 47.46 0)) (label "LOW2" (at 80 52.54 0))'
    )
    assert nets == {"TOP1": {"D1.1"}, "LOW1": {"D1.2"}, "TOP2": {"D2.2"}, "LOW2": {"D2.1"}}


def test_a_power_flag_names_no_net() -> None:
    """Two flags called #U01 and #U02, on the supply and on ground, were a short."""
    nets = _joined(
        _part("R1", "Device:R", "50 50 0")
        + _part("#U01", "mine:PWR_FLAG", "50 47.46 0", value="PWR_FLAG")
        + _part("#U02", "mine:PWR_FLAG", "50 52.54 0", value="PWR_FLAG")
        + '(label "+9V" (at 50 47.46 0)) (label "GND" (at 50 52.54 0))'
    )
    assert nets == {"+9V": {"R1.1"}, "GND": {"R1.2"}}


def test_a_symbol_changed_on_its_sheet_is_read_as_it_was_changed() -> None:
    nets = _joined(
        _part("D1", "Device:D", "50 50 0", '(lib_name "D_1")')
        + '(label "K" (at 44.92 50 0)) (label "A" (at 55.08 50 0))'
    )
    assert nets == {"K": {"D1.1"}, "A": {"D1.2"}}


def test_hidden_supply_pins_are_on_the_net_their_name_says() -> None:
    nets = _joined(
        _part("U1", "Logic:HC00", "50 50 0") + _part("U2", "Logic:HC00", "90 50 0")
        + _part("R1", "Device:R", "20 50 0") + _part("#PWR1", "power:VCC", "20 47.46 0", value="VCC")
    )
    assert nets == {"VCC": {"U1.14", "U2.14", "R1.1"}, "GND": {"U1.7", "U2.7"}}


def test_a_name_is_read_as_it_was_typed() -> None:
    """A slash is kept as {slash} in some places and not in others, which made two nets of
    one; and V_{IN} is a subscript, not a bus."""
    nets = _joined(
        _part("R1", "Device:R", "50 50 0") + _part("R2", "Device:R", "80 50 0")
        + '(label "VPP{slash}MCLR" (at 50 47.46 0)) (label "VPP/MCLR" (at 80 47.46 0))'
        + '(label "V_{IN}" (at 50 52.54 0)) (label "V_{IN}" (at 80 52.54 0))'
    )
    assert nets == {"VPP/MCLR": {"R1.1", "R2.1"}, "V_{IN}": {"R1.2", "R2.2"}}


def test_a_part_kept_off_the_board_in_kicad_is_left_out_and_said() -> None:
    body = _part("R1", "Device:R", "50 50 0", "(on_board no)") + _part("R2", "Device:R", "80 50 0")
    imp = parse_kicad_schematic(f'(kicad_sch (uuid "top") {_LIB} {body})')
    assert [c.ref for c in imp.components] == ["R2"]
    assert 'Component "R1" is marked "exclude from board" in KiCad and was left out' in imp.warnings


def _sheet(name: str, file: str, *pins: tuple[str, str]) -> str:
    said = " ".join(f'(pin "{pin}" bidirectional (at {at} 0))' for pin, at in pins)
    return (
        f'(sheet (at 0 0) (size 10 10) (uuid "{name}") (property "Sheetname" "{name}")'
        f' (property "Sheetfile" "{file}") {said})'
    )


def test_a_bus_carries_its_nets_into_a_sheet_under_the_names_they_have_there() -> None:
    """D[4..5] up here is Q[0..1] down there, and a group goes by its members' names."""
    child = (
        _part("R9", "Device:R", "50 50 0")
        + '(hierarchical_label "Q[0..1]" (at 10 10 0)) (hierarchical_label "I2C{SDA, SCL}" (at 10 20 0))'
        + '(label "Q1" (at 50 47.46 0)) (label "I2C.SCL" (at 50 52.54 0))'
    )
    nets = _joined(
        '(bus_alias "WIRES" (members "SDA" "SCL"))'
        + _part("R1", "Device:R", "50 50 0") + _part("R2", "Device:R", "80 50 0")
        + '(label "D4" (at 50 47.46 0)) (label "D5" (at 80 47.46 0))'
        + '(label "BUS.SDA" (at 50 52.54 0)) (label "BUS.SCL" (at 80 52.54 0))'
        + '(bus (pts (xy 100 10) (xy 120 10))) (label "D[4..5]" (at 110 10 0))'
        + '(bus (pts (xy 100 20) (xy 120 20))) (label "BUS{WIRES}" (at 110 20 0))'
        + _sheet("one", "c.kicad_sch", ("Q[0..1]", "120 10"), ("I2C{SDA, SCL}", "120 20")),
        {"c.kicad_sch": child},
    )
    assert sorted(map(sorted, nets.values())) == [
        ["R1.1"], ["R1.2"], ["R2.1", "R9.1"], ["R2.2", "R9.2"],
    ]


def test_channels_of_one_sheet_on_a_bus_stay_apart() -> None:
    """Each channel calls its output D0. Up here D0 is another member of the bus the
    channels' wires leave through, and all of them were one net."""
    child = _part("R1", "Device:R", "50 50 0", (
        '(instances (project "p" (path "/top/one" (reference "R1") (unit 1))'
        ' (path "/top/two" (reference "R2") (unit 1))))'
    )) + '(hierarchical_label "D0" (at 50 47.46 0))'
    nets = _joined(
        '(bus (pts (xy 100 10) (xy 100 90))) (label "D[0..1]" (at 100 10 0))'
        '(bus_entry (at 100 30) (size -5 -5)) (bus_entry (at 100 60) (size -5 -5))'
        '(wire (pts (xy 95 25) (xy 80 25))) (wire (pts (xy 95 55) (xy 80 55)))'
        '(label "D0" (at 90 25 0)) (label "D1" (at 90 55 0))'
        + _sheet("one", "c.kicad_sch", ("D0", "80 25")) + _sheet("two", "c.kicad_sch", ("D0", "80 55")),
        {"c.kicad_sch": child},
    )
    assert sorted(map(sorted, nets.values())) == [["R1.1"], ["R2.1"]]


def test_a_global_name_takes_in_the_local_labels_of_its_own_sheet_only() -> None:
    """A hidden VCC pin in a sub-sheet is not on what the sheet above calls VCC for itself."""
    below = _part("U1", "Logic:HC00", "50 50 0") + _part("R2", "Device:R", "80 50 0") + (
        '(label "VCC" (at 80 47.46 0))'
    )
    nets = _joined(
        _part("R1", "Device:R", "50 50 0") + '(label "VCC" (at 50 47.46 0))'
        + _sheet("one", "c.kicad_sch"),
        {"c.kicad_sch": below},
    )
    assert sorted(map(sorted, nets.values())) == [["R1.1"], ["R2.1", "U1.14"], ["U1.7"]]


def test_a_local_supply_stays_on_its_sheet() -> None:
    below = _part("R2", "Device:R", "50 50 0") + _part("#PWR2", "power:LOC", "50 47.46 0", value="LOC")
    nets = _joined(
        _part("R1", "Device:R", "50 50 0") + _part("#PWR1", "power:LOC", "50 47.46 0", value="LOC")
        + _sheet("one", "c.kicad_sch"),
        {"c.kicad_sch": below},
    )
    assert sorted(map(sorted, nets.values())) == [["R1.1"], ["R2.1"]]


@pytest.mark.parametrize("said", ["(convert 2)", "(body_style 2)"])
def test_the_other_drawing_of_a_gate_has_its_own_pins(said: str) -> None:
    nets = _joined(_part("U1", "Logic:GATE", "50 50 0", said) + '(label "HERE" (at 50 50 0))')
    assert nets == {"HERE": {"U1.2"}}


@pytest.mark.parametrize(
    ("above", "below", "first", "second"),
    [
        ("D[0..3]", "Q[0..1]", "Q0", "Q1"),
        # By place and not by name: the sheet's D2 is the first net of its bus.
        ("D[0..3]", "D[2..3]", "D2", "D3"),
        ("D[0..1]+", "Q[0..1]-", "Q0-", "Q1-"),
    ],
)
def test_a_range_goes_into_a_sheet_by_place(above: str, below: str, first: str, second: str) -> None:
    end = above.rpartition("]")[2]
    child = (
        _part("R9", "Device:R", "50 50 0") + f'(hierarchical_label "{below}" (at 10 10 0))'
        + f'(label "{first}" (at 50 47.46 0)) (label "{second}" (at 50 52.54 0))'
    )
    nets = _joined(
        _part("R1", "Device:R", "50 50 0")
        + f'(label "D0{end}" (at 50 47.46 0)) (label "D1{end}" (at 50 52.54 0))'
        + f'(bus (pts (xy 100 10) (xy 120 10))) (label "{above}" (at 110 10 0))'
        + _sheet("one", "c.kicad_sch", (below, "120 10")),
        {"c.kicad_sch": child},
    )
    assert sorted(map(sorted, nets.values())) == [["R1.1", "R9.1"], ["R1.2", "R9.2"]]


def test_a_value_that_names_another_field_is_that_fields_text() -> None:
    """KiCad's own simulation sources have the value ``${SIM.PARAMS}``, and it was shown so."""
    changed = _SIMPLE_SCH.replace(
        '(property "Value" "330")',
        '(property "Value" "${SIM.PARAMS} ${NOT_A_FIELD}") (property "Sim.Params" "dc=5")',
    )
    assert changed != _SIMPLE_SCH
    parts = {c.ref: c.value for c in parse_kicad_schematic(changed).components}
    assert parts["R1"] == "dc=5 ${NOT_A_FIELD}"
