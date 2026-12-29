"""The parts in the drawer against the parts a design needs (src/perfboard_studio/stock.py)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from perfboard_studio.catalog import CATALOG
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import PerfDocument, SchematicPart
from perfboard_studio.persist import parse_document_or_throw, serialize_document
from perfboard_studio.stock import (
    StockItem,
    StockLine,
    StockList,
    StockReport,
    compare_stock,
    read_stock,
    write_stock,
)
from perfboard_studio.system import circuit_parts
from perfboard_studio.ui.engine_text import say
from perfboard_studio.ui.i18n import CATALOGUES, language, set_language

LOOKUP = footprint_lookup()
ROOT = Path(__file__).parent.parent
BOARDS = sorted((ROOT / "examples").rglob("*.perf")) + sorted((ROOT / "tools/diffcheck/golden").glob("*.perf"))


def board(path: Path) -> PerfDocument:
    return parse_document_or_throw(path.read_text(encoding="utf-8"))


def needing(*parts: tuple[str, str], symbol: str | None = None) -> PerfDocument:
    return replace(board(ROOT / "examples/ne555-astable.perf"), components=(), parts=tuple(
        SchematicPart(id=f"p{n}", ref=f"X{n}", value=value, footprint_id=case, symbol=symbol)  # type: ignore[arg-type]
        for n, (value, case) in enumerate(parts, 1)))


def line(want: tuple[str, str], *have: StockItem, symbol: str | None = None) -> StockLine:
    (only,) = compare_stock(needing(want, symbol=symbol), LOOKUP, have).lines
    return only


def adds_up(report: StockReport, items: tuple[StockItem, ...]) -> None:
    for one in report.lines:
        assert one.needed == one.exact + sum(use.quantity for use in one.near) + one.missing
        assert one.missing >= 0
    for index, item in enumerate(items):
        taken = sum(use.quantity for one in report.lines for use in one.uses if use.index == index)
        assert taken + report.left[index] == item.quantity


@pytest.mark.parametrize("path", BOARDS, ids=lambda path: path.stem)
def test_a_designs_own_parts_are_enough_for_it_and_none_is_left(path: Path) -> None:
    doc = board(path)
    before = serialize_document(doc)
    own = tuple(StockItem(part.value, part.footprint_id) for part in reversed(circuit_parts(doc)))
    report = compare_stock(doc, LOOKUP, own)
    assert {one.status for one in report.lines} <= {"enough"}
    assert not any(report.left)
    assert sorted(ref for one in report.lines for ref in one.refs) == sorted(p.ref for p in circuit_parts(doc))
    adds_up(report, own)
    # One of each taken away is one of each missing.
    short = compare_stock(doc, LOOKUP, own[1:])
    assert short.missing + len(short.lines) >= 1
    adds_up(short, own[1:])
    assert serialize_document(doc) == before


def test_every_part_of_the_library_is_itself() -> None:
    for part in CATALOG:
        found = line((part.placed_value, part.footprint_id), StockItem(part.placed_value, part.footprint_id),
                     symbol=part.symbol)
        assert (part.id, found.status) == (part.id, "enough")


@pytest.mark.parametrize(("want", "have"), [
    (("4.7k", "r-axial-3"), StockItem("4k7", "r-axial-4")),
    (("4.7k", "r-axial-3"), StockItem("4700", "1/4W")),
    (("330", "axial-1h-6.3x2.5-v"), StockItem("330R 1%", "r-axial-3")),
    (("0.1uF", "c-disc-p2"), StockItem("104", "c-disc-d5-p1-t2.5")),
    (("100uF", "c-elec-d6.3-p2"), StockItem("100 µF 25V", "c-elec-d5-p1-h11")),
    (("LED", "led-5mm"), StockItem("Yeşil LED", "led-5mm")),
    (("Red LED", "led-5mm"), StockItem("Kırmızı", "LED, 5 mm round")),
    (("LOAD", "screw-terminal-2"), StockItem("Klemens", "screw-terminal-2")),
    (("1N4007", "d-do41"), StockItem("1n4007", "DO-41")),
    (("16MHz", "xtal-hc49"), StockItem("16.000 MHz", "xtal-hc49")),
])
def test_the_same_part_written_another_way_is_the_part(want: tuple[str, str], have: StockItem) -> None:
    found = line(want, have)
    assert found.status == "enough"
    assert found.uses[0].why == ()


@pytest.mark.parametrize(("want", "have", "why"), [
    (("10k", "r-axial-3"), StockItem("10k"), "Its case is not on the list: check that it fits."),
    (("5k", "pot-3"), StockItem("B5K potentiometer"), "Its case is not on the list: check that it fits."),
])
def test_a_part_whose_case_is_not_said_is_counted_and_said_so(want: tuple[str, str], have: StockItem, why: str) -> None:
    found = line(want, have)
    assert found.status == "enough"
    assert found.uses[0].why == (why,)


@pytest.mark.parametrize(("want", "have", "why"), [
    (("10k", "r-axial-3"), StockItem("9.6k", "r-axial-3"), "9.6k instead of 10k: 4% lower."),
    (("100nF", "c-disc-p2"), StockItem("120nF", "c-disc-p2"), "120nF instead of 100nF: 20% higher."),
    (("100nF", "c-disc-p2"), StockItem("100nF", "c-film-p3"),
     "It is in another case: its legs may not reach the same holes."),
    (("100uF 25V", "c-elec-d6.3-p2"), StockItem("100uF", "c-elec-d6.3-p2"), "Check that it is rated for 25 V."),
    (("10R 2W", "r-axial-3"), StockItem("10R", "r-axial-3"), "Check that it is rated for 2W."),
    (("1uF", "c-film-p3"), StockItem("1uF"), "Check that it has no plus and minus side."),
    (("Blue LED", "led-5mm"), StockItem("LED", "led-5mm"),
     "Its colour is not on the list: check it against Blue LED."),
    (("BC547", "to92"), StockItem("BC547B", "TO-92"), "BC547B is another version of BC547: compare their datasheets."),
    (("L7805", "to220"), StockItem("7805", "to220"), "7805 is another version of L7805: compare their datasheets."),
])
def test_what_does_in_its_place_says_why_it_is_not_the_part(want: tuple[str, str], have: StockItem, why: str) -> None:
    found = line(want, have)
    assert found.status == "with-substitutes"
    assert found.uses[0].why[0] == why


@pytest.mark.parametrize(("want", "have"), [
    (("10k", "r-axial-3"), StockItem("9.4k", "r-axial-3")),
    (("10k", "r-axial-3"), StockItem("10k NTC")),
    (("10k", "r-axial-3"), StockItem("10k", "pot-3")),
    (("10k", "pot-3"), StockItem("10k")),
    (("10k", "r-axial-3"), StockItem("10nF")),
    (("33pF", "c-disc-p2"), StockItem("330")),  # a resistor, on a list of values
    (("100uF 25V", "c-elec-d6.3-p2"), StockItem("100uF 16V", "c-elec-d6.3-p2")),
    (("10R 2W", "r-axial-3"), StockItem("10R", "1/4W")),
    (("1uF", "c-film-p3"), StockItem("1uF", "c-elec-d5-p2")),  # it has a plus and a minus
    (("LED", "led-5mm"), StockItem("IR LED", "led-5mm")),
    (("Red LED", "led-5mm"), StockItem("Green LED", "led-5mm")),
    (("1N4148", "d-do35"), StockItem("1N4007", "d-do41")),
    (("L7805", "to220"), StockItem("L7809", "to220")),
    (("BC547", "to92"), StockItem("BC557", "to92")),
    (("LM35", "to92"), StockItem("LM358", "dip-8")),
    (("LOAD", "screw-terminal-2"), StockItem("LOAD", "screw-terminal-3")),
    (("LOAD", "screw-terminal-2"), StockItem("LOAD")),
])
def test_a_part_that_does_not_do_is_missing(want: tuple[str, str], have: StockItem) -> None:
    assert line(want, have).status == "none"


def test_a_chip_does_not_do_for_the_little_board_that_carries_one() -> None:
    chip, module = (next(p for p in CATALOG if p.id == id_) for id_ in ("max485", "max485-module"))
    for want, have in ((chip, module), (module, chip)):
        found = line((want.placed_value, want.footprint_id), StockItem(have.placed_value, have.footprint_id))
        assert found.status == "none"


def test_one_part_is_not_counted_twice_and_the_parts_themselves_go_first() -> None:
    doc = needing(("10k", "r-axial-3"), ("10k", "r-axial-4"), ("9.8k", "r-axial-3"))
    items = (StockItem("10k", "r-axial-3", 2),)
    report = compare_stock(doc, LOOKUP, items)
    assert [(one.refs, one.exact, one.missing) for one in report.lines] == [(("X1", "X2"), 2, 0), (("X3",), 0, 1)]
    items = (StockItem("10k", "", 1), StockItem("9.8k", "r-axial-3", 9), StockItem("10k", "r-axial-3", 1))
    report = compare_stock(doc, LOOKUP, items)
    assert [[(use.index, use.quantity) for use in one.uses] for one in report.lines] == [[(2, 1), (0, 1)], [(1, 1)]]
    assert report.left == (0, 8, 0)
    assert [item.quantity for item in report.after_building(items)] == [0, 8, 0]
    adds_up(report, items)


def test_every_board_of_a_system_and_the_parts_not_placed_yet_draw_on_one_drawer() -> None:
    doc = board(ROOT / "examples/ne555-astable.perf")
    waiting = SchematicPart(id="p9", ref="R9", value="10k", footprint_id="r-axial-3")
    report = compare_stock(replace(doc, parts=(*doc.parts, waiting)), LOOKUP, (StockItem("10k", "r-axial-3", 1),))
    tens = next(one for one in report.lines if "R9" in one.refs)
    assert (tens.refs, tens.missing, tens.status) == (("R1", "R9"), 1, "short")


# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "value,case,quantity,note\n10k,r-axial-3,25,\n\"BC547, matched\",to92,4,top drawer\n",
    "\ufeffDeğer;Kılıf;Adet;Not\r\n10k;r-axial-3;25 adet;\r\n\r\nBC547, matched;to92;4,0;top drawer\r\n",
    "sep=;\nADET;KILIF;DEĞER;NOT\n25;r-axial-3;10k;\n4;to92;BC547, matched;top drawer\n",
    "值\t封装\t数量\t备注\n10k\tr-axial-3\t25\t\nBC547, matched\tto92\t4\ttop drawer",
    json.dumps([{"value": "10k", "case": "r-axial-3", "quantity": 25},
                {"value": "BC547, matched", "case": "to92", "quantity": 4.0, "note": "top drawer"}]),
    json.dumps({"parts": [{"değer": "10k", "kılıf": "r-axial-3", "adet": "25"},
                          {"value": "BC547, matched", "package": "to92", "qty": "4", "note": "top drawer"}]}),
])
def test_a_list_is_read_however_it_was_saved(text: str) -> None:
    items = (StockItem("10k", "r-axial-3", 25), StockItem("BC547, matched", "to92", 4, "top drawer"))
    assert read_stock(text) == read_stock(write_stock(items)) == read_stock(write_stock(items, as_json=True))
    assert read_stock(text).items == items
    assert read_stock(text).problems == ()


PASTED = (StockItem("4,7k", "DIP-8", 10), StockItem("NE555", "DIP-8", 3))


@pytest.mark.parametrize("text", [
    "Adet\tDeğer\tKılıf\r\n10\t4,7k\tDIP-8\r\n3\tNE555\tDIP-8\r\n",
    "Stok listem, Aralık\t\t\n\t\t\nMİKTAR (ad.)\tMalzeme:\tKılıfı\n10\t4,7k\tDIP-8\n3 adet\tNE555\tDIP-8\n",
    # Two columns could be the value, and "Değer" is the surer of them.
    "Parça\tDeğer\tKılıf\tStok\nDirenç\t4,7k\tDIP-8\t10\nEntegre\tNE555\tDIP-8\tx3\n",
    "Sıra;Parça Adı;Mevcut;Paket;Raf\n1;4,7k;10;DIP-8;A3\n2;NE555;3;DIP-8;B1\n",
    # Only the cells, without the row of headings.
    "10\t4,7k\tDIP-8\n3\tNE555\tDIP-8\n",
    "4,7k\tDIP-8\t10 adet\nNE555\tDIP-8\t3 adet\n",
])
def test_cells_pasted_out_of_a_turkish_spreadsheet_are_a_list(text: str) -> None:
    assert read_stock(text) == StockList(PASTED)


def test_a_comma_nobody_quoted_is_not_read_as_another_part() -> None:
    """ "10,4,7k" came in as ten parts called "4", and nothing was said."""
    read = read_stock('Adet,Değer\n10,4,7k\n3,"2,2k"\n5,1k,,\n')
    assert read.items == (StockItem("2,2k", "", 3), StockItem("1k", "", 5))
    assert len(read.problems) == 1 and read.problems[0].startswith("Row 2 ")


@pytest.mark.parametrize("text", ["330\t10\n470\t5\n", "10k\nNE555\n", "10,4,7k\n5,2,2k\n", "Direnç\tBeş\n4,7k\t10\n"])
def test_a_list_that_could_be_read_two_ways_asks_for_its_headings(text: str) -> None:
    read = read_stock(text)
    assert read.items == () and "has to name the columns" in read.problems[0]


@pytest.mark.parametrize("row", ["104\t5\tdisk\t", "104\t5\t\tseramik", "104 seramik\t5", "seramik 100nF\t5\t\t"])
def test_a_capacitors_printed_code_is_read_beside_a_word_for_one(row: str) -> None:
    """ "104" with "seramik" beside it was no 100 nF, and did for a 100 ohm resistor."""
    (item,) = read_stock(f"Değer\tAdet\tKılıf\tNot\n{row}\n").items
    assert line(("100nF", "c-disc-p2"), item).status == "enough"
    assert line(("100", "r-axial-3"), item).status == "none"


def test_a_word_for_a_capacitor_is_no_word_for_every_capacitor() -> None:
    assert line(("100", "r-axial-3"), StockItem("100", note="seramik direnç 5W")).status == "enough"
    assert line(("100nF", "c-disc-p2"), StockItem("100nF elektrolitik")).status == "none"
    assert line(("10uF", "c-elec-d5-p2"), StockItem("10uF elektrolitik")).status == "enough"


CHECK = "Its case is not on the list: check that it fits."
OTHER = "It is in another case: its legs may not reach the same holes."


@pytest.mark.parametrize(("want", "value", "case", "why"), [
    (("Red LED", "led-5mm"), "5 mm kırmızı LED", "", ()),
    (("Red LED", "led-5mm"), "kırmızı", "5mm", ()),
    (("Red LED", "led-3mm"), "red", "3 mm LED", ()),
    (("LED", "led-3mm"), "3 mm LED", "", ()),
    (("Red LED", "led-5mm"), "kırmızı", "LED", (CHECK,)),
    (("Red LED", "led-5mm"), "3 mm kırmızı LED", "", (OTHER,)),
    (("Red LED", "led-5mm"), "5 mm LED", "", ("Its colour is not on the list: check it against Red LED.",)),
    (("100nF", "c-disc-p2"), "100nF seramik", "", (CHECK,)),
    (("100nF", "c-disc-p2"), "100nF", "ceramic", (CHECK,)),
    (("100nF", "c-disc-p2"), "100nF", "polyester", (OTHER,)),
    (("1uF", "c-film-p3"), "1uF", "film", (CHECK,)),  # and so no plus side to look for
    (("10uF", "c-elec-d5-p2"), "10uF", "elektrolitik", (CHECK,)),
    (("10uF", "c-elec-d5-p2"), "10uF electrolytic 5 mm", "", ()),
    (("10k", "r-axial-3"), "10k", "metal film", (CHECK,)),
    (("NE555", "dip-8"), "NE555", "entegre", (CHECK,)),
])
def test_the_sort_and_the_size_of_a_part_are_read_out_of_words(
    want: tuple[str, str], value: str, case: str, why: tuple[str, ...]
) -> None:
    """They fell to a line that said no case is called that, and a 3 mm LED did for a 5 mm one."""
    read = read_stock(f"value\tcase\tquantity\n{value}\t{case}\t5\n")
    assert read.problems == ()
    (use,) = line(want, read.items[0]).uses
    assert use.why == why


def test_an_electrolytic_in_words_is_no_ceramic_and_a_word_that_is_no_case_is_still_said() -> None:
    assert line(("100nF", "c-disc-p2"), StockItem("100nF", "electrolytic")).status == "none"
    assert len(read_stock("value,case,quantity\n10k,somewhere,2\nRGB LED,drawer 5,1\n").problems) == 2


def test_a_value_is_not_a_number_of_parts() -> None:
    read = read_stock("value,quantity\n1k,10k\n2k,100 nF\n3k,5V\n4k,25 pcs\n5k,25 Stück\n6k,25个\n")
    assert [item.value for item in read.items] == ["4k", "5k", "6k"]


def test_a_note_of_two_lines_survives_the_file() -> None:
    items = (StockItem('1" standoff; brass', "", 1000, "first\nsecond, \"third\""), StockItem("", "hdr-1x4", 0))
    for as_json in (False, True):
        assert read_stock(write_stock(items, as_json=as_json)).items == items


@pytest.fixture(params=sorted(CATALOGUES))
def translated(request: pytest.FixtureRequest) -> Iterator[str]:
    before = language()
    set_language(request.param)
    yield request.param
    set_language(before)


def test_what_cannot_be_read_is_named_by_its_row(translated: str) -> None:
    read = read_stock("value,case,quantity\n10k,,x\n,,4\n1k,,\n47k,somewhere,2\n22k,1/4W,-3\n1M,1/4W,2\n")
    assert [item.value for item in read.items] == ["47k", "1M"]
    assert [problem.split(":")[0].split(" ")[1] for problem in read.problems] == ["2", "3", "4", "5", "6"]
    said = [*read.problems, *read_stock("330,25\n").problems, *read_stock("[{").problems,
            *read_stock("value,quantity\n1k," + "9" * 140_000).problems, *read_stock("value,quantity\n4,7k,2\n").problems]
    assert len(said) == 9
    assert [line for line in said if say(line) == line] == []


def test_every_reason_is_said_in_the_windows_language(translated: str) -> None:
    pairs = [
        (("10k", "r-axial-3"), StockItem("9.6k", "r-axial-3")), (("10k", "r-axial-3"), StockItem("10.4k")),
        (("100nF", "c-disc-p2"), StockItem("100nF", "c-film-p3")), (("1uF 50V", "c-film-p3"), StockItem("1uF")),
        (("Blue LED", "led-5mm"), StockItem("LED", "led-5mm")), (("BC547", "to92"), StockItem("BC547B", "to92"))]
    whys = {why for want, have in pairs for use in line(want, have).uses for why in use.why}
    assert len(whys) == 8
    assert [why for why in whys if say(why) == why] == []


@pytest.mark.parametrize("text", [
    "", "\n\n", "[]", "{}", "[1, null, [], {}]", "null", '{"value": 3}', "sep=;", "sep=", "\x00", "value,quantity",
    'value,quantity\n"10k,3', "value,value,quantity\n1,2,3,4,5\n", "value;quantity\n10k;" + "9" * 5000,
    '[{"value": true, "quantity": NaN}, {"value": "1k", "quantity": 1e400}]', "[" * 100_000,
], ids=lambda text: repr(text[:20]))
def test_no_text_raises(text: str) -> None:
    read = read_stock(text)
    assert all(item.quantity >= 0 for item in read.items)
    compare_stock(board(BOARDS[0]), LOOKUP, read.items)
