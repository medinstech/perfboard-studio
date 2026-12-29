"""ERC: whether the circuit is right, before anybody asks whether the board is.

Every rule here is about a circuit nobody has placed: the parts are in the DESIGN and the
board is empty, because that is when the check is worth most -- before a board is bought.
One test holds that a part on the board is judged exactly as one in the design, so nothing
below is weaker for leaving the board out. The parts come from the catalog, which is where
the pin names these rules read come from in practice.
"""

from __future__ import annotations

import dataclasses
from dataclasses import replace
from pathlib import Path
from typing import get_args

import pytest

from perfboard_studio.catalog import catalog_part, search_catalog
from perfboard_studio.commands import create_empty_document
from perfboard_studio.erc import (
    KIND_BY_ARCHETYPE,
    RULES,
    SEVERITY,
    ErcFinding,
    run_erc,
    supply_kind,
)
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.guide import GuideOptions, build_guide
from perfboard_studio.model import (
    BodyArchetype,
    ComponentInstance,
    DocumentMeta,
    HoleCoord,
    Net,
    NetClass,
    NetNode,
    PerfDocument,
    SchematicPart,
)
from perfboard_studio.parsers.kicad import infer_net_class
from perfboard_studio.persist import parse_document_or_throw

ROOT = Path(__file__).resolve().parents[1]
LOOKUP = footprint_lookup()
META = DocumentMeta(name="erc", created="", modified="")


def cat(ref: str, catalog_id: str) -> SchematicPart:
    """A catalog part in the design, exactly as Add Part puts one there."""
    entry = catalog_part(catalog_id)
    assert entry is not None, catalog_id
    return SchematicPart(
        id=f"id-{ref}",
        ref=ref,
        value=entry.placed_value,
        footprint_id=entry.footprint_id,
        pin_names=entry.pin_names,
        symbol=entry.symbol,
    )


def plain(ref: str, footprint_id: str, **fields: object) -> SchematicPart:
    return SchematicPart(id=f"id-{ref}", ref=ref, value=ref, footprint_id=footprint_id, **fields)  # type: ignore[arg-type]


def circuit(
    parts: list[SchematicPart],
    nets: dict[str, tuple[str, ...]],
    classes: dict[str, NetClass] | None = None,
    **net_fields: dict[str, object],
) -> PerfDocument:
    """Parts and nets written as ``{"VCC": ("U1.8", "C1.1")}``; a net's class is the one the
    window gives a net of that name unless ``classes`` says otherwise."""
    built: list[Net] = []
    for index, (name, pins) in enumerate(nets.items()):
        nodes = tuple(NetNode(*pin.split(".")) for pin in pins)
        net_class = (classes or {}).get(name, infer_net_class(name))
        built.append(Net(id=f"n{index}", name=name, nodes=nodes, net_class=net_class))
    return dataclasses.replace(
        create_empty_document(META), parts=tuple(parts), nets=tuple(built)
    )


def checked(
    doc: PerfDocument, lookup=LOOKUP, *, power_entry: bool = False  # type: ignore[no-untyped-def]
) -> tuple[ErcFinding, ...]:
    """``run_erc``, without ``no-power-entry`` unless a test asks for it.

    Every circuit in this file is drawn without a connector, and that rule says so -- rightly
    -- about every one that names a supply. A test about another rule reads the rest; the
    rule's own tests pass ``power_entry=True``. Nor ``leg-open`` (tests/test_openlegs.py): most
    parts here are drawn with only the leg that matters. The shipped examples are held to ALL the
    rules in ``test_no_shipped_example_has_a_finding``.
    """
    return tuple(
        finding
        for finding in run_erc(doc, lookup)
        if power_entry or finding.rule not in ("no-power-entry", "leg-open")
    )


def rules(doc: PerfDocument) -> list[tuple[str, tuple[str, ...]]]:
    """Each finding as (rule, the pins it names), which is what a test asserts on."""
    return [(f.rule, tuple(f"{p.component_ref}.{p.pin}" for p in f.pins)) for f in checked(doc)]


# ---------------------------------------------------------------------------
# Completeness, and the boards that ship
# ---------------------------------------------------------------------------


def test_every_archetype_says_what_kind_of_part_it_is() -> None:
    assert set(KIND_BY_ARCHETYPE) == set(get_args(BodyArchetype))


def test_every_rule_has_a_severity_and_errors_come_first() -> None:
    assert set(SEVERITY) == set(RULES)
    severities = [SEVERITY[rule] for rule in RULES]
    assert severities == sorted(severities)  # "error" < "warning"


def test_no_shipped_example_has_a_finding() -> None:
    """The examples were built and checked by hand; a rule that fired on one would be a rule
    arguing with a working circuit."""
    for path in sorted((ROOT / "examples").rglob("*.perf")):
        doc = parse_document_or_throw(path.read_text(encoding="utf-8"))
        assert run_erc(doc, LOOKUP) == (), path.name


def test_the_catalog_s_supply_pins_are_exactly_the_ones_named_as_supplies() -> None:
    """Measured over every pin name the catalog has. VP and VN on an ESP32 are GPIOs, VIN,
    VBUS and 3V3 on a module may be outputs, and none of them is a chip's supply. V+ and V-
    are a split-supply op-amp's rails and VS the LM386's; VBAT on a DS1307 is a coin cell it
    can run without, and VREF on an ADC is the scale it measures against. VEE is the
    74HC4051's negative rail, which lets it switch signals below ground. VCCa and VCCb are the
    KY-051 level shifter's two supplies, one for each side. AVDD is the HX711's analogue
    supply: made on the board from VCC, but it is what the bridge hangs on, so an unwired
    one is worth a warning."""
    found: dict[str, set[str]] = {}
    for entry in search_catalog(""):
        for _, name in entry.pin_names:
            kind = supply_kind(name)
            if kind is not None:
                found.setdefault(kind, set()).add(name)
    assert found == {
        "positive": {
            "VCC", "VCC1", "VCC2", "VCCa", "VCCb", "VDD", "AVCC", "AVDD", "+VS", "V+", "VS",
        },
        "ground": {"GND", "AGND", "DGND"},
        "negative": {"VSS", "V-", "VEE"},
    }


def test_a_document_with_no_nets_is_not_checked_part_by_part() -> None:
    """Parts and nothing joining them is a circuit not started, not twelve findings."""
    doc = circuit([cat("U1", "ne555"), plain("R1", "r-axial-4")], {})
    assert checked(doc, LOOKUP) == ()


