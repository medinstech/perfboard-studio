"""The parts somebody has in the drawer, against the parts a design needs.

The drawer is the builder's and not a board's, so nothing of it goes into a document: the caller
keeps the list, reads and writes its file, and hands the text over here. ``read_stock`` takes a
spreadsheet's CSV or JSON and says what it could not read; ``compare_stock`` says of every part
which rows of the list it comes from, what would do in its place, and how many are missing.

What decides whether one part does for another is the part and not its drawing. Two resistors on a
three and a four hole span are one resistor, its legs bent in two places; "LOAD" on a terminal is
what the terminal is for and not something to buy. Where the list does not say enough -- a case, a
voltage, an LED's colour -- the part is counted and what to check is said.

What is left out on purpose: another transistor or chip in the place of the one drawn, whose pins
may come in another order.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cache
from typing import Literal

from .catalog import CABLED, CATALOG, NOT_A_THING, catalog_part_of, catalog_part_placed_as
from .connectivity import FootprintLookup
from .footprints import get_footprint, offered_footprints
from .ledcolour import LedColour, led_colour
from .model import BodyArchetype, ComponentInstance, Footprint, PerfDocument, SchematicPart
from .phrasebook import GUIDE_LANGUAGES, phrasebook
from .simparts import quantity, volts_in
from .system import circuit_parts

#: How far off a resistor may be, and a capacitor: a circuit that minds more than this says so.
TOLERANCE = 0.05
CAPACITOR_TOLERANCE = 0.20

CHECK_CASE = "Its case is not on the list: check that it fits."
OTHER_CASE = "It is in another case: its legs may not reach the same holes."


@dataclass(frozen=True, slots=True)
class StockItem:
    """One row of the drawer. ``case`` is as it was typed: a footprint's id, or its name in any of
    the app's languages; empty where nobody wrote one."""

    value: str
    case: str = ""
    quantity: int = 1
    note: str = ""


@dataclass(frozen=True, slots=True)
class StockList:
    items: tuple[StockItem, ...]
    #: What could not be read, in English sentences the window translates.
    problems: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StockUse:
    """``quantity`` parts out of row ``index`` of the list."""

    index: int
    item: StockItem
    quantity: int
    #: Whether it is the part itself, and not one that does in its place.
    exact: bool
    #: What to know before it goes in, in English sentences.
    why: tuple[str, ...] = ()


type StockStatus = Literal["enough", "with-substitutes", "short", "none"]


@dataclass(frozen=True, slots=True)
class StockLine:
    """One kind of part the design needs. ``needed`` is what ``uses`` add up to and ``missing``."""

    refs: tuple[str, ...]
    #: Empty where the value is only a label, as on a terminal: the package is the part.
    value: str
    footprint_id: str
    uses: tuple[StockUse, ...] = ()

    @property
    def needed(self) -> int:
        return len(self.refs)

    @property
    def exact(self) -> int:
        return sum(use.quantity for use in self.uses if use.exact)

    @property
    def near(self) -> tuple[StockUse, ...]:
        return tuple(use for use in self.uses if not use.exact)

    @property
    def missing(self) -> int:
        return self.needed - sum(use.quantity for use in self.uses)

    @property
    def status(self) -> StockStatus:
        if self.missing:
            return "short" if self.uses else "none"
        return "with-substitutes" if self.near else "enough"


@dataclass(frozen=True, slots=True)
class StockReport:
    lines: tuple[StockLine, ...]
    #: How many of each row are left once the design is built, in the order of the list.
    left: tuple[int, ...]

    @property
    def missing(self) -> int:
        return sum(line.missing for line in self.lines)

    def after_building(self, items: Sequence[StockItem]) -> tuple[StockItem, ...]:
        """The list this report was made from, with the parts of this design taken out."""
        return tuple(replace(item, quantity=left) for item, left in zip(items, self.left, strict=True))


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

type _Column = Literal["value", "case", "quantity", "note"]

