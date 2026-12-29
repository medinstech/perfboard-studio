"""How a value is written where it is shown."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from perfboard_studio.catalog import CATALOG
from perfboard_studio.footprints import get_footprint, offered_footprints
from perfboard_studio.guide import GuideOptions, build_guide
from perfboard_studio.guide_export import guide_to_html, guide_to_json
from perfboard_studio.persist import deserialize_document, serialize_document
from perfboard_studio.simparts import quantity
from perfboard_studio.valueform import ValueKind, shown, value_kind

REPO = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((REPO / "examples").glob("**/*.perf"))


@pytest.mark.parametrize(("kind", "value", "letters"), [
    ("resistor", "4.7k", "4K7"), ("resistor", "4k7", "4K7"), ("resistor", "4700", "4K7"),
    ("resistor", "4,7 kΩ", "4K7"), ("resistor", "4.70k", "4K7"), ("resistor", "10 000", "10K"),
    ("resistor", "0.22", "0R22"), ("resistor", "0", "0R"), ("resistor", "330", "330R"),
    ("resistor", "330R", "330R"), ("resistor", "330 ohm", "330R"), ("resistor", "2.2", "2R2"),
    ("resistor", "1M", "1M"), ("resistor", "4m7", "4M7"), ("resistor", "1.5Meg", "1M5"),
    ("resistor", "10k 1%", "10K 1%"), ("resistor", "10kΩ ±5 %", "10K ±5 %"), ("resistor", "330 1/4W", "330R 1/4W"),
    ("resistor", "47k 1% metal film", "47K 1% metal film"),
    ("capacitor", "2.2nF", "2n2"), ("capacitor", "0.1uF", "100n"), ("capacitor", "104", "100n"),
    ("capacitor", "0,1 µF", "100n"), ("capacitor", "22pF", "22p"), ("capacitor", "1000pF", "1n"),
    ("capacitor", "0.5pF", "0p5"), ("capacitor", "100nF X7R 50V", "100n X7R 50V"),
    ("electrolytic", "4.7uF 50V", "4u7 50V"), ("electrolytic", "2200uF/25V", "2200u/25V"),
    ("electrolytic", "1000uF 25V 105°C", "1000u 25V 105°C"), ("electrolytic", "1mF", "1000u"),
    # What a ceramic is made of, what mains it may stand across, and its volts in thousands.
    ("capacitor", "82pF NP0", "82p NP0"), ("capacitor", "82pF C0G", "82p C0G"), ("capacitor", "2.2nF 1kV", "2n2 1kV"),
    ("capacitor", "4.7nF Y2", "4n7 Y2"), ("capacitor", "4.7nF X1/Y2", "4n7 X1/Y2"),
    ("capacitor", "0.1uF X2 275VAC", "100n X2 275VAC"),
])
def test_a_value_in_the_letter_code(kind: ValueKind, value: str, letters: str) -> None:
    assert shown(value, kind, "letter") == letters
    assert shown(letters, kind, "letter") == letters
    assert shown(value, kind, "as-written") == value


@pytest.mark.parametrize(("kind", "value"), [
    ("resistor", "A100K"), ("resistor", "R_LOAD"), ("resistor", ""), ("resistor", "1k-10k"),
    ("resistor", "10k NTC 3950"), ("resistor", "1k/2k2"), ("resistor", "100nF"),
    ("capacitor", "4k7"), ("capacitor", "C1 104"), ("electrolytic", "470"),  # microfarads, not 47 pF
    # A ceramic's code with its tolerance after it.
    ("capacitor", "104M"), ("capacitor", "104K"), ("capacitor", "223J"), ("capacitor", "104Z 50V"),
    ("capacitor", "104 K"), ("capacitor", "4.7nF Y2 10nF"), ("capacitor", "4.7nF X9"), ("capacitor", "10J"), ("electrolytic", "1F"), ("capacitor", "1N4148"),
    ("other", "NE555"), ("other", "GL5528"), ("other", "330"),
])
def test_what_is_not_plainly_one_value_is_left_as_it_is(kind: ValueKind, value: str) -> None:
    assert shown(value, kind, "letter") == value


def test_every_value_there_is_reads_back_as_itself() -> None:
    for kind, what, scale in (("resistor", "ohms", 1.0), ("capacitor", "farads", 1e-12)):
        for digits in (1.0, 1.1, 1.5, 2.21, 4.7, 4.99, 8.2, 9.76):
            for decade in range(-1, 9):
                text = f"{digits * 10 ** decade:.6g}" + ("" if kind == "resistor" else "pF")
                if "e" in text:
                    continue
                said = shown(text, kind, "letter")  # type: ignore[arg-type]
                assert quantity(said, what) == pytest.approx(digits * 10 ** decade * scale), (text, said)  # type: ignore[arg-type]
                assert "." not in said, text


def test_what_a_value_is_of_is_read_off_the_part() -> None:
    def kind(value: str, footprint_id: str, symbol: str | None = None) -> str:
        return value_kind(value, get_footprint(footprint_id), symbol)  # type: ignore[arg-type]

    assert kind("330", "r-axial-3") == kind("10k", "pot-3") == kind("10k", "wire-3", "potentiometer") == "resistor"
    assert kind("100nF", "r-axial-3") == kind("104", "c-disc-p2") == "capacitor"
    # A capacitor may lie down like a resistor; a megohm is no millifarad.
    assert {kind(value, "r-axial-3") for value in ("1n", "4n7", "100n", "22p", "1u", "4.7 nF")} == {"capacitor"}
    assert {kind(value, "r-axial-3") for value in ("1M", "10M", "2M2", "4m7", "104")} == {"resistor"}
    assert kind("10uF", "c-elec-d5-p2") == "electrolytic"
    assert {kind("100uH", "r-axial-3", "inductor"), kind("10k NTC", "r-axial-3"), kind("NE555", "dip-8"),
            kind("1A", "r-axial-3", "fuse"), kind("330", "screw-terminal-2")} == {"other"}
    assert value_kind("10k", None) == "other"


def test_no_parts_name_is_taken_for_a_value() -> None:
    """Every name the library knows, in every package there is. One that begins as a bare number,
    a 7805 or an 18650, is ohms in a resistor's body and nowhere else."""
    names = {name for part in CATALOG
             for name in (part.id.upper(), part.value, part.placed_value) if name}
    names |= {f"1N{number}" for number in (*range(21, 1000), *range(4000, 6000))} | {"1n4007", "1N4007-T", "1N5817 1A"}
    assert {"1N4148", "BC547", "LM317T", "7805"} <= names
    wrong = {
        (name, footprint.id, said) for footprint in offered_footprints().values() for name in names
        if (said := shown(name, value_kind(name, footprint), "letter")) != name and not name.split()[0].isdecimal()
    }
    assert wrong == set()
    own = {(part.id, said) for part in CATALOG
           if part.category in ("transistor", "mosfet", "regulator", "diode", "led", "ic", "relay", "module")
           and (footprint := get_footprint(part.footprint_id)) is not None
           for name in (part.value, part.placed_value, part.id.upper())
           if (said := shown(name, value_kind(name, footprint, part.symbol), "letter")) != name}
    assert own == set()


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_a_guide_says_every_value_one_way_and_the_document_keeps_its_own(path: Path) -> None:
    loaded = deserialize_document(path.read_text(encoding="utf-8"))
    assert loaded.ok
    doc = loaded.document
    before = serialize_document(doc)
    typed, letters = (build_guide(doc, get_footprint, GuideOptions(value_style=style)) for style in ("as-written", "letter"))
    assert serialize_document(doc) == before
    assert "value_style" not in json.loads(guide_to_json(typed))
    assert guide_to_json(typed) == guide_to_json(build_guide(doc, get_footprint))
    assert json.loads(guide_to_json(letters))["value_style"] == "letter"
    assert sum(line.quantity for line in typed.bom) == sum(line.quantity for line in letters.bom)
    # The bands drawn beside a resistor are read from the value, however it is written.
    assert guide_to_html(typed).count("band") == guide_to_html(letters).count("band")
    assert typed.warnings == letters.warnings and typed.checkpoint_count == letters.checkpoint_count


def test_one_value_typed_two_ways_is_one_line_of_the_parts_list() -> None:
    loaded = deserialize_document((REPO / "examples" / "lm317-supply.perf").read_text(encoding="utf-8"))
    assert loaded.ok
    doc = loaded.document
    disc = [c for c in doc.components if c.footprint_id.startswith("r-axial")]
    assert disc
    twice = dataclasses.replace(doc, components=(
        dataclasses.replace(disc[0], id="a", ref="R91", value="4.7k"),
        dataclasses.replace(disc[0], id="b", ref="R92", value="4k7"),
    ), nets=(), conductors=())
    assert len(build_guide(twice, get_footprint).bom) == 2
    (one,) = build_guide(twice, get_footprint, GuideOptions(value_style="letter")).bom
    assert (one.value, one.quantity) == ("4K7", 2)