def test_a_part_on_the_board_is_judged_as_one_in_the_design() -> None:
    designed = circuit([cat("U1", "ne555"), plain("R1", "r-axial-4")], {"OUT": ("U1.3", "R1.1")})
    part = designed.parts[0]
    placed = dataclasses.replace(
        designed,
        parts=designed.parts[1:],
        components=(
            ComponentInstance(
                id=part.id,
                ref=part.ref,
                value=part.value,
                footprint_id=part.footprint_id,
                anchor=HoleCoord(3, 3),
                pin_names=part.pin_names,
            ),
        ),
    )
    assert rules(placed) == rules(designed) != []


# ---------------------------------------------------------------------------
# Supplies
# ---------------------------------------------------------------------------


def test_a_chip_with_its_supply_unwired_cannot_work() -> None:
    parts = [cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("C1", "c-disc-p2")]
    doc = circuit(parts, {"OUT": ("U1.3", "R1.1"), "GND": ("U1.1", "C1.2")})
    findings = checked(doc, LOOKUP)
    assert [(f.rule, f.severity, f.pins) for f in findings] == [
        ("supply-unconnected", "error", (NetNode("U1", "8"),))
    ]
    assert findings[0].message == "U1 pin 8 (VCC) is connected to nothing, so the chip is not powered."
    assert findings[0].refs == ("U1",)

    powered = circuit(parts, {"OUT": ("U1.3", "R1.1"), "GND": ("U1.1", "C1.2"), "VCC": ("U1.8", "U1.4", "C1.1")})
    assert checked(powered, LOOKUP) == ()


def test_a_chip_nobody_has_wired_yet_is_one_warning_and_not_a_list_of_errors() -> None:
    """While a circuit is being drawn most chips are not wired at all. Its supplies are not
    news then; that it is connected to nothing is."""
    doc = circuit([cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("R2", "r-axial-4")], {"A": ("R1.2", "R2.1")})
    assert rules(doc) == [("part-unconnected", ())]


def test_a_supply_alone_on_its_net_is_not_a_supply() -> None:
    """A power label put on one pin and spelled differently on the other is the commonest way
    a chip ends up unpowered on a sheet that LOOKS wired."""
    parts = [cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("C1", "c-disc-p2")]
    doc = circuit(
        parts,
        {"OUT": ("U1.3", "R1.1"), "GND": ("U1.1", "C1.2"), "VCC": ("U1.8",), "Vcc": ("C1.1",)},
    )
    assert rules(doc) == [
        ("supply-unconnected", ("U1.8",)),
        ("single-pin-net", ("U1.8",)),
        ("single-pin-net", ("C1.1",)),
    ]


def test_one_of_two_ground_pins_left_open_is_a_warning() -> None:
    """An ATmega328 has GND on 8 and 22, and both are meant to be wired."""
    parts = [cat("U1", "atmega328p"), plain("C1", "c-disc-p2"), plain("C2", "c-disc-p2")]
    doc = circuit(parts, {"+5V": ("U1.7", "U1.20", "C1.1"), "GND": ("U1.8", "C1.2"), "RST": ("U1.1", "C2.1")})
    findings = checked(doc, LOOKUP)
    assert [(f.rule, f.severity, f.pins) for f in findings] == [
        ("supply-pin-open", "warning", (NetNode("U1", "22"),))
    ]
    assert "while pin 8 (GND) is" in findings[0].message


def test_every_supply_by_its_own_name_and_avcc_is_one_of_them() -> None:
    parts = [cat("U1", "atmega328p"), plain("C1", "c-disc-p2")]
    doc = circuit(parts, {"+5V": ("U1.7", "C1.1"), "GND": ("U1.8", "U1.22", "C1.2")})
    assert rules(doc) == [("supply-unconnected", ("U1.20",))]


def test_a_module_needs_its_ground_and_nothing_else() -> None:
    """A Nano's VIN, 5V and 3V3 can each be the one it is powered by or one it powers
    something else from -- and two GND pins are one ground on its own board."""
    parts = [cat("A1", "arduino-nano"), plain("R1", "r-axial-4"), plain("LED1", "led-5mm")]
    grounded = circuit(parts, {"D2": ("A1.9", "R1.1"), "GND": ("A1.4", "LED1.2")})
    assert checked(grounded, LOOKUP) == ()

    floating = circuit(parts, {"D2": ("A1.9", "R1.1"), "K": ("R1.2", "LED1.2")})
    findings = checked(floating, LOOKUP)
    assert [(f.rule, f.pins) for f in findings] == [
        ("supply-unconnected", (NetNode("A1", "4"), NetNode("A1", "7")))
    ]
    assert findings[0].message == (
        "A1 pins 4 and 7 (GND) are connected to nothing, so the module shares no ground with "
        "the rest of the circuit."
    )


def test_a_regulator_needs_its_input_and_an_lm317_its_adj() -> None:
    parts = [cat("U1", "7805"), plain("C1", "c-disc-p2"), plain("C2", "c-disc-p2")]
    doc = circuit(parts, {"GND": ("U1.2", "C1.2", "C2.2"), "+5V": ("U1.3", "C2.1")})
    findings = checked(doc, LOOKUP)
    assert [f.message for f in findings] == [
        "U1 pin 1 (IN) is connected to nothing, so the regulator has no input."
    ]

    parts = [cat("U2", "lm317t"), plain("C1", "c-disc-p2"), plain("C2", "c-disc-p2")]
    doc = circuit(parts, {"VIN": ("U2.3", "C1.1"), "VOUT": ("U2.2", "C2.1")})
    assert [f.message for f in checked(doc, LOOKUP)] == [
        "U2 pin 1 (ADJ) is connected to nothing, so its output is not regulated."
    ]


def test_in_is_a_supply_only_on_a_regulator() -> None:
    """On a ULN2003 the inputs are IN1..IN7, and on a block somebody described with VCC, GND,
    IN and OUT the IN is a signal. Neither is a regulator's input."""
    box = plain(
        "U1",
        "box-4x1-p1-r1-12x5x10",
        pin_names=(("1", "VCC"), ("2", "GND"), ("3", "IN"), ("4", "OUT")),
    )
    doc = circuit([box, plain("R1", "r-axial-4")], {"+5V": ("U1.1", "R1.1"), "GND": ("U1.2", "R1.2")})
    assert checked(doc, LOOKUP) == ()
    # ...and it IS checked as a chip: its own GND left open is found.
    doc = circuit([box, plain("R1", "r-axial-4")], {"+5V": ("U1.1", "R1.1"), "S": ("U1.3", "R1.2")})
    assert rules(doc) == [("supply-unconnected", ("U1.2",))]