#: What a column may be called, folded, the surest name first: where "Parça" says "Direnç" and
#: "Değer" says "4,7k", the value is the second. The bill of materials' own headings are among them in every
#: language, so an exported one with the quantities put right is a list too.
_NAMES: tuple[tuple[_Column, str], ...] = (
    ("value", "value|deger|值|数值|part number|part no|parca no|parca numarasi|型号|part|part name|component|item|name|"
     "parca|parca adi|malzeme|malzeme adi|komponent|bilesen|eleman|urun|urun adi|ad|adi|零件|名称"),
    ("case", "case|package|footprint|kilif|kilifi|paket|封装"),
    ("quantity", "quantity|qty|count|pieces|pcs|stock|in stock|on hand|adet|adedi|miktar|miktari|sayi|stok|stok adedi|"
     "stok miktari|elde|eldeki|mevcut|数量"),
    ("note", "note|notes|comment|not|notlar|aciklama|备注|说明"),
)
_HEADINGS: dict[str, _Column] = {name: column for column, names in _NAMES for name in names.split("|")}
#: Which of two columns of one kind is read, the lower first.
_SURER: dict[str, int] = {name: rank for rank, name in enumerate(_HEADINGS)}
#: How far down a sheet its headings are looked for, under a title and a date.
_HEADING_ROWS = 10
_COLUMNS: tuple[_Column, ...] = ("value", "case", "quantity", "note")
_FOLD = str.maketrans("ıİğĞüÜşŞöÖçÇ×", "iigguussoocc" + "x")


def _folded(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_FOLD).lower()).strip()


#: What makes a number a value and not a number of parts: "10k", "100 nF", "5 V".
_A_UNIT = re.compile(r"[pnuµμmkg]?(?:ohms?|[ωΩrfhvwa]|hz)?", re.IGNORECASE)


def _count(text: str) -> int | None:
    """"25", "25.0", "1,000", "25 pcs" and "x25"."""
    match = re.fullmatch(r"(?:[x×]\s*)?(\d{1,3}(?:[ .,]\d{3})+|\d+)(?:[.,]0+)?(?:\s*([^\W\d]+)\.?)?", text.strip(), re.IGNORECASE)
    if match and match[2] and _A_UNIT.fullmatch(match[2]):
        return None
    # A drawer does not hold what a longer number says; it is a part number in the wrong column.
    return int(re.sub(r"\D", "", match[1])) if match and len(match[1]) <= 9 else None


def read_stock(text: str) -> StockList:
    """The list in ``text``: a CSV with a row of headings, parted by commas, semicolons or tabs --
    cells copied out of a spreadsheet are the last -- or JSON as ``write_stock`` writes it. Never raises: a row it cannot read is left out and named."""
    text = text.removeprefix("\ufeff")
    if not text.strip():
        return StockList(())
    return _read_json(text) if text.lstrip()[0] in "[{" else _read_csv(text)


def _read_json(text: str) -> StockList:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return StockList((), ("The list is not readable JSON.",))
    if isinstance(data, dict):
        data = next((value for value in data.values() if isinstance(value, list)), None)
    if not isinstance(data, list):
        return StockList((), ("The list is not readable JSON.",))
    rows: list[tuple[int, dict[_Column, str]]] = []
    for number, entry in enumerate(data, 1):
        fields: dict[_Column, str] = {}
        for key, value in entry.items() if isinstance(entry, dict) else ():
            column = _HEADINGS.get(_folded(key))
            if column is not None and isinstance(value, str | int | float) and not isinstance(value, bool):
                fields[column] = str(value)
        rows.append((number, fields))
    return _items(rows)


def _heading(cell: str) -> str:
    """A heading as ``_HEADINGS`` has it: "Değer (ohm)" and "Adet:" are "deger" and "adet"."""
    return _folded(re.sub(r"\(.*?\)|\[.*?\]|[:*.]", " ", cell))


def _columns(cells: Sequence[str]) -> list[_Column | None] | None:
    """What each cell of a row of headings is over, or None where it is not one."""
    names = [_heading(cell) for cell in cells]
    found: list[_Column | None] = [None] * len(names)
    for column in _COLUMNS:
        over = [index for index, name in enumerate(names) if _HEADINGS.get(name) == column]
        if over:
            found[min(over, key=lambda index: _SURER[names[index]])] = column
    return found if "value" in found and "quantity" in found else None


def _guessed(rows: Sequence[Sequence[str]]) -> list[_Column | None] | None:
    """The columns of cells copied without their headings: the one that is a number of parts in
    every row, then the others as they come. None where two could be it, as "330" and "10"."""
    width = max((len(cells) for cells in rows), default=0)
    counts = [
        index for index in range(width)
        if all(index < len(cells) and _count(cells[index]) is not None for cells in rows)
    ]
    if width < 2 or len(counts) != 1:
        return None
    others: list[_Column | None] = ["value", "case", "note"]
    found = [*others, *[None] * width][: width - 1]
    found.insert(counts[0], "quantity")
    return found


def _read_csv(text: str) -> StockList:
    told = re.match(r"\s*sep=(.)[ \t]*\r?\n", text, re.IGNORECASE)  # what Excel puts first in a file of its own
    skipped = told[0].count("\n") if told else 0
    text = text[told.end():] if told else text
    # Tabs first: nothing else in a list has one, while a comma may stand in any cell.
    parted = [(separator, *_cells(text, separator)) for separator in ([told[1]] if told else "\t;,")]
    for separator, rows, broken in parted:
        for at, (_number, cells) in enumerate(rows[:_HEADING_ROWS]):
            columns = _columns(cells)
            if columns is not None:
                return _listed(rows[at + 1:], columns, separator, broken, skipped)
    for separator, rows, broken in parted:
        columns = _guessed([cells for _number, cells in rows])
        if columns is not None:
            return _listed(rows, columns, separator, broken, skipped)
    return StockList((), ("The first row has to name the columns: value, case, quantity, note.",))


def _cells(text: str, separator: str) -> tuple[list[tuple[int, list[str]]], int | None]:
    """The rows with something in them, each with its number, and the row that could not be read."""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=separator)
    rows: list[tuple[int, list[str]]] = []
    try:
        for cells in reader:
            if any(cell.strip() for cell in cells):
                rows.append((reader.line_num, cells))
    except csv.Error:
        return rows, reader.line_num
    return rows, None


def _listed(
    rows: Sequence[tuple[int, list[str]]], columns: Sequence[_Column | None], separator: str,
    broken: int | None, skipped: int,
) -> StockList:
    read: list[tuple[int, dict[_Column, str]]] = []
    problems: list[str] = []
    for number, cells in rows:
        if separator == "," and any(cell.strip() for cell in cells[len(columns):]):
            # "10,4,7k" is ten parts called "4" to a reader that takes the cells as they come.
            problems.append(
                f"Row {number + skipped} has more cells than the row of headings, and was left out: a value "
                f'with a comma in it goes in quotes, as "4,7k".')
            continue
        read.append((number + skipped, {
            column: cell for column, cell in zip(columns, cells, strict=False) if column is not None}))
    found = _items(read)
    if broken is not None:
        problems.append(f"Row {broken + skipped} is not readable, and the list was read up to it.")
    return StockList(found.items, (*found.problems, *problems))


def _items(rows: list[tuple[int, dict[_Column, str]]]) -> StockList:
    items: list[StockItem] = []
    problems: list[str] = []
    for number, fields in rows:
        value, case, count, note = (fields.get(column, "").strip() for column in _COLUMNS)
        if not value and not case:
            problems.append(f"Row {number} names no part, and was left out.")
            continue
        quantity_ = _count(count)
        if quantity_ is None:
            problems.append(
                f'Row {number}: "{count}" is not a number of parts, and the row was left out.' if count
                else f"Row {number} says no number of parts, and was left out.")
            continue
        item = StockItem(value, case, quantity_, note)
        if case and not _says_a_case(value, case):
            problems.append(
                f'Row {number}: no case is called "{case}". The part is counted, but check that it fits.')
        items.append(item)
    return StockList(tuple(items), tuple(problems))


def write_stock(items: Sequence[StockItem], *, as_json: bool = False) -> str:
    """The list as text ``read_stock`` reads back."""
    if as_json:
        rows = [{column: getattr(item, column) for column in _COLUMNS} for item in items]
        return json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(_COLUMNS)
    writer.writerows([item.value, item.case, item.quantity, item.note] for item in items)
    return out.getvalue()