# ---------------------------------------------------------------------------
# Drawn in backwards
# ---------------------------------------------------------------------------


def test_a_chip_drawn_in_backwards_is_on_the_wrong_rails() -> None:
    parts = [cat("U1", "ne555"), plain("C1", "c-disc-p2")]
    doc = circuit(parts, {"+5V": ("U1.1", "U1.4", "C1.1"), "GND": ("U1.8", "C1.2")})
    assert [f.message for f in checked(doc, LOOKUP)] == [
        "U1 pin 1 (GND) is on +5V, a power net: its ground is connected to a supply.",
        "U1 pin 8 (VCC) is on GND, a ground net: its supply is connected to ground.",
    ]


def test_a_part_with_its_supplies_tied_together_is_left_alone() -> None:
    """A DS18B20 in parasite mode has VDD on ground, as its datasheet says to."""
    parts = [cat("U1", "ds18b20"), plain("R1", "r-axial-4")]
    doc = circuit(parts, {"GND": ("U1.1", "U1.3", "R1.2"), "DQ": ("U1.2", "R1.1")})
    assert checked(doc, LOOKUP) == ()


def test_an_electrolytic_in_backwards() -> None:
    parts = [plain("C1", "c-elec-d5-p2"), plain("R1", "r-axial-4")]
    doc = circuit(parts, {"+5V": ("C1.2", "R1.1"), "GND": ("C1.1", "R1.2")})
    findings = checked(doc, LOOKUP)
    assert [(f.rule, f.severity) for f in findings] == [("polarity-reversed", "error")]
    assert findings[0].message == (
        "C1's + lead (pin 1) is on GND, a ground net, and its - lead (pin 2) on +5V, a "
        "supply: it is drawn the wrong way round."
    )
    assert findings[0].net_ids == ("n1", "n0")


def test_on_a_negative_rail_the_plus_on_ground_is_right() -> None:
    """KiCad's import calls -12V a power net, and a decoupling cap on it has its + on ground.
    So does a rail declared negative by its voltage, whatever it is called."""
    parts = [plain("C1", "c-elec-d5-p2"), plain("R1", "r-axial-4")]
    doc = circuit(parts, {"-12V": ("C1.2", "R1.1"), "GND": ("C1.1", "R1.2")})
    assert checked(doc, LOOKUP) == ()
    declared = dataclasses.replace(
        doc,
        nets=(dataclasses.replace(doc.nets[0], name="RAIL", net_class="power", voltage_v=-9.0), doc.nets[1]),
    )
    assert checked(declared, LOOKUP) == ()


def test_an_led_in_backwards_never_lights_and_a_clamp_diode_is_not_backwards() -> None:
    parts = [plain("LED1", "led-5mm"), plain("R1", "r-axial-4")]
    doc = circuit(parts, {"+5V": ("LED1.2", "R1.1"), "GND": ("LED1.1", "R1.2")})
    assert [f.message for f in checked(doc, LOOKUP)] == [
        "LED1's anode (pin 1) is on GND, a ground net, and its cathode (pin 2) on +5V, a "
        "supply: it is drawn the wrong way round and will never light."
    ]

    clamp = [cat("D1", "1n4148"), plain("R1", "r-axial-4")]
    doc = circuit(clamp, {"+5V": ("D1.1", "R1.1"), "GND": ("D1.2", "R1.2")})
    assert checked(doc, LOOKUP) == ()


def test_a_zener_in_backwards_holds_nothing_and_a_diode_from_a_supply_to_ground_is_a_short() -> None:
    def said(diode: str, **nets: str) -> list[str]:
        parts = [cat("D1", diode), plain("R1", "r-axial-4"), plain("R2", "r-axial-4"), plain("J1", "hdr-1x4")]
        named = {name.replace("P12V", "+12V").replace("M12V", "-12V"): tuple(pins.split()) for name, pins in nets.items()}
        return [f.message for f in checked(circuit(parts, named), LOOKUP)
                if f.rule == "polarity-reversed"]

    under = {"P12V": "J1.1 R1.1", "GND": "J1.2 R2.2"}
    # Its band on what the resistor brings: a reference. Turned round, 0.7 V.
    assert said("1n4733a", **under | {"OUT": "R1.2 R2.1 D1.1", "GND": "J1.2 R2.2 D1.2"}) == []
    assert said("1n4733a", **under | {"OUT": "R1.2 R2.1 D1.2", "GND": "J1.2 R2.2 D1.1"}) == [
        "D1 is the wrong way round: current from +12V goes straight through it as through an ordinary diode, "
        "so it holds no voltage. Its banded end belongs on OUT."]
    # 0.7 V of an ordinary diode is a voltage somebody may want.
    assert said("1n4148", **under | {"OUT": "R1.2 R2.1 D1.2", "GND": "J1.2 R2.2 D1.1"}) == []
    # What holds the gate of a P-channel MOSFET close to its supply.
    assert said("1n4742a", P12V="J1.1 D1.1 R1.1", GATE="D1.2 R1.2 R2.1", GND="J1.2 R2.2") == []
    assert said("1n4742a", P12V="J1.1 D1.2 R1.1", GATE="D1.1 R1.2 R2.1", GND="J1.2 R2.2") == [
        "D1 is the wrong way round: current from +12V goes straight through it as through an ordinary diode, "
        "so it holds no voltage. Its banded end belongs on +12V."]
    # Straight from a supply to ground, any diode; and under a negative one a Zener's band is on ground.
    for one in ("1n4007", "1n4742a"):
        assert said(one, P12V="J1.1 D1.2 R1.1", GND="J1.2 D1.1 R1.2 R2.1", OUT="R2.2") == [
            "D1 is the wrong way round: like this it joins +12V to GND, a short circuit. Its banded end belongs on +12V."]
        assert said(one, P12V="J1.1 D1.1 R1.1", GND="J1.2 D1.2 R1.2 R2.1", OUT="R2.2") == []
    assert said("1n4733a", M12V="J1.1 R1.1", OUT="R1.2 R2.1 D1.2", GND="J1.2 R2.2 D1.1") == []


# ---------------------------------------------------------------------------
# NC pins, and nets that name what is not there
# ---------------------------------------------------------------------------


def test_a_wired_nc_pin_is_a_warning_on_a_sensor() -> None:
    """Pin 3 of a DHT11 is NC; a data wire on it is the wire meant for pin 2."""
    parts = [cat("U1", "dht11"), plain("R1", "r-axial-4")]
    doc = circuit(parts, {"+5V": ("U1.1", "R1.1"), "DATA": ("U1.3", "R1.2"), "GND": ("U1.4", "R1.2")})
    found = rules(doc)
    assert ("nc-pin-connected", ("U1.3",)) in found


def test_nc_on_a_terminal_or_a_relay_module_is_a_contact() -> None:
    """On the relay terminal of nano-relay NC is the normally-closed contact (that board is
    held clean above); on a module carrying COM, NO and NC, so is it."""
    module = plain(
        "K1",
        "box-6x1-p1-r1-30x15x18",
        pin_names=(("1", "VCC"), ("2", "GND"), ("3", "IN"), ("4", "COM"), ("5", "NO"), ("6", "NC")),
    )
    nets = {"+5V": ("K1.1", "K1.3"), "GND": ("K1.2", "J1.2"), "LOAD": ("K1.6", "J1.1")}
    doc = circuit([module, plain("J1", "screw-terminal-2")], nets)
    assert checked(doc, LOOKUP) == ()
    # The same pin on the same block with no contacts beside it IS an absence.
    sensor = dataclasses.replace(module, pin_names=(*module.pin_names[:3], ("6", "NC")))
    doc = circuit([sensor, plain("J1", "screw-terminal-2")], nets)
    assert rules(doc) == [("nc-pin-connected", ("K1.6",))]


def test_a_net_naming_a_pin_the_part_lacks_and_a_part_nobody_has() -> None:
    """Neither joins anything: U1's only wire goes to a pin it does not have, so U1 is
    connected to nothing, and R2's goes to a part nobody has."""
    parts = [cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("R2", "r-axial-4")]
    doc = circuit(parts, {"X": ("U1.9", "R1.1"), "Y": ("R2.1", "Q7.1"), "Z": ("R1.2", "R2.2")})
    found = checked(doc, LOOKUP)
    assert [(f.rule, f.severity, f.message) for f in found if f.rule.startswith(("pin-", "part-"))] == [
        ("pin-not-on-part", "error", "X names U1 pin 9, which dip-8 does not have."),
        ("part-unconnected", "warning", "U1 is connected to nothing: no pin of it is on a net with another pin."),
        ("part-not-defined", "warning", "Y names Q7, which is neither on the board nor in the design."),
    ]


def test_a_part_whose_value_is_the_part_needs_one() -> None:
    """A resistor and a capacitor with no value got through every check, and the guide's
    first step read "R1 -- I6 -> L6" (the newcomer walk). A chip, an LED and a header are
    named by what they are, so an empty value there is not asked about."""
    parts = [
        dataclasses.replace(plain("R1", "r-axial-4"), value=""),
        dataclasses.replace(plain("C1", "c-disc-p2"), value=" "),
        dataclasses.replace(plain("U1", "dip-8"), value=""),
        dataclasses.replace(plain("D1", "led-3mm"), value=""),
        dataclasses.replace(plain("J1", "hdr-1x2"), value=""),
    ]
    doc = circuit(parts, {"A": ("R1.1", "C1.1", "U1.1", "D1.1", "J1.1")})
    found = [(f.rule, f.severity, f.refs, f.message) for f in checked(doc) if f.rule == "value-missing"]
    assert found == [
        ("value-missing", "warning", ("R1",), "R1 has no value, so nothing says which one to fit."),
        ("value-missing", "warning", ("C1",), "C1 has no value, so nothing says which one to fit."),
    ]
    # Asked whether or not it is wired: a value is not a connection.
    assert [f.refs for f in checked(circuit(parts, {})) if f.rule == "value-missing"] == [("R1",), ("C1",)]


def test_a_finding_is_plain_data_about_named_pins() -> None:
    parts = [cat("U1", "ne555"), plain("R1", "r-axial-4")]
    doc = circuit(parts, {"OUT": ("U1.3", "R1.1"), "GND": ("U1.1", "R1.2")})
    for finding in checked(doc, LOOKUP):
        assert isinstance(finding, ErcFinding)
        assert finding.rule in RULES and finding.severity == SEVERITY[finding.rule]
        assert finding.refs and finding.pins


def test_the_guide_says_it_is_building_a_circuit_with_an_error_in_it() -> None:
    """LVS passes a board that faithfully reproduces an unpowered chip, so nothing else in
    the guide would mention it -- and the guide is what sends somebody to the iron."""
    parts = [cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("C1", "c-disc-p2")]
    doc = circuit(parts, {"OUT": ("U1.3", "R1.1"), "GND": ("U1.1", "C1.2")})
    english = build_guide(doc, LOOKUP)
    warning = next(w for w in english.warnings if w.code == "erc-error")
    assert warning.message.startswith("1 error(s) in the circuit itself (U1) — a chip or a module")
    turkish = build_guide(doc, LOOKUP, GuideOptions(language="tr"))
    warning = next(w for w in turkish.warnings if w.code == "erc-error")
    assert warning.message.startswith("Devrenin kendisinde 1 hata var (U1) — ")

    powered = circuit(parts, {"OUT": ("U1.3", "R1.1"), "GND": ("U1.1", "C1.2"), "VCC": ("U1.8", "C1.1")})
    assert "erc-error" not in {w.code for w in build_guide(powered, LOOKUP).warnings}


@pytest.mark.parametrize("name", ["GND", "gnd", " GND ", "AGND", "PGND", "GND2", "0V"])
def test_ground_is_ground_however_it_is_written(name: str) -> None:
    assert supply_kind(name) == "ground"


@pytest.mark.parametrize("name", ["VIN", "VBUS", "3V3", "+5V", "VP", "VN", "VE", "VO", "VREF", "VMOT", "IN", ""])
def test_these_are_not_supplies_a_chip_must_be_given(name: str) -> None:
    assert supply_kind(name) is None