@cache
def _cases() -> dict[str, str]:
    """Every name a package goes by, folded, to its id. A name two packages share is the first's."""
    ids = [*offered_footprints(), *dict.fromkeys(part.footprint_id for part in CATALOG)]
    named = [(id_, footprint) for id_ in ids if (footprint := get_footprint(id_)) is not None]
    found: dict[str, str] = {}
    for id_, _footprint in named:
        found.setdefault(_folded(id_), id_)
    for language in GUIDE_LANGUAGES:
        say = phrasebook(language)
        for id_, footprint in named:
            found.setdefault(_folded(say.footprint(footprint.name)), id_)
    # "DO-41" for d-do41, "DIP8" and "TO 92": how a package is written on a bag.
    for id_, _footprint in named:
        found.setdefault(_bare(id_), id_)
        found.setdefault(_bare(id_.removeprefix("d-")), id_)
    return found


def _bare(text: str) -> str:
    return re.sub(r"[\W_]+", "", _folded(text))


def _case(text: str) -> Footprint | None:
    if not text.strip():
        return None
    known = _cases()
    id_ = known.get(_folded(text)) or known.get(_bare(text)) or text.strip().lower()
    return get_footprint(id_)


def _described_case(value: str, case: str) -> Footprint | None:
    """The package a row describes and does not name, with its size: "5 mm LED", "elektrolitik
    6,3 mm", whichever of the two columns says it. None where it says no size, or none there is."""
    said = f"{value} {case}"
    size = _MM.search(said)
    if size is None or _MANY_COLOURS.search(said):
        return None
    mm = float(size[1].replace(",", "."))
    if _A_LED.search(said) or led_colour(said):
        return get_footprint(f"led-{mm:g}mm")
    if _POLARISED.search(said):
        return next((
            footprint for id_ in offered_footprints() if (footprint := get_footprint(id_)) is not None
            and footprint.body.archetype == "radial-electrolytic" and footprint.body.dims["diameter"] == mm), None)
    return None


def _made_of(said: str) -> BodyArchetype | None:
    """What sort of capacitor a row says it is, in words."""
    return next((archetype for words, archetype in _MADE_OF if words.search(said)), None)


def _says_a_case(value: str, case: str) -> bool:
    """Whether what stands under "case" is understood, as a package or as a sort of part."""
    return bool(
        _case(case) or _described_case(value, case) or _rating(case, _WATTS) or volts_in(case) is not None
        or _made_of(case) or _A_LED.search(case) or _A_SORT_OF_PART.search(case))


# ---------------------------------------------------------------------------
# What a part is
# ---------------------------------------------------------------------------

type _Kind = Literal[
    "resistor", "potentiometer", "capacitor", "inductor", "crystal", "battery", "led", "label", "name"]

_AXIAL: frozenset[BodyArchetype] = frozenset({"axial-cylinder", "axial-upright"})
_UNPOLARISED: frozenset[BodyArchetype] = frozenset({"disc-ceramic", "box-film"})
_CAPACITORS: frozenset[BodyArchetype] = _UNPOLARISED | {"radial-electrolytic"}
#: Where the value says what the part is for ("LOAD", "RESET") and the package is all there is to it.
_LABELLED: frozenset[BodyArchetype] = frozenset({
    "pin-header", "pin-header-ra", "pin-socket", "pin-socket-ra", "box-header", "wire-to-board",
    "screw-terminal", "screw-terminal-vertical", "tactile-switch"})
#: A value that reads as a resistance on something that is not a plain resistor.
_NOT_A_RESISTOR = re.compile(r"pot|trim|ntc|ptc|ldr|thermist|termist|varist|array|network|dizi|电位|热敏|排阻", re.IGNORECASE)
_A_POT = re.compile(r"pot|trim|电位", re.IGNORECASE)
#: Words that make "104" a capacitor's printed code and not 104 ohms, but beside "direnç": there is
#: a ceramic resistor.
_A_CAPACITOR = re.compile(
    r"[^\W\d]*(?:kapas|kondan|capac|seram|ceram|\bdis[ck]\b|mylar|polyester|mlcc|ele[kc]trol|tantal|电容|瓷片)[^\W\d]*",
    re.IGNORECASE)