# ---------------------------------------------------------------------------
# no-power-entry
# ---------------------------------------------------------------------------


def _blinker(*extra: SchematicPart, **nets: tuple[str, ...]) -> PerfDocument:
    """A 555 blinker drawn pin to pin -- VCC, GND and the timing -- plus ``extra``."""
    parts = [cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("C1", "c-elec-d5-p2"), *extra]
    wired = {
        "VCC": ("U1.8", "U1.4", "R1.1"),
        "GND": ("U1.1", "C1.2"),
        "THR": ("U1.6", "U1.2", "C1.1"),
        "DIS": ("U1.7", "R1.2"),
    }
    for name, pins in nets.items():
        wired[name] = (*wired.get(name, ()), *pins)
    return circuit(list(parts), wired)


def test_a_circuit_with_nothing_to_bring_power_in_is_told_so() -> None:
    """The blinker of the round-1 walkthrough: VCC and GND joined, no battery clip and no
    terminal anywhere, and every check passed. One warning, ringed on the chip's supply."""
    (finding,) = checked(_blinker(), power_entry=True)
    assert (finding.rule, finding.severity) == ("no-power-entry", "warning")
    assert finding.pins == (NetNode("U1", "8"),)
    assert finding.refs == ("U1",)
    assert finding.message == (
        "Nothing brings power onto the board: no connector, terminal, battery clip or module "
        "is wired to VCC and GND. Wire one to the supply and to ground."
    )


def test_any_connector_or_module_on_a_supply_net_brings_power_in() -> None:
    """A terminal, a header, a battery clip's pads or a devkit: whatever is wired to a
    supply net is the way in. Whether it reaches both rails is not judged."""
    for extra, where in (
        (plain("J1", "screw-terminal-2"), {"VCC": ("J1.1",), "GND": ("J1.2",)}),
        (plain("J1", "hdr-1x2"), {"GND": ("J1.2",)}),
        (cat("BT1", "battery-9v-clip"), {"VCC": ("BT1.1",), "GND": ("BT1.2",)}),
        (cat("A1", "arduino-nano"), {"GND": ("A1.29",)}),
    ):
        doc = _blinker(extra, **where)
        assert [f for f in checked(doc, power_entry=True) if f.rule == "no-power-entry"] == [], extra.ref


def test_what_comes_in_through_diodes_is_a_way_in() -> None:
    """A transformer's two wires are on neither rail: a bridge stands between, in one part or four."""
    terminal = plain("J1", "screw-terminal-2")
    one = _blinker(terminal, cat("D1", "db107"), VCC=("D1.1",), GND=("D1.2",), X=("J1.1", "D1.4"), Y=("J1.2", "D1.3"))
    four = _blinker(terminal, *(cat(f"D{n}", "1n4007") for n in range(1, 5)),
                    VCC=("D1.1", "D2.1"), GND=("D3.2", "D4.2"), X=("J1.1", "D1.2", "D3.1"), Y=("J1.2", "D2.2", "D4.1"))
    for doc in (one, four):
        assert [f for f in checked(doc, power_entry=True) if f.rule == "no-power-entry"] == []
    # The diode across a relay lets nothing in, and neither does a bridge with nothing before it.
    for doc in (
        _blinker(terminal, cat("Q1", "bc547"), cat("D1", "1n4007"),
                 VCC=("D1.1",), DRAIN=("D1.2", "Q1.1", "J1.1"), GND=("Q1.3",)),
        _blinker(cat("D1", "db107"), VCC=("D1.1",), GND=("D1.2",)),
    ):
        assert [f.rule for f in checked(doc, power_entry=True) if f.rule == "no-power-entry"] == ["no-power-entry"]


def test_a_terminal_on_a_regulators_input_is_a_way_in() -> None:
    """Power comes in through a 7805: the terminal is on IN, the chips on OUT. Nothing about
    the topology is judged, so a connector on any supply net -- IN included -- is enough."""
    doc = _blinker(
        cat("U2", "7805"),
        plain("J1", "screw-terminal-2"),
        VIN=("J1.1", "U2.1"),
        GND=("J1.2", "U2.2"),
        VCC=("U2.3",),
    )
    assert [f.rule for f in checked(doc, power_entry=True)] == []


def test_nothing_is_said_where_no_supply_is_named() -> None:
    """Two resistors and an LED on signal nets: nothing in it names a supply, so there is
    nothing to judge, and nothing is said."""
    doc = circuit(
        [plain("R1", "r-axial-4"), plain("R2", "r-axial-4"), plain("D1", "led-5mm")],
        {"A": ("R1.2", "D1.1"), "B": ("D1.2", "R2.1")},
    )
    assert [f.rule for f in checked(doc, power_entry=True)] == []


def test_a_long_list_of_supplies_is_cut_short() -> None:
    doc = circuit(
        [cat("U1", "ne555"), plain("R1", "r-axial-4"), plain("R2", "r-axial-4"),
         plain("R3", "r-axial-4"), plain("R4", "r-axial-4")],
        {"VCC": ("U1.8", "U1.4", "R1.1"), "GND": ("U1.1", "R1.2"), "+5V": ("R2.1", "R3.1"),
         "+12V": ("R3.2", "R4.1"), "GNDA": ("R4.2", "R2.2")},
    )
    (finding,) = checked(doc, power_entry=True)
    assert "is wired to VCC, GND, +5V and 2 more." in finding.message


def test_the_power_modules_on_wires_are_not_chips_and_a_wired_supply_chain_is_quiet() -> None:
    """A charger, a boost converter and a 3.3 V regulator module are ``wire-<n>`` parts, which ERC
    treats as connectors (``flying-leads``): the pads their wires land in, not chips with a
    supply pin to be left open. Wired as they are
    meant to be -- the TP4056 between a terminal, a cell holder and a load; the MT3608 from a
    cell holder to a load; the AMS1117 from a terminal to a devkit's 3V3 -- ERC says nothing,
    on nets named for what they carry and on nets named for the pad they are wired to.
    Their pin names are therefore never read as supplies."""
    tp4056 = [cat("U1", "tp4056-module"), plain("J1", "screw-terminal-2"),
              cat("BT1", "battery-aa-holder"), plain("J2", "hdr-1x2")]
    mt3608 = [cat("U1", "mt3608-boost"), cat("BT1", "battery-aa-holder"), plain("J2", "hdr-1x2")]
    ams1117 = [cat("U1", "ams1117-33-module"), plain("J1", "screw-terminal-2"),
               cat("A1", "esp32-devkitc")]
    docs = [
        circuit(tp4056, {"5V": ("J1.1", "U1.1"), "GND": ("J1.2", "U1.2"),
                         "BAT+": ("U1.5", "BT1.1"), "BAT-": ("U1.6", "BT1.2"),
                         "VOUT": ("U1.3", "J2.1"), "GND2": ("U1.4", "J2.2")}),
        circuit(tp4056, {"VCC": ("J1.1", "U1.1"),
                         "GND": ("J1.2", "U1.2", "U1.6", "BT1.2", "U1.4", "J2.2"),
                         "VBAT": ("U1.5", "BT1.1"), "VOUT": ("U1.3", "J2.1")}),
        circuit(mt3608, {"VIN": ("BT1.1", "U1.1"), "GND": ("BT1.2", "U1.2", "U1.4", "J2.2"),
                         "VOUT": ("U1.3", "J2.1")}),
        circuit(mt3608, {"+3V": ("BT1.1", "U1.1"), "GND": ("BT1.2", "U1.2", "U1.4", "J2.2"),
                         "+5V": ("U1.3", "J2.1")}),
        circuit(ams1117, {"+5V": ("J1.1", "U1.1"), "GND": ("J1.2", "U1.2", "A1.14"),
                          "+3V3": ("U1.3", "A1.1")}),
        circuit(ams1117, {"VIN": ("J1.1", "U1.1"), "GND": ("J1.2", "U1.2", "A1.14"),
                          "OUT": ("U1.3", "A1.1")}),
    ]
    for doc in docs:
        assert checked(doc, power_entry=True) == ()
    # Not quiet because ERC looks at nothing: the same devkit with its ground left off the
    # regulator's is still a module that needs one.
    (finding, *_) = checked(
        circuit(ams1117, {"+5V": ("J1.1", "U1.1"), "GND": ("J1.2", "U1.2"),
                          "+3V3": ("U1.3", "A1.1")}),
        power_entry=True,
    )
    assert finding.refs == ("A1",)


def test_a_coil_a_transistor_switches_is_asked_for_its_diode() -> None:
    def asked(low: str = "Q1.2", across: tuple[str, str] | None = None, id_: str = "solenoid-valve-12v",
              rule: str = "coil-no-diode") -> list[tuple[str, ...]]:
        parts = [cat("SOL1", id_), cat("Q1", "irlz44n"), cat("D1", "1n4007"), plain("J1", "hdr-1x4")]
        nets = {"+12V": ["SOL1.2", "J1.1"], "LOW": ["SOL1.1", low, "J1.4"], "GATE": ["Q1.1", "J1.2"], "GND": ["Q1.3", "J1.3"]}
        for net, pin in zip(across or (), ("D1.1", "D1.2"), strict=False):
            nets[net].append(pin)
        return [f.refs for f in checked(circuit(parts, {name: tuple(pins) for name, pins in nets.items()}))
                if f.rule == rule]

    assert asked() == asked(id_="solenoid-lock-12v") == asked(id_="dc-motor-130") == [("SOL1", "Q1")]
    # A diode from its supply to somewhere else is not across it.
    assert asked(across=("+12V", "GND")) == [("SOL1", "Q1")]
    assert asked(across=("+12V", "LOW")) == asked(across=("+12V", "LOW"), rule="polarity-reversed") == []
    # The other way round it is a short circuit through the transistor, and that is what is said.
    assert asked(across=("LOW", "+12V")) == []
    assert asked(across=("LOW", "+12V"), rule="polarity-reversed") == [("D1", "SOL1")]
    # Nothing here says what is past a connector.
    assert asked(low="J1.4") == []


def test_a_diode_that_leads_round_a_regulator_is_the_wrong_way_round() -> None:
    def told(regulator: SchematicPart, legs: str) -> list[tuple[str, ...]]:
        """``legs`` is which of its legs the diode's anode and band are on: "IN OUT"."""
        names = dict(regulator.pin_names)
        nets = {name: [f"U1.{number}", f"J1.{number}"] for number, name in names.items()}
        for number, leg in zip((2, 1), legs.split(), strict=True):
            nets[leg].append(f"D1.{number}")
        found = checked(circuit([regulator, cat("D1", "1n4007"), plain("J1", "hdr-1x3")],
                                {f"N_{name}": tuple(pins) for name, pins in nets.items()}))
        return [(*f.refs, f.message.rsplit(" ", 1)[1]) for f in found if f.rule == "polarity-reversed"]

    for id_ in ("lm317t", "7805", "78l05", "mcp1700-3302", "ld1117v33"):
        assert told(cat("U1", id_), "IN OUT") == [("D1", "U1", "N_IN.")]
        # From its output back to its input: how the data sheets draw it.
        assert told(cat("U1", id_), "OUT IN") == []
    # Below ground the input is the lower one, and it is all the other way about.
    for id_ in ("lm337t", "7905", "7912"):
        assert told(cat("U1", id_), "OUT IN") == [("D1", "U1", "N_OUT.")]
        assert told(cat("U1", id_), "IN OUT") == []
    # As a netlist names it, "LM317" and not the catalog's LM317T.
    named = dataclasses.replace(cat("U1", "lm317t"), value="LM317")
    assert told(named, "IN OUT") == [("D1", "U1", "N_IN.")]
    # The diode from ADJ to the output, and one that stands before the regulator, lead round nothing.
    assert told(cat("U1", "lm317t"), "ADJ OUT") == []
    before = circuit([cat("U1", "7805"), cat("D1", "1n4007"), plain("J1", "hdr-1x3")],
                     {"RAW": ("J1.1", "D1.2"), "VIN": ("D1.1", "U1.1"), "GND": ("J1.2", "U1.2"), "+5V": ("U1.3", "J1.3")})
    assert "polarity-reversed" not in {f.rule for f in checked(before)}


def _leds(doc: PerfDocument) -> list[str]:
    return [f.message.split(" with ")[0] for f in checked(doc) if f.rule == "led-no-resistor"]