_POLARISED = re.compile(r"ele[kc]trol|tantal|电解|钽", re.IGNORECASE)
_A_LED = re.compile(r"(?<![^\W\d_])led(?![^\W\d_])|发光二极管", re.IGNORECASE)
#: An LED of more than one colour: how many legs it has is not in its size.
_MANY_COLOURS = re.compile(r"rgb|bicolou?r|iki renk|çift renk|双色|三色", re.IGNORECASE)
_MM = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(?:mm\b|毫米)", re.IGNORECASE)
#: What a capacitor is made of, which is most of what its case is.
_MADE_OF: tuple[tuple[re.Pattern[str], BodyArchetype], ...] = (
    (_POLARISED, "radial-electrolytic"),
    (re.compile(r"seram|ceram|\bdis[ck]\b|mlcc|瓷", re.IGNORECASE), "disc-ceramic"),
    (re.compile(r"film|mylar|polyester|\bmk[tps]\b|薄膜|涤纶", re.IGNORECASE), "box-film"),
)
#: What a person puts under "case" that says what the part is and not which package it is in: no
#: case the list got wrong.
_A_SORT_OF_PART = re.compile(
    r"diren|resist|电阻|kapas|kondan|capac|电容|film|axial|eksenel|radial|radyal|diyot|diode|二极管|zener|"
    r"transist|三极管|晶体管|mosfet|entegre|\bic\b|chip|yonga|集成|芯片|\bdip\b|kristal|crystal|晶振|"
    r"tht\b|through[ -]hole|delikten", re.IGNORECASE)