def test_an_led_with_nothing_to_hold_its_current_down_is_reported() -> None:
    nano, led = cat("A1", "arduino-nano"), plain("LED1", "led-5mm")
    battery = dataclasses.replace(plain("BT1", "wire-2"), value="9V")
    pin_13 = {"D13": ("A1.30", "LED1.1"), "GND": ("A1.7", "LED1.2")}
    assert _leds(circuit([nano, led], pin_13)) == ["LED1 is between D13 and GND"]
    # Lit when the pin is low, and between two pins.
    assert _leds(circuit([nano, led], {"D13": ("A1.30", "LED1.2"), "+5V": ("A1.8", "LED1.1")})) == [
        "LED1 is between +5V and D13"]
    assert _leds(circuit([nano, led], {"A": ("A1.11", "LED1.1"), "K": ("A1.13", "LED1.2"),
                                       "GND": ("A1.7", "A1.4")})) == ["LED1 is between A and K"]
    # Straight across a battery, and two side by side on one pin.
    assert _leds(circuit([battery, led], {"VCC": ("BT1.1", "LED1.1"), "GND": ("BT1.2", "LED1.2")})) == [
        "LED1 is between VCC and GND"]
    two = {"D13": ("A1.30", "LED1.1", "LED2.1"), "GND": ("A1.7", "LED1.2", "LED2.2")}
    assert _leds(circuit([nano, led, plain("LED2", "led-3mm")], two)) == [
        "LED1 is between D13 and GND", "LED2 is between D13 and GND"]


def test_an_led_that_is_held_down_or_needs_nothing_is_not_reported() -> None:
    nano, led, r1 = cat("A1", "arduino-nano"), plain("LED1", "led-5mm"), plain("R1", "r-axial-4")
    behind = {"D13": ("A1.30", "R1.1"), "LIT": ("R1.2", "LED1.1"), "GND": ("A1.7", "LED1.2")}
    before = {"D13": ("A1.30", "LED1.1"), "LIT": ("R1.2", "LED1.2"), "GND": ("A1.7", "R1.1")}
    assert _leds(circuit([nano, led, r1], behind)) == _leds(circuit([nano, led, r1], before)) == []
    # In a row it is another LED that takes the volts, and this does not add them up.
    row = {"D13": ("A1.30", "LED1.1"), "MID": ("LED1.2", "LED2.1"), "GND": ("A1.7", "LED2.2")}
    assert _leds(circuit([nano, led, plain("LED2", "led-5mm")], row)) == []
    # A transistor's collector is not a supply, a 12 V LED has its own resistor, and a coin
    # cell gives no more than an LED takes.
    driven = {"+5V": ("A1.8", "LED1.1"), "C": ("Q1.1", "LED1.2"), "B": ("A1.30", "Q1.2"), "GND": ("A1.7", "Q1.3")}
    assert _leds(circuit([nano, led, cat("Q1", "bc547")], driven)) == []
    across = {"VCC": ("BT1.1", "LED1.1"), "GND": ("BT1.2", "LED1.2")}
    for cell, value in (("12V", "Red 12 V"), ("CR2032", "Red")):
        parts = [dataclasses.replace(plain("BT1", "wire-2"), value=cell), dataclasses.replace(led, value=value)]
        assert _leds(circuit(parts, across)) == []


def test_a_display_said_to_be_at_an_address_it_cannot_have_is_told() -> None:
    """It was taken to be at 0x27 without a word, whatever its value said."""
    said = {}
    for id_, value in (("lcd-1602-i2c", "LCD1602 I2C 0x45"), ("lcd-1602-i2c", "LCD1602 I2C 0x20"),
                       ("lcd-1602-i2c", "LCD1602 I2C PCF8574A 0x27"), ("ssd1306-i2c-gnd-vcc", "SSD1306 OLED 0x27")):
        found = checked(circuit([replace(cat("J1", id_), value=value)], {}))
        said[value] = [f.message for f in found if f.rule == "i2c-address-impossible"]
    assert [len(one) for one in said.values()] == [1, 0, 1, 1]
    assert "0x45" in said["LCD1602 I2C 0x45"][0] and said["LCD1602 I2C 0x45"][0].endswith("taken to be at 0x27.")
    assert said["LCD1602 I2C PCF8574A 0x27"][0].endswith("at 0x3F.")
    assert said["SSD1306 OLED 0x27"][0].endswith("at 0x3C.")


def _unheard(parts: list[SchematicPart], nets: dict[str, tuple[str, ...]]) -> list[tuple[str, ...]]:
    return [f.refs for f in checked(circuit(parts, nets)) if f.rule == "no-pull-up"]


def test_a_one_wire_sensor_nothing_holds_up_is_reported_once_for_the_wire() -> None:
    nano, sensor, r1 = cat("A1", "arduino-nano"), cat("U1", "ds18b20"), plain("R1", "r-axial-4")
    rails = {"+5V": ("A1.8", "U1.3"), "GND": ("A1.7", "U1.1")}
    assert _unheard([nano, sensor], {**rails, "DATA": ("A1.9", "U1.2")}) == [("U1",)]
    two = {"+5V": ("A1.8", "U1.3", "U2.3"), "GND": ("A1.7", "U1.1", "U2.1"), "DATA": ("A1.9", "U1.2", "U2.2")}
    assert _unheard([nano, sensor, cat("U2", "ds18b20")], two) == [("U1", "U2")]
    # A resistor to ground, or on to an LED, holds nothing up.
    down = {**rails, "GND": ("A1.7", "U1.1", "R1.1"), "DATA": ("A1.9", "U1.2", "R1.2")}
    assert _unheard([nano, sensor, r1], down) == [("U1",)]


def test_a_one_wire_sensor_held_up_or_not_joined_yet_is_not_reported() -> None:
    nano, sensor, r1 = cat("A1", "arduino-nano"), cat("U1", "ds18b20"), plain("R1", "r-axial-4")
    rails = {"+5V": ("A1.8", "U1.3", "R1.1"), "GND": ("A1.7", "U1.1")}
    assert _unheard([nano, sensor, r1], {**rails, "DATA": ("A1.9", "U1.2", "R1.2")}) == []
    # Nobody listens yet, or what does is past a connector with what else is there.
    assert _unheard([nano, sensor, r1], rails) == []
    out = {**rails, "DATA": ("J1.1", "U1.2"), "X": ("J1.2", "A1.9")}
    assert _unheard([nano, sensor, r1, plain("J1", "hdr-1x2")], out) == []
    # The other sensors have their own, or a library that holds the wire up by itself.
    humid = {"+5V": ("A1.8", "U2.1"), "GND": ("A1.7", "U2.4"), "DATA": ("A1.9", "U2.2")}
    assert _unheard([nano, cat("U2", "dht22")], humid) == []