_A_RESISTOR = re.compile(r"diren|resist|电阻", re.IGNORECASE)
_WATTS = re.compile(r"(?<![\w.,/])(?:(\d+)/(\d+)|(\d+(?:[.,]\d+)?))\s*W(?![A-Z])", re.IGNORECASE)
_HERTZ = re.compile(r"(\d+(?:[.,]\d+)?)\s*([kM]?)Hz", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class _Wanted:
    kind: _Kind
    value: str
    footprint: Footprint | None
    footprint_id: str
    number: float | None = None
    colour: LedColour | None = None


def _rating(text: str, pattern: re.Pattern[str]) -> tuple[float, str] | None:
    match = pattern.search(text)
    if match is None:
        return None
    over, under, plain = match.groups()
    if under is not None and not int(under):
        return None
    return (int(over) / int(under) if over else float(plain.replace(",", "."))), match[0]


def _hertz(text: str) -> float | None:
    match = _HERTZ.search(text)
    return float(match[1].replace(",", ".")) * {"": 1.0, "k": 1e3, "m": 1e6}[match[2].lower()] if match else None


def _ohms(text: str, pot: bool) -> float | None:
    """A resistance, wherever in ``text`` it stands: "10k", "Trimpot 10k", "B10K"."""
    for word in (text, *text.split()):
        number = quantity(re.sub(r"^[ABC](?=\d)", "", word) if pot else word, "ohms")
        if number is not None:
            return number
    return None


def _farads(text: str, a_capacitor: bool) -> float | None:
    """A capacitance. "1N4148" is not 1.4 nanofarads, and "330" is a ceramic's printed code only on
    what is known to be a capacitor: on a list of values it is a resistor."""
    if re.match(r"\d+[A-Z]\d{3}", text.strip(), re.IGNORECASE) or (not a_capacitor and text.strip().isdecimal()):
        return None
    return quantity(text, "farads")


def _wanted(part: ComponentInstance | SchematicPart, lookup: FootprintLookup) -> _Wanted:
    footprint = lookup(part.footprint_id)
    value = part.value.strip()

    def it_is(kind: _Kind, number: float | None = None, colour: LedColour | None = None) -> _Wanted:
        return _Wanted(kind, "" if kind == "label" else value, footprint, part.footprint_id, number, colour)

    if footprint is None:
        return it_is("name")
    archetype, symbol = footprint.body.archetype, part.symbol
    if not value:
        return it_is("label")
    if symbol == "battery" and (volts := volts_in(value)) is not None:
        return it_is("battery", volts)
    if archetype in _LABELLED and symbol is None:
        known = catalog_part_placed_as(part)
        cabled = known is not None and CABLED in known.summary and known.id not in NOT_A_THING
        return it_is("name" if cabled else "label")
    if archetype == "potentiometer" or symbol == "potentiometer":
        number = _ohms(value, pot=True)
        return it_is("name") if number is None else it_is("potentiometer", number)
    if archetype == "led-round" or symbol == "led":
        colour = led_colour(value)
        return it_is("led", colour=colour) if colour or _bare(value) == "led" else it_is("name")
    if archetype == "crystal-hc49" and (hertz := _hertz(value)) is not None:
        return it_is("crystal", hertz)
    if archetype in _CAPACITORS and (farads := _farads(value, a_capacitor=True)) is not None:
        return it_is("capacitor", farads)
    if archetype in _AXIAL and symbol in (None, "inductor"):
        if symbol is None and (farads := _farads(value, a_capacitor=False)) is not None:
            return it_is("capacitor", farads)
        if (henries := quantity(value, "henries")) is not None and ("h" in value.lower() or symbol):
            return it_is("inductor", henries)
        if symbol is None and not _NOT_A_RESISTOR.search(value) and (ohms := quantity(value, "ohms")) is not None:
            return it_is("resistor", ohms)
    return it_is("name")


def _sizes(footprint: Footprint) -> tuple[BodyArchetype, tuple[float, ...]] | None:
    """What is left of a package once its legs may be bent: the body. None where they may not."""
    dims, archetype = footprint.body.dims, footprint.body.archetype
    if archetype in _AXIAL:
        return "axial-cylinder", (dims.get("length", 0.0), dims.get("diameter", 0.0))
    if archetype in ("radial-electrolytic", "disc-ceramic"):
        return archetype, (dims.get("diameter", 0.0),)
    return None


def _same_case(have: Footprint, want: Footprint) -> bool:
    if have.id == want.id or have.name == want.name:
        return True
    a, b = _sizes(have), _sizes(want)
    if a is None or b is None or a[0] != b[0]:
        return False
    return all(mine <= yours + 1.0 for mine, yours in zip(a[1], b[1], strict=True))


def _does_for(want: _Wanted, item: StockItem, tolerance: float, capacitor_tolerance: float) -> _Match | None:
    """Whether ``item`` is what is wanted, does in its place, or (None) neither."""
    have = _case(item.case)
    said = f"{item.value} {item.case}" if have is None else item.value
    if have is None:
        have = _described_case(item.value, item.case)
    archetype = have.body.archetype if have is not None else None
    whys: list[str] = []
    off = 0.0
    small = False
    value = item.value

    def number_is_near(number: float | None, allowed: float) -> bool:
        nonlocal off
        if number is None or want.number is None:
            return False
        if want.number == 0 or number == 0:
            return number == want.number
        ratio = number / want.number - 1
        if abs(ratio) > allowed + 1e-9:
            return False
        if abs(ratio) > 1e-6:
            off = abs(ratio)
            percent = math.ceil(off * 100 - 1e-6)
            way = "lower" if ratio < 0 else "higher"
            whys.append(f"{value} instead of {want.value}: {percent}% {way}.")
        return True

    words = f"{said} {item.note}"
    a_capacitor = archetype in _CAPACITORS or (
        have is None and _A_CAPACITOR.search(words) is not None and _A_RESISTOR.search(words) is None)

    def rated(needs: tuple[float, str] | None, has: float | None) -> bool:
        if needs is not None and has is None:
            whys.append(f"Check that it is rated for {needs[1]}.")
        return needs is None or has is None or has >= needs[0] - 1e-9

    if want.kind == "label":
        if have is None or want.footprint is None:
            return None
        if not _same_case(have, want.footprint):
            if archetype != want.footprint.body.archetype or len(have.pins) != len(want.footprint.pins):
                return None
            whys.append(OTHER_CASE)
        return _Match(0.0, tuple(whys), exact=not whys, sure=True)
    if want.kind == "resistor":
        if (have is not None and archetype not in _AXIAL) or a_capacitor or _NOT_A_RESISTOR.search(words):
            return None
        watts = _rating(said, _WATTS)
        if not number_is_near(_ohms(value, pot=False), tolerance):
            return None
        if not rated(_rating(want.value, _WATTS), watts[0] if watts else None):
            return None
        # A quarter watt is a size as well: the one every resistor here is drawn in.
        small = watts is not None and watts[0] <= 0.25
    elif want.kind == "potentiometer":
        if archetype not in ("potentiometer", "flying-leads", "generic-box") and (
                have is not None or not _A_POT.search(words)):
            return None
        if not number_is_near(_ohms(value, pot=True), tolerance):
            return None
    elif want.kind == "capacitor":
        if have is not None and archetype not in _CAPACITORS and archetype not in _AXIAL:
            return None
        unpolarised = want.footprint is not None and want.footprint.body.archetype in _UNPOLARISED
        made_of = _made_of(words) if have is None else None
        if unpolarised and "radial-electrolytic" in (archetype, made_of):
            return None
        if not number_is_near(_farads(_A_CAPACITOR.sub("", value).strip() if a_capacitor else value, a_capacitor), capacitor_tolerance):
            return None
        # From a microfarad up, one with a plus and a minus is the likelier find.
        if unpolarised and have is None and made_of is None and (want.number or 0.0) >= 1e-6 * (1 - 1e-6):
            whys.append("Check that it has no plus and minus side.")
        volts = volts_in(want.value)
        if not rated(None if volts is None else (volts, f"{volts:g} V"), volts_in(said)):
            return None
        if made_of is not None and want.footprint is not None and made_of != want.footprint.body.archetype:
            whys.append(OTHER_CASE)
    elif want.kind == "inductor":
        if (have is not None and archetype not in _AXIAL) or not number_is_near(quantity(value, "henries"), tolerance):
            return None
    elif want.kind == "crystal":
        if not number_is_near(_hertz(value), 0.0):
            return None
    elif want.kind == "battery":
        if quantity(value, "farads") is not None or not number_is_near(volts_in(value), 0.0):
            return None
        return _Match(0.0, (), exact=True, sure=True)
    elif want.kind == "led":
        colour = led_colour(said)
        if archetype != "led-round" and (have is not None or not (colour or "led" in _bare(said))):
            return None
        if have is not None and want.footprint is not None and len(have.pins) != len(want.footprint.pins):
            return None  # one with three colours in it
        if want.colour is None and colour == "infrared":
            return None  # nobody drew an LED to see nothing of it
        if want.colour is not None and colour != want.colour:
            if colour is not None or _bare(_MM.sub("", value)) not in ("", "led"):
                return None
            whys.append(f"Its colour is not on the list: check it against {want.value}.")
    else:
        same = _same_name(want.value, value)
        if same is None:
            return None
        known = catalog_part_of(want.footprint_id, want.value)
        cabled = known is not None and CABLED in known.summary
        if have is not None and want.footprint is not None:
            # A chip and the little board that carries it are sold under one name.
            if (cabled or want.footprint.body.archetype == "module-board") != (
                    archetype == "module-board" or archetype in _LABELLED):
                return None
            if not same and archetype != want.footprint.body.archetype:
                return None
        if not same:
            whys.append(f"{value} is another version of {want.value}: compare their datasheets.")
        elif cabled:
            return _Match(0.0, (), exact=True, sure=True)  # it is its cable's plug that goes in
    if have is not None and want.footprint is not None and not _same_case(have, want.footprint):
        whys.append(OTHER_CASE)
    exact = not whys
    sure = have is not None or small or OTHER_CASE in whys
    if not sure:
        whys.append(CHECK_CASE)
    return _Match(off, tuple(whys), exact, sure)


@dataclass(frozen=True, slots=True)
class _Match:
    #: How far off its value is, as a share.
    off: float
    why: tuple[str, ...]
    exact: bool
    #: Whether the list says its case.
    sure: bool


_REGULATOR = re.compile(r"(?:L|LM|UA|MC|KA)?(7[89][LM]?\d\d)([A-Z]*)")


def _same_name(want: str, have: str) -> bool | None:
    """True for the same part number, False for one that is it but for its maker's letters or its
    version ("7805" and "L7805", "BC547" and "BC547B"), None for another part."""
    a, b = _bare(want).upper(), _bare(have).upper()
    if not a or not b:
        return None
    if a == b:
        return True
    one, two = _REGULATOR.fullmatch(a), _REGULATOR.fullmatch(b)
    if one and two:
        return False if one[1] == two[1] else None
    short, long = sorted((a, b), key=len)
    if re.search(r"\d", short) and len(short) >= 4 and re.fullmatch(r"[A-Z]{1,3}", long.removeprefix(short)):
        return False
    if re.fullmatch(r"\d{3,}", short) and re.fullmatch(r"[A-Z]{1,3}", long.removesuffix(short)):
        return False
    return None


# ---------------------------------------------------------------------------
# The two against one another
# ---------------------------------------------------------------------------


def _same_part(want: _Wanted) -> tuple[object, ...]:
    """What two parts share when one row of the list does for either."""
    sizes = _sizes(want.footprint) if want.footprint is not None else None
    case: object = want.footprint_id if sizes is None else (sizes[0], tuple(round(size) for size in sizes[1]))
    watts = _rating(want.value, _WATTS)
    what: object = (
        (want.number, watts and watts[0], want.kind == "capacitor" and volts_in(want.value))
        if want.number is not None else want.colour if want.kind == "led" else _bare(want.value))
    return want.kind, what, case


def compare_stock(
    doc: PerfDocument,
    lookup: FootprintLookup,
    items: Sequence[StockItem],
    *,
    tolerance: float = TOLERANCE,
    capacitor_tolerance: float = CAPACITOR_TOLERANCE,
) -> StockReport:
    """Every part of the design, on whichever board and those not placed yet, against the list.

    One part of the list is counted once. The parts themselves are given out first, those whose case
    the list says before the others, and only then what does in place of another, the closest first.
    """
    groups: dict[tuple[object, ...], tuple[_Wanted, list[str]]] = {}
    for part in circuit_parts(doc):
        want = _wanted(part, lookup)
        groups.setdefault(_same_part(want), (want, []))[1].append(part.ref)
    wanted = [(want, sorted(refs, key=_by_number)) for want, refs in groups.values()]
    wanted.sort(key=lambda entry: _by_number(entry[1][0]))

    offers = sorted(
        (not match.exact, not match.sure, match.off, line, index, match)
        for line, (want, _refs) in enumerate(wanted)
        for index, item in enumerate(items)
        if (match := _does_for(want, item, tolerance, capacitor_tolerance)) is not None
    ) if items else []
    left = [max(0, item.quantity) for item in items]
    still = [len(refs) for _want, refs in wanted]
    uses: list[list[StockUse]] = [[] for _ in wanted]
    for *_order, line, index, match in offers:
        taken = min(left[index], still[line])
        if taken:
            left[index] -= taken
            still[line] -= taken
            uses[line].append(StockUse(index, items[index], taken, match.exact, match.why))
    return StockReport(
        lines=tuple(
            StockLine(tuple(refs), want.value, want.footprint_id, tuple(used))
            for (want, refs), used in zip(wanted, uses, strict=True)
        ),
        left=tuple(left),
    )


def _by_number(ref: str) -> tuple[str, int, str]:
    """C2 before C10."""
    match = re.fullmatch(r"(\D*)(\d{1,9})(.*)", ref)
    return (match[1], int(match[2]), match[3]) if match else (ref, 0, "")


__all__ = [
    "CAPACITOR_TOLERANCE",
    "TOLERANCE",
    "StockItem",
    "StockLine",
    "StockList",
    "StockReport",
    "StockStatus",
    "StockUse",
    "compare_stock",
    "read_stock",
    "write_stock",
]