def test_i2c_wires_with_bare_chips_alone_on_them_are_told_once_for_the_pair() -> None:
    nano, clock, memory = cat("A1", "arduino-nano"), cat("U1", "ds1307"), cat("U2", "24lc256")
    rails = {"+5V": ("A1.8", "U1.8", "U2.8"), "GND": ("A1.7", "U1.4", "U2.4")}
    bus = {"SDA": ("A1.14", "U1.5", "U2.5"), "SCL": ("A1.15", "U1.6", "U2.6")}
    found = [f for f in checked(circuit([nano, clock, memory], {**rails, **bus})) if f.rule == "no-pull-up"]
    assert [(f.refs, f.severity, [p.pin for p in f.pins]) for f in found] == [(("U1", "U2"), "warning", ["5", "6"])]
    assert "SDA and SCL have no resistor" in found[0].message
    # One of the two is held, and the other is told by its name.
    r1, r2 = plain("R1", "r-axial-4"), plain("R2", "r-axial-4")
    one = {**rails, "+5V": (*rails["+5V"], "R1.1"), "SDA": (*bus["SDA"], "R1.2"), "SCL": bus["SCL"]}
    [half] = [f for f in checked(circuit([nano, clock, memory, r1], one)) if f.rule == "no-pull-up"]
    assert "U1's SCL has no resistor" in half.message
    both = {**one, "+5V": (*one["+5V"], "R2.1"), "SCL": (*bus["SCL"], "R2.2")}
    assert _unheard([nano, clock, memory, r1, r2], both) == []


@pytest.mark.parametrize("other", ["ds3231-rtc", "gy-521", "lcd-1602-i2c", "sparkfun-logic-level-converter", ""])
def test_i2c_wires_that_something_else_holds_or_may_hold_are_let_be(other: str) -> None:
    """A module has resistors of its own, a level converter too, and nobody knows what is past a plug."""
    nano, clock = cat("A1", "arduino-nano"), cat("U1", "ds1307")
    rest = plain("J1", "hdr-1x4") if not other else cat("J1", other)
    names = {name: number for number, name in rest.pin_names or ()}
    data, line = (names.get("SDA") or names.get("LV1") or "1"), (names.get("SCL") or names.get("LV2") or "2")
    nets = {"+5V": ("A1.8", "U1.8"), "GND": ("A1.7", "U1.4"),
            "SDA": ("A1.14", "U1.5", f"J1.{data}"), "SCL": ("A1.15", "U1.6", f"J1.{line}")}
    assert _unheard([nano, clock, rest], nets) == []
    # With no controller on them yet there is nobody to hear.
    assert _unheard([clock], {"SDA": ("U1.5",), "SCL": ("U1.6",)}) == []


def _astray(parts: list[SchematicPart], nets: dict[str, tuple[str, ...]]) -> list[str]:
    return [f.message for f in checked(circuit(parts, nets)) if f.rule == "i2c-pins"]


def test_i2c_on_pins_an_avr_has_none_on_is_reported_once_for_the_part() -> None:
    nano, gyro = cat("A1", "arduino-nano"), cat("U1", "gy-521")
    crossed = {"SDA": ("A1.14", "U1.4"), "SCL": ("A1.16", "U1.3")}
    assert _astray([nano, gyro], crossed) == [
        "U1's SDA and SCL go to A5 and A4 of A1. The I2C that Wire uses is on its A4 (SDA) and A5 (SCL), "
        "so Wire does not find it."]
    (one,) = _astray([nano, gyro], {"SDA": ("A1.9", "U1.4"), "SCL": ("A1.14", "U1.3")})
    assert one.startswith("U1's SDA goes to D2 of A1.")
    assert _astray([nano, gyro], {"SDA": ("A1.16", "U1.4"), "SCL": ("A1.14", "U1.3")}) == []


def test_i2c_is_not_judged_where_the_program_chooses_or_nobody_knows() -> None:
    gyro = cat("U1", "gy-521")
    assert _astray([cat("A1", "esp32-devkit-v1"), gyro], {"SDA": ("A1.24", "U1.4"), "SCL": ("A1.22", "U1.3")}) == []
    # Two sensors joined to each other and to no controller yet; and an RC522, whose SDA is SPI's.
    assert _astray([cat("A1", "arduino-nano"), gyro, cat("U2", "gy-521")],
                   {"SDA": ("U2.4", "U1.4"), "SCL": ("U2.3", "U1.3")}) == []
    assert _astray([cat("A1", "arduino-nano"), cat("U3", "rc522-module")], {"SS": ("A1.25", "U3.8")}) == []


def test_two_parts_at_one_i2c_address_are_told_until_one_is_moved() -> None:
    def said(parts: list[SchematicPart], nets: dict[str, tuple[str, ...]]) -> list[tuple[str, tuple[str, ...]]]:
        return [(f.message.split(", ")[-2], f.refs) for f in checked(circuit(parts, nets)) if f.rule == "i2c-same-address"]

    gyro, clock = cat("U1", "gy-521"), cat("U2", "ds3231-rtc")
    bus = {"SDA": ("U1.4", "U2.3"), "SCL": ("U1.3", "U2.4"), "GND": ("U1.2", "U2.1")}
    supply = ("U1.1", "U2.2")
    assert said([gyro, clock], {**bus, "+5V": supply}) == [("0x68", ("U1", "U2"))]
    # AD0 on ground is where it was; on the supply the gyroscope is at 0x69.
    assert said([gyro, clock], {**bus, "+5V": supply, "GND": (*bus["GND"], "U1.7")})
    assert said([gyro, clock], {**bus, "+5V": (*supply, "U1.7")}) == []
    # A program holds AD0, or the two are on wires of their own: nothing to say.
    nano = cat("A1", "arduino-nano")
    assert said([gyro, clock, nano], {**bus, "+5V": supply, "PICK": ("A1.9", "U1.7")}) == []
    assert said([gyro, clock], {"SDA": ("U1.4", "U2.3"), "SCL": ("U1.3", "J1.1"), "CLOCK": ("U2.4", "J1.2")}) == []
